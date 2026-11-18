import copy
import json
from pathlib import Path
import tempfile
import unittest
from onboarding import jobs
from onboarding.common import read,write
from onboarding.proposals import collect

class ProposalTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)/'job';self.input=Path(self.temp.name)/'input.json';write(self.input,{'synthetic':True})
        self.task=jobs.task(self.root,'fixture','Read synthetic input',[str(self.input)],'fixture.json',{'claims':[]})
        self.sid='a'*16;self.home=Path(self.temp.name)/'subagents';self.run=self.home/self.sid
        self.state={'result_complete':True,'app':'onboarding','agent':'onboarding-analyst','task':json.dumps(self.task)}
        write(self.run/'state.json',self.state)
        (self.run/'result.txt').write_text('<onboarding-proposal>'+json.dumps({'task_name':'fixture','proposal':{'claims':[]}})+'</onboarding-proposal>')
    def test_completed_result_persists_only_assigned_proposal_and_receipt(self):
        self.assertTrue(collect(self.root,self.task,self.sid,self.home))
        self.assertEqual({'claims':[]},read(self.task['output']))
        self.assertTrue((self.root/'control/result-ingest/fixture.json').is_file())
        self.assertFalse(collect(self.root,self.task,self.sid,self.home))
    def test_replay_retains_previous_output_and_transport_and_rejects_changed_raw(self):
        from onboarding.common import digest
        collect(self.root,self.task,self.sid,self.home)
        output=Path(self.task['output']).read_bytes();receipt=(self.root/'control/result-ingest/fixture.json').read_bytes()
        self.assertTrue(collect(self.root,self.task,self.sid,self.home,replay=True))
        self.assertEqual(output,(self.root/'control/input-history'/digest(output)).read_bytes())
        self.assertEqual(receipt,(self.root/'control/input-history'/digest(receipt)).read_bytes())
        with (self.run/'result.txt').open('a') as stream:stream.write('changed raw')
        with self.assertRaisesRegex(ValueError,'unchanged authenticated'):collect(self.root,self.task,self.sid,self.home,replay=True)
    def test_incomplete_run_never_writes(self):
        self.state['result_complete']=False;write(self.run/'state.json',self.state)
        self.assertFalse(collect(self.root,self.task,self.sid,self.home))
        self.assertFalse(Path(self.task['output']).exists())
    def test_other_app_failed_run_or_wrong_task_never_writes(self):
        for patch in ({'app':'other'},{'error_code':'permission_denied'},{'task':'{}'}):
            write(self.run/'state.json',dict(self.state,**patch))
            with self.assertRaises(ValueError): collect(self.root,self.task,self.sid,self.home)
            self.assertFalse(Path(self.task['output']).exists())
    def test_changed_inputs_and_missing_result_envelope_never_write(self):
        write(self.input,{'changed':True})
        with self.assertRaisesRegex(ValueError,'inputs changed'):collect(self.root,self.task,self.sid,self.home)
        write(self.input,{'synthetic':True});(self.run/'result.txt').write_text('No write tool available')
        with self.assertRaisesRegex(ValueError,'proposal envelope'):collect(self.root,self.task,self.sid,self.home)
    def test_output_path_and_required_schema_are_checked(self):
        task=copy.deepcopy(self.task);task['output']=str(self.root/'graph/graph.json')
        with self.assertRaisesRegex(ValueError,'owned proposal'): collect(self.root,task,self.sid,self.home)
        (self.run/'result.txt').write_text('<onboarding-proposal>'+json.dumps({'task_name':'fixture','proposal':{'claims':'wrong'}})+'</onboarding-proposal>')
        with self.assertRaisesRegex(ValueError,'field/type'):collect(self.root,self.task,self.sid,self.home)


class ResumeTaskTests(unittest.TestCase):
    def test_resume_reuses_task_manifest_without_rewriting_bound_inputs(self):
        from unittest.mock import patch
        from onboarding import runner
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            saved = [{'name': 'practices', 'input_hashes': {'candidate': 'original'}}]
            write(root/'control/extraction-tasks.json', saved)
            with patch.object(jobs, 'job_root', return_value=(root, {})):
                self.assertEqual(saved, runner.extraction_tasks(root, 'job_fixture'))
            self.assertFalse((root/'outputs/practices-candidates.json').exists())


class TaskBoundaryTests(unittest.TestCase):
    def test_new_tasks_receive_the_persisted_job_boundary(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            write(root/'control/job.json', {'boundary':'Example Service only; broader Platform is context'})
            task=jobs.task(root,'review','Review evidence',[],'review.json',{'reviews':[]})
            self.assertEqual('Example Service only; broader Platform is context',task['solution_boundary'])
            self.assertIn('not proof of solution ownership',task['instructions'])
