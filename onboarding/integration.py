"""App-owned analyst probe; acceptance uses independent MCP transport receipts."""
import re
import uuid
from . import jobs
from .common import read, write, now, digest
from .graphlib.store import GraphStore

REQUIRED={'find_conflicts','subgraph_touching','evidence_for','neighbors','trace','undocumented_in_code','cypher','practices','overview','generate'}


def tasks(data,job_id):
    root,_=jobs.job_root(data,job_id)
    interrupted=root/'control/mcp-stale-probe.json'
    if interrupted.exists() and read(interrupted).get('phase')=='stale': rebuild_probe_index(data,job_id)
    store=GraphStore(root/'graph/graph.json');signature=digest(store.path.read_bytes())
    graph='implemented' if 'implemented' in store.names('primary') else store.names('primary')[0]
    node=next(iter(store.graphs[graph]),None)
    if node is None: raise ValueError('No real graph node available for mounted-tool acceptance')
    trace_node=next(iter(store.graphs.get('traceability',{})),None)
    if trace_node is None: raise ValueError('No real traceability node available for mounted-tool acceptance')
    packet={'job_id':job_id,'snapshot_sha256':signature,'started_at':now(),'graph':graph,'node_id':node,'trace_node_id':trace_node,'required_tools':sorted(REQUIRED)}
    packet['topic_claim_id']=next(iter(store.meta['claims']))
    probe_id=uuid.uuid4().hex[:12]
    packet['probe_id']=probe_id
    path=root/'control/mcp-probes'/(probe_id+'.json');write(path,packet)
    write(root/'control/mcp-probe.json',packet)
    instruction='Explicit graph-query integration check. Use ONLY the ACTUAL mounted onboarding MCP tools, never Python/shell/direct dispatch as a substitute. Read the packet for job_id, graph, node_id and trace_node_id. Invoke all required named tools with their actual signatures: find_conflicts and undocumented_in_code use traceability; trace uses graph traceability and trace_node_id; neighbors/subgraph_touching/evidence_for use the provided primary node_id and graph. Call practices. Call cypher with a real arbitrary traversal: MATCH (a:`g_'+graph+'`)-[r:`f_'+graph+'`]->(b:`g_'+graph+'`) RETURN a.id,r.id,b.id LIMIT 5. Also submit CREATE (:Evidence {id:"negative-write-probe"}) and record the actual rejected-write result. Return the assigned envelope with snapshot_sha256 and checks mapping each actual tool name to raw results/errors. Missing tools are an integration failure, not permission to invent results. No source writes, other jobs, credentials or agent launches.'
    instruction+=' Call overview with profile presentable, lens BUSINESS and scope equal to packet topic_claim_id. Call generate with kind topic, profile verification, lens TECHNICAL and the same exact scope. These bounded derived views test the actual agent-facing generators; they do not replace the full solution outputs. No authoritative graph or source mutation.'
    name='mcp_probe_'+probe_id
    return [jobs.task(root,name,instruction,[str(path)],name+'.json',{'snapshot_sha256':signature,'checks':{}})]


def verify(data,job_id):
    root,_=jobs.job_root(data,job_id);packet=read(root/'control/mcp-probe.json')
    if digest((root/'graph/graph.json').read_bytes())!=packet['snapshot_sha256']: raise ValueError('MCP probe snapshot changed')
    actual=[read(p) for p in (root/'receipts/mcp').glob('*.json')]
    actual=[r for r in actual if r['at']>=packet['started_at']]
    successful={r['tool'] for r in actual if r['ok'] and r['snapshot_sha256']==packet['snapshot_sha256']}
    rejected=[r for r in actual if r['tool']=='cypher' and not r['ok'] and r['snapshot_sha256']==packet['snapshot_sha256'] and 'CREATE' in r['arguments'].get('query','').upper() and re.search(r'read.only|write.*transaction',r.get('error',''),re.I)]
    result={'passed':REQUIRED<=successful and bool(rejected),'required':sorted(REQUIRED),'observed_successful':sorted(successful),'rejected_write_receipts':rejected,'transport_receipts':actual,'snapshot_sha256':packet['snapshot_sha256'],'stale_guard':'requires separate negative fixture; not implied by this probe'}
    write(root/'outputs/mcp-integration.json',result)
    if not result['passed']: raise ValueError('Actual mounted MCP acceptance incomplete; see outputs/mcp-integration.json')
    return result


