"""Actual installed MCP proof: native analyst plus independent stdio receipts."""
import json
from . import jobs,review
from .common import read,write,digest,now
from .history import load
from .v2_tasks import task

REQUIRED={'history_coverage','history_search','history_neighbors','handle_need','knowledge_risk','documentation_glossary'}
CONTRACT='inline-tool-arguments-v4-architecture-drilldown'


def prepare(data,job_id):
    root,job=jobs.job_root(data,job_id);graph,signature=load(root)
    path=root/'control/history-mcp-probe.json'
    need=next((dict(d,id=n) for n,d in graph.nodes(data=True) if d.get('kind')=='need'),None)
    if not need:raise ValueError('No real need available for MCP proof')
    required=set(REQUIRED)
    if (root/'outputs/need-current.json').exists():required.add('need_dossier')
    if (root/'outputs/architecture-current.json').exists():required.add('code_architecture')
    if (root/'outputs/practices-current.json').exists():required.add('practices')
    guide=root/'outputs/architecture-guide-current.json';guide_signature=digest(guide.read_bytes()) if guide.exists() else None
    if path.exists() and read(path).get('contract')==CONTRACT and read(path)['snapshot_sha256']==signature and read(path).get('guide_signature')==guide_signature and set(read(path)['required'])==required:return read(path)['task']
    probe_id=digest((CONTRACT+signature+str(sorted(required))+str(guide_signature)).encode())[:20]
    arguments={name:dict(job_id=job_id) for name in required}
    follow_up_calls=[]
    if 'code_architecture' in required and guide.exists():
        arguments['code_architecture']['view']='overview'
        repository=next(s['location'] for s in job['sources'] if s['type']=='git')
        follow_up_calls.append(dict(tool='code_architecture',arguments=dict(job_id=job_id,view='repository',repository=repository)))
    for name in ('history_search','handle_need'):arguments[name].update(text=need['title'],limit=1)
    arguments['history_neighbors']['node_id']=need['id']
    packet=dict(contract=CONTRACT,job_id=job_id,snapshot_sha256=signature,guide_signature=guide_signature,need_id=need['id'],search_text=need['title'],required=sorted(required),tool_arguments=arguments,follow_up_calls=follow_up_calls,started_at=now())
    evidence=root/'control/history-probes'/(probe_id+'.json');write(evidence,packet)
    instruction='Explicit graph-query integration check. All trusted call parameters are INLINE below; you do not need to read any file. Invoke EXACTLY the named tool_arguments AND every follow_up_calls item using their exact argument keys/values through the ACTUAL mounted onboarding MCP tools. Architecture overview and repository drill-down are separate calls; report what the selected repository does and its dependency/entry-point evidence where available, preserving rejected/unknown facts. Never use Python, shell or direct dispatch as a substitute for MCP execution. Do not guess empty values or call unready extra capabilities. This v2 job needs no accepted legacy graph. Return snapshot_sha256 and checks naming each actual tool, result identity/counts or concrete errors. Missing tools fail integration; never invent results. Do not copy the entire graph/risk report. No writes or other agent launches. Trusted app parameters: '+json.dumps(packet,ensure_ascii=False)
    probe=task(root,'history_mcp_'+probe_id,instruction,[evidence],dict(snapshot_sha256=signature,checks={}))
    write(path,dict(packet,task=probe));return probe


def finish(data,job_id):
    root,_=jobs.job_root(data,job_id);packet=read(root/'control/history-mcp-probe.json');probe=packet['task']
    if not review.task_state(data,job_id,probe['output'])['completed']:raise ValueError('MCP analyst probe incomplete')
    transport=review.attest_review_transport(root,probe)
    if digest((root/'history/need-change.json').read_bytes())!=packet['snapshot_sha256']:raise ValueError('MCP history snapshot changed')
    receipts=[read(p) for p in (root/'receipts/mcp').glob('*.json')]
    receipts=[r for r in receipts if r['at']>=packet['started_at'] and r['arguments'].get('job_id')==job_id]
    successful={r['tool'] for r in receipts if r['ok']}
    expected=[dict(tool=name,arguments=args) for name,args in packet['tool_arguments'].items()]+packet.get('follow_up_calls',[])
    missing=[call for call in expected if not any(r['ok'] and r['tool']==call['tool'] and all(r['arguments'].get(k)==v for k,v in call['arguments'].items()) for r in receipts)]
    result=dict(passed=set(packet['required'])<=successful and not missing,required=packet['required'],observed=sorted(successful),missing_calls=missing,transport=transport,receipts=receipts,snapshot_sha256=packet['snapshot_sha256'])
    write(root/'outputs/history-mcp-integration.json',result)
    if not result['passed']:raise ValueError('Mounted history MCP acceptance incomplete; see retained receipts')
    return result
