import tempfile
import unittest
from pathlib import Path
from onboarding import jobs,reassessment
from onboarding.common import read,write,digest


class ScopedReassessmentTests(unittest.TestCase):
    def test_reassesses_only_incomplete_shard_and_preserves_budget_and_evidence(self):
        with tempfile.TemporaryDirectory() as tmp:
            data=Path(tmp);job=jobs.create(data,{'name':'Example','boundary':'local scope','sources':[{'type':'local','location':__file__}]});root=Path(job['workspace'])
            source=root/'evidence/shard.json';write(source,[]);tasks=[]
            for name,complete in [('intended_1',False),('intended_2',True)]:
                t=jobs.task(root,name,'Read captured sources',[str(source)],name+'.json',{})
                write(t['output'],{'document':{'metadata':{'assessment_complete':complete}}});tasks.append(t)
            write(root/'control/extraction-tasks.json',tasks)
            budget=root/'control/tasks/repair_2_example.json';write(budget,{'spent':True});budget_hash=digest(budget.read_bytes())
            history=root/'outputs/repair-receipts.json';write(history,[{'repair_task':'repair_2_example'}]);history_hash=digest(history.read_bytes())
            untouched=Path(tasks[1]['output']).read_bytes();old=Path(tasks[0]['output']).read_bytes()
            job['status']='blocked';jobs.save(data,job)
            result=reassessment.prepare(data,job['id'])
            self.assertEqual(['intended_1'],[t['name'] for t in result['tasks']]);self.assertFalse(result['repair_budget_reset'])
            self.assertEqual(untouched,Path(tasks[1]['output']).read_bytes());self.assertFalse(Path(tasks[0]['output']).exists())
            self.assertEqual(budget_hash,digest(budget.read_bytes()));self.assertEqual(history_hash,digest(history.read_bytes()))
            archives=list((root/'control/task-history/intended_1').glob('*/proposal.json'));self.assertEqual([old],[p.read_bytes() for p in archives])
            with self.assertRaisesRegex(ValueError,'Unchanged'): reassessment.prepare(data,job['id'])
            job['status']='running';jobs.save(data,job)
            with self.assertRaisesRegex(ValueError,'stopped'): reassessment.prepare(data,job['id'])

    def test_independent_claim_revision_requires_current_evidence_and_diagnosis(self):
        with tempfile.TemporaryDirectory() as tmp:
            data=Path(tmp);job=jobs.create(data,{'name':'Example','boundary':'local scope','sources':[{'type':'local','location':__file__}]});root=Path(job['workspace'])
            source=root/'evidence/shard.json';write(source,[])
            task=jobs.task(root,'intended_1','Read local evidence',[str(source)],'intended_1.json',{})
            original={'claims':[{'id':'context'}],'document':{'metadata':{'assessment_complete':True}}};write(task['output'],original)
            write(root/'control/extraction-tasks.json',[task]);write(root/'graph/candidate.json',{'candidate':True})
            report={'snapshot_sha256':digest((root/'graph/candidate.json').read_bytes()),'defects':[{'kind':'claim','id':'context','reason':'No evidenced solution relationship'}]};write(root/'outputs/semantic-review.json',report)
            job['status']='blocked';jobs.save(data,job)
            with self.assertRaisesRegex(ValueError,'concrete diagnosis'): reassessment.prepare(data,job['id'],['context'],'short')
            reason='The dependency relevance contract conflated adjacent team context with an evidenced solution relationship.'
            with self.assertRaisesRegex(ValueError,'not independently flagged'): reassessment.prepare(data,job['id'],['unflagged'],reason)
            report['snapshot_sha256']='stale';write(root/'outputs/semantic-review.json',report)
            with self.assertRaisesRegex(ValueError,'current independent review'): reassessment.prepare(data,job['id'],['context'],reason)
            report['snapshot_sha256']=digest((root/'graph/candidate.json').read_bytes());write(root/'outputs/semantic-review.json',report)
            receipt=reassessment.prepare(data,job['id'],['context'],reason)
            self.assertEqual(['intended_1'],[t['name'] for t in receipt['tasks']])
            revised=read(root/'control/extraction-tasks.json')[0]
            self.assertEqual(original,read(revised['inputs'][-1]))
            self.assertEqual(['context'],[f['id'] for f in read(revised['inputs'][-2])['flags']])
            self.assertEqual(['context'],revised['claim_projection']['claim_ids'])
            self.assertEqual({'claim_updates'},set(revised['schema']))
            self.assertEqual('flagged-claims',receipt['tasks'][0]['mode'])
            self.assertFalse(receipt['repair_budget_reset'])

    def test_comparison_revision_keeps_primary_evidence_owner_and_rejects_other_tasks(self):
        with tempfile.TemporaryDirectory() as tmp:
            data=Path(tmp);job=jobs.create(data,{'name':'Example','boundary':'local scope','sources':[{'type':'local','location':__file__}]});root=Path(job['workspace'])
            source=root/'evidence/shard.json';write(source,[])
            task=jobs.task(root,'repo_1','Read pinned code',[str(source)],'repo_1.json',{})
            write(task['output'],{'claims':[],'document':{'metadata':{}}})
            write(root/'control/extraction-tasks.json',[task]);write(root/'graph/candidate.json',{})
            write(root/'outputs/semantic-review.json',{'snapshot_sha256':digest((root/'graph/candidate.json').read_bytes()),'defects':[{'kind':'comparison','id':'trace:caller','reason':'Pinned local caller was overlooked'}]})
            job['status']='blocked';jobs.save(data,job)
            reason='Caller-search contract omitted local message generation and profile selection before declaring caller identity unknown.'
            with self.assertRaisesRegex(ValueError,'not a primary'): reassessment.prepare(data,job['id'],reason=reason,task_names=['unrelated'],defect_ids=['trace:caller'])
            receipt=reassessment.prepare(data,job['id'],reason=reason,task_names=['repo_1'],defect_ids=['trace:caller'])
            self.assertEqual(['repo_1'],[t['name'] for t in receipt['tasks']])
            packet=read(receipt['tasks'][0]['packet'])
            self.assertEqual(['trace:caller'],[f['id'] for f in packet['flags']])
            self.assertFalse(receipt['repair_budget_reset'])

    def test_missing_caller_uses_assigned_evidence_slots_without_full_repo_replacement(self):
        with tempfile.TemporaryDirectory() as tmp:
            data=Path(tmp);job=jobs.create(data,{'name':'Example','boundary':'local scope','sources':[{'type':'local','location':__file__}]});root=Path(job['workspace'])
            source=root/'evidence/shard.json';write(source,[])
            task=jobs.task(root,'repo_1','Read pinned code',[str(source),str(root/'repos/source_3')],'repo_1.json',{})
            write(task['output'],{'claims':[],'document':{'nodes':[{'id':'entry','claim_ids':[]}],'edges':[],'metadata':{'assessment_complete':True}}})
            write(root/'control/extraction-tasks.json',[task]);write(root/'graph/candidate.json',{})
            write(root/'evidence/capture.json',{'baselines':{'https://example.test/repo':{'local_path':'repos/source_3'}}})
            write(root/'outputs/semantic-review.json',{'snapshot_sha256':digest((root/'graph/candidate.json').read_bytes()),'defects':[{'kind':'comparison','id':'trace:caller','reason':'Pinned local caller was overlooked'}]})
            job['status']='blocked';jobs.save(data,job)
            receipt=reassessment.prepare(data,job['id'],reason='The bounded caller search omitted local message construction and selected profile evidence.',task_names=['repo_1'],defect_ids=['trace:caller'])
            revised=read(root/'control/extraction-tasks.json')[0]
            self.assertEqual({'claim_updates','new_claims','node_claim_updates'},set(revised['schema']))
            projection=revised['claim_projection'];self.assertEqual([],projection['claim_ids'])
            self.assertEqual('https://example.test/repo',projection['repository'])
            self.assertEqual(['trace:caller'],[f['id'] for f in projection['new_claim_slots'].values()])
            self.assertFalse(receipt['repair_budget_reset'])

    def test_explicit_incomplete_code_extraction_fails_before_reconciliation(self):
        from onboarding.runner import validate_triage
        task={'name':'repo_11'}
        with self.assertRaisesRegex(ValueError,'Explicitly incomplete extraction'):
            validate_triage(task,{'document':{'metadata':{'assessment_complete':True,'extraction_complete':False}}})
        with self.assertRaisesRegex(ValueError,'Explicitly incomplete extraction'):
            validate_triage(task,{'document':{'metadata':{'extraction_complete':False,'repair':{'extraction_reassessed':True}}}})
        validate_triage(task,{'document':{'metadata':{'assessment_complete':True,'extraction_complete':True}}})

    def test_complete_flags_cannot_hide_explicit_unexamined_in_scope_modules(self):
        from onboarding.runner import validate_triage
        with self.assertRaisesRegex(ValueError,'incomplete extraction'):
            validate_triage({'name':'repo_1'},{'document':{'metadata':{'assessment_complete':True,'extraction_complete':True,'remaining_in_scope_gaps':['Unexamined local reply exchange']}}})

    def test_incomplete_repository_gets_bounded_completion_and_diagnosed_scope_slots(self):
        with tempfile.TemporaryDirectory() as tmp:
            data=Path(tmp);job=jobs.create(data,{'name':'Example','boundary':'Configured local scope','sources':[{'type':'local','location':__file__}]});root=Path(job['workspace'])
            capture=root/'evidence/capture.json';write(capture,{'baselines':{'https://example.test/repo':{'local_path':'repos/source_1'}}})
            task=jobs.task(root,'repo_1','Examine local exchanges',[str(capture),str(root/'repos/source_1')],'repo_1.json',{})
            original={'claims':[],'document':{'nodes':[{'id':'entry','claim_ids':[]}],'edges':[],'metadata':{'extraction_complete':False}}};write(task['output'],original)
            write(root/'control/extraction-tasks.json',[task]);job['status']='blocked';jobs.save(data,job)
            facet='Inspect the pinned downstream request, reply and bypass branches for the already modeled local process.'
            result=reassessment.prepare(data,job['id'],scope_facets={'repo_1':[facet]})
            amended=read(root/'control/tasks/repo_1.json')
            self.assertTrue(amended['completion_projection']['sparse'])
            self.assertEqual({'claim_updates','completion_metadata','new_claims','node_claim_updates'},set(amended['schema']))
            self.assertEqual([facet],[slot['reason'] for slot in amended['completion_projection']['new_claim_slots'].values()])
            self.assertEqual(original,read(amended['inputs'][-1]))
            self.assertFalse(result['repair_budget_reset'])

    def test_cancelled_oversized_completion_reuses_only_its_hash_bound_preimage(self):
        with tempfile.TemporaryDirectory() as tmp:
            data=Path(tmp);job=jobs.create(data,{'name':'Example','boundary':'Local scope','sources':[{'type':'local','location':__file__}]});root=Path(job['workspace'])
            preimage=root/'control/preimage.json';write(preimage,{'claims':[],'document':{'nodes':[],'edges':[],'metadata':{'extraction_complete':False}}})
            task=jobs.task(root,'repo_1','Examine local scope',[str(preimage)],'repo_1.json',{})
            task['completion_projection']={'preimage':str(preimage)};write(root/'control/tasks/repo_1.json',task);write(root/'control/extraction-tasks.json',[task]);sid='a'*16
            write(root/'control/agent-runs/repo_1.json',{'spawn_id':sid,'state':'running'})
            job['status']='blocked';jobs.save(data,job)
            with self.assertRaisesRegex(ValueError,'No incomplete'):reassessment.prepare(data,job['id'])
            write(root/'control/cancellations'/(sid+'.json'),{'source':'native-dashboard-task-cancel','job_id':job['id'],'spawn_id':sid,'http_status':200,'native_response':{'cancelled':True,'task':{'id':sid,'terminal':True,'state':'cancelled'}}})
            result=reassessment.prepare(data,job['id'])
            packet=read(result['tasks'][0]['packet']);self.assertEqual('immutable-preimage-of-natively-cancelled-run',packet['previous_proposal_origin'])
            self.assertFalse(result['repair_budget_reset']);self.assertFalse(Path(task['output']).exists())
            self.assertTrue((root/'control/task-history/repo_1').exists())
