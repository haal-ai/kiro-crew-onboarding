import copy
import tempfile
import unittest
from pathlib import Path
from onboarding.common import write,digest
from onboarding.claim_patch import materialize


class AdditiveFlowTests(unittest.TestCase):
    def fixture(self,root):
        before=dict(claims=[dict(id='old',statement='Retained fact')],document=dict(nodes=[dict(id='process',kind='process',claim_ids=['old'])],edges=[],metadata=dict(extraction_complete=True,keep='retained')))
        p=root/'preimage.json';write(p,before)
        task=dict(name='repo_flow_fixture',input_hashes={str(p):digest(p.read_bytes())},flow_projection=dict(preimage=str(p),claim_ids=['new'],node_ids=['external'],edge_ids=['request'],repository='local:repo',evidence_paths=['producer.cpp'],review_snapshot_sha256='snapshot',defect_ids=['missing-flow']))
        delta=dict(new_claims=[dict(id='new',statement='Conditional local request',owner='source-owner',sources=[dict(repository='local:repo',path='producer.cpp')])],new_nodes=[dict(id='external',kind='entity',label='External profile boundary',status='supported',claim_ids=['new'])],new_edges=[dict(id='request',source='process',destination='external',claim_ids=['new'])])
        return before,task,delta

    def test_adds_real_flow_preserving_every_old_object_and_does_not_claim_scope_complete(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);before,task,delta=self.fixture(root);value,receipt=materialize(root,task,delta)
            self.assertEqual(before['claims'],value['claims'][:1]);self.assertEqual(before['document']['nodes'],value['document']['nodes'][:1])
            self.assertEqual(delta['new_edges'],value['document']['edges'])
            self.assertEqual('retained',value['document']['metadata']['keep']);self.assertFalse(value['document']['metadata']['extraction_complete'])
            self.assertEqual(['request'],receipt['new_edge_ids'])

    def test_cannot_replace_old_identity_or_invent_endpoint(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);_,task,delta=self.fixture(root)
            delta['new_edges'][0]['destination']='unallocated'
            with self.assertRaisesRegex(ValueError,'endpoints'):materialize(root,task,delta)
            delta['new_edges'][0]['destination']='external';delta['new_nodes'][0]['id']='process'
            with self.assertRaisesRegex(ValueError,'allocated identities'):materialize(root,task,delta)

    def test_missing_flow_cannot_be_replaced_with_more_unattached_prose(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);_,task,delta=self.fixture(root);delta['new_edges']=[]
            with self.assertRaisesRegex(ValueError,'actual exchanges'):materialize(root,task,delta)

    def test_source_boundary_is_enforced_before_materialization(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);_,task,delta=self.fixture(root);delta['new_claims'][0]['sources'][0]['path']='unassigned.cpp'
            with self.assertRaisesRegex(ValueError,'assigned pinned'):materialize(root,task,delta)
