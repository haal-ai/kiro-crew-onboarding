"""Native AppRoute/aiohttp integration harness, not a dashboard install."""
import asyncio
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from aiohttp import web
from aiohttp.test_utils import TestClient,TestServer
from backend.routes import register_routes
from backend import runtime

async def main():
    with tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parents[1]/'proof/runtime') as td:
        ctx=SimpleNamespace(data_dir=Path(td)); app=web.Application()
        for route in register_routes(ctx):
            async def handler(request,fn=route.handler):
                if request.headers.get('X-Test-User'): request['user']={'name':'isolated-test-user'}
                if request.headers.get('X-Test-App'): request['app']='isolated-app'
                return await fn(request,ctx)
            app.router.add_route(route.method,route.path,handler)
        async with TestClient(TestServer(app)) as client:
            assert (await client.get('/health')).status==401
            headers={'X-Test-User':'isolated-harness'}
            assert (await client.get('/health',headers=headers)).status==200
            source=str(Path(__file__).resolve().parents[1]/'skills/onboarding')
            response=await client.post('/jobs',json={'name':'Native harness','boundary':'App-owned skill documents','sources':[{'type':'local','location':source}]},headers=headers)
            assert response.status==200;job=(await response.json())['job'];identifier=job['id']
            from onboarding.common import write
            glossary=Path(job['workspace'])/'outputs/glossary.json'
            write(glossary,dict(entries=[dict(term='TEST',meaning='Original definition',source={'source_id':'fixture'},locator='row')]))
            original_glossary=glossary.read_bytes()
            review_path='/jobs/'+identifier+'/knowledge-review'
            catalog=await (await client.get(review_path,headers=headers)).json();entry=catalog['entries'][0]
            mutation=dict(kind='glossary',item_id=entry['id'],action='edit',changes={'meaning':'User definition'},base_sha256=entry['base_sha256'],revision=catalog['revision'])
            assert (await client.post(review_path,json=mutation)).status==401
            assert (await client.post(review_path,json=mutation,headers=dict(headers,**{'X-Test-App':'1'}))).status==403
            assert (await client.post(review_path,json=dict(mutation,actor='impersonated'),headers=headers)).status==400
            assert (await client.post(review_path,json=mutation,headers=headers)).status==200
            projected=await (await client.get(review_path+'?kind=glossary&view=published',headers=headers)).json()
            assert projected['entries'][0]['meaning']=='User definition'
            assert projected['entries'][0]['human_review']['actor']=='isolated-test-user'
            assert glossary.read_bytes()==original_glossary
            assert (await client.get('/jobs',headers=headers)).status==200
            await runtime.call(ctx,'event',{'job_id':identifier,'phase':'capture','message':'Interrupted fixture','progress':20,'status':'running'})
            response=await client.get('/jobs/'+identifier,headers=headers);assert (await response.json())['job']['status']=='interrupted'
            for path in ('../../app.json',str(Path.home()/'.kiro/crew/config.json')):
                response=await client.get('/jobs/'+identifier+'/artifact',params={'path':path},headers=headers);assert response.status==400
            ticks=0;stop=False
            async def heartbeat():
                nonlocal ticks
                while not stop: ticks+=1;await asyncio.sleep(.005)
            pulse=asyncio.create_task(heartbeat())
            result=await runtime.call(ctx,'capture_job',{'job_id':identifier});stop=True;await pulse
            assert len(result['records'])>=5 and ticks>1
            return {'status':'passed','scope':'Actual native route descriptors and app-local worker through isolated aiohttp server; no installed gateway registration','checks':['unauthenticated rejection','human-only knowledge corrections and authenticated actor attribution','immutable source and projected correction','job create/list/get persistence','interrupted task resume state','absolute/relative artifact traversal rejection','actual local capture off event loop'],'heartbeat_ticks_during_capture':ticks,'dashboard_installation_proven':False}

if __name__=='__main__':
    result=asyncio.run(main());path=Path(__file__).resolve().parents[1]/'proof/native-routes.json';path.write_text(json.dumps(result,indent=2)+'\n');print(json.dumps(result,indent=2))
