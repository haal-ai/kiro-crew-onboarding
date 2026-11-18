import copy
import hashlib
import tempfile
import unittest
from pathlib import Path
from onboarding.architecture_guide import assess,query,code_details
from onboarding.common import digest,write


class ArchitectureGuide(unittest.TestCase):
    def fixture(self,root):
        repo='https://github.com/example/app';sha='a'*40;raw=b'connect(database);\n';(root/'source').write_bytes(raw)
        baseline=dict(source_id='source_1',commit=sha,local_path='tree',capture_kind='pinned-files',files={'entry.cpp':dict(local_path='source',commit=sha,sha256=digest(raw),git_blob_sha=hashlib.sha1(b'blob '+str(len(raw)).encode()+b'\0'+raw).hexdigest())})
        source=dict(source_id='source_1',repository=repo,commit=sha,version=sha,path='entry.cpp',line_start=1,line_end=1,excerpt='connect(database);',uri='https://incorrect.example/')
        fact=dict(id='purpose',repository=repo,kind='purpose',title='Database client',statement='Connects to the configured database',provenance='code-observation',sources=[source],limitations='Static call, not execution')
        value=dict(repositories=[dict(repository=repo,purpose_id='purpose',detail_ids=[],limitations=[])],facts=[fact],gaps=[])
        return repo,dict(repositories=[dict(repository=repo,baseline=baseline)]),value

    def test_exact_source_and_identity_are_required_and_links_are_canonical(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);repo,packet,value=self.fixture(root)
            good=assess(root,value,packet);self.assertTrue(good['facts'][0]['source_check_passed'])
            self.assertIn('/blob/'+('a'*40)+'/entry.cpp#L1-L1',good['facts'][0]['sources'][0]['uri'])
            bad=copy.deepcopy(value);bad['facts'][0]['sources'][0]['excerpt']='deploy(database);'
            self.assertFalse(assess(root,bad,packet)['facts'][0]['source_check_passed'])
            bad=copy.deepcopy(value);bad['facts'][0]['sources'][0]['source_id']='different'
            self.assertFalse(assess(root,bad,packet)['facts'][0]['source_check_passed'])

    def test_missing_repository_or_invented_target_cannot_pass(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);repo,packet,value=self.fixture(root)
            with self.assertRaisesRegex(ValueError,'Every configured'):assess(root,dict(value,repositories=[]),packet)
            bad=copy.deepcopy(value);bad['facts'].append(dict(bad['facts'][0],id='link',kind='relationship',target_repository='https://github.com/example/absent',relationship_kind='runtime-data'))
            bad['repositories'][0]['detail_ids']=['link']
            self.assertFalse(assess(root,bad,packet)['facts'][-1]['source_check_passed'])

    def test_agent_views_retain_unaccepted_facts_and_filter_detail_scope(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);repo,packet,value=self.fixture(root);value=assess(root,value,packet)
            value['facts'][0]['usable']=False
            value.update(baselines={repo:packet['repositories'][0]['baseline']},limitations=['Static evidence only'])
            write(root/'outputs/architecture-guide-current.json',dict(directory='outputs/architecture-guide/fixture'))
            write(root/'outputs/architecture-guide/fixture/guide.json',value)
            self.assertFalse(query(root,'overview')['facts'][0]['usable'])
            self.assertEqual(len(query(root,'repository',repo)['repositories']),1)
            with self.assertRaisesRegex(ValueError,'Unknown'):query(root,'repository','absent')

    def test_missing_detail_reference_is_owned_gap_not_invented_fact(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);repo,packet,value=self.fixture(root);value['repositories'][0]['detail_ids']=['absent']
            result=assess(root,value,packet)
            self.assertEqual(result['repositories'][0]['detail_ids'],[])
            self.assertEqual(result['repositories'][0]['unresolved_detail_ids'],['absent'])
            self.assertEqual(result['gaps'][0]['owner'],'solution-owner')
            self.assertEqual(value['repositories'][0]['detail_ids'],['absent'])
            self.assertEqual(len(result['facts']),1)

    def test_reviewed_detail_projection_does_not_invent_cross_repository_flows(self):
        graph=dict(graph=dict(claims={'a':dict(statement='call',sources=[dict(repository='A')]),'b':dict(statement='other',sources=[dict(repository='B')])}),nodes=[dict(id='p',kind='process',claim_ids=['a']),dict(id='e',kind='entity',claim_ids=['a']),dict(id='other',kind='process',claim_ids=['b'])],edges=[dict(source='p',target='e',claim_ids=['a']),dict(source='p',target='other',claim_ids=['a'])])
        result=code_details(graph,['A','B','C'])
        self.assertEqual(len(result['A']['external_participants']),1)
        self.assertEqual(len(result['A']['exchanges']),1)
        self.assertFalse(result['C']['nodes']);self.assertTrue(result['C']['limitations'])
