"""Synthetic negative regressions; no installed/live acceptance claim."""
import copy
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from onboarding.common import capture,write
from onboarding.evidence import verify_claims
from onboarding import jobs,model,runner
from onboarding.adapters import Adapter

class Invariants(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup);self.root=Path(self.temp.name)
        self.record=capture(self.root,'Specification says: receive and return the request.',{'source_id':'doc','version':'1','uri':'https://example.test/pages/12/spec','source_type':'local'})
        self.claim={'id':'c1','statement':'Receive and return a request','status':'supported','owner':'fixture-owner','sources':[{'source_id':'doc','version':'1','uri':'https://example.test/pages/12/spec','locator':'paragraph 1','retrieved_at':'2026-10-16T00:00:00Z','excerpt':'receive and return the request.'}]}
        self.claims={'c1':self.claim}
        self.proposal={'descriptor':model.descriptor('intended'),'document':{'nodes':[{'id':'a','kind':'process','label':'Receive','status':'supported','claim_ids':['c1']},{'id':'b','kind':'entity','label':'Caller','status':'supported','claim_ids':['c1']}],'edges':[{'id':'f1','source':'b','destination':'a','label':'request','claim_ids':['c1']},{'id':'f2','source':'a','destination':'b','label':'response','claim_ids':['c1']}]}}

    def test_doc_version_uri_excerpt_and_hash_boundaries(self):
        self.assertTrue(verify_claims(self.claims,self.root,[self.record],{})['passed'])
        for key,value in [('version','2'),('uri','https://other.test/pages/12'),('excerpt','invented absent behaviour')]:
            altered=copy.deepcopy(self.claims);altered['c1']['sources'][0][key]=value
            self.assertFalse(verify_claims(altered,self.root,[self.record],{})['passed'])
        raw=self.root/self.record['local_path'];raw.chmod(0o644);raw.write_text('altered source')
        self.assertFalse(verify_claims(self.claims,self.root,[self.record],{})['passed'])

    def test_schema_dangling_and_isolate_fail(self):
        store=model.build(self.root,[self.proposal],self.claims,{})
        self.assertTrue(store.verify()['passed'])
        for mutation in ('dangling','isolate','claim'):
            p=copy.deepcopy(self.proposal)
            if mutation=='dangling': p['document']['edges'][0]['destination']='missing'
            if mutation=='isolate': p['document']['nodes'].append({'id':'alone','kind':'entity','label':'Absent relation','status':'supported','claim_ids':['c1']})
            if mutation=='claim': p['document']['nodes'][0]['claim_ids']=['missing']
            with self.assertRaises(Exception): model.build(self.root,[p],self.claims,{})

    def test_code_locator_requires_symbol_or_exact_evidenced_lines(self):
        claim=copy.deepcopy(self.claim);source=claim['sources'][0]
        source.update(uri='https://git.example.test/repo/blob/'+'1'*40+'/code.cpp',repository='https://git.example.test/repo',commit='1'*40,path='code.cpp',line_start=1,line_end=2,locator='code.cpp:L1-L2',excerpt='exact code')
        model.build(self.root,[self.proposal],{'c1':claim},{})
        for locator in ('code.cpp:1-2','code.cpp:1-2; procedural documentation only','code.cpp:L1-L2; exact source'):
            source['locator']=locator;model.build(self.root,[self.proposal],{'c1':claim},{})
        source['line_end']=1
        for locator in ('code.cpp:1','code.cpp:L1; single exact line'):
            source['locator']=locator;model.build(self.root,[self.proposal],{'c1':claim},{})
        source['line_end']=2;source['locator']='code.cpp:L1-L2'
        for patch_value in ({'locator':'general code'},{'locator':'code.cpp:1-3; conflicting range'},{'locator':'other.cpp:1-2'},{'excerpt':''},{'line_end':0},{'commit':''}):
            changed=copy.deepcopy(claim);changed['sources'][0].update(patch_value)
            with self.subTest(patch=patch_value),self.assertRaises(ValueError):model.build(self.root,[self.proposal],{'c1':changed},{})

    def test_registry_extension_and_aggregate_identity(self):
        p=copy.deepcopy(self.proposal);p['descriptor']=model.descriptor('tests')
        aggregate=model.aggregate([self.proposal,p],name='combined')
        self.assertEqual(4,len(aggregate['document']['nodes']))
        self.assertEqual(4,len(aggregate['document']['edges']))
        store=model.build(self.root,[self.proposal,p,aggregate],self.claims,{})
        self.assertEqual(3,len(store.names('primary')))
        self.assertEqual(4,len(store.graphs['combined']))

    def test_resolution_cannot_change_unflagged_identity(self):
        data=self.root/'data';job=jobs.create(data,{'name':'Fixture','boundary':'Regression fixture only','sources':[{'type':'local','location':str(Path(__file__).resolve())}]})
        root=Path(job['workspace']);write(root/'outputs/flagged-items.json',[{'id':'traceability:flag'}]);write(root/'proposals/reconciliation.json',{'document':{'links':[]}});write(root/'evidence/claims.json',{'claims':[self.claim]});write(root/'proposals/resolutions.json',{'decisions':[{'id':'unflagged','disposition':'explicit-unknown','reason':'fixture','claim_ids':['c1']}]})
        with self.assertRaisesRegex(ValueError,'outside flagged'): runner.apply_resolutions(data,job['id'])

    def test_confluence_pagination_capture(self):
        class Response:
            def __init__(self,obj): self.obj=obj
            def json(self): return self.obj
        page=lambda n:{'id':str(n),'title':'Specification','version':{'number':n},'body':{'storage':{'value':'actual body'}}}
        source={'id':'cf','type':'confluence','location':'https://example.test/wiki/spaces/SPACE','owner':'fixture-owner'}
        a=Adapter(source,self.root);a.session=object();a.base='https://example.test';a.space='SPACE'
        batches=[Response({'results':[page(1)],'_links':{'next':'/wiki/rest/api/content?start=1'}}),Response({'results':[page(2)],'_links':{}})]
        with patch('onboarding.adapters.get',side_effect=batches) as get:
            records,coverage=a.capture()
        self.assertEqual(2,len(records));self.assertTrue(coverage['complete']);self.assertEqual('https://example.test/wiki/rest/api/content?start=1',get.call_args[0][0])

    def test_one_source_view_preserves_claim_without_comparison(self):
        from onboarding.views import generate
        store=model.build(self.root,[self.proposal],self.claims,{})
        verified=verify_claims(self.claims,self.root,[self.record],{})
        model.accept(self.root,store,verified)
        rec=generate(self.root,'verification','BUSINESS')
        self.assertEqual(0,rec['canonical_comparisons'])
        self.assertEqual(1,rec['unreconciled_primary_claims'])
        self.assertIn('receive and return',(self.root/rec['output']/'document.md').read_text().lower())

    def test_bad_capture_never_accepted(self):
        store=model.build(self.root,[self.proposal],self.claims,{})
        with self.assertRaisesRegex(ValueError,'Counter-verification failed'): model.accept(self.root,store,{'passed':False})
        self.assertFalse((self.root/'graph/graph.json').exists())

if __name__=='__main__': unittest.main()
