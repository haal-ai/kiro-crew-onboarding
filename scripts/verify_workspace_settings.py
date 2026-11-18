"""Isolated native HTTP settings contract, no production data or remote reads."""
import asyncio
import json
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from aiohttp import web
from aiohttp.test_utils import TestClient,TestServer
from backend import runtime
from backend.routes import guarded,updates


async def main():
    with tempfile.TemporaryDirectory(prefix='onboarding-settings-') as td:
        ctx=SimpleNamespace(data_dir=Path(td))
        job=await runtime.call(ctx,'create',dict(name='Another solution',boundary='Fixture only',sources=[dict(type='git',location='https://github.com/example/service')]))
        app=web.Application()
        async def handler(request):
            if request.headers.get('X-Test-User'):request['user']='test-user'
            if request.headers.get('X-Test-App'):request['app']='test-app'
            return await guarded(updates)(request,ctx)
        app.router.add_route('*','/jobs/{job}/updates',handler)
        url='/jobs/'+job['id']+'/updates';headers={'X-Test-User':'1'}
        body=dict(action='settings',history_months=24,code_dfd=True)
        with patch.object(runtime,'RECOVERY_TASK',True,create=True):
            async with TestClient(TestServer(app)) as client:
                assert (await client.get(url)).status==401
                state=await (await client.get(url,headers=headers)).json()
                assert state['settings']['history_months']==12 and not state['settings']['code_dfd']
                assert (await client.post(url,json=body,headers=dict(headers,**{'X-Test-App':'1'}))).status==403
                for invalid in (0,121,1.5,True):assert (await client.post(url,json=dict(body,history_months=invalid),headers=headers)).status==400
                assert (await client.post(url,json=dict(body,extra='no'),headers=headers)).status==400
                response=await client.post(url,json=body,headers=headers)
                assert response.status==200,await response.text()
                state=await (await client.get(url,headers=headers)).json()
                assert state['settings']['history_months']==24 and state['settings']['code_dfd']
                with patch.dict(runtime.UPDATE_ACTIVE,{job['id']:True}):
                    assert (await client.post(url,json=dict(body,code_dfd=False),headers=headers)).status==400
                with patch.dict(runtime.CODE_ACTIVE,{(job['id'],'architecture'):True}):
                    assert (await client.post(url,json=dict(body,code_dfd=False),headers=headers)).status==400
    return dict(status='passed',checks=['authenticated human-only save','integer bounds and unknown fields','persistent settings on existing workspace','active update and extraction locks'],production_data_changed=False)


if __name__=='__main__':print(json.dumps(asyncio.run(main()),indent=2))
