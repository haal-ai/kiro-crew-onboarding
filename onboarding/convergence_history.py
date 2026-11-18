"""Retain already-collected native results in their original review context."""
from pathlib import Path
from .common import read,digest
from .reviewed_assembly import _native


def stale(root,task,current):
    for key,field in (('delta_review_projection','snapshot_sha256'),('flow_review_projection','snapshot_sha256'),('flow_projection','review_snapshot_sha256')):
        if task.get(key,{}).get(field) and task[key][field]!=current:return True
    packet=read(task['inputs'][0])
    if isinstance(packet,dict) and packet.get('snapshot_sha256') and packet['snapshot_sha256']!=current:return True
    return any(not Path(p).is_file() or digest(Path(p).read_bytes())!=sha for p,sha in task.get('input_hashes',{}).items())


def _bound(raw,value):
    if isinstance(raw,dict):
        if not isinstance(value,dict):return False
        extra=set(value)-set(raw)
        allowed={'repository','commit','uri','retrieved_at','locator'} if {'source_id','version'}<=set(raw) else set()
        return extra<=allowed and all(k in value and _bound(v,value[k]) for k,v in raw.items())
    if isinstance(raw,list):return isinstance(value,list) and len(raw)==len(value) and all(_bound(a,b) for a,b in zip(raw,value))
    return raw==value


def retained(root,task,previous):
    """Native bytes and prior validated values stay bound; no verdict conversion."""
    root=Path(root);proof=_native(root,task);raw=read(task['output']);name=task['name']
    result=dict(adjudications=[],proposed_claim_updates=[],proposed_flow_deltas=[],independent_flow_reviews=[],independent_claim_reviews=[],supplemental_pinned_evidence=[])
    if task.get('review_contract_projection') or task.get('decision_adjudication'):return result,proof
    if task.get('delta_review_projection'):
        matches=[x for x in previous['independent_claim_reviews'] if x['task']==name]
        packet=read(task['delta_review_projection']['packet'])
        claims=[dict(id=i['id'],sha256=digest(__import__('json').dumps(i['after'],sort_keys=True).encode())) for i in packet['items']]
        if len(matches)!=1 or matches[0]['reviews']!=raw['reviews'] or matches[0]['claims']!=claims or matches[0]['passed']!=all(x['verdict']=='supported' for x in raw['reviews']):raise ValueError('Historical exact-delta verdict changed')
        result['independent_claim_reviews']=matches
    elif task.get('flow_review_projection'):
        matches=[x for x in previous['independent_flow_reviews'] if x['task']==name]
        if len(matches)!=1 or matches[0]['reviews']!=raw['reviews'] or matches[0]['proposal_sha256']!=raw['proposal_sha256'] or matches[0]['passed']!=all(x['verdict']=='supported' for x in raw['reviews']):raise ValueError('Historical flow verdict changed')
        result['independent_flow_reviews']=matches
    elif task.get('flow_projection'):
        matches=[x for x in previous['proposed_flow_deltas'] if x['task']==name]
        ingest=read(root/'control/result-ingest'/(name+'.json'))
        if len(matches)!=1 or matches[0]['output_sha256']!=proof['output_sha256'] or matches[0]['projection']!=ingest['projection']:raise ValueError('Historical producer projection changed')
        result['proposed_flow_deltas']=matches
    else:
        rows=raw['adjudications']
        if any(row not in previous['adjudications'] for row in rows):raise ValueError('Historical adjudication changed')
        updates=[x for x in previous['proposed_claim_updates'] if x['task']==name]
        from .convergence import claim_updates
        proposed=[update for row in rows for update in claim_updates(row)]
        if len(updates)!=len(proposed) or any(not any(_bound(p,u['claim']) for p in proposed) for u in updates):raise ValueError('Historical author correction changed')
        result['adjudications']=rows;result['proposed_claim_updates']=updates
    result['supplemental_pinned_evidence']=[x for x in previous.get('supplemental_pinned_evidence',[]) if x['task']==name]
    return result,proof
