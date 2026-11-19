"""Gateway orchestration: I/O and heavy imports stay in the app-local process."""
import asyncio
import json
import os
from pathlib import Path
import subprocess
import sys
import shlex
import time
if __package__ == 'backend':
    from onboarding import native_runs
    from onboarding.data_binding import resolve_data_root, paused, adopted_root, require_unpaused
else:
    # The host loads each app in its own namespace without changing sys.path.
    from ..onboarding import native_runs
    from ..onboarding.data_binding import resolve_data_root, paused, adopted_root, require_unpaused

ROOT=Path(__file__).resolve().parents[1]
ACTIVE={}
PRACTICE_ACTIVE={}
NEED_ACTIVE={}
AGENT_NEED_ACTIVE={}
CODE_ACTIVE={}
UPDATE_ACTIVE={}
HISTORY_LOCK=asyncio.Lock()
CODE_SEMAPHORE=asyncio.Semaphore(2)
START_LOCK=asyncio.Lock()
ANALYST_EXECUTION_SECONDS=1200
ANALYST_QUEUE_SECONDS=1800


def execution_remaining(sid):
    home=Path(os.environ.get('KIROCREW_HOME',str(Path.home()/'.kiro/crew')))
    path=home/'subagents'/str(sid)/'state.json'
    if not path.is_file(): return None
    try:
        state=json.loads(path.read_text())
        if state.get('status')=='queued' or not isinstance(state.get('started'),(int,float)): return None
        return max(0,ANALYST_EXECUTION_SECONDS-(time.time()-state['started']))
    except (OSError,ValueError): return None


class RuntimeSetupError(RuntimeError):
    pass


def prepare_runtime():
    # Local native installation skips registry setup hooks and strips .venv.
    # Recheck the destination on every call; the script is fingerprinted/locked.
    proc = subprocess.run([sys.executable, str(ROOT/'scripts/setup_runtime.py')],
                          text=True, capture_output=True, cwd=ROOT, timeout=570)
    if proc.returncode:
        raise RuntimeSetupError('App dependencies are not ready. Check Python 3.11+, npm and network access. '
                                'Retry setup: bash ' + shlex.quote(str(ROOT/'scripts/install.sh')))


def call_sync(data,op,args=None,timeout=900):
    data=resolve_data_root(data)
    if paused() and op not in ('list','get','artifact'):
        require_unpaused()
    try:
        prepare_runtime()
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise RuntimeSetupError('App dependency setup could not finish (' + type(exc).__name__ +
                                '). Retry: bash ' + shlex.quote(str(ROOT/'scripts/install.sh'))) from None
    env=dict(os.environ,PYTHONPATH=str(ROOT),PYTHONDONTWRITEBYTECODE='1')
    proc=subprocess.run([str(ROOT/'.venv/bin/python'),'-m','onboarding.cli',op],input=json.dumps(dict(args or {},data_dir=str(data))),text=True,capture_output=True,cwd=ROOT,env=env,timeout=timeout)
    try: result=json.loads(proc.stdout)
    except ValueError: raise RuntimeError('App-local worker failed; prepare dependencies with app setup')
    if not result['ok']: raise RuntimeError(result.get('error','App-local worker failed'))
    return result['result']

async def call(ctx,op,args=None,timeout=900):
    return await asyncio.to_thread(call_sync,ctx.data_dir,op,args,timeout)


async def snapshot_target(ctx,job_id):
    def has_pointer():
        import re
        if not re.fullmatch('job_[a-f0-9]{16}',job_id):return False
        if not getattr(ctx,'data_dir',None):return False
        path=resolve_data_root(ctx.data_dir)/'jobs'/job_id/'job.json'
        if not path.is_file():return False
        return (Path(json.loads(path.read_text())['workspace'])/'control/knowledge-current.json').is_file()
    return await call(ctx,'update_target',{'job_id':job_id}) if await asyncio.to_thread(has_pointer) else job_id

