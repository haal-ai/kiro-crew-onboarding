"""Git-history-first knowledge: merged need -> changed files, never causality."""
from . import native_runs
import calendar
from collections import Counter,defaultdict
from concurrent.futures import ThreadPoolExecutor,as_completed
from datetime import datetime,timezone
import json
import re
import threading
from pathlib import Path
import networkx as nx
from . import jobs
from .common import read,write,now,digest,contained,command,capture
from .history_api import GitHub,RateLimited
from .practice_reviews import slug
from .jira_access import Jira,KEY

SEMANTICS='Confidence is commits touching this file / distinct member commits for this need. It is a scoping hint, not causality, test success, deployment or acceptance.'


def months_before(value,months):
    date=datetime.fromisoformat(value.replace('Z','+00:00'));index=date.year*12+date.month-1-months
    year,month=divmod(index,12);month+=1
    return date.replace(year=year,month=month,day=min(date.day,calendar.monthrange(year,month)[1]))


def date(value):return datetime.fromisoformat(value.replace('Z','+00:00'))
def repo_id(repository):return slug(repository).replace('/','__')


def merge_signal(message):
    match=re.search(r'^Merge pull request #(\d+) from [^/\s]+/(\S+)',message)
    phase=re.search(r'\b(PRELOAD|ACTIVE|TECHNICAL|LOCAL|MINOR)\b',message,re.I)
    return dict(branch=match[2] if match else None,phase=phase[1].upper() if phase else None)


def discover_bots(pulls):
    """Learn marker proposals from actual Bot-labelled records, not project names."""
    prefixes=defaultdict(list);migrated=defaultdict(list)
    for p in pulls:
        title=re.match(r'^\[[^\]]+\]',p['title'])
        branch=p.get('head',{}).get('ref','');branch=re.split(r'\d{4,}',branch)[0]
        if not title or not branch:continue
        if p.get('user',{}).get('type')=='Bot':prefixes[(title[0],branch)].append(p['number'])
        marker=re.sub('[^a-z0-9]','',title[0].lower())
        if marker and re.sub('[^a-z0-9]','',branch.lower()).startswith(marker) and re.search(r'\d{8,}',p.get('head',{}).get('ref','')):
            migrated[(title[0],branch,p['title'],p.get('user',{}).get('login'))].append(p['number'])
    records=[dict(title_prefix=t,branch_prefix=b,observed_bot_prs=ids,basis='Repeated title+branch markers observed on GitHub Bot records') for (t,b),ids in prefixes.items() if len(ids)>=2]
    for (title,branch,_,author),ids in migrated.items():
        if len(ids)>=3 and not any(r['title_prefix']==title and r['branch_prefix']==branch for r in records):
            records.append(dict(title_prefix=title,branch_prefix=branch,observed_bot_prs=ids,author=author,basis='Inferred automation: repeated identical title from one author; matching title/branch marker and timestamp branches. Migrated account type is not proof. Inspect exclusions or override configuration.'))
    return records


def bot_reason(pr,patterns):
    if pr.get('user',{}).get('type')=='Bot':return 'GitHub declares author type Bot'
    for pattern in patterns:
        if pr['title'].startswith(pattern['title_prefix']) and pr.get('head',{}).get('ref','').startswith(pattern['branch_prefix']):return 'Discovered paired title and branch automation markers'
    return None


def local_commits(root,baseline,since,until):
    if not baseline:return []
    text=command(['git','log',baseline['commit'],'--since='+since,'--until='+until,'--format=%H%x1f%aN%x1f%aE%x1f%aI%x1f%cI%x1f%B%x1e'],cwd=contained(root,baseline['local_path']),timeout=90)
    rows=[]
    for record in text.split('\x1e'):
        fields=record.lstrip('\n').split('\x1f',5)
        if len(fields)!=6:continue
        sha,name,email,author_date,committed,message=fields
        rows.append(dict(sha=sha,author=dict(name=name,email=email),date=committed,author_date=author_date,message=message.strip()))
    return rows


def list_pulls(api,repo,since,until):
    selected=[];page=1
    while True:
        endpoint='repos/'+repo+'/pulls?state=closed&sort=updated&direction=desc&per_page=100&page='+str(page)
        batch=api.get(endpoint)
        for p in batch:
            if p.get('merged_at') and date(since)<=date(p['merged_at'])<=date(until):selected.append(p)
        if len(batch)<100 or date(batch[-1]['updated_at'])<date(since):return selected
        page+=1


