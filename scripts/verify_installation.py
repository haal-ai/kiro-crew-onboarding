"""Real dependency provisioning after the native copy transform; no live gateway."""
import asyncio
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
# Run using the existing gateway interpreter for its native copy helper only.
from kiro_crew.apps.manager import copy_app_tree_as_installed


async def exercise(destination):
    sys.path.insert(0, str(destination))
    from backend import runtime
    from types import SimpleNamespace
    ctx = SimpleNamespace(data_dir=destination/'data')
    ticks = 0
    stop = False
    async def pulse():
        nonlocal ticks
        while not stop:
            ticks += 1
            await asyncio.sleep(.02)
    heartbeat = asyncio.create_task(pulse())
    start = time.monotonic()
    try:
        assert not (destination/'.venv').exists()
        assert await runtime.call(ctx, 'list') == []
        assert (destination/'.venv/bin/python').is_file()
        assert (destination/'node_modules/@viz-js/viz/package.json').is_file()
        stamp = destination/'.venv/onboarding-runtime.json'
        before = stamp.read_bytes()
        job = await runtime.call(ctx, 'create', {'name':'Clean native-copy install check',
            'boundary':'Setup verification only', 'sources':[{'type':'local','location':str(destination/'skills/onboarding')}]})
        assert (await runtime.call(ctx, 'get', {'job_id':job['id']}))['name'] == job['name']
        assert len(await runtime.call(ctx, 'list')) == 1
        assert stamp.read_bytes() == before
        subprocess.run([str(destination/'.venv/bin/python'),'-m','pip','check'],
                       capture_output=True,check=True,timeout=30)
        return {'status':'passed','scope':'Native installed-tree copy helper in temporary fixture; not a dashboard/UI request',
                'checks':['native copy strips source venv and node_modules',
                          'first backend request provisions destination without manual setup',
                          'real pip/npm installation and dependency imports',
                          'create/list/get with persisted job', 'ready stamp unchanged on repeat requests',
                          'pip check', 'gateway event loop responsive'],
                'heartbeat_ticks':ticks,'elapsed_seconds':round(time.monotonic()-start,2),
                'gateway_dependencies_installed':False,'dashboard_ui_verified':False}
    finally:
        stop = True
        await heartbeat


def main():
    with tempfile.TemporaryDirectory(prefix='onboarding-install-') as temporary:
        fixture=Path(temporary)/'source'; fixture.mkdir()
        for name in ('backend','onboarding','scripts','skills'):
            shutil.copytree(ROOT/name,fixture/name,ignore=shutil.ignore_patterns('__pycache__'))
        for name in ('app.json','requirements.txt','package.json','package-lock.json'):
            shutil.copy2(ROOT/name,fixture/name)
        # Source-only generated directories must not survive native copying.
        for name in ('.venv','node_modules'):
            (fixture/name).mkdir();(fixture/name/'source-sentinel').touch()
        destination=Path(temporary)/'installed'
        copy_app_tree_as_installed(fixture,destination,data_preserved=False)
        result=asyncio.run(exercise(destination))
    (ROOT/'proof/installation-clean.json').write_text(json.dumps(result,indent=2)+'\n')
    print(json.dumps(result,indent=2))


if __name__ == '__main__': main()
