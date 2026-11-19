"""Current native receipts and narrowly pinned historical completion evidence."""
import json
from pathlib import Path
import re
from .common import digest, read
from .data_binding import is_adopted_workspace, settings, adopted_root, _plain_absolute


def receipt(root, name, *, write=False):
    root = Path(root)
    if not re.fullmatch(r'[a-z0-9_]+', name): raise ValueError('Invalid native receipt name')
    legacy = root/'control/agent-runs'/(name+'.json')
    if not is_adopted_workspace(root): return legacy
    current = root/'control/current-native-runs'/(name+'.json')
    return current if write or current.exists() else legacy


def receipts(root):
    root = Path(root)
    paths = {p.name:p for p in (root/'control/agent-runs').glob('*.json')}
    if is_adopted_workspace(root): paths.update({p.name:p for p in (root/'control/current-native-runs').glob('*.json')})
    return list(paths.values())


def is_historical(root, path):
    return is_adopted_workspace(root) and Path(path).parent == Path(root)/'control/agent-runs'


def historical_completion(root, task, spawn_id, state_path, allow_archived_inputs=False):
    """Verify exact private proof; this never changes native ownership or state."""
    root=Path(root)
    if not is_adopted_workspace(root):return False
    config=settings()
    if not config.get('historical_proof_file'):raise ValueError('Historical completion proof is required')
    try:
        proof=read(_plain_absolute(config['historical_proof_file']))
        if proof['schema']!=1 or proof['data_root']!=str(adopted_root()):raise ValueError
        if not config.get('legacy_source_app') or proof['source_app']!=config['legacy_source_app'] or proof['source_app']=='onboarding':raise ValueError
        if proof.get('completion_contract')!='kirocrew-result-whole-v1':raise ValueError
        settlement=proof['owner_settlement']
        settled_raw=_plain_absolute(settlement['record_file']).read_bytes();settled=json.loads(settled_raw)
        if digest(settled_raw)!=settlement['record_sha256'] or settled.get('schema')!=1 or settled.get('status')!='verified':raise ValueError
        if settlement.get('source_app')!=proof['source_app'] or settled.get('source_app')!=proof['source_app']:raise ValueError
        if settlement.get('old_identity_disabled') is not True or settled.get('old_identity_disabled') is not True:raise ValueError
        if settlement.get('active_native_runs')!=0 or any(settled.get(k)!=0 for k in ('active_native_runs','queued_native_runs','old_app_cron_count')):raise ValueError
        job=proof['jobs'][root.name]
        if job['workspace']!=str(root):raise ValueError
        native=job['native_runs'].get(spawn_id)
        # Excluded historical evidence is not trusted, continued, or silently repaired.
        if not native or task['name'] not in native.get('bindings',{}):return False
        pinned=native['bindings'][task['name']]
        state_path=Path(state_path);raw=state_path.read_bytes();state=json.loads(raw)
        task_path=root/'control/tasks'/(task['name']+'.json')
        old_receipt=root/'control/agent-runs'/(task['name']+'.json')
        if state.get('app')!=proof['source_app'] or state.get('agent')!='onboarding-analyst':raise ValueError
        # Whole saved results are durable; this host contract leaves status unchanged.
        if state.get('result_complete') is not True or state.get('error') or state.get('error_code'):raise ValueError
        if json.loads(state['task'])!=task or read(task_path)!=task:raise ValueError
        if native['state_sha256']!=digest(raw) or native['result_sha256']!=digest(state_path.with_name('result.txt').read_bytes()):raise ValueError
        task_sha=digest(task_path.read_bytes());output_sha=digest(Path(task['output']).read_bytes())
        if pinned.get('task_sha256')!=task_sha or pinned.get('receipt_sha256')!=digest(old_receipt.read_bytes()) or pinned.get('output_sha256')!=output_sha:raise ValueError
        prior=read(old_receipt)
        if prior.get('state')!='completed' or prior.get('spawn_id')!=spawn_id or prior.get('task_sha256')!=task_sha or prior.get('output_sha256')!=output_sha:raise ValueError
        ingest_raw=(root/'control/result-ingest'/(task['name']+'.json')).read_bytes();ingest=json.loads(ingest_raw)
        if pinned.get('ingest_sha256')!=digest(ingest_raw):raise ValueError
        if ingest.get('contract')!='completed-spawn-result-v1' or ingest.get('spawn_id')!=spawn_id or ingest.get('task_sha256')!=digest(json.dumps(task,sort_keys=True).encode()) or ingest.get('result_sha256')!=native['result_sha256'] or ingest.get('output_sha256')!=output_sha:raise ValueError
        for location,signature in task.get('input_hashes',{}).items():
            source=Path(location)
            if source.is_file() and digest(source.read_bytes())==signature:continue
            archive=root/'control/input-history'/signature
            if not allow_archived_inputs or not archive.is_file() or digest(archive.read_bytes())!=signature:raise ValueError
        return True
    except (OSError,ValueError,KeyError,TypeError):
        raise ValueError('Historical native completion proof does not match retained evidence') from None


