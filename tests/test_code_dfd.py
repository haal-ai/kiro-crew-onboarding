import asyncio
import copy
import hashlib
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock,patch
import networkx as nx
from onboarding import code_dfd,code_knowledge,jobs
from onboarding.common import read,write,digest
from onboarding.recovery import pending
from backend import runtime
from onboarding.solution_client import SolutionClient


class CodeDFD(unittest.TestCase):
    def fixture(self,root):
        baselines={};sources=[];graph=nx.MultiDiGraph()
        for i,(repository,text) in enumerate([('https://github.com/example/sender','send("orders", payload);\n'),('https://github.com/example/receiver','receive("orders", handler);\n')]):
            sha=str(i+1)*40;path='code'+str(i);(root/path).write_text(text)
            baselines[repository]=dict(source_id='source_'+str(i),commit=sha,local_path='tree',capture_kind='pinned-files',captured_at='2026-10-17T00:00:00Z',files={'entry.cpp':dict(local_path=path,commit=sha,sha256=digest(text.encode()),git_blob_sha=hashlib.sha1(b'blob '+str(len(text.encode())).encode()+b'\0'+text.encode()).hexdigest())})
            sources.append(dict(source_id='source_'+str(i),version=sha,repository=repository,commit=sha,path='entry.cpp',line_start=1,line_end=1,excerpt=text.strip(),symbol='entry'))
            graph.add_node('process'+str(i),kind='process',label=repository.rsplit('/',1)[1],repository=repository,claim_ids=[])
        graph.graph.update(claims={},baselines=baselines,gaps=[])
        write(root/'evidence/capture.json',dict(records=[],baselines=baselines,captured_at='2026-10-17T00:00:00Z',gaps=[]))
        proposal=dict(claims=[dict(id='cross:orders',statement='Sender delivers orders to receiver',status='supported',owner='solution-owner',sources=sources)],edges=[dict(id='orders',source='process0',destination='process1',label='order payload',claim_ids=['cross:orders'])],unresolved=[],examined_scope=['sender/entry.cpp','receiver/entry.cpp'])
        return nx.node_link_data(graph,edges='edges'),proposal

    def test_code_evidence_required_at_both_endpoints_and_topology_preserved(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);base,value=self.fixture(root)
            bound=code_dfd.validate(root,base,value)
            self.assertIn('/blob/',bound['claims'][0]['sources'][0]['uri'])
            one_sided=copy.deepcopy(value);one_sided['claims'][0]['sources'].pop()
            with self.assertRaisesRegex(ValueError,'both endpoints'):code_dfd.validate(root,base,one_sided)
            wrong=copy.deepcopy(value);wrong['edges'][0]['destination']='absent'
            with self.assertRaisesRegex(ValueError,'existing endpoints'):code_dfd.validate(root,base,wrong)
            with self.assertRaisesRegex(ValueError,'replace local topology'):code_dfd.validate(root,base,dict(value,nodes=[]))
            wrong=copy.deepcopy(value);wrong['claims'][0]['sources'][0]['excerpt']='deploy orders'
            with self.assertRaises(ValueError):code_dfd.validate(root,base,wrong)

    def test_empty_connections_are_honest_and_unused_claims_are_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);base,value=self.fixture(root)
            empty=dict(claims=[],edges=[],unresolved=[dict(source='sender',destination='receiver',reason='Route not established')],examined_scope=['entry.cpp'])
            self.assertEqual(code_dfd.validate(root,base,empty)['edges'],[])
            with self.assertRaisesRegex(ValueError,'support a proposed exchange'):code_dfd.validate(root,base,dict(value,edges=[]))

    def test_reconciled_publication_requires_independent_complete_review(self):
        with tempfile.TemporaryDirectory() as tmp:
            data=Path(tmp)/'data';job=jobs.create(data,dict(name='generic',boundary='code',sources=[dict(type='git',location='https://github.com/example/sender')]))
            root=Path(job['workspace']);base,value=self.fixture(root);identifier='a'*20
            folder=root/'control/code-knowledge'/identifier
            write(folder/'plan.json',dict(capability='architecture'))
            write(folder/'repository-result.json',dict(reviewed_tasks=2,total_tasks=2))
            raw=root/'outputs/architecture'/identifier/'architecture.json';write(raw,base);before=raw.read_bytes()
            author=code_dfd.prepare(data,job['id'],identifier);write(author['output'],value)
            self.assertEqual(code_dfd.prepare(data,job['id'],identifier),author)
            with patch('onboarding.review.task_state',return_value={'completed':True}):check=code_dfd.review_task(data,job['id'],identifier)
            write(check['output'],dict(passed=True,findings=[],covered_edge_ids=[]))
            with patch('onboarding.review.task_state',return_value={'completed':True}),patch('onboarding.review.attest_review_transport',side_effect=[dict(spawn_id='author'),dict(spawn_id='author')]):
                with self.assertRaisesRegex(ValueError,'independent'):code_dfd.finish(data,job['id'],identifier)
            with patch('onboarding.review.task_state',return_value={'completed':True}),patch('onboarding.review.attest_review_transport',side_effect=[dict(spawn_id='author'),dict(spawn_id='reviewer')]):
                with self.assertRaisesRegex(ValueError,'complete independent review'):code_dfd.finish(data,job['id'],identifier)
            self.assertFalse((root/'outputs/architecture-current.json').exists())
            write(check['output'],dict(passed=True,findings=[],covered_edge_ids=['orders']))
            with patch('onboarding.review.task_state',return_value={'completed':True}),patch('onboarding.review.attest_review_transport',side_effect=[dict(spawn_id='author'),dict(spawn_id='reviewer')]):receipt=code_dfd.finish(data,job['id'],identifier)
            self.assertTrue(receipt['reconciliation']['reviewed'])
            self.assertEqual(raw.read_bytes(),before)
            merged=read(root/receipt['directory']/'architecture.json')
            self.assertEqual(merged['nodes'],base['nodes']);self.assertEqual(len(merged['edges']),1)
            self.assertEqual(read(root/'outputs/architecture-current.json'),receipt)

    def test_onboarding_option_is_optional_and_reconciliation_resumes(self):
        with tempfile.TemporaryDirectory() as tmp:
            config=dict(name='generic',boundary='code',sources=[dict(type='git',location='https://github.com/example/sender')])
            job=jobs.create(tmp,config);self.assertFalse(job['config']['code_dfd'])
            opted=jobs.create(tmp,dict(config,code_dfd=True));self.assertTrue(opted['config']['code_dfd'])
            with self.assertRaisesRegex(ValueError,'boolean'):jobs.create(tmp,dict(config,code_dfd='true'))
            write(Path(opted['workspace'])/'control/v2-architecture-status.json',dict(phase='reconciling'))
            self.assertEqual(pending(tmp)[0]['code'],['architecture'])

    def test_repository_tasks_exclude_documents_and_reuse_saved_identities(self):
        with tempfile.TemporaryDirectory() as tmp:
            job=jobs.create(tmp,dict(name='generic',boundary='code',sources=[dict(type='git',location='https://github.com/example/sender')]))
            root=Path(job['workspace']);self.fixture(root)
            def command(args,**kw):
                if args[1]=='rev-parse':return '1'*40 if str(kw['cwd']).endswith('sender') else '2'*40
                if args[1]=='status':return ''
                return 'entry.cpp\n'
            cap=read(root/'evidence/capture.json')
            for repo,b in cap['baselines'].items():b['local_path']=repo.rsplit('/',1)[1]
            write(root/'evidence/capture.json',cap)
            with patch('onboarding.code_knowledge.command',side_effect=command):plan=code_knowledge.prepare(tmp,job['id'],'architecture')
            self.assertEqual(len(plan['tasks']),2)
            self.assertTrue(all(len(t['inputs'])==1 for t in plan['tasks']))
            self.assertTrue(all('Do not consult specs' in t['instructions'] for t in plan['tasks']))
            with patch('onboarding.code_knowledge.command') as capture:self.assertEqual(code_knowledge.prepare(tmp,job['id'],'architecture'),plan);capture.assert_not_called()


