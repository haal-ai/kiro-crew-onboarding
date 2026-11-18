"""Reviewed cross-repository data exchanges over retained code-only extractions."""
import copy
import json
import shutil
import subprocess
from pathlib import Path
import networkx as nx
from . import jobs, review
from .common import read, write, contained, digest
from .code_knowledge import valid_id
from .v2_tasks import task


def prepare(data,job_id,plan_id):
    root,_=jobs.job_root(data,job_id)
    folder=root/'control/code-knowledge'/valid_id(plan_id)
    saved=folder/'reconciliation.json'
    if saved.exists():return read(saved)
    plan=read(folder/'plan.json')
    if plan['capability']!='architecture':raise ValueError('DFD reconciliation requires code architecture')
    base=root/'outputs/architecture'/plan_id/'architecture.json'
    graph=read(base)
    packet=folder/'reconciliation-evidence.json'
    write(packet,dict(baselines=graph['graph']['baselines'],repository_gaps=graph['graph']['gaps'],source_sha256=digest(base.read_bytes())))
    from .runner import EXTRACTION_SCHEMA
    instructions=('Reconcile the independently reviewed CODE-ONLY repository data-flow graphs into a solution view. '
        'Keep every existing node and local exchange unchanged; propose only cross-repository data exchanges between existing node IDs. '
        'Inspect actual pinned source at BOTH ends: protocol, configured route, payload and producer/consumer contract must establish the link. '
        'Similar names, build dependencies, call hierarchy and FSM control transitions are not data flows. '
        'Supply new supported claims with exact code citations at both endpoints for each exchange. '
        'No documentation/specification comparison, inferred edges, invented nodes, forced connectivity or deployment claims. '
        'List unresolved or ambiguous candidate connections with a reason; no evidenced cross-repository exchange is valid. '
        'Explain the examined boundary and remaining limits. This is a bounded reconciliation of the retained extractions, not another full extraction.')
    schema=dict(claims=EXTRACTION_SCHEMA['claims'],edges=EXTRACTION_SCHEMA['document']['edges'],unresolved=[dict(source='existing node or repository',destination='candidate node or repository',reason='missing or ambiguous code evidence')],examined_scope=['actual code paths checked'])
    author=task(root,'code_dfd_reconcile_'+plan_id,instructions,[packet,base],schema)
    write(saved,author);return author


def validate(root,base,proposal):
    """Bind exact pinned sources; reject topology replacement and one-sided links."""
    from .source_binding import bind
    from .evidence import verify_claims
    root=Path(root);cap=read(root/'evidence/capture.json')
    if cap['baselines']!=base['graph']['baselines']:raise ValueError('Repository baselines changed before reconciliation')
    value,_=bind(root,proposal,cap)
    if not isinstance(value.get('examined_scope'),list) or not value['examined_scope'] or not all(isinstance(p,str) and p.strip() for p in value['examined_scope']):raise ValueError('Reconciliation needs an examined scope')
    if not isinstance(value.get('unresolved'),list) or any(not isinstance(g,dict) or not g.get('reason') for g in value['unresolved']):raise ValueError('Unresolved connections need explicit reasons')
    if set(value)-{'claims','edges','unresolved','examined_scope'}:raise ValueError('Reconciliation cannot replace local topology')
    claims={c['id']:c for c in value['claims']}
    if len(claims)!=len(value['claims']) or set(claims)&set(base['graph']['claims']):raise ValueError('Reconciliation claim identities must be new and unique')
    if any(c.get('status')!='supported' or not c.get('sources') or any(not s.get('repository') or not s.get('path') or 'line_start' not in s for s in c['sources']) for c in claims.values()):raise ValueError('Reconciliation requires supported code citations')
    for claim in claims.values():
        for source in claim['sources']:
            baseline=cap['baselines'].get(source['repository'],{})
            if source.get('source_id')!=baseline.get('source_id') or source.get('version')!=baseline.get('commit'):raise ValueError('Reconciliation citation identity does not match its pinned repository')
    report=verify_claims(claims,root,[],cap['baselines'])
    if not report['passed']:raise ValueError('Reconciliation code evidence failed: '+str(report['errors']))
    nodes={n['id']:n for n in base['nodes']};seen={e.get('id',e.get('key')) for e in base['edges']};used=set()
    for edge in value['edges']:
        if not edge.get('id') or edge['id'] in seen:raise ValueError('Reconciliation edge identities must be unique')
        seen.add(edge['id'])
        if not edge.get('label') or edge.get('source') not in nodes or edge.get('destination') not in nodes:raise ValueError('Exchange must name existing endpoints and payload')
        a=nodes[edge['source']].get('repository');b=nodes[edge['destination']].get('repository')
        if not a or not b or a==b:raise ValueError('Reconciliation only adds cross-repository exchanges')
        ids=edge.get('claim_ids',[])
        if not ids or not set(ids)<=set(claims):raise ValueError('Exchange must cite new owned claims')
        sources={s['repository'] for i in ids for s in claims[i]['sources']}
        if not {a,b}<=sources:raise ValueError('Cross-repository exchange needs code evidence from both endpoints')
        used.update(ids)
    if used!=set(claims):raise ValueError('Reconciliation claims must support a proposed exchange')
    return value


