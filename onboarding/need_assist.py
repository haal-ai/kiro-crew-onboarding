"""History-scoped investigations with freshly captured PRs and pinned code."""
import html
import copy
import json
import re
from collections import defaultdict
from pathlib import Path
from urllib.parse import quote
from . import jobs,review
from .common import read,write,digest,contained,command,now
from .history import load,repo_id
from .history_tools import query,tokens
from .history_api import GitHub
from .jira_access import Jira,KEY
from .practice_reviews import slug
from .v2_tasks import task


FACT={'section':'today|impact|defect|who-to-ask|limits','statement':'plain English answer','provenance':'jira-requirement|pr-intent|code-observation|inference','evidence_ids':['exact supplied evidence ID'],'limitations':'scope and uncertainty'}


def history_requirements(root,evidence,need,gaps):
    """Give captured Jira its own authority; a PR container is never a spec citation."""
    ids=[]
    for item in need.get('requirements',[]):
        try:
            if item.get('provenance')!='jira-requirement' or not KEY.fullmatch(item.get('key','')):raise ValueError('Invalid captured Jira identity')
            source=item['evidence'];raw=contained(root,source['local_path']).read_bytes()
            captured=json.loads(raw)
            payload=captured.get('data') if captured.get('provenance')=='jira-requirement' and captured.get('key')==item['key'] else captured
            if digest(raw)!=source['sha256'] or payload!=item['data']:raise ValueError('Captured Jira evidence changed')
            identity='jira:'+item['key']+':history:'+digest((item['uri']+source['sha256']).encode())[:12]
            evidence[identity]=dict(provenance='jira-requirement',uri=item['uri'],value=captured,graph_derived=True,raw_evidence=source,source='Jira retrieved for frozen history; not a fresh requirement or a PR-author statement.')
            ids.append(identity)
        except (KeyError,ValueError,TypeError,OSError) as exc:gaps.append(dict(owner='solution-owner',source=need.get('uri'),reason='Historical Jira position unavailable: '+str(exc)))
    return ids


def current_targets(root,cap,scoped):
    def eligible(path):return Path(path).suffix.lower() not in {'.md','.rst','.png','.jpg','.jpeg','.gif','.svg','.pdf','.docx','.zip','.gz','.lock','.sum'}
    targets={(f['repository'],f['path']):dict(f,current_search_lines=[]) for f in scoped['files'] if eligible(f['path'])}
    terms=sorted(scoped.get('search_terms',{}),key=lambda w:-scoped['search_terms'][w])[:4]
    repositories=sorted({n['repository'] for n in scoped['similar_needs']})[:6]
    for repository in repositories:
        baseline=cap['baselines'].get(repository)
        if not baseline:continue
        tree=contained(root,baseline['local_path']);sha=baseline['commit']
        inventory=command(['git','ls-tree','-r','--name-only',sha],cwd=tree).splitlines()
        for path in inventory:
            if not eligible(path):continue
            score=sum(scoped['search_terms'][w]*2 for w in terms if w in tokens(path))
            if score:
                row=targets.setdefault((repository,path),dict(repository=repository,path=path,rank=0,history_evidence=[],current_search_lines=[]));row['rank']+=score
        if not terms:continue
        argv=['git','grep','-n','-I','-i','-m','2','-F']
        for term in terms:argv+=['-e',term]
        try:found=command(argv+[sha,'--'],cwd=tree,timeout=30)
        except RuntimeError:continue
        examined=0
        for line in found.splitlines():
            match=re.match(re.escape(sha)+r':(.+?):(\d+):(.*)',line)
            if not match:continue
            path,number,content=match.groups();hits=tokens(content)&set(terms)
            if not hits or not eligible(path):continue
            examined+=1
            if examined>2000:break
            row=targets.setdefault((repository,path),dict(repository=repository,path=path,rank=0,history_evidence=[],current_search_lines=[]));row['rank']+=sum(scoped['search_terms'][w] for w in hits);row['current_search_lines'].append(int(number))
    # Retain the strongest history-linked candidates as well as current-code
    # search hits; broad identifiers must not displace every evidenced PR file.
    primary=[(f['repository'],f['path']) for f in scoped['files'] if eligible(f['path'])][:4]
    chosen=[targets[key] for key in primary]
    chosen += [r for r in sorted(targets.values(),key=lambda r:(-r['rank'],r['repository'],r['path'])) if (r['repository'],r['path']) not in primary][:12-len(chosen)]
    return chosen


