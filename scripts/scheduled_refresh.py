"""Native CronSDK callback: dispatch once and let the app own durable work."""
import json
import subprocess
from pathlib import Path


def run(ctx):
    arguments=json.loads(ctx.message);app=Path(__file__).resolve().parents[1]
    result=subprocess.run([str(app/'.venv/bin/python'),str(app/'scripts/request_update.py'),'--job-id',arguments['job_id'],'--data-dir',arguments['data_dir'],'--gateway-url',arguments['gateway_url']],capture_output=True,text=True,timeout=75)
    if result.returncode:raise RuntimeError('Scheduled onboarding update could not be dispatched; check the app runtime and saved update status.')
