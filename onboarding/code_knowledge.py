"""Code-only architecture and language/repository practice passes, independent of spec."""
import html
import json
import re
import shutil
import subprocess
from pathlib import Path
import networkx as nx
from . import jobs,review,practices
from .common import read,write,digest,contained,command,now
from .v2_tasks import task


def prepare(data,job_id,capability):
    if capability not in ('architecture','practices'):raise ValueError('Unknown code capability')
    import fcntl
    root,_=jobs.job_root(data,job_id);lock=root/'control'/('prepare-'+capability+'.lock');lock.parent.mkdir(parents=True,exist_ok=True)
    with lock.open('a') as stream:
        fcntl.flock(stream,fcntl.LOCK_EX)
        return _prepare(data,job_id,capability)


def _prepare(data,job_id,capability):
    root,job=jobs.job_root(data,job_id);cap=read(root/'evidence/capture.json')
    if capability=='architecture':write(root/'control/code-dfd-option.json',dict(enabled=True,source='explicit-code-extraction',job_id=job_id))
    identifier=digest(json.dumps([capability,cap['baselines'],'v3-code-dfd' if capability=='architecture' else 'v2-code-1'],sort_keys=True).encode())[:20]
    folder=root/'control/code-knowledge'/identifier;path=folder/'plan.json'
    if path.exists():return read(path)
    tasks=[];review_manifest=None;retained=[]
    if capability=='practices':
        from . import practice_reviews
        manifest_path=root/'outputs/practice-review-capture.json'
        if manifest_path.exists():review_manifest=read(manifest_path)
        else:
            from .history import load
            from .history_api import GitHub
            graph,_=load(root);selections=[]
            for repository in sorted(cap['baselines']):
                needs=[d for _,d in graph.nodes(data=True) if d.get('kind')=='need' and d['repository']==repository]
                if needs:
                    selected=max(needs,key=lambda n:n['merged_at']);selections.append(dict(repository=repository,number=selected['pr_number']))
            selections=job['config'].get('practice_review_prs') or selections[:10]
            if selections:review_manifest=practice_reviews.capture_prs(root,cap['baselines'],selections,fetcher=GitHub(root).get)
    for repository,baseline in cap['baselines'].items():
        index=digest(repository.encode())[:12];tree=contained(root,baseline['local_path'])
        if command(['git','rev-parse','HEAD'],cwd=tree).strip()!=baseline['commit'] or command(['git','status','--porcelain','--untracked-files=no'],cwd=tree).strip():raise ValueError('Code knowledge needs a clean captured baseline: '+repository)
        if capability=='architecture' and job.get('update'):
            reused=retained_repository(data,job,repository,baseline)
            if reused:
                retained.append(reused);continue
        inventory=command(['git','ls-tree','-r','--name-only',baseline['commit']],cwd=tree).splitlines()
        packet=dict(repository=repository,baseline=baseline,local_repository=str(tree),paths=inventory,solution_boundary=job['boundary'])
        inputs=[folder/(index+'.json'),root/'evidence/capture.json']
        if capability=='practices':
            candidates=practices.candidates(root,{repository:baseline});packet['candidates']=candidates
            if review_manifest:
                refs=[ref for ref in review_manifest['snapshots'] if ref['repository']==repository]
                packet['review_snapshots']=refs;packet['review_capture_limits']=review_manifest['boundary']
                inputs += [contained(root,ref['local_path']) for ref in refs]
                packet['review_candidates']=[c for c in practice_reviews.candidates(root,review_manifest) if c['repository']==repository]
            instructions=practices.INSTRUCTIONS+' V2: Every established practice, including a review-derived decision, needs at least THREE distinct real pinned code citation locations plus a canonical example. Search all listed languages and categories. No quota; return scoped gaps where no consistent practice is established. Inspect surrounding code rather than treating scan hits as rules. Categories include logging, error handling/exposure, security, resource management, concurrency, testing, API and naming. Assign language/repository/solution scope conservatively. Keep currency enforce/follow-when-touching/legacy-observed-do-not-change. Retain observed contradictions and exceptions. This is a full configured-repository pass, not the old eight-item trial.'
            schema=dict(practices.TASK_SCHEMA,gaps=[{'category':'searched category','reason':'no established convention or unexamined area','searched_paths':['actual examined path']}])
        else:
            # Code tasks receive only their repository packet, never the captured documents.
            inputs=inputs[:1]
            from .runner import EXTRACTION_SCHEMA
            instructions='Build a CODE-DERIVED architecture and data-flow view for this pinned repository only. Read actual entry points, configuration, caller chains and storage/message interactions. Nodes are processes, external entities or data stores; edges must be actual data exchanges with payload meaning, never state-machine control transitions, call hierarchy or invented connectivity. Cite exact baseline code lines for every claim and link nodes/edges through claim_ids. Do not consult specs or compare intended behaviour. Explain opaque domain labels in plain English only when code/docs define them; otherwise retain an explicit terminology gap. Static evidence never proves deployed behaviour. Record paths examined and unexamined limitations in document.metadata. Empty repository or no evidenced flow is a valid scoped result.'
            schema=EXTRACTION_SCHEMA
        instructions+=' Prefix every claim and practice ID with '+index+': to keep repository identities distinct.'
        write(inputs[0],packet);tasks.append(task(root,'code_'+capability+'_'+identifier+'_'+index,instructions,inputs,schema))
    git_ids={s['id'] for s in job['sources'] if s['type']=='git'}
    plan=dict(id=identifier,capability=capability,tasks=tasks,retained=retained,created_at=now(),source_gaps=[g for g in cap['gaps'] if g.get('source_id') in git_ids]);write(path,plan);return plan