def _index_probe_task(root,packet,phase):
    name='mcp_'+phase+'_'+packet['probe_id']
    path=root/'control/mcp-probes'/(name+'.json');write(path,packet)
    expected='The actual server must reject this query because its derived index is deliberately stale.' if phase=='stale' else 'The actual server must now return results after a verified index rebuild.'
    instruction='Explicit installed MCP freshness check. Use ONLY the actual mounted onboarding cypher tool for this packet job_id. Submit MATCH (n:Evidence) RETURN count(n) AS total. Record the raw tool result or error in checks. '+expected+' Do not substitute direct code, infer success, change any source/index or launch agents.'
    return [jobs.task(root,name,instruction,[str(path)],name+'.json',{'snapshot_sha256':packet['snapshot_sha256'],'checks':{}})]


def stale_tasks(data,job_id):
    from .graphlib.cypher import export_index
    root,_=jobs.job_root(data,job_id);graph=root/'graph/graph.json';signature=digest(graph.read_bytes())
    positive=read(root/'outputs/mcp-integration.json')
    if not positive['passed'] or positive['snapshot_sha256']!=signature: raise ValueError('Mounted positive queries must pass before the stale-index probe')
    packet={'job_id':job_id,'snapshot_sha256':signature,'probe_id':uuid.uuid4().hex[:12],'started_at':now(),'phase':'stale'}
    write(root/'control/mcp-stale-probe.json',packet)
    # Copy the already accepted graph with a byte-only difference into a negative
    # test input. No authoritative graph, source, or accepted snapshot is edited.
    fixture=root/'control/mcp-probes'/(packet['probe_id']+'-negative-index-input.json')
    fixture.parent.mkdir(parents=True,exist_ok=True);fixture.write_bytes(graph.read_bytes()+b'\n')
    export_index(fixture,root/'graph/index/graph.kuzu')
    return _index_probe_task(root,packet,'stale')


def verify_stale(data,job_id):
    root,_=jobs.job_root(data,job_id);packet=read(root/'control/mcp-stale-probe.json')
    if digest((root/'graph/graph.json').read_bytes())!=packet['snapshot_sha256']: raise ValueError('Freshness probe snapshot changed')
    actual=[read(p) for p in (root/'receipts/mcp').glob('*.json')]
    rejected=[r for r in actual if r['at']>=packet['started_at'] and r['tool']=='cypher' and not r['ok'] and r['snapshot_sha256']==packet['snapshot_sha256'] and 'index is stale' in r.get('error','').lower()]
    result={'passed':bool(rejected),'snapshot_sha256':packet['snapshot_sha256'],'rejected_stale_receipts':rejected,'authoritative_graph_unchanged':True}
    write(root/'outputs/mcp-stale-integration.json',result)
    if not result['passed']: raise ValueError('Actual mounted stale-index rejection is unproven')
    return result


def rebuild_probe_index(data,job_id):
    from .graphlib.cypher import export_index
    root,_=jobs.job_root(data,job_id)
    if not (root/'control/mcp-stale-probe.json').exists(): return {'not_started':True}
    packet=read(root/'control/mcp-stale-probe.json')
    graph=root/'graph/graph.json'
    if digest(graph.read_bytes())!=packet['snapshot_sha256']: raise ValueError('Freshness probe snapshot changed before rebuild')
    result=export_index(graph,root/'graph/index/graph.kuzu')
    write(root/'outputs/mcp-stale-rebuild.json',result)
    packet.update(phase='rebuilt',rebuilt_at=now());write(root/'control/mcp-stale-probe.json',packet)
    return result


def recovery_tasks(data,job_id):
    root,_=jobs.job_root(data,job_id);packet=read(root/'control/mcp-stale-probe.json')
    if packet['phase']!='rebuilt': raise ValueError('A verified rebuild is required before recovery queries')
    return _index_probe_task(root,packet,'recovery')


def verify_recovery(data,job_id):
    root,_=jobs.job_root(data,job_id);packet=read(root/'control/mcp-stale-probe.json')
    if digest((root/'graph/graph.json').read_bytes())!=packet['snapshot_sha256']: raise ValueError('Recovery probe snapshot changed')
    actual=[read(p) for p in (root/'receipts/mcp').glob('*.json')]
    successful=[r for r in actual if r['at']>=packet['rebuilt_at'] and r['tool']=='cypher' and r['ok'] and r['snapshot_sha256']==packet['snapshot_sha256']]
    rebuild=read(root/'outputs/mcp-stale-rebuild.json')
    result={'passed':bool(successful) and read(root/'outputs/mcp-stale-integration.json')['passed'] and rebuild.get('source_sha256')==packet['snapshot_sha256'] and rebuild.get('verification',{}).get('passed') is True,'snapshot_sha256':packet['snapshot_sha256'],'recovered_query_receipts':successful,'rebuild':rebuild}
    write(root/'outputs/mcp-stale-recovery.json',result)
    if not result['passed']: raise ValueError('Mounted query recovery after index rebuild is unproven')
    packet['phase']='verified';write(root/'control/mcp-stale-probe.json',packet)
    return result