def identity_for(root,signature,text,kind,fictitious=False,spec_check=False):
    identity=['need-v2.3',signature,text.strip(),kind,bool(fictitious)]+(['spec-check-v1'] if spec_check else [])
    supplemental=root/'evidence/supplemental-sources.json'
    if spec_check and supplemental.exists():identity+=['supplemental-documents',digest(supplemental.read_bytes())]
    return digest(json.dumps(identity).encode())[:20]


def prepare(data,job_id,text,kind='text',fictitious=False,spec_check=False):
    root,job=jobs.job_root(data,job_id)
    text=str(text).strip()
    if not text or len(text)>60000:raise ValueError('Supply a need of one to 60,000 characters')
    if kind not in ('text','upload','jira'):raise ValueError('Unknown need input type')
    graph,signature=load(root);identifier=identity_for(root,signature,text,kind,fictitious,spec_check)
    folder=root/'control/needs'/identifier;planpath=folder/'plan.json'
    if planpath.exists():return read(planpath)
    for previous in (root/'control/needs').glob('*/plan.json'):
        saved=read(previous);packet=read(saved['packet'])
        if packet.get('snapshot_sha256')==signature and packet.get('need')==text and packet.get('input_kind')==kind and packet.get('fictitious')==bool(fictitious) and packet.get('spec_check')==bool(spec_check):
            state=review.task_state(data,job_id,saved['task']['output'])
            if state.get('spawn_id') and not state['completed']:return saved
    api=GitHub(root);evidence={};gaps=[];searchtext=text
    if kind=='jira':
        if not KEY.fullmatch(text):raise ValueError('Enter a Jira issue ID')
        try:
            issue=Jira(root,job['config'].get('jira_base','')).issue(text,linked=True)
            evidence['jira:'+text]=dict(provenance='jira-requirement',value=issue,uri=issue['uri'])
            fields=issue['data'].get('fields',{});searchtext+=' '+str(fields.get('summary',''))+' '+str(fields.get('description',''))
            gaps+=issue['gaps']+issue.get('field_gaps',[])
        except Exception as exc:gaps.append(dict(owner='solution-owner',source='jira',reason=str(exc)))
    scoped=query(root,'handle_need',dict(text=searchtext,limit=6))['result']
    who=[];cap=read(root/'evidence/capture.json')
    for need in scoped['similar_needs']:
        identity='pr:'+slug(need['repository'])+'#'+str(need['pr_number'])
        requirement_ids=history_requirements(root,evidence,need,gaps)
        evidence[identity]=dict(provenance='pr-intent',uri=need['uri'],value={k:v for k,v in need.items() if k!='requirements'},requirement_evidence_ids=requirement_ids,graph_derived=True)
        who.append(dict(person=need.get('author'),role='PR author',evidence=need['uri'],identity_limit='Captured GitHub identity; migrated accounts may be placeholders.'))
        fragment_path=root/'history/fragments'/(repo_id(need['repository'])+'.json')
        if fragment_path.exists():
            authors=defaultdict(list)
            for commit in read(fragment_path)['commits']:
                if commit['sha'] in need['commits']:
                    author=commit.get('author',{});person=author.get('name') or author.get('email')
                    if person:authors[person].append(need['repository']+'/commit/'+commit['sha'])
            who.extend(dict(person=person,role='relevant git commit author',member_commits=len(uris),evidence=uris,identity_limit='Git author identity, not proof of current responsibility or exclusive knowledge.') for person,uris in sorted(authors.items(),key=lambda x:-len(x[1])))
            if authors:evidence[identity+':authors']=dict(provenance='code-observation',graph_derived=True,uri=need['uri'],value=[dict(person=person,commit_uris=uris) for person,uris in authors.items()],source='Captured git member-commit authors, not exclusive ownership.')
        base='repos/'+slug(need['repository'])+'/pulls/'+str(need['pr_number'])
        for suffix in ('files','reviews','comments'):
            endpoint=base+'/'+suffix
            try:
                rows=api.pages(endpoint,cap=3000 if suffix=='files' else None)
                evidence[identity+':'+suffix]=dict(provenance='code-observation' if suffix=='files' else 'pr-intent',uri=need['uri'],value=rows,graph_derived=False,raw_evidence=api.page_evidence(endpoint),source='captured GitHub response; imported evidence retains its original retrieval time')
                if suffix=='reviews':who.extend(dict(person=r.get('user',{}).get('login'),role='reviewer',evidence=r.get('html_url') or need['uri']) for r in rows)
            except Exception as exc:gaps.append(dict(owner='solution-owner',source=endpoint,reason=str(exc)))
    selected_files=current_targets(root,cap,scoped)
    for row in selected_files:
        repository=row['repository'];baseline=cap['baselines'].get(repository)
        if not baseline:continue
        tree=contained(root,baseline['local_path']);path=row['path']
        try:
            body=command(['git','show',baseline['commit']+':'+path],cwd=tree,timeout=30)
            lines=body.splitlines();identity='code:'+slug(repository)+':'+path
            starts={1}|{max(1,n-30) for n in row.get('current_search_lines',[])}
            for item in evidence.values():
                if item.get('provenance')!='code-observation' or not isinstance(item.get('value'),list):continue
                for changed in item['value']:
                    if changed.get('filename')==path:
                        starts.update(max(1,int(n)-30) for n in re.findall(r'^@@ -[^+]+\+(\d+)',changed.get('patch',''),re.M))
            for part,start in enumerate(sorted(starts)[:4]):
                if start>len(lines):continue
                end=min(len(lines),start+199);excerpt='\n'.join(lines[start-1:end]);entry_id=identity+':'+str(part)
                evidence[entry_id]=dict(provenance='code-observation',repository=repository,commit=baseline['commit'],path=path,line_start=start,line_end=end,excerpt=excerpt,excerpt_sha256=digest(excerpt.encode()),uri=repository.removesuffix('.git')+'/blob/'+baseline['commit']+'/'+quote(path,safe='/')+'#L'+str(start)+'-L'+str(end),freshly_read=True,truncated=end<len(lines),range_basis='Current baseline excerpt; historical diff offsets are only navigation hints.')
        except Exception as exc:gaps.append(dict(owner='solution-owner',path=path,reason='Historical path unavailable at current pinned baseline: '+str(exc)))
    for repository in {r['repository'] for r in scoped['files']}:
        baseline=cap['baselines'].get(repository)
        if not baseline:continue
        for path in ('.github/CODEOWNERS','CODEOWNERS','docs/CODEOWNERS'):
            try:body=command(['git','show',baseline['commit']+':'+path],cwd=contained(root,baseline['local_path']),timeout=15)
            except RuntimeError:continue
            identity='owners:'+slug(repository);evidence[identity]=dict(provenance='code-observation',repository=repository,commit=baseline['commit'],path=path,excerpt=body,uri=repository+'/blob/'+baseline['commit']+'/'+path,freshly_read=True)
            who.append(dict(role='CODEOWNERS declarations; match patterns to relevant file before naming an owner',evidence_id=identity));break
    if spec_check:
        from .spec_check import select
        documents,document_gaps=select(root,cap,searchtext);evidence.update(documents);gaps+=document_gaps
    packet=dict(need=text,input_kind=kind,fictitious=bool(fictitious),spec_check=bool(spec_check),scope=job['boundary'],snapshot_sha256=signature,graph_derived=scoped,current_code_search=selected_files,evidence=evidence,who_to_ask=who,gaps=gaps,created_at=now(),limitations=['Lexical search may miss synonymous needs.','Read at most six past PRs and four 200-line excerpts of twelve ranked files after a bounded pinned-code path/content search. Remaining code stays unexamined. Historical diff offsets are navigation hints, not proof of current symbol locations.','Reviewer identity or authorship does not prove exclusive knowledge.'])
    write(folder/'evidence.json',packet)
    instructions='Investigate this need like a senior developer joining the project. Use the graph only to locate prior cases. Read the supplied PR changes and current pinned code excerpts; distinguish history-derived scoping from freshly read code. Explain how the relevant code works today, likely impact or defect hypotheses, and who to ask with exact evidence. Use plain English, explain unfamiliar domain terms only when evidence defines them. Preserve conditional branches and uncertainty. For each finding cite supplied evidence_ids; no invented ID. Jira requirements, PR intent, code observations and inference are distinct. Cite jira-requirement IDs for Jira positions, never the enclosing PR-intent ID. Split who-to-ask findings when provenance differs: CODEOWNERS/git authors are code observations; PR authors/review identities and approvals are PR context, not code behaviour. Record missing evidence as limits; do not manufacture an answer. A patch is not proof of execution or passed tests. Input may be fictitious and must remain labelled. Specification comparison is off. Return findings and a short summary.'
    schema=dict(summary='plain English',findings=[FACT])
    if spec_check:
        from .spec_check import COMPARISON
        instructions=instructions.replace('Specification comparison is off.','Specification counter-check was explicitly requested. Return specification_comparisons with SEPARATE cited code/document positions, aligned|divergent|unknown, concrete uncertainty and human_review:true. Unknowns and inaccessible documents remain owned gaps, never agreement. Preserve proposals, archive/WIP authority and relevance; common acronyms do not establish identity. Do not build or reconcile whole-solution graphs. If no relevant document/Jira position is available return an empty comparisons list and retain the access gap.')
        schema['specification_comparisons']=[COMPARISON]
    author=task(root,'need_'+identifier,instructions,[folder/'evidence.json'],schema)
    plan=dict(id=identifier,task=author,packet=str(folder/'evidence.json'));write(planpath,plan);return plan


