"""Stable evidence-bound review decisions; disagreement never silently flips a verdict."""
from . import native_runs
import json
from pathlib import Path
from .common import read, write, digest, contained
from .analysis_contract import contract
from .review_reuse import fingerprint
from .graphlib.store import GraphStore


def identity(value):
    return digest(json.dumps(value,sort_keys=True,ensure_ascii=False).encode())


def reconcile(observations, previous=None):
    ledger=json.loads(json.dumps(previous or {'version':1,'decisions':{}}))
    for obs in sorted(observations,key=lambda x:(x.get('recorded_at',''),x['observation_id'])):
        key=identity({k:obs[k] for k in ('kind','id','fingerprint','context_sha256')})
        item=ledger['decisions'].setdefault(key,dict(kind=obs['kind'],id=obs['id'],fingerprint=obs['fingerprint'],context_sha256=obs['context_sha256'],established_verdict=obs['verdict'],observations=[]))
        if obs['observation_id'] not in {o['observation_id'] for o in item['observations']}:item['observations'].append(obs)
        verdicts={o['verdict'] for o in item['observations']}
        item['state']='disputed' if len(verdicts)>1 else ('supported' if verdicts=={'supported'} else 'owned-unknown' if verdicts=={'owned-unknown'} else 'rejected')
        if item.get('adjudication'):
            # A resolution covers exactly its reviewed observations. New evidence reopens it.
            resolution=item['adjudication']
            if set(resolution['observation_ids'])=={o['observation_id'] for o in item['observations']}:
                item['state']=resolution['state']
    return ledger


def bound_input(root,task,index):
    path=contained(root,task['inputs'][index]);signature=task['input_hashes'][str(path)]
    if path.is_file() and digest(path.read_bytes())==signature:return path
    archived=root/'control/input-history'/signature
    if archived.is_file() and digest(archived.read_bytes())==signature:return archived
    raise ValueError('Review input is unavailable or changed: '+task['name'])


def observations(root,store):
    from .review import attest_review_transport
    root=Path(root);current=digest(store.path.read_bytes());cap=digest((root/'evidence/capture.json').read_bytes());cat=read(root/'outputs/practices.json');cat_hash=digest((root/'outputs/practices.json').read_bytes())
    practices={p['id']:p for p in cat['established']};context=identity(dict(capture=cap,boundary=read(root/'control/job.json')['boundary'],contract=contract()['sha256']))
    from .review import review_items
    current_items={(i['kind'],i['id']):i for i in review_items(root,store)}
    rows=[];proofs={};snapshots={current:store};seen=set()
    def append(task,row,packet,item,adopted=False):
        name=task['name']
        if name not in proofs:proofs[name]=attest_review_transport(root,task,allow_archived_inputs=True)
        if packet.get('capture_sha256')!=cap or packet.get('practices_sha256')!=cat_hash:return
        kind=row['kind'];identifier=row['id']
        if row.get('verdict') not in ('supported','owned-unknown','defect') or not row.get('reason'):raise ValueError('Incomplete review decision')
        if task.get('analysis_contract')!=contract() and not adopted:return
        sig=packet['snapshot_sha256']
        if sig not in snapshots:
            source=bound_input(root,task,1)
            if digest(source.read_bytes())!=sig:raise ValueError('Review snapshot binding changed')
            snapshots[sig]=GraphStore(source)
        previous=snapshots[sig]
        if kind=='claim' and identifier not in store.meta['claims']:return
        if kind=='comparison' and not any(identifier in store.graphs[g].graph['links'] for g in store.names('traceability')):return
        if kind=='practice':
            if identifier not in practices:return
            signature=identity(practices[identifier])
        elif kind in ('claim','comparison','extraction'):
            try:
                signature=fingerprint(current_items.get((kind,identifier),item),store)
                if signature!=fingerprint(item,previous):return
            except KeyError:return
        else:return
        obs=dict(kind=kind,id=identifier,fingerprint=signature,context_sha256=context,verdict=row['verdict'],reason=row['reason'],task=name,transport=proofs[name],source_snapshot_sha256=sig,contract_sha256=contract()['sha256'],compatible_legacy_contract=adopted and task.get('analysis_contract')!=contract())
        run=native_runs.receipt(root,name);obs['recorded_at']=read(run).get('recorded_at','') if run.exists() else ''
        obs['observation_id']=identity(obs)
        if obs['observation_id'] not in seen:rows.append(obs);seen.add(obs['observation_id'])
    plan_path=root/'control/semantic-review-plan.json'
    if plan_path.exists():
        plan=read(plan_path)
        for old in plan.get('reused',[]):
            task=old['task'];packet=read(bound_input(root,task,0));result=read(task['output'])
            if old['review'] not in result['reviews'] or old['item'] not in packet['items']:raise ValueError('Retained review row changed')
            append(task,old['review'],packet,old['item'],adopted=True)
    history=[]
    base=root/'control/semantic-review-reuse.json'
    if base.exists():history+=read(base).get('rows',[])
    index=root/'control/semantic-review-history.json'
    if index.exists():
        for entry in read(index):
            path=contained(root,entry['path'])
            if digest(path.read_bytes())!=entry['sha256']:raise ValueError('Review history changed')
            history+=read(path).get('rows',[])
    for old in history:
        task=old['task'];packet=read(bound_input(root,task,0));result=read(task['output'])
        if old['review'] not in result['reviews']:raise ValueError('Historical verdict changed')
        append(task,old['review'],packet,old['item'])
    manifest=root/'control/semantic-review-tasks.json'
    if manifest.exists():
        for task in read(manifest):
            state_path=native_runs.receipt(root,task['name'])
            if not state_path.exists() or read(state_path).get('state')!='completed':continue
            packet=read(bound_input(root,task,0));value=read(task['output']);expected={(i['kind'],i['id']):i for i in packet['items']}
            if value['snapshot_sha256']!=packet['snapshot_sha256']:raise ValueError('Review output snapshot changed')
            actual=[(r['kind'],r['id']) for r in value['reviews']]
            if len(actual)!=len(set(actual)) or set(actual)!=set(expected):raise ValueError('Review item coverage changed')
            for row in value['reviews']:append(task,row,packet,expected[row['kind'],row['id']])
    return rows,context


