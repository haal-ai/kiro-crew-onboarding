import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from onboarding import review,jobs
from onboarding.common import write,digest


class CompleteReviewCoverageTests(unittest.TestCase):
    def fixture(self,root):
        write(root/'outputs/practices.json',{'established':[]})
        output=root/'proposals/repo_1.json';write(output,{'document':{'metadata':{'extraction_complete':True}}})
        write(root/'control/extraction-tasks.json',[{'name':'repo_1','instructions':'All local in-scope exchanges','output':str(output),'solution_boundary':'Configured application'}])
        return SimpleNamespace(meta={'claims':{'claim':{}}},names=lambda kind:[],graphs={})

    def test_scope_items_include_original_assignment_and_exact_proposal_identity(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);store=self.fixture(root);items=review.review_items(root,store)
            scope=next(x for x in items if x['kind']=='extraction')
            self.assertEqual('repo_1',scope['id']);self.assertEqual('Configured application',scope['solution_boundary'])
            self.assertEqual(digest(Path(scope['proposal']).read_bytes()),scope['proposal_sha256'])
            self.assertEqual({('claim','claim'),('extraction','repo_1')},{(x['kind'],x['id']) for x in items})

    def test_claim_only_review_cannot_accept_unreviewed_configured_extraction(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);store=self.fixture(root)
            write(root/'graph/candidate.json',{});write(root/'evidence/capture.json',{})
            packet=root/'packet.json';write(packet,{'snapshot_sha256':digest((root/'graph/candidate.json').read_bytes()),'practices_sha256':digest((root/'outputs/practices.json').read_bytes()),'capture_sha256':digest((root/'evidence/capture.json').read_bytes()),'items':[{'kind':'claim','id':'claim'}]})
            result=root/'result.json';write(result,{'snapshot_sha256':digest((root/'graph/candidate.json').read_bytes()),'packet_sha256':digest(packet.read_bytes()),'reviews':[{'kind':'claim','id':'claim','verdict':'supported','reason':'Specific source observation'}]})
            write(root/'control/semantic-review-tasks.json',[{'output':str(result),'inputs':[str(packet)]}])
            with patch.object(jobs,'job_root',return_value=(root,{})),patch.object(review,'GraphStore',return_value=store),patch.object(review,'task_state',return_value={'completed':True}):
                with self.assertRaisesRegex(ValueError,'complete snapshot'):review.verify_review(root,'fixture')
