"""One read-only publication policy for UI listings and downloads."""
from pathlib import Path
from .common import contained, read,digest

GRAPH_FILES = {'graph/graph.json', 'graph/snapshot.json', 'graph/registry.json','history/need-change.json'}
EVIDENCE_FILES = {'evidence/capture.json', 'evidence/sources.json', 'evidence/claims.json', 'evidence/space-index.json','evidence/supplemental-sources.json'}
HISTORY_FILES={'history/api-index.json','history/window.json','history/rate.json','history/jira-access.json','history/seed-receipt.json'}


def raw_registry(root):
    records=[];cap=root/'evidence/capture.json';index=root/'history/api-index.json'
    if cap.is_file():records+=read(cap).get('records',[])
    supplemental=root/'evidence/supplemental-sources.json'
    if supplemental.is_file():records+=read(supplemental).get('records',[])
    if index.is_file():records+=list(read(index).values())
    return {r['local_path']:r for r in records if isinstance(r,dict) and r.get('local_path')}

def artifact_path(root, value,registered_raw=None,verify_raw=True):
    root = Path(root).resolve()
    path = contained(root, value)
    relative = path.relative_to(root).as_posix()
    public = relative in GRAPH_FILES | EVIDENCE_FILES | HISTORY_FILES or any(path.is_relative_to(root/f) for f in ('outputs', 'guidance', 'receipts', 'graph/generated'))
    if not public and relative.startswith('evidence/raw/'):
        refs=raw_registry(root) if registered_raw is None else registered_raw
        public=relative in refs
        if public and verify_raw and refs[relative].get('sha256') and path.is_file() and digest(path.read_bytes())!=refs[relative]['sha256']:raise ValueError('Published evidence bytes changed')
    if not public: raise ValueError('Artifact outside published directories')
    if not path.is_file(): raise FileNotFoundError('Artifact missing')
    return path

def present(job):
    job = dict(job)
    root = Path(job['workspace'])
    candidates = set(GRAPH_FILES | EVIDENCE_FILES | HISTORY_FILES);refs=raw_registry(root)
    for folder in ('outputs', 'guidance', 'receipts', 'graph/generated'):
        candidates.update(str(p.relative_to(root)) for p in (root/folder).rglob('*') if p.is_file())
    candidates.update(refs)
    artifacts = []
    for value in sorted(candidates):
        try: path = artifact_path(root, value,registered_raw=refs,verify_raw=False)
        except (ValueError, FileNotFoundError): continue
        artifacts.append({'path': value, 'name': value})
    if job.get('status')=='blocked' and job.get('events'): job['error']=job['events'][-1]['message']
    job['artifacts'] = artifacts
    queue_path=root/'control/convergence-queue.json'
    if queue_path.is_file():
        queue=read(queue_path);names={t['name'] for t in queue['tasks']}
        collected=set(queue['collected']) & names
        report=root/'outputs/convergence-adjudications.json'
        proposals=read(report).get('proposed_claim_updates',[]) if report.is_file() else []
        job['convergence']=dict(total_tasks=len(names),collected_tasks=len(collected),pending_tasks=len(names-collected),proposed_claim_updates=len(proposals),diagnosis_is_acceptance=False)
    job['graph_ready'] = (root/'graph/graph.json').is_file()
    job['history_ready']=(root/'history/need-change.json').is_file()
    progress=root/'history/progress.json'
    job['history_progress']=read(progress) if progress.exists() else None
    activity=root/'history/activity.json';job['history_activity']=read(activity) if activity.exists() else None
    coverage=root/'outputs/history-coverage.json'
    job['history_coverage']=read(coverage) if coverage.exists() else None
    provisional=root/'outputs/provisional-current.json'
    job['provisional']=read(provisional) if provisional.is_file() else None
    job['provisional_ready']=bool(job['provisional'])
    study=root/'control/practice-study-status.json'
    job['practice_study']=read(study) if study.exists() else None
    if job['practice_study'] is not None:
        result=root/'outputs/practice-study-current.json'
        job['practice_study']['result']=read(result) if result.exists() else None
    return job
