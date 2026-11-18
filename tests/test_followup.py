"""Targeted mechanical regressions, never semantic acceptance substitutes."""
import unittest
from pathlib import Path
import test_invariants as fixture
from onboarding import jobs,model,review
from onboarding.common import write,digest
from onboarding.ms_connection import allowed


class FollowupTests(unittest.TestCase):
    setUp=fixture.Invariants.setUp

    def test_staging_same_inputs_keeps_review_snapshot(self):
        first=model.build(self.root,[self.proposal],self.claims,{})
        signature=digest(first.path.read_bytes())
        second=model.build(self.root,[self.proposal],self.claims,{})
        self.assertEqual(signature,digest(second.path.read_bytes()))

    def test_absent_background_review_never_accepts(self):
        data=self.root/'jobs'
        job=jobs.create(data,{'name':'Review regression','boundary':'Synthetic negative test only','sources':[{'type':'local','location':str(Path(__file__).resolve())}]})
        root=Path(job['workspace'])
        write(root/'evidence/capture.json',{'records':[],'baselines':{}})
        write(root/'evidence/claims.json',{'claims':[self.claim]})
        write(root/'control/primary-proposals.json',[self.proposal])
        write(root/'outputs/practices.json',{'established':[]})
        tasks=review.review_tasks(data,job['id'])
        self.assertEqual(1,len(tasks))
        with self.assertRaisesRegex(ValueError,'completed background-agent'):
            review.verify_review(data,job['id'])
        # A file alone cannot stand in for a completed agent run.
        write(tasks[0]['output'],{'snapshot_sha256':'invented','reviews':[]})
        state=review.task_state(data,job['id'],tasks[0]['output'])
        self.assertTrue(state['ready']);self.assertFalse(state['completed'])
        with self.assertRaisesRegex(ValueError,'completed background-agent'):
            review.verify_review(data,job['id'])

    def test_repair_cannot_touch_unflagged_claim(self):
        import copy
        from onboarding.repair import unchanged_scope
        original={'claims':[{'id':'flagged','statement':'old'},{'id':'unflagged','statement':'keep'}]}
        replacement=copy.deepcopy(original);replacement['claims'][0]['statement']='corrected'
        flags=[{'kind':'claim','id':'flagged'}]
        self.assertEqual(unchanged_scope(original,flags),unchanged_scope(replacement,flags))
        replacement['claims'][1]['statement']='unrelated change'
        self.assertNotEqual(unchanged_scope(original,flags),unchanged_scope(replacement,flags))

    def test_stale_job_copy_does_not_drop_other_worker_events(self):
        import copy
        data=self.root/'event-jobs'
        job=jobs.create(data,{'name':'Event regression','boundary':'Mechanical test only','sources':[{'type':'local','location':str(Path(__file__).resolve())}]})
        stale=copy.deepcopy(job)
        jobs.event(data,job,'analysis','first worker',40)
        jobs.event(data,stale,'analysis','second worker',40)
        self.assertEqual(['first worker','second worker'],[e['message'] for e in jobs.job_root(data,job['id'])[1]['events']])

    def test_task_receipt_inputs_change_when_evidence_changes(self):
        source=self.root/'input.json';write(source,{'version':1})
        first=jobs.task(self.root,'fixture','Mechanical regression',[str(source)],'fixture.json',{})
        write(source,{'version':2})
        second=jobs.task(self.root,'fixture','Mechanical regression',[str(source)],'fixture.json',{})
        self.assertNotEqual(first['input_hashes'],second['input_hashes'])

    def test_html_signin_gap_is_not_retrieval(self):
        from unittest.mock import patch
        from onboarding.adapters import Adapter,Gate
        adapter=Adapter({'id':'html','type':'html','location':'https://example.test/private'},self.root)
        with patch('onboarding.adapters.get',side_effect=Gate('auth-gated','Sign in')),patch('onboarding.confluence_access.read_cdp_cookies',return_value={}):
            self.assertEqual('auth-gated',adapter.audit()['access_state'])

    def test_microsoft_read_scope_rejects_foreign_and_write_routes(self):
        for url in ('http://graph.microsoft.com/v1.0/me/joinedTeams',
                    'https://graph.microsoft.com.evil.test/v1.0/me/joinedTeams',
                    'https://graph.microsoft.com/v1.0/$batch',
                    'https://graph.microsoft.com/v1.0/me/sendMail'):
            self.assertFalse(allowed(url))
        self.assertTrue(allowed('https://graph.microsoft.com/v1.0/teams/t/channels/c/messages'))
        self.assertTrue(allowed('https://graph.microsoft.com/v1.0/drives/d/items/i/content'))


if __name__=='__main__': unittest.main()
