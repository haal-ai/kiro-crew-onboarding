import copy
import unittest
import test_invariants as fixture
from onboarding.evidence import verify_claims


class CitationDiagnosticsTests(unittest.TestCase):
    setUp=fixture.Invariants.setUp

    def test_reports_each_failed_citation_with_exact_source_context(self):
        claim=copy.deepcopy(self.claim)
        source=claim['sources'][0]
        claim['sources']=[dict(source,excerpt='absent passage one'),dict(source,excerpt='absent passage two')]
        result=verify_claims({'c1':claim},self.root,[self.record],{})
        self.assertFalse(result['passed'])
        self.assertEqual(2,len(result['errors']))
        self.assertEqual({'absent passage one','absent passage two'},{e['rejected_excerpt'] for e in result['errors']})
        self.assertTrue(all(e['citation']['uri']==source['uri'] and e['citation']['version']=='1' for e in result['errors']))