def validate_owner(root, task, spawn_id, state_path, allow_archived_inputs=False):
    state = read(state_path)
    if state.get('app') == 'onboarding' and state.get('agent') == 'onboarding-analyst': return
    if historical_completion(root,task,spawn_id,state_path,allow_archived_inputs=allow_archived_inputs): return
    raise ValueError('Result belongs to a different app or analyst')

from contextlib import contextmanager


def _sync_directory(path):
    """Commit directory entries on supported POSIX hosts; never ignore failure."""
    import os
    if os.name!='posix':raise OSError('Durable native dispatch requires POSIX directory synchronization')
    descriptor=os.open(path,os.O_RDONLY|getattr(os,'O_DIRECTORY',0))
    try:os.fsync(descriptor)
    finally:os.close(descriptor)


def _atomic_write(path,raw):
    import os
    import tempfile
    missing=[];parent=path.parent
    while not parent.exists():
        missing.append(parent);parent=parent.parent
    path.parent.mkdir(parents=True,exist_ok=True)
    # Persist newly created directory links before any dispatch intent can commit.
    for created in reversed(missing):
        _sync_directory(created.parent)
        _sync_directory(created)
    fd,temporary=tempfile.mkstemp(prefix='.native-',dir=path.parent)
    try:
        with os.fdopen(fd,'wb') as stream:
            stream.write(raw);stream.flush();os.fsync(stream.fileno())
        os.replace(temporary,path)
        _sync_directory(path.parent)
    finally:
        if os.path.exists(temporary):os.unlink(temporary)


class DispatchHandoff:
    def __init__(self,path=None,value=None):self.path=path;self.value=value or {}
    def _save(self):
        if self.path:_atomic_write(self.path,json.dumps(self.value,sort_keys=True).encode())
    def dispatching(self):
        self.value['phase']='dispatching';self._save()
    def accepted(self,sid):
        if not isinstance(sid,str) or not re.fullmatch('[a-f0-9]{16}',sid):raise ValueError('Native dispatch returned an invalid identity')
        self.value.update(phase='accepted',spawn_id=sid);self._save()
    def bound(self):self.value['phase']='bound';self._save()


def dispatch_path(root,task):return Path(root)/'control/current-native-dispatch'/(task['name']+'.json')


def recover_dispatch(data,job_id,task):
    """Repair only a known accepted new-ID dispatch; ambiguity never starts another."""
    import os
    from . import jobs
    root,_=jobs.job_root(data,job_id)
    if not is_adopted_workspace(root):return None
    path=dispatch_path(root,task)
    if not path.exists():return None
    value=read(path)
    if value.get('task_sha256')!=digest((root/'control/tasks'/(task['name']+'.json')).read_bytes()):raise ValueError('Native dispatch task changed; owner review is required')
    if value.get('phase') in ('rolled-back','prepared'):return None
    if value.get('phase') not in ('accepted','bound'):raise ValueError('Native dispatch acceptance is unknown; owner review is required before retry')
    sid=value.get('spawn_id')
    if not isinstance(sid,str) or not re.fullmatch('[a-f0-9]{16}',sid):raise ValueError('Native dispatch identity is missing')
    home=Path(os.environ.get('KIROCREW_HOME',str(Path.home()/'.kiro/crew')))/'subagents'
    state=read(home/sid/'state.json')
    if state.get('app')!='onboarding' or state.get('agent')!='onboarding-analyst' or json.loads(state.get('task','null'))!=task:
        raise ValueError('Recovered dispatch is not this app and exact task')
    return sid


