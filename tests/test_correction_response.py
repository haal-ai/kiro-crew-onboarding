import unittest
from onboarding.convergence import correction_response_schema, claim_updates

class CorrectionResponseTests(unittest.TestCase):
    def test_comparison_template_contains_every_assigned_complete_claim(self):
        claims={k:dict(id=k,statement='Retained qualified fact',owner='source-owner',sources=[]) for k in ('first','second','unrelated')}
        row=correction_response_schema('snapshot',claims,True,['second','first'])['adjudications'][0]
        self.assertEqual(['second','first'],[c['id'] for c in claim_updates(row)])
        self.assertEqual(claims['first'],claim_updates(row)[1])

    def test_claim_correction_uses_collector_supported_singular_field(self):
        claim=dict(id='claim',statement='Qualified fact')
        row=correction_response_schema('snapshot',{'claim':claim},True)['adjudications'][0]
        self.assertEqual([claim],claim_updates(row))

    def test_diagnosis_does_not_suggest_unrequested_mutations(self):
        row=correction_response_schema('snapshot',{'claim':{'id':'claim'}})['adjudications'][0]
        self.assertEqual([],claim_updates(row))

class RecoveryGuardTests(unittest.TestCase):
    def test_running_job_cannot_be_replaced(self):
        from unittest.mock import patch
        from pathlib import Path
        from onboarding.convergence import recover_missing_corrections
        with patch('onboarding.convergence.jobs.job_root',return_value=(Path('/unused'),{'status':'running'})):
            with self.assertRaisesRegex(ValueError,'stopped unaccepted'):
                recover_missing_corrections('/unused','job')

    def test_inflight_author_is_not_replaced(self):
        from unittest.mock import patch
        from pathlib import Path
        import tempfile
        from onboarding.common import write
        from onboarding.convergence import recover_missing_corrections
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);packet=root/'packet.json'
            write(packet,{'target_claim_ids':['assigned']})
            write(root/'control/convergence-queue.json',{'tasks':[{'name':'author','inputs':[str(packet)],'output':str(root/'output.json')}],'collected':[]})
            with patch('onboarding.convergence.jobs.job_root',return_value=(root,{'status':'blocked'})),patch('onboarding.convergence.review.task_state',return_value={'completed':False}):
                with self.assertRaisesRegex(ValueError,'active or incomplete'):
                    recover_missing_corrections(root,'job')
