import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch, AsyncMock
from backend import runtime
from onboarding.common import write


class BoundedConvergenceTests(unittest.IsolatedAsyncioTestCase):
    async def test_completed_diagnosis_queue_does_not_restart_extraction_or_repair(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);write(root/'control/convergence-queue.json',{'tasks':[],'collected':[]})
            job={'workspace':str(root),'status':'blocked','progress':80}
            async def call(ctx,op,args):
                if op=='get':return job
                if op=='convergence_pending':return []
                return {}
            with patch.object(runtime,'call',side_effect=call) as mocked,patch.object(runtime,'analyze',new=AsyncMock()) as analyze:
                await runtime.pipeline(SimpleNamespace(),'fixture')
            ops=[c.args[1] for c in mocked.call_args_list]
            self.assertEqual(['get','convergence_pending','convergence_collect','event'],ops)
            self.assertNotIn('capture_job',ops);self.assertNotIn('repair_tasks',ops)
            analyze.assert_not_awaited()

    async def test_failed_diagnosis_stays_blocked_without_falling_through(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);write(root/'control/convergence-queue.json',{})
            async def call(ctx,op,args):
                if op=='get':return dict(workspace=str(root),status='blocked',progress=80)
                if op=='convergence_pending':raise ValueError('Stale pinned input')
                return {}
            with patch.object(runtime,'call',side_effect=call) as mocked:
                await runtime.pipeline(SimpleNamespace(),'fixture')
            self.assertEqual(['get','convergence_pending','event'],[c.args[1] for c in mocked.call_args_list])
            self.assertEqual('blocked',mocked.call_args_list[-1].args[2]['status'])

    async def test_targeted_queue_drains_in_bounded_batches_without_broad_fallback(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);write(root/'control/convergence-queue.json',{})
            batches=[[{'name':'first'}],[{'name':'second'}],[]]
            async def call(ctx,op,args):
                if op=='get':return dict(workspace=str(root),status='blocked',progress=80)
                if op=='convergence_pending':return batches.pop(0)
                return {}
            with patch.object(runtime,'call',side_effect=call) as mocked,patch.object(runtime,'analyze',new=AsyncMock()) as analyze:
                await runtime.pipeline(SimpleNamespace(),'fixture')
            self.assertEqual(2,analyze.await_count)
            self.assertNotIn('capture_job',[c.args[1] for c in mocked.call_args_list])
            self.assertEqual(2,sum(c.args[1]=='convergence_collect' and c.args[2].get('partial') is True for c in mocked.call_args_list))

    async def test_active_reviewed_overlay_runs_targeted_pipeline_without_new_repairs(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);write(root/'control/reviewed-primary-active.json',{'stage_id':'authenticated-by-primary'})
            write(root/'control/convergence-queue.json',{'tasks':[],'collected':[]})
            async def call(ctx,op,args):
                if op=='get':return dict(workspace=str(root),status='blocked',progress=80)
                if op in ('primary','reconciliation_residual','resolution_tasks','review_tasks'):return []
                return {}
            with patch.object(runtime,'call',side_effect=call) as mocked,patch.object(runtime,'analyze',new=AsyncMock()):
                await runtime.pipeline(SimpleNamespace(),'fixture')
            ops=[c.args[1] for c in mocked.call_args_list]
            self.assertIn('finalize',ops)
            for forbidden in ('capture_job','extraction_tasks','repair_tasks','convergence_collect'):
                self.assertNotIn(forbidden,ops)

    async def test_active_reviewed_failure_stops_without_repair_budget_reset(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);write(root/'control/reviewed-primary-active.json',{})
            async def call(ctx,op,args):
                if op=='get':return dict(workspace=str(root),status='blocked',progress=80)
                if op=='primary':raise ValueError('Exact reviewed receipt changed')
                return {}
            with patch.object(runtime,'call',side_effect=call) as mocked:
                await runtime.pipeline(SimpleNamespace(),'fixture')
            self.assertEqual(['get','convergence_pending','reviewed_resume_check','primary','event'],[c.args[1] for c in mocked.call_args_list])
            self.assertEqual('blocked',mocked.call_args_list[-1].args[2]['status'])

    async def test_active_overlay_drains_new_corrections_without_restarting_primary(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);write(root/'control/reviewed-primary-active.json',{})
            pending=[[{'name':'fresh_correction'}],[]]
            async def call(ctx,op,args):
                if op=='get':return dict(workspace=str(root),status='blocked',progress=80)
                if op=='convergence_pending':return pending.pop(0)
                return {}
            with patch.object(runtime,'call',side_effect=call) as mocked,patch.object(runtime,'analyze',new=AsyncMock()) as analyze:
                await runtime.pipeline(SimpleNamespace(),'fixture')
            self.assertNotIn('primary',[c.args[1] for c in mocked.call_args_list]);analyze.assert_awaited_once()
            self.assertEqual('blocked',mocked.call_args_list[-1].args[2]['status'])

    async def test_targeted_review_publishes_running_before_dispatch(self):
        calls=[]
        async def call(ctx,op,args):
            calls.append((op,args))
            if op=='task_state':return {'completed':True}
            return {}
        with patch.object(runtime,'call',side_effect=call):
            await runtime.analyze(SimpleNamespace(),'fixture',[{'output':'retained'}],track_job=False,publish_job_status=True)
        self.assertEqual('event',calls[0][0])
        self.assertEqual('running',calls[0][1]['status'])
        self.assertEqual('convergence',calls[0][1]['phase'])
