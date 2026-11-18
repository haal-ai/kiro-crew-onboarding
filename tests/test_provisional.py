import copy
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from onboarding import model
from onboarding.common import write, digest
from onboarding.decision_ledger import reconcile, identity
from onboarding.provisional import project, resolve, publish
import test_invariants as fixture

class DecisionTests(unittest.TestCase):
    def observation(self,verdict,number='1',fingerprint='unchanged'):
        return dict(kind='claim',id='fact',fingerprint=fingerprint,context_sha256='fixed-scope-and-contract',verdict=verdict,reason='Source-backed decision',observation_id=number,recorded_at=number)
    def test_conflicting_review_does_not_replace_established_verdict(self):
        first=reconcile([self.observation('supported')]);second=reconcile([self.observation('defect','2')],first)
        item=next(iter(second['decisions'].values()))
        self.assertEqual('supported',item['established_verdict']);self.assertEqual('disputed',item['state'])
        self.assertEqual(2,len(item['observations']))
    def test_new_evidence_or_scope_has_separate_decision(self):
        a=self.observation('supported');b=self.observation('defect','2','changed')
        self.assertEqual(2,len(reconcile([a,b])['decisions']))
    def test_repeat_observation_is_idempotent(self):
        a=self.observation('supported');ledger=reconcile([a]);self.assertEqual(ledger,reconcile([a],ledger))

class ProjectionTests(unittest.TestCase):
    setUp=fixture.Invariants.setUp
    def test_supported_subset_is_valid_and_never_changes_original(self):
        source=model.build(self.root,[self.proposal],self.claims,{})
        before=source.path.read_bytes();result=project(source,{('claim','c1'):{'state':'supported'}},self.root/'publication/graph.json');result.save()
        self.assertEqual(before,source.path.read_bytes());self.assertEqual({'c1'},set(result.meta['claims']))
        self.assertFalse(result.meta['publication']['accepted']);self.assertTrue(result.validate())
    def test_disputed_claim_and_dependent_topology_are_excluded(self):
        source=model.build(self.root,[self.proposal],self.claims,{})
        result=project(source,{('claim','c1'):{'state':'disputed'}},self.root/'subset.json')
        self.assertEqual({},result.meta['claims']);self.assertEqual(0,len(result.graphs['intended']));self.assertTrue(result.validate())
    def test_dangling_source_is_rejected_before_publication(self):
        source=model.build(self.root,[self.proposal],self.claims,{})
        import json
        data=json.loads(source.path.read_text());data['primary_graphs']['intended']['edges'][0]['target']='invented'
        source.path.write_text(json.dumps(data));write(self.root/'graph/candidate.json',data)
        from onboarding import jobs
        with patch.object(jobs,'job_root',return_value=(self.root,{'boundary':'Fixed test scope'})):
            with self.assertRaises(Exception):publish(self.root,'fixture')
        self.assertFalse((self.root/'outputs/provisional-current.json').exists())
    def test_provisional_is_opt_in_and_tampered_graph_is_rejected(self):
        directory=self.root/'outputs/provisional/release';directory.mkdir(parents=True);graph=directory/'graph.json';graph.write_text('{}')
        write(self.root/'outputs/provisional-current.json',dict(directory=str(directory.relative_to(self.root)),accepted=False,publication_state='provisional',graph_sha256=digest(graph.read_bytes())))
        self.assertEqual(self.root/'graph/graph.json',resolve(self.root)[0])
        self.assertEqual(graph,resolve(self.root,'provisional')[0]);graph.write_text('changed')
        with self.assertRaisesRegex(ValueError,'identity changed'):resolve(self.root,'provisional')

class AdjudicationTests(unittest.TestCase):
    def fixture(self,root):
        from onboarding.common import write
        from onboarding.decision_ledger import reconcile,identity
        a=dict(kind='claim',id='c',fingerprint='fixed',context_sha256='scope',verdict='supported',reason='Original reasoning',observation_id='one',recorded_at='1',transport={'spawn_id':'author'})
        b=dict(a,verdict='defect',observation_id='two',recorded_at='2')
        ledger=reconcile([a,b]);key=next(iter(ledger['decisions']));item=ledger['decisions'][key]
        write(root/'outputs/review-decisions.json',ledger);packet=root/'packet.json';write(packet,dict(decision_key=key,decision=item))
        task={'name':'independent','output':str(root/'result.json'),'decision_adjudication':{'packet':str(packet)}}
        return key,task
    def test_resolution_rejects_same_reviewer_and_missing_observations(self):
        from onboarding.decision_ledger import apply_adjudication
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);key,task=self.fixture(root)
            write(task['output'],dict(decision_key=key,observation_ids=['one','two'],state='supported',reason='Resolution',sources=[{}]))
            with self.assertRaisesRegex(ValueError,'independent'):apply_adjudication(root,task,{'spawn_id':'author'})
            write(task['output'],dict(decision_key=key,observation_ids=['one'],state='supported',reason='Resolution',sources=[{}]))
            with self.assertRaisesRegex(ValueError,'observations'):apply_adjudication(root,task,{'spawn_id':'new'})
    def test_rejected_evidence_cannot_be_accepted_by_adjudication(self):
        from onboarding.decision_ledger import apply_adjudication
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);key,task=self.fixture(root);write(root/'evidence/capture.json',dict(records=[],baselines={}))
            write(task['output'],dict(decision_key=key,observation_ids=['one','two'],state='supported',reason='Unsupported resolution',sources=[{'source_id':'invented','uri':'https://absent.test','version':'1','locator':'absent','retrieved_at':'2026-10-17T00:00:00Z','excerpt':'fabricated'}]))
            with self.assertRaises(Exception):apply_adjudication(root,task,{'spawn_id':'independent'})

