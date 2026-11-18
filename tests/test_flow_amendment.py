import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from onboarding import jobs,review
from onboarding.flow_patch import amend
from onboarding.common import write,read,digest


class AuditedAmendmentTests(unittest.TestCase):
    def fixture(self,root):
        original=root/'proposals/flow.json';failed=root/'proposals/review.json'
        value=dict(claims=[dict(id='claim',statement='Preserved source fact')],document=dict(nodes=[dict(id='parent',kind='process'),dict(id='child',kind='process'),dict(id='external',kind='entity')],edges=[dict(id='control',source='parent',destination='child',claim_ids=['claim']),dict(id='data',source='child',destination='external',claim_ids=['claim'])]))
        write(original,value);write(failed,dict(reviews=[dict(kind='edge',id='control',verdict='defect',reason='Control is not data')]))
        tasks=[dict(name='repo_flow',output=str(original),flow_projection=dict(node_ids=['child'])),dict(name='flow_review',output=str(failed),flow_review_projection=dict(proposal_sha256=digest(original.read_bytes())))]
        write(root/'control/convergence-queue.json',dict(tasks=tasks,collected=[]));return original,failed,value

    def test_removes_only_flagged_control_and_preserves_raw_failed_artifacts(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);original,failed,value=self.fixture(root);before=original.read_bytes();report=failed.read_bytes()
            with patch.object(jobs,'job_root',return_value=(root,{'status':'blocked'})),patch.object(review,'task_state',return_value={'completed':True}),patch.object(review,'attest_review_transport',return_value={}):
                receipt=amend(root,'fixture','repo_flow',removed_edge_ids=['control'],node_parents={'child':'parent'})
            revised=read(receipt['proposal']);self.assertEqual(value['claims'],revised['claims'])
            self.assertEqual([value['document']['edges'][1]],revised['document']['edges'])
            self.assertEqual('parent',revised['document']['nodes'][1]['parent_process'])
            self.assertEqual(before,original.read_bytes());self.assertEqual(report,failed.read_bytes())

    def test_cannot_remove_an_unchanged_supported_data_edge(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);self.fixture(root)
            with patch.object(jobs,'job_root',return_value=(root,{'status':'blocked'})),patch.object(review,'task_state',return_value={'completed':True}),patch.object(review,'attest_review_transport',return_value={}):
                with self.assertRaisesRegex(ValueError,'exact independently flagged'):amend(root,'fixture','repo_flow',removed_edge_ids=['data'])

    def test_later_flagged_amendment_preserves_prior_correction_and_failed_reports(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);original,failed,value=self.fixture(root)
            with patch.object(jobs,'job_root',return_value=(root,{'status':'blocked'})),patch.object(review,'task_state',return_value={'completed':True}),patch.object(review,'attest_review_transport',return_value={}):
                first=amend(root,'fixture','repo_flow',removed_edge_ids=['control'],node_parents={'child':'parent'})
                second_review=root/'proposals/review2.json';write(second_review,dict(reviews=[dict(kind='edge',id='data',verdict='defect',reason='Name actual payload')]))
                queue=read(root/'control/convergence-queue.json');queue['tasks'].append(dict(name='flow_review2',output=str(second_review),flow_review_projection=dict(proposal_sha256=first['proposal_sha256'])));write(root/'control/convergence-queue.json',queue)
                second=amend(root,'fixture','repo_flow',edge_updates={'data':dict(label='Explicit evidenced payload')})
            revised=read(second['proposal'])
            self.assertEqual(['data'],[e['id'] for e in revised['document']['edges']])
            self.assertEqual('parent',revised['document']['nodes'][1]['parent_process'])
            self.assertEqual(value['claims'],revised['claims'])
            self.assertEqual(first['proposal_sha256'],second['base_proposal_sha256'])
            self.assertTrue(original.exists() and failed.exists() and Path(first['proposal']).exists())