def commit_detail(root,api,repository,sha,require_metadata=False):
    path=Path(root)/'history/details'/repo_id(repository)/(sha+'.json')
    if path.exists():
        record=read(path)
        for ref in record.get('raw_evidence',[]):
            if digest(contained(root,ref['local_path']).read_bytes())!=ref['sha256']:raise ValueError('Imported history evidence changed')
        if record.get('complete') and record['sha']==sha:
            if require_metadata and not record.get('metadata'):
                endpoint='repos/'+slug(repository)+'/commits/'+sha+'?per_page=100&page=1'
                record['metadata']=api.get(endpoint);record.setdefault('raw_evidence',[]).append(api.evidence(endpoint));write(path,record)
            return record
    files=[];page=1;metadata=None;refs=[]
    while True:
        endpoint='repos/'+slug(repository)+'/commits/'+sha+'?per_page=100&page='+str(page)
        value=api.get(endpoint);metadata=metadata or value;batch=value.get('files',[]);files+=batch;refs.append(api.evidence(endpoint))
        if len(files)>=3000:raise ValueError('GitHub commit file cap reached')
        if len(batch)<100:break
        page+=1
    record=dict(sha=sha,metadata=metadata,files=files,complete=True,raw_evidence=refs,retrieved_at=now())
    write(path,record);return record


def pull_members(root,api,repository,number):
    path=Path(root)/'history/pulls'/repo_id(repository)/(str(number)+'.json')
    endpoint='repos/'+slug(repository)+'/pulls/'+str(number)
    metadata=api.get(endpoint)
    if path.exists():
        record=read(path)
        if record.get('complete'):
            for ref in record.get('raw_evidence',[]):
                if digest(contained(root,ref['local_path']).read_bytes())!=ref['sha256']:raise ValueError('Imported PR evidence changed')
            if len(record['members'])!=metadata.get('commits') or len({c['sha'] for c in record['members']})!=len(record['members']):raise ValueError('Cached PR membership disagrees with authoritative PR count')
            return record['members']
    members=api.pages(endpoint+'/commits')
    if len(members)!=metadata.get('commits') or len({c['sha'] for c in members})!=len(members):
        raise ValueError('Incomplete or duplicated PR commit membership; GitHub pagination limits require an owned gap')
    write(path,dict(complete=True,members=members,expected_commits=metadata['commits']));return members


def build(data,job_id):
    import fcntl
    root,_=jobs.job_root(data,job_id);lock=root/'control/history.lock';lock.parent.mkdir(parents=True,exist_ok=True)
    with lock.open('a') as stream:
        fcntl.flock(stream,fcntl.LOCK_EX)
        return _build(data,job_id)


