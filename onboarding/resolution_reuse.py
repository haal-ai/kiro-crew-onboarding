"""Reuse completed per-comparison decisions only on the exact primary snapshot."""
from . import native_runs
from pathlib import Path
from . import review,jobs
from .common import read,write,digest
from .analysis_contract import contract


def _validate(root,task,signature,capture):
    if task.get('analysis_contract')!=contract() or not task['name'].startswith('resolutions_'):return None
    run_path=native_runs.receipt(root,task['name'])
    if not run_path.exists():return None
    run=read(run_path)
    if run.get('state')!='completed':return None
    if run.get('output_sha256')!=digest(Path(task['output']).read_bytes()) or run.get('task_sha256')!=digest((root/'control/tasks'/(task['name']+'.json')).read_bytes()):raise ValueError('Retained resolution native receipt changed')
    hashes=task['input_hashes']
    if hashes.get(str(root/'graph/candidate.json'))!=signature or hashes.get(str(root/'evidence/capture.json'))!=capture:return None
    proof=review.attest_review_transport(root,task,allow_archived_inputs=True)
    packet=Path(task['inputs'][0]);expected_hash=hashes[str(packet)]
    if not packet.exists() or digest(packet.read_bytes())!=expected_hash:packet=root/'control/input-history'/expected_hash
    if digest(packet.read_bytes())!=expected_hash:raise ValueError('Retained resolution packet changed')
    links=read(packet);decisions=read(task['output'])['decisions']
    assigned={x['id'] for x in links};ids=[x['id'] for x in decisions]
    if len(ids)!=len(set(ids)) or set(ids)!=assigned:raise ValueError('Retained resolution omitted or changed assigned IDs')
    for item in decisions:
        if item.get('disposition') not in ('extraction-error','identity-issue','genuine-discrepancy','explicit-unknown') or not item.get('reason') or not item.get('claim_ids'):raise ValueError('Retained resolution lacks valid reasoning')
    return proof,{x['id']:x for x in links},{x['id']:x for x in decisions}


def prepare(root,flagged):
    root=Path(root);signature=digest((root/'graph/candidate.json').read_bytes());capture=digest((root/'evidence/capture.json').read_bytes())
    manifest=root/'control/resolution-batches.json';available={}
    if manifest.exists():
        for task in read(manifest):
            value=_validate(root,task,signature,capture)
            if value is None:continue
            proof,links,decisions=value
            for identity,link in links.items():available[identity]=dict(id=identity,input_link=link,decision=decisions[identity],task=task,transport=proof)
    prior=root/'control/resolution-reuse.json'
    if prior.exists():
        previous=read(prior)
        if previous['primary_sha256']==signature and previous['capture_sha256']==capture:
            for item in previous['reused']:
                value=_validate(root,item['task'],signature,capture)
                if value is None or value[0]!=item['transport'] or value[1].get(item['id'])!=item['input_link'] or value[2].get(item['id'])!=item['decision']:raise ValueError('Retained resolution reuse changed')
                available.setdefault(item['id'],item)
    reused=[];pending=[]
    for link in flagged:
        item=available.get(link['id'])
        if item and item['input_link']==link:reused.append(item)
        else:pending.append(link)
    value=dict(contract='same-primary-resolution-reuse-v1',primary_sha256=signature,capture_sha256=capture,reused=reused,flagged_ids=sorted(x['id'] for x in flagged))
    jobs.replace_input(root,root/'control/resolution-reuse.json',value)
    return pending


def decisions(root,flagged):
    root=Path(root);path=root/'control/resolution-reuse.json'
    if not path.exists():return []
    value=read(path);signature=digest((root/'graph/candidate.json').read_bytes());capture=digest((root/'evidence/capture.json').read_bytes())
    if value['primary_sha256']!=signature or value['capture_sha256']!=capture or value['flagged_ids']!=sorted(flagged):raise ValueError('Stale resolution reuse plan')
    result=[];checked={}
    for item in value['reused']:
        if item['id'] not in flagged or flagged[item['id']]!=item['input_link']:raise ValueError('Retained resolution facet changed')
        name=item['task']['name']
        if name not in checked:checked[name]=_validate(root,item['task'],signature,capture)
        verified=checked[name]
        if verified is None or verified[0]!=item['transport'] or verified[1].get(item['id'])!=item['input_link'] or verified[2].get(item['id'])!=item['decision']:raise ValueError('Retained resolution evidence changed')
        result.append(item['decision'])
    return result


def preserve_references(before,after):
    for side in ('source_refs','target_refs'):
        missing={ref for link in before for ref in link[side]}-{ref for link in after for ref in link[side]}
        if missing:raise ValueError('Resolution dropped original primary references: '+', '.join(sorted(missing)))
