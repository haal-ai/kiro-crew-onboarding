"""Focused authority and real graph projection checks; never installed acceptance."""
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import tempfile
import unittest
import networkx as nx
from onboarding.views import statements, narrative, diagram, presentation_deck

class Store:
    def __init__(self):
        self.meta={'claims':{}}
        self.graphs={}
        for graph,claim,word in [('intended','spec','Customers submit requests.'),('implemented','code','Requests are queued.')]:
            source={'source_id':claim,'version':'1','locator':'paragraph 1','uri':'https://example.test/'+claim}
            self.meta['claims'][claim]={'id':claim,'statement':word,'sources':[source]}
            g=nx.MultiDiGraph();g.add_node(graph+':p',id=graph+':p',kind='process',label='Request handling',claim_ids=[claim])
            g.add_node(graph+':e',id=graph+':e',kind='entity',label='Customer',claim_ids=[claim])
            g.add_edge(graph+':e',graph+':p',id='flow',label='Send "request" | details')
            self.graphs[graph]=g
    def descriptor(self,name):return {'source_graph':'intended','target_graph':'implemented'}
    def resolve(self,graph,ref):return self.graphs[graph].nodes[ref]

def link(kind,spec=True,code=True):
    return {'id':'comparison','classification':kind,'source_refs':['intended:p'] if spec else [],'target_refs':['implemented:p'] if code else [],'claim_ids':(['spec'] if spec else [])+(['code'] if code else []),'scope':'Captured snapshot only'}

class ViewsTest(unittest.TestCase):
    def setUp(self):self.store=Store()
    def test_required_side_evidence(self):
        for kind,spec,code in [('specified-not-found',False,True),('undocumented',True,False),('aligned',True,False),('partial',False,True),('conflicting',False,True)]:
            with self.subTest(kind=kind),self.assertRaises(ValueError):statements(self.store,'traceability',link(kind,spec,code))
    def test_one_sided_records_are_supported_without_fabricated_counterparts(self):
        for kind,spec,code,marker in [('specified-not-found',True,False,'SPEC-ONLY'),('undocumented',False,True,'CODE-ONLY')]:
            row=statements(self.store,'traceability',link(kind,spec,code));self.assertIn(marker,row['text']);self.assertIn('Captured snapshot only',row['text'])
    def test_conflict_authority_and_plain_narration(self):
        row=statements(self.store,'traceability',link('conflicting'))
        self.assertLess(row['text'].index('Requests are queued.'),row['text'].index('Specification says otherwise'))
        self.assertEqual(narrative(row),'Implemented behaviour: Requests are queued. Specification says otherwise: Customers submit requests.')
        self.assertNotIn('https://',narrative(row))
    def test_mermaid_keeps_flow_meaning_and_escapes_syntax(self):
        mmd,_,_=diagram(self.store,'intended','presentable')
        self.assertIn('Send &quot;request&quot; &#124; details',mmd)
    def test_shared_comparison_does_not_hide_another_process(self):
        self.store.graphs['intended'].add_node('intended:child',kind='process',label='Child handling',claim_ids=['spec'])
        row=statements(self.store,'traceability',link('aligned'))
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'context.svg';path.write_text('<svg/>')
            deck=presentation_deck(self.store,[row],'intended','Overview','snapshot',path,'BUSINESS')
        self.assertEqual({'Request handling','Child handling'},{s['title'] for s in deck['slides'][2:]})
        self.assertTrue(any('Process graph object: intended:child;' in s['notes'] for s in deck['slides']))

    def test_forge_deck_has_real_context_and_process_claims(self):
        row=statements(self.store,'traceability',link('aligned'))
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'context.svg';path.write_text('<svg xmlns="http://www.w3.org/2000/svg"><text>Request handling</text></svg>')
            deck=presentation_deck(self.store,[row],'intended','Solution overview','snapshot-hash',path,'BUSINESS')
        self.assertEqual(len(deck['slides']),3)
        self.assertTrue(deck['slides'][1]['image'].startswith('data:image/svg+xml;base64,'))
        self.assertIn('Customers submit requests.',deck['slides'][2]['bullets'][0])
        self.assertEqual(deck['slides'][2]['title'],'Request handling')
        for slide in deck['slides']:
            self.assertTrue(slide['narration']);self.assertIn('snapshot-hash',slide['notes']);self.assertIn('https://example.test/',slide['notes'])

if __name__=='__main__':unittest.main()