async def analyze(ctx,job_id,tasks,track_job=True,publish_job_status=False):
    if tasks and publish_job_status:
        await call(ctx,'event',{'job_id':job_id,'phase':'convergence','message':'Running '+str(len(tasks))+' bounded correction/review task(s); saved results and repair history retained.','progress':40,'status':'running'})
    async def one(task):
        state=await call(ctx,'task_state',{'job_id':job_id,'output':task['output']})
        if state['completed']: return
        if task.get('completion_batches'):
            await analyze(ctx,job_id,task['completion_batches'],track_job=track_job)
            await call(ctx,'assemble_scope_completion',{'job_id':job_id,'name':task['name']})
            return
        if ctx.spawn is None: raise RuntimeError('App background-agent capability is absent; enable this app with its declared spawn permission.')
        sid=state.get('spawn_id')
        if not sid:
            sid=native_runs.recover_dispatch(resolve_data_root(ctx.data_dir),job_id,task)
            if sid:await call(ctx,'record_run',{'job_id':job_id,'name':task['name'],'spawn_id':sid,'state':'running'})
        if not sid and task['name'].startswith(('need_','code_','history_mcp_')):
            sid=(await call(ctx,'v2_find_run',{'job_id':job_id,'task':task})).get('spawn_id')
        if not sid:
            with native_runs.fresh_execution(resolve_data_root(ctx.data_dir),job_id,task) as handoff:
                handoff.dispatching()
                sid=await ctx.spawn.run(json.dumps(task), 'onboarding-analyst',silent=True)
                handoff.accepted(sid)
                await call(ctx,'record_run',{'job_id':job_id,'name':task['name'],'spawn_id':sid,'state':'running'})
                handoff.bound()
        if track_job: await call(ctx,'event',{'job_id':job_id,'phase':'analysis','message':'Dispatched '+task['name']+'; spawn '+str(sid),'progress':40})
        # Capacity queues are not analyst execution. Bound both separately.
        queued_deadline=time.monotonic()+ANALYST_QUEUE_SECONDS
        execution_deadline=None
        while time.monotonic()<queued_deadline:
            if execution_deadline is None:
                remaining=await asyncio.to_thread(execution_remaining,sid)
                if remaining is not None: execution_deadline=time.monotonic()+remaining
            state=await call(ctx,'task_state',{'job_id':job_id,'output':task['output']})
            if await asyncio.to_thread(ctx.spawn.is_done,sid):
                # The completion flag can change after the preceding collection.
                # Re-read the final result before declaring the proposal missing.
                for _ in range(10):
                    state=await call(ctx,'task_state',{'job_id':job_id,'output':task['output']})
                    if state['ready']: break
                    await asyncio.sleep(.2)
                if not state['ready']: raise RuntimeError('Background agent finished without a valid proposal: '+task['name'])
                await call(ctx,'record_run',{'job_id':job_id,'name':task['name'],'spawn_id':sid,'state':'completed'})
                return
            # Retained completion is collectable even when resuming after its deadline.
            if execution_deadline is not None and time.monotonic()>=execution_deadline: break
            await asyncio.sleep(2)
        raise RuntimeError('Analyst proposal timed out: '+task['name']+'; resume uses saved proposals. Spawn '+str(sid))
    # Disjoint intended, repository, and practice proposals run concurrently.
    results=await asyncio.gather(*(one(t) for t in tasks),return_exceptions=True)
    failures=[str(result) for result in results if isinstance(result,Exception)]
    if failures: raise RuntimeError('; '.join(failures))

