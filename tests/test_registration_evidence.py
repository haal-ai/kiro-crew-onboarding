import tempfile
import unittest
from pathlib import Path
from onboarding import registration_evidence as registered
from onboarding.common import write,read
from onboarding.evidence import verify_source
from onboarding.source_binding import bind


class RegistrationEvidenceTests(unittest.TestCase):
    def fixture(self,root):
        capture=dict(captured_at='2026-10-16T09:12:30Z',source_register=[dict(id='source_1',owner='Team; accountability unverified')],records=[],baselines={})
        write(root/'evidence/capture.json',capture);return capture,registered.citation(root,capture,'source_1')

    def test_exact_registration_is_scoped_metadata_and_time_is_capture_bound(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);capture,citation=self.fixture(root)
            result=verify_source(citation,root,[],{})
            self.assertTrue(result['verified']);self.assertIn('not verified accountability',result['scope'])
            citation.pop('retrieved_at');bound,receipts=bind(root,{'claims':[{'sources':[citation]}]},capture)
            self.assertEqual(capture['captured_at'],bound['claims'][0]['sources'][0]['retrieved_at'])
            self.assertEqual(['retrieved_at'],receipts[0]['bound_identity_fields'])

    def test_other_owner_snapshot_or_code_scope_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);capture,citation=self.fixture(root)
            for update in ({'excerpt':'"owner": "invented"'},{'version':'different'},{'retrieved_at':'2026-10-16T20:41:32Z'},{'path':'implementation.cpp'}):
                with self.subTest(update=update),self.assertRaises(ValueError):registered.verify(root,dict(citation,**update),capture)
