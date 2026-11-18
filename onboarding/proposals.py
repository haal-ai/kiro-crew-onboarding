"""Collect a completed app-owned analyst result; never grant filesystem tools."""
import fcntl
import json
import os
from pathlib import Path
import re
from .common import contained, digest, read, write, now

MAX_RESULT = 2_000_000

def collect(root, task, spawn_id, spawn_home=None, replay=False):
    root = Path(root).resolve()
    if not re.fullmatch(r'[a-f0-9]{16}', spawn_id): raise ValueError('Invalid spawn ID')
    output = contained(root, task['output'])
    if not output.is_relative_to(root/'proposals'): raise ValueError('Output is not an owned proposal')
    if output.exists() and not replay: return False
    home = Path(spawn_home) if spawn_home else Path(os.environ.get('KIROCREW_HOME', str(Path.home()/'.kiro/crew')))/'subagents'
    run = home/spawn_id
    state = read(run/'state.json')
    if not state.get('result_complete'): return False
    if state.get('error') or state.get('error_code'): raise ValueError('Analyst run failed; result not accepted')
    if state.get('app')!='onboarding' or state.get('agent')!='onboarding-analyst': raise ValueError('Result belongs to a different app or analyst')
    if json.loads(state['task']) != task: raise ValueError('Result belongs to a different task revision')
    for path, signature in task['input_hashes'].items():
        if digest(Path(path).read_bytes()) != signature: raise ValueError('Task inputs changed during analysis')
    path = run/'result.txt'
    if path.stat().st_size > MAX_RESULT: raise ValueError('Proposal result exceeds the size limit')
    raw = path.read_bytes()
    if replay:
        previous=read(root/'control/result-ingest'/(task['name']+'.json'))
        if previous['spawn_id']!=spawn_id or previous['result_sha256']!=digest(raw) or previous['task_sha256']!=digest(json.dumps(task,sort_keys=True).encode()):
            raise ValueError('Replay requires the unchanged authenticated result and task')
    matches = re.findall(r'<onboarding-proposal>\s*(.*?)\s*</onboarding-proposal>', raw.decode(), re.S)
    if len(matches)!=1: raise ValueError('Completed analyst did not return one proposal envelope')
    envelope = json.loads(matches[0])
    if envelope.get('task_name')!=task['name']: raise ValueError('Proposal names a different task')
    proposal = envelope.get('proposal')
    if not isinstance(proposal,dict): raise ValueError('Proposal must be a JSON object')
    for key, example in task['schema'].items():
        if key not in proposal or not isinstance(proposal[key],type(example)): raise ValueError('Proposal is missing required field/type: '+key)
    bindings=[]
    if task['name'].startswith(('intended_','repo_')):
        from .source_binding import bind
        proposal,bindings=bind(root,proposal,read(root/'evidence/capture.json'))
    from .claim_patch import materialize
    proposal,projection=materialize(root,task,proposal)
    if projection:
        from .evidence import verify_claims
        cap=read(root/'evidence/capture.json')
        check=verify_claims({c['id']:c for c in proposal['claims'] if c['id'] in projection['claim_ids']},root,cap['records'],cap['baselines'])
        if not check['passed']: raise ValueError('Claim projection source verification failed: '+str(check['errors']))
        projection['verified_citations']=check['verified_citations']
    output.parent.mkdir(parents=True,exist_ok=True)
    with output.with_suffix('.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        if output.exists() and not replay: return False
        if replay:
            from .jobs import preserve_input
            preserve_input(root,output)
            preserve_input(root,root/'control/result-ingest'/(task['name']+'.json'))
        write(output,proposal)
        write(root/'control/result-ingest'/(task['name']+'.json'),{'spawn_id':spawn_id,'task_sha256':digest(json.dumps(task,sort_keys=True).encode()),'result_sha256':digest(raw),'output_sha256':digest(output.read_bytes()),'recorded_at':now(),'contract':'completed-spawn-result-v1','projection':projection,'source_identity_bindings':bindings})
    return True
