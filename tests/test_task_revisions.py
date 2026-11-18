import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from onboarding import jobs,review
from onboarding.common import read,write,digest

class TaskRevisionTests(unittest.TestCase):
    def test_changed_inputs_archive_completed_output_and_receipt(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);source=root/'packet.json';write(source,{'version':1})
            task=jobs.task(root,'review','Review',[str(source)],'review.json',{'reviews':[]})
            write(task['output'],{'reviews':[]})
            receipt=root/'control/agent-runs/review.json'
            write(receipt,{'state':'completed','spawn_id':'a'*16,'task_sha256':digest((root/'control/tasks/review.json').read_bytes()),'output_sha256':digest(Path(task['output']).read_bytes())})
            old=source.read_bytes();jobs.replace_input(root,source,{'version':2})
            with patch.object(jobs,'job_root',return_value=(root,{})):
                with self.assertRaisesRegex(ValueError,'input changed'):review.task_state(root,'fixture',task['output'])
            new=jobs.task(root,'review','Review',[str(source)],'review.json',{'reviews':[]})
            self.assertNotEqual(task['input_hashes'],new['input_hashes'])
            self.assertFalse(Path(task['output']).exists());self.assertFalse(receipt.exists())
            self.assertEqual(old,(root/'control/input-history'/digest(old)).read_bytes())
            self.assertEqual(1,len(list((root/'control/task-history/review').glob('*/proposal.json'))))
    def test_active_task_input_cannot_be_replaced(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);source=root/'packet.json';write(source,{'version':1})
            jobs.task(root,'review','Review',[str(source)],'review.json',{'reviews':[]})
            write(root/'control/agent-runs/review.json',{'state':'running','spawn_id':'a'*16})
            with patch.dict('os.environ',{'KIROCREW_HOME':str(root/'home')}):
                with self.assertRaisesRegex(ValueError,'in-flight'):jobs.replace_input(root,source,{'version':2})
            self.assertEqual({'version':1},read(source))