async def pipeline(ctx,job_id):
    auto_dfd=False
    try:
        job=await call(ctx,'get',{'job_id':job_id})
        if job.get('config',{}).get('workflow')=='history-v2':
            await call(ctx,'capture_job',{'job_id':job_id},timeout=3600)
            if job.get('config',{}).get('history_seed') and not (Path(job['workspace'])/'history/seed-receipt.json').exists():
                await call(ctx,'history_seed',{'job_id':job_id},timeout=900)
            await call(ctx,'event',{'job_id':job_id,'phase':'history','message':'Building need → file history in two rate-limited repository shards; specification comparison is off.','progress':30})
            async with HISTORY_LOCK:
                report=await call(ctx,'history_build',{'job_id':job_id},timeout=7200)
            glossary=await call(ctx,'glossary',{'job_id':job_id})
            current=await call(ctx,'get',{'job_id':job_id})
            await call(ctx,'event',{'job_id':job_id,'phase':'history-ready','message':str(report['needs'])+' merged human PR needs indexed. '+str(len(report['gaps']))+' repository gaps; inspect coverage and source audits. Static history is not deployment or business acceptance.','progress':100,'status':'partial' if report['gaps'] or current.get('gaps') else 'completed'})
            auto_dfd=job.get('config',{}).get('code_dfd',False)
            if auto_dfd:await call(ctx,'v2_status',{'job_id':job_id,'channel':'architecture','update':{'phase':'preparing'}})
            return
        if job['status'] in ('completed','partial'): return
        active_overlay=Path(job['workspace'])/'control/reviewed-primary-active.json'
        if await asyncio.to_thread(active_overlay.exists):
            pending=await call(ctx,'convergence_pending',{'job_id':job_id})
            if pending:
                while pending:
                    await analyze(ctx,job_id,pending,track_job=False,publish_job_status=True)
                    await call(ctx,'convergence_collect',{'job_id':job_id,'partial':True})
                    pending=await call(ctx,'convergence_pending',{'job_id':job_id})
                await call(ctx,'convergence_collect',{'job_id':job_id})
                await call(ctx,'event',{'job_id':job_id,'phase':'convergence','message':'Post-activation targeted evidence collected; historical results and spent repair budgets retained. Exact independent review and activation remain required.','progress':job['progress'],'status':'blocked'})
                return
            await call(ctx,'reviewed_resume_check',{'job_id':job_id})
            # An authenticated activation is a separate targeted continuation.
            # Never recapture, re-extract, recollect stale diagnoses, or reset repairs.
            tasks=await call(ctx,'primary',{'job_id':job_id});await analyze(ctx,job_id,tasks)
            tasks=await call(ctx,'reconciliation_residual',{'job_id':job_id});await analyze(ctx,job_id,tasks)
            await call(ctx,'reconciliation_assemble',{'job_id':job_id})
            tasks=await call(ctx,'resolution_tasks',{'job_id':job_id});await analyze(ctx,job_id,tasks)
            await call(ctx,'apply_resolutions',{'job_id':job_id})
            tasks=await call(ctx,'review_tasks',{'job_id':job_id});await analyze(ctx,job_id,tasks)
            await call(ctx,'verify_review',{'job_id':job_id})
            await call(ctx,'finalize',{'job_id':job_id})
            await call(ctx,'generate',{'job_id':job_id,'kind':'overview','profile':'presentable','lens':'BUSINESS'})
            return
        convergence_queue=Path(job['workspace'])/'control/convergence-queue.json'
        if await asyncio.to_thread(convergence_queue.exists):
            tasks=await call(ctx,'convergence_pending',{'job_id':job_id})
            while tasks:
                await analyze(ctx,job_id,tasks,track_job=False,publish_job_status=True)
                await call(ctx,'convergence_collect',{'job_id':job_id,'partial':True})
                tasks=await call(ctx,'convergence_pending',{'job_id':job_id})
            await call(ctx,'convergence_collect',{'job_id':job_id})
            await call(ctx,'event',{'job_id':job_id,'phase':'convergence','message':'Bounded independent diagnosis collected; original failed review and spent repair budgets retained. Targeted corrections remain pending.','progress':job['progress'],'status':'blocked'})
            return
        await call(ctx,'capture_job',{'job_id':job_id})
        tasks=await call(ctx,'extraction_tasks',{'job_id':job_id});await analyze(ctx,job_id,tasks)
        for attempt in range(3):
            phase='primary'
            try:
                tasks=await call(ctx,'primary',{'job_id':job_id})
                phase='reconciliation'
                await analyze(ctx,job_id,tasks)
                tasks=await call(ctx,'reconciliation_residual',{'job_id':job_id});await analyze(ctx,job_id,tasks)
                await call(ctx,'reconciliation_assemble',{'job_id':job_id})
                phase='resolution'
                tasks=await call(ctx,'resolution_tasks',{'job_id':job_id});await analyze(ctx,job_id,tasks)
                await call(ctx,'apply_resolutions',{'job_id':job_id})
                phase='review'
                tasks=await call(ctx,'review_tasks',{'job_id':job_id});await analyze(ctx,job_id,tasks)
                await call(ctx,'verify_review',{'job_id':job_id})
                break
            except Exception as exc:
                if attempt==2: raise
                tasks=await call(ctx,'repair_tasks',{'job_id':job_id,'phase':phase,'error':str(exc),'attempt':attempt+1})
                if not tasks: raise
                await analyze(ctx,job_id,tasks)
                await call(ctx,'apply_repairs',{'job_id':job_id})
        await call(ctx,'finalize',{'job_id':job_id})
        await call(ctx,'generate',{'job_id':job_id,'kind':'overview','profile':'presentable','lens':'BUSINESS'})
    except Exception as exc:
        await call(ctx,'event',{'job_id':job_id,'phase':'blocked','message':str(exc)[:1500],'progress':0,'status':'blocked'})
    finally:
        ACTIVE.pop(job_id,None)
        if auto_dfd:await start_code(ctx,job_id,'architecture')

