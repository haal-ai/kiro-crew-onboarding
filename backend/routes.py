"""Native external app routes; no heavy dependencies in gateway Python."""
import asyncio
from pathlib import Path
from aiohttp import web
from kiro_crew.apps.route_registry import AppRoute
from . import runtime


def guarded(fn):
    async def handler(request,ctx):
        if request.get('user') is None: return web.json_response({'error':'unauthorized'},status=401)
        if getattr(runtime,'RECOVERY_TASK',None) is None:
            runtime.RECOVERY_TASK=asyncio.get_running_loop().create_task(runtime.recover_v2(ctx))
        try:
            runtime.resolve_data_root(ctx.data_dir)
            if runtime.paused() and (request.method!='GET' or fn.__name__ not in ('health','listing','get','artifact')):
                runtime.require_unpaused()
            return await fn(request,ctx)
        except runtime.RuntimeSetupError as exc: return web.json_response({'error':str(exc),'setup_required':True},status=503)
        except Exception as exc: return web.json_response({'error':str(exc)},status=400)
    return handler

async def health(request,ctx):
    return web.json_response({'status':'v0.1.0 proof of concept','runtime':'app-local subprocess','installed_e2e':'unverified'})

async def knowledge_review(request,ctx):
    job_id=request.match_info['job']
    if request.method=='GET':
        operation='view' if request.query.get('view')=='published' else 'catalog'
        return web.json_response(await runtime.call(ctx,'knowledge_review_'+operation,dict(job_id=job_id,kind=request.query.get('kind','glossary'))))
    if request.get('app'):return web.json_response({'error':'Human knowledge corrections require the dashboard user'},status=403)
    body=await request.json()
    allowed={'kind','item_id','action','base_sha256','revision','changes','note'}
    if set(body)-allowed:raise ValueError('Unknown knowledge correction field')
    actor=request['user']
    if isinstance(actor,dict):actor=str(actor.get('name') or actor.get('id') or actor.get('login') or 'dashboard-user')
    return web.json_response(await runtime.call(ctx,'knowledge_review_save',dict(body,job_id=job_id,actor=actor)))

async def updates(request,ctx):
    job_id=request.match_info['job']
    if request.method=='GET':
        state=await runtime.call(ctx,'update_status',{'job_id':job_id});state['active']=job_id in runtime.UPDATE_ACTIVE
        state['schedule']=await runtime.call(ctx,'update_schedule',{'job_id':job_id})
        state['settings']=await runtime.call(ctx,'update_settings',{'job_id':job_id})
        return web.json_response(state)
    if request.get('app'):return web.json_response({'error':'Configure updates through the dashboard user'},status=403)
    body=await request.json()
    if body.get('action')=='settings':
        async with runtime.START_LOCK:
            target=await runtime.snapshot_target(ctx,job_id)
            if job_id in runtime.UPDATE_ACTIVE or any(key in registry for registry in (runtime.ACTIVE,runtime.NEED_ACTIVE,runtime.PRACTICE_ACTIVE) for key in (job_id,target)) or any(key[0] in (job_id,target) for key in runtime.CODE_ACTIVE):raise ValueError('Finish the current analysis before changing settings')
            return web.json_response(await runtime.call(ctx,'update_settings',dict(job_id=job_id,value={k:v for k,v in body.items() if k!='action'})))
    if body.get('action')=='run':return web.json_response(await runtime.start_update(ctx,job_id),status=202)
    if body.get('action')!='schedule' or set(body)-{'action','enabled','cron_expr','timezone'}:raise ValueError('Unsupported update action')
    if type(body.get('enabled')) is not bool:raise ValueError('Schedule enabled must be boolean')
    cron=getattr(ctx,'cron',None)
    if cron is None:raise ValueError('Native app cron capability is unavailable; enable the app with its declared cron permission')
    previous=await runtime.call(ctx,'update_schedule',{'job_id':job_id});enabled=body['enabled']
    expr=body.get('cron_expr',previous['cron_expr']);zone=body.get('timezone',previous['timezone'])
    if not isinstance(expr,str) or not expr or len(expr)>120 or not isinstance(zone,str) or len(zone)>100:raise ValueError('Provide a valid cron expression and timezone')
    import json
    owned=await asyncio.to_thread(cron.list_jobs);name='Onboarding update / '+job_id
    existing=next((j for j in owned if j.id==previous.get('cron_id') or j.name==name),None)
    saved=dict(enabled=enabled,cron_expr=expr,timezone=zone,cron_id=existing.id if existing else None)
    if not enabled:await runtime.call(ctx,'update_schedule',{'job_id':job_id,'value':saved})
    if enabled:
        await runtime.call(ctx,'update_trigger_setup',{'job_id':job_id})
        arguments=dict(name=name,message=json.dumps(dict(job_id=job_id,data_dir=str(runtime.resolve_data_root(ctx.data_dir)),gateway_url=str(request.url.origin()))),cron_expr=expr,timezone=zone,script=str(runtime.ROOT/'scripts/scheduled_refresh.py')+':run',silent=True,persistent_session=False,enabled=True,timeout=90,timeout_secs=120)
        if existing:
            arguments.pop('enabled')
            result=await cron.update_job_async(existing.id,**arguments)
            await cron.set_enabled_async(existing.id,True)
        else:result=await cron.add_job_async(**arguments)
        saved['cron_id']=result.id
    elif existing:await cron.set_enabled_async(existing.id,False)
    return web.json_response(await runtime.call(ctx,'update_schedule',{'job_id':job_id,'value':saved}))