def check_findings(value,packet):
    if not isinstance(value.get('summary'),str) or not isinstance(value.get('findings'),list):raise ValueError('Invalid dossier')
    for finding in value['findings']:
        if finding.get('section') not in ('today','impact','defect','who-to-ask','limits') or finding.get('provenance') not in ('jira-requirement','pr-intent','code-observation','inference') or not isinstance(finding.get('statement'),str) or not finding['statement']:raise ValueError('Invalid finding contract')
        ids=finding.get('evidence_ids',[])
        if not isinstance(ids,list) or any(i not in packet['evidence'] for i in ids) or (finding['section']!='limits' and not ids):raise ValueError('Finding lacks supplied evidence')
        if finding['provenance']=='code-observation' and not any(packet['evidence'][i]['provenance']=='code-observation' for i in ids):raise ValueError('Code observation lacks code evidence')
    return value


def assess_findings(value,packet):
    """Keep invalid findings unaccepted without hiding the valid scoped answers."""
    if not isinstance(value.get('summary'),str) or not isinstance(value.get('findings'),list):raise ValueError('Invalid dossier')
    assessed=copy.deepcopy(value)
    for finding in assessed['findings']:
        if not isinstance(finding,dict):raise ValueError('Invalid finding envelope')
        try:
            check_findings(dict(summary=value['summary'],findings=[finding]),packet)
            finding['source_check_passed']=True
        except (ValueError,KeyError,TypeError) as exc:
            finding.update(source_check_passed=False,source_check_error=str(exc))
    if packet.get('spec_check'):
        from .spec_check import assess
        assessed['specification_comparisons']=assess(value.get('specification_comparisons',[]),packet['evidence'])
    elif 'specification_comparisons' in assessed:
        assessed['unrequested_unaccepted_comparisons']=assessed.pop('specification_comparisons')
    return assessed


