import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from onboarding import jobs, reviewed_activation as activation
from onboarding.common import write, read, digest


class ReviewedActivationTests(unittest.TestCase):
    def fixture(self, root):
        stage_id='a'*64
        original=root/'proposals/repo_1.json'
        write(original,dict(claims=[dict(id='old',statement='native original')]))
        projected=dict(claims=[dict(id='old',statement='reviewed correction')],
                       document=dict(metadata=dict(extraction_complete=False)))
        directory=root/'outputs/reviewed-assemblies'/stage_id
        write(directory/'repo_1.json',projected)
        write(root/'evidence/capture.json',dict(records=[]))
        proof=dict(task='review',transport=dict(spawn_id='independent-review'))
        receipt=dict(contract='reviewed-primary-assembly-v1',stage_id=stage_id,
                     claim_ids=['old'],flow_tasks=[],native_proofs=[proof],
                     capture_sha256=digest((root/'evidence/capture.json').read_bytes()),
                     parents=dict(repo_1=dict(original_output=str(original),
                         original_sha256=digest(original.read_bytes()),
                         output_sha256=digest((directory/'repo_1.json').read_bytes()))))
        write(directory/'receipt.json',receipt)
        write(root/'control/convergence-queue.json',dict(tasks=[dict(name='review')],collected=['review']))
        write(root/'control/extraction-tasks.json',[dict(name='repo_1',output=str(original))])
        return stage_id,original,directory,proof,projected

    def test_activation_rebuilds_and_keeps_native_proposals_and_scope_gates(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);sid,original,directory,proof,projected=self.fixture(root)
            before=original.read_bytes()
            with patch.object(jobs,'job_root',return_value=(root,dict(status='blocked'))), patch.object(activation,'stage',return_value=dict(stage_id=sid)) as stage:
                result=activation.activate(root,'job',sid)
            stage.assert_called_once_with(root,'job',['old'],False)
            self.assertFalse(result['accepted'])
            self.assertFalse(result['original_scope_complete'])
            self.assertFalse(result['original_proposals_replaced'])
            self.assertEqual(before,original.read_bytes())
            with patch.object(activation,'_native',return_value=proof):
                self.assertEqual(dict(repo_1=projected),activation.overlays(root))
            self.assertFalse(projected['document']['metadata']['extraction_complete'])
            self.assertFalse((root/'graph/graph.json').exists())

    def test_pending_queue_and_stale_rebuild_cannot_activate(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);sid,*_=self.fixture(root)
            queue=root/'control/convergence-queue.json';saved=read(queue)
            write(queue,dict(saved,collected=[]))
            with patch.object(jobs,'job_root',return_value=(root,dict(status='blocked'))), patch.object(activation,'stage') as stage:
                with self.assertRaisesRegex(ValueError,'retained bounded queue'):activation.activate(root,'job',sid)
                stage.assert_not_called()
                write(queue,saved)
                stage.return_value=dict(stage_id='b'*64)
                with self.assertRaisesRegex(ValueError,'stale'):activation.activate(root,'job',sid)
            self.assertFalse((root/'control/reviewed-primary-active.json').exists())

    def test_tampered_receipt_projection_preimage_and_native_proof_fail_closed(self):
        for target in ('receipt','projection','original','capture','native'):
            with self.subTest(target=target),tempfile.TemporaryDirectory() as tmp:
                root=Path(tmp);sid,original,directory,proof,_=self.fixture(root)
                with patch.object(jobs,'job_root',return_value=(root,dict(status='blocked'))), patch.object(activation,'stage',return_value=dict(stage_id=sid)):
                    activation.activate(root,'job',sid)
                paths=dict(receipt=directory/'receipt.json',projection=directory/'repo_1.json',original=original,capture=root/'evidence/capture.json')
                if target!='native':paths[target].write_text(paths[target].read_text()+' ')
                with patch.object(activation,'_native',return_value={} if target=='native' else proof):
                    with self.assertRaises(ValueError):activation.overlays(root)

    def test_running_or_accepted_job_cannot_activate(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);sid,*_=self.fixture(root)
            with patch.object(jobs,'job_root',return_value=(root,dict(status='queued'))):
                with self.assertRaisesRegex(ValueError,'stopped unaccepted'):activation.activate(root,'job',sid)
            write(root/'graph/snapshot.json',{})
            with patch.object(jobs,'job_root',return_value=(root,dict(status='blocked'))):
                with self.assertRaisesRegex(ValueError,'stopped unaccepted'):activation.activate(root,'job',sid)

    def test_incomplete_overlay_can_stage_but_cannot_pass_final_scope_gate(self):
        from onboarding import runner
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);sid,original,directory,proof,projected=self.fixture(root)
            task={'name':'repo_1','output':str(original)}
            before=__import__('copy').deepcopy(projected)
            runner.validate_triage(task,projected,allow_incomplete=True)
            self.assertEqual(before,projected)
            with patch.object(activation,'overlays',return_value={'repo_1':projected}):
                with self.assertRaisesRegex(ValueError,'Explicitly incomplete'):runner.require_complete_extractions(root)
            self.assertFalse((root/'graph/graph.json').exists())

    def test_same_active_stage_is_verified_without_rebuilding_a_new_lineage(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);sid,original,directory,proof,projected=self.fixture(root)
            with patch.object(jobs,'job_root',return_value=(root,dict(status='blocked'))),patch.object(activation,'stage',return_value=dict(stage_id=sid)) as stage,patch.object(activation,'_native',return_value=proof):
                activation.activate(root,'job',sid)
                result=activation.activate(root,'job',sid)
                self.assertTrue(result['applied']);self.assertFalse(result['accepted']);self.assertEqual(1,stage.call_count)

    def test_unchanged_reviewed_activation_cannot_restart_the_whole_pipeline(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);write(root/'graph/candidate.json',{'current':'reviewed'});signature=digest((root/'graph/candidate.json').read_bytes())
            sid='b'*64;receipt=root/'outputs/reviewed-assemblies'/sid/'receipt.json';write(receipt,dict(contract='reviewed-primary-assembly-v1',stage_id=sid,snapshot_sha256='earlier-base'))
            write(root/'control/reviewed-primary-active.json',dict(stage_id=sid));write(root/'outputs/semantic-review.json',dict(snapshot_sha256=signature,passed=False))
            with patch.object(jobs,'job_root',return_value=(root,{})),patch.object(activation,'overlays',return_value={}):
                with self.assertRaisesRegex(ValueError,'Unchanged regeneration'):activation.resume_check(root,'job')
                value=__import__('json').loads(receipt.read_text());value['snapshot_sha256']=signature;write(receipt,value)
                self.assertTrue(activation.resume_check(root,'job')['allowed'])
