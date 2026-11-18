"""Attested item reuse; unchanged verdicts retain their original contract."""
import json
from pathlib import Path
from .common import read, write, digest, contained


def fingerprint(item, store):
    kind=item['kind'];identity=item['id']
    if kind=='claim':value=store.meta['claims'][identity]
    elif kind=='comparison':
        link=next(g.graph['links'][identity] for name,g in store.graphs.items() if name in store.names('traceability') and identity in g.graph['links'])
        refs=link['source_refs']+link['target_refs'];objects={}
        for name in store.names('primary'):
            graph=store.graphs[name]
            for ref in refs:
                if ref in graph:
                    objects[ref]={'node':graph.nodes[ref], 'adjacent':sorted([(a,b,attrs) for a,b,attrs in graph.edges(data=True) if ref in (a,b)],key=lambda x:json.dumps(x,sort_keys=True))}
        value={'link':link,'claims':{cid:store.meta['claims'][cid] for cid in link['claim_ids']},'objects':objects}
        # A one-sided absence depends on the opposite-side search universe.
        for side,opposite in (('source_refs','implemented'),('target_refs','intended')):
            if link[side] and not link['target_refs' if side=='source_refs' else 'source_refs']:
                value['opposite']=dict(nodes=list(store.graphs[opposite].nodes(data=True)),edges=list(store.graphs[opposite].edges(data=True)))
    elif kind=='extraction':value={k:v for k,v in item.items() if k!='proposal'}
    else:value=item
    return digest(json.dumps(value,sort_keys=True).encode())


def preserve(root):
    """Freeze the original item snapshots before any active overlay is built."""
    from . import review
    from .graphlib.store import GraphStore
    root=Path(root);base=root/'control/semantic-review-reuse.json';target=base
    manifest=root/'control/semantic-review-tasks.json'
    if not manifest.exists():return base if base.exists() else None
    tasks=read(manifest)
    if base.exists():
        signature=digest((root/'graph/candidate.json').read_bytes())
        if read(base)['snapshot_sha256']==signature:return base
        target=root/'control/semantic-review-history'/(signature+'.json')
        if target.exists():return target
        if not tasks or any(read(t['inputs'][0])['snapshot_sha256']!=signature for t in tasks):return base
    rows=[];seen=set();snapshot=None
    for task in tasks:
        proof=review.attest_review_transport(root,task,allow_archived_inputs=True)
        packet=read(task['inputs'][0]);result=read(task['output'])
        signature=packet['snapshot_sha256']
        if result['snapshot_sha256']!=signature:raise ValueError('Original review snapshot mismatch')
        if snapshot is not None and snapshot!=signature:raise ValueError('Original review spans snapshots')
        snapshot=signature
        source=Path(task['inputs'][1])
        if digest(source.read_bytes())!=signature:source=root/'control/input-history'/signature
        if digest(source.read_bytes())!=signature:raise ValueError('Original reviewed snapshot unavailable')
        store=GraphStore(source)
        expected={(i['kind'],i['id']):i for i in packet['items']};actual=set()
        for row in result['reviews']:
            key=(row['kind'],row['id'])
            if key not in expected or key in actual or key in seen:raise ValueError('Original review duplicate or unassigned item')
            if row['verdict'] not in ('supported','owned-unknown','defect') or not row.get('reason'):raise ValueError('Original review has no valid verdict')
            actual.add(key);seen.add(key)
            rows.append(dict(item=expected[key],fingerprint=fingerprint(expected[key],store),review=row,task=task,transport=proof,
                             original_contract=task.get('analysis_contract'),legacy_instructions_sha256=digest(task['instructions'].encode()),
                             capture_sha256=packet['capture_sha256'],practices_sha256=packet['practices_sha256']))
        if actual!=set(expected):raise ValueError('Original review omitted items')
    plan_path=root/'control/semantic-review-plan.json'
    if target!=base and plan_path.exists():
        plan=read(plan_path);retained,pending=select(root,store,review.review_items(root,store))
        if plan['snapshot_sha256']!=snapshot or not same_items(plan['reused'],retained,True) or not same_items(plan['pending'],pending):raise ValueError('Later review reuse plan changed')
        for item in retained:
            key=(item['review']['kind'],item['review']['id'])
            if key in seen:raise ValueError('Later review duplicates retained item')
            seen.add(key);rows.append(item)
    required={(i['kind'],i['id']) for i in review.review_items(root,store)}
    if seen!=required:raise ValueError('Original review does not cover original snapshot')
    write(target,dict(contract='attested-review-item-reuse-v1',snapshot_sha256=snapshot,rows=rows))
    if target!=base:
        from .jobs import replace_input
        index=root/'control/semantic-review-history.json';history=read(index) if index.exists() else []
        history.append(dict(path=str(target),sha256=digest(target.read_bytes()),snapshot_sha256=snapshot))
        replace_input(root,index,history)
    return target


