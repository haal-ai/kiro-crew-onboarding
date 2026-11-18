"""Strictly additive source-owned flow repair; no graph regeneration."""
import copy
from pathlib import Path
from .common import contained, read, digest


def materialize(root, task, proposal):
    spec=task['flow_projection']
    if not task['name'].startswith('repo_') or set(proposal)!={'new_claims','new_nodes','new_edges'}:
        raise ValueError('Flow projection accepts only assigned repository additions')
    path=contained(root,spec['preimage']);expected=task['input_hashes'].get(str(path))
    if not expected or digest(path.read_bytes())!=expected:
        raise ValueError('Flow projection preimage changed')
    before=read(path);value=copy.deepcopy(before)
    old_claims={c['id'] for c in before['claims']};old_nodes={n['id'] for n in before['document']['nodes']};old_edges={e['id'] for e in before['document']['edges']}
    def identities(field,allowed,existing):
        rows=proposal[field]
        if not isinstance(rows,list) or any(not isinstance(x,dict) or not isinstance(x.get('id'),str) for x in rows):
            raise ValueError('Flow additions need explicit identities')
        ids=[x['id'] for x in rows]
        if len(ids)!=len(set(ids)) or not set(ids)<=set(spec[allowed]) or set(ids)&existing:
            raise ValueError('Flow addition exceeds allocated identities or replaces existing content')
        return set(ids)
    claims=identities('new_claims','claim_ids',old_claims)
    nodes=identities('new_nodes','node_ids',old_nodes)
    edges=identities('new_edges','edge_ids',old_edges)
    if not claims or not edges:
        raise ValueError('Missing-flow repair needs primary evidence and actual exchanges')
    for claim in proposal['new_claims']:
        if not claim.get('sources') or not claim.get('statement') or not claim.get('owner'):
            raise ValueError('Flow claims need standalone supported statements')
        if any(s.get('repository')!=spec['repository'] or s.get('path') not in spec['evidence_paths'] for s in claim['sources']):
            raise ValueError('Flow evidence must stay within assigned pinned source files')
    attached=set()
    for node in proposal['new_nodes']:
        if not {'id','kind','label','status','claim_ids'}<=node.keys() or node['kind'] not in ('process','entity','store') or not node['label']:
            raise ValueError('New flow node does not follow the primary schema')
        if not node['claim_ids'] or not set(node['claim_ids'])<=claims:
            raise ValueError('New endpoint needs its own assigned primary evidence')
        if node.get('parent_process') and node['parent_process'] not in old_nodes|nodes:
            raise ValueError('Flow parent is not an owned process')
        attached.update(node['claim_ids'])
    for edge in proposal['new_edges']:
        if not {'id','source','destination','claim_ids'}<=edge.keys() or edge['source'] not in old_nodes|nodes or edge['destination'] not in old_nodes|nodes:
            raise ValueError('Flow exchange endpoints must resolve within the owned subgraph')
        if not edge['claim_ids'] or not set(edge['claim_ids'])<=claims:
            raise ValueError('Every added flow requires assigned primary evidence')
        attached.update(edge['claim_ids'])
    if attached!=claims:
        raise ValueError('Every new claim must substantiate a new flow or endpoint')
    value['claims'].extend(copy.deepcopy(proposal['new_claims']))
    value['document']['nodes'].extend(copy.deepcopy(proposal['new_nodes']))
    value['document']['edges'].extend(copy.deepcopy(proposal['new_edges']))
    # Exact citations are necessary, but never close original-scope completeness.
    metadata=value['document'].setdefault('metadata',{})
    metadata['assessment_complete']=False;metadata['extraction_complete']=False
    return value,dict(contract='additive-flow-projection-v1',preimage_sha256=expected,claim_ids=sorted(claims),new_claim_ids=sorted(claims),new_node_ids=sorted(nodes),new_edge_ids=sorted(edges),review_snapshot_sha256=spec['review_snapshot_sha256'],defect_ids=spec['defect_ids'],original_claims_preserved=len(old_claims),original_nodes_preserved=len(old_nodes),original_edges_preserved=len(old_edges),original_scope_complete=False)


