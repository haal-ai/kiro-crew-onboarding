"""Add a retained local document without mutating frozen extraction inputs."""
import fcntl
from pathlib import Path
from . import jobs
from .common import capture,read,write,digest,now


def import_document(data,job_id,path):
    root,_=jobs.job_root(data,job_id);origin=Path(path).expanduser().resolve()
    if origin.suffix.lower() not in ('.md','.txt','.html','.htm'):raise ValueError('Use a Markdown, text or HTML document')
    raw=origin.read_bytes()
    if len(raw)>5_000_000:raise ValueError('Document must be under 5 MB')
    raw.decode('utf-8');signature=digest(raw)
    destination=Path(data)/'document-library'/signature/origin.name
    destination.parent.mkdir(parents=True,exist_ok=True)
    if destination.exists() and destination.read_bytes()!=raw:raise ValueError('Retained document changed')
    if not destination.exists():destination.write_bytes(raw);destination.chmod(0o444)
    with (root/'control/document-import.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        _,job=jobs.job_root(data,job_id)
        source_id='document_'+signature[:16]
        source=dict(id=source_id,type='local',location=str(destination),owner='solution-owner',access_state='reachable',actual_retrieval=True,origin=str(origin),sha256=signature,authority='User-supplied documentation; linked external pages have not been reverified.',imported_at=now())
        registry=root/'evidence/supplemental-sources.json'
        saved=read(registry) if registry.exists() else dict(records=[])
        record=capture(root,raw,dict(source_id=source_id,source_type='local',title=origin.name,source_path=str(destination),uri=str(destination),version=signature,origin_path=str(origin),authority=source['authority']))
        if not any(r['sha256']==signature for r in saved['records']):saved['records'].append(record);write(registry,saved)
        if not any(s['id']==source_id for s in job['sources']):job['sources'].append(source);job['updated_at']=now();jobs.save(data,job)
    from .glossary import harvest
    result=harvest(root)
    return dict(source=source,glossary_entries=len(result['entries']),frozen_capture_unchanged=True)
