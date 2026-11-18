"""Isolated synchronous runner; gateway calls it through bounded subprocesses."""
import json
from concurrent.futures import ThreadPoolExecutor,as_completed
from pathlib import Path
from .common import read,write,contained,now
from . import jobs,model,practices
from .adapters import Adapter
from .triage import classify
from .evidence import verify_claims
from .graphlib.connectivity import connectivity_report

EXTRACTION_SCHEMA={'claims':[{'id':'graph:claim-id','statement':'exact scoped fact','status':'supported|inferred|unknown','owner':'actual responsible role','sources':[{'source_id':'captured source ID','uri':'actual source locator URL/path','version':'captured page version or full commit','locator':'heading/paragraph or symbol','retrieved_at':'captured ISO time','excerpt':'exact LOCAL source excerpt','repository':'code only: canonical repository locator','commit':'code only: full baseline SHA','path':'code only: relative path','symbol':'code only: actual symbol','line_start':1,'line_end':1}]}],'document':{'nodes':[{'id':'stable-short-id','kind':'process|entity|store','label':'evidence-backed name','status':'supported|inferred|unknown','claim_ids':['graph:claim-id'],'parent_process':None}],'edges':[{'id':'flow-id','source':'existing-node','destination':'existing-node','label':'supported payload/meaning','claim_ids':['graph:claim-id']}],'metadata':{}},'orphan_allowlist':{'fully-namespaced-node':'Only expected external dependency; exact evidence-based scope reason'}}


def validate_triage(task,value,allow_incomplete=False):
    if not task['name'].startswith(('intended_','repo_')): return
    metadata=value.get('document',{}).get('metadata',{})
    if not allow_incomplete and (any(metadata.get(key) is False for key in ('assessment_complete','extraction_complete')) or metadata.get('remaining_in_scope_gaps')):
        raise ValueError('Explicitly incomplete extraction requires scoped reassessment: '+task['name'])
    if not task['name'].startswith('intended_'): return
    from .triage import TYPES
    expected={r['sha256'] for r in read(task['inputs'][0])}
    updates=value.get('triage_updates',[])
    if {u['sha256'] for u in updates}!=expected or len(updates)!=len(expected):
        raise ValueError('Every shard document requires exactly one triage update: '+task['name'])
    for u in updates:
        if u.get('type') not in TYPES or not u.get('reason') or not u.get('authority') or u.get('relevance') not in ('in-scope','evidenced-boundary-dependency','dependency-context','unrelated','unresolved') or not u.get('relevance_reason'):
            raise ValueError('Incomplete document type/authority/relevance triage: '+task['name'])

def capture_job(data,identifier):
    import fcntl
    root,_=jobs.job_root(data,identifier);lock=root/'control/capture.lock';lock.parent.mkdir(parents=True,exist_ok=True)
    with lock.open('a') as stream:
        fcntl.flock(stream,fcntl.LOCK_EX)
        return _capture_job(data,identifier)


