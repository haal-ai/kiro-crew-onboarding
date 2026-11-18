import unittest
from pathlib import Path
from types import SimpleNamespace
import networkx as nx
from onboarding.views import position,citations,statements

class ViewAuthorityTests(unittest.TestCase):
    def test_only_declared_facet_claims_are_rendered_including_flow_claims(self):
        graph=nx.MultiDiGraph();graph.add_node('n',claim_ids=['unrelated'])
        graph.add_edge('n','m',claim_ids=['facet'])
        store=SimpleNamespace(graphs={'intended':graph},meta={'claims':{'facet':{'id':'facet','statement':'Specific ordering','sources':[{}]},'unrelated':{'id':'unrelated','statement':'Unrelated fact','sources':[{}]}}})
        text,claims=position(store,{'source_graph':'intended'},{'source_refs':['n'],'claim_ids':['facet']},'source')
        self.assertEqual('Specific ordering',text);self.assertEqual(['facet'],[c['id'] for c in claims])
    def test_owned_unknown_links_to_local_record_and_established_claim_cannot(self):
        claim={'id':'unknown:scope','statement':'Unverified execution','status':'unknown','owner':'solution-owner','sources':[]}
        store=SimpleNamespace(path=Path('/job/graph/candidate.json'))
        rendered=citations([claim],store)
        self.assertIn('UNKNOWN',rendered);self.assertIn('owner solution-owner',rendered)
        self.assertIn('../../candidate.json#/claims/unknown%3Ascope',rendered)
        with self.assertRaisesRegex(ValueError,'Unresolvable provenance'):citations([dict(claim,status='supported')],store)

    def test_one_sided_comparison_does_not_invent_a_contextual_counterpart(self):
        store=SimpleNamespace()
        self.assertEqual(('',[]),position(store,{}, {'source_refs':[],'claim_ids':['context']},'source'))

    def test_document_only_contradiction_cannot_claim_code_conflict(self):
        graph=nx.MultiDiGraph();graph.add_node("n",claim_ids=["doc"])
        claim={"id":"doc","statement":"Two intended documents disagree on notification ordering.","sources":[{"source_id":"docs","version":"1","locator":"ordering","uri":"https://example.test/design"}]}
        store=SimpleNamespace(graphs={"intended":graph,"implemented":nx.MultiDiGraph()},meta={"claims":{"doc":claim}},descriptor=lambda _: {"source_graph":"intended","target_graph":"implemented"})
        link={"id":"ordering","classification":"conflicting","source_refs":["n"],"target_refs":[],"claim_ids":["doc"],"scope":"Documentation-only ordering ambiguity"}
        with self.assertRaisesRegex(ValueError,"Two-sided authority"): statements(store,"traceability",link)
        result=statements(store,"traceability",dict(link,classification="unknown"))
        self.assertEqual(claim["statement"],result["positions"]["specification"])
        self.assertEqual("",result["positions"]["implementation"])
        self.assertEqual(["doc"],result["claim_ids"])