async def listing(request,ctx):
    saved=await runtime.call(ctx,'list')
    return web.json_response({'jobs':[await runtime.recover(ctx,j) for j in saved]})
async def create(request,ctx): return web.json_response({'job':await runtime.call(ctx,'create',await request.json())})
async def get(request,ctx):
    job=await runtime.call(ctx,'get',{'job_id':request.match_info['job']})
    return web.json_response({'job':await runtime.recover(ctx,job)})
async def run(request,ctx):
    # App updates can retain dependency modules. Reload only while no pipeline is active.
    # Keep ACTIVE identity so existing handlers continue to see the same task registry.
    if not runtime.ACTIVE and not runtime.PRACTICE_ACTIVE and not getattr(runtime,'NEED_ACTIVE',{}) and not getattr(runtime,'CODE_ACTIVE',{}) and not getattr(runtime,'UPDATE_ACTIVE',{}):
        import importlib
        active=runtime.ACTIVE
        importlib.reload(runtime)
        runtime.ACTIVE=active
    return web.json_response({'job':await runtime.start(ctx,request.match_info['job'])},status=202)
async def revision(request,ctx):
    job=await runtime.call(ctx,'revision',{'job_id':request.match_info['job']})
    return web.json_response({'job':job},status=201)
async def verify_tools(request,ctx):
    body=await request.json() if request.can_read_body else {}
    return web.json_response(await runtime.verify_tools(ctx,request.match_info['job'],body.get('publication','accepted')))
async def generate(request,ctx):
    body=await request.json();allowed={k:v for k,v in body.items() if k in ('kind','profile','lens','scope','publication')}
    result=await runtime.call(ctx,'generate',dict(allowed,job_id=request.match_info['job']))
    return web.json_response(result)
async def adjudicate(request,ctx):
    body=await request.json()
    task=await runtime.call(ctx,'prepare_adjudication',{'job_id':request.match_info['job'],'kind':body['kind'],'item_id':body['item_id']})
    return web.json_response({'task':task['name'],'job':await runtime.start(ctx,request.match_info['job'])},status=202)
async def publish_provisional(request,ctx):
    result=await runtime.call(ctx,'publish_provisional',{'job_id':request.match_info['job']})
    return web.json_response(result)