@contextmanager
def fresh_execution(data, job_id, task):
    """Archive old working results and durably distinguish rejection from acceptance."""
    import fcntl
    from . import jobs
    from .data_binding import require_unpaused
    require_unpaused()
    root,_=jobs.job_root(data,job_id)
    historical=root/'control/agent-runs'/(task['name']+'.json')
    current=receipt(root,task['name'],write=True)
    if not is_adopted_workspace(root) or current.exists() or not historical.exists():
        yield DispatchHandoff()
        return
    saved=root/'control/tasks'/(task['name']+'.json')
    if read(saved)!=task:raise ValueError('Fresh execution requires the exact saved task')
    lock_path=root/'control'/('native-migration-'+task['name']+'.lock')
    with lock_path.open('a') as lock:
        try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:raise ValueError('This task already has a migration handoff') from None
        if current.exists():raise ValueError('This task acquired a current native identity; retry its saved run')
        journal=dispatch_path(root,task)
        if journal.exists() and read(journal).get('phase') not in ('prepared','rolled-back'):
            raise ValueError('Prior native dispatch needs binding or owner review; no second run was started')
        jobs.preserve_input(root,saved)
        folder=root/'control/native-migration-history'/digest(historical.read_bytes()+saved.read_bytes())
        sources={'task':saved,'receipt':historical,'proposal':Path(task['output']),'ingest':root/'control/result-ingest'/(task['name']+'.json')}
        for label,source in sources.items():
            if not source.is_file():continue
            target=folder/(label+'.json');raw=source.read_bytes()
            if target.exists() and target.read_bytes()!=raw:raise ValueError('Historical execution archive collision')
            if not target.exists():_atomic_write(target,raw)
        handoff=DispatchHandoff(journal,dict(phase='prepared',task_sha256=digest(saved.read_bytes()),archive=str(folder.relative_to(root))))
        handoff._save();removed=[]
        try:
            for label in ('proposal','ingest'):
                if sources[label].is_file():sources[label].unlink();removed.append(label)
            yield handoff
            if handoff.value.get('phase') not in ('bound',):raise RuntimeError('Native dispatch binding is not confirmed')
        except BaseException:
            if handoff.value.get('phase')=='prepared':
                for label in removed:
                    source=sources[label];prior=(folder/(label+'.json')).read_bytes()
                    if source.exists() and source.read_bytes()!=prior:raise RuntimeError('Native handoff rollback needs owner review') from None
                    if not source.exists():_atomic_write(source,prior)
                handoff.value['phase']='rolled-back';handoff._save()
            # dispatching means acceptance is unknown; accepted means an ID is durable.
            # Neither state may restore an old proposal or issue a duplicate dispatch.
            raise

def retire_completed_dispatch(root,task):
    """Retire one verified bound journal before an explicit saved-task revision."""
    import fcntl
    import os
    root=Path(root)
    if not is_adopted_workspace(root):return
    journal=dispatch_path(root,task)
    if not journal.exists():return
    value=read(journal)
    if value.get('phase')!='bound':raise ValueError('Unsettled native dispatch blocks task revision; owner review is required')
    lock_path=root/'control'/('native-migration-'+task['name']+'.lock')
    with lock_path.open('a') as lock:
        try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:raise ValueError('Native dispatch handoff blocks task revision') from None
        raw=journal.read_bytes();value=json.loads(raw)
        current=receipt(root,task['name'],write=True)
        saved=root/'control/tasks'/(task['name']+'.json')
        if value.get('phase')!='bound' or not current.is_file() or read(saved)!=task:raise ValueError('Unsettled native dispatch blocks task revision')
        run=read(current);task_sha=digest(saved.read_bytes());sid=value.get('spawn_id')
        if run.get('state')!='completed' or run.get('spawn_id')!=sid or run.get('task_sha256')!=task_sha or value.get('task_sha256')!=task_sha:raise ValueError('Only a verified completed current dispatch permits task revision')
        if not isinstance(sid,str) or not re.fullmatch('[a-f0-9]{16}',sid):raise ValueError('Completed dispatch identity is invalid')
        home=Path(os.environ.get('KIROCREW_HOME',str(Path.home()/'.kiro/crew')))/'subagents'
        state=read(home/sid/'state.json')
        if state.get('app')!='onboarding' or state.get('agent')!='onboarding-analyst' or state.get('result_complete') is not True or state.get('error') or state.get('error_code') or json.loads(state.get('task','null'))!=task:raise ValueError('Task revision requires exact completed current-app execution')
        output_sha=digest(Path(task['output']).read_bytes())
        ingest=read(root/'control/result-ingest'/(task['name']+'.json'))
        if run.get('output_sha256')!=output_sha or ingest.get('contract')!='completed-spawn-result-v1' or ingest.get('spawn_id')!=sid or ingest.get('task_sha256')!=digest(json.dumps(task,sort_keys=True).encode()) or ingest.get('output_sha256')!=output_sha or ingest.get('result_sha256')!=digest((home/sid/'result.txt').read_bytes()):raise ValueError('Completed dispatch evidence changed; task revision is blocked')
        archive=root/'control/native-dispatch-history'/(digest(raw)+'.json')
        if archive.exists() and archive.read_bytes()!=raw:raise ValueError('Native dispatch journal archive collision')
        if not archive.exists():_atomic_write(archive,raw)
        journal.unlink()
        _sync_directory(journal.parent)
