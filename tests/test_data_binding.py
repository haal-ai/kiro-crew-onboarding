"""Synthetic migration evidence: no live data, native dispatch, or provider calls."""
import asyncio
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from onboarding import data_binding, native_runs, jobs, review, recovery, agent_access
from onboarding.common import write, digest, read


class MigrationBindingTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.base=Path(self.temp.name).resolve();self.data=self.base/'retained';self.new=self.base/'new/data'
        self.config=self.base/'private.json';self.home=self.base/'crew'
        self.ids=['job_'+format(i,'016x') for i in range(1,8)]
        self.options=dict(legacy_source_app='legacy-fixture',legacy_data_root=str(self.data),legacy_job_ids=self.ids,migration_paused=False,historical_proof_file=str(self.base/'proof.json'))
        self.env=patch.dict(os.environ,KIRO_CREW_PRIVATE_CONFIG=str(self.config),KIROCREW_HOME=str(self.home));self.env.start();self.addCleanup(self.env.stop)
        settlement=self.base/'settlement.json'
        write(settlement,dict(schema=1,status='verified',source_app='legacy-fixture',old_identity_disabled=True,active_native_runs=0,queued_native_runs=0,old_app_cron_count=0))
        proof=dict(schema=1,completion_contract='kirocrew-result-whole-v1',owner_settlement=dict(source_app='legacy-fixture',old_identity_disabled=True,active_native_runs=0,record_file=str(settlement),record_sha256=digest(settlement.read_bytes())),data_root=str(self.data),source_app='legacy-fixture',jobs={})
        for index,identifier in enumerate(self.ids):
            root=self.data/'workspaces'/identifier
            job=dict(id=identifier,workspace=str(root),name='Example solution',boundary='Synthetic boundary',created_at='2025-01-01',status='partial',phase='history',progress=20,config={},sources=[],events=[])
            write(self.data/'jobs'/identifier/'job.json',job);write(root/'control/job.json',job)
            source=root/'evidence/input.json';write(source,{'immutable':'captured evidence'})
            name='need_example';output=root/'proposals'/(name+'.json')
            task=dict(name=name,inputs=[str(source)],input_hashes={str(source):digest(source.read_bytes())},output=str(output),schema={'value':''})
            taskfile=root/'control/tasks'/(name+'.json');write(taskfile,task);write(output,{'value':'retained proposal'})
            sid=format(index+20,'016x');statefile=self.home/'subagents'/sid/'state.json'
            write(statefile,dict(status='running',result_complete=True,app='legacy-fixture',agent='onboarding-analyst',task=json.dumps(task)))
            statefile.with_name('result.txt').write_text('<onboarding-proposal>'+json.dumps(dict(task_name=name,proposal={'value':'retained proposal'}))+'</onboarding-proposal>')
            receipt=root/'control/agent-runs'/(name+'.json');write(receipt,dict(spawn_id=sid,state='completed',task_sha256=digest(taskfile.read_bytes()),output_sha256=digest(output.read_bytes())))
            ingest=root/'control/result-ingest'/(name+'.json');write(ingest,dict(contract='completed-spawn-result-v1',spawn_id=sid,task_sha256=digest(json.dumps(task,sort_keys=True).encode()),result_sha256=digest(statefile.with_name('result.txt').read_bytes()),output_sha256=digest(output.read_bytes())))
            proof['jobs'][identifier]=dict(workspace=str(root),native_runs={sid:dict(state_sha256=digest(statefile.read_bytes()),result_sha256=digest(statefile.with_name('result.txt').read_bytes()),bindings={name:dict(ingest_sha256=digest(ingest.read_bytes()),task_sha256=digest(taskfile.read_bytes()),receipt_sha256=digest(receipt.read_bytes()),output_sha256=digest(output.read_bytes()))})})
        write(self.base/'proof.json',proof);self.save_config()
        self.root=self.data/'workspaces'/self.ids[0];self.task=read(self.root/'control/tasks/need_example.json')
        self.sid='0000000000000014'
    def save_config(self):write(self.config,{'onboarding':self.options})
    def snapshot(self):return {str(p.relative_to(self.data)):digest(p.read_bytes()) for p in self.data.rglob('*') if p.is_file()}
    def test_seven_jobs_readback_preserves_all_bytes_and_hashes(self):
        from onboarding.cli import dispatch
        before=self.snapshot();self.options['migration_paused']=True;self.save_config()
        self.assertEqual(data_binding.resolve_data_root(self.new),self.data)
        self.assertEqual(len(dispatch('list',{'data_dir':str(self.new)})),7)
        for identifier in self.ids:self.assertEqual(dispatch('get',{'data_dir':str(self.new),'job_id':identifier})['id'],identifier)
        self.assertEqual(before,self.snapshot())
    def test_competing_catalog_and_symlink_rejected(self):
        write(self.new/'jobs'/self.ids[0]/'job.json',{})
        with self.assertRaisesRegex(ValueError,'Competing'):data_binding.resolve_data_root(self.new)
        alias=self.base/'alias';alias.symlink_to(self.data,target_is_directory=True)
        self.options['legacy_data_root']=str(alias);self.save_config()
        with self.assertRaisesRegex(ValueError,'alias'):data_binding.resolve_data_root()
    def test_bad_job_set_and_workspace_rejected(self):
        self.options['legacy_job_ids']=[self.ids[0],self.ids[0]];self.save_config()
        with self.assertRaises(ValueError):data_binding.resolve_data_root()
        self.options['legacy_job_ids']=self.ids;self.save_config()
        catalog=self.data/'jobs'/self.ids[0]/'job.json';value=read(catalog);value['workspace']=str(self.base/'other');write(catalog,value)
        with self.assertRaisesRegex(ValueError,'workspace'):data_binding.resolve_data_root()
    def test_completed_historical_receipt_validates_without_new_ownership(self):
        before=self.snapshot();state=review.task_state(self.data,self.ids[0],self.task['output'])
        self.assertTrue(state['completed']);self.assertEqual(state['spawn_id'],self.sid)
        self.assertEqual(recovery.find_run(self.data,self.ids[0],self.task),{'spawn_id':None})
        self.assertEqual(before,self.snapshot())
    def test_changed_state_or_proof_fails_closed(self):
        statefile=self.home/'subagents'/self.sid/'state.json';state=read(statefile);state['app']='unapproved-owner';write(statefile,state)
        with self.assertRaisesRegex(ValueError,'proof'):review.task_state(self.data,self.ids[0],self.task['output'])
    def test_settlement_and_ingest_tampering_fail_closed(self):
        settlement=self.base/'settlement.json';value=read(settlement);value['active_native_runs']=1;write(settlement,value)
        with self.assertRaisesRegex(ValueError,'proof'):review.task_state(self.data,self.ids[0],self.task['output'])
    def test_different_configured_legacy_owner_cannot_adopt_proof(self):
        self.options['legacy_source_app']='foreign-fixture';self.save_config()
        with self.assertRaisesRegex(ValueError,'proof'):review.task_state(self.data,self.ids[0],self.task['output'])
    def test_excluded_historical_binding_can_only_use_fresh_execution(self):
        proof=self.base/'proof.json';value=read(proof);value['jobs'][self.ids[0]]['native_runs']={};write(proof,value)
        before=self.snapshot();state=review.task_state(self.data,self.ids[0],self.task['output'])
        self.assertEqual(state,dict(ready=False,completed=False,historical_unverified=True));self.assertEqual(before,self.snapshot())
        with native_runs.fresh_execution(self.data,self.ids[0],self.task) as handoff:
            self.assertFalse(Path(self.task['output']).exists());handoff.dispatching();handoff.accepted('f'*16);handoff.bound()
    def test_input_hash_refusal_is_preserved(self):
        Path(self.task['inputs'][0]).write_text('changed')
        with self.assertRaisesRegex(ValueError,'input changed'):review.task_state(self.data,self.ids[0],self.task['output'])
    def make_incomplete(self):
        path=self.root/'control/agent-runs/need_example.json';value=read(path);value['state']='running';write(path,value)
    def test_new_receipt_is_separate_and_old_bytes_stay_unchanged(self):
        old=self.root/'control/agent-runs/need_example.json';before=old.read_bytes()
        review.record_run(self.data,self.ids[0],self.task['name'],'f'*16,'running')
        self.assertEqual(old.read_bytes(),before)
        self.assertEqual(read(native_runs.receipt(self.root,self.task['name']))['spawn_id'],'f'*16)
        self.assertEqual(len(native_runs.receipts(self.root)),1)
    def test_incomplete_old_run_is_never_continued(self):
        self.make_incomplete()
        self.assertNotIn('spawn_id',review.task_state(self.data,self.ids[0],self.task['output']))
        self.assertEqual(recovery.find_run(self.data,self.ids[0],self.task),{'spawn_id':None})
    def test_fresh_dispatch_failure_rolls_back_original_proposal(self):
        self.make_incomplete();before=self.snapshot()
        with self.assertRaisesRegex(RuntimeError,'dispatch failed'):
            with native_runs.fresh_execution(self.data,self.ids[0],self.task):
                self.assertFalse(Path(self.task['output']).exists());raise RuntimeError('dispatch failed')
        for path,signature in before.items():self.assertEqual(digest((self.data/path).read_bytes()),signature)
        self.assertTrue(list((self.root/'control/native-migration-history').rglob('proposal.json')))
    def test_fresh_dispatch_preserves_old_receipt_and_archives_old_output(self):
        self.make_incomplete();old=self.root/'control/agent-runs/need_example.json';before=old.read_bytes();proposal=Path(self.task['output']).read_bytes()
        with native_runs.fresh_execution(self.data,self.ids[0],self.task) as handoff:
            self.assertFalse(Path(self.task['output']).exists());handoff.dispatching();handoff.accepted('f'*16);handoff.bound()
        self.assertEqual(old.read_bytes(),before)
        self.assertEqual(next((self.root/'control/native-migration-history').rglob('proposal.json')).read_bytes(),proposal)
    def test_unknown_dispatch_blocks_retry_without_restoring_old_output(self):
        self.make_incomplete()
        with self.assertRaises(TimeoutError):
            with native_runs.fresh_execution(self.data,self.ids[0],self.task) as handoff:
                handoff.dispatching();raise TimeoutError('unknown acceptance')
        self.assertFalse(Path(self.task['output']).exists())
        with self.assertRaisesRegex(ValueError,'unknown'):native_runs.recover_dispatch(self.data,self.ids[0],self.task)
        with self.assertRaisesRegex(ValueError,'Prior native dispatch'):
            with native_runs.fresh_execution(self.data,self.ids[0],self.task):pass
    def test_accepted_run_binding_failure_recovers_exact_new_identity(self):
        self.make_incomplete();sid='f'*16
        write(self.home/'subagents'/sid/'state.json',dict(app='onboarding',agent='onboarding-analyst',task=json.dumps(self.task)))
        with self.assertRaisesRegex(OSError,'binding failed'):
            with native_runs.fresh_execution(self.data,self.ids[0],self.task) as handoff:
                handoff.dispatching();handoff.accepted(sid);raise OSError('binding failed')
        self.assertFalse(Path(self.task['output']).exists())
        self.assertEqual(native_runs.recover_dispatch(self.data,self.ids[0],self.task),sid)
        state=self.home/'subagents'/sid/'state.json';value=read(state);value['app']='legacy-fixture';write(state,value)
        with self.assertRaisesRegex(ValueError,'not this app'):native_runs.recover_dispatch(self.data,self.ids[0],self.task)
    def test_runtime_unknown_dispatch_never_retries_a_new_spawn(self):
        from backend import runtime
        from types import SimpleNamespace
        from unittest.mock import AsyncMock
        self.make_incomplete()
        spawn=SimpleNamespace(run=AsyncMock(side_effect=TimeoutError('acceptance unknown')))
        ctx=SimpleNamespace(data_dir=self.new,spawn=spawn)
        async def call(_ctx,operation,args=None,**kwargs):
            if operation=='task_state':return review.task_state(self.data,self.ids[0],self.task['output'])
            if operation=='v2_find_run':return {'spawn_id':None}
            raise AssertionError('Unexpected operation '+operation)
        with patch.object(runtime,'call',side_effect=call):
            with self.assertRaisesRegex(RuntimeError,'acceptance unknown'):asyncio.run(runtime.analyze(ctx,self.ids[0],[self.task],track_job=False))
            with self.assertRaisesRegex(RuntimeError,'owner review'):asyncio.run(runtime.analyze(ctx,self.ids[0],[self.task],track_job=False))
        self.assertEqual(spawn.run.await_count,1)
    def test_real_posix_directory_fsync_and_atomic_creation(self):
        destination=self.base/'new-journal-tree'/'nested'/'receipt.json'
        native_runs._atomic_write(destination,b'{"phase":"prepared"}')
        self.assertEqual(destination.read_bytes(),b'{"phase":"prepared"}')
        native_runs._sync_directory(destination.parent)
    def test_directory_commit_failure_before_dispatch_never_launches(self):
        from backend import runtime
        from types import SimpleNamespace
        from unittest.mock import AsyncMock
        self.make_incomplete();spawn=SimpleNamespace(run=AsyncMock(return_value='f'*16));ctx=SimpleNamespace(data_dir=self.new,spawn=spawn)
        actual_sync=native_runs._sync_directory
        def fail_dispatch_commit(path):
            journal=native_runs.dispatch_path(self.root,self.task)
            if path==journal.parent and journal.exists() and read(journal).get('phase')=='dispatching':raise OSError('directory commit failed')
            return actual_sync(path)
        async def call(_ctx,operation,args=None,**kwargs):
            if operation=='task_state':return review.task_state(self.data,self.ids[0],self.task['output'])
            if operation=='v2_find_run':return {'spawn_id':None}
            raise AssertionError('Unexpected operation '+operation)
        with patch.object(runtime,'call',side_effect=call),patch.object(native_runs,'_sync_directory',side_effect=fail_dispatch_commit):
            with self.assertRaisesRegex(RuntimeError,'directory commit failed'):asyncio.run(runtime.analyze(ctx,self.ids[0],[self.task],track_job=False))
        spawn.run.assert_not_awaited()
        with self.assertRaisesRegex(ValueError,'owner review'):native_runs.recover_dispatch(self.data,self.ids[0],self.task)
    def test_accepted_directory_commit_failure_cannot_duplicate_dispatch(self):
        from backend import runtime
        from types import SimpleNamespace
        from unittest.mock import AsyncMock
        self.make_incomplete();sid='f'*16
        spawn=SimpleNamespace(run=AsyncMock(return_value=sid));ctx=SimpleNamespace(data_dir=self.new,spawn=spawn)
        actual_sync=native_runs._sync_directory
        def lose_accepted_rename(path):
            journal=native_runs.dispatch_path(self.root,self.task)
            if path==journal.parent and journal.exists() and read(journal).get('phase')=='accepted':
                # Model the power-loss outcome where the prior durable intent survives.
                value=read(journal);value['phase']='dispatching';value.pop('spawn_id',None);journal.write_text(json.dumps(value))
                raise OSError('accepted directory commit failed')
            return actual_sync(path)
        async def call(_ctx,operation,args=None,**kwargs):
            if operation=='task_state':return review.task_state(self.data,self.ids[0],self.task['output'])
            if operation=='v2_find_run':return {'spawn_id':None}
            raise AssertionError('Unexpected operation '+operation)
        with patch.object(runtime,'call',side_effect=call):
            with patch.object(native_runs,'_sync_directory',side_effect=lose_accepted_rename):
                with self.assertRaisesRegex(RuntimeError,'accepted directory commit failed'):asyncio.run(runtime.analyze(ctx,self.ids[0],[self.task],track_job=False))
            with self.assertRaisesRegex(RuntimeError,'owner review'):asyncio.run(runtime.analyze(ctx,self.ids[0],[self.task],track_job=False))
        self.assertEqual(spawn.run.await_count,1)
        self.assertFalse(Path(self.task['output']).exists())
    def test_directory_sync_failure_is_never_silently_ignored(self):
        destination=self.base/'existing-dir'/'journal.json';destination.parent.mkdir()
        with patch.object(native_runs,'_sync_directory',side_effect=OSError('unsupported directory fsync')):
            with self.assertRaisesRegex(OSError,'unsupported'):native_runs._atomic_write(destination,b'{}')
    def current_revision_fixture(self):
        task=jobs.task(self.root,'need_example','First revision',[self.task['inputs'][0]],'need_example.json',{'value':''})
        output=Path(task['output']);write(output,{'value':'new owned proposal'})
        sid='f'*16;state=self.home/'subagents'/sid/'state.json'
        write(state,dict(status='running',result_complete=True,app='onboarding',agent='onboarding-analyst',task=json.dumps(task)))
        state.with_name('result.txt').write_text('synthetic exact new native result')
        write(self.root/'control/result-ingest/need_example.json',dict(contract='completed-spawn-result-v1',spawn_id=sid,task_sha256=digest(json.dumps(task,sort_keys=True).encode()),result_sha256=digest(state.with_name('result.txt').read_bytes()),output_sha256=digest(output.read_bytes())))
        review.record_run(self.data,self.ids[0],task['name'],sid,'completed')
        journal=native_runs.dispatch_path(self.root,task)
        native_runs._atomic_write(journal,json.dumps(dict(phase='bound',spawn_id=sid,task_sha256=digest((self.root/'control/tasks/need_example.json').read_bytes()))).encode())
        return task,journal
    def test_completed_task_revision_retires_only_its_verified_bound_journal(self):
        old_task,journal=self.current_revision_fixture();original_journal=journal.read_bytes();original_receipt=(self.root/'control/agent-runs/need_example.json').read_bytes()
        revised=jobs.task(self.root,'need_example','Second revision',[self.task['inputs'][0]],'need_example.json',{'value':''})
        self.assertNotEqual(revised,old_task);self.assertFalse(journal.exists())
        archive=self.root/'control/native-dispatch-history'/(digest(original_journal)+'.json')
        self.assertEqual(archive.read_bytes(),original_journal)
        self.assertIsNone(native_runs.recover_dispatch(self.data,self.ids[0],revised))
        self.assertEqual((self.root/'control/agent-runs/need_example.json').read_bytes(),original_receipt)
    def test_unknown_or_accepted_dispatch_rejects_revision_without_data_changes(self):
        task,journal=self.current_revision_fixture()
        for phase in ('dispatching','accepted'):
            value=read(journal);value['phase']=phase;write(journal,value);before=self.snapshot()
            with self.assertRaisesRegex(ValueError,'Unsettled'):jobs.task(self.root,'need_example','Second revision',[self.task['inputs'][0]],'need_example.json',{'value':''})
            self.assertEqual(self.snapshot(),before)
    def test_bound_but_incomplete_receipt_cannot_be_retired_for_revision(self):
        task,journal=self.current_revision_fixture();path=native_runs.receipt(self.root,task['name'],write=True);value=read(path);value['state']='running';write(path,value)
        before={p:digest(p.read_bytes()) for p in (journal,self.root/'control/tasks/need_example.json',Path(task['output']))}
        with self.assertRaisesRegex(ValueError,'verified completed'):jobs.task(self.root,'need_example','Second revision',[self.task['inputs'][0]],'need_example.json',{'value':''})
        self.assertTrue(all(digest(p.read_bytes())==sha for p,sha in before.items()))
    def test_host_namespace_import_needs_no_global_app_path(self):
        import subprocess
        import sys
        code = """import asyncio, sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from kiro_crew.apps import module_loader
root=Path(sys.argv[1]);original=list(sys.path)
with patch.object(module_loader,'app_execution_denied',return_value=None),patch.object(module_loader,'_warn_third_party_execution'),patch.object(module_loader,'sel',return_value=SimpleNamespace(log_api_access=lambda **kwargs:None)):
    register=module_loader.load_app_module('workflow-fixture',root,'backend.routes:register_routes')
runtime=sys.modules[register.__module__].runtime
assert runtime.native_runs.__name__.endswith('.onboarding.native_runs')
assert 'onboarding' not in sys.modules
assert sys.path==original
async def check():
    def forbidden(*args,**kwargs):raise AssertionError('native work or recovery was attempted')
    runtime.call=forbidden
    context=SimpleNamespace(data_dir=root/'data',spawn=SimpleNamespace(run=forbidden),cron=SimpleNamespace(add_job_async=forbidden))
    routes=register(context)
    await runtime.RECOVERY_TASK
    assert routes
asyncio.run(check())
print('isolated actual host route loader passed')
"""
        result=subprocess.run([sys.executable,'-I','-B','-c',code,str(Path(__file__).resolve().parents[1])],text=True,capture_output=True,timeout=20)
        self.assertEqual(result.returncode,0,result.stderr);self.assertIn('passed',result.stdout)
    def test_pause_blocks_work_and_startup_recovery(self):
        from backend import runtime
        from onboarding.cli import dispatch
        self.options['migration_paused']=True;self.save_config();before=self.snapshot()
        with self.assertRaisesRegex(ValueError,'paused'):dispatch('create',{'data_dir':str(self.new)})
        with patch.object(runtime,'call',side_effect=AssertionError('work must not start')):
            asyncio.run(runtime.recover_v2(object()))
        self.assertEqual(before,self.snapshot())
    def test_adopted_workflows_never_auto_restart_after_unpause(self):
        from backend import runtime
        with patch.object(runtime,'call',side_effect=AssertionError('automatic work')):asyncio.run(runtime.recover_v2(object()))
    def test_old_solution_credential_not_accepted_or_copied(self):
        old=self.root/'control/agent-access.token';old.write_text('synthetic-old-token')
        self.assertFalse(agent_access.authorize(self.data,self.ids[0],'synthetic-old-token'))
        self.assertFalse(agent_access.credential_path(self.root).exists());self.assertEqual(old.read_text(),'synthetic-old-token')
    def test_native_current_owner_checks_stay_strict_without_alias(self):
        state=self.home/'subagents'/self.sid/'state.json'
        with patch.object(data_binding,'settings',return_value={}):
            with self.assertRaisesRegex(ValueError,'different app'):native_runs.validate_owner(self.root,self.task,self.sid,state)
    def test_missing_output_is_incomplete_not_historical_acceptance(self):
        Path(self.task['output']).unlink()
        state=review.task_state(self.data,self.ids[0],self.task['output'])
        self.assertFalse(state['completed']);self.assertNotIn('spawn_id',state)

if __name__=='__main__':unittest.main()