def prepare(data, job_id, parent_name, defect_id, facet, source_paths):
    """Prepare one diagnosed facet, retaining the complete immutable preimage."""
    from . import jobs
    from .common import write
    root,job=jobs.job_root(data,job_id)
    if job['status'] not in ('blocked','interrupted') or (root/'graph/snapshot.json').exists():
        raise ValueError('Flow repair requires a stopped unaccepted job')
    report=read(root/'outputs/semantic-review.json')
    if report['snapshot_sha256']!=digest((root/'graph/candidate.json').read_bytes()):
        raise ValueError('Flow diagnosis must refer to the current failed snapshot')
    if not any(d['kind']=='extraction' and d['id']==defect_id for d in report['defects']):
        raise ValueError('Flow repair requires an independently flagged extraction')
    audited=read(root/'outputs/convergence-adjudications.json')
    if not any(x['key']=='extraction:'+defect_id and x['decision']=='substantive' for x in audited['adjudications']):
        raise ValueError('Flow repair needs a retained substantive independent diagnosis')
    original=next(t for t in read(root/'control/extraction-tasks.json') if t['name']==parent_name)
    if parent_name!=defect_id or not parent_name.startswith('repo_') or not facet or len(facet)<40 or not source_paths or len(source_paths)>8:
        raise ValueError('Flow repair needs one bounded original repository facet')
    cap=read(root/'evidence/capture.json')
    matches=[(repo,b) for repo,b in cap['baselines'].items() if str(root/b['local_path']) in original['inputs']]
    if len(matches)!=1:raise ValueError('Flow repair lacks a unique pinned repository')
    repository,baseline=matches[0]
    paths=[contained(root/baseline['local_path'],p) for p in source_paths]
    if any(not p.is_file() for p in paths):raise ValueError('Flow sources must exist in the pinned repository')
    import json
    signature=digest(json.dumps(dict(parent=parent_name,defect=defect_id,facet=facet,sources=source_paths,snapshot=report['snapshot_sha256']),sort_keys=True).encode())[:20]
    raw=Path(original['output']).read_bytes();preimage=root/'control/flow-inputs'/(digest(raw)+'.json')
    if preimage.exists() and preimage.read_bytes()!=raw:raise ValueError('Flow preimage collision')
    if not preimage.exists():preimage.parent.mkdir(parents=True,exist_ok=True);preimage.write_bytes(raw)
    before=read(preimage)
    spec=dict(preimage=str(preimage),claim_ids=['graph:flow-claim-'+signature+'_'+str(i) for i in range(1,4)],node_ids=['flow-node-'+signature+'_'+str(i) for i in range(1,4)],edge_ids=['flow-edge-'+signature+'_'+str(i) for i in range(1,5)],repository=repository,evidence_paths=source_paths,review_snapshot_sha256=report['snapshot_sha256'],defect_ids=[defect_id],parent_name=parent_name)
    packet=root/'control/flow-packets'/('flow_'+signature+'.json')
    write(packet,dict(facet=facet,projection=spec,boundary=job['boundary'],baseline=baseline,existing_nodes=[{k:v for k,v in n.items() if k in ('id','kind','label','status')} for n in before['document']['nodes']],existing_edges=[{k:v for k,v in e.items() if k in ('id','source','destination','label')} for e in before['document']['edges']],source_paths=[str(p) for p in paths],preservation='The app preserves all old claims, nodes, edges and metadata from the hashed preimage. Do not reread or re-emit the full preimage. Return only bounded additions for the assigned producer chain. Completion remains false pending original-scope review.'))
    name='repo_flow_'+signature
    task=jobs.task(root,name,'Extract ONLY the diagnosed producer facet in the packet, reading exact pinned source, enclosing gates, request construction, profile selection, callbacks, bypass and errors. Add the evidenced boundary exchange using existing node IDs where appropriate. Use only allocated IDs. Never identify a configured client profile with an external implementation absent evidence. Preserve runtime/deployment unknowns. Return at most three new standalone claims, three necessary new nodes and four directed flows. Cite every material condition in its own claim. The app verifies and appends the delta; no graph rewrite, old-claim changes or completion claim.',[str(packet),str(preimage)]+[str(p) for p in paths],name+'.json',dict(new_claims=[dict(id='allocated claim ID',statement='fully qualified standalone producer fact',status='supported',owner='source-owner',sources=[dict(source_id=baseline['source_id'],version=baseline['commit'],path='exact assigned path',line_start=1,line_end=1,excerpt_sha256='computed exact ordered range hash')])],new_nodes=[dict(id='allocated node ID or omit when existing endpoints suffice',kind='process|entity|store',label='evidenced scoped endpoint',status='supported',claim_ids=['allocated new claim ID'])],new_edges=[dict(id='allocated edge ID',source='existing or allocated raw node ID',destination='existing or allocated raw node ID',claim_ids=['allocated new claim ID'])]))
    task['flow_projection']=spec
    write(root/'control/tasks'/(name+'.json'),task)
    queue_path=root/'control/convergence-queue.json';queue=read(queue_path)
    if not any(t['name']==name for t in queue['tasks']):queue['tasks'].append(task)
    write(queue_path,queue)
    return task