def review_task(data,job_id,plan_id):
    root,_=jobs.job_root(data,job_id);folder=root/'control/code-knowledge'/valid_id(plan_id)
    saved=folder/'reconciliation-review.json'
    if saved.exists():return read(saved)
    author=read(folder/'reconciliation.json')
    if not review.task_state(data,job_id,author['output'])['completed']:raise ValueError('Reconciliation author is incomplete')
    base=read(root/'outputs/architecture'/plan_id/'architecture.json')
    validate(root,base,read(author['output']))
    instructions=('Independently verify every proposed cross-repository data exchange against pinned source at both endpoints. '
        'Check payload meaning, route/contract, preserved conditions and actual direction. Reject name similarity, control transitions, build dependencies and unsupported connections. '
        'Judge only this bounded proposal; do not impose exhaustive reverse engineering or new requirements. '
        'Check unresolved connections and examined scope remain honest. No code/document comparison. '
        'Return passed, concrete findings, and covered_edge_ids containing every proposed edge ID exactly once, including rejected edges.')
    check=task(root,'code_dfd_check_'+plan_id,instructions,[Path(author['output'])]+[Path(p) for p in author['inputs']],dict(passed=False,findings=['specific defects'],covered_edge_ids=['every proposed edge ID']))
    write(saved,check);return check


def finish(data,job_id,plan_id):
    root,_=jobs.job_root(data,job_id);folder=root/'control/code-knowledge'/valid_id(plan_id)
    author=read(folder/'reconciliation.json');check=read(folder/'reconciliation-review.json')
    if not review.task_state(data,job_id,check['output'])['completed']:raise ValueError('Reconciliation review is incomplete')
    a=review.attest_review_transport(root,author);b=review.attest_review_transport(root,check)
    if a['spawn_id']==b['spawn_id']:raise ValueError('Reconciliation reviewer must be independent')
    base=read(root/'outputs/architecture'/plan_id/'architecture.json');value=validate(root,base,read(author['output']));verdict=read(check['output'])
    ids=[e['id'] for e in value['edges']];covered=verdict.get('covered_edge_ids',[])
    if verdict.get('passed') is not True or verdict.get('findings') or len(covered)!=len(ids) or set(covered)!=set(ids):raise ValueError('Cross-repository reconciliation did not pass complete independent review')
    graph=nx.node_link_graph(copy.deepcopy(base),edges='edges')
    for edge in value['edges']:
        graph.add_edge(edge['source'],edge['destination'],key=edge['id'],**dict(edge,scope='cross-repository'))
    graph.graph['claims'].update({c['id']:c for c in value['claims']})
    unresolved=[dict(g,owner='solution-owner') for g in value['unresolved']]
    graph.graph['gaps']+=unresolved
    graph.graph['reconciliation']=dict(reviewed=True,author=a,reviewer=b,exchanges=len(ids),examined_scope=value['examined_scope'],unresolved=unresolved)
    output=root/'outputs/architecture'/plan_id/'reconciled';write(output/'architecture.json',nx.node_link_data(graph,edges='edges'))
    node_ids={n:'n'+str(i) for i,n in enumerate(graph)}
    dot='digraph Code {rankdir=LR; node [shape=box];\n'+'\n'.join(node_ids[n]+' [label='+json.dumps(d.get('label',n))+'];' for n,d in graph.nodes(data=True))+'\n'+'\n'.join(node_ids[u]+' -> '+node_ids[v]+' [label='+json.dumps(d['label'])+'];' for u,v,d in graph.edges(data=True))+'\n}'
    (output/'architecture.dot').write_text(dot)
    cmd=['dot','-Tsvg'] if shutil.which('dot') else ['node',str(Path(__file__).parent/'render.mjs')]
    (output/'architecture.svg').write_text(subprocess.run(cmd,input=dot,text=True,capture_output=True,timeout=90,check=True).stdout)
    receipt=dict(id=plan_id,capability='architecture',directory=str(output.relative_to(root)),gaps=graph.graph['gaps'],reconciliation=graph.graph['reconciliation'],coverage_complete=not graph.graph['gaps'],**{k:v for k,v in read(folder/'repository-result.json').items() if k in ('reviewed_tasks','total_tasks')})
    write(root/'outputs/architecture-current.json',receipt)
    write(root/'guidance/architecture.json',dict(receipt,instruction='Reviewed static code DFD. Read repository exclusions and unresolved connections; no deployment or exhaustive-coverage claim.'))
    return receipt