async def provisional_report(request,ctx):
    job=await runtime.call(ctx,'get',{'job_id':request.match_info['job']})
    if not job.get('provisional'):raise ValueError('Publish a provisional review package first')
    result=await runtime.call(ctx,'provisional_report_path',{'job_id':request.match_info['job']})
    return web.FileResponse(result['path'],headers={'Content-Disposition':'inline','Cache-Control':'no-store','Content-Security-Policy':"default-src 'none'; img-src data:; style-src 'unsafe-inline'; base-uri 'none'; frame-ancestors 'self'"})

async def artifact(request,ctx):
    result=await runtime.call(ctx,'artifact',{'job_id':request.match_info['job'],'path':request.query.get('path','')})
    # aiohttp streams file reads using its executor; only derived artifacts are served.
    return web.FileResponse(result['path'],headers={'Content-Disposition':'attachment','Cache-Control':'no-store'})

async def practice_study(request,ctx):
    if request.method=='GET':return web.json_response(await runtime.call(ctx,'practice_study_status',{'job_id':request.match_info['job']}))
    if not runtime.ACTIVE and not getattr(runtime,'PRACTICE_ACTIVE',{}) and not getattr(runtime,'NEED_ACTIVE',{}) and not getattr(runtime,'CODE_ACTIVE',{}) and not getattr(runtime,'UPDATE_ACTIVE',{}):
        import importlib
        active=runtime.ACTIVE;importlib.reload(runtime);runtime.ACTIVE=active
    return web.json_response(await runtime.start_practices(ctx,request.match_info['job']),status=202)

async def practice_guide(request,ctx):
    result=await runtime.call(ctx,'practice_study_report_path',{'job_id':request.match_info['job']})
    return web.FileResponse(result['path'],headers={'Content-Disposition':'inline','Cache-Control':'no-store','Content-Security-Policy':"default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; frame-ancestors 'self'"})

async def history_query(request,ctx):
    body=await request.json()
    if body.get('name') not in ('repository_ai_assets','history_timeline','history_search','history_neighbors','history_coverage','handle_need','knowledge_risk','change_details'):raise ValueError('Unsupported history query')
    return web.json_response(await runtime.call(ctx,'mcp',{'name':body['name'],'arguments':dict(body.get('arguments',{}),job_id=request.match_info['job'])}))

async def needs(request,ctx):
    job_id=request.match_info['job']
    if request.method=='POST':
        body=await request.json();body={k:v for k,v in body.items() if k in ('text','kind','fictitious','spec_check')}
        return web.json_response(await runtime.start_need(ctx,job_id,body),status=202)
    value=await runtime.call(ctx,'v2_status',{'job_id':job_id})
    value['active']=job_id in getattr(runtime,'NEED_ACTIVE',{})
    if value.get('phase') in ('capturing-evidence','investigating','reviewing') and not value['active']:
        value.update(phase='interrupted',error='Investigation worker is no longer active. Submit the same need to resume its saved task.')
    return web.json_response(value)

async def need_report(request,ctx):
    result=await runtime.call(ctx,'v2_report',{'job_id':request.match_info['job'],'investigation_id':request.query.get('id','')})
    return web.FileResponse(result['path'],headers={'Content-Disposition':'inline','Cache-Control':'no-store','Content-Security-Policy':"default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; frame-ancestors 'self'"})

async def code_capability(request,ctx):
    job_id=request.match_info['job'];capability=request.match_info['capability']
    if capability not in ('architecture','practices','integration','architecture-guide'):raise ValueError('Unknown code capability')
    if request.method=='POST':
        # Native updates can retain the imported runtime module. Refresh only at idle.
        if not runtime.ACTIVE and not runtime.PRACTICE_ACTIVE and not runtime.NEED_ACTIVE and not runtime.CODE_ACTIVE and not getattr(runtime,'UPDATE_ACTIVE',{}):
            import importlib
            importlib.reload(runtime)
        return web.json_response(await runtime.start_code(ctx,job_id,capability),status=202)
    value=await runtime.call(ctx,'v2_status',{'job_id':job_id,'channel':capability})
    value['active']=(await runtime.snapshot_target(ctx,job_id),capability) in getattr(runtime,'CODE_ACTIVE',{})
    if value.get('phase') in ('preparing','extracting','reviewing','checking','reconciling','reviewing-reconciliation') and not value['active']:value.update(phase='interrupted',error='Resume this capability to collect saved work.')
    return web.json_response(value)

