"""Synthetic scope regressions; no accepted live graph is seeded."""
import copy
import unittest
import test_invariants as fixture
from onboarding import model
from onboarding.views import generate


class ViewScopeTests(unittest.TestCase):
    setUp=fixture.Invariants.setUp

    def test_short_process_name_does_not_match_every_uri_field(self):
        proposal=copy.deepcopy(self.proposal)
        proposal['document']['nodes'][0]['label']='RI'
        proposal['document']['nodes'] += [{'id':'c','kind':'process','label':'Other process','status':'supported','claim_ids':['c2']},{'id':'d','kind':'entity','label':'Other caller','status':'supported','claim_ids':['c2']}]
        proposal['document']['edges'] += [{'id':'f3','source':'d','destination':'c','claim_ids':['c2']},{'id':'f4','source':'c','destination':'d','claim_ids':['c2']}]
        claims=copy.deepcopy(self.claims);claims['c2']=dict(copy.deepcopy(self.claim),id='c2',statement='Other documented behaviour')
        model.build(self.root,[proposal],claims,{})
        result=generate(self.root,profile='verification',lens='BUSINESS',kind='process',scope='RI',review_candidate=True)
        self.assertEqual({'c1'},{cid for row in result['paragraphs'] for cid in row['claim_ids']})
        with self.assertRaisesRegex(ValueError,'No evidence-backed process'):
            generate(self.root,kind='process',scope='URI',review_candidate=True)

    def test_topic_search_ignores_source_metadata_keys(self):
        model.build(self.root,[self.proposal],self.claims,{})
        with self.assertRaisesRegex(ValueError,'No evidence-backed'):
            generate(self.root,kind='topic',scope='URI',review_candidate=True)
