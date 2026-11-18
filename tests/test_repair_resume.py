import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from onboarding import jobs, repair
from onboarding.common import write,read


class RepairResumeTests(unittest.TestCase):
    def test_completed_two_attempts_cannot_be_reset_by_resume(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            write(root/'control/tasks/repair_2_fixture.json',{})
            with patch.object(jobs,'job_root',return_value=(root,{})):
                with self.assertRaisesRegex(ValueError,'two persisted repair attempts'):
                    repair.tasks(root,'fixture','primary','same failure',1)
            report=read(root/'outputs/repair-budget-exhausted.json')
            self.assertEqual('primary',report['phase'])
            self.assertEqual('same failure',report['cause'])
            self.assertFalse(report['repair_dispatched'])

    def test_pending_attempt_reuses_its_exact_saved_tasks(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            task={'name':'repair_2_fixture','input_hashes':{'input':'original'}}
            write(root/'control/repair-targets.json',[{'repair':task}])
            write(root/'control/tasks/repair_2_fixture.json',task)
            with patch.object(jobs,'job_root',return_value=(root,{})):
                self.assertEqual([task],repair.tasks(root,'fixture','primary','failure',1))

    def test_reapplying_completed_repair_keeps_history(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);task={'name':'repair_1_fixture','output':'proposals/repair_1_fixture.json'}
            history=[{'repair_task':task['name'],'original_sha256':'preserved'}]
            write(root/'outputs/repair-receipts.json',history)
            write(root/'control/repair-targets.json',[{'repair':task}])
            with patch.object(jobs,'job_root',return_value=(root,{})), patch('onboarding.review.task_state',side_effect=AssertionError('Applied repair must not inspect obsolete inputs')):
                self.assertEqual([],repair.apply(root,'fixture'))
            self.assertEqual(history,read(root/'outputs/repair-receipts.json'))

    def test_primary_repair_collects_all_independent_defects(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);proposal=root/'proposals/intended_1.json'
            write(proposal,{'claims':[{'id':'c1'}],'document':{'nodes':[],'edges':[]}})
            write(root/'evidence/capture.json',{'records':[],'baselines':{}})
            write(root/'control/extraction-tasks.json',[{'name':'intended_1','output':str(proposal),'inputs':[],'schema':{}}])
            with patch.object(jobs,'job_root',return_value=(root,{})), patch('onboarding.runner.validate_triage',side_effect=ValueError('triage defect')), patch.object(repair,'verify_claims',return_value={'passed':False,'errors':['citation defect']}), patch.object(repair.model,'build',side_effect=ValueError('topology defect')):
                tasks=repair.tasks(root,'fixture','primary','validation failure',1)
            self.assertEqual(1,len(tasks))
            flags=read(root/'control/repair-targets.json')[0]['flags']
            self.assertEqual({'triage defect','citation defect','topology defect'},{f['reason'] for f in flags})

    def test_semantic_comparison_repair_targets_owning_batch_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);write(root/'evidence/capture.json',{'records':[],'baselines':{}})
            write(root/'control/extraction-tasks.json',[])
            write(root/'control/tasks/repair_1_fixture.json',{})
            batches=[]
            for n in (1,2):
                task={'name':'reconcile_intended_'+str(n),'output':str(root/'proposals'/('batch'+str(n)+'.json')),'inputs':[],'schema':{'document':{'links':[]}}}
                write(task['output'],{'document':{'links':[{'id':'batch-'+str(n),'claim_ids':['c'+str(n)]}]}});batches.append(task)
            write(root/'control/reconciliation-batches.json',{'tasks':batches})
            write(root/'outputs/semantic-review.json',{'defects':[{'kind':'comparison','id':'traceability:batch-1','reason':'Specific semantic defect'}]})
            with patch.object(jobs,'job_root',return_value=(root,{})):
                tasks=repair.tasks(root,'fixture','review','semantic defect',1)
            self.assertEqual(['repair_2_reconcile_intended_1'],[t['name'] for t in tasks])
