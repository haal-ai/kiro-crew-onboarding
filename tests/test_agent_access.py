import asyncio
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch,Mock,AsyncMock
import networkx as nx
from onboarding import jobs,agent_access
from onboarding.common import read,write
from onboarding.solution_client import SolutionClient


def fixture(data,name='Warehouse'):
    job=jobs.create(data,dict(name=name,boundary='Inventory code',sources=[dict(type='git',location='https://github.com/example/warehouse')]))
    root=Path(job['workspace'])
    graph=nx.DiGraph();graph.add_node('change:1',kind='need',title='Stock retry',repository='https://github.com/example/warehouse')
    write(root/'history/need-change.json',nx.node_link_data(graph,edges='edges'))
    write(root/'outputs/history-coverage.json',dict(needs=1,window={'months':12}))
    return job,root


class AgentAccessTests(unittest.TestCase):
    def test_export_is_bound_and_does_not_export_credentials(self):
        with tempfile.TemporaryDirectory() as temp:
            job,root=fixture(temp);other,other_root=fixture(temp,'Other')
            saved=agent_access.export(temp,job['id'],'http://localhost:5476','Warehouse')
            profile=read(root/saved['directory']/'mcp.json')
            entry=next(iter(profile['mcpServers'].values()))
            self.assertEqual(entry['env']['ONBOARDING_JOB_ID'],job['id'])
            token=agent_access.credential_path(root).read_text()
            self.assertNotIn(token,json.dumps(profile))
            self.assertTrue(agent_access.authorize(temp,job['id'],token))
            self.assertFalse(agent_access.authorize(temp,other['id'],token))
            self.assertFalse(agent_access.authorize(temp,job['id'],'wrong'))
            self.assertEqual(agent_access.credential_path(root).stat().st_mode&0o777,0o600)
            self.assertTrue((root/saved['directory']/'python-examples.zip').is_file())
            with self.assertRaises(ValueError):agent_access.export(temp,job['id'],'https://unrelated.example')

    def test_request_result_remains_bound_and_interruptions_are_explicit(self):
        with tempfile.TemporaryDirectory() as temp:
            job,root=fixture(temp);other,_=fixture(temp,'Other')
            first=agent_access.create_request(temp,job['id'],{'text':'Check retries'})
            self.assertEqual(agent_access.status(temp,job['id'],first['request_id'])['phase'],'interrupted')
            agent_access.finish_request(temp,job['id'],first['request_id'],{'phase':'completed','result':{'id':'dossier-a'}})
            second=agent_access.create_request(temp,job['id'],{'text':'Check a different need'})
            self.assertNotEqual(first['request_id'],second['request_id'])
            self.assertEqual(agent_access.status(temp,job['id'],first['request_id'])['result']['id'],'dossier-a')
            with self.assertRaises(FileNotFoundError):agent_access.status(temp,other['id'],first['request_id'])
            with self.assertRaises(ValueError):agent_access.status(temp,job['id'],'../other')

    def test_analysis_identity_preserves_contract_and_supporting_evidence(self):
        from onboarding.need_assist import identity_for
        from onboarding.common import digest
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);signature='a'*64
            expected=digest(json.dumps(['need-v2.3',signature,'Need','text',True]).encode())[:20]
            self.assertEqual(identity_for(root,signature,' Need ','text',True),expected)
            first=identity_for(root,signature,'Need','text',True,True)
            write(root/'evidence/supplemental-sources.json',{'documents':['new-evidence']})
            self.assertNotEqual(identity_for(root,signature,'Need','text',True,True),first)

    def test_python_client_is_bound_and_graph_changes_cannot_be_saved_back_accidentally(self):
        with tempfile.TemporaryDirectory() as temp:
            job,root=fixture(temp);other,_=fixture(temp,'Other');client=SolutionClient(temp,job['id'])
            result=client.query('history_coverage',job_id=other['id'])
            self.assertEqual(result['job_id'],job['id'])
            graph,signature=client.history_graph()
            self.assertEqual(len(signature),64)
            with self.assertRaises(nx.NetworkXError):graph.add_node('new')

    def test_analysis_reuses_native_app_auth_without_exporting_or_logging_tokens(self):
        with tempfile.TemporaryDirectory() as temp:
            job,root=fixture(temp);client=SolutionClient(temp,job['id'])
            agent_access.export(temp,job['id'],'http://localhost:5476')
            client.app_root=Path(temp)/'app';client.app_root.mkdir();(client.app_root/'.app_secret').write_text('fixture-app-secret')
            session=Mock();session.__enter__=Mock(return_value=session);session.__exit__=Mock(return_value=False)
            session.post.side_effect=[Mock(status_code=200,json=lambda:{'token':'fixture-native-token'}),Mock(status_code=202,json=lambda:{'request_id':'a'*32,'phase':'capturing-evidence'})]
            with patch('onboarding.solution_client.requests.Session',return_value=session):
                result=client.analyze_need('Inspect retry handling')
            self.assertEqual(result['request_id'],'a'*32)
            self.assertEqual(session.post.call_args_list[0].kwargs['headers']['X-App-Secret'],'fixture-app-secret')
            call=session.post.call_args_list[1]
            self.assertNotIn('fixture-native-token',call.args[0])
            self.assertIn('mc_token_5476=',call.kwargs['headers']['Cookie'])
            self.assertFalse(call.kwargs['allow_redirects'])
            self.assertNotIn('fixture-native-token',json.dumps(result))


