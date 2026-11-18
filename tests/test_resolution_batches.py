import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from onboarding import jobs,runner
from onboarding.common import write,read

class ResolutionBatchTests(unittest.TestCase):
    def test_flags_are_bounded_and_saved_tasks_resume_unchanged(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);write(root/'graph/candidate.json',{});write(root/'evidence/capture.json',{});flags=[{'id':'finding-'+str(i),'classification':'unknown'} for i in range(25)]
            write(root/'proposals/reconciliation.json',{'document':{'links':flags}})
            with patch.object(jobs,'job_root',return_value=(root,{})):
                tasks=runner.resolution_tasks(root,'fixture')
                self.assertEqual([12,12,1],[len(read(t['inputs'][0])) for t in tasks])
                self.assertEqual(tasks,runner.resolution_tasks(root,'fixture'))
    def test_foreign_batch_decision_fails_before_assembling(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);write(root/'graph/candidate.json',{});write(root/'evidence/capture.json',{});write(root/'proposals/reconciliation.json',{'document':{'links':[{'id':'expected','classification':'unknown'}]}})
            with patch.object(jobs,'job_root',return_value=(root,{})):
                task=runner.resolution_tasks(root,'fixture')[0]
                write(task['output'],{'decisions':[{'id':'other'}]})
                with patch('onboarding.review.task_state',return_value={'completed':True}):
                    with self.assertRaisesRegex(ValueError,'assigned scope'):runner.apply_resolutions(root,'fixture')
            self.assertFalse((root/'proposals/resolutions.json').exists())