def _build(data,job_id):
    root,job=jobs.job_root(data,job_id);config=job.get('config',{});cap=read(root/'evidence/capture.json')
    planpath=root/'history/window.json'
    if planpath.exists():window=read(planpath)
    else:
        until=now();depth=int(config.get('history_months',12))
        if not 1<=depth<=120:raise ValueError('History depth must be one to 120 months')
        window=dict(until=until,since=months_before(until,depth).isoformat(),depth_months=depth,risk_since=months_before(until,6).isoformat(),risk_months=6,baselines={r:b['commit'] for r,b in cap['baselines'].items()})
        write(planpath,window)
    if window['baselines']!={r:b['commit'] for r,b in cap['baselines'].items()}:raise ValueError('History baselines changed; start a new job')
    completed=root/'outputs/history-coverage.json'
    if completed.exists() and (root/'history/need-change.json').exists() and read(completed).get('coverage_complete'):
        saved=read(completed);graph_path=root/'history/need-change.json';actual=digest(graph_path.read_bytes())
        if saved.get('snapshot_sha256',actual)!=actual:raise ValueError('Frozen history graph changed')
        graph=nx.node_link_graph(read(graph_path),edges='edges')
        if graph.graph.get('window')!=window or graph.graph.get('job_id')!=job_id:raise ValueError('Frozen history identity changed')
        from .change_enrichment import enrich
        enrich(root,graph,actual)
        return dict(saved,snapshot_sha256=actual)  # Never silently rebuild under existing dossiers.
    if any(read(p).get('state')=='running' for p in native_runs.receipts(root)):
        raise ValueError('Finish or explicitly cancel the existing analyst runs before resuming an incomplete history snapshot')
    incremental=read(root/'history/incremental.json') if (root/'history/incremental.json').exists() else None
    api=GitHub(root);fragments=[];gaps=[];jira=Jira(root,config.get('jira_base',''));jira_lock=threading.Lock()
    write(root/'history/jira-access.json',jira.audit)
    repositories=[s['location'] for s in job['sources'] if s['type']=='git'];activity={};activity_lock=threading.Lock()
    if not repositories:gaps.append(dict(owner='solution-owner',reason='No Git repository was configured; need→change history is unavailable.',next_evidence='Add a Git repository in a new workspace. Other captured sources remain available.'))
    def update_activity(repository,**values):
        with activity_lock:
            activity.setdefault(repository,{}).update(values,updated_at=now())
            write(root/'history/activity.json',dict(repositories=activity,api_calls=api.calls,updated_at=now()))
    def one(repository):
        update_activity(repository,phase='enumerating merged PRs')
        baseline=cap['baselines'].get(repository);repo=slug(repository)
        if not baseline and not any(c.get('repository')==repository and c.get('empty_repository') for c in cap['coverage']):raise ValueError('No verified pinned baseline or empty-repository capture')
        previous_path=root/'history/prior-fragments'/(repo_id(repository)+'.json')
        previous=read(previous_path) if incremental and not incremental.get('rescan_window') and previous_path.exists() else None
        scan_since=incremental['since'] if previous else window['since']
        pulls=list_pulls(api,repo,scan_since,window['until']);patterns=discover_bots(pulls)
        if previous:
            patterns=list({json.dumps(p,sort_keys=True):p for p in previous.get('bot_patterns',[])+patterns}.values())
        configured=config.get('bot_patterns',{}).get(repository,[])
        for pattern in configured:
            if not pattern.get('title_prefix') or not pattern.get('branch_prefix'):raise ValueError('Automation rules require both title and branch prefixes')
        patterns+=configured;excluded=[];needs=[];all_commits={c['sha']:c for c in local_commits(root,baseline,min(window['since'],window['risk_since']),window['until'])};selected_members=set();file_records={}
        update_activity(repository,phase='reading member commits and Jira',total_prs=len(pulls),processed_prs=0)
        for pindex,p in enumerate(pulls):
            update_activity(repository,processed_prs=pindex,pr_number=p['number'])
            reason=bot_reason(p,patterns)
            if reason:excluded.append(dict(number=p['number'],reason=reason,title=p['title'],merged_at=p['merged_at'],branch=p.get('head',{}).get('ref')));continue
            members=pull_members(root,api,repository,p['number'])
            merge=None
            if p.get('merge_commit_sha'):
                merge=commit_detail(root,api,repository,p['merge_commit_sha'],require_metadata=True)['metadata']
            signal=merge_signal(merge['commit']['message'] if merge else p['title'])
            keys=sorted(set(KEY.findall(p['title']+'\n'+(merge['commit']['message'] if merge else ''))));requirements=[];need_gaps=[]
            for key in keys:
                try:
                    with jira_lock:requirements.append(jira.issue(key,linked=False))
                except Exception as exc:need_gaps.append(dict(key=key,owner='solution-owner',reason=str(exc)))
            commits=[]
            for member in members:
                sha=member['sha'];c=member.get('commit',{})
                all_commits.setdefault(sha,dict(sha=sha,author=c.get('author',{}),date=c.get('committer',{}).get('date'),message=c.get('message','')))
                detail=commit_detail(root,api,repository,sha);file_records[sha]=detail;commits.append(sha);selected_members.add(sha)
            needs.append(dict(id='need:'+repo+'#'+str(p['number']),repository=repository,pr_number=p['number'],title=p['title'],body=p.get('body') or '',uri=p['html_url'],merged_at=p['merged_at'],branch=signal['branch'] or p.get('head',{}).get('ref'),branch_basis='merge-commit-message' if signal['branch'] else 'captured-pr-head-ref',phase=signal['phase'],ticket_candidates=keys,requirements=requirements,provenance='jira-requirement' if requirements else 'pr-intent',commits=sorted(set(commits)),merge_commit=p.get('merge_commit_sha'),merge_style='merge' if merge and len(merge.get('parents',[]))>=2 else 'squash-or-unverified',merge_style_limit=None if merge and len(merge.get('parents',[]))>=2 else 'Per-commit membership is retained, but preserved merge ancestry was not established.',author=p.get('user',{}).get('login'),gaps=need_gaps))
        if previous:
            old_needs=[n for n in previous['needs'] if date(window['since'])<=date(n['merged_at'])<=date(window['until'])]
            needs=list({n['id']:n for n in old_needs+needs}.values())
            old_excluded=[p for p in previous['excluded_prs'] if not p.get('merged_at') or date(p['merged_at'])>=date(window['since'])]
            excluded=list({p['number']:p for p in old_excluded+excluded}.values())
            for c in previous['commits']:all_commits.setdefault(c['sha'],c)
            for n in needs:
                for sha in n['commits']:
                    selected_members.add(sha)
                    if sha not in file_records:file_records[sha]=commit_detail(root,api,repository,sha)
        # Coverage and six-month risk use the default-window corpus plus PR members.
        excluded_shas=set()
        for sha,c in all_commits.items():
            if sha in selected_members:continue
            if any(c['message'].startswith(pattern['title_prefix']) or pattern['branch_prefix'] in c['message'] for pattern in patterns):excluded_shas.add(sha)
        for p in pulls:
            if bot_reason(p,patterns) and p.get('merge_commit_sha'):excluded_shas.add(p['merge_commit_sha'])
        if previous:excluded_shas.update(previous['excluded_commits'])
        for sha,c in all_commits.items():
            if sha not in excluded_shas and date(c['date'])>=date(window['risk_since']) and sha not in file_records:
                file_records[sha]=commit_detail(root,api,repository,sha)
        update_activity(repository,phase='complete',processed_prs=len(pulls))
        result=dict(repository=repository,baseline=baseline,window=window,needs=needs,commits=list(all_commits.values()),details=file_records,excluded_commits=sorted(excluded_shas),excluded_prs=excluded,bot_patterns=patterns,selected_prs=len(needs),merged_prs=len(needs)+len(excluded),complete=True,incremental_since=scan_since if incremental else None)
        write(root/'history/fragments'/(repo_id(repository)+'.json'),result);return result
    # Two repository shards share the same rate-stop and API evidence index.
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures={pool.submit(one,r):r for r in repositories}
        for future in as_completed(futures):
            repo=futures[future]
            try:fragments.append(future.result())
            except Exception as exc:
                update_activity(repo,phase='blocked',reason=str(exc))
                gaps.append(dict(repository=repo,owner='solution-owner',reason=str(exc),next_evidence='Restore access or wait for recorded rate reset, then resume this frozen window.'))
            write(root/'history/progress.json',dict(window=window,completed_repositories=len(fragments),total_repositories=len(repositories),gaps=gaps,updated_at=now()))
    return assemble(root,job,window,fragments,gaps,jira.audit)