def retained_repository(data,job,repository,baseline):
    """Reuse authenticated semantic review only at an identical pinned commit."""
    prior=Path(job['update']['parent_workspace']);pointer=prior/'outputs/architecture-current.json'
    if not pointer.exists():return None
    publication=read(pointer)
    if publication.get('reuse_origin_job_id'):prior,_=jobs.job_root(data,publication['reuse_origin_job_id'])
    planpath=prior/'control/code-knowledge'/valid_id(publication['id'])/'plan.json'
    if not planpath.exists():return None
    plan=read(planpath);candidates=list(plan.get('retained',[]))
    for author in plan['tasks']:
        packet=read(author['inputs'][0]);check=prior/'control/tasks'/('code_check_'+digest(author['name'].encode())[:20]+'.json')
        if packet.get('repository')==repository and packet.get('baseline',{}).get('commit')==baseline['commit'] and check.exists():
            candidates.append(dict(repository=repository,commit=baseline['commit'],origin_root=str(prior),author=author,reviewer=read(check)))
    for value in candidates:
        if value['repository']!=repository or value['commit']!=baseline['commit']:continue
        try:
            origin=Path(value['origin_root']);a=review.attest_review_transport(origin,value['author']);b=review.attest_review_transport(origin,value['reviewer']);verdict=read(value['reviewer']['output'])
            if a['spawn_id']!=b['spawn_id'] and verdict.get('passed') is True and not verdict.get('findings'):return value
        except (ValueError,KeyError,OSError,TypeError):continue
    return None


def valid_id(value):
    if not re.fullmatch('[a-f0-9]{20}',value):raise ValueError('Invalid capability ID')
    return value


def review_tasks(data,job_id,plan_id):
    root,_=jobs.job_root(data,job_id);plan=read(root/'control/code-knowledge'/valid_id(plan_id)/'plan.json');tasks=[]
    for author in plan['tasks']:
        if not review.task_state(data,job_id,author['output'])['completed']:continue
        instructions='Independently verify this code-only extraction against the pinned repository and capture. Check each claim/practice for actual cited meaning, preserved conditions, scope and evidence. For architecture reject control-flow transitions posing as data exchanges. For practices verify THREE distinct code locations, canonical example, rationale/exceptions, currency and applicability. No new requirements or endless expansion; identify concrete defects in assigned output. Return passed boolean, findings strings and examined_scope strings. Honest empty/partial scope is acceptable but must remain explicit.'
        tasks.append(task(root,'code_check_'+digest(author['name'].encode())[:20],instructions,[contained(root,author['output'])]+[Path(p) for p in author['inputs']],dict(passed=False,findings=['concrete defects only'],examined_scope=['paths checked'])))
    write(root/'control/code-knowledge'/plan_id/'reviews.json',tasks);return tasks


