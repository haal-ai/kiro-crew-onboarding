import asyncio
import unittest
import tempfile
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from backend import runtime


class CompletionTests(unittest.IsolatedAsyncioTestCase):
    def test_resume_uses_original_execution_start(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'subagents'/('a'*16)/'state.json';path.parent.mkdir(parents=True)
            path.write_text(json.dumps({'status':'running','started':100}))
            with patch.dict(runtime.os.environ,{'KIROCREW_HOME':tmp}), patch.object(runtime,'time',SimpleNamespace(time=lambda:1000)):
                self.assertEqual(300,runtime.execution_remaining('a'*16))
                path.write_text(json.dumps({'status':'queued','started':100}))
                self.assertIsNone(runtime.execution_remaining('a'*16))

    async def test_resume_collects_completed_result_after_deadline(self):
        async def call(ctx,op,args):
            if op=='task_state': return {'completed':False,'ready':True,'spawn_id':'a'*16}
            return {}
        ctx=SimpleNamespace(spawn=SimpleNamespace(is_done=lambda sid:True))
        with patch.object(runtime,'call',side_effect=call) as mocked, patch.object(runtime,'execution_remaining',return_value=0):
            await runtime.analyze(ctx,'job_fixture',[{'name':'reconciliation','output':'reconciliation.json'}])
        self.assertTrue(any(c.args[1]=='record_run' and c.args[2]['state']=='completed' for c in mocked.call_args_list))

    async def test_capacity_queue_does_not_spend_execution_timeout(self):
        elapsed=[0];checks=[False,True]
        async def call(ctx,op,args):
            if op=='task_state': return {'completed':False,'ready':True,'spawn_id':'a'*16}
            return {}
        async def sleep(seconds): elapsed[0]+=601
        ctx=SimpleNamespace(spawn=SimpleNamespace(is_done=lambda sid:checks.pop(0)))
        with patch.object(runtime,'call',side_effect=call), patch.object(runtime,'time',SimpleNamespace(monotonic=lambda:elapsed[0])), patch.object(runtime.Path,'is_file',return_value=False), patch.object(runtime.asyncio,'sleep',side_effect=sleep):
            await runtime.analyze(ctx,'job_fixture',[{'name':'repo_1','output':'repo_1.json'}])
        self.assertEqual(601,elapsed[0])

    async def test_collects_result_after_completion_flag_changes(self):
        reads = 0
        async def call(ctx, op, args):
            nonlocal reads
            if op == 'task_state':
                reads += 1
                return {'completed': False, 'ready': reads >= 3, 'spawn_id': 'a'*16}
            return {}
        ctx = SimpleNamespace(spawn=SimpleNamespace(is_done=lambda sid: True))
        with patch.object(runtime, 'call', side_effect=call) as mocked:
            await runtime.analyze(ctx, 'job_fixture', [{'name': 'repo_1', 'output': 'repo_1.json'}])
        self.assertGreaterEqual(reads, 3)
        self.assertTrue(any(c.args[1] == 'record_run' for c in mocked.call_args_list))

    async def test_batch_waits_for_siblings_before_reporting_failure(self):
        sibling_finished = asyncio.Event()
        async def call(ctx, op, args):
            if op == 'task_state':
                if args['output'] == 'bad':
                    raise RuntimeError('bad proposal')
                await asyncio.sleep(.02)
                sibling_finished.set()
                return {'completed': True}
            return {}
        with patch.object(runtime, 'call', side_effect=call):
            with self.assertRaisesRegex(RuntimeError, 'bad proposal'):
                await runtime.analyze(SimpleNamespace(), 'job_fixture', [
                    {'name': 'bad', 'output': 'bad'}, {'name': 'good', 'output': 'good'}])
        self.assertTrue(sibling_finished.is_set())

    async def test_tool_probe_preserves_completed_job_status(self):
        async def call(ctx,op,args):
            if op=='task_state': return {'completed':False,'ready':True,'spawn_id':'a'*16}
            return {}
        ctx=SimpleNamespace(spawn=SimpleNamespace(is_done=lambda sid:True))
        with patch.object(runtime,'call',side_effect=call) as mocked:
            await runtime.analyze(ctx,'job_fixture',[{'name':'probe','output':'probe.json'}],track_job=False)
        self.assertFalse(any(c.args[1]=='event' for c in mocked.call_args_list))


class RecoveryRaceTests(unittest.IsolatedAsyncioTestCase):
    async def test_finished_failure_is_not_reclassified_from_a_stale_running_snapshot(self):
        from unittest.mock import AsyncMock,patch
        from backend import runtime
        current={'id':'race','status':'blocked','phase':'blocked'}
        with patch.object(runtime,'ACTIVE',{}),patch.object(runtime,'call',new=AsyncMock(return_value=current)) as call:
            result=await runtime.recover(object(),{'id':'race','status':'running'})
        self.assertEqual(current,result)
        call.assert_awaited_once_with(unittest.mock.ANY,'get',{'job_id':'race'})
