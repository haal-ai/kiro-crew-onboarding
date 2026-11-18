import tempfile
import unittest
from pathlib import Path
from onboarding.common import capture
from onboarding.evidence import verify_source

class RawCitationTests(unittest.TestCase):
    def test_flattened_html_or_decoded_entities_are_not_exact_capture(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);record=capture(root,'<p>Alpha <strong>beta</strong> &amp; gamma</p>',{'source_id':'s','version':'1','uri':'https://example.test/page'})
            source={'source_id':'s','version':'1','uri':'https://example.test/page','excerpt':'Alpha beta & gamma'}
            with self.assertRaisesRegex(ValueError,'Exact documentation excerpt'):verify_source(source,root,[record],{})
            source['excerpt']='Alpha <strong>beta</strong> &amp; gamma'
            self.assertTrue(verify_source(source,root,[record],{})['verified'])