async def start(ctx,job_id):
    async with START_LOCK:return await _start(ctx,job_id)


async def _start(ctx,job_id):
    job=await call(ctx,'get',{'job_id':job_id})
    if job.get('knowledge_snapshot_job_id'):raise ValueError('Use Update now to retrieve new Git history; prior snapshots remain frozen')
    if job_id in UPDATE_ACTIVE:raise ValueError('A knowledge update is already running')
    if job_id in ACTIVE: return job
    if job['status'] in ('completed','partial') and job.get('config',{}).get('workflow')!='history-v2': return job
    await call(ctx,'event',{'job_id':job_id,'phase':'queued','message':'Run queued; saved evidence/proposals are reused on resume','progress':job['progress'],'status':'queued'})
    ACTIVE[job_id]=asyncio.create_task(pipeline(ctx,job_id));return job


async def recover(ctx,job):
    if paused(): return job
    if job.get('status') in ('running','queued') and job['id'] not in ACTIVE:
        # The caller can hold a running snapshot read just before pipeline failure.
        job=await call(ctx,'get',{'job_id':job['id']})
        if job.get('status') not in ('running','queued') or job['id'] in ACTIVE: return job
        await call(ctx,'event',{'job_id':job['id'],'phase':'interrupted','message':'Gateway task is no longer active. Run onboarding to resume saved evidence and proposals.','progress':job.get('progress',0),'status':'interrupted'})
        return await call(ctx,'get',{'job_id':job['id']})
    return job


async def verify_tools(ctx,job_id,publication='accepted'):
    job=await call(ctx,'get',{'job_id':job_id})
    if job.get('config',{}).get('workflow')=='history-v2':
        probe=await call(ctx,'history_probe_prepare',{'job_id':job_id})
        await analyze(ctx,job_id,[probe],track_job=False)
        return await call(ctx,'history_probe_finish',{'job_id':job_id})
    if publication=='provisional':
        tasks=await call(ctx,'provisional_probe_tasks',{'job_id':job_id})
        await analyze(ctx,job_id,tasks,track_job=False)
        return await call(ctx,'provisional_probe_verify',{'job_id':job_id})
    if publication!='accepted':raise ValueError('Unknown publication mode')
    tasks=await call(ctx,'integration_tasks',{'job_id':job_id})
    await analyze(ctx,job_id,tasks,track_job=False)
    positive=await call(ctx,'integration_verify',{'job_id':job_id})
    try:
        tasks=await call(ctx,'integration_stale_tasks',{'job_id':job_id})
        await analyze(ctx,job_id,tasks,track_job=False)
        stale=await call(ctx,'integration_stale_verify',{'job_id':job_id})
    finally:
        # An interrupted or failed negative probe must leave a valid derived index.
        await call(ctx,'integration_rebuild',{'job_id':job_id})
    tasks=await call(ctx,'integration_recovery_tasks',{'job_id':job_id})
    await analyze(ctx,job_id,tasks,track_job=False)
    recovery=await call(ctx,'integration_recovery_verify',{'job_id':job_id})
    return dict(positive,stale_guard={'rejection':stale,'recovery':recovery})


async def start_practices(ctx,job_id):
    async with START_LOCK:return await _start_practices(ctx,job_id)


