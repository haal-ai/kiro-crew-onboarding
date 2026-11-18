import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from onboarding import convergence_history as history
from onboarding.common import write,digest


class CollectedConvergenceHistoryTests(unittest.TestCase):
    def test_old_failed_delta_verdict_is_retained_without_conversion(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);packet=root/'packet.json';write(packet,{'items':[{'id':'a','after':{'id':'a','statement':'proposed'}}]})
            output=root/'result.json';reviews=[{'id':'a','verdict':'defect','preservation':'lost'}];write(output,{'reviews':reviews})
            task=dict(name='old_delta',output=str(output),delta_review_projection={'packet':str(packet)})
            claims=[{'id':'a','sha256':digest(__import__('json').dumps({'id':'a','statement':'proposed'},sort_keys=True).encode())}]
            prior=dict(independent_claim_reviews=[dict(task='old_delta',reviews=reviews,claims=claims,passed=False)])
            with patch.object(history,'_native',return_value={'native':'bound'}):
                value,proof=history.retained(root,task,prior)
                self.assertFalse(value['independent_claim_reviews'][0]['passed'])
                prior['independent_claim_reviews'][0]['passed']=True
                with self.assertRaisesRegex(ValueError,'verdict changed'):history.retained(root,task,prior)

    def test_historical_claim_can_only_gain_bound_source_identity(self):
        raw={'id':'a','statement':'Original fact','sources':[{'source_id':'source','version':'pinned','path':'code.cpp'}]}
        bound=__import__('copy').deepcopy(raw);bound['sources'][0]['repository']='captured repository'
        self.assertTrue(history._bound(raw,bound))
        bound['statement']='Changed asserted fact';self.assertFalse(history._bound(raw,bound))
        bound=__import__('copy').deepcopy(raw);bound['extra_assertion']='invented';self.assertFalse(history._bound(raw,bound))

    def test_old_context_is_detected_even_when_local_input_bytes_are_unchanged(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);packet=root/'packet.json';write(packet,{'snapshot_sha256':'old'})
            task={'inputs':[str(packet)],'input_hashes':{str(packet):digest(packet.read_bytes())}}
            self.assertTrue(history.stale(root,task,'new'))
            self.assertFalse(history.stale(root,task,'old'))
