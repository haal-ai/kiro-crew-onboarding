import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from onboarding import convergence,jobs,review
from onboarding.common import write,digest


class IndependentAdditiveReviewTests(unittest.TestCase):
    def fixture(self,root,rows):
        write(root/'graph/candidate.json',{})
        proposal=root/'proposals/additions.json';write(proposal,{'new_edge':'source-bound'})
        output=root/'proposals/flow_review.json'
        task=dict(name='flow_review',output=str(output),flow_review_projection=dict(snapshot_sha256=digest((root/'graph/candidate.json').read_bytes()),proposal=str(proposal),proposal_sha256=digest(proposal.read_bytes()),expected=[dict(kind='edge',id='flow')]))
        write(output,dict(proposal_sha256=digest(proposal.read_bytes()),reviews=rows))
        write(root/'control/convergence-queue.json',dict(tasks=[task],collected=[]))

    def test_unknown_addition_never_becomes_semantic_acceptance(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);self.fixture(root,[dict(kind='edge',id='flow',verdict='owned-unknown',reason='Invocation gate remains unproven')])
            with patch.object(jobs,'job_root',return_value=(root,{})),patch.object(review,'task_state',return_value={'completed':True}),patch.object(review,'attest_review_transport',return_value={}):
                result=convergence.collect(root,'fixture')
            self.assertFalse(result['accepted']);self.assertFalse(result['independent_flow_reviews'][0]['passed'])
            self.assertFalse(result['independent_flow_reviews'][0]['original_scope_complete'])

    def test_missing_and_duplicate_review_objects_are_rejected(self):
        for rows in ([],[dict(kind='edge',id='flow',verdict='supported',reason='Source-bound')]*2):
            with tempfile.TemporaryDirectory() as tmp:
                root=Path(tmp);self.fixture(root,rows)
                with patch.object(jobs,'job_root',return_value=(root,{})),patch.object(review,'task_state',return_value={'completed':True}),patch.object(review,'attest_review_transport',return_value={}):
                    with self.assertRaisesRegex(ValueError,'omitted|duplicated'):convergence.collect(root,'fixture')

    def test_completed_unchanged_review_is_reused_without_rewriting_task_or_receipt(self):
        from onboarding.flow_patch import review_tasks
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);proposal=root/'proposals/flow.json';packet=root/'packet.json';write(packet,{'facet':'Local exchange','source_paths':[]})
            write(proposal,dict(claims=[dict(id='claim')],document=dict(nodes=[],edges=[dict(id='edge')])) )
            spec=dict(claim_ids=['claim'],node_ids=[],edge_ids=['edge'],review_snapshot_sha256='snapshot')
            original=dict(name='repo_flow',output=str(proposal),inputs=[str(packet)],flow_projection=spec)
            signature=digest(proposal.read_bytes());name='flow_review_'+signature[:20]
            retained=dict(name=name,output=str(root/'proposals/review.json'),retained_marker='keep exact original contract')
            path=root/'control/tasks'/(name+'.json');write(path,retained);before=path.read_bytes()
            write(root/'control/convergence-queue.json',dict(tasks=[original,retained],collected=[name]))
            with patch.object(jobs,'job_root',return_value=(root,{'status':'blocked'})),patch.object(review,'task_state',return_value={'completed':True}),patch.object(review,'attest_review_transport',return_value={}),patch.object(jobs,'task',side_effect=AssertionError('Unchanged review must not regenerate')):
                self.assertEqual([retained],review_tasks(root,'fixture'))
            self.assertEqual(before,path.read_bytes())
