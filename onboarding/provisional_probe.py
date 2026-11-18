"""A real agent retrieves provisional practices; independent server receipts prove calls."""
import uuid
from . import jobs
from .common import read,write,digest,now
from .provisional import resolve


def tasks(data,job_id):
    root,_=jobs.job_root(data,job_id);graph,_,catalogue,receipt=resolve(root,'provisional');cat=read(catalogue)
    if not cat['established']:raise ValueError('No reviewed practice to demonstrate')
    probe=uuid.uuid4().hex[:12];packet=dict(job_id=job_id,publication='provisional',snapshot_sha256=receipt['graph_sha256'],started_at=now(),practice_ids=[p['id'] for p in cat['established']],language=cat['established'][0]['language'])
    path=root/'control/provisional-probes'/(probe+'.json');write(path,packet);write(root/'control/provisional-probe.json',packet)
    instructions='Use the ACTUAL mounted onboarding MCP tools only. Read the packet. Call practices with job_id, language and publication="provisional". Load the returned established entries as a code-review checklist: return their exact id, rule, currency and count of distinct pinned source links; preserve applicability. Weak observations are not rules. Then call cypher with publication="provisional" and query MATCH (n:Evidence) RETURN n.id, n.statement LIMIT 3. Submit CREATE (:Evidence {id:"provisional-read-only-probe"}) and record its actual rejection. Never edit product code or claim full acceptance. No shell/Python substitution for MCP, no other jobs or agents, no credentials. Return the assigned envelope.'
    return [jobs.task(root,'provisional_probe_'+probe,instructions,[str(path)],'provisional_probe_'+probe+'.json',dict(snapshot_sha256=packet['snapshot_sha256'],checklist=[dict(id='actual returned practice',rule='exact returned rule',currency='exact currency',source_links=3)],checks={}))]


def verify(data,job_id):
    root,_=jobs.job_root(data,job_id);packet=read(root/'control/provisional-probe.json');graph,_,catalogue,receipt=resolve(root,'provisional')
    if receipt['graph_sha256']!=packet['snapshot_sha256']:raise ValueError('Provisional release changed during probe')
    rows=[read(p) for p in (root/'receipts/mcp').glob('*.json')];rows=[r for r in rows if r['at']>=packet['started_at'] and r['arguments'].get('publication')=='provisional' and r['snapshot_sha256']==packet['snapshot_sha256']]
    positive={r['tool'] for r in rows if r['ok']};negative=[r for r in rows if not r['ok'] and r['tool']=='cypher' and 'CREATE' in r['arguments'].get('query','').upper() and ('read-only' in r.get('error','').lower() or 'read only' in r.get('error','').lower() or 'write transaction' in r.get('error','').lower())]
    candidates=[read(p) for p in (root/'control/tasks').glob('provisional_probe_*.json')]
    task=next(t for t in candidates if t['inputs']==[str(root/'control/provisional-probes'/(t['name'].removeprefix('provisional_probe_')+'.json'))] and read(t['inputs'][0])==packet)
    from .review import task_state,attest_review_transport
    if not task_state(data,job_id,task['output'])['completed']:raise ValueError('Probe lacks a completed native agent receipt')
    transport=attest_review_transport(root,task);result=read(task['output']);cat=read(catalogue);expected={e['id']:e for e in cat['established'] if e['language']==packet['language']}
    actual=result.get('checklist',[]);valid=len(actual)==len(expected) and len({p['id'] for p in actual})==len(actual)
    for row in actual:
        p=expected.get(row.get('id'));minimum=1 if p and p.get('practice_kind')=='review-decision' else 3
        valid=bool(valid and p and row.get('rule')==p['rule'] and row.get('currency')==p['currency'] and row.get('source_links',0)>=minimum)
    proof=dict(passed={'practices','cypher'}<=positive and bool(negative) and valid,publication_state='provisional',accepted=False,snapshot_sha256=packet['snapshot_sha256'],agent_transport=transport,observed_tools=sorted(positive),write_rejected=bool(negative),checklist=actual,server_receipts=rows)
    write(root/'outputs/provisional-agent-checklist-proof.json',proof)
    if not proof['passed']:raise ValueError('Agent retrieval or checklist proof is incomplete')
    return proof
