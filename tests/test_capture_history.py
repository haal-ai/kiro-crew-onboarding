import copy
import tempfile
import unittest
from pathlib import Path
from onboarding import jobs, runner
from onboarding.capture_history import preserve
from onboarding.common import capture, read, write, digest
from onboarding.triage import classify


class CaptureHistoryTests(unittest.TestCase):
    def test_recovers_only_the_exact_recorded_input_and_preserves_current_bytes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);record=capture(root,'Specification body',{'source_id':'s1','title':'Specification','version':'1'})
            value={'records':[record],'baselines':{},'triage':[classify(record,root)]}
            path=root/'evidence/capture.json';write(path,value);original=path.read_bytes();signature=digest(original)
            write(root/'control/extraction-tasks.json',[{'input_hashes':{str(path):signature}}])
            value['triage'][0]['triage']['authority']='later derived authority';write(path,value);current=path.read_bytes()
            result=preserve(root)
            self.assertTrue(result['compatibility_recovery'])
            self.assertEqual(original,(root/result['archive']).read_bytes())
            self.assertEqual(current,path.read_bytes())
            self.assertFalse(preserve(root)['compatibility_recovery'])

    def test_changed_capture_metadata_cannot_be_relabelled_as_original(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);record=capture(root,'Specification body',{'source_id':'s1','title':'Specification','version':'1'})
            path=root/'evidence/capture.json';write(path,{'records':[record],'baselines':{},'triage':[classify(record,root)]})
            signature=digest(path.read_bytes());write(root/'control/extraction-tasks.json',[{'input_hashes':{str(path):signature}}])
            value=read(path);value['records'][0]['version']='2';write(path,value)
            with self.assertRaisesRegex(ValueError,'recorded hash'): preserve(root)