def content_claim(root,store,item):
    """Conservative applicability subset; structural/absence assertions stay out."""
    if item['kind']!='claim':return False
    claim=store.meta['claims'][item['id']]
    import re
    if re.search(r'gitlink|submodule|tracked|inventory|tree|repository.wide|all files|every file|file count|directory|directories',claim['statement'],re.I):return False
    records={r['uri'] for r in read(Path(root)/'evidence/capture.json').get('records',[])}
    return bool(claim['sources']) and all((s.get('path') and isinstance(s.get('line_start'),int) and isinstance(s.get('line_end'),int)) or s['uri'] in records for s in claim['sources'])


def same_items(before,after,retained=False):
    def index(rows):
        result={}
        for row in rows:
            item=row['review'] if retained else row;key=(item['kind'],item['id'])
            if key in result:return None
            result[key]=row
        return result
    left=index(before);right=index(after)
    return left is not None and right is not None and left==right


def _failure_key(row):
    return (row['item']['kind'],row['item']['id'],row['fingerprint'],json.dumps(row['original_contract'],sort_keys=True),row['capture_sha256'],row['practices_sha256'])


def select(root,store,items):
    """Failed verdicts require targeted reassessment; they are never reused as pass."""
    from . import review
    from .analysis_contract import contract
    root=Path(root);path=root/'control/semantic-review-reuse.json'
    if not path.exists():return [],items
    old=read(path);all_rows=list(old['rows']);by_key={(r['item']['kind'],r['item']['id']):r for r in old['rows']}
    index=root/'control/semantic-review-history.json'
    for entry in read(index) if index.exists() else []:
        source=contained(root,entry['path'])
        if not source.is_relative_to(root/'control/semantic-review-history') or digest(source.read_bytes())!=entry['sha256']:raise ValueError('Retained review history changed')
        value=read(source)
        if value['snapshot_sha256']!=entry['snapshot_sha256']:raise ValueError('Retained review history snapshot changed')
        # Newer failures supersede old support; never fall back to an older pass.
        all_rows.extend(value['rows']);by_key.update(((r['item']['kind'],r['item']['id']),r) for r in value['rows'])
    failures={_failure_key(r) for r in all_rows if r['review']['verdict']=='defect' or (r['review']['verdict']=='owned-unknown' and (r['item']['kind'] in ('practice','extraction') or (r['item']['kind']=='claim' and store.meta['claims'].get(r['item']['id'],{}).get('status') not in ('unknown','inferred'))))}
    reused=[];pending=[];checked={};snapshots={};compatible={}
    compatibility=root/'outputs/review-contract-compatibility.json'
    if compatibility.exists():
        adoption=read(compatibility);task=adoption['task']
        proof=review.attest_review_transport(root,task,allow_archived_inputs=True)
        if proof!=adoption['transport']:raise ValueError('Contract comparison transport changed')
        verified=validate_contract(root,task,proof)
        compatible={r['legacy_instructions_sha256']:r['compatible_kinds'] for r in verified['result']['contracts']}
    capture=digest((root/'evidence/capture.json').read_bytes());practices=digest((root/'outputs/practices.json').read_bytes())
    for item in items:
        prior=by_key.get((item['kind'],item['id']))
        # Legacy reviews remain inspectable but cannot silently certify a newer contract.
        eligible=bool(prior and prior['review']['verdict']=='supported')
        if prior and prior['review']['verdict']=='owned-unknown' and prior['original_contract']==contract() and prior['review'].get('owner') and prior['review'].get('next_evidence'):
            eligible=item['kind']=='comparison' or (item['kind']=='claim' and store.meta['claims'][item['id']].get('status') in ('unknown','inferred'))
        if (not eligible or (prior['original_contract']!=contract() and item['kind'] not in compatible.get(prior['legacy_instructions_sha256'],[]) and not ('claim-content' in compatible.get(prior['legacy_instructions_sha256'],[]) and content_claim(root,store,item)))
                or prior['capture_sha256']!=capture or prior['practices_sha256']!=practices
                or prior['fingerprint']!=fingerprint(item,store)):
            pending.append(item);continue
        if prior['review']['verdict']=='supported' and _failure_key(prior) in failures:raise ValueError('Unchanged retained failure needs explicit adjudication: '+item['kind']+':'+item['id'])
        name=prior['task']['name']
        if name not in checked:checked[name]=review.attest_review_transport(root,prior['task'],allow_archived_inputs=True)
        if checked[name]!=prior['transport']:raise ValueError('Retained review transport changed')
        if prior['review'] not in read(prior['task']['output'])['reviews']:raise ValueError('Retained review verdict changed')
        task=prior['task'];packet=read(task['inputs'][0])
        if (prior['item'] not in packet['items'] or prior['original_contract']!=task.get('analysis_contract')
                or prior['legacy_instructions_sha256']!=digest(task['instructions'].encode())
                or prior['capture_sha256']!=packet['capture_sha256'] or prior['practices_sha256']!=packet['practices_sha256']):
            raise ValueError('Retained item evidence binding changed')
        signature=packet['snapshot_sha256']
        if signature not in snapshots:
            from .graphlib.store import GraphStore
            source=Path(task['inputs'][1])
            if digest(source.read_bytes())!=signature:source=root/'control/input-history'/signature
            if digest(source.read_bytes())!=signature:raise ValueError('Retained original snapshot changed')
            snapshots[signature]=GraphStore(source)
        if prior['fingerprint']!=fingerprint(prior['item'],snapshots[signature]):raise ValueError('Retained original item fingerprint changed')
        reused.append(prior)
    return reused,pending