def _capture_job(data,identifier):
    root,job=jobs.job_root(data,identifier)
    if (root/'evidence/capture.json').exists(): return read(root/'evidence/capture.json')
    jobs.event(data,job,'access-audit','Reading actual sources through existing authorised routes',5)
    records=[];baselines={};register=[];coverage=[];gaps=[]
    # Independent sources capture concurrently with bounded I/O; output files are content-addressed.
    def one(source):
        adapter=Adapter(source,root);audit=adapter.audit()
        if audit['access_state']!='reachable': return audit,[],None
        try: rec,cover=adapter.capture();return audit,rec,cover
        except Exception as e:
            audit['capture_error_type']=type(e).__name__;audit['capture_error']=str(e)[:500]
            return audit,[],None
    with ThreadPoolExecutor(max_workers=4) as pool:
        futures={pool.submit(one,s):s for s in job['sources']}
        for future in as_completed(futures):
            source=futures[future];audit,rec,cover=future.result();register.append(audit);records.extend(rec)
            if cover:
                coverage.append(dict(cover,source_id=source['id']))
                if source['type']=='git' and not cover.get('empty_repository'): baselines[source['location']]=cover
                if not cover.get('complete'): gaps.append({'source_id':source['id'],'owner':source['owner'],'impact':'Incomplete capture','next_evidence':'Successful retrieval for failed inventory entries','diagnostics':cover})
                if cover.get('attachments') and cover['attachments'].startswith('not captured'): gaps.append({'source_id':source['id'],'owner':source['owner'],'impact':'Attachment-dependent facts remain unknown','next_evidence':'Capture relevant attachments through approved connection'})
            else: gaps.append({'source_id':source['id'],'owner':source['owner'],'impact':'Source capture unavailable','next_evidence':audit.get('attempts',[{}])[-1].get('next_human_action','Resolve recorded capture failure'),'diagnostics':audit})
    triage=[classify(r,root) for r in records]
    capture={'records':records,'baselines':baselines,'coverage':coverage,'source_register':register,'triage':triage,'gaps':gaps,'captured_at':now()}
    write(root/'evidence/capture.json',capture);write(root/'evidence/sources.json',register);write(root/'evidence/space-index.json',triage)
    job['sources']=register;job['gaps']=gaps;job['limitations']+=['Source class not supplied: '+t for t in jobs.SOURCE_TYPES if t not in {s['type'] for s in register}]
    jobs.event(data,job,'capture','Captured '+str(len(records))+' documents; pinned '+str(len(baselines))+' repositories',25)
    return capture