class AgentMCPTests(unittest.IsolatedAsyncioTestCase):
    async def test_cli_binding_works_without_custom_environment(self):
        path=Path(__file__).resolve().parents[1]/'mcp/solution_server.py'
        spec=importlib.util.spec_from_file_location('cli_solution_mcp',path)
        module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
        with tempfile.TemporaryDirectory() as temp:
            job,_=fixture(temp)
            with patch.dict('os.environ',{},clear=True):
                client=module.configured_client(['--data-dir',temp,'--job-id',job['id'],'--solution-name','Warehouse'])
            self.assertEqual(client.job_id,job['id'])
            self.assertEqual(client.name,'Warehouse')
            self.assertIn(job['id'],str(await module.create_server(client).call_tool('solution_overview',{})))

    async def test_tools_are_solution_bound_and_saved_queries_work(self):
        path=Path(__file__).resolve().parents[1]/'mcp/solution_server.py'
        spec=importlib.util.spec_from_file_location('bound_solution_mcp',path);module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
        with tempfile.TemporaryDirectory() as temp:
            job,_=fixture(temp);server=module.create_server(SolutionClient(temp,job['id']))
            tools=await server.list_tools()
            self.assertEqual(len(tools),15)
            self.assertTrue(all('job_id' not in t.inputSchema.get('properties',{}) for t in tools))
            result=await server.call_tool('solution_overview',{})
            self.assertIn(job['id'],str(result))
            self.assertIn('analyze_need',{t.name for t in tools})
            architecture=next(t for t in tools if t.name=='architecture')
            self.assertIn('node_id',architecture.inputSchema['properties'])
            dfd=await server.call_tool('architecture',{'view':'dfd-status'})
            self.assertIn('disabled',str(dfd))

    async def test_native_analysis_completion_and_failure_have_separate_receipts(self):
        from backend import runtime
        with tempfile.TemporaryDirectory() as temp:
            job,root=fixture(temp);ctx=Mock(data_dir=Path(temp));state={}
            async def call(ctx,op,args=None,**kwargs):
                args=dict(args or {})
                if op.startswith('agent_access_'):return getattr(agent_access,op.removeprefix('agent_access_'))(temp,**args)
                if op=='v2_status':
                    if 'update' in args:state.clear();state.update(args['update'])
                    return dict(state)
                if op=='need_prepare':return {'id':'reviewed-need','task':{'name':'author'}}
                if op=='need_review_task':return {'name':'reviewer'}
                if op=='need_finish':return {'id':'reviewed-need','independent_review_passed':True}
                raise AssertionError(op)
            with patch.object(runtime,'call',side_effect=call),patch.object(runtime,'analyze',new_callable=AsyncMock) as analyze:
                receipt=await runtime.start_agent_need(ctx,job['id'],{'text':'Check inventory retries'})
                await runtime.NEED_ACTIVE[job['id']]
                result=agent_access.status(temp,job['id'],receipt['request_id'])
                self.assertEqual(result['phase'],'completed');self.assertEqual(analyze.await_count,2)
                self.assertEqual(state['agent_request_id'],receipt['request_id'])
                self.assertEqual(state['input']['text'],'Check inventory retries')
            with patch.object(runtime,'call',side_effect=call),patch.object(runtime,'analyze',side_effect=RuntimeError('Fixture analysis blocker')):
                receipt=await runtime.start_agent_need(ctx,job['id'],{'text':'Another need'})
                await runtime.NEED_ACTIVE[job['id']]
                self.assertEqual(agent_access.status(temp,job['id'],receipt['request_id'])['phase'],'blocked')

    async def test_interrupted_request_resumes_the_same_receipt_and_input(self):
        from backend import runtime
        with tempfile.TemporaryDirectory() as temp:
            job,root=fixture(temp);ctx=Mock(data_dir=Path(temp))
            receipt=agent_access.create_request(temp,job['id'],{'text':'Retain this input','fictitious':True,'spec_check':True})
            async def call(ctx,op,args):
                self.assertEqual(op,'agent_access_resume_input')
                return agent_access.resume_input(temp,**args)
            with patch.object(runtime,'call',side_effect=call),patch.object(runtime,'_start_need',new_callable=AsyncMock) as start:
                await runtime.resume_agent_need(ctx,job['id'],receipt['request_id'])
                start.assert_awaited_once_with(ctx,job['id'],receipt['input'],agent_request_id=receipt['request_id'])
            runtime.AGENT_NEED_ACTIVE.pop(job['id'],None)
