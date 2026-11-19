"""Recover only native app-owned task identities; never invent completion."""
from . import native_runs
import json
import os
import re
from pathlib import Path
from . import jobs
from .common import read,digest


def find_run(data,job_id,task):
    root,_=jobs.job_root(data,job_id)
    if not re.fullmatch('[a-z0-9_]+',task['name']) or read(root/'control/tasks'/(task['name']+'.json'))!=task:raise ValueError('Recovery requires the exact saved task')
    if Path(task['output']).parent!=root/'proposals':raise ValueError('Recovery task is outside this job')
    receipt=native_runs.receipt(root,task['name'])
    if receipt.exists():
        if native_runs.is_historical(root,receipt):return {'spawn_id':None}
        if read(receipt)['task_sha256']!=digest((root/'control/tasks'/(task['name']+'.json')).read_bytes()):raise ValueError('Recovery receipt names a different task revision')
        return {'spawn_id':read(receipt)['spawn_id']}
    home=Path(os.environ.get('KIROCREW_HOME',str(Path.home()/'.kiro/crew')))/'subagents';matches=[]
    for path in home.glob('*/state.json'):
        try:
            state=read(path)
            if state.get('app')!='onboarding' or state.get('agent')!='onboarding-analyst' or state.get('error') or state.get('error_code'):continue
            if re.fullmatch('[a-f0-9]{16}',path.parent.name) and json.loads(state.get('task','null'))==task:matches.append((state.get('started') or 0,path.parent.name))
        except (OSError,ValueError,TypeError):continue
    if not matches:return {'spawn_id':None}
    sid=sorted(matches)[0][1]
    # Completion still requires authenticated proposal collection and hashing.
    from .review import record_run
    record_run(data,job_id,task['name'],sid,'running')
    return dict(spawn_id=sid,recovered_native_identity=True)


def pending(data):
    result=[]
    for job in jobs.list_jobs(data):
        if job.get('update'):continue
        if job.get('config',{}).get('workflow')!='history-v2':continue
        root=Path(job['workspace']);item=dict(job_id=job['id'],history=job['status'] in ('running','queued'),code=[],need=None)
        published_root=jobs.knowledge_root(data,job['id'])[0]
        for channel in ('architecture','practices','integration','architecture-guide'):
            path=published_root/'control'/('v2-'+channel+'-status.json')
            if path.exists() and read(path).get('phase') in ('preparing','extracting','reviewing','checking','reconciling','reviewing-reconciliation'):item['code'].append(channel)
        path=root/'control/v2-need-status.json'
        if path.exists():
            status=read(path)
            if status.get('phase') in ('capturing-evidence','investigating','reviewing'):
                if status.get('agent_request_id'):item['agent_request_id']=status['agent_request_id']
                if status.get('input'):item['need']=status['input']
                elif status.get('id'):
                    packet_path=root/'control/needs'/status['id']/'evidence.json'
                    if packet_path.exists():
                        packet=read(packet_path);item['need']=dict(text=packet['need'],kind=packet['input_kind'],fictitious=packet['fictitious'],spec_check=bool(packet.get('spec_check',False)))
        if item['history'] or item['code'] or item['need']:result.append(item)
    return result
