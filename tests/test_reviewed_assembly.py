import copy
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from onboarding.common import write, digest
from onboarding.reviewed_assembly import project, stage, _native
from onboarding import jobs, review


class ReviewedAssemblyTests(unittest.TestCase):
    def fixture(self):
        return dict(claims=[dict(id='old',statement='Qualified retained fact',owner='owner'),dict(id='unchanged',statement='Keep this fact')],document=dict(nodes=[dict(id='process',claim_ids=['old'])],edges=[],metadata=dict(assessment_complete=True,extraction_complete=True,limits=['Pinned boundary'])))

    def test_preserves_unchanged_claims_topology_and_qualifications(self):
        before=self.fixture();saved=copy.deepcopy(before)
        correction=dict(before['claims'][0],sources=['exact local evidence'])
        value=project(before,{'old':correction},{'claims':[dict(id='fresh',statement='New exchange')],'nodes':[],'edges':[dict(id='exchange',source='process',destination='process')]})
        self.assertEqual(saved,before)
        self.assertEqual(before['claims'][1],value['claims'][1])
        self.assertEqual(before['document']['nodes'],value['document']['nodes'])
        self.assertEqual(['Pinned boundary'],value['document']['metadata']['limits'])
        self.assertFalse(value['document']['metadata']['extraction_complete'])
        self.assertEqual('Qualified retained fact',value['claims'][0]['statement'])

    def test_cannot_change_claim_identity_or_replace_topology(self):
        before=self.fixture()
        with self.assertRaisesRegex(ValueError,'claim identity'):project(before,{'old':dict(id='other')},{})
        with self.assertRaisesRegex(ValueError,'not owned'):project(before,{'other':dict(id='other')},{})
        with self.assertRaisesRegex(ValueError,'replace or duplicate'):project(before,{},dict(nodes=[dict(id='process')]))

    def test_unreviewed_correction_is_not_staged_or_written(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            write(root/'control/convergence-queue.json',dict(tasks=[],collected=[]))
            write(root/'outputs/convergence-adjudications.json',dict(proposed_claim_updates=[dict(task='author',claim=dict(id='old',statement='Proposed'))]))
            original=root/'proposals/repo_1.json';write(original,self.fixture())
            write(root/'control/extraction-tasks.json',[dict(name='repo_1',output=str(original))])
            with patch.object(jobs,'job_root',return_value=(root,{'status':'blocked'})):
                with self.assertRaisesRegex(ValueError,'lack independent'):stage(root,'fixture')
            self.assertFalse((root/'outputs/reviewed-assemblies').exists())
            self.assertEqual(self.fixture(),__import__('json').loads(original.read_text()))

    def test_native_receipt_rejects_tampered_output_before_trusting_review(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);task=dict(name='review',output=str(root/'proposals/review.json'))
            write(root/'control/tasks/review.json',task);write(task['output'],dict(verdict='supported'))
            write(root/'control/agent-runs/review.json',dict(state='completed',task_sha256=digest((root/'control/tasks/review.json').read_bytes()),output_sha256='changed'))
            with patch.object(review,'attest_review_transport') as attest:
                with self.assertRaisesRegex(ValueError,'unchanged native'):_native(root,task)
                attest.assert_not_called()

    def test_selected_exact_version_does_not_inherit_old_or_sibling_verdicts(self):
        from onboarding import delta_review, evidence
        for selected_bad in (False,True):
            with self.subTest(selected_bad=selected_bad), tempfile.TemporaryDirectory() as tmp:
                root=Path(tmp);before=self.fixture()
                corrected=dict(before['claims'][0],statement='Qualified corrected fact')
                wrong=dict(corrected,statement='Older rejected correction')
                original=root/'proposals/repo_1.json';write(original,before)
                write(root/'control/extraction-tasks.json',[dict(name='repo_1',output=str(original))])
                write(root/'graph/candidate.json',{})
                write(root/'evidence/capture.json',dict(records=[],baselines={}))
                tasks=[dict(name='author')]
                for name,after in [('old_review',wrong),('current_review',corrected)]:
                    packet=root/'control'/(name+'.json')
                    write(packet,dict(items=[dict(id='old',before=before['claims'][0],after=after),dict(id='unchanged',before=before['claims'][1],after=before['claims'][1])]))
                    tasks.append(dict(name=name,delta_review_projection=dict(packet=str(packet))))
                write(root/'control/convergence-queue.json',dict(tasks=tasks,collected=[]))
                write(root/'outputs/convergence-adjudications.json',dict(proposed_claim_updates=[dict(task='author',claim=corrected)]))
                def validate(_root,task,transport):
                    return dict(passed=False,reviews=[dict(id='old',verdict='defect' if task['name']=='old_review' or selected_bad else 'supported',preservation='preserved'),dict(id='unchanged',verdict='defect',preservation='preserved')])
                with patch.object(jobs,'job_root',return_value=(root,dict(status='blocked'))), patch('onboarding.reviewed_assembly._native',side_effect=lambda r,t:dict(task=t['name'],transport={})), patch.object(delta_review,'validate',side_effect=validate), patch.object(review,'task_state',return_value=dict(completed=True)), patch.object(evidence,'verify_claims',return_value=dict(passed=True,verified_citations=1)):
                    if selected_bad:
                        with self.assertRaisesRegex(ValueError,'failed or unresolved'):stage(root,'fixture',['old'],False)
                        self.assertFalse((root/'outputs/reviewed-assemblies').exists())
                    else:
                        result=stage(root,'fixture',['old'],False)
                        value=__import__('json').loads((Path(result['receipt']).parent/'repo_1.json').read_text())
                        self.assertEqual(corrected,value['claims'][0])
                        self.assertEqual(before['claims'][1],value['claims'][1])
                        self.assertEqual(before,__import__('json').loads(original.read_text()))

    def test_next_stage_inherits_prior_corrections_and_can_fix_an_added_flow_claim(self):
        from onboarding import delta_review,evidence,reviewed_activation
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);original_value=self.fixture();original=root/'proposals/repo_1.json';write(original,original_value)
            old=dict(original_value['claims'][0],statement='First independently corrected fact')
            flow=dict(id='flow',statement='Existing producer fact')
            base=project(original_value,{'old':old},{'claims':[flow],'nodes':[dict(id='producer',claim_ids=['flow'])]})
            after=dict(flow,statement='Existing producer fact with its exact numeric mapping citation')
            old_id='b'*64;directory=root/'outputs/reviewed-assemblies'/old_id
            receipt=dict(contract='reviewed-primary-assembly-v1',stage_id=old_id,claim_ids=['old'],flow_tasks=['old_flow'],native_proofs=[])
            write(directory/'receipt.json',receipt);write(root/'control/reviewed-primary-active.json',dict(stage_id=old_id))
            write(root/'control/extraction-tasks.json',[dict(name='repo_1',output=str(original))]);write(root/'graph/candidate.json',{});write(root/'evidence/capture.json',dict(records=[],baselines={}))
            packet=root/'packet.json';write(packet,dict(items=[dict(id='flow',before=flow,after=after)]))
            tasks=[dict(name='author_new'),dict(name='review_new',delta_review_projection={'packet':str(packet)})]
            write(root/'control/convergence-queue.json',dict(tasks=tasks,collected=[]))
            write(root/'outputs/convergence-adjudications.json',dict(proposed_claim_updates=[dict(task='old_author',claim=old),dict(task='author_new',claim=after)]))
            with patch.object(jobs,'job_root',return_value=(root,dict(status='blocked'))),patch.object(reviewed_activation,'overlays',return_value={'repo_1':base}),patch('onboarding.reviewed_assembly._native',side_effect=lambda r,t:dict(task=t['name'],transport={})),patch.object(delta_review,'validate',return_value=dict(reviews=[dict(id='flow',verdict='supported',preservation='preserved')])),patch.object(review,'task_state',return_value=dict(completed=True)),patch.object(evidence,'verify_claims',return_value=dict(passed=True,verified_citations=1)):
                result=stage(root,'fixture',['flow'],False)
            value=__import__('json').loads((Path(result['receipt']).parent/'repo_1.json').read_text());record=__import__('json').loads(Path(result['receipt']).read_text())
            self.assertEqual(old,value['claims'][0]);self.assertEqual(original_value['claims'][1],value['claims'][1]);self.assertEqual(after,value['claims'][2]);self.assertEqual(base['document'],value['document'])
            self.assertEqual(old_id,record['base_stage_id']);self.assertEqual(['flow'],record['requested_claim_ids']);self.assertEqual(['flow','old'],record['claim_ids'])
            self.assertEqual(original_value,__import__('json').loads(original.read_text()));self.assertFalse(value['document']['metadata']['extraction_complete'])
