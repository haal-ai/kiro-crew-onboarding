"""Audited primary overlays: native originals and acceptance gates stay intact."""
from . import native_runs
import copy
import json
from pathlib import Path
from . import jobs, review
from .common import read, write, digest, contained


def _native(root, task):
    run=read(native_runs.receipt(root,task['name']))
    signature=digest(Path(task['output']).read_bytes())
    if run['state']!='completed' or run.get('output_sha256')!=signature or run['task_sha256']!=digest((root/'control/tasks'/(task['name']+'.json')).read_bytes()):
        raise ValueError('Assembly requires completed unchanged native evidence')
    return dict(task=task['name'],task_sha256=run['task_sha256'],output_sha256=signature,transport=review.attest_review_transport(root,task,allow_archived_inputs=True))


def project(before, updates, additions):
    """Pure preserving projection; only reviewed IDs and additive objects vary."""
    value=copy.deepcopy(before);old={c['id'] for c in before['claims']}
    if any(value.get('id')!=cid for cid,value in updates.items()):raise ValueError('Assembly correction cannot change claim identity')
    if not set(updates)<=old:raise ValueError('Assembly update identity is not owned by this extraction')
    for kind in ('claims','nodes','edges'):
        existing=before['claims'] if kind=='claims' else before['document'][kind]
        fresh=additions.get(kind,[]);ids=[x['id'] for x in fresh]
        if len(ids)!=len(set(ids)) or set(ids)&{x['id'] for x in existing}:raise ValueError('Assembly additions replace or duplicate original identities')
        (value['claims'] if kind=='claims' else value['document'][kind]).extend(copy.deepcopy(fresh))
    value['claims']=[copy.deepcopy(updates.get(c['id'],c)) for c in value['claims']]
    if additions.get('claims'):
        value['document'].setdefault('metadata',{}).update(assessment_complete=False,extraction_complete=False)
    return value