async def _start_practices(ctx,job_id):
    if job_id in UPDATE_ACTIVE:raise ValueError('Wait for the current knowledge update to finish')
    if job_id in PRACTICE_ACTIVE:return await call(ctx,'practice_study_status',{'job_id':job_id})
    async def study():
        try:
            previous=await call(ctx,'practice_study_status',{'job_id':job_id})
            if previous.get('result'):
                tasks=await call(ctx,'practice_study_source_followup_tasks',{'job_id':job_id})
                if tasks:
                    await call(ctx,'practice_study_status',{'job_id':job_id,'update':{'phase':'source-only-review','tasks':[t['name'] for t in tasks]}})
                    await analyze(ctx,job_id,tasks,track_job=False)
                    result=await call(ctx,'practice_study_source_followup_finish',{'job_id':job_id})
                else:result=previous['result']
                await call(ctx,'practice_study_status',{'job_id':job_id,'update':{'phase':'completed','study_id':result['study_id'],'receipt':result}})
                return
            plan=await call(ctx,'practice_study_prepare',{'job_id':job_id})
            await call(ctx,'practice_study_status',{'job_id':job_id,'update':{'phase':'investigating','study_id':plan['study_id'],'tasks':[t['name'] for t in plan['tasks']]}})
            semaphore=asyncio.Semaphore(2)
            async def bounded(task):
                async with semaphore:await analyze(ctx,job_id,[task],track_job=False)
            await asyncio.gather(*(bounded(t) for t in plan['tasks']))
            tasks=await call(ctx,'practice_study_review_tasks',{'job_id':job_id})
            await call(ctx,'practice_study_status',{'job_id':job_id,'update':{'phase':'independent-review','study_id':plan['study_id'],'tasks':[t['name'] for t in tasks]}})
            await asyncio.gather(*(bounded(t) for t in tasks))
            result=await call(ctx,'practice_study_finish',{'job_id':job_id})
            await call(ctx,'practice_study_status',{'job_id':job_id,'update':{'phase':'completed','study_id':plan['study_id'],'receipt':result}})
        except Exception as exc:
            await call(ctx,'practice_study_status',{'job_id':job_id,'update':{'phase':'blocked','error':str(exc)[:1800]}})
        finally:PRACTICE_ACTIVE.pop(job_id,None)
    await call(ctx,'practice_study_status',{'job_id':job_id,'update':{'phase':'queued'}})
    PRACTICE_ACTIVE[job_id]=asyncio.create_task(study())
    return await call(ctx,'practice_study_status',{'job_id':job_id})


async def start_need(ctx,job_id,body):
    async with START_LOCK:return await _start_need(ctx,job_id,body)


async def _start_need(ctx,job_id,body,agent_request_id=None):
    if job_id in UPDATE_ACTIVE:raise ValueError('Wait for the current knowledge update to finish before starting a new investigation')
    if job_id in ACTIVE:raise ValueError('Wait for this history build to finish before investigating')
    if job_id in NEED_ACTIVE:return await call(ctx,'v2_status',{'job_id':job_id})
    metadata={'input':body,'agent_request_id':agent_request_id} if agent_request_id else {}
    target=await snapshot_target(ctx,job_id)
    async def investigate():
        try:
            plan=await call(ctx,'need_prepare',dict(body,job_id=target),timeout=1200)
            await call(ctx,'v2_status',{'job_id':job_id,'update':{'phase':'investigating','id':plan['id'],**metadata}})
            await analyze(ctx,target,[plan['task']],track_job=False)
            check=await call(ctx,'need_review_task',{'job_id':target,'investigation_id':plan['id']})
            await call(ctx,'v2_status',{'job_id':job_id,'update':{'phase':'reviewing','id':plan['id'],**metadata}})
            await analyze(ctx,target,[check],track_job=False)
            result=await call(ctx,'need_finish',{'job_id':target,'investigation_id':plan['id']})
            await call(ctx,'v2_status',{'job_id':job_id,'update':{'phase':'completed','result':result,**metadata}})
            if agent_request_id:await call(ctx,'agent_access_finish_request',{'job_id':job_id,'request_id':agent_request_id,'state':{'phase':'completed','result':result}})
        except Exception as exc:
            await call(ctx,'v2_status',{'job_id':job_id,'update':{'phase':'blocked','error':str(exc)[:1800],**metadata}})
            if agent_request_id:await call(ctx,'agent_access_finish_request',{'job_id':job_id,'request_id':agent_request_id,'state':{'phase':'blocked','error':str(exc)[:1800]}})
        finally:
            NEED_ACTIVE.pop(job_id,None)
            if AGENT_NEED_ACTIVE.get(job_id)==agent_request_id:AGENT_NEED_ACTIVE.pop(job_id,None)
    if not isinstance(body.get('text'),str) or not body['text'].strip():raise ValueError('Enter a need first')
    await call(ctx,'v2_status',{'job_id':job_id,'update':{'phase':'capturing-evidence','input':body,**metadata}})
    NEED_ACTIVE[job_id]=asyncio.create_task(investigate())
    return await call(ctx,'v2_status',{'job_id':job_id})


