"""New bounded analysis jobs reuse verified capture, never rejected proposals."""
import copy
import fcntl
import shutil
import subprocess
from pathlib import Path
from . import jobs
from .common import read, write, digest, contained, now
from .triage import classify


def fingerprint():
    root=Path(__file__).resolve().parents[1]
    paths=sorted(p for folder in ('onboarding','backend','agents') for p in (root/folder).rglob('*') if p.suffix in ('.py','.json'))
    return digest(''.join(str(p.relative_to(root))+digest(p.read_bytes()) for p in paths).encode())


def inventory(root):
    return {str(p.relative_to(root)):digest(p.read_bytes()) for folder in ('control','evidence','outputs','proposals','graph') for p in (root/folder).rglob('*') if p.is_file()}


def verify_capture(root,cap):
    for record in cap['records']:
        if digest(contained(root,record['local_path']).read_bytes())!=record['sha256']:
            raise ValueError('Captured document hash mismatch: '+record['local_path'])
    checks=[]
    for repo,baseline in cap['baselines'].items():
        path=contained(root,baseline['local_path'])
        def git(*args):
            return subprocess.run(['git','-C',str(path),*args],check=True,capture_output=True,text=True,timeout=60).stdout.strip()
        if git('rev-parse','HEAD')!=baseline['commit']: raise ValueError('Pinned repository HEAD changed')
        if git('status','--porcelain','--untracked-files=no'): raise ValueError('Pinned repository worktree changed')
        gitlinks=[line.split('\t',1)[1] for line in git('ls-tree','-r','HEAD').splitlines() if line.startswith('160000 ')]
        checks.append({'repository':repo,'commit':baseline['commit'],'unmaterialized_gitlinks':gitlinks,'baseline_verified':True})
    return checks


def create(data,job_id):
    data=Path(data);lock_path=data/'revision.lock'
    lock_path.parent.mkdir(parents=True,exist_ok=True)
    with lock_path.open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        parent_root,parent=jobs.job_root(data,job_id)
        if parent['status'] not in ('blocked','interrupted') or (parent_root/'graph/snapshot.json').exists():
            raise ValueError('Revision requires an unaccepted, stopped analysis job')
        signature=fingerprint()
        # A double click/resume never silently creates another repair allowance.
        for existing in jobs.list_jobs(data):
            revision=existing.get('revision',{})
            if revision.get('parent_job_id')==job_id and revision.get('analysis_fingerprint')==signature:
                return existing
        cap=read(parent_root/'evidence/capture.json')
        checks=verify_capture(parent_root,cap);before=inventory(parent_root)
        job=jobs.create(data,dict(name=parent['name']+' / re-analysis',boundary=parent['boundary'],sources=parent['sources'],**parent.get('config',{})))
        root=Path(job['workspace'])
        # create() assigns intake IDs; preserve the original source identities/order.
        job.update(sources=copy.deepcopy(parent['sources']),gaps=copy.deepcopy(parent['gaps']),limitations=copy.deepcopy(parent['limitations']))
        job['revision']={'parent_job_id':job_id,'analysis_fingerprint':signature,'created_at':now(),'repair_limit':2,'capture_reused':True,'status':'preparing'}
        jobs.save(data,job);write(root/'control/job.json',job)
        try:
            shutil.copytree(parent_root/'evidence',root/'evidence')
            for baseline in cap['baselines'].values():
                source=contained(parent_root,baseline['local_path']);dest=contained(root,baseline['local_path'])
                dest.parent.mkdir(parents=True,exist_ok=True);shutil.copytree(source,dest,symlinks=True)
            verify_capture(root,cap)
            cap['triage']=[classify(r,root) for r in cap['records']]
            write(root/'evidence/capture.json',cap);write(root/'evidence/space-index.json',cap['triage'])
            for check in checks:
                if check['unmaterialized_gitlinks']:
                    job['gaps'].append({'owner':'solution-owner','impact':'Unmaterialized pinned gitlinks in '+check['repository'],'next_evidence':'Approve and capture the exact nested repository baselines before asserting their implementation','paths':check['unmaterialized_gitlinks']})
            if inventory(parent_root)!=before: raise ValueError('Original analysis changed during revision copy')
            receipt={'parent_job_id':job_id,'revision_job_id':job['id'],'analysis_fingerprint':signature,'original_files':before,'repository_checks':checks,'documents_verified':len(cap['records']),'original_unchanged':True,'proposals_reused':False,'accepted_snapshot_reused':False,'repair_limit':2,'created_at':now()}
            write(root/'control/revision.json',receipt)
            job['revision']['status']='ready';jobs.save(data,job);write(root/'control/job.json',job)
            jobs.event(data,job,'revision','Verified immutable capture copied; fresh extraction and independent review required',25,'draft')
            return job
        except Exception as exc:
            jobs.event(data,job,'revision-failed',str(exc)[:500],0,'blocked')
            raise
