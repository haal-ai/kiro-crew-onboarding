"""Exercise a generated connection using real MCP stdio transport.

--replay-investigation reuses an already published analysis to verify the native
launch/status/result path. It does not invent a completed analyst result.
"""
import argparse
import asyncio
from datetime import timedelta
import json
import os
from pathlib import Path
import sys
import time
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from mcp import ClientSession,StdioServerParameters
from mcp.client.stdio import stdio_client
from onboarding import jobs
from onboarding.common import read,contained,digest


async def run(args):
    profile=read(Path(args.profile));name,config=next(iter(profile['mcpServers'].items()))
    env=dict(os.environ,**config['env']);root,job=jobs.job_root(Path(env['ONBOARDING_DATA_DIR']),env['ONBOARDING_JOB_ID'])
    params=StdioServerParameters(command=config['command'],args=config['args'],env=env)
    calls=[]
    async with stdio_client(params) as (incoming,outgoing):
        async with ClientSession(incoming,outgoing,read_timeout_seconds=timedelta(seconds=90)) as session:
            initialized=await session.initialize();tools=(await session.list_tools()).tools
            if any('job_id' in t.inputSchema.get('properties',{}) for t in tools):raise RuntimeError('Solution tool unexpectedly exposes workspace selection')
            async def call(tool,arguments):
                result=await session.call_tool(tool,arguments)
                if result.isError:raise RuntimeError(tool+': '+str(result.content))
                value=result.structuredContent or json.loads(next(c.text for c in result.content if c.type=='text'))
                calls.append(tool);return value
            overview=await call('solution_overview',{})
            dfd_status=await call('architecture',{'view':'dfd-status'})
            if dfd_status['dfd']['available']:await call('architecture',{'view':'dfd','limit':1})
            recent=await call('recent_changes',{'limit':2})
            rows=recent['result']['items']
            if rows:await call('change_details',{'change_id':rows[0]['id'],'file_limit':1})
            await call('search_changes',{'text':rows[0]['title'] if rows else 'changes','limit':1})
            if rows:await call('change_neighbors',{'node_id':rows[0]['id']})
            await call('find_related_code',{'text':rows[0]['title'] if rows else 'changes','limit':1})
            practices=await call('search_practices',{'limit':1})
            if practices['practices']:await call('practice_details',{'practice_id':practices['practices'][0]['id']})
            await call('architecture',{'view':'overview'})
            await call('glossary',{})
            await call('knowledge_concentration',{})
            assessments=[]
            if args.assessments:
                inputs=read(Path(args.assessments))
                if not isinstance(inputs,list) or not 1<=len(inputs)<=10:raise ValueError('Supply one to ten explicit assessments')
                for value in inputs:
                    evidence=await call('change_details',{'change_id':value['change_id']})
                    if evidence['result']['evidence_sha256']!=value['evidence_sha256']:raise ValueError('Assessment input is stale')
                    saved=await call('record_change_assessment',value)
                    assessments.append(dict(change_id=saved['change_id'],certainty=saved['certainty']))
                typed=await call('recent_changes',{'change_type':'fix','limit':2})
                if typed['snapshot_sha256']!=overview['coverage']['snapshot_sha256']:raise ValueError('Frozen history changed')
            analysis=None
            if args.replay_investigation:
                identifier=args.replay_investigation
                from onboarding.need_assist import valid_id,identity_for
                identifier=valid_id(identifier)
                if not (root/'outputs/needs'/identifier/'dossier.json').is_file():raise ValueError('Replay requires an existing published dossier')
                packet=read(root/'control/needs'/identifier/'evidence.json')
                if packet['snapshot_sha256']!=digest((root/'history/need-change.json').read_bytes()):raise ValueError('Replay snapshot is stale; refusing to launch different work')
                expected=identity_for(root,packet['snapshot_sha256'],packet['need'],packet['input_kind'],packet['fictitious'],bool(packet.get('spec_check',False)))
                if expected!=identifier:raise ValueError('Replay contract or supporting evidence changed; refusing a new analysis revision. Use an explicit analyze_need call for fresh work.')
                if packet.get('spec_check'):raise ValueError('Legacy specification comparisons are preserved but not offered by solution mate analysis; refusing to replay a different workflow')
                analysis=await call('analyze_need',dict(text=packet['need'],kind=packet['input_kind'],fictitious=packet['fictitious']))
                deadline=time.monotonic()+120
                while time.monotonic()<deadline:
                    state=await call('analysis_status',{'request_id':analysis['request_id']})
                    if state['phase'] in ('completed','blocked','interrupted'):break
                    await asyncio.sleep(1)
                else:raise TimeoutError('Analysis did not finish within the verification window; saved native work remains available')
                if state['phase']!='completed':raise RuntimeError('Analysis replay: '+json.dumps(state))
                dossier=await call('need_dossier',{'investigation_id':state['result']['id']})
                analysis=dict(request_id=analysis['request_id'],phase=state['phase'],investigation_id=state['result']['id'],publication_state=dossier['publication_state'])
            print(json.dumps(dict(server_key=name,server_name=initialized.serverInfo.name,job_id=job['id'],tools=len(tools),calls=calls,coverage_snapshot=overview['coverage']['snapshot_sha256'],code_dfd={k:dfd_status['dfd'][k] for k in ('enabled','available','phase','reconciled')},assessments=assessments,analysis=analysis),indent=2))


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--profile',required=True);parser.add_argument('--replay-investigation');parser.add_argument('--assessments',help='Explicit cited assessment JSON; records derived annotations through MCP')
    asyncio.run(run(parser.parse_args()))