def review_task(data,job_id,investigation_id):
    root,_=jobs.job_root(data,job_id);plan=read(root/'control/needs'/valid_id(investigation_id)/'plan.json');author=plan['task']
    existing=root/'control/needs'/investigation_id/'review.json'
    if existing.exists():return read(existing)
    if not review.task_state(data,job_id,author['output'])['completed']:raise ValueError('Investigation is incomplete')
    packet=read(plan['packet']);value=assess_findings(read(author['output']),packet)
    assessment=root/'control/needs'/investigation_id/'source-assessment.json';write(assessment,value)
    instruction='Independently verify the dossier against its evidence packet. Check every finding by zero-based index for faithful meaning, exact scope, preserved conditions, provenance and cited support. A source_check_passed:false finding is unaccepted; account for its source_check_error and never waive it. Review other findings independently rather than rejecting every answer because one has a defect. Review/approval identity metadata is PR context, not a code-behaviour observation. Never require full-solution completeness or speculate about deployment. Return one supported|defect verdict with reason per finding index. Do not repair or expand it.'
    schema={'reviews':[{'index':0,'verdict':'supported|defect','reason':'specific evidence reason'}]}
    if packet.get('spec_check'):
        instruction+=' Also return comparisons with one indexed supported|defect verdict per specification_comparisons item. Check both cited positions, document authority/relevance, explicit uncertainty and required human review. No documentation is not agreement. An empty comparison list needs no invented verdict.'
        schema['comparisons']=[{'index':0,'verdict':'supported|defect','reason':'both positions, authority and uncertainty'}]
    check=task(root,'need_check_'+investigation_id,instruction,[root/'control/needs'/investigation_id/'evidence.json',assessment,contained(root,author['output'])],schema)
    write(root/'control/needs'/investigation_id/'review.json',check);return check