def review_tasks(data, job_id):
    """Independent review of only appended objects, bound to raw native output."""
    from . import jobs, review
    from .common import write
    root,job=jobs.job_root(data,job_id)
    if job['status'] not in ('blocked','interrupted'):raise ValueError('Flow review needs a stopped job')
    qpath=root/'control/convergence-queue.json';queue=read(qpath);tasks=[]
    for original in list(queue['tasks']):
        if not original.get('flow_projection'):continue
        if not review.task_state(data,job_id,original['output'])['completed']:raise ValueError('Flow proposal is incomplete')
        transport=review.attest_review_transport(root,original);spec=original['flow_projection'];value=read(original['output'])
        proposal_path=Path(original['output']);amendment=None
        register=root/'control/flow-amendments.json'
        if register.exists():
            amendment=next((x for x in reversed(read(register)) if x['original_task']==original['name'] and x['original_proposal_sha256']==digest(proposal_path.read_bytes())),None)
            if amendment:
                proposal_path=Path(amendment['proposal'])
                if digest(proposal_path.read_bytes())!=amendment['proposal_sha256']:raise ValueError('Flow amendment changed')
                value=read(proposal_path)
        claims=[c for c in value['claims'] if c['id'] in spec['claim_ids']]
        nodes=[n for n in value['document']['nodes'] if n['id'] in spec['node_ids']]
        edges=[e for e in value['document']['edges'] if e['id'] in spec['edge_ids']]
        signature=digest(proposal_path.read_bytes());name='flow_review_'+signature[:20]
        existing=root/'control/tasks'/(name+'.json')
        if existing.exists():
            retained=read(existing)
            if review.task_state(data,job_id,retained['output'])['completed']:
                tasks.append(retained)
                continue
        packet=root/'control/flow-review-packets'/(name+'.json')
        write(packet,dict(snapshot_sha256=spec['review_snapshot_sha256'],proposal_sha256=signature,transport=transport,amendment=amendment,claims=claims,nodes=nodes,edges=edges,existing_nodes=[{k:v for k,v in n.items() if k in ('id','kind','label','claim_ids')} for n in value['document']['nodes'] if n['id'] not in spec['node_ids']],facet=read(original['inputs'][0])['facet'],source_paths=read(original['inputs'][0])['source_paths']))
        task=jobs.task(root,name,'Independently counter-verify ONLY appended claims, nodes and edges in the packet against the exact supplied pinned local source. Return one review for every appended object. Verify every standalone assertion, controlling condition, request/reply direction, encoder/profile selection, error/non-error exit and actual FSM applicability. Distinguish local configured profile from deployed endpoint and external implementation. Do not treat action registration or a similarly named FSM gate as proof of invocation. DFD edges must have a meaningful evidence-supported exchange, not invent data flow from mere control adjacency. Primary uncertainty field is optional; concrete qualifiers and own citations are substantive. Do not re-review unchanged old content or claim original scope complete. Return exact local evidence in each reason.',[str(packet)]+read(original['inputs'][0])['source_paths'],name+'.json',dict(proposal_sha256=signature,reviews=[dict(kind='claim|node|edge',id='exact appended ID',verdict='supported|owned-unknown|defect',reason='exact local evidence and semantic reasoning')]))
        task['flow_review_projection']=dict(proposal=str(proposal_path),proposal_sha256=signature,expected=[dict(kind='claim',id=c['id']) for c in claims]+[dict(kind='node',id=n['id']) for n in nodes]+[dict(kind='edge',id=e['id']) for e in edges],snapshot_sha256=spec['review_snapshot_sha256'])
        write(root/'control/tasks'/(name+'.json'),task)
        if not any(t['name']==name for t in queue['tasks']):queue['tasks'].append(task)
        tasks.append(task)
    write(qpath,queue)
    return tasks