async def start_agent_need(ctx,job_id,body):
    async with START_LOCK:
        if job_id in ACTIVE or job_id in NEED_ACTIVE or job_id in UPDATE_ACTIVE:raise ValueError('Another activity capture, knowledge update or need analysis is active for this solution; poll it before starting another')
        receipt=await call(ctx,'agent_access_create_request',dict(body=body,job_id=job_id))
        AGENT_NEED_ACTIVE[job_id]=receipt['request_id']
        try:await _start_need(ctx,job_id,receipt['input'],agent_request_id=receipt['request_id'])
        except Exception as exc:
            AGENT_NEED_ACTIVE.pop(job_id,None)
            await call(ctx,'agent_access_finish_request',{'job_id':job_id,'request_id':receipt['request_id'],'state':{'phase':'blocked','error':str(exc)[:1800]}})
            raise
        return {k:v for k,v in receipt.items() if k!='input'}


async def resume_agent_need(ctx,job_id,request_id):
    async with START_LOCK:
        if job_id in NEED_ACTIVE or job_id in ACTIVE:return
        body=await call(ctx,'agent_access_resume_input',{'job_id':job_id,'request_id':request_id})
        AGENT_NEED_ACTIVE[job_id]=request_id
        return await _start_need(ctx,job_id,body,agent_request_id=request_id)


async def start_code(ctx,job_id,capability):
    async with START_LOCK:
        if job_id in UPDATE_ACTIVE:raise ValueError('Wait for the current knowledge update to finish')
        target=await snapshot_target(ctx,job_id)
        return await _start_code(ctx,target,capability)


async def start_update(ctx,job_id,scheduled=False):
    async with START_LOCK:
        if job_id in UPDATE_ACTIVE:return dict(await call(ctx,'update_status',{'job_id':job_id}),active=True)
        if scheduled and not (await call(ctx,'update_schedule',{'job_id':job_id}))['enabled']:return dict(phase='disabled',active=False)
        target=await snapshot_target(ctx,job_id)
        if any(i in ACTIVE or i in NEED_ACTIVE or i in PRACTICE_ACTIVE for i in {job_id,target}) or any(i in {job_id,target} for i,_ in CODE_ACTIVE):raise ValueError('Wait for the current source analysis to finish before updating')
        candidate=await call(ctx,'update_prepare',{'job_id':job_id});child=candidate['id']
        async def state(phase,**extra):return await call(ctx,'update_record',dict(job_id=job_id,phase=phase,**extra))
        async def refresh():
            try:
                await state('capturing')
                captured=await call(ctx,'update_capture',{'job_id':child},timeout=7200)
                await state('history',changed_repositories=captured['changed_repositories'],dfd_reused=captured['dfd_reused'],until=captured['until'])
                async with HISTORY_LOCK:report=await call(ctx,'history_build',{'job_id':child},timeout=7200)
                if not report.get('coverage_complete'):raise ValueError('Some repository history could not be updated. Previous knowledge remains published; resume this update after restoring access.')
                if candidate['config'].get('code_dfd') and not captured['dfd_reused']:
                    await state('dfd')
                    await start_code(ctx,child,'architecture')
                    task=CODE_ACTIVE.get((child,'architecture'))
                    if task:await asyncio.shield(task)
                await state('publishing')
                await call(ctx,'update_publish',{'job_id':child})
            except Exception as exc:await state('blocked',error=str(exc)[:1800])
            finally:UPDATE_ACTIVE.pop(job_id,None)
        UPDATE_ACTIVE[job_id]=asyncio.create_task(refresh())
        return dict(await call(ctx,'update_status',{'job_id':job_id}),active=True)


