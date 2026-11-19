"""Bounded, resumable reconciliation with immutable primary checkpoints."""
from . import native_runs
import copy
from pathlib import Path
from . import jobs, review
from .common import read, write, digest, now
from .graphlib.store import GraphStore

BATCH_SIZE=12


def tasks(root, template, dependency_checkpoint=None):
    root=Path(root)
    manifest=root/'control/reconciliation-batches.json'
    if dependency_checkpoint:
        from .dependency_revision import tasks as delta_tasks
        return delta_tasks(root,template,dependency_checkpoint)
    signature=digest((root/'graph/candidate.json').read_bytes())
    if manifest.exists() and read(manifest)['primary_sha256']==signature:
        return read(manifest)['tasks']
    if not manifest.exists() and (root/'proposals/reconciliation.json').exists(): return []
    jobs.preserve_input(root,manifest)
    checkpoint=root/'control/reconciliation-primary.json'
    jobs.replace_input(root,checkpoint,read(root/'graph/candidate.json'))
    store=GraphStore(checkpoint)
    originals=[]
    old=native_runs.receipt(root,'reconciliation')
    if old.exists():
        receipt=read(old);sid=receipt['spawn_id']
        import os
        run=Path(os.environ.get('KIROCREW_HOME',str(Path.home()/'.kiro/crew')))/'subagents'/sid
        originals.append(dict(receipt,result_sha256=digest((run/'result.txt').read_bytes()) if (run/'result.txt').exists() else None))
    refs=sorted(store.graphs['intended'])
    result=[]
    for start in range(0,len(refs),BATCH_SIZE):
        name='reconcile_intended_'+str(start//BATCH_SIZE+1)
        packet=root/'control/reconciliation-packets'/(name+'.json')
        jobs.replace_input(root,packet,{'assigned_refs':refs[start:start+BATCH_SIZE],'side':'intended','primary_sha256':digest(checkpoint.read_bytes())})
        instruction=template['instructions']+' Reconcile ONLY assigned intended node references in the packet. Read all primary claims and pinned evidence as needed to find counterparts. Each comparison must have source_refs drawn ONLY from assigned_refs; target_refs may use any evidenced implemented node. Cover every assigned reference with an evidenced comparison or bounded owned unknown. Do not copy source text into extra fields: use existing claim_ids. Keep each reason concise. Prefix every comparison id with '+name+'::. Return only the requested links schema.'
        result.append(jobs.task(root,name,instruction,[str(packet),str(checkpoint),str(root/'evidence/claims.json'),str(root/'evidence/capture.json')],name+'.json',template['schema']))
    write(manifest,{'contract':'bounded-reconciliation-v1','created_at':now(),'primary_sha256':digest(checkpoint.read_bytes()),'superseded_runs':originals,'repair_allowance_reset':False,'tasks':result})
    return result


def collect_links(data,job_id,tasks,side):
    root,_=jobs.job_root(data,job_id);result=[];ids=set()
    for task in tasks:
        if not review.task_state(data,job_id,task['output'])['completed']: raise ValueError('Reconciliation batch lacks completed analyst receipt')
        assigned=set(read(task['inputs'][0])['assigned_refs']);seen=set()
        for link in read(task['output'])['document']['links']:
            if link['id'] in ids or not link['id'].startswith(task['name']+'::'): raise ValueError('Duplicate or unowned canonical comparison')
            refs=set(link['source_refs'] if side=='intended' else link['target_refs'])
            if not refs or not refs<=assigned: raise ValueError('Reconciliation comparison outside assigned scope')
            if side=='implemented' and link['source_refs']: raise ValueError('Residual code comparison cannot duplicate intended comparisons')
            seen.update(refs);ids.add(link['id']);result.append(link)
        if seen!=assigned: raise ValueError('Reconciliation omitted assigned primary references')
    return result


def residual_tasks(data,job_id):
    root,_=jobs.job_root(data,job_id);manifest=root/'control/reconciliation-batches.json'
    if not manifest.exists(): return []
    state=read(manifest)
    if state.get('mode')=='dependency-delta-v1':
        from .dependency_revision import residual_tasks as delta_residual
        return delta_residual(data,job_id)
    if 'residual_tasks' in state: return state['residual_tasks']
    links=collect_links(data,job_id,state['tasks'],'intended')
    store=GraphStore(root/'control/reconciliation-primary.json')
    used={r for x in links for r in x['target_refs']}
    refs=sorted(set(store.graphs['implemented'])-used);result=[]
    template=state['tasks'][0] if state['tasks'] else read(root/'control/tasks/reconciliation.json')
    for start in range(0,len(refs),BATCH_SIZE):
        name='reconcile_code_'+str(start//BATCH_SIZE+1)
        packet=root/'control/reconciliation-packets'/(name+'.json')
        jobs.replace_input(root,packet,{'assigned_refs':refs[start:start+BATCH_SIZE],'side':'implemented','intended_comparisons':links})
        instruction='Read the primary checkpoint and local evidence. These implemented references have no evidenced counterpart from the completed intended comparisons. Produce ONLY one-sided undocumented or unknown comparisons, target_refs within assigned_refs, source_refs:[], correspondences:[]. Cover every assigned node. Cite existing verified claim_ids. State the bounded intended search and ownership; never infer global absence. Prefix ids with '+name+'::. Keep reasoning concise and do not duplicate excerpts in extra fields.'
        result.append(jobs.task(root,name,instruction,[str(packet),str(root/'control/reconciliation-primary.json'),str(root/'evidence/claims.json'),str(root/'evidence/capture.json')],name+'.json',template['schema']))
    state['residual_tasks']=result;write(manifest,state);return result


def assemble(data,job_id):
    root,_=jobs.job_root(data,job_id);manifest=root/'control/reconciliation-batches.json'
    if not manifest.exists(): return
    state=read(manifest)
    if state.get('mode')=='dependency-delta-v1':
        from .dependency_revision import assemble as delta_assemble
        return delta_assemble(data,job_id,state)
    links=collect_links(data,job_id,state['tasks'],'intended')+collect_links(data,job_id,state['residual_tasks'],'implemented')
    if len({x['id'] for x in links})!=len(links): raise ValueError('Duplicate canonical comparison identity')
    write(root/'proposals/reconciliation.json',{'document':{'links':links}})
    write(root/'outputs/reconciliation-batches.json',dict(state,canonical_comparisons=len(links),assembled_at=now(),independent_review='required'))
