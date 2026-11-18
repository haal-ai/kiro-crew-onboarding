import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from onboarding import jobs,review
from onboarding.common import write

class ReviewReconciliationTests(unittest.TestCase):
    def test_two_sided_primary_cannot_be_accepted_without_reconciliation(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);write(root/'graph/candidate.json',{})
            store=SimpleNamespace(names=lambda kind:['intended','implemented'] if kind=='primary' else [])
            with patch.object(jobs,'job_root',return_value=(root,{})),patch.object(review,'GraphStore',return_value=store):
                with self.assertRaisesRegex(ValueError,'completed reconciliation'):review.verify_review(root,'fixture')