async def _start_code(ctx,job_id,capability):
    if capability not in ('architecture','practices','integration','architecture-guide'):raise ValueError('Unknown code capability')
    key=(job_id,capability)
    if key in CODE_ACTIVE:return await call(ctx,'v2_status',{'job_id':job_id,'channel':capability})
    if job_id in ACTIVE:raise ValueError('Wait for source capture and history to finish')
    async def status(value):return await call(ctx,'v2_status',{'job_id':job_id,'channel':capability,'update':value})
    async def run_code():
        try:
            if capability=='architecture-guide':
                plan=await call(ctx,'architecture_guide_prepare',{'job_id':job_id})
                await status({'phase':'extracting','id':plan['id']})
                async with CODE_SEMAPHORE:await analyze(ctx,job_id,[plan['task']],track_job=False)
                check=await call(ctx,'architecture_guide_review_task',{'job_id':job_id,'guide_id':plan['id']})
                await status({'phase':'reviewing','id':plan['id']})
                async with CODE_SEMAPHORE:await analyze(ctx,job_id,[check],track_job=False)
                result=await call(ctx,'architecture_guide_finish',{'job_id':job_id,'guide_id':plan['id']})
                await status({'phase':'completed','result':result})
                return
            if capability=='integration':
                probe=await call(ctx,'history_probe_prepare',{'job_id':job_id})
                await status({'phase':'checking','task':probe['name']})
                await analyze(ctx,job_id,[probe],track_job=False)
                result=await call(ctx,'history_probe_finish',{'job_id':job_id})
                await status({'phase':'completed','result':result})
                return
            plan=await call(ctx,'code_knowledge_prepare',{'job_id':job_id,'capability':capability},timeout=3600)
            await status({'phase':'extracting','id':plan['id'],'tasks':len(plan['tasks'])})
            async def bounded(task):
                async with CODE_SEMAPHORE:await analyze(ctx,job_id,[task],track_job=False)
            author_results=await asyncio.gather(*(bounded(t) for t in plan['tasks']),return_exceptions=True)
            tasks=await call(ctx,'code_knowledge_review_tasks',{'job_id':job_id,'plan_id':plan['id']})
            await status({'phase':'reviewing','id':plan['id'],'tasks':len(tasks),'worker_errors':[str(v) for v in author_results if isinstance(v,Exception)]})
            await asyncio.gather(*(bounded(t) for t in tasks),return_exceptions=True)
            result=await call(ctx,'code_knowledge_finish',{'job_id':job_id,'plan_id':plan['id'],'publish':capability!='architecture'})
            if capability=='architecture':
                # Publish only after a separately reviewed solution-level reconciliation.
                await status({'phase':'reconciling','id':plan['id'],'repository_result':result})
                author=await call(ctx,'code_dfd_prepare',{'job_id':job_id,'plan_id':plan['id']})
                await bounded(author)
                check=await call(ctx,'code_dfd_review_task',{'job_id':job_id,'plan_id':plan['id']})
                await status({'phase':'reviewing-reconciliation','id':plan['id'],'repository_result':result})
                await bounded(check)
                result=await call(ctx,'code_dfd_finish',{'job_id':job_id,'plan_id':plan['id']})
            await status({'phase':'partial' if result.get('gaps') else 'completed','result':result})
        except Exception as exc:await status({'phase':'blocked','error':str(exc)[:1800]})
        finally:CODE_ACTIVE.pop(key,None)
    await status({'phase':'preparing'})
    CODE_ACTIVE[key]=asyncio.create_task(run_code())
    return await call(ctx,'v2_status',{'job_id':job_id,'channel':capability})


async def recover_v2(ctx):
    """Native app reloads lose controllers, not authorisation or durable runs."""
    # Adopted workflows resume only through an explicit owner action.
    if adopted_root() is not None: return
    try:
        for identifier in await call(ctx,'update_due'):
            await start_update(ctx,identifier)
        for item in await call(ctx,'v2_pending'):
            if item['history']:
                await start(ctx,item['job_id'])
                if item['job_id'] in ACTIVE:await asyncio.shield(ACTIVE[item['job_id']])
            if item['need']:
                if item.get('agent_request_id'):await resume_agent_need(ctx,item['job_id'],item['agent_request_id'])
                else:await start_need(ctx,item['job_id'],item['need'])
            for capability in item['code']:await start_code(ctx,item['job_id'],capability)
    except Exception as exc:
        # A recovery error must not hide the app routes or replace saved tasks.
        import logging
        logging.getLogger(__name__).warning('Onboarding recovery needs attention: %s',exc)