class DFDOrchestration(unittest.IsolatedAsyncioTestCase):
    async def test_repositories_then_independent_reconciliation_before_publication(self):
        calls=[];states=[];analyzed=[]
        async def call(ctx,op,args,**kw):
            calls.append(op)
            if op=='v2_status':
                if 'update' in args:states.append(args['update'])
                return states[-1] if states else {}
            if op=='code_knowledge_prepare':return dict(id='a'*20,tasks=[{'name':'repo_a'},{'name':'repo_b'}])
            if op=='code_knowledge_review_tasks':return [{'name':'check_a'},{'name':'check_b'}]
            if op=='code_knowledge_finish':self.assertFalse(args['publish']);return dict(id='a'*20,gaps=[])
            if op=='code_dfd_prepare':return {'name':'reconcile'}
            if op=='code_dfd_review_task':return {'name':'reconcile_check'}
            if op=='code_dfd_finish':return dict(gaps=[],reconciliation={'reviewed':True})
            raise AssertionError(op)
        async def analyze(ctx,job,tasks,**kw):analyzed.extend(t['name'] for t in tasks)
        with patch.object(runtime,'call',side_effect=call),patch.object(runtime,'analyze',side_effect=analyze),patch.object(runtime,'CODE_ACTIVE',{}),patch.object(runtime,'ACTIVE',{}),patch.object(runtime,'CODE_SEMAPHORE',asyncio.Semaphore(2)):
            await runtime._start_code(None,'fixture','architecture')
            await runtime.CODE_ACTIVE[('fixture','architecture')]
        self.assertEqual(analyzed,['repo_a','repo_b','check_a','check_b','reconcile','reconcile_check'])
        self.assertEqual([s['phase'] for s in states],['preparing','extracting','reviewing','reconciling','reviewing-reconciliation','completed'])
        self.assertLess(calls.index('code_dfd_review_task'),calls.index('code_dfd_finish'))

    async def test_capture_runs_dfd_only_when_opted_in_and_after_history(self):
        for enabled in (False,True):
            calls=[]
            async def call(ctx,op,args=None,**kw):
                calls.append(op)
                if op=='get':return dict(config=dict(workflow='history-v2',code_dfd=enabled),workspace='/unused',gaps=[])
                if op=='history_build':return dict(needs=1,gaps=[])
                return {}
            with patch.object(runtime,'call',side_effect=call),patch.object(runtime,'start_code',new_callable=AsyncMock) as start,patch.object(runtime,'ACTIVE',{}):
                await runtime.pipeline(None,'fixture')
                self.assertEqual(start.await_count,int(enabled))
            self.assertIn('history_build',calls)


