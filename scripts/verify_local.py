"""Real captured graph execution checks, with honest citation/installation limits."""
import asyncio
import base64
import hashlib
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import wave
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from onboarding.common import read,write,digest
from onboarding import jobs
from onboarding.graphlib.store import GraphStore
from onboarding.graphlib.cypher import export_index,execute
from onboarding.graphlib.query import find_conflicts
from onboarding.evidence import verify_claims
from onboarding.service import mcp_dispatch
from onboarding.views import generate
from onboarding.practices import validate
from onboarding.adapters import Adapter

ROOT=Path(__file__).resolve().parents[1]
RESULT={'version':'0.1.0 proof of concept','scope':'Real captured pilot evidence replay and standalone subprocess/protocol checks; no installed acceptance','checks':[],'unverified':['Dashboard installation','Agent-mounted MCP calls','Authenticated source capture through installed app','LLM graph extraction and flagged resolution through installed ctx.spawn','Browser visual and audible playback review','Teams/SharePoint connector wiring']}

def check(name,fn):
    try:
        evidence=fn();RESULT['checks'].append({'name':name,'status':'passed','evidence':evidence});print('PASS',name,flush=True)
        return evidence
    except Exception as exc:
        RESULT['checks'].append({'name':name,'status':'failed','error':str(exc)});print('FAIL',name,str(exc),flush=True)
    finally: write(ROOT/'proof/local-verification.json',RESULT)


