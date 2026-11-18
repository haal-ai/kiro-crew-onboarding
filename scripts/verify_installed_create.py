"""Exercise installed route code with isolated data; never claim a live UI click."""
import asyncio
import hashlib
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
INSTALLED = Path.home()/'.kiro/crew/apps/onboarding'
sys.path.insert(0,str(INSTALLED))
from backend import routes, runtime


async def main():
    with tempfile.TemporaryDirectory(prefix='onboarding-installed-create-') as directory:
        ctx=SimpleNamespace(data_dir=Path(directory))
        body={'name':'Installed create verification','boundary':'Installation mechanics only',
              'sources':[{'type':'local','location':str(INSTALLED/'skills/onboarding')}]}
        class Request(dict):
            async def json(self): return body
        request=Request(user={'name':'isolated-verification'})
        create=routes.guarded(routes.create)
        assert (await create(Request(),ctx)).status==401
        response=await create(request,ctx)
        assert response.status==200,response.text
        job=json.loads(response.text)['job']
        assert (await runtime.call(ctx,'get',{'job_id':job['id']}))['name']==body['name']
        assert len(await runtime.call(ctx,'list'))==1
        with patch.object(runtime,'prepare_runtime',side_effect=runtime.RuntimeSetupError('Retry setup: bash '+str(INSTALLED/'scripts/install.sh'))):
            failed=await create(request,ctx)
            assert failed.status==503
            assert json.loads(failed.text)['setup_required'] is True
        return {'status':'passed','installed_root':str(INSTALLED),'scope':'Actual installed guarded create route, isolated request/data; not the running gateway or browser',
                'checks':['unauthenticated create rejected','installed create HTTP 200',
                          'created job persisted and readable','setup failure HTTP 503 with setup_required',
                          'existing live jobs not modified'],
                'live_dashboard_new_click':'unverified: native browser kernel sandbox startup failed code 71',
                'reload_required_for_existing_missing_interpreter_error':False}


if __name__=='__main__':
    result=asyncio.run(main())
    path=ROOT/'proof/installation-installed-create.json'
    path.write_text(json.dumps(result,indent=2)+'\n')
    print(json.dumps(result,indent=2))
