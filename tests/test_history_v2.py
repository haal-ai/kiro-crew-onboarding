import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock,patch
import networkx as nx
from onboarding import history,jobs
from onboarding.common import read,write,digest
from onboarding.history_tools import query,tokens,search
from onboarding.jira_access import Jira,discover
from onboarding.need_assist import check_findings,assess_findings
from onboarding.glossary import harvest
from onboarding.history_seed import seed
from onboarding.history_api import GitHub,RateLimited


class HistoryV2(unittest.TestCase):
    def test_calendar_depth(self):
        self.assertEqual(history.months_before('2026-03-31T12:00:00+00:00',1).isoformat(),'2026-02-28T12:00:00+00:00')

    def test_retrieval_understands_code_word_boundaries_without_claiming_equivalence(self):
        self.assertIn('notification',tokens('CusNotificationAction.cpp'))
        self.assertIn('notification',tokens('notifications'))
        self.assertNotIn('the',tokens('the notification'))
        self.assertNotIn('happen',tokens('happens'))

    def test_specific_intent_beats_generic_error_history(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);graph=nx.DiGraph()
            graph.add_node('target',kind='need',title='Protect IGO from invalid RLOC exception',body='',ticket_candidates=[])
            graph.add_node('broad',kind='need',title='Logging improvement',body='Error handling investigation happens in logging',ticket_candidates=[])
            graph.add_node('jira',kind='need',title='Migrate branch',body='',ticket_candidates=['TEAM-1'],requirements=[{'data':{'fields':{'summary':'IGO invalid RLOC'}}}])
            write(root/'history/need-change.json',nx.node_link_data(graph,edges='edges'))
            result=search(root,'Investigate invalid RLOC exception handling in IGO. Explain where logging happens.')
            self.assertEqual(result['matches'][0]['id'],'target')
            self.assertIn('jira',[r['id'] for r in result['matches']]);self.assertIn('not semantic equivalence',result['method'])

    def test_bot_discovery_is_project_specific_and_explained(self):
        rows=[dict(number=i,title='[BuildBird] dependency refresh',head={'ref':'BUILDBIRD_REFRESH_2026010'+str(i)},user={'type':'Mannequin','login':'migrated-user'}) for i in range(1,4)]
        patterns=history.discover_bots(rows)
        self.assertEqual(len(patterns),1);self.assertIn('Inferred',patterns[0]['basis'])
        self.assertIsNotNone(history.bot_reason(rows[0],patterns))
        self.assertIsNone(history.bot_reason(dict(title='[BuildBird] human work',head={'ref':'feature'},user={'type':'User'}),patterns))
        self.assertEqual(history.discover_bots(rows[:1]),[])

    def test_merged_cutoff_is_not_updated_cutoff(self):
        api=Mock();api.get.return_value=[dict(number=1,merged_at='2025-11-01T00:00:00Z',updated_at='2026-10-17T00:00:00Z'),dict(number=2,merged_at=None,updated_at='2026-10-17T00:00:00Z'),dict(number=3,merged_at='2024-11-01T00:00:00Z',updated_at='2026-10-17T00:00:00Z')]
        self.assertEqual([p['number'] for p in history.list_pulls(api,'example/test','2025-10-17T00:00:00Z','2026-10-17T00:00:00Z')],[1])
        self.assertIn('state=closed',api.get.call_args.args[0])

    def test_truncated_membership_fails(self):
        with tempfile.TemporaryDirectory() as temp:
            api=Mock();api.get.return_value={'commits':251};api.pages.return_value=[{'sha':str(i)} for i in range(250)]
            with self.assertRaisesRegex(ValueError,'Incomplete'):history.pull_members(Path(temp),api,'https://github.com/example/test',1)

    def test_risk_six_months_survives_one_month_history(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);repository='https://github.com/example/test';sha='a'*40;old='b'*40
            window=dict(since='2026-09-17T00:00:00Z',until='2026-10-17T00:00:00Z',risk_since='2026-04-17T00:00:00Z',depth_months=1)
            fragment=dict(repository=repository,baseline={'commit':'c'*40},commits=[dict(sha=sha,date='2026-10-01T00:00:00Z',author={'name':'A'},message='TEAM-1 change'),dict(sha=old,date='2026-05-01T00:00:00Z',author={'name':'B'},message='older change')],excluded_commits=[],needs=[dict(id='need:test#1',commits=[sha],phase=None,branch='feature',kind='need',title='TEAM-1 logging',body='',ticket_candidates=['TEAM-1'],repository=repository,uri=repository+'/pull/1')],details={sha:{'files':[{'filename':'src/main.cpp'}]},old:{'files':[{'filename':'src/main.cpp'}]}},merged_prs=1,selected_prs=1,excluded_prs=[],bot_patterns=[])
            fragment['needs'][0].pop('kind');fragment['needs'][0]['gaps']=[]
            report=history.assemble(root,{'id':'job_'+'a'*16},window,[fragment],[],{'state':'reachable'})
            self.assertEqual(report['overall']['all_commits'],1)
            risk=read(root/'outputs/knowledge-risk.json')['areas'][0]
            self.assertEqual(risk['authors'],{'A':1,'B':1})
            found=query(root,'handle_need',{'text':'logging'})['result']
            self.assertEqual(found['files'][0]['history_evidence'][0]['confidence'],1)
            self.assertFalse(found['freshly_read'])

    def test_new_jobs_default_to_history_with_spec_off(self):
        with tempfile.TemporaryDirectory() as temp:
            job=jobs.create(temp,{'name':'test','boundary':'test code','sources':[{'type':'git','location':'https://github.com/example/test'}]})
            self.assertEqual(job['config']['workflow'],'history-v2');self.assertFalse(job['config']['spec_check'])
            self.assertEqual(job['config']['history_months'],12)
            with self.assertRaises(ValueError):jobs.create(temp,{'history_months':0})
            with self.assertRaisesRegex(ValueError,'Jira entry URL'):jobs.create(temp,{'jira_base':'jira.example/context'})

    def test_jira_entrypoints_keep_context_without_guessing_between_instances(self):
        self.assertEqual(discover(Path('/unused'),'https://jira.example/agile/browse/TEAM-1'),'https://jira.example/agile')
        self.assertEqual(discover(Path('/unused'),'https://jira.example/agile/secure/RapidBoard.jspa?rapidView=12'),'https://jira.example/agile')
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);raw=root/'evidence/page';raw.parent.mkdir();raw.write_text('https://jira-a.example/browse/TEAM-1 https://jira-b.example/context/browse/TEAM-2')
            write(root/'evidence/capture.json',{'records':[{'local_path':'evidence/page'}]})
            with patch('onboarding.jira_access.requests.get') as network:self.assertEqual(discover(root),'');network.assert_not_called()

    def test_completed_history_resume_is_frozen_and_detects_changed_bytes(self):
        with tempfile.TemporaryDirectory() as temp:
            job=jobs.create(temp,dict(name='test',boundary='test code',sources=[dict(type='git',location='https://github.com/example/test')]))
            root=Path(job['workspace']);baselines={'https://github.com/example/test':{'commit':'a'*40}}
            window={'baselines':{'https://github.com/example/test':'a'*40},'since':'2025-10-17T00:00:00Z','until':'2026-10-17T00:00:00Z'}
            write(root/'evidence/capture.json',{'baselines':baselines});write(root/'history/window.json',window)
            graph=nx.DiGraph();graph.graph.update(window=window,job_id=job['id']);write(root/'history/need-change.json',nx.node_link_data(graph,edges='edges'))
            signature=digest((root/'history/need-change.json').read_bytes());write(root/'outputs/history-coverage.json',{'coverage_complete':True,'snapshot_sha256':signature})
            with patch('onboarding.history.GitHub') as api:self.assertEqual(history.build(temp,job['id'])['snapshot_sha256'],signature);api.assert_not_called()
            p=root/'history/need-change.json';p.write_bytes(p.read_bytes()+b'\n')
            with self.assertRaisesRegex(ValueError,'Frozen history graph changed'):history.build(temp,job['id'])

    def test_finding_cannot_invent_evidence_or_code_authority(self):
        packet={'evidence':{'pr':{'provenance':'pr-intent'}}}
        value={'summary':'x','findings':[{'section':'today','statement':'x','provenance':'code-observation','evidence_ids':['pr']}]}
        with self.assertRaisesRegex(ValueError,'code evidence'):check_findings(value,packet)
        value['findings'][0]['evidence_ids']=['fake']
        with self.assertRaisesRegex(ValueError,'supplied evidence'):check_findings(value,packet)

    def test_bad_finding_does_not_erase_other_supported_scoped_answers(self):
        packet={'evidence':{'code':{'provenance':'code-observation'},'review':{'provenance':'pr-intent'}}}
        value={'summary':'Scoped answers','findings':[dict(section='today',statement='Actual code',provenance='code-observation',evidence_ids=['code']),dict(section='who-to-ask',statement='Reviewer identity',provenance='code-observation',evidence_ids=['review'])]}
        checked=assess_findings(value,packet)
        self.assertTrue(checked['findings'][0]['source_check_passed']);self.assertFalse(checked['findings'][1]['source_check_passed'])
        self.assertEqual(checked['findings'][1]['provenance'],'code-observation')
        self.assertEqual(checked['findings'][1]['evidence_ids'],['review'])
        self.assertNotIn('source_check_passed',value['findings'][0])

    def test_glossary_only_explicit_documentation(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);raw=json.dumps({'body':{'storage':{'value':'<table><tr><th>Term</th><th>Meaning</th></tr><tr><td>ABC</td><td>Actual meaning</td></tr></table>'}}}).encode();p=root/'evidence/raw';p.parent.mkdir();p.write_bytes(raw)
            record=dict(source_type='confluence',title='Glossary',local_path='evidence/raw',sha256=digest(raw),uri='https://docs.example/glossary')
            write(root/'evidence/capture.json',{'records':[record]})
            self.assertEqual(harvest(root)['entries'][0]['meaning'],'Actual meaning')
            record['title']='Code overview';write(root/'evidence/capture.json',{'records':[record]})
            result=harvest(root);self.assertFalse(result['entries']);self.assertTrue(result['gaps'])

    def test_jira_cached_shallow_issue_does_not_skip_links(self):
        with tempfile.TemporaryDirectory() as temp:
            jira=Jira.__new__(Jira);jira.root=Path(temp);jira.base='https://jira.example/context'
            write(jira.root/'history/jira/TEAM-1.json',{'complete':True,'linked_examined':False})
            jira.get=Mock(side_effect=[{'key':'TEAM-1','fields':{'issuelinks':[]},'names':{}},{'comments':[],'total':0}])
            self.assertTrue(jira.issue('TEAM-1',linked=True)['linked_examined']);self.assertEqual(jira.get.call_count,2)

    def test_seed_files_without_metadata_requires_fresh_merge_metadata(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)/'job';source=Path(temp)/'prior';repository='https://github.com/example/test';sha='a'*40
            write(source/'test/details'/(sha+'.json'),dict(complete=True,sha=sha,uri=repository+'/commit/'+sha,files=[{'filename':'src/main.cpp'}]))
            receipt=seed(root,source,[repository]);self.assertEqual(receipt['imported']['commits'],1)
            api=Mock();api.get.return_value={'sha':sha,'parents':[{},{}],'commit':{'message':'Merge pull request #1 from user/feature'}};api.evidence.return_value={'local_path':'fake-unused','sha256':'unused'}
            record=history.commit_detail(root,api,repository,sha);self.assertIsNone(record['metadata']);api.get.assert_not_called()
            record=history.commit_detail(root,api,repository,sha,require_metadata=True)
            self.assertEqual(len(record['metadata']['parents']),2);self.assertEqual(api.get.call_count,1)
            self.assertFalse(receipt['listing_pages_imported']);self.assertFalse(receipt['credentials_copied'])

    def test_jira_seed_handles_server_context_and_retains_origin(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)/'job';source=Path(temp)/'prior'
            write(source/'deep/jira/TEAM-1.json',dict(complete=True,uri='https://jira.example/agile/rest/api/2/issue/TEAM-1',data={'key':'TEAM-1','fields':{}},comments=[]))
            seed(root,source,[]);record=read(root/'history/jira/TEAM-1.json')
            self.assertEqual(record['uri'],'https://jira.example/agile/browse/TEAM-1');self.assertFalse(record['linked_examined'])
            self.assertEqual(record['evidence']['uri'],'https://jira.example/agile/rest/api/2/issue/TEAM-1')

    def test_shared_api_rate_stop_keeps_captured_response(self):
        with tempfile.TemporaryDirectory() as temp:
            api=GitHub(Path(temp));proc=Mock(returncode=0,stdout='HTTP/2.0 200 OK\nx-ratelimit-remaining: 24\nx-ratelimit-reset: 123\n\n{"full_name":"example/test"}',stderr='')
            with patch('onboarding.history_api.subprocess.run',return_value=proc):self.assertEqual(api.get('repos/example/test')['full_name'],'example/test')
            self.assertTrue(api.stopped.is_set())
            self.assertEqual(api.get('repos/example/test')['full_name'],'example/test')
            with self.assertRaises(RateLimited):api.get('repos/example/other')

    def test_missing_github_cli_is_an_actionable_access_gap(self):
        with tempfile.TemporaryDirectory() as temp:
            with patch('onboarding.history_api.subprocess.run',side_effect=FileNotFoundError):
                with self.assertRaisesRegex(RuntimeError,'GitHub CLI.*unavailable'):GitHub(Path(temp)).get('repos/example/test')


if __name__=='__main__':unittest.main()