def amend(data, job_id, task_name, edge_updates=None, removed_edge_ids=None, node_parents=None):
    """Amend only independently flagged additions; retain raw proposals/reviews."""
    from . import jobs
    from .common import write
    root,job=jobs.job_root(data,job_id)
    if job['status'] not in ('blocked','interrupted'):raise ValueError('Amendment requires an idle blocked job')
    queue=read(root/'control/convergence-queue.json')
    task=next(t for t in queue['tasks'] if t['name']==task_name and t.get('flow_projection'))
    original=read(task['output']);root_signature=digest(Path(task['output']).read_bytes());signature=root_signature;base_proposal=task['output']
    register=root/'control/flow-amendments.json'
    if register.exists():
        previous=next((x for x in reversed(read(register)) if x['original_task']==task_name and x['original_proposal_sha256']==root_signature),None)
        if previous:
            base_proposal=previous['proposal'];signature=digest(Path(base_proposal).read_bytes())
            if signature!=previous['proposal_sha256']:raise ValueError('Previous flow amendment changed')
            original=read(base_proposal)
    evidence=next(t for t in queue['tasks'] if t.get('flow_review_projection',{}).get('proposal_sha256')==signature)
    from . import review
    if not review.task_state(data,job_id,evidence['output'])['completed']:raise ValueError('Amendment lacks completed independent review')
    attestation=review.attest_review_transport(root,evidence)
    result=read(evidence['output']);flagged={r['id'] for r in result['reviews'] if r['kind']=='edge' and r['verdict']=='defect'}
    updates=edge_updates or {};removed=set(removed_edge_ids or []);parents=node_parents or {}
    if not flagged or not (set(updates)|removed) or not (set(updates)|removed)<=flagged or set(updates)&removed:
        raise ValueError('Amendments may touch only exact independently flagged edges')
    spec=task['flow_projection'];before_nodes={n['id']:n for n in original['document']['nodes']};all_claims={c['id'] for c in original['claims']}
    if not set(parents)<=set(spec['node_ids']) or any(p not in before_nodes or before_nodes[p]['kind']!='process' for p in parents.values()):
        raise ValueError('Hierarchy amendment needs allocated child and existing owned process')
    value=copy.deepcopy(original)
    for n in value['document']['nodes']:
        if n['id'] in parents:n['parent_process']=parents[n['id']]
    edges=[]
    for old in value['document']['edges']:
        if old['id'] in removed:continue
        edge=copy.deepcopy(old)
        if old['id'] in updates:
            patch=updates[old['id']]
            if not patch or not set(patch)<={'source','destination','claim_ids','label'}:raise ValueError('Flow amendment cannot rewrite unrelated fields')
            edge.update(copy.deepcopy(patch))
            if edge['source'] not in before_nodes or edge['destination'] not in before_nodes or not edge.get('label') or not edge['claim_ids'] or not set(edge['claim_ids'])<=all_claims:
                raise ValueError('Amended flow needs explicit meaning, existing endpoints and real claims')
        edges.append(edge)
    if not any(e['id'] in set(spec.get('edge_ids',[x['id'] for x in original['document']['edges']])) for e in edges):raise ValueError('Flow amendment must retain an evidenced exchange')
    value['document']['edges']=edges
    amendment=dict(original_task=task_name,original_proposal_sha256=root_signature,base_proposal=base_proposal,base_proposal_sha256=signature,review_task=evidence['name'],review_sha256=digest(Path(evidence['output']).read_bytes()),review_transport=attestation,edge_updates=updates,removed_edge_ids=sorted(removed),node_parents=parents,claims_unchanged=True,original_failed_artifacts_preserved=True)
    import json
    identity=digest(json.dumps(amendment,sort_keys=True).encode());path=root/'outputs/flow-amendments'/(identity+'.json');write(path,value)
    amendment.update(proposal=str(path),proposal_sha256=digest(path.read_bytes()),original_scope_complete=False)
    register=root/'control/flow-amendments.json';records=read(register) if register.exists() else []
    if not any(x['proposal_sha256']==amendment['proposal_sha256'] for x in records):write(register,records+[amendment])
    return amendment