def stage(data, job_id, claim_ids=None, include_flows=True):
    from .delta_review import validate
    from .evidence import verify_claims
    root,job=jobs.job_root(data,job_id)
    if job['status'] not in ('blocked','interrupted') or (root/'graph/snapshot.json').exists():raise ValueError('Stage needs a stopped unaccepted job')
    queue=read(root/'control/convergence-queue.json');tasks={t['name']:t for t in queue['tasks']};aggregate=read(root/'outputs/convergence-adjudications.json')
    updates={u['claim']['id']:u for u in aggregate['proposed_claim_updates']};selected=set(updates) if claim_ids is None else set(claim_ids)
    if not selected<=updates.keys():raise ValueError('Assembly selects an unknown proposed correction')
    originals={t['name']:t for t in read(root/'control/extraction-tasks.json') if t['name'].startswith(('intended_','repo_'))}
    raw_before={n:read(t['output']) for n,t in originals.items()};before=copy.deepcopy(raw_before);owners={};base={};base_path=None;inherited={}
    active=root/'control/reviewed-primary-active.json'
    if active.exists():
        from .reviewed_activation import overlays,_receipt
        inherited=overlays(root);base_path,base=_receipt(root,read(active)['stage_id']);before.update(inherited)
    requested=set(selected);selected |= set(base.get('claim_ids',[]))
    if not selected<=updates.keys():raise ValueError('Inherited reviewed corrections disappeared from retained evidence')
    for name,value in before.items():
        for claim in value['claims']:
            if claim['id'] in owners:raise ValueError('Ambiguous primary claim owner')
            owners[claim['id']]=name
    proofs={p['task']:p for p in base.get('native_proofs',[])};approved={};additions={};flow_names=list(base.get('flow_tasks',[]))
    for cid in base.get('claim_ids',[]):
        value=next(c for c in before[owners[cid]]['claims'] if c['id']==cid)
        if cid not in requested or value==updates[cid]['claim']:approved[cid]=value
    for task in tasks.values():
        if not task.get('delta_review_projection'):continue
        packet=read(task['delta_review_projection']['packet'])
        # A failed sibling or an older independently reviewed version cannot
        # authorize or veto a different selected exact correction. Every chosen
        # AFTER value still needs its own current supported preservation review.
        matching={i['id'] for i in packet['items'] if i['id'] in selected and i['id'] not in approved
                  and i['after']==updates[i['id']]['claim']
                  and i['before']==next(c for c in before[owners[i['id']]]['claims'] if c['id']==i['id'])}
        if not matching:continue
        proof=_native(root,task);result=validate(root,task,proof['transport'])
        if any(r['verdict']!='supported' or r['preservation']!='preserved'
               for r in result['reviews'] if r['id'] in matching):
            raise ValueError('Assembly refuses failed or unresolved claim reviews')
        proofs[task['name']]=proof
        for item in packet['items']:
            if item['id'] not in matching:continue
            cid=item['id'];name=owners[cid];old=next(c for c in before[name]['claims'] if c['id']==cid)
            if item['before']!=old or item['after']!=updates[cid]['claim']:raise ValueError('Reviewed correction or preimage changed')
            if cid in approved:raise ValueError('Correction has duplicate selected review receipts')
            approved[cid]=item['after'];author=tasks[updates[cid]['task']];proofs[author['name']]=_native(root,author)
    if set(approved)!=selected:raise ValueError('Exact corrections still lack independent semantic/preservation review')
    register=root/'control/flow-amendments.json';amendments=read(register) if register.exists() else []
    for task in tasks.values():
        if task['name'] in flow_names:continue
        if not include_flows or not task.get('flow_projection'):continue
        spec=task['flow_projection'];parent=spec['parent_name']
        if spec['review_snapshot_sha256']!=digest((root/'graph/candidate.json').read_bytes()):raise ValueError('Stale flow review snapshot')
        proofs[task['name']]=_native(root,task)
        path=Path(task['output']);raw_sha=digest(path.read_bytes())
        amended=next((a for a in reversed(amendments) if a['original_task']==task['name'] and a['original_proposal_sha256']==raw_sha),None)
        if amended:path=contained(root,amended['proposal'])
        signature=digest(path.read_bytes())
        if amended and signature!=amended['proposal_sha256']:raise ValueError('Flow amendment changed')
        reviewer=next((t for t in tasks.values() if t.get('flow_review_projection',{}).get('proposal_sha256')==signature),None)
        if reviewer is None:raise ValueError('Flow lacks exact independently reviewed proposal')
        proof=_native(root,reviewer);proofs[reviewer['name']]=proof
        if proof['transport']['spawn_id']==proofs[task['name']]['transport']['spawn_id']:raise ValueError('Flow self-review is forbidden')
        result=read(reviewer['output']);expected={(x['kind'],x['id']) for x in reviewer['flow_review_projection']['expected']}
        if result.get('proposal_sha256')!=signature or {(x['kind'],x['id']) for x in result['reviews']}!=expected or len(result['reviews'])!=len(expected) or any(x['verdict']!='supported' for x in result['reviews']):raise ValueError('Flow review is incomplete or rejected')
        value=read(path);fresh={k:[x for x in (value['claims'] if k=='claims' else value['document'][k]) if x['id'] in spec[slot]] for k,slot in [('claims','claim_ids'),('nodes','node_ids'),('edges','edge_ids')]}
        if read(spec['preimage'])!=raw_before[parent] or project(raw_before[parent],{},fresh)!=value:raise ValueError('Flow changed unrelated primary content')
        bucket=additions.setdefault(parent,dict(claims=[],nodes=[],edges=[]))
        for k in bucket:bucket[k].extend(fresh[k])
        flow_names.append(task['name'])
    touched={owners[c] for c in selected}|set(additions)|set(inherited);parents={};values={};cap=read(root/'evidence/capture.json')
    if not touched:raise ValueError('Assembly is empty')
    for name in sorted(touched):
        task=originals[name]
        if not review.task_state(data,job_id,task['output'])['completed']:raise ValueError('Original extraction transport is incomplete')
        value=project(before[name],{c:approved[c] for c in selected if owners[c]==name},additions.get(name,{}))
        check=verify_claims({c['id']:c for c in value['claims']},root,cap['records'],cap['baselines'])
        if not check['passed']:raise ValueError('Assembled primary citations failed counter-verification')
        raw=(json.dumps(value,indent=2,ensure_ascii=False)+'\n').encode();values[name]=raw
        parents[name]=dict(original_output=task['output'],original_sha256=digest(Path(task['output']).read_bytes()),output_sha256=digest(raw),verified_citations=check['verified_citations'])
    if base and all(read_bytes== (json.dumps(before[name],indent=2,ensure_ascii=False)+'\n').encode() for name,read_bytes in values.items()):raise ValueError('Reviewed assembly contains no changes from the active stage')
    core=dict(contract='reviewed-primary-assembly-v1',snapshot_sha256=digest((root/'graph/candidate.json').read_bytes()),capture_sha256=digest((root/'evidence/capture.json').read_bytes()),claim_ids=sorted(selected),flow_tasks=flow_names,parents=parents,native_proofs=list(proofs.values()),accepted=False,original_scope_complete=False)
    if base:core.update(base_stage_id=base['stage_id'],base_receipt_sha256=digest(base_path.read_bytes()),requested_claim_ids=sorted(requested))
    identity=digest(json.dumps(core,sort_keys=True).encode());directory=root/'outputs/reviewed-assemblies'/identity;directory.mkdir(parents=True,exist_ok=True)
    for name,raw in values.items():
        path=directory/(name+'.json')
        if path.exists() and path.read_bytes()!=raw:raise ValueError('Immutable staged projection changed')
        if not path.exists():path.write_bytes(raw)
    write(directory/'receipt.json',dict(core,stage_id=identity))
    return dict(stage_id=identity,receipt=str(directory/'receipt.json'),claim_updates=len(selected),flow_tasks=len(flow_names),added_claims=sum(len(a['claims']) for a in additions.values()),added_nodes=sum(len(a['nodes']) for a in additions.values()),added_edges=sum(len(a['edges']) for a in additions.values()),applied=False,accepted=False)
