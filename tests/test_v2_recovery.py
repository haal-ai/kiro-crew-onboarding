import asyncio
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from onboarding import jobs
from onboarding.common import read,write,digest
from onboarding.recovery import find_run,pending
from onboarding.v2_tasks import task


class Recovery(unittest.TestCase):
    def test_native_orphan_reuses_exact_app_identity_without_inventing_completion(self):
        with tempfile.TemporaryDirectory() as temp:
            data=Path(temp)/'data';job=jobs.create(data,dict(name='test',boundary='test code',sources=[dict(type='git',location='https://github.com/example/test')]))
            root=Path(job['workspace']);packet=root/'control/input.json';write(packet,{'facts':[]})
            assigned=task(root,'need_example','read packet',[packet],{'findings':[]});home=Path(temp)/'crew';sid='a'*16
            write(home/'subagents'/sid/'state.json',dict(app='onboarding',agent='onboarding-analyst',started=10,task=json.dumps(assigned),result_complete=False))
            with patch.dict(os.environ,{'KIROCREW_HOME':str(home)}):result=find_run(data,job['id'],assigned)
            self.assertEqual(result['spawn_id'],sid);self.assertTrue(result['recovered_native_identity'])
            receipt=read(root/'control/agent-runs/need_example.json');self.assertEqual(receipt['state'],'running');self.assertNotIn('output_sha256',receipt)
            self.assertFalse(Path(assigned['output']).exists())

    def test_foreign_app_and_task_revision_are_not_adopted(self):
        with tempfile.TemporaryDirectory() as temp:
            data=Path(temp)/'data';job=jobs.create(data,dict(name='test',boundary='test code',sources=[dict(type='git',location='https://github.com/example/test')]))
            root=Path(job['workspace']);packet=root/'control/input.json';write(packet,{});assigned=task(root,'need_example','read packet',[packet],{'findings':[]});home=Path(temp)/'crew'
            write(home/'subagents'/('a'*16)/'state.json',dict(app='other-app',agent='onboarding-analyst',task=json.dumps(assigned)))
            with patch.dict(os.environ,{'KIROCREW_HOME':str(home)}):self.assertIsNone(find_run(data,job['id'],assigned)['spawn_id'])
            changed=dict(assigned,instructions='changed')
            with self.assertRaisesRegex(ValueError,'exact saved task'):find_run(data,job['id'],changed)

    def test_recovery_resumes_running_intent_but_never_blocked_or_completed_work(self):
        with tempfile.TemporaryDirectory() as temp:
            data=Path(temp);job=jobs.create(data,dict(name='test',boundary='test code',sources=[dict(type='git',location='https://github.com/example/test')]))
            root=Path(job['workspace']);write(root/'control/v2-practices-status.json',{'phase':'extracting'});write(root/'control/v2-architecture-status.json',{'phase':'blocked'});write(root/'control/v2-need-status.json',{'phase':'completed'})
            records=pending(data);self.assertEqual(records[0]['code'],['practices']);self.assertIsNone(records[0]['need']);self.assertFalse(records[0]['history'])


if __name__=='__main__':unittest.main()
