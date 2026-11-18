import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from onboarding import reconciliation as batches, jobs
from onboarding.common import read,write,digest


class ReconciliationBatchTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
        write(self.root/'graph/candidate.json',{'fixture':'primary'})
        write(self.root/'evidence/claims.json',{'claims':[]})
        write(self.root/'evidence/capture.json',{'records':[]})
        write(self.root/'control/tasks/repair_2_fixture.json',{'preserved':True})
        self.template={'instructions':'Use exact evidence.','schema':{'document':{'links':[]}}}
        self.store=SimpleNamespace(graphs={'intended':{'intended:n'+str(i):{} for i in range(13)},'implemented':{'implemented:a':{},'implemented:b':{}}})
    def prepare(self):
        with patch.object(batches,'GraphStore',return_value=self.store):return batches.tasks(self.root,self.template)
    def fill(self,tasks,side='intended'):
        for task in tasks:
            refs=read(task['inputs'][0])['assigned_refs']
            links=[{'id':task['name']+'::'+str(i),'source_refs':[ref] if side=='intended' else [],'target_refs':[] if side=='intended' else [ref]} for i,ref in enumerate(refs)]
            write(task['output'],{'document':{'links':links}})
    def test_bounded_manifest_resume_preserves_original_and_repair_records(self):
        tasks=self.prepare();self.assertEqual([12,1],[len(read(t['inputs'][0])['assigned_refs']) for t in tasks])
        before=digest((self.root/'control/reconciliation-primary.json').read_bytes())
        self.assertEqual(tasks,self.prepare())
        self.assertEqual(before,digest((self.root/'control/reconciliation-primary.json').read_bytes()))
        write(self.root/'graph/candidate.json',{'later':'candidate'})
        changed=self.prepare()
        self.assertNotEqual(tasks[0]['input_hashes'],changed[0]['input_hashes'])
        self.assertNotEqual(before,digest((self.root/'control/reconciliation-primary.json').read_bytes()))
        self.assertTrue((self.root/'control/input-history'/before).is_file())
        self.assertEqual({'preserved':True},read(self.root/'control/tasks/repair_2_fixture.json'))
    def test_assembly_requires_complete_receipts_and_assigned_coverage(self):
        tasks=self.prepare();self.fill(tasks)
        with patch.object(jobs,'job_root',return_value=(self.root,{})),patch.object(batches.review,'task_state',return_value={'completed':False}):
            with self.assertRaisesRegex(ValueError,'completed analyst'):batches.collect_links(self.root,'fixture',tasks,'intended')
        write(tasks[0]['output'],{'document':{'links':[]}})
        with patch.object(jobs,'job_root',return_value=(self.root,{})),patch.object(batches.review,'task_state',return_value={'completed':True}):
            with self.assertRaisesRegex(ValueError,'omitted'):batches.collect_links(self.root,'fixture',tasks,'intended')
    def test_residual_and_assembly_retain_both_sides_without_inventing_pairs(self):
        tasks=self.prepare();self.fill(tasks)
        with patch.object(jobs,'job_root',return_value=(self.root,{})),patch.object(batches.review,'task_state',return_value={'completed':True}),patch.object(batches,'GraphStore',return_value=self.store):
            residual=batches.residual_tasks(self.root,'fixture');self.fill(residual,'implemented');batches.assemble(self.root,'fixture')
        links=read(self.root/'proposals/reconciliation.json')['document']['links']
        self.assertEqual(15,len(links));self.assertEqual([],links[-1]['source_refs'])
