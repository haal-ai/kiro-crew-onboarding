import copy
import unittest
import test_invariants as fixture
from onboarding import model
from onboarding.graphlib.connectivity import connectivity_report


class TraceContextTests(unittest.TestCase):
    setUp=fixture.Invariants.setUp
    def trace_store(self, both=False):
        implemented=copy.deepcopy(self.proposal)
        implemented['descriptor']=model.descriptor('implemented')
        link={'id':'bounded-gap','label':'Bounded comparison','classification':'unknown','source_refs':['intended:a'] if both else [],'target_refs':['implemented:a'],'claim_ids':['c1'],'scope':'Inspected fixture only','owner':'fixture-owner','next_evidence':'Missing specification evidence'}
        trace=model.trace_proposal({'document':{'links':[link]}})
        return model.build(self.root,[self.proposal,implemented,trace],self.claims,{})

    def test_one_sided_owned_comparison_has_one_exact_reason(self):
        store=self.trace_store()
        report=connectivity_report(store)
        self.assertTrue(report['passed'])
        expected=report['graphs']['traceability']['expected_orphans']
        self.assertEqual(['implemented:a'],[x['id'] for x in expected])
        self.assertIn('bounded-gap',expected[0]['reason'])
        self.assertEqual(0,store.graphs['traceability'].number_of_edges())

    def test_missing_counterpart_edge_still_fails_even_when_allowlisted(self):
        store=self.trace_store(both=True)
        store.descriptor('traceability')['orphan_allowlist']={'intended:a':'Test reason','implemented:a':'Test reason'}
        store.graphs['traceability'].clear_edges()
        report=connectivity_report(store)
        self.assertFalse(report['passed'])
        self.assertTrue(report['graphs']['traceability']['counterpart_orphans'])

    def test_unexplained_orphan_is_not_covered_by_another_comparison(self):
        store=self.trace_store()
        store.graphs['traceability'].add_node('implemented:b',id='implemented:b',kind='reference')
        report=connectivity_report(store)
        self.assertFalse(report['passed'])
        self.assertIn('implemented:b',report['graphs']['traceability']['defect_orphans'])