class DFDAgentAccess(unittest.TestCase):
    def fixture(self,data):
        job=jobs.create(data,dict(name='generic',boundary='code',sources=[dict(type='git',location='https://github.com/example/sender')]))
        root=Path(job['workspace']);graph=nx.MultiDiGraph()
        graph.add_node('sender',kind='process',label='Sender',repository='A',claim_ids=['send'])
        graph.add_node('receiver',kind='process',label='Receiver',repository='B',claim_ids=['receive'])
        graph.add_edge('sender','receiver',id='orders',label='Order payload',claim_ids=['send','receive'])
        graph.graph.update(baselines={'A':{'commit':'a'*40},'B':{'commit':'b'*40}},claims={i:dict(statement=i,sources=[dict(path='entry.cpp',commit=i,uri='https://example/'+i)]) for i in ('send','receive')})
        write(root/'outputs/dfd/architecture.json',nx.node_link_data(graph,edges='edges'))
        write(root/'outputs/architecture-current.json',dict(directory='outputs/dfd',reconciliation={'reviewed':True},gaps=[{'reason':'Unknown external route'}]))
        return job,root,SolutionClient(data,job['id'])

    def test_disabled_pending_and_published_are_explicit_and_do_not_launch_work(self):
        with tempfile.TemporaryDirectory() as tmp:
            job,root,client=self.fixture(tmp)
            self.assertIsNone(client.code_dfd()['result'])
            self.assertFalse(client.query('code_architecture',view='dfd-status')['dfd']['enabled'])
            with self.assertRaisesRegex(ValueError,'No enabled'):client.code_dfd_graph()
            write(root/'control/code-dfd-option.json',dict(enabled=True))
            (root/'outputs/architecture-current.json').unlink()
            write(root/'control/v2-architecture-status.json',dict(phase='reconciling'))
            result=client.code_dfd();self.assertTrue(result['dfd']['enabled']);self.assertFalse(result['dfd']['available']);self.assertEqual(result['dfd']['phase'],'reconciling')
            write(root/'outputs/architecture-current.json',dict(directory='outputs/dfd',reconciliation={'reviewed':True},gaps=[]))
            self.assertTrue(client.code_dfd()['dfd']['reconciled'])
            self.assertFalse((root/'control/tasks').exists())

    def test_focused_queries_preserve_cross_repository_evidence_and_frozen_python_graph(self):
        with tempfile.TemporaryDirectory() as tmp:
            job,root,client=self.fixture(tmp);write(root/'control/code-dfd-option.json',dict(enabled=True))
            content=(root/'outputs/dfd/architecture.json').read_bytes()
            result=client.code_dfd(repository='A')
            self.assertEqual({n['id'] for n in result['result']['nodes']},{'sender','receiver'})
            self.assertEqual(set(result['result']['claims']),{'send','receive'})
            self.assertTrue(result['dfd']['gaps'])
            self.assertEqual(result['snapshot_sha256'],digest(content))
            self.assertFalse(client.code_dfd(node_id='sender',depth=0)['result']['edges'])
            with self.assertRaisesRegex(ValueError,'Unknown repository'):client.code_dfd(repository='foreign')
            with self.assertRaisesRegex(ValueError,'outside'):client.code_dfd(repository='A',node_id='receiver')
            graph,signature=client.code_dfd_graph();self.assertEqual(signature,digest(content))
            with self.assertRaises(nx.NetworkXError):graph.add_node('invented')
            graph.nodes['sender']['label']='Changed local copy'
            self.assertEqual((root/'outputs/dfd/architecture.json').read_bytes(),content)

    def test_solution_overview_reloads_option_for_an_existing_client(self):
        with tempfile.TemporaryDirectory() as tmp:
            job,root,client=self.fixture(tmp)
            with patch.object(client,'query',return_value={}),patch('onboarding.change_enrichment.enrich',return_value=dict(counts={},input_sha256='hash',method='fixture')):
                self.assertFalse(client.overview()['available']['code_dfd'])
                job['config']['code_dfd']=True;jobs.save(tmp,job)
                self.assertTrue(client.overview()['available']['code_dfd'])


if __name__=='__main__':unittest.main()
