"""Incremental, staged solution snapshots; publication never overwrites a prior run."""
import copy
import fcntl
import json
import shutil
from pathlib import Path
from . import jobs
from .common import read,write,contained,digest,now,command


def status(data,job_id):
    owner,_=jobs.job_root(data,job_id);root,job=jobs.knowledge_root(data,job_id)
    state=read(owner/'control/update-state.json') if (owner/'control/update-state.json').exists() else dict(phase='not-started')
    coverage=root/'outputs/history-coverage.json'
    report=read(coverage) if coverage.exists() else {}
    state.update(last_successful_until=report.get('window',{}).get('until') if report.get('coverage_complete') else None,current_snapshot_job_id=job.get('knowledge_snapshot_job_id',job_id))
    return state


def record(data,job_id,**values):
    owner,_=jobs.job_root(data,job_id);path=owner/'control/update-state.json'
    state=read(path) if path.exists() else {};state.update(values,updated_at=now());write(path,state);return state


def schedule(data,job_id,value=None):
    owner,_=jobs.job_root(data,job_id);path=owner/'control/update-schedule.json'
    if value is not None:write(path,value)
    return read(path) if path.exists() else dict(enabled=False,cron_expr='0 3 * * *',timezone='UTC',cron_id=None)


def settings(data,job_id,value=None):
    """Mutable workspace preferences, separate from immutable analysis snapshots."""
    owner,base=jobs.job_root(data,job_id)
    if base.get('update'):raise ValueError('Configure the owning workspace, not an update snapshot')
    path=owner/'control/workspace-settings.json'
    with (owner/'control/update.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        root,current=jobs.knowledge_root(data,job_id)
        option=root/'control/code-dfd-option.json'
        enabled=read(option)['enabled'] if option.exists() else current['config'].get('code_dfd',False)
        saved=read(path) if path.exists() else dict(history_months=current['config'].get('history_months',12),code_dfd=enabled)
        if value is not None:
            if set(value)!={'history_months','code_dfd'}:raise ValueError('Provide history_months and code_dfd only')
            if type(value['history_months']) is not int or not 1<=value['history_months']<=120:raise ValueError('History depth must be one to 120 months')
            if type(value['code_dfd']) is not bool:raise ValueError('Code DFD option must be boolean')
            state=status(data,job_id)
            if state.get('candidate_job_id') and state.get('phase')!='completed':raise ValueError('Finish or resume the current update before changing settings')
            if base.get('status')=='running':raise ValueError('Finish the initial analysis before changing settings')
            saved=dict(value,updated_at=now());write(path,saved)
            if not (root/'outputs/history-coverage.json').exists():
                base['config'].update(value);jobs.save(data,base)
        coverage=root/'outputs/history-coverage.json'
        period=read(coverage).get('window',{}).get('depth_months') if coverage.exists() else None
        return dict(saved,analyzed_history_months=period,pending_history_change=period is not None and period!=saved['history_months'])


def prepare(data,job_id):
    owner,base=jobs.job_root(data,job_id);lock=owner/'control/update.lock';lock.parent.mkdir(parents=True,exist_ok=True)
    with lock.open('a') as stream:
        fcntl.flock(stream,fcntl.LOCK_EX)
        state=status(data,job_id)
        if state.get('candidate_job_id') and state['phase'] not in ('completed',):
            return jobs.job_root(data,state['candidate_job_id'])[1]
        prior,parent=jobs.knowledge_root(data,job_id)
        coverage=prior/'outputs/history-coverage.json'
        if not coverage.exists():raise ValueError('Index the initial activity history before updating it')
        if not read(coverage).get('coverage_complete'):raise ValueError('Resume the incomplete initial activity capture before requesting an incremental update')
        if not (prior/'history/fragments').is_dir():raise ValueError('This snapshot lacks repository history fragments; complete its initial history capture first')
        from .dfd_access import status as dfd_status
        config=dict(parent['config']);config.pop('history_seed',None);config['code_dfd']=dfd_status(prior,parent)['enabled']
        preferences=owner/'control/workspace-settings.json'
        if preferences.exists():config.update({k:read(preferences)[k] for k in ('history_months','code_dfd')})
        child=jobs.create(data,dict(config,name=base['name'],boundary=base['boundary'],sources=base['sources']))
        root=Path(child['workspace']);child['sources']=copy.deepcopy(base['sources'])
        child['update']=dict(owner_job_id=job_id,parent_job_id=parent.get('knowledge_snapshot_job_id',job_id),parent_workspace=str(prior),owner_workspace=str(owner),since=read(coverage)['window']['until'],until=now(),created_at=now())
        jobs.save(data,child);write(root/'control/update-lineage.json',child['update'])
        record(data,job_id,phase='preparing',candidate_job_id=child['id'],since=child['update']['since'],until=child['update']['until'],error=None)
        return child


def copy_folder(source,target):
    if source.exists() and not target.exists():shutil.copytree(source,target,symlinks=False)


def capture(data,job_id):
    root,job=jobs.job_root(data,job_id);lineage=job['update'];prior=Path(lineage['parent_workspace'])
    ready=root/'control/update-capture.json'
    if ready.exists():return read(ready)
    old=read(prior/'evidence/capture.json');cap=copy.deepcopy(old)
    copy_folder(prior/'evidence',root/'evidence')
    changed=[];checked=[];baselines={};empty=[]
    repositories=[s for s in job['sources'] if s['type']=='git']
    if not repositories:raise ValueError('No Git repositories are configured')
    for source in repositories:
        repository=source['location'];previous=old['baselines'].get(repository);relative=previous['local_path'] if previous else 'repos/'+source['id'];target=contained(root,relative)
        if target.exists() and not (target/'.git').is_dir():
            # Keep interrupted clone bytes, but never mistake them for a repository.
            target.rename(target.with_name(target.name+'.interrupted-'+digest(now().encode())[:12]))
        if not target.exists():
            target.parent.mkdir(parents=True,exist_ok=True)
            argv=['git','clone','--no-checkout']
            if previous:argv+=['--reference-if-able',str(contained(prior,previous['local_path']))]
            command(argv+['--',repository,str(target)],timeout=300)
        else:
            # A capture interrupted before its receipt is not frozen yet.
            command(['git','fetch','origin'],cwd=target,timeout=300)
        if not command(['git','for-each-ref','--format=%(objectname)'],cwd=target).strip():
            empty.append(dict(complete=True,repository=repository,source_id=source['id'],empty_repository=True,checked_at=now()))
            checked.append(dict(repository=repository,empty_repository=True,changed=bool(previous)))
            if previous:changed.append(repository)
            continue
        if not source.get('ref'):
            # Always resolve the fetched default head, including interrupted captures.
            command(['git','remote','set-head','origin','--auto'],cwd=target,timeout=60)
            command(['git','checkout','--detach','origin/HEAD'],cwd=target,timeout=120)
        sha=command(['git','rev-parse',source.get('ref','HEAD')+'^{commit}'],cwd=target).strip()
        command(['git','checkout','--detach',sha],cwd=target,timeout=120)
        if command(['git','status','--porcelain','--untracked-files=no'],cwd=target).strip():raise ValueError('Update baseline is not clean: '+repository)
        if previous and previous['commit']==sha:baseline=dict(previous,local_path=relative)
        else:
            baseline=dict(complete=True,repository=repository,commit=sha,local_path=relative,captured_at=now(),source_id=source['id']);changed.append(repository)
        baselines[repository]=baseline;checked.append(dict(repository=repository,commit=sha,checked_at=now(),changed=repository in changed))
    cap['baselines']=baselines;git_ids={s['id'] for s in repositories}
    cap['gaps']=[g for g in old.get('gaps',[]) if g.get('source_id') not in git_ids]
    cap['coverage']=[c for c in old.get('coverage',[]) if c.get('source_id') not in git_ids]+list(baselines.values())+empty
    write(root/'evidence/capture.json',cap)
    for folder in ('details','pulls','jira','change-assessments','change-assessment-history'):
        copy_folder(prior/'history'/folder,root/'history'/folder)
    copy_folder(prior/'history/fragments',root/'history/prior-fragments')
    # Immutable details are reusable; mutable PR LISTING pages must be fetched anew.
    index={}
    source_index=prior/'history/api-index.json'
    for key,ref in (read(source_index).items() if source_index.exists() else []):
        raw=contained(root,ref['local_path']).read_bytes()
        if digest(raw)!=ref['sha256']:raise ValueError('Prior API evidence changed')
        endpoint=json.loads(raw)['endpoint']
        if '/pulls?' not in endpoint:index[key]=ref
    write(root/'history/api-index.json',index)
    from .history import months_before
    until=now();lineage['until']=until;job['update']=lineage;jobs.save(data,job);write(root/'control/update-lineage.json',lineage)
    depth=job['config']['history_months']
    write(root/'history/window.json',dict(until=until,since=months_before(until,depth).isoformat(),depth_months=depth,risk_since=months_before(until,6).isoformat(),risk_months=6,baselines={r:b['commit'] for r,b in baselines.items()}))
    prior_depth=read(prior/'outputs/history-coverage.json')['window']['depth_months']
    write(root/'history/incremental.json',dict(since=lineage['since'],rescan_window=depth!=prior_depth,parent_job_id=lineage['parent_job_id'],listing_pages_refetched=True,historical_pr_descriptions='Retained as previously captured; this update discovers newly merged work, not edits to old discussions.'))
    # Preserve existing knowledge at its stated revisions; do not call it refreshed.
    for name in ('practices','architecture-guide','needs'):
        copy_folder(prior/'outputs'/name,root/'outputs'/name)
        pointer=prior/'outputs'/(('need' if name=='needs' else name)+'-current.json')
        if pointer.exists():
            value=read(pointer);value['not_refreshed_by_history_update']=True;value['changed_repositories']=changed
            write(root/'outputs'/pointer.name,value)
            if name=='practices':
                path=contained(root,value['directory'])/'practices.json';content=read(path);content['freshness']=dict(not_refreshed=True,changed_repositories=changed);write(path,content)
            if name=='architecture-guide' and changed:
                path=contained(root,value['directory'])/'guide.json';content=read(path)
                note='Retained from the previous snapshot at its stated revisions; repository explanations were not re-extracted by this activity/DFD update.'
                content.setdefault('limitations',[]).append(note)
                for repository in content.get('repositories',[]):repository.setdefault('limitations',[]).append(note)
                write(path,content)
    if (prior/'outputs/glossary.json').exists():write(root/'outputs/glossary.json',read(prior/'outputs/glossary.json'))
    write(root/'control/code-dfd-option.json',dict(enabled=job['config']['code_dfd'],source='update-settings'))
    dfd=prior/'outputs/architecture-current.json'
    reused=False
    if dfd.exists() and ((not changed and read(dfd).get('reconciliation',{}).get('reviewed')) or not job['config'].get('code_dfd')):
        pointer=read(dfd);copy_folder(contained(prior,pointer['directory']),contained(root,pointer['directory']))
        pointer['reuse_origin_job_id']=pointer.get('reuse_origin_job_id',lineage['parent_job_id'])
        pointer['not_refreshed_by_history_update']=bool(changed)
        write(root/'outputs/architecture-current.json',pointer);reused=not changed and bool(pointer.get('reconciliation',{}).get('reviewed'))
    result=dict(changed_repositories=changed,checked=checked,dfd_reused=reused,documentation_recaptured=False,until=until)
    write(ready,result);return result


def publish(data,job_id):
    root,job=jobs.job_root(data,job_id);lineage=job['update'];owner_id=lineage['owner_job_id'];owner,_=jobs.job_root(data,owner_id)
    history=read(root/'outputs/history-coverage.json')
    if not history.get('coverage_complete'):raise ValueError('History update has incomplete repository coverage; the previous snapshot remains published')
    if job['config'].get('code_dfd'):
        pointer=root/'outputs/architecture-current.json'
        if not pointer.exists() or not read(pointer).get('reconciliation',{}).get('reviewed'):raise ValueError('DFD reconciliation has not passed review; the previous snapshot remains published')
    _,current=jobs.knowledge_root(data,owner_id)
    if current.get('knowledge_snapshot_job_id')==job_id:return status(data,owner_id)
    if current.get('knowledge_snapshot_job_id',owner_id)!=lineage['parent_job_id']:raise ValueError('A newer snapshot was published while this update ran')
    partial=bool(history.get('enrichment_gaps') or read(root/'evidence/capture.json').get('gaps'))
    if job['config'].get('code_dfd'):partial=partial or bool(read(root/'outputs/architecture-current.json').get('gaps'))
    jobs.event(data,job,'update-ready','Incremental history and requested code DFD published; previous snapshot retained',100,'partial' if partial else 'completed')
    write(owner/'control/knowledge-current.json',dict(job_id=job_id,published_at=now(),history_sha256=history['snapshot_sha256']))
    record(data,owner_id,phase='completed',candidate_job_id=job_id,error=None,completed_at=now(),history_until=history['window']['until'])
    return status(data,owner_id)


def trigger_setup(data,job_id):
    import secrets,os
    from .agent_access import credential_path
    root,_=jobs.job_root(data,job_id);path=credential_path(root)
    if not path.exists():
        try:
            with path.open('x') as stream:stream.write(secrets.token_urlsafe(36))
            os.chmod(path,0o600)
        except FileExistsError:pass
    return dict(ready=True)


def due(data):
    return [j['id'] for j in jobs.list_jobs(data) if not j.get('update') and status(data,j['id'])['phase'] in ('preparing','capturing','history','dfd','publishing')]