def refresh(root,store):
    rows,context=observations(root,store);path=Path(root)/'outputs/review-decisions.json'
    value=reconcile(rows,read(path) if path.exists() else None);write(path,value)
    # Only decisions for this immutable content and scope apply to this release.
    relevant={}
    for row in rows:
        key=identity({k:row[k] for k in ('kind','id','fingerprint','context_sha256')})
        relevant[(row['kind'],row['id'])]=value['decisions'][key]
    return relevant,dict(context_sha256=context,observations=len(rows),ledger_sha256=digest(path.read_bytes()))


def prepare_adjudication(data,job_id,kind,item_id):
    """One evidence-bound independent adjudication, not an unbounded re-review."""
    from . import jobs
    root,job=jobs.job_root(data,job_id)
    if job['status'] in ('running','queued'):raise ValueError('Wait for the active job before preparing adjudication')
    store=GraphStore(root/'graph/candidate.json');decisions,_=refresh(root,store);item=decisions.get((kind,item_id))
    if not item or item['state']!='disputed':raise ValueError('Select an actual current review disagreement')
    key=identity({k:item[k] for k in ('kind','id','fingerprint','context_sha256')})
    snapshot=root/'control/decision-inputs'/(digest(store.path.read_bytes())+'.json')
    if not snapshot.exists():write(snapshot,read(store.path))
    cap=read(root/'evidence/capture.json');sources=[]
    ids=[item_id] if kind=='claim' else []
    if kind=='comparison':ids=next(store.graphs[g].graph['links'][item_id]['claim_ids'] for g in store.names('traceability') if item_id in store.graphs[g].graph['links'])
    for cid in ids:
        for s in store.meta['claims'][cid]['sources']:
            if s.get('path'):sources.append(str(contained(root,Path(cap['baselines'][s['repository']]['local_path'])/s['path'])))
            else:
                sources += [str(contained(root,r['local_path'])) for r in cap['records'] if r['source_id']==s['source_id'] and r['uri']==s['uri'] and str(r['version'])==str(s['version'])]
    packet_value=dict(decision_key=key,decision=item,analysis_contract=contract(),snapshot_sha256=digest(store.path.read_bytes()))
    signature=identity(packet_value);name='decision_adjudication_'+signature[:20];packet=root/'control/decision-packets'/(name+'.json');write(packet,packet_value)
    task=jobs.task(root,name,'Adjudicate ONLY this frozen review disagreement against exact local evidence and the frozen contract. A previous reviewer verdict is not factual evidence. Preserve conditions, scope and valid unknowns. Return supported only if the entire scoped item is supported; return rejected for a demonstrated substantive defect, or owned-unknown with owner and next_evidence. Explain which competing reasoning holds and cite exact captured source citation objects. Never change the claim, graph or prior verdicts.',[str(packet),str(snapshot),str(root/'evidence/capture.json')]+sorted(set(sources)),name+'.json',dict(decision_key=key,observation_ids=[o['observation_id'] for o in item['observations']],state='supported|rejected|owned-unknown',reason='evidence-based resolution of competing reasoning',sources=[],owner='accountable source role',next_evidence='specific remaining evidence if unknown'))
    task['decision_adjudication']=dict(packet=str(packet));write(root/'control/tasks'/(name+'.json'),task)
    qpath=root/'control/convergence-queue.json';queue=read(qpath) if qpath.exists() else dict(tasks=[],collected=[])
    if not any(t['name']==name for t in queue['tasks']):queue['tasks'].append(task);write(qpath,queue)
    return task


def apply_adjudication(root,task,transport):
    from .evidence import verify_source
    root=Path(root);packet=read(task['decision_adjudication']['packet']);value=read(task['output']);path=root/'outputs/review-decisions.json';ledger=read(path)
    key=packet['decision_key'];current=ledger['decisions'][key];expected={o['observation_id'] for o in current['observations']}
    if value.get('decision_key')!=key or set(value.get('observation_ids',[]))!=expected or expected!={o['observation_id'] for o in packet['decision']['observations']}:raise ValueError('Adjudication omitted or changed disagreement observations')
    if transport['spawn_id'] in {o['transport']['spawn_id'] for o in current['observations']}:raise ValueError('Adjudication reviewer must be independent')
    if value.get('state') not in ('supported','rejected','owned-unknown') or not value.get('reason') or not value.get('sources'):raise ValueError('Adjudication needs a substantive verdict, reason and exact sources')
    if value['state']=='owned-unknown' and (not value.get('owner') or not value.get('next_evidence')):raise ValueError('Unknown resolution must remain owned')
    cap=read(root/'evidence/capture.json')
    for source in value['sources']:verify_source(source,root,cap['records'],cap['baselines'])
    current['adjudication']=dict(value,transport=transport,task=task['name']);current['state']=value['state'];write(path,ledger)
    return dict(decision_key=key,state=value['state'],prior_verdicts_preserved=True,accepted=False)
