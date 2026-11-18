import tempfile
import unittest
from pathlib import Path
from onboarding.common import write
from onboarding.triage import classify


class MetadataTests(unittest.TestCase):
    def test_archived_status_does_not_depend_on_page_title(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            write(root/'page.json', {'status':'archived','body':{'storage':{'value':'Learning plan'}}})
            record={'local_path':'page.json','title':'Nicolas - DEV'}
            self.assertTrue(classify(record,root)['triage']['archived'])
            write(root/'page.json', {'status':'current','body':{'storage':{'value':'Ensure to update ODIS when something is outdated'}}})
            self.assertFalse(classify(record,root)['triage']['archived'])