async def agent_access(request,ctx):
    if request.get('app'):return web.json_response({'error':'Only the dashboard user can export a solution connection'},status=403)
    job_id=request.match_info['job']
    if request.method=='POST':
        body=await request.json()
        return web.json_response(await runtime.call(ctx,'agent_access_export',dict(job_id=job_id,gateway_url=str(request.url.origin()),solution_name=body.get('solution_name',''))))
    return web.json_response(await runtime.call(ctx,'agent_access_info',{'job_id':job_id}))


async def agent_gateway(request,ctx):
    job_id=request.match_info['job']
    if not await runtime.call(ctx,'agent_access_authorize',{'job_id':job_id,'token':request.headers.get('X-Onboarding-Solution-Key','')}):return web.json_response({'error':'Solution access refused'},status=403)
    body=await request.json();operation=body.get('operation')
    if operation=='analyze_need':return web.json_response(await runtime.start_agent_need(ctx,job_id,body),status=202)
    if operation=='scheduled_update':return web.json_response(await runtime.start_update(ctx,job_id,scheduled=True),status=202)
    if operation=='analysis_status':return web.json_response(await runtime.call(ctx,'agent_access_status',{'job_id':job_id,'request_id':body.get('request_id',''),'active':job_id in runtime.NEED_ACTIVE and runtime.AGENT_NEED_ACTIVE.get(job_id)==body.get('request_id')}))
    raise ValueError('Unknown solution agent operation')

def register_routes(ctx):
    if not hasattr(runtime,'UPDATE_ACTIVE') and not runtime.ACTIVE and not runtime.CODE_ACTIVE and not runtime.NEED_ACTIVE and not runtime.PRACTICE_ACTIVE:
        import importlib
        importlib.reload(runtime)
    runtime.RECOVERY_TASK=asyncio.get_running_loop().create_task(runtime.recover_v2(ctx))
    specs=[('GET','/health',health),('GET','/jobs',listing),('POST','/jobs',create),('GET','/jobs/{job}',get),('POST','/jobs/{job}/run',run),('POST','/jobs/{job}/revision',revision),('POST','/jobs/{job}/generate',generate),('GET','/jobs/{job}/artifact',artifact)]
    specs.append(('POST','/jobs/{job}/verify-tools',verify_tools))
    specs.extend([('GET','/jobs/{job}/knowledge-review',knowledge_review),('POST','/jobs/{job}/knowledge-review',knowledge_review)])
    specs.extend([('GET','/jobs/{job}/updates',updates),('POST','/jobs/{job}/updates',updates)])
    specs.extend([('GET','/jobs/{job}/agent-access',agent_access),('POST','/jobs/{job}/agent-access',agent_access),('POST','/jobs/{job}/agent',agent_gateway)])
    specs.extend([('POST','/jobs/{job}/history-query',history_query),('GET','/jobs/{job}/needs',needs),('POST','/jobs/{job}/needs',needs),('GET','/jobs/{job}/need-report',need_report)])
    specs.extend([('GET','/jobs/{job}/code/{capability}',code_capability),('POST','/jobs/{job}/code/{capability}',code_capability)])
    specs.extend([('POST','/jobs/{job}/practice-study',practice_study),('GET','/jobs/{job}/practice-study',practice_study),('GET','/jobs/{job}/practice-guide',practice_guide)])
    specs.extend([('POST','/jobs/{job}/adjudicate',adjudicate),('POST','/jobs/{job}/publish-provisional',publish_provisional),('GET','/jobs/{job}/report',provisional_report)])
    return [AppRoute(method,path,guarded(fn)) for method,path,fn in specs]