def valid_id(value):
    if not re.fullmatch('[a-f0-9]{20}',value):raise ValueError('Invalid investigation ID')
    return value


def finish(data,job_id,investigation_id):
    root,job=jobs.job_root(data,job_id);folder=root/'control/needs'/valid_id(investigation_id)
    plan=read(folder/'plan.json');check=read(folder/'review.json')
    if not review.task_state(data,job_id,check['output'])['completed']:raise ValueError('Dossier review incomplete')
    author=review.attest_review_transport(root,plan['task']);reviewer=review.attest_review_transport(root,check)
    if author['spawn_id']==reviewer['spawn_id']:raise ValueError('Reviewer must be independent')
    packet=read(plan['packet']);value=assess_findings(read(plan['task']['output']),packet);verdicts=read(check['output'])['reviews']
    if len(verdicts)!=len(value['findings']) or {v['index'] for v in verdicts}!=set(range(len(value['findings']))):raise ValueError('Review omitted or duplicated findings')
    for index,finding in enumerate(value['findings']):
        verdict=next(v for v in verdicts if v['index']==index)
        if verdict['verdict'] not in ('supported','defect') or not verdict.get('reason'):raise ValueError('Invalid review verdict')
        finding['review']=verdict
        finding['usable']=finding['source_check_passed'] and verdict['verdict']=='supported'
    comparisons=value.get('specification_comparisons',[]) if packet.get('spec_check') else []
    if packet.get('spec_check'):
        reviews=read(check['output']).get('comparisons',[])
        if len(reviews)!=len(comparisons) or {v['index'] for v in reviews}!=set(range(len(comparisons))):raise ValueError('Specification review omitted or duplicated comparisons')
        for index,item in enumerate(comparisons):
            verdict=next(v for v in reviews if v['index']==index)
            if verdict.get('verdict') not in ('supported','defect') or not verdict.get('reason'):raise ValueError('Invalid specification review verdict')
            item.update(review=verdict,usable=item['source_check_passed'] and verdict['verdict']=='supported')
    result=dict(value,packet=packet,author=author,reviewer=reviewer,independent_review_passed=bool(value['findings']) and all(f['usable'] for f in value['findings']) and all(c['usable'] for c in comparisons))
    output=root/'outputs/needs'/investigation_id;write(output/'dossier.json',result)
    esc=lambda x:html.escape(str(x));cards=[]
    labels={'today':'How it works today','impact':'What a change could touch','defect':'Possible explanation to test','who-to-ask':'Who to ask','limits':'What remains uncertain'}
    for f in value['findings']:
        ids=f.get('evidence_ids',[]);ids=ids if isinstance(ids,list) else []
        links=' '.join('<a href="'+esc(packet['evidence'][i]['uri'])+'">'+esc(i)+'</a>' for i in ids if isinstance(i,str) and i in packet['evidence'])
        warning='' if f['usable'] else '<p style="color:#ffb7b7"><b>Unaccepted finding.</b> '+esc(f.get('source_check_error') or f['review']['reason'])+'</p>'
        cards.append('<article><small>'+esc(str(f.get('provenance','invalid'))+' · review '+f['review']['verdict'])+'</small><h2>'+esc(labels.get(str(f.get('section')),'Unaccepted finding'))+'</h2>'+warning+'<p>'+esc(f.get('statement','No valid statement supplied.'))+'</p><p>'+esc(f.get('limitations',''))+'</p><details><summary>Evidence and review</summary><p>'+links+'</p><p>'+esc(f['review']['reason'])+'</p></details></article>')
    for c in comparisons:
        warning='' if c['usable'] else '<p style="color:#ffb7b7">Unaccepted comparison: '+esc(c.get('source_check_error') or c['review']['reason'])+'</p>'
        ids=[i for key in ('code_evidence_ids','document_evidence_ids') for i in (c.get(key) if isinstance(c.get(key),list) else [])]
        links=' '.join('<a href="'+esc(packet['evidence'][i]['uri'])+'">'+esc(i)+'</a>' for i in ids if isinstance(i,str) and i in packet['evidence'])
        cards.append('<article><h2>Specification counter-check — human review required</h2>'+warning+'<p><b>Code position:</b> '+esc(c.get('code_position','Unknown'))+'</p><p><b>Document position:</b> '+esc(c.get('document_position','Unknown'))+'</p><p>'+esc(c.get('classification','unknown'))+': '+esc(c.get('reason',''))+'</p><p>'+links+'</p></article>')
    spec_message='Specification counter-check requested; no agreement is implied by missing evidence. Comparisons require human review.' if packet.get('spec_check') else 'Specification comparison: off.'
    (output/'report.html').write_text('<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>Need investigation</title><style>body{background:#101b2c;color:#edf3fc;font:16px/1.6 system-ui;max-width:1000px;margin:auto;padding:28px}article,header{background:#192b40;border:1px solid #3b536b;padding:22px;border-radius:14px;margin:16px 0}a{color:#9ce8d5;overflow-wrap:anywhere}h2{font-size:20px}small{color:#eac68e}</style><header><h1>'+esc(job['name'])+' — need investigation</h1><p>'+('FICTITIOUS SCENARIO — ' if packet['fictitious'] else '')+esc(packet['need'])+'</p><p>'+esc(value['summary'])+'</p><p>'+esc(spec_message)+' Pinned code observations do not prove deployed behaviour.</p></header>'+''.join(cards)+'<article><h2>Remaining gaps</h2><pre>'+esc(json.dumps(packet['gaps'],indent=2))+'</pre></article></html>')
    receipt=dict(id=investigation_id,report='outputs/needs/'+investigation_id+'/report.html',json='outputs/needs/'+investigation_id+'/dossier.json',independent_review_passed=result['independent_review_passed'],findings=len(value['findings']),usable_findings=sum(f['usable'] for f in value['findings']),source_check_failures=sum(not f['source_check_passed'] for f in value['findings']))
    receipt['source_check_failures']+=sum(not c['source_check_passed'] for c in comparisons)
    receipt['specification_check']=dict(requested=bool(packet.get('spec_check')),comparisons=len(comparisons),usable_comparisons=sum(c['usable'] for c in comparisons),human_review_required=bool(comparisons))
    write(root/'outputs/need-current.json',receipt);return receipt
