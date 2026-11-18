"""Synthetic scope aggregation regressions; never a live acceptance claim."""
import copy
import hashlib
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from onboarding import jobs,scope_completion as scopes
from onboarding.common import read,write,digest


class ScopedBatchCompletionTests(unittest.TestCase):
    def prepare_fixture(self,base):
        data=base/'data';job=jobs.create(data,{'name':'Synthetic scope fixture','boundary':'Synthetic code only','sources':[{'type':'local','location':__file__}]});root=Path(job['workspace']);commit='1'*40
        code=b'void Worker::run() { return; }\n';(root/'code.cpp').write_bytes(code)
        source={'source_id':'code','version':commit,'repository':'https://example.test/repo','commit':commit,'path':'code.cpp','line_start':1,'line_end':1,'excerpt_sha256':digest(code),'uri':'https://example.test/repo/blob/'+commit+'/code.cpp','retrieved_at':'2026-10-16T00:00:00Z','locator':'Worker::run'}
        cap={'records':[],'baselines':{'https://example.test/repo':{'source_id':'code','commit':commit,'local_path':'.','captured_at':source['retrieved_at'],'capture_kind':'pinned-files','files':{'code.cpp':{'local_path':'code.cpp','commit':commit,'sha256':digest(code),'git_blob_sha':hashlib.sha1(b'blob '+str(len(code)).encode()+b'\0'+code).hexdigest()}}}}}
        write(root/'evidence/capture.json',cap)
        task=jobs.task(root,'repo_1','Original local repository scope',[str(root/'evidence/capture.json'),str(root)],'repo_1.json',{})
        value={'claims':[{'id':'old','status':'unknown','statement':'Original qualified fact','owner':'fixture','sources':[]}],'document':{'nodes':[{'id':'process','claim_ids':['old']}],'edges':[],'metadata':{'preserve':'original','extraction_complete':False,'remaining_in_scope_gaps':[{'scope':'One','gap':'First available local implementation chain','owner':'fixture'},{'scope':'Two','gap':'Second available local implementation chain','owner':'fixture'}]}}}
        write(task['output'],value);write(root/'control/extraction-tasks.json',[task]);write(root/'control/tasks/repair_2_fixture.json',{'spent':True});job['status']='blocked';jobs.save(data,job)
        with patch.object(scopes.review,'task_state',return_value={'completed':True}),patch.object(scopes.review,'attest_review_transport',return_value={'synthetic':True}):
            receipt=scopes.prepare(data,job['id'],'repo_1','The collected proposal explicitly identifies two distinct unexamined local chains; isolate each for bounded completion.')
        parent=read(root/'control/tasks/repo_1.json')
        return data,root,job,parent,value,source

    def fill(self,parent,value,source,complete):
        for index,batch in enumerate(parent['completion_batches']):
            output=copy.deepcopy(value);cid=next(iter(batch['completion_projection']['new_claim_slots']))
            output['claims'].append({'id':cid,'status':'supported','statement':'Pinned local function returns','owner':'fixture','sources':[source]});output['document']['nodes'][0]['claim_ids'].append(cid)
            closed=complete or index==0
            output['document']['metadata'].update(assessment_complete=closed,extraction_complete=closed,completion_scope='Assigned chain',completion_evidence={'examined_files':['code.cpp'],'conditional_chains':['Worker::run return']},remaining_in_scope_gaps=[] if closed else [{'scope':'Two','gap':'Still unexamined local branch','owner':'fixture'}])
            write(batch['output'],output)

    def test_complete_scopes_preserve_original_content_and_detect_tampered_child(self):
        with tempfile.TemporaryDirectory() as tmp:
            data,root,job,parent,before,source=self.prepare_fixture(Path(tmp));self.fill(parent,before,source,True)
            with patch.object(scopes.review,'task_state',return_value={'completed':True}),patch.object(scopes.review,'attest_review_transport',return_value={'synthetic':True}):
                result=scopes.assemble(data,job['id'],'repo_1');self.assertTrue(result['scope_complete']);self.assertTrue(scopes.task_state(data,job['id'],parent)['completed'])
                after=read(parent['output']);self.assertEqual(before['claims'][0],after['claims'][0]);self.assertEqual(before['document']['edges'],after['document']['edges']);self.assertEqual('original',after['document']['metadata']['preserve']);self.assertEqual(['process'],[n['id'] for n in after['document']['nodes']])
                write(parent['completion_batches'][0]['output'],{'tampered':True})
                with self.assertRaisesRegex(ValueError,'evidence changed'):scopes.task_state(data,job['id'],parent)
            self.assertEqual({'spent':True},read(root/'control/tasks/repair_2_fixture.json'));self.assertFalse((root/'graph/snapshot.json').exists())

    def test_one_unfinished_scope_keeps_parent_incomplete(self):
        with tempfile.TemporaryDirectory() as tmp:
            data,root,job,parent,before,source=self.prepare_fixture(Path(tmp));self.fill(parent,before,source,False)
            with patch.object(scopes.review,'task_state',return_value={'completed':True}),patch.object(scopes.review,'attest_review_transport',return_value={'synthetic':True}):
                result=scopes.assemble(data,job['id'],'repo_1')
            self.assertFalse(result['scope_complete']);self.assertFalse(read(parent['output'])['document']['metadata']['extraction_complete']);self.assertEqual(1,len(result['remaining_gaps']))

    def test_refinement_keeps_closed_scope_facts_and_launches_only_recorded_remainder(self):
        with tempfile.TemporaryDirectory() as tmp:
            data,root,job,parent,before,source=self.prepare_fixture(Path(tmp));self.fill(parent,before,source,False)
            with patch.object(scopes.review,'task_state',return_value={'completed':True}),patch.object(scopes.review,'attest_review_transport',return_value={'synthetic':True}):
                scopes.assemble(data,job['id'],'repo_1');collected=read(parent['output'])
                result=scopes.prepare(data,job['id'],'repo_1','One original scope closed with verified primary evidence. Refine only the recorded unexamined local remainder without repeating completed analysis.')
            revised=read(root/'control/tasks/repo_1.json');self.assertEqual(1,len(revised['completion_batches']))
            self.assertEqual(collected,read(revised['completion_assembly']['preimage']))
            self.assertFalse(result['repair_budget_reset']);self.assertFalse((root/'graph/snapshot.json').exists())