def prepare_contract(data,job_id):
    from . import jobs
    from .analysis_contract import contract
    root,job=jobs.job_root(data,job_id)
    if job['status'] not in ('blocked','interrupted'):raise ValueError('Contract comparison needs an idle job')
    preserve(root);path=root/'control/semantic-review-reuse.json';old=read(path);contracts={}
    for row in old['rows']:
        if row['original_contract']!=contract():
            contracts[row['legacy_instructions_sha256']]=row['task']['instructions']
    packet_value=dict(contract='review-contract-comparison-v1',current=contract(),legacy=contracts,
                      applicability='claim-content is ONLY a standalone original supported claim with positive captured-document or exact pinned file-line citations, NO tree/gitlink/complete-inventory/absence or repository-wide assertion, unchanged own claim content and source bindings. This subset does not include structural claims or extraction scope. Structural requirements apply to structural assertions, not to unrelated cited content facts.',
                      original_snapshot_sha256=old['snapshot_sha256'],original_receipt_sha256=digest(path.read_bytes()))
    identity=digest(json.dumps(packet_value,sort_keys=True).encode());name='review_contract_'+identity[:20]
    packet=root/'control/review-contracts'/(name+'.json');write(packet,packet_value)
    task=jobs.task(root,name,'Compare ONLY the supplied original reviewer instructions with the current shared analysis contract. This is contract compatibility, not a factual review or global acceptance. Examine the narrowed claim-content applicability separately: exclusion of whole claim category for new structural requirements does not establish whether unchanged ordinary positive cited content facts have any uncovered obligation. Exclude claim-content too if the legacy instructions lack an applicable material obligation; do not waive actual structural claims. For each exact legacy instruction hash return compatible_kinds drawn from claim, claim-content, comparison, practice, extraction ONLY where the original instructions impose every material current obligation for that kind. A stricter old optional-field requirement is compatible for an ORIGINAL SUPPORTED verdict only. If a current obligation was absent, exclude that kind and explain the missing obligation. In particular distinguish finite per-unit coverage from citation overlap; no extraction reuse when that obligation was absent. Do not change any original verdict or waive any finding. Include concrete exact excerpts from both supplied contracts for each conclusion. Changed content, dependencies, capture, practice catalogue, failed verdicts and uncovered obligations always require targeted fresh review. No whole-snapshot re-review.',[str(packet)],name+'.json',dict(current_contract_sha256=contract()['sha256'],contracts=[dict(legacy_instructions_sha256='packet hash',compatible_kinds=[],reason='exact obligation comparison',legacy_excerpt='exact original instruction',current_excerpt='exact current contract text',uncovered_obligations=[])]))
    task['review_contract_projection']={'packet':str(packet)}
    write(root/'control/tasks'/(name+'.json'),task)
    queue_path=root/'control/convergence-queue.json';queue=read(queue_path)
    if not any(t['name']==name for t in queue['tasks']):queue['tasks'].append(task)
    write(queue_path,queue);return task


def validate_contract(root,task,transport):
    from .analysis_contract import contract
    root=Path(root);packet=read(task['review_contract_projection']['packet']);value=read(task['output'])
    prior=root/'control/semantic-review-reuse.json'
    if (packet['current']!=contract() or value['current_contract_sha256']!=contract()['sha256']
            or packet['original_receipt_sha256']!=digest(prior.read_bytes())):raise ValueError('Stale review contract comparison')
    seen=set()
    for row in value['contracts']:
        key=row['legacy_instructions_sha256'];kinds=row['compatible_kinds']
        if key not in packet['legacy'] or key in seen or not isinstance(kinds,list) or len(kinds)!=len(set(kinds)) or not set(kinds)<= {'claim','claim-content','comparison','practice','extraction'}:raise ValueError('Invalid review contract scope')
        if (not row.get('reason') or not row.get('legacy_excerpt') or row['legacy_excerpt'] not in packet['legacy'][key]
                or not row.get('current_excerpt') or row['current_excerpt'] not in json.dumps(contract(),ensure_ascii=False)):
            raise ValueError('Contract comparison lacks exact obligation evidence')
        seen.add(key)
    if seen!=set(packet['legacy']):raise ValueError('Contract comparison omitted original instructions')
    result=dict(contract='attested-review-contract-comparison-v1',task=task,transport=transport,result=value,accepted=False)
    from .jobs import replace_input
    replace_input(root,root/'outputs/review-contract-compatibility.json',result);return result