def extraction_tasks(data,identifier):
    root,job=jobs.job_root(data,identifier)
    saved=root/'control/extraction-tasks.json'
    # A resumed run must retain the inputs bound to existing analyst receipts.
    if saved.exists(): return read(saved)
    cap=read(root/'evidence/capture.json');tasks=[];groups={}
    for record in cap['triage']:
        key=str(record.get('ancestors',[record['source_id']])[0] if record.get('ancestors') else record['source_id']);groups.setdefault(key,[]).append(record)
    # Keep complete per-document triage within a bounded analyst output.
    groups={key+' / '+str(start//30+1):records[start:start+30] for key,records in groups.items() for start in range(0,len(records),30)}
    for i,(group,records) in enumerate(groups.items()):
        name='intended_'+str(i+1)
        index=root/'evidence/shards'/(name+'.json');write(index,records)
        tasks.append(jobs.task(root,name,'Build an independent intended DFD from this ancestor/folder subtree. Read every document requiring ambiguous triage; return one triage update for each supplied document, retaining reasons and uncertainty. Record solution relevance separately from document type/authority: in-scope, evidenced-boundary-dependency, dependency-context, unrelated, or unresolved; supply a local-evidence reason. Broad team-space membership is not solution relevance. Only in-scope and explicitly evidenced boundary exchanges enter the solution DFD. Retain justified dependency context with citations in document metadata, not as solution topology. Documentation only: never use code as intended evidence. Preserve qualified authority; meetings/proposals are context. Cite exact page versions and excerpts. Do not invent flows to satisfy topology. Empty/unsupported scope must remain shard-scoped unknown. Return triage_updates keyed by sha256 as well as extraction.',[str(index)],name+'.json',dict(EXTRACTION_SCHEMA,triage_updates=[{'sha256':'captured-document-sha','type':'one allowed triage type','reason':'local evidence reason','authority':'qualified authority','relevance':'in-scope|evidenced-boundary-dependency|dependency-context|unrelated|unresolved','relevance_reason':'specific local evidence and boundary reasoning','uncertainty':False}])))
    for i,(repo,baseline) in enumerate(cap['baselines'].items()):
        name='repo_'+str(i+1);tasks.append(jobs.task(root,name,'Build IMPLEMENTED DFD for ONLY this pinned repository. Do not read documentation or another repo as implementation proof. Every code-derived citation must use the exact full baseline commit, symbol and ordered lines plus exact excerpt/hash. Similar names never establish cross-repository equivalence.',[str(root/'evidence/capture.json'),str(contained(root,baseline['local_path']))],name+'.json',EXTRACTION_SCHEMA))
    if cap['baselines']:
        candidates=practices.candidates(root,cap['baselines']);write(root/'outputs/practices-candidates.json',candidates)
        inputs=[str(root/'outputs/practices-candidates.json'),str(root/'evidence/capture.json')]
        selections=job.get('config',{}).get('practice_review_prs')
        if selections:
            from . import practice_reviews
            manifest=practice_reviews.capture_prs(root,cap['baselines'],selections)
            review_path=root/'outputs/practice-review-candidates.json'
            write(review_path,practice_reviews.candidates(root,manifest))
            inputs += [str(review_path)]+[str(contained(root,r['local_path'])) for r in manifest['snapshots']]
        tasks.append(jobs.task(root,'practices',practices.INSTRUCTIONS,inputs,'practices.json',practices.TASK_SCHEMA))
    write(root/'control/extraction-tasks.json',tasks);return tasks

def primary(data,identifier):
    root,job=jobs.job_root(data,identifier);cap=read(root/'evidence/capture.json');tasks=read(root/'control/extraction-tasks.json');proposals=[];claims={};repo_parts=[];doc_parts=[]
    from .capture_history import preserve
    from .dependency_revision import checkpoint
    dependency_checkpoint=checkpoint(root)
    from .review_reuse import preserve as preserve_reviews
    preserve_reviews(root)
    preserve(root)
    from .reviewed_activation import overlays
    reviewed=overlays(root)
    # Preserve capture metadata even when an analyst only updates document type.
    for record in cap['triage']:
        record['triage']['archived']=classify(record,root)['triage']['archived']
    for t in tasks:
        if t['name']=='practices': continue
        name=t['name'];value=reviewed[name] if name in reviewed else read(t['output'])
        validate_triage(t,value,allow_incomplete=bool(reviewed))
        for claim in value['claims']:
            if claim['id'] in claims: raise ValueError('Duplicate claim identity across shards')
            claims[claim['id']]=claim
        proposal={'descriptor':model.descriptor(name,orphan_allowlist=value.get('orphan_allowlist',{})),'document':value['document']}
        (repo_parts if name.startswith('repo_') else doc_parts).append(proposal)
        for update in value.get('triage_updates',[]):
            for r in cap['triage']:
                if r['sha256']==update['sha256']: r['triage'].update(update,llm_required=bool(update.get('uncertainty')))
    if doc_parts: proposals.extend(doc_parts);proposals.append(model.aggregate(doc_parts,name='intended'))
    if repo_parts: proposals.extend(repo_parts);proposals.append(model.aggregate(repo_parts,name='implemented'))
    if not proposals: raise ValueError('No captured evidence supports primary graph analysis')
    verification=verify_claims(claims,root,cap['records'],cap['baselines']);write(root/'outputs/counter-verification.json',verification)
    if not verification['passed']: raise ValueError('Local source counter-verification failed; see outputs/counter-verification.json')
    write(root/'evidence/space-index.json',cap['triage'])
    store=model.build(root,proposals,claims,cap['baselines']);write(root/'control/primary-proposals.json',proposals);write(root/'evidence/claims.json',{'claims':list(claims.values())})
    if (root/'proposals/practices.json').exists(): practices.validate(read(root/'proposals/practices.json')['entries'],root,cap['records'],cap['baselines'])
    else: practices.validate([],root,cap['records'],cap['baselines'])
    if not doc_parts or not repo_parts:
        job['gaps'].append({'owner':'solution-owner','impact':'Cross-source reconciliation unavailable','next_evidence':'Supply and retrieve both intended documentation and implemented code'})
        jobs.save(data,job);return []
    instruction='Compare scoped intended and implemented claims in the LOCAL candidate graph. Reconcile shard-scoped unknowns with positive evidence in other shards without deleting real attachment gaps. Do not merge identities or infer equivalence by similar names. Use canonical many-to-many links with an explicit correspondences list of {source,target,claim_ids,reason} for ONLY evidenced facet-specific pairs. Never infer the Cartesian product of reference sets. Every referenced endpoint must participate in an explicit pair; split unrelated facets into separate canonical records. One-sided findings have correspondences:[] and empty counterpart sets with bounded inspected search scope. Never equate an external service/store to its local caller. Classifications aligned|partial|undocumented|specified-not-found|conflicting|unknown (long aliases accepted). Each non-aligned needs owner, impact, next_evidence; scope on every link. claim_ids reference existing claims only. source_refs and target_refs must resolve existing fully namespaced primary objects. Do not add null/fake endpoints.'
    t=jobs.task(root,'reconciliation',instruction,[str(root/'graph/candidate.json'),str(root/'evidence/claims.json'),str(root/'evidence/capture.json')],'reconciliation.json',{'document':{'links':[{'id':'canonical-id','label':'scoped comparison','classification':'unknown','source_refs':['intended:actual-id'],'target_refs':['implemented:actual-id'],'correspondences':[{'source':'intended:actual-id','target':'implemented:actual-id','claim_ids':['actual-claim-id'],'reason':'evidence supports this exact facet pairing'}],'claim_ids':['actual-claim-id'],'scope':'exact compared facet and bounded source search','owner':'actual role','impact':'recorded impact','next_evidence':'specific evidence needed'}]}})
    from .reconciliation import tasks as bounded_tasks
    return bounded_tasks(root,t,dependency_checkpoint)

def require_complete_extractions(root):
    """Candidate staging never removes the original-scope acceptance barrier."""
    from .reviewed_activation import overlays
    projected=overlays(root)
    for task in read(Path(root)/'control/extraction-tasks.json'):
        value=projected[task['name']] if task['name'] in projected else read(task['output'])
        validate_triage(task,value)


def finalize(data,identifier):
    root,job=jobs.job_root(data,identifier)
    if (root/'graph/snapshot.json').exists(): return read(root/'graph/snapshot.json')
    require_complete_extractions(root)
    cap=read(root/'evidence/capture.json');proposals=read(root/'control/primary-proposals.json');claims={c['id']:c for c in read(root/'evidence/claims.json')['claims']}
    reconciliation=root/'proposals/reconciliation.json'
    if reconciliation.exists(): proposals.append(model.trace_proposal(read(reconciliation)))
    verification=verify_claims(claims,root,cap['records'],cap['baselines']);store=model.build(root,proposals,claims,cap['baselines'])
    validation=connectivity_report(store);write(root/'outputs/validation.json',validation)
    flagged=[]
    for graph in store.names('traceability'):
        for link in store.graphs[graph].graph['links'].values():
            if link['classification']!='aligned': flagged.append({'graph':graph,'id':link['id'],'classification':link['classification'],'owner':link['owner'],'next_evidence':link['next_evidence']})
    write(root/'outputs/flagged-items.json',flagged)
    from .review import verify_review
    verify_review(data,identifier)
    snapshot=model.accept(root,store,verification)
    from .graphlib.cypher import export_index
    index=export_index(root/'graph/graph.json',root/'graph/index/graph.kuzu');write(root/'outputs/index-rebuild.json',index)
    write(root/'outputs/acceptance.json',{'status':'partial' if job['gaps'] or flagged else 'local-pipeline-verified','snapshot':snapshot['sha256'],'owned_gaps':job['gaps'],'flagged_items':flagged,'installed_live_e2e':'not_proven','maintenance_automation':'follow-up'})
    steering=root/'guidance';steering.mkdir(exist_ok=True)
    (steering/'STEERING.md').write_text('# Job knowledge\n\nGraph: '+str(root/'graph/graph.json')+'\nSnapshot: '+snapshot['sha256']+'\nEvidence: '+str(root/'evidence/capture.json')+'\nUse intended for specification, implemented for static code. MCP tools require this job ID. Reject stale index results. Load outputs/practices.json as applicable review checklist. Missing test/task sources prove no coverage.\n')
    for repo,b in cap['baselines'].items():
        write(steering/(b['source_id']+'-practices.json'),{'repository':repo,'baseline':b['commit'],'catalogue':str(root/'outputs/practices.json'),'reviewer':'Filter by repository, language, applicability and currency before reviewing. No product steering files modified.'})
    catalogue=read(root/'outputs/practices.json')
    for language in sorted({e['language'] for e in catalogue['established']+catalogue['weak_observations']}):
        import hashlib
        write(steering/('language-'+hashlib.sha256(language.encode()).hexdigest()[:12]+'.json'),{'language':language,'catalogue':str(root/'outputs/practices.json'),'reviewer':'Load matching repository, applicability and currency; weak observations are not established rules.'})
    job['artifacts']=[{'path':str(p.relative_to(root)),'name':p.name} for folder in ['outputs','guidance','graph'] for p in (root/folder).rglob('*') if p.is_file() and p.suffix in ('.json','.md','.mmd','.svg') and p.name!='candidate.json']
    jobs.event(data,job,'complete','Local pipeline verified; installed integration and owned gaps remain explicit',100,'partial' if job['gaps'] or flagged else 'completed')
    return snapshot


def resolution_tasks(data,identifier):
    root,job=jobs.job_root(data,identifier);path=root/'proposals/reconciliation.json'
    if not path.exists(): return []
    links=read(path)['document']['links'];flagged=[x for x in links if model.LABELS.get(x['classification'],x['classification'])!='aligned']
    write(root/'outputs/flagged-items.json',flagged)
    dependency=root/'control/reconciliation-batches.json'
    if dependency.exists() and read(dependency).get('mode')=='dependency-delta-v1':
        dependency_state=read(dependency)
        affected=set(dependency_state['affected_ids'])|set(dependency_state.get('added_comparison_ids',[]))
        flagged=[x for x in flagged if x['id'] in affected]
        write(root/'outputs/flagged-items.json',flagged)
    from .resolution_reuse import prepare as reuse_resolutions
    flagged=reuse_resolutions(root,flagged)
    if not flagged:
        jobs.replace_input(root,root/'control/resolution-batches.json',[])
        return []
    manifest=root/'control/resolution-batches.json'
    result=[]
    for start in range(0,len(flagged),12):
        name=('resolutions_delta_'+read(dependency)['primary_sha256'][:12]+'_' if dependency.exists() and read(dependency).get('mode')=='dependency-delta-v1' else 'resolutions_')+__import__('hashlib').sha256(__import__('json').dumps(flagged[start:start+12],sort_keys=True).encode()).hexdigest()[:12]
        packet=root/'control/resolution-packets'/(name+'.json')
        jobs.replace_input(root,packet,flagged[start:start+12])
        result.append(jobs.task(root,name,'Resolve ONLY the recorded flagged canonical comparisons using exact LOCAL evidence. Distinguish extraction-error, identity-issue, genuine-discrepancy, explicit-unknown. Keep genuine conflicts and uncertainty with owners. Return decisions for each flagged id, reason, disposition and existing supporting claim_ids; replacement_link is optional, must keep id and cite already counter-verified claim IDs. No new claims, flows or fabricated counterpart identities.',[str(packet),str(root/'graph/candidate.json'),str(root/'evidence/capture.json')],name+'.json',{'decisions':[{'id':'flagged canonical ID','disposition':'explicit-unknown','reason':'local evidence reasoning','claim_ids':['existing claim id'],'replacement_link':None}]}))
    jobs.replace_input(root,manifest,result)
    return result


def apply_resolutions(data,identifier):
    root,job=jobs.job_root(data,identifier)
    path=root/'proposals/resolutions.json'
    manifest=root/'control/resolution-batches.json'
    if manifest.exists():
        from .review import task_state
        from .resolution_reuse import decisions as reused_decisions
        flags={x['id']:x for x in read(root/'outputs/flagged-items.json')}
        decisions=reused_decisions(root,flags)
        for task in read(manifest):
            if not task_state(data,identifier,task['output'])['completed']: raise ValueError('Resolution batch lacks completed analyst receipt')
            assigned={x['id'] for x in read(task['inputs'][0])}
            batch=read(task['output'])['decisions']
            ids=[x['id'] for x in batch]
            if len(ids)!=len(set(ids)) or set(ids)!=assigned: raise ValueError('Resolution batch omitted or changed assigned scope')
            decisions.extend(batch)
        jobs.replace_input(root,path,{'decisions':decisions})
    if not path.exists(): return {'decisions':[]}
    original=read(root/'proposals/reconciliation.json');before_links=__import__('copy').deepcopy(original['document']['links']);flags={x['id']:x for x in read(root/'outputs/flagged-items.json')}
    claims={c['id']:c for c in read(root/'evidence/claims.json')['claims']};decisions=read(path)['decisions'];seen=set()
    for d in decisions:
        if d['id'] not in flags or d['id'] in seen: raise ValueError('Resolution outside flagged scope or duplicate')
        seen.add(d['id'])
        if d.get('disposition') not in ('extraction-error','identity-issue','genuine-discrepancy','explicit-unknown') or not d.get('reason') or not d.get('claim_ids') or any(c not in claims for c in d['claim_ids']): raise ValueError('Resolution requires disposition, reason and verified claims')
        replacement=d.get('replacement_link')
        if replacement:
            if replacement['id']!=d['id']: raise ValueError('Resolution changed canonical identity')
            original['document']['links']=[replacement if x['id']==d['id'] else x for x in original['document']['links']]
    if seen!=set(flags): raise ValueError('Every flagged item needs a resolution or owned uncertainty')
    from .resolution_reuse import preserve_references
    preserve_references(before_links,original['document']['links'])
    cap=read(root/'evidence/capture.json');verified=verify_claims(claims,root,cap['records'],cap['baselines'])
    proposals=read(root/'control/primary-proposals.json')+[model.trace_proposal(original)]
    store=model.build(root,proposals,claims,cap['baselines'])
    if not verified['passed']: raise ValueError('Resolution counter-verification failed')
    dependency=root/'control/reconciliation-batches.json'
    inherited={}
    if dependency.exists() and read(dependency).get('mode')=='dependency-delta-v1':
        from .dependency_revision import validate_checkpoint
        state=read(dependency);prior=validate_checkpoint(state['checkpoint'])
        inherited={'checkpoint':state['checkpoint'],'unchanged_decisions':[d for d in prior['resolution_receipt']['decisions'] if d['id'] not in set(state['affected_ids'])]}
    jobs.replace_input(root,root/'outputs/resolution-receipt.json',{'inherited':inherited,'decisions':decisions,'counter_verification':verified,'validation':store.verify(),'semantic_review':'LLM proposal; independent review still required'})
    write(root/'proposals/reconciliation.json',original)
    return {'decisions':len(decisions),'passed':True}


def stage_candidate(data,job_id):
    root,_=jobs.job_root(data,job_id);cap=read(root/'evidence/capture.json')
    proposals=read(root/'control/primary-proposals.json')
    claims={c['id']:c for c in read(root/'evidence/claims.json')['claims']}
    path=root/'proposals/reconciliation.json'
    if path.exists():
        reconciliation=read(path)
        proposals.append(model.trace_proposal(reconciliation))
    return model.build(root,proposals,claims,cap['baselines'])
