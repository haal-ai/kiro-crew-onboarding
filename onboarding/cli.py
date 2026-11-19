"""App-local worker protocol. No gateway analysis dependencies."""
import json
import sys
from pathlib import Path
from .common import write,digest
from .data_binding import resolve_data_root, paused, require_unpaused


def dispatch(op, args):
    from . import jobs, runner
    from .published import present, artifact_path
    data=resolve_data_root(args.pop('data_dir'))
    if paused() and op not in ('list','get','artifact'): require_unpaused()
    if op.startswith('knowledge_review_'):
        from . import knowledge_review
        return getattr(knowledge_review,op.removeprefix('knowledge_review_'))(data,**args)
    if op.startswith('update_'):
        from . import updates
        if op=='update_target':return jobs.knowledge_root(data,args['job_id'])[1].get('knowledge_snapshot_job_id',args['job_id'])
        return getattr(updates,op.removeprefix('update_'))(data,**args)
    if op.startswith('agent_access_'):
        from . import agent_access
        return getattr(agent_access,op.removeprefix('agent_access_'))(data,**args)
    if op=='create': return jobs.create(data,args)
    if op=='document_import':
        from .documentation import import_document
        return import_document(data,**args)
    if op=='v2_pending':
        from .recovery import pending
        return pending(data)
    if op=='v2_find_run':
        from .recovery import find_run
        return find_run(data,**args)
    if op=='history_build':
        from .history import build
        return build(data,**args)
    if op.startswith('history_probe_'):
        from . import history_probe
        return getattr(history_probe,op.removeprefix('history_probe_'))(data,**args)
    if op=='history_seed':
        from .history_seed import seed
        root,job=jobs.job_root(data,args['job_id'])
        return seed(root,job['config']['history_seed'],[s['location'] for s in job['sources'] if s['type']=='git'])
    if op=='glossary':
        from .glossary import harvest
        return harvest(jobs.job_root(data,args['job_id'])[0])
    if op.startswith('need_'):
        from . import need_assist
        return getattr(need_assist,op.removeprefix('need_'))(data,**args)
    if op.startswith('code_knowledge_'):
        from . import code_knowledge
        return getattr(code_knowledge,op.removeprefix('code_knowledge_'))(data,**args)
    if op.startswith('code_dfd_'):
        from . import code_dfd
        return getattr(code_dfd,op.removeprefix('code_dfd_'))(data,**args)
    if op.startswith('architecture_guide_'):
        from . import architecture_guide
        return getattr(architecture_guide,op.removeprefix('architecture_guide_'))(data,**args)
    if op=='v2_status':
        from .common import read
        channel=args.get('channel','need')
        root,scope_job=(jobs.job_root if channel=='need' else jobs.knowledge_root)(data,args['job_id'])
        state_job=scope_job.get('knowledge_snapshot_job_id',args['job_id']) if channel!='need' else args['job_id']
        if channel not in ('need','architecture','practices','integration','architecture-guide'):raise ValueError('Invalid capability channel')
        path=root/'control'/('v2-'+channel+'-status.json')
        if 'update' in args:write(path,args['update'])
        value=read(path) if path.exists() else {'phase':'not-started'}
        pointer=root/'outputs'/(channel+'-current.json')
        if channel in ('architecture','practices','architecture-guide','integration') and not value.get('result') and pointer.exists():
            value['result']=read(pointer)
            if value['phase']=='not-started':value['phase']='completed'
        if channel=='architecture' and value.get('result',{}).get('directory'):
            from .knowledge_review import graph as reviewed_graph
            from .common import contained
            graph_path=contained(root,value['result']['directory'])/'architecture.json'
            if graph_path.exists():
                metadata=reviewed_graph(root,read(graph_path)).get('graph',{})
                value['result']['gaps']=metadata.get('gaps',value['result'].get('gaps',[]))
                if 'reconciliation' in metadata:value['result']['reconciliation']=metadata['reconciliation']
        if channel in ('architecture','practices'):
            identifier=value.get('id') or value.get('result',{}).get('id')
            from .code_knowledge import valid_id
            plan_path=root/'control/code-knowledge'/(valid_id(identifier) if identifier else 'not-started')/'plan.json'
            if identifier and plan_path.is_file():
                from .review import task_state
                plan=read(plan_path);checks=plan_path.parent/'reviews.json'
                progress={}
                for label,tasks in [('extraction',plan['tasks']),('review',read(checks) if checks.exists() else [])]:
                    states=[dict(name=t['name'],**task_state(data,state_job,t['output'])) for t in tasks]
                    progress[label]=dict(total=len(states),completed=sum(s['completed'] for s in states),native_runs=[s['spawn_id'] for s in states if s.get('spawn_id') and not s['completed']])
                value['task_progress']=progress
                value['repositories']=[]
                checks_by_name={t['name']:t for t in read(checks)} if checks.exists() else {}
                for author in plan['tasks']:
                    packet=read(author['inputs'][0]);state=task_state(data,state_job,author['output'])
                    check=checks_by_name.get('code_check_'+digest(author['name'].encode())[:20])
                    checked=task_state(data,state_job,check['output']) if check else {}
                    verdict=read(check['output']) if check and checked.get('completed') else {}
                    value['repositories'].append(dict(repository=packet['repository'],extraction='completed' if state['completed'] else 'pending',review=('passed' if verdict.get('passed') is True and not verdict.get('findings') else 'excluded') if checked.get('completed') else 'pending'))
                value['repositories'] += [dict(repository=r['repository'],extraction='reused',review='passed',commit=r['commit']) for r in plan.get('retained',[])]
        return value
    if op=='v2_report':
        from .common import read,contained
        from .need_assist import valid_id
        root,_=jobs.knowledge_root(data,args['job_id']);identifier=args.get('investigation_id') or read(root/'outputs/need-current.json')['id']
        path=contained(root,'outputs/needs/'+valid_id(identifier)+'/report.html')
        if not path.is_file():raise ValueError('Need dossier is not published yet')
        return {'path':str(path)}
    if op.startswith('practice_study_'):
        from . import practice_questions
        return getattr(practice_questions,op.removeprefix('practice_study_'))(data,**args)
    if op=='capture_practice_reviews':
        from .practice_reviews import capture_prs,candidates
        from .common import read
        root,_=jobs.job_root(data,args['job_id'])
        result=capture_prs(root,read(root/'evidence/capture.json')['baselines'],args['selections'])
        write(root/'outputs/practice-review-candidates.json',candidates(root,result))
        return result
    if op=='prepare_adjudication':
        from .decision_ledger import prepare_adjudication
        return prepare_adjudication(data,args['job_id'],args['kind'],args['item_id'])
    if op in ('provisional_probe_tasks','provisional_probe_verify'):
        from . import provisional_probe
        return getattr(provisional_probe,'tasks' if op.endswith('tasks') else 'verify')(data,args['job_id'])
    if op=='provisional_report_path':
        from .provisional import resolve
        root,_=jobs.job_root(data,args['job_id']);_,_,_,receipt=resolve(root,'provisional')
        from .published import artifact_path
        return {'path':str(artifact_path(root,receipt['report_path']))}
    if op=='publish_provisional':
        from .provisional import publish
        return publish(data,args['job_id'])
    if op=='review_contract_prepare':
        from .review_reuse import prepare_contract
        return prepare_contract(data,**args)
    if op=='reviewed_resume_check':
        from .reviewed_activation import resume_check
        return resume_check(data,**args)
    if op=='reviewed_activate':
        from .reviewed_activation import activate
        return activate(data,**args)
    if op=='reviewed_stage':
        from .reviewed_assembly import stage
        return stage(data,**args)
    if op=='delta_review_followup':
        from .delta_review import followup
        return followup(data,**args)
    if op=='delta_review_prepare':
        from .delta_review import prepare
        return prepare(data,**args)
    if op=='flow_amend':
        from .flow_patch import amend
        return amend(data,**args)
    if op=='flow_review_tasks':
        from .flow_patch import review_tasks
        return review_tasks(data,**args)
    if op=='flow_prepare':
        from .flow_patch import prepare
        return prepare(data,**args)
    if op=='convergence_recover_missing':
        from .convergence import recover_missing_corrections
        return recover_missing_corrections(data,**args)
    if op in ('convergence_prepare','convergence_pending','convergence_collect'):
        from . import convergence
        return getattr(convergence,op.removeprefix('convergence_'))(data,**args)
    if op in ('prepare_scope_completion','assemble_scope_completion'):
        from . import scope_completion
        return scope_completion.prepare(data,args['job_id'],args['name'],args['reason']) if op=='prepare_scope_completion' else scope_completion.assemble(data,args['job_id'],args['name'])
    if op=='reassess_incomplete':
        from .reassessment import prepare
        return prepare(data,args['job_id'],args.get('claim_ids'),args.get('reason'),args.get('task_names'),args.get('defect_ids'),args.get('scope_facets'))
    if op=='revision':
        from . import revisions
        return revisions.create(data,args['job_id'])
    if op in ('integration_stale_tasks','integration_stale_verify','integration_rebuild','integration_recovery_tasks','integration_recovery_verify'):
        from . import integration
        method={'integration_stale_tasks':'stale_tasks','integration_stale_verify':'verify_stale','integration_rebuild':'rebuild_probe_index','integration_recovery_tasks':'recovery_tasks','integration_recovery_verify':'verify_recovery'}[op]
        return getattr(integration,method)(data,args['job_id'])
    if op in ('integration_tasks','integration_verify'):
        from . import integration
        return getattr(integration,'tasks' if op=='integration_tasks' else 'verify')(data,args['job_id'])
    if op in ('reconciliation_residual','reconciliation_assemble'):
        from . import reconciliation
        return getattr(reconciliation,'residual_tasks' if op=='reconciliation_residual' else 'assemble')(data,args['job_id'])
    if op=='capture_history':
        from .capture_history import preserve
        return preserve(jobs.job_root(data,args['job_id'])[0])
    if op=='list': return [present(jobs.knowledge_root(data,j['id'])[1]) for j in jobs.list_jobs(data) if not j.get('update')]
    if op=='get': return present(jobs.knowledge_root(data,args['job_id'])[1])
    if op in ('capture_job','extraction_tasks','primary','finalize','resolution_tasks','apply_resolutions'):
        return getattr(runner,op)(data,args['job_id'])
    if op in ('review_tasks','verify_review','record_run'):
        from . import review
        return getattr(review,op)(data,**args)
    if op in ('repair_tasks','apply_repairs'):
        from . import repair
        return repair.tasks(data,**args) if op=='repair_tasks' else repair.apply(data,**args)
    if op=='event':
        _,job=jobs.job_root(data,args.pop('job_id'))
        if args.get('status')=='blocked' and args.get('progress')==0: args['progress']=job.get('progress',0)
        jobs.event(data,job,**args);return job
    if op=='task_state':
        from .review import task_state
        state=task_state(data,**args)
        if not state['ready'] and state.get('spawn_id'):
            from .common import read
            from .proposals import collect
            root,_=jobs.job_root(data,args['job_id'])
            task=read(root/'control/tasks'/(Path(args['output']).stem+'.json'))
            if task.get('output_contract'):
                try: collect(root,task,state['spawn_id'])
                except (OSError,ValueError,KeyError) as exc:
                    write(root/'control/result-ingest'/(task['name']+'-error.json'),{'spawn_id':state['spawn_id'],'error':str(exc)[:500]})
                state=task_state(data,**args)
        return state
    if op=='artifact':
        root,_=(jobs.job_root if args['path'].startswith(('outputs/agent-access/','outputs/agent-access-current/')) else jobs.knowledge_root)(data,args['job_id'])
        return {'path':str(artifact_path(root,args['path']))}
    if op=='mcp':
        from .service import mcp_dispatch
        return mcp_dispatch(args['name'],args['arguments'],data)
    if op=='generate':
        from .views import generate
        root,job=jobs.job_root(data,args.pop('job_id'))
        if args.get('publication','accepted')=='accepted' and not (root/'graph/graph.json').is_file(): raise ValueError('Run onboarding and resolve its blockers before generating a view or querying the graph.')
        if args.get('publication')=='provisional':
            from .provisional import resolve
            resolve(root,'provisional')
        if args.get('kind')=='query':
            from .service import mcp_dispatch
            return mcp_dispatch('cypher',{'job_id':job['id'],'query':args.get('scope',''),'limit':100,'publication':args.get('publication','accepted')},data)
        result=generate(root,config=job['config'],**args)
        # Artifact listings are rebuilt from disk. Do not overwrite a live job
        # with the stale copy read before a potentially long derived generation.
        return result
    raise ValueError('Unknown operation')

if __name__=='__main__':
    try:
        value=dispatch(sys.argv[1],json.load(sys.stdin));print(json.dumps({'ok':True,'result':value},default=str))
    except Exception as exc:
        print(json.dumps({'ok':False,'error':str(exc),'error_type':type(exc).__name__}));sys.exit(1)
