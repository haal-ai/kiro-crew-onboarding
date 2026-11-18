"""Exercise native update routes and CronSDK against a temporary, unstarted store.

Run with Crew's existing interpreter after installing this app. No production
schedule is created or run, and no source repositories are refreshed.
"""
import asyncio
import json
import tempfile
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from aiohttp import web
from aiohttp.test_utils import TestClient,TestServer
from kiro_crew.cron import CronService
from kiro_crew.apps.cron_sdk import CronSDK
from kiro_crew.sel import SecurityEventLog
from backend import runtime
from backend.routes import guarded,updates


async def main():
    installed=Path.home()/'.kiro/crew/apps/onboarding'
    with tempfile.TemporaryDirectory(prefix='onboarding-update-test-') as td:
        # Native SDK mutation audit records also belong in the isolated fixture.
        await asyncio.to_thread(SecurityEventLog,base_dir=Path(td)/'audit')
        # Never start the timer: even the enabled-state test cannot dispatch work.
        service=await asyncio.to_thread(CronService,base_dir=Path(td)/'cron')
        ctx=SimpleNamespace(data_dir=Path(td)/'data',cron=CronSDK('onboarding',service))
        job=await runtime.call(ctx,'create',dict(name='Isolated update routes',boundary='Fixture only',sources=[dict(type='local',location=str(installed/'skills/onboarding'))]))
        app=web.Application()
        async def handler(request):
            if request.headers.get('X-Test-User'):request['user']='isolated-test-user'
            if request.headers.get('X-Test-App'):request['app']='isolated-app'
            return await guarded(updates)(request,ctx)
        app.router.add_route('*','/jobs/{job}/updates',handler)
        headers={'X-Test-User':'1'};url='/jobs/'+job['id']+'/updates'
        with patch.object(runtime,'ROOT',installed),patch.object(runtime,'RECOVERY_TASK',True,create=True):
            async with TestClient(TestServer(app)) as client:
                assert (await client.get(url)).status==401
                value=await (await client.get(url,headers=headers)).json()
                assert value['schedule']['enabled'] is False and value['schedule']['cron_expr']=='0 3 * * *'
                body=dict(action='schedule',enabled=True,cron_expr='0 3 * * *',timezone='Europe/Paris')
                assert (await client.post(url,json=body,headers=dict(headers,**{'X-Test-App':'1'}))).status==403
                invalid=await client.post(url,json=dict(body,cron_expr='invalid'),headers=headers)
                assert invalid.status==400,await invalid.text()
                response=await client.post(url,json=body,headers=headers)
                assert response.status==200,await response.text()
                saved=await response.json();identifier=saved['cron_id']
                owned=await asyncio.to_thread(ctx.cron.list_jobs)
                assert len(owned)==1 and owned[0].id==identifier and owned[0].enabled
                assert owned[0].created_by=='app:onboarding'
                response=await client.post(url,json=dict(body,cron_expr='0 4 * * *'),headers=headers)
                assert response.status==200,await response.text()
                assert (await response.json())['cron_id']==identifier
                response=await client.post(url,json=dict(body,enabled=False),headers=headers)
                assert response.status==200,await response.text()
                assert (await response.json())['enabled'] is False
                owned=await asyncio.to_thread(ctx.cron.list_jobs)
                assert len(owned)==1 and not owned[0].enabled
                # TemporaryDirectory removes this private, never-started store.
                # Native deletion also consults the user's global vault grant
                # epochs; deletion is not part of the app's scheduling feature.
    return dict(status='passed',checks=['authenticated user-only schedule changes','daily off-by-default configuration','native cron validation','app-owned script registration','update existing schedule without duplication','disable schedule'],production_schedules_changed=False,timer_started=False)


if __name__=='__main__':print(json.dumps(asyncio.run(main()),indent=2))