def assemble(root,job,window,fragments,gaps,jira_audit):
    graph=nx.DiGraph();risk=defaultdict(lambda:defaultdict(set));coverage=[]
    for fragment in fragments:
        repository=fragment['repository'];all_rows=[c for c in fragment['commits'] if date(window['since'])<=date(c['date'])<=date(window['until'])];non_bot=[c for c in all_rows if c['sha'] not in fragment['excluded_commits']];linked=set()
        for need in fragment['needs']:
            graph.add_node(need['id'],kind='need',**{k:v for k,v in need.items() if k!='id'})
            touched=defaultdict(list)
            for sha in need['commits']:
                linked.add(sha)
                for file in fragment['details'][sha]['files']:touched[file['filename']].append(sha)
            for path,shas in touched.items():
                file_id='file:'+slug(repository)+':'+path
                graph.add_node(file_id,kind='file',repository=repository,path=path,baseline=(fragment.get('baseline') or {}).get('commit'),historical_path=True)
                graph.add_edge(need['id'],file_id,kind='touches',commits=sorted(set(shas)),confidence=len(set(shas))/len(need['commits']) if need['commits'] else 0,denominator=len(need['commits']),phase=need['phase'],branch=need['branch'],semantics=SEMANTICS,evidence=[repository+'/commit/'+sha for sha in sorted(set(shas))])
        keyed=lambda rows:sum(bool(KEY.search(c['message'])) for c in rows)
        coverage.append(dict(repository=repository,all_commits=len(all_rows),non_bot_commits=len(non_bot),commits_with_key=keyed(all_rows),non_bot_commits_with_key=keyed(non_bot),percent_all_with_key=100*keyed(all_rows)/len(all_rows) if all_rows else None,percent_non_bot_with_key=100*keyed(non_bot)/len(non_bot) if non_bot else None,linked_member_commits=len(linked),merged_prs=fragment['merged_prs'],selected_prs=fragment['selected_prs'],excluded_prs=len(fragment['excluded_prs']),prefixes=sorted({key.split('-')[0] for c in all_rows for key in KEY.findall(c['message'])}),baseline=(fragment.get('baseline') or {}).get('commit'),zero_changes=not all_rows))
        for c in fragment['commits']:
            if c['sha'] in fragment['excluded_commits'] or not date(window['risk_since'])<=date(c['date'])<=date(window['until']):continue
            author=c['author'].get('email') or c['author'].get('name') or 'unresolved-author'
            for file in fragment['details'].get(c['sha'],{}).get('files',[]):
                area='/'.join(file['filename'].split('/')[:2]);risk[(repository,area)][author].add(c['sha'])
    risks=[]
    for (repository,area),authors in risk.items():
        counts={name:len(commits) for name,commits in authors.items()};total=sum(counts.values());leader=max(counts,key=counts.get)
        risks.append(dict(repository=repository,area=area,authors=counts,dominant_author=leader,dominant_share=counts[leader]/total,author_commit_incidences=total,unique_commits=len(set().union(*authors.values())),risk='high' if counts[leader]/total>=.75 else 'distributed',evidence={name:[repository+'/commit/'+sha for sha in sorted(shas)] for name,shas in authors.items()},interpretation='Authorship concentration is a knowledge-risk signal, not proof of exclusive knowledge.'))
    enrichment_gaps=[dict(repository=f['repository'],need=n['id'],details=n['gaps'],owner='solution-owner') for f in fragments for n in f['needs'] if n['gaps']]
    graph.graph.update(schema_version=2,job_id=job['id'],window=window,semantics=SEMANTICS,source_priority=['git-history','code','optional-specification'],coverage_complete=not gaps,gaps=gaps,enrichment_gaps=enrichment_gaps,jira_access=jira_audit)
    path=root/'history/need-change.json';write(path,nx.node_link_data(graph,edges='edges'))
    report=dict(window=window,per_repository=coverage,needs=sum(d['kind']=='need' for _,d in graph.nodes(data=True)),files=sum(d['kind']=='file' for _,d in graph.nodes(data=True)),edges=graph.number_of_edges(),gaps=gaps,coverage_complete=not gaps,denominator='Union of captured default-baseline window commits and selected merged-PR member commits within the date window; merge-result metadata is separate.',bot_policy='GitHub Bot type plus recorded discovered paired markers; migrated automation inference is explicit. Non-bot commit denominator excludes matched messages and excluded PR merge SHAs; unidentified automation can remain.',semantics=SEMANTICS)
    report['automation']=[dict(repository=f['repository'],patterns=f['bot_patterns'],excluded_prs=f['excluded_prs'],excluded_commits=f['excluded_commits']) for f in fragments]
    report.update(enrichment_gaps=enrichment_gaps,jira_access=jira_audit,enrichment_complete=not enrichment_gaps)
    report['snapshot_sha256']=digest(path.read_bytes())
    totals={key:sum(row[key] for row in coverage) for key in ('all_commits','non_bot_commits','commits_with_key','non_bot_commits_with_key')}
    report['overall']=dict(totals,percent_all_with_key=100*totals['commits_with_key']/totals['all_commits'] if totals['all_commits'] else None,percent_non_bot_with_key=100*totals['non_bot_commits_with_key']/totals['non_bot_commits'] if totals['non_bot_commits'] else None)
    write(root/'outputs/history-coverage.json',report);write(root/'outputs/knowledge-risk.json',dict(window=dict(since=window['risk_since'],until=window['until'],months=6),areas=sorted(risks,key=lambda r:(-r['dominant_share'],-r['unique_commits'])),limitations='Git-derived authorship only; no permanent developer agents.'))
    guidance=root/'guidance';write(guidance/'history.json',dict(job_id=job['id'],graph=str(path),snapshot_sha256=digest(path.read_bytes()),tools=['history_search','handle_need','history_neighbors','knowledge_risk','practices'],warning=SEMANTICS,capabilities=dict(history='Primary need→file evidence, configurable depth',need='App UI: freshly captured PRs/current pinned code → independently reviewed dossier',architecture='Code-only optional action',practices='Code-only full configured-repository action',glossary='Existing documentation glossary only',risk='Independent six-month git window',specification='Optional earlier workflow, off by default'),skill='skills/onboarding/references/history-first.md',cookbook='examples/history-cookbook.md'))
    from .change_enrichment import enrich
    enrich(root,graph,report['snapshot_sha256'])
    return report


def load(root):
    path=Path(root)/'history/need-change.json';return nx.node_link_graph(read(path),edges='edges'),digest(path.read_bytes())
