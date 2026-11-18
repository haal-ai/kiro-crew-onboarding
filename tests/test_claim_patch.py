import copy
import json
import tempfile
import unittest
from pathlib import Path
from onboarding import jobs
from onboarding.claim_patch import materialize
from onboarding.common import read,write,digest
from onboarding.proposals import collect


class ClaimPatchTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)/'job'
        raw=self.root/'evidence/raw.txt';raw.parent.mkdir(parents=True);raw.write_text('Condition A. Condition B.')
        self.source={'source_id':'source_1','uri':'https://example.test/pages/1','version':'1','excerpt':'Condition A.'}
        self.claim={'id':'flag','statement':'Condition A.','status':'supported','owner':'solution-owner','sources':[self.source]}
        self.original={'claims':[self.claim,{'id':'other','statement':'Unchanged','status':'unknown','owner':'solution-owner','sources':[]}],
                       'document':{'nodes':[{'id':'node','claim_ids':['flag']}],'edges':[],'metadata':{'authority':'unchanged'}},'triage_updates':['unchanged']}
        self.preimage=self.root/'control/preimage.json';write(self.preimage,self.original)
        write(self.root/'evidence/capture.json',{'records':[dict(self.source,local_path='evidence/raw.txt',sha256=digest(raw.read_bytes()))],'baselines':{}})
        self.task=jobs.task(self.root,'intended_1','Correct only flag',[str(self.preimage)],'intended_1.json',{'claim_updates':[]})
        self.task['claim_projection']={'preimage':str(self.preimage),'claim_ids':['flag'],'review_snapshot_sha256':'reviewed'}
        self.updated=copy.deepcopy(self.claim);self.updated['statement']='Condition A, with the second condition retained.'
        self.delta={'claim_updates':[self.updated]}

    def test_preserves_every_unassigned_claim_graph_and_metadata(self):
        value,receipt=materialize(self.root,self.task,self.delta)
        expected=copy.deepcopy(self.original);expected['claims'][0]=self.updated
        self.assertEqual(expected,value);self.assertEqual(self.original,read(self.preimage))
        self.assertEqual(['flag'],receipt['claim_ids']);self.assertEqual('reviewed',receipt['review_snapshot_sha256'])

    def test_rejects_missing_extra_duplicate_and_new_claim_ids(self):
        for updates in ([],[self.updated,self.updated],[dict(self.updated,id='new')],[self.updated,dict(self.updated,id='other')]):
            with self.subTest(updates=updates),self.assertRaisesRegex(ValueError,'exactly the flagged'):
                materialize(self.root,self.task,{'claim_updates':updates})

    def test_rejects_graph_or_metadata_replacement(self):
        for key in ('document','triage_updates','claims'):
            with self.subTest(key=key),self.assertRaisesRegex(ValueError,'graph or metadata'):
                materialize(self.root,self.task,dict(self.delta,**{key:[]}))

    def test_requires_immutable_preimage_and_primary_task(self):
        with self.assertRaisesRegex(ValueError,'primary extraction'):
            materialize(self.root,dict(self.task,name='semantic_review_1'),self.delta)
        write(self.preimage,{'changed':True})
        with self.assertRaisesRegex(ValueError,'preimage changed'):materialize(self.root,self.task,self.delta)

    def run_fixture(self,delta):
        home=Path(self.tmp.name)/'subagents';run=home/('a'*16)
        write(run/'state.json',{'result_complete':True,'app':'onboarding','agent':'onboarding-analyst','task':json.dumps(self.task)})
        raw='<onboarding-proposal>'+json.dumps({'task_name':self.task['name'],'proposal':delta})+'</onboarding-proposal>'
        (run/'result.txt').write_text(raw)
        return home,raw

    def test_completed_authentic_delta_is_verified_materialized_and_audited(self):
        home,raw=self.run_fixture(self.delta)
        self.assertTrue(collect(self.root,self.task,'a'*16,home))
        value=read(self.task['output']);self.assertEqual(self.original['document'],value['document'])
        self.assertEqual(self.updated,value['claims'][0])
        receipt=read(self.root/'control/result-ingest/intended_1.json')
        self.assertEqual(digest(raw.encode()),receipt['result_sha256'])
        self.assertEqual(digest(Path(self.task['output']).read_bytes()),receipt['output_sha256'])
        self.assertEqual(1,receipt['projection']['verified_citations'])
        self.assertEqual('flagged-claim-projection-v1',receipt['projection']['contract'])

    def test_bad_exact_citation_never_writes_projected_proposal(self):
        delta=copy.deepcopy(self.delta);delta['claim_updates'][0]['sources'][0]['excerpt']='Absent condition.'
        home,_=self.run_fixture(delta)
        with self.assertRaisesRegex(ValueError,'source verification failed'):collect(self.root,self.task,'a'*16,home)
        self.assertFalse(Path(self.task['output']).exists())

    def slot_fixture(self):
        task=copy.deepcopy(self.task)
        task['claim_projection'].update(new_claim_slots={'slot':{'id':'trace:caller','kind':'comparison'}},repository='https://example.test/repo')
        new=copy.deepcopy(self.claim);new['id']='slot';new['sources'][0]['repository']='https://example.test/repo'
        delta=dict(self.delta,new_claims=[new],node_claim_updates=[{'id':'node','claim_ids':['slot']}])
        return task,delta

    def test_new_evidence_is_optional_and_only_attaches_to_existing_objects(self):
        task,delta=self.slot_fixture();value,receipt=materialize(self.root,task,delta)
        self.assertEqual(['flag','slot'],value['document']['nodes'][0]['claim_ids'])
        self.assertEqual(self.original['document']['metadata'],value['document']['metadata'])
        self.assertEqual([],value['document']['edges'])
        self.assertEqual(['slot'],receipt['new_claim_ids'])
        value,_=materialize(self.root,task,dict(delta,new_claims=[],node_claim_updates=[]))
        self.assertEqual(self.original['document'],value['document'])

    def test_new_evidence_rejects_unassigned_identity_repository_or_attachment(self):
        task,delta=self.slot_fixture();cases=[]
        bad=copy.deepcopy(delta);bad['new_claims'][0]['id']='outside';cases.append(bad)
        bad=copy.deepcopy(delta);bad['new_claims'][0]['sources'][0]['repository']='https://example.test/other';cases.append(bad)
        bad=copy.deepcopy(delta);bad['node_claim_updates'][0]['id']='invented';cases.append(bad)
        bad=copy.deepcopy(delta);bad['node_claim_updates'][0]['claim_ids']=['flag'];cases.append(bad)
        bad=copy.deepcopy(delta);bad['node_claim_updates']=[];cases.append(bad)
        for bad in cases:
            with self.subTest(bad=bad),self.assertRaises(ValueError):materialize(self.root,task,bad)

    def test_completion_preserves_unflagged_topology_and_metadata(self):
        task=copy.deepcopy(self.task)
        task['completion_projection']=task.pop('claim_projection')
        proposal=copy.deepcopy(self.original);proposal['claims'][0]=self.updated
        proposal['document']['metadata'].update(assessment_complete=True,extraction_complete=True,completion_evidence={'examined_scope':['assigned modules']})
        value,receipt=materialize(self.root,task,proposal)
        self.assertEqual(proposal,value)
        self.assertEqual('scoped-extraction-completion-v1',receipt['contract'])
        for mutate in ('claim','edge','metadata'):
            bad=copy.deepcopy(proposal)
            if mutate=='claim':bad['claims'][1]['statement']='changed unrelated'
            if mutate=='edge':bad['document']['edges']=[{'id':'invented'}]
            if mutate=='metadata':bad['document']['metadata']['authority']='changed'
            with self.subTest(mutate=mutate),self.assertRaises(ValueError):materialize(self.root,task,bad)

    def test_sparse_completion_adds_only_assigned_facts_and_preserves_honest_gaps(self):
        task,delta=self.slot_fixture();task['completion_projection']=task.pop('claim_projection');task['completion_projection']['sparse']=True
        metadata={'assessment_complete':False,'extraction_complete':False,'completion_scope':'Original configured local scope','completion_evidence':{'examined':['local conditional caller']},'remaining_in_scope_gaps':['Unexamined pinned reply wiring']}
        value,receipt=materialize(self.root,task,dict(delta,completion_metadata=metadata))
        self.assertEqual(self.original['claims'][1],value['claims'][1])
        self.assertEqual('unchanged',value['document']['metadata']['authority'])
        self.assertFalse(value['document']['metadata']['extraction_complete'])
        self.assertEqual('scoped-extraction-completion-v2',receipt['contract'])
        with self.assertRaisesRegex(ValueError,'explicit scope'):
            materialize(self.root,task,dict(delta,completion_metadata=dict(metadata,authority='replacement')))

    def test_attachment_can_repeat_existing_node_refs_but_cannot_import_foreign_refs(self):
        task,delta=self.slot_fixture();delta['node_claim_updates'][0]['claim_ids']=['flag','slot']
        value,_=materialize(self.root,task,delta)
        self.assertEqual(['flag','slot'],value['document']['nodes'][0]['claim_ids'])
        delta['node_claim_updates'][0]['claim_ids']=['other','slot']
        with self.assertRaisesRegex(ValueError,'Attachments'):materialize(self.root,task,delta)

    def test_scope_serialization_aliases_preserve_limits_and_exact_node_identity(self):
        task,delta=self.slot_fixture();task['completion_projection']=task.pop('claim_projection');task['completion_projection']['sparse']=True
        delta['node_claim_updates']=[{'node_id':'node','claim_ids':['slot']}]
        metadata={'assessment_complete':True,'extraction_complete':True,'completion_scope':'Assigned gap only','completion_evidence':{'examined_files':['code.cpp'],'conditional_chains':['conditional return']},'remaining_in_scope_gaps':[],'coverage_limitations':['External runtime remains unverified']}
        raw=copy.deepcopy(delta);value,receipt=materialize(self.root,task,dict(delta,completion_metadata=metadata))
        self.assertEqual(raw,delta)
        self.assertEqual(['External runtime remains unverified'],value['document']['metadata']['completion_evidence']['coverage_limitations'])
        self.assertEqual(['flag','slot'],value['document']['nodes'][0]['claim_ids']);self.assertEqual(2,len(receipt['serialization_aliases']))
        delta['node_claim_updates'][0]['id']='different'
        with self.assertRaisesRegex(ValueError,'Conflicting node identity'):materialize(self.root,task,dict(delta,completion_metadata=metadata))

    def test_scoped_limit_alias_cannot_hide_remaining_local_gaps(self):
        task,delta=self.slot_fixture();task['completion_projection']=task.pop('claim_projection');task['completion_projection']['sparse']=True
        metadata={'assessment_complete':False,'extraction_complete':False,'completion_scope':'Incomplete local paths','completion_evidence':{'examined_files':['code.cpp']},'remaining_in_scope_gaps':[{'owner':'fixture','scope':'Local callback','gap':'Unexamined callback'}],'scoped_limitations':{'external':'External runtime unverified'}}
        value,_=materialize(self.root,task,dict(delta,completion_metadata=metadata))
        self.assertFalse(value['document']['metadata']['extraction_complete'])
        self.assertEqual(metadata['remaining_in_scope_gaps'],value['document']['metadata']['remaining_in_scope_gaps'])
        self.assertEqual(metadata['scoped_limitations'],value['document']['metadata']['completion_evidence']['scoped_limitations'])