def main():
    replay=ROOT/'proof/runtime/replay-20261016'
    records=read(replay/'evidence/records.json');baselines=read(replay/'evidence/baselines.json');candidate=replay/'graph/candidate.json';store=GraphStore(candidate)
    def citations():
        receipt=verify_claims(store.meta['claims'],replay,records,baselines);write(ROOT/'proof/citation-verification.json',receipt)
        if not receipt['passed']: raise ValueError(str(len(receipt['errors']))+' unresolved claims; '+str(receipt['verified_citations'])+' verified citations; proof/citation-verification.json')
        return receipt
    check('Exact local citation counter-verification',citations)
    check('Real graph standard node-link round-trip and connectivity',lambda:store.verify())
    data=ROOT/'proof/runtime/service-data';data.mkdir(parents=True,exist_ok=True)
    identifier='job_0000000000000001';workspace=data/'workspaces'/identifier;workspace.mkdir(parents=True,exist_ok=True)
    (workspace/'graph').mkdir(exist_ok=True);shutil.copyfile(candidate,workspace/'graph/graph.json')
    # This is a query/generation test workspace, not an accepted onboarding snapshot.
    job={'id':identifier,'name':'Captured pilot query verification','boundary':'Previously captured pilot graph; citation failures remain explicit','workspace':str(workspace),'status':'verification-fixture','phase':'query checks','progress':0,'created_at':'2026-10-16T00:00:00Z','config':{},'artifacts':[],'limitations':['Evidence replay only; full captures and installed acceptance unproven','See proof/citation-verification.json for unresolved evidence'],'sources':[],'gaps':[]}
    jobs.save(data,job);validate([],workspace,[],{})
    graph=workspace/'graph/graph.json';index=workspace/'graph/index/graph.kuzu'
    check('Kuzu actual rebuild and count verification',lambda:export_index(graph,index))
    def safety():
        counts=execute('MATCH (n:g_implemented) RETURN count(n) AS total',graph,index)
        truncated=execute('MATCH (n:g_implemented) RETURN n.id AS id',graph,index,max_rows=1)
        assert truncated['truncated'] and truncated['row_count']==1
        try: execute('CREATE (:Evidence {id: "write-probe"})',graph,index)
        except RuntimeError: pass
        else: raise AssertionError('Engine accepted write')
        original=graph.read_bytes()
        try:
            graph.write_bytes(original+b'\n')
            try: execute('MATCH (n:Evidence) RETURN count(n)',graph,index)
            except RuntimeError as exc: assert 'stale' in str(exc)
            else: raise AssertionError('Stale query accepted')
            export_index(graph,index)
            rebuilt=execute('MATCH (n:Evidence) RETURN count(n) AS total',graph,index)
        finally:
            graph.write_bytes(original);export_index(graph,index)
        return {'counts':counts,'write_rejected':True,'truncation':True,'stale_rejected':True,'rebuild_restored_queries':rebuilt}
    check('Engine write rejection, bounded results, stale rejection and rebuild',safety)
    def named():
        trace=store.names('traceability')[0];node=next(iter(store.graphs['implemented']));trace_node=next(iter(store.graphs[trace]))
        out={}
        for name,args in [('find_conflicts',{'graph':trace}),('undocumented_in_code',{'graph':trace}),('neighbors',{'graph':'implemented','node_id':node}),('subgraph_touching',{'graph':'implemented','node_id':node}),('evidence_for',{'graph':'implemented','node_id':node}),('trace',{'graph':trace,'node_id':trace_node})]:
            res=mcp_dispatch(name,dict(args,job_id=identifier),data);assert res['snapshot_sha256']==digest(graph.read_bytes());out[name]=len(res['result'])
        assert len(mcp_dispatch('find_conflicts',{'job_id':identifier,'graph':trace},data)['result'])==4
        return out
    check('Named tools on actual captured graph',named)
    def examples():
        import importlib.util
        spec=importlib.util.spec_from_file_location('example',ROOT/'examples/explore.py');m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
        return m.explore(data,identifier,'implemented')
    check('Executable registry-driven NetworkX/Cypher cookbook',examples)
    generated=[]
    def views():
        for profile in ('presentable','verification'):
            for lens in ('BUSINESS','TECHNICAL'):
                rec=generate(workspace,profile,lens);generated.append(rec)
                assert rec['snapshot_sha256']==digest(graph.read_bytes())
                out=workspace/rec['output'];assert '<svg' in (out/'context.svg').read_text()
                if profile=='verification': assert rec['canonical_comparisons']==80
        for kind,scope,lens in [('architecture',None,'TECHNICAL'),('process',os.environ.get('ONBOARDING_VERIFY_SCOPE','Example Solution'),'BUSINESS'),('topic',os.environ.get('ONBOARDING_VERIFY_SCOPE','Example Solution'),'BUSINESS')]:
            generated.append(generate(workspace,'presentable',lens,scope,kind))
        return [{'profile':r['profile'],'lens':r['lens'],'kind':r['kind'],'canonical_comparisons':r['canonical_comparisons'],'output':r['output']} for r in generated]
    check('All profile/lens combinations and requested document views with real SVG',views)
    def local():
        source={'id':'source_1','type':'local','location':str(ROOT/'skills/onboarding'),'owner':'app-owner'}
        adapter=Adapter(source,workspace);audit=adapter.audit();assert audit['access_state']=='reachable'
        records,coverage=adapter.capture();assert coverage['complete'] and len(records)>=5
        raw=workspace/records[0]['local_path'];assert digest(raw.read_bytes())==records[0]['sha256']
        return {'real_local_read':audit,'documents':len(records),'coverage':coverage}
    check('Actual local source access and immutable full-folder capture',local)
    async def protocol():
        from mcp import ClientSession,StdioServerParameters
        from mcp.client.stdio import stdio_client
        env=dict(os.environ,ONBOARDING_DATA_DIR=str(data))
        async with stdio_client(StdioServerParameters(command='bash',args=[str(ROOT/'scripts/mcp.sh')],env=env)) as (reader,writer):
            async with ClientSession(reader,writer) as session:
                await session.initialize();available=await session.list_tools();names=[t.name for t in available.tools]
                for name in ('find_conflicts','subgraph_touching','evidence_for','neighbors','trace','undocumented_in_code','cypher','overview','generate','practices'): assert name in names
                reply=await session.call_tool('find_conflicts',{'job_id':identifier,'graph':store.names('traceability')[0]})
                assert not reply.isError
                result=json.loads(reply.content[0].text);assert len(result['result'])==4
                cy=await session.call_tool('cypher',{'job_id':identifier,'query':'MATCH (n:Evidence) RETURN count(n) AS count'})
                assert not cy.isError
                return {'tools':names,'canonical_conflicts':4,'transport':'real stdio MCP initialize/list_tools/call_tool','installed_agent_mount_proven':False}
    check('Actual MCP protocol client reaches standalone server',lambda:asyncio.run(protocol()))
    def forge():
        # Render a bounded real graph-derived scope, including context and process narrative.
        rec=generate(workspace,'presentable','BUSINESS','REC-032','presentation')
        assert rec['diagram']['selected_nodes']>0
        p=rec['presentation'];assert p['slides']>=3 and all(p['audio_bytes'])
        write(ROOT/'proof/forge-integrated.json',rec)
        return p
    check('Actual graph-to-Presentation-Forge narrated deck',forge)
    def old_deck():
        import re
        html=(ROOT/'proof/forge-prototype/output/deck.html').read_text();src=json.loads(re.search(r'const narrationAudioSrcs\s*=\s*(\[.*?\]);',html,re.S)[1]);assert src
        import io
        wav=wave.open(io.BytesIO(base64.b64decode(src[0].split(',',1)[1])));duration=wav.getnframes()/wav.getframerate();assert duration>1
        return {'slides':len(src),'duration_seconds':duration,'html_sha256':digest(html.encode())}
    check('Previous saved narrated deck bytes independently reverified',old_deck)
    RESULT['service_test_job']={'data_dir':str(data),'job_id':identifier,'workspace':str(workspace),'accepted_onboarding':False}
    write(ROOT/'proof/local-verification.json',RESULT)
    print('RESULT',[(x['name'],x['status']) for x in RESULT['checks']])

if __name__=='__main__': main()