class PublicationRoutingTests(unittest.TestCase):
    def test_accepted_queries_do_not_silently_use_provisional_graph(self):
        from onboarding import service,jobs
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            with patch.object(jobs,'job_root',return_value=(root,{'id':'job','boundary':'scope'})):
                with self.assertRaises(FileNotFoundError):service.mcp_dispatch('practices',{'job_id':'job'},root)
    def test_owned_unknown_provenance_uses_selected_release(self):
        from types import SimpleNamespace
        from onboarding.views import citations
        claim=dict(id='unknown',owner='source-owner',status='unknown',sources=[])
        link='/api/apps/onboarding/jobs/job/artifact?path=outputs%2Fprovisional%2Frelease%2Fgraph.json'
        result=citations([claim],SimpleNamespace(path=Path('graph.json'),provenance_link=link))
        self.assertIn(link+'#/claims/unknown',result)

class AgentProofTests(unittest.TestCase):
    def test_agent_claims_without_actual_mcp_receipts_do_not_pass(self):
        from onboarding import jobs,review
        from onboarding.provisional_probe import verify
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);packet=dict(job_id='job',language='C++',snapshot_sha256='snapshot',started_at='2026-10-17T00:00:00Z')
            write(root/'control/provisional-probe.json',packet);input_path=root/'control/provisional-probes/abc.json';write(input_path,packet)
            task=dict(name='provisional_probe_abc',inputs=[str(input_path)],output=str(root/'proposals/result.json'));write(root/'control/tasks/provisional_probe_abc.json',task)
            write(task['output'],dict(checklist=[dict(id='rule',rule='Keep conditions',currency='follow-when-touching',source_links=3)],checks={'claimed_success':True}))
            cat=root/'catalogue.json';write(cat,dict(established=[dict(id='rule',language='C++',rule='Keep conditions',currency='follow-when-touching')]))
            with patch.object(jobs,'job_root',return_value=(root,{})),patch('onboarding.provisional_probe.resolve',return_value=(root/'graph.json',root/'index',cat,{'graph_sha256':'snapshot'})),patch.object(review,'task_state',return_value={'completed':True}),patch.object(review,'attest_review_transport',return_value={'spawn_id':'native'}):
                with self.assertRaisesRegex(ValueError,'incomplete'):verify(root,'job')
            self.assertFalse(__import__('json').loads((root/'outputs/provisional-agent-checklist-proof.json').read_text())['passed'])

class ContextDiagramTests(unittest.TestCase):
    def test_boundary_roles_cannot_push_all_real_exchanges_out_of_context(self):
        from types import SimpleNamespace
        import networkx as nx
        from onboarding.views import diagram
        graph=nx.MultiDiGraph()
        for i in range(25):graph.add_node('external'+str(i),id='external'+str(i),kind='entity',label='External '+str(i))
        graph.add_node('process',id='process',kind='process',label='Main request handling')
        graph.add_node('caller',id='caller',kind='entity',label='Caller')
        graph.add_node('store',id='store',kind='store',label='Context')
        graph.add_edge('caller','process',key='request',label='Receive request')
        graph.add_edge('process','store',key='write',label='Save context')
        mmd,dot,receipt=diagram(SimpleNamespace(graphs={'intended':graph}),'intended','presentable')
        self.assertEqual(2,receipt['selected_edges']);self.assertEqual(3,receipt['selected_nodes'])
        self.assertIn('Receive request',mmd);self.assertIn('other components omitted',receipt['selection'])

class ScopeProjectionTests(unittest.TestCase):
    setUp=fixture.Invariants.setUp
    def test_supported_facts_do_not_certify_rejected_topology(self):
        proposal=copy.deepcopy(self.proposal);proposal['descriptor']=model.descriptor('repo_1')
        store=model.build(self.root,[proposal],self.claims,{})
        decisions={('claim','c1'):{'state':'supported'},('extraction','repo_1'):{'state':'rejected'}}
        result=project(store,decisions,self.root/'provisional.json')
        self.assertIn('c1',result.meta['claims']);self.assertEqual(0,len(result.graphs['repo_1']))
        decisions[('extraction','repo_1')]={'state':'supported'}
        self.assertEqual(2,len(project(store,decisions,self.root/'supported.json').graphs['repo_1']))

class ParallelContextTests(unittest.TestCase):
    def test_parallel_flows_are_counted_without_inventing_a_new_exchange(self):
        from types import SimpleNamespace
        import networkx as nx
        from onboarding.views import diagram
        graph=nx.MultiDiGraph();graph.add_node('p',kind='process',label='Process');graph.add_node('e',kind='entity',label='External')
        for i in range(20):graph.add_edge('p','e',key='flow'+str(i),label='Exact distinct exchange '+str(i))
        mmd,_,receipt=diagram(SimpleNamespace(graphs={'g':graph}),'g','presentable')
        self.assertEqual(1,receipt['drawn_arrows']);self.assertEqual(20,receipt['selected_edges'])
        self.assertEqual(20,len(receipt['grouped_exchanges'][0]['full_labels']))
        self.assertIn('20 evidenced exchanges',mmd)

class DerivedViewPersistenceTests(unittest.TestCase):
    def test_generation_does_not_overwrite_concurrent_job_history(self):
        from onboarding import cli,jobs,views
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);(root/'graph').mkdir();(root/'graph/graph.json').write_text('{}')
            with patch.object(jobs,'job_root',return_value=(root,{'id':'job','config':{}})),patch.object(jobs,'save') as save,patch.object(views,'generate',return_value={'output':'graph/generated/new'}):
                result=cli.dispatch('generate',{'data_dir':str(root),'job_id':'job','kind':'overview'})
            self.assertEqual('graph/generated/new',result['output']);save.assert_not_called()