def finish(data,job_id,plan_id,publish=True):
    root,job=jobs.job_root(data,job_id);folder=root/'control/code-knowledge'/valid_id(plan_id);plan=read(folder/'plan.json');checks=read(folder/'reviews.json');cap=read(root/'evidence/capture.json');transports=[];accepted=[];gaps=list(plan['source_gaps'])
    indexed={c['name']:c for c in checks}
    expected={'code_check_'+digest(a['name'].encode())[:20] for a in plan['tasks']}
    if len(indexed)!=len(checks) or not set(indexed)<=expected:raise ValueError('Invalid code review assignment')
    for retained in plan.get('retained',[]):
        origin=Path(retained['origin_root']);a=review.attest_review_transport(origin,retained['author']);b=review.attest_review_transport(origin,retained['reviewer']);verdict=read(retained['reviewer']['output'])
        if cap['baselines'][retained['repository']]['commit']!=retained['commit'] or a['spawn_id']==b['spawn_id'] or verdict.get('passed') is not True or verdict.get('findings'):raise ValueError('Retained repository review is stale or unverified')
        from .source_binding import bind
        value,_=bind(root,read(retained['author']['output']),cap)
        if any(s.get('repository')!=retained['repository'] for c in value['claims'] for s in c['sources']):raise ValueError('Retained repository output crosses scope')
        accepted.append(value);transports.append(dict(author=a,reviewer=b,reused_at_commit=retained['commit'],origin_root=str(origin)))
    for author in plan['tasks']:
        check=indexed.get('code_check_'+digest(author['name'].encode())[:20])
        if not check or not review.task_state(data,job_id,check['output'])['completed']:
            gaps.append(dict(owner='solution-owner',task=author['name'],reason='Author or independent review did not complete; completed repository results are retained.'));continue
        a=review.attest_review_transport(root,author);b=review.attest_review_transport(root,check)
        if a['spawn_id']==b['spawn_id']:raise ValueError('Code reviewer must be independent')
        verdict=read(check['output']);value=read(author['output']);transports.append(dict(author=a,reviewer=b,verdict=verdict))
        if verdict.get('passed') is not True or verdict.get('findings'):
            gaps.append(dict(owner='solution-owner',task=author['name'],reason='Independent review defects',findings=verdict.get('findings',[])));continue
        if plan['capability']=='architecture':
            try:
                from .source_binding import bind
                value,_=bind(root,value,cap)
                repository=read(author['inputs'][0])['repository']
                if any(s.get('repository')!=repository for c in value['claims'] for s in c.get('sources',[])):raise ValueError('Repository extraction cites a foreign repository')
            except (ValueError,KeyError,TypeError,OSError,RuntimeError) as exc:
                gaps.append(dict(owner='solution-owner',task=author['name'],reason='Repository scope verification failed: '+str(exc)));continue
        accepted.append(value)
    output=root/'outputs'/plan['capability']/(plan_id+'-canonical-v2' if plan['capability']=='practices' else plan_id)
    if plan['capability']=='practices':
        entries=[];seen=set()
        # V2 requires recurrence for established entries even if one review decision is persuasive.
        for value in accepted:
            for e in value['entries']:
                try:
                    if e['id'] in seen:raise ValueError('Duplicate practice identity')
                    seen.add(e['id'])
                    if len({(s['repository'],s['commit'],s['path'],s['line_start'],s['line_end']) for s in e.get('sources',[])})<3:e['review_status']='weak-observation-not-established'
                    practices.validate([e],root,cap['records'],cap['baselines'],str(folder/'source-checks-v2'/digest(e['id'].encode())[:16]),canonical_policy='verified-example')
                    entries.append(e)
                except (ValueError,KeyError,TypeError,OSError,RuntimeError) as exc:
                    gaps.append(dict(owner='solution-owner',practice=e.get('id'),reason='Practice source validation failed: '+str(exc),submitted_entry=e))
        result=practices.validate(entries,root,cap['records'],cap['baselines'],str(output),canonical_policy='verified-example')
        gaps += [g for v in accepted for g in v.get('gaps',[])]
        result.update(coverage_complete=not gaps,configured_repositories=list(cap['baselines']),gaps=gaps,transports=transports)
        write(output/'practices.json',result)
    else:
        from .source_binding import bind
        from .evidence import verify_claims
        graph=nx.MultiDiGraph();claims={}
        verified=[]
        for value in accepted:
            try:
                value,_=bind(root,value,cap);own={c['id']:c for c in value['claims']}
                if len(own)!=len(value['claims']):raise ValueError('Duplicate architecture claim ID')
                if any(c.get('status')!='supported' or not c.get('sources') or any(not s.get('repository') or not s.get('path') or 'line_start' not in s for s in c['sources']) for c in own.values()):raise ValueError('Architecture needs supported pinned code claims')
                report=verify_claims(own,root,cap['records'],cap['baselines'])
                if not report['passed']:raise ValueError(str(report['errors']))
                verified.append(value)
            except (ValueError,KeyError,TypeError,OSError,RuntimeError) as exc:gaps.append(dict(owner='solution-owner',reason='Architecture source verification failed: '+str(exc)))
        for index,value in enumerate(verified):
            own={c['id']:c for c in value['claims']}
            if set(claims)&set(own):raise ValueError('Duplicate architecture claim ID')
            claims.update(own)
            repository=next(iter({s['repository'] for c in own.values() for s in c['sources']}),str(index))
            mapping={n['id']:digest(repository.encode())[:12]+':'+n['id'] for n in value['document']['nodes']}
            for n in value['document']['nodes']:
                if n.get('kind') not in ('process','entity','store'):raise ValueError('Invalid data-flow node kind')
                if not n.get('claim_ids') or not set(n['claim_ids'])<=set(own):raise ValueError('Architecture node has no owned claims')
                repositories={s['repository'] for c in n['claim_ids'] for s in own[c]['sources']}
                if len(repositories)!=1:raise ValueError('Repository extraction node must have one repository')
                graph.add_node(mapping[n['id']],**dict(n,repository=next(iter(repositories))))
            for edge in value['document']['edges']:
                if not edge.get('claim_ids') or not set(edge['claim_ids'])<=set(own):raise ValueError('Architecture exchange has no owned claims')
                graph.add_edge(mapping[edge['source']],mapping[edge['destination']],key=edge['id'],**edge)
            metadata=value['document'].get('metadata',{})
            if metadata.get('remaining_in_scope_gaps') or metadata.get('extraction_complete') is False:gaps.append(dict(owner='solution-owner',reason='Architecture extraction remains partial',metadata=metadata))
        graph.graph.update(claims=claims,baselines=cap['baselines'],gaps=gaps,source='static pinned code; deployed behaviour unverified')
        write(output/'architecture.json',nx.node_link_data(graph,edges='edges'))
        ids={n:'n'+str(i) for i,n in enumerate(graph)};dot=['digraph Code {rankdir=LR; node [shape=box];']
        dot += [ids[n]+' [label='+json.dumps(d.get('label',n))+'];' for n,d in graph.nodes(data=True)]
        dot += [ids[u]+' -> '+ids[v]+' [label='+json.dumps(d['label'])+'];' for u,v,d in graph.edges(data=True)];dot+=['}']
        text='\n'.join(dot);(output/'architecture.dot').write_text(text)
        cmd=['dot','-Tsvg'] if shutil.which('dot') else ['node',str(Path(__file__).parent/'render.mjs')]
        svg=subprocess.run(cmd,input=text,text=True,capture_output=True,timeout=90,check=True).stdout;(output/'architecture.svg').write_text(svg)
        lines=['# Code-derived architecture','',job['name'],'','Static code only. Specification comparison is off; deployed behaviour remains unverified.','']
        for c in claims.values():
            lines += ['- '+c['statement']+' '+ ' '.join('['+s.get('path','source')+']('+s['uri']+')' for s in c['sources'])]
        (output/'architecture.md').write_text('\n'.join(lines))
        result=dict(nodes=len(graph),edges=graph.number_of_edges(),gaps=gaps,transports=transports)
    receipt=dict(id=plan_id,capability=plan['capability'],directory=str(output.relative_to(root)),gaps=gaps,reviewed_tasks=len(accepted),total_tasks=len(plan['tasks'])+len(plan.get('retained',[])),reused_repositories=len(plan.get('retained',[])))
    if plan['capability']=='architecture':write(folder/'repository-result.json',receipt)
    if publish:write(root/'outputs'/(plan['capability']+'-current.json'),receipt)
    if publish:write(root/'guidance'/(plan['capability']+'.json'),dict(receipt,baselines={r:b['commit'] for r,b in cap['baselines'].items()},instruction='Fetch applicable scoped knowledge on demand. Read gaps and currency before using it as a checklist. Static code does not prove deployed behaviour.'))
    return receipt
