import copy
import tempfile
import unittest
from pathlib import Path
from onboarding import jobs, revisions, model
from onboarding.common import capture, write, read
from onboarding.graphlib.store import trace_pairs, GraphStore
from onboarding.runner import validate_triage
import test_invariants as fixture


class RevisionTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.data=Path(self.tmp.name)/'data'
        self.parent=jobs.create(self.data,{'name':'Example','boundary':'Example only','sources':[{'type':'local','location':__file__}]})
        self.root=Path(self.parent['workspace'])
        rec=capture(self.root,'Captured specification',{'source_id':'source_1','title':'Specification','version':'1'})
        write(self.root/'evidence/capture.json',{'records':[rec],'baselines':{},'triage':[],'coverage':[]})
        write(self.root/'proposals/rejected.json',{'rejected':True})
        write(self.root/'outputs/repair-receipts.json',[{'repair_task':'repair_2_example'}])
        self.parent['status']='blocked';jobs.save(self.data,self.parent)

    def test_revision_preserves_parent_and_deduplicates_without_reusing_proposals(self):
        before=revisions.inventory(self.root)
        new=revisions.create(self.data,self.parent['id']);root=Path(new['workspace'])
        self.assertNotEqual(self.parent['id'],new['id'])
        self.assertEqual(before,revisions.inventory(self.root))
        self.assertFalse((root/'proposals').exists())
        self.assertFalse((root/'outputs/repair-receipts.json').exists())
        self.assertEqual(1,read(root/'control/revision.json')['documents_verified'])
        self.assertEqual(new['id'],revisions.create(self.data,self.parent['id'])['id'])
        self.assertEqual(self.parent['sources'],new['sources'])

    def test_mutated_capture_is_rejected_before_job_creation(self):
        cap=read(self.root/'evidence/capture.json');path=self.root/cap['records'][0]['local_path']
        path.chmod(0o644);path.write_text('changed')
        with self.assertRaisesRegex(ValueError,'hash mismatch'): revisions.create(self.data,self.parent['id'])
        self.assertEqual(1,len(jobs.list_jobs(self.data)))

    def test_active_and_accepted_jobs_cannot_be_revised(self):
        self.parent['status']='running';jobs.save(self.data,self.parent)
        with self.assertRaisesRegex(ValueError,'stopped'): revisions.create(self.data,self.parent['id'])
        self.parent['status']='blocked';jobs.save(self.data,self.parent)
        write(self.root/'graph/snapshot.json',{})
        with self.assertRaisesRegex(ValueError,'unaccepted'): revisions.create(self.data,self.parent['id'])

    def test_triage_cannot_silently_omit_or_duplicate_pages(self):
        path=self.root/'shard.json';write(path,[{'sha256':'one'},{'sha256':'two'}])
        task={'name':'intended_1','inputs':[str(path)]}
        one={'sha256':'one','type':'design','reason':'Design heading','authority':'proposal','relevance':'dependency-context','relevance_reason':'External caller context'}
        with self.assertRaisesRegex(ValueError,'exactly one'): validate_triage(task,{'triage_updates':[one]})
        with self.assertRaisesRegex(ValueError,'exactly one'): validate_triage(task,{'triage_updates':[one,one]})
        validate_triage(task,{'triage_updates':[one,dict(one,sha256='two')]})

    def test_triage_does_not_certify_explicitly_incomplete_extraction(self):
        path=self.root/'shard.json';write(path,[])
        task={'name':'intended_1','inputs':[str(path)]}
        value={'triage_updates':[],'document':{'nodes':[],'metadata':{'assessment_complete':False,'repair':{'triage_complete':True,'extraction_reassessed':False}}}}
        with self.assertRaisesRegex(ValueError,'incomplete extraction'): validate_triage(task,value)
        value['document']['metadata']['repair']['extraction_reassessed']=True
        with self.assertRaisesRegex(ValueError,'incomplete extraction'): validate_triage(task,value)
        value['document']['metadata']['assessment_complete']=True
        validate_triage(task,value)
        value['document']['metadata']={}
        validate_triage(task,value)  # Empty in-scope evidence is allowed; no topology quota.


class ExplicitPairsTests(unittest.TestCase):
    setUp=fixture.Invariants.setUp

    def test_facet_pairs_do_not_cross_expand_and_round_trip(self):
        implemented=copy.deepcopy(self.proposal);implemented['descriptor']=model.descriptor('implemented')
        link={'id':'facets','classification':'partial','label':'Two specific facets','source_refs':['intended:a','intended:b'],'target_refs':['implemented:a','implemented:b'],'claim_ids':['c1'],'scope':'fixture','owner':'owner','next_evidence':'more evidence','correspondences':[{'source':'intended:'+x,'target':'implemented:'+x,'reason':'Exact fixture facet','claim_ids':['c1']} for x in ('a','b')]}
        trace=model.trace_proposal({'document':{'links':[link]}})
        store=model.build(self.root,[self.proposal,implemented,trace],self.claims,{})
        self.assertEqual(2,store.graphs['traceability'].number_of_edges())
        self.assertFalse(store.graphs['traceability'].has_edge('intended:a','implemented:b'))
        self.assertTrue(GraphStore(store.path).verify()['passed'])
        from onboarding.graphlib.cypher import export_index, execute
        link['claim_ids'].append('c2')
        link['correspondences'][1]['claim_ids']=['c2']
        self.claims['c2']=dict(copy.deepcopy(self.claim),id='c2')
        store=model.build(self.root,[self.proposal,implemented,model.trace_proposal({'document':{'links':[link]}})],self.claims,{})
        index=self.root/'index.kuzu';export_index(store.path,index)
        rows=execute('MATCH ()-[r:r_traceability]->() RETURN r.claim_ids AS claims',store.path,index)['rows']
        self.assertEqual({('c1',),('c2',)},{tuple(r['claims']) for r in rows})
        link['correspondences'].pop()
        with self.assertRaisesRegex(ValueError,'Every two-sided'): trace_pairs(link)

    def test_many_to_many_without_explicit_pairs_is_rejected(self):
        with self.assertRaisesRegex(ValueError,'explicit evidenced'):
            model.trace_proposal({'document':{'links':[{'source_refs':['intended:a','intended:b'],'target_refs':['implemented:a']} ]}})
