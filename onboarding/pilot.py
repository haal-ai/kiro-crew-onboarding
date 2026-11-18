"""Import an existing captured node-link workspace without changing its sources.

This is evidence replay, not authenticated capture or independent graph extraction.
Incomplete captures and failed counter-checks remain failures in the receipt.
"""
import copy
import hashlib
import json
from pathlib import Path
import re
from .common import capture, contained, digest, read, write, now
from .evidence import verify_claims
from .graphlib.store import GraphStore


def _local(source_root, value):
    p=Path(value)
    if not p.is_absolute(): p=source_root/p
    p=p.resolve()
    if not p.is_relative_to(source_root): raise ValueError('Captured source path outside source workspace')
    return p


def import_captured(root, source_root, graph_path):
    root=Path(root).resolve();source_root=Path(source_root).resolve();graph_path=Path(graph_path).resolve()
    if root==source_root or root.is_relative_to(source_root): raise ValueError('Import destination must be separate from source')
    if not graph_path.is_relative_to(source_root): raise ValueError('Graph must belong to source workspace')
    if (root/'graph/graph.json').exists(): raise FileExistsError('Captured import refuses to overwrite an existing graph')
    root.mkdir(parents=True,exist_ok=True)
    original=read(graph_path);data=copy.deepcopy(original);gaps=[];records=[];raw_copies={}
    original_capture=capture(root,graph_path.read_bytes(),{'source_id':'captured-authoritative-graph','version':digest(graph_path.read_bytes()),'source_path':str(graph_path)})
    for src in sorted((source_root/'evidence/raw').rglob('*')):
        if src.is_symlink(): gaps.append({'kind':'excluded_symlink','path':str(src)});continue
        if not src.is_file(): continue
        raw_copies[str(src.resolve())]=capture(root,src.read_bytes(),{'source_id':'raw:'+str(src.relative_to(source_root)), 'version':digest(src.read_bytes()),'source_path':str(src)})
    for name,item in data.get('source_manifest',{}).items():
        src=_local(source_root,item['path'])
        if digest(src.read_bytes())!=item['sha256']: raise ValueError('Source manifest hash mismatch: '+name)
        record=capture(root,src.read_bytes(),{'source_id':'input:'+name,'version':item['sha256'],'source_path':str(src)})
        item['original_path']=item['path'];item['path']=str(contained(root,record['local_path']))
    for descriptor in data['manifest']['graphs'].values():
        if descriptor['loader'].startswith('graph.loaders:'): descriptor['loader']=descriptor['loader'].replace('graph.loaders:','onboarding.graphlib.loaders:',1)
        elif not descriptor['loader'].startswith('onboarding.graphlib.loaders:'):
            raise ValueError('Import requires an explicitly trusted local loader')
    register=read(source_root/'evidence/sources.json') if (source_root/'evidence/sources.json').exists() else {}
    register={s['id']:s for s in register.get('sources',[])}
    sources=[s for c in data['claims'].values() for s in c.get('sources',[])]
    baselines={};by_repo={}
    for s in sources:
        if s.get('repository'):
            by_repo.setdefault(s['repository'],set()).add(s.get('commit',''))
    for repo,commits in by_repo.items():
        if len(commits)!=1 or not re.fullmatch(r'[0-9a-f]{40}',next(iter(commits))):
            gaps.append({'kind':'baseline_divergence','repository':repo,'commits':sorted(commits)});continue
        key=hashlib.sha256(repo.encode()).hexdigest()[:16]
        baselines[repo]={'repository':repo,'commit':next(iter(commits)),'capture_kind':'pinned-files','local_path':'repos/'+key,'files':{},'complete':False}
        gaps.append({'kind':'partial_repository_capture','repository':repo,'owner':'solution-owner','detail':'Captured files only; complete pinned repository tree not present in replay input.'})
    # Original capture inventories bind bytes to the recorded repository commit.
    inventories=[]
    for f in (source_root/'evidence/raw').rglob('*inventory*.json'):
        try: value=read(f)
        except (ValueError,OSError): continue
        if isinstance(value,list): inventories.extend(x for x in value if isinstance(x,dict) and all(k in x for k in ('repository','commit','path','raw_path','git_blob_sha')))
    for s in sources:
        repo=s.get('repository')
        if not repo: continue
        candidate=dict(s)
        if s.get('local_path') and s.get('git_blob_sha'):
            candidate['raw_path']=s['local_path'];inventories.append(candidate)
    for entry in inventories:
        repo=entry['repository'];baseline=baselines.get(repo)
        if not baseline or entry['commit']!=baseline['commit']: continue
        try:
            src=_local(source_root,entry['raw_path']);raw=src.read_bytes()
            blob=hashlib.sha1(b'blob '+str(len(raw)).encode()+b'\0'+raw).hexdigest()
            if blob!=entry['git_blob_sha']: raise ValueError('Captured Git blob mismatch')
            dest=contained(root,baseline['local_path']+'/'+entry['path']);dest.parent.mkdir(parents=True,exist_ok=True)
            if dest.exists() and dest.read_bytes()!=raw: raise ValueError('Conflicting captured file bytes')
            if not dest.exists(): dest.write_bytes(raw);dest.chmod(0o444)
            baseline['files'][entry['path']]={'local_path':str(dest.relative_to(root)),'sha256':digest(raw),'git_blob_sha':blob,'commit':entry['commit']}
        except (OSError,ValueError) as exc: gaps.append({'kind':'invalid_code_capture','repository':repo,'path':entry.get('path'),'error':str(exc)})
    seen=set()
    for s in sources:
        if s.get('repository'): continue
        sid=s['source_id'];key=(sid,str(s['version']))
        if key in seen: continue
        seen.add(key);info=register.get(sid,{})
        match=re.search(r'/pages/(\d+)',s.get('uri',''))
        page_id=s.get('page_id') or info.get('page_id') or (match[1] if match else None)
        value=info.get('raw_path')
        if not value and page_id: value=str(source_root/'evidence/raw'/('confluence-'+str(page_id)+'.json'))
        if not value and Path(s.get('uri','')).is_absolute(): value=s['uri']
        if not value:
            gaps.append({'kind':'missing_document_capture','source_id':sid,'version':s['version']});continue
        try:
            src=_local(source_root,value);raw=src.read_bytes();obj=None
            try: obj=json.loads(raw)
            except (ValueError,UnicodeDecodeError): pass
            version=obj.get('version',{}) if isinstance(obj,dict) else None
            actual_version=version.get('number') if isinstance(version,dict) else version
            # Never relabel a current captured page as an older cited version.
            if page_id and str(actual_version)!=str(s['version']):
                gaps.append({'kind':'document_version_mismatch','source_id':sid,'cited':s['version'],'captured':actual_version});continue
            record=capture(root,raw,{'source_id':sid,'version':str(actual_version if page_id else s['version']),'page_id':str(page_id) if page_id else None,'source_path':str(src),'uri':s.get('uri',''),'title':obj.get('title',sid) if isinstance(obj,dict) else sid,'source_type':'confluence' if page_id else 'local'})
            records.append(record)
        except (ValueError,OSError) as exc: gaps.append({'kind':'missing_document_capture','source_id':sid,'error':str(exc)})
    write(root/'evidence/records.json',records);write(root/'evidence/baselines.json',baselines)
    write(root/'evidence/capture-manifest.json',{'original_graph':original_capture,'raw_files':list(raw_copies.values()),'imported_at':now(),'replay_only':True})
    check=verify_claims(data['claims'],root,records,baselines)
    write(root/'receipts/counter-verification.json',check)
    candidate=root/'graph/candidate.json';write(candidate,data)
    store=GraphStore(candidate);structural=store.verify();write(root/'receipts/structure.json',structural)
    fatal=[g for g in gaps if g['kind']!='partial_repository_capture']
    accepted=check['passed'] and structural['passed'] and not fatal
    if accepted: candidate.rename(root/'graph/graph.json')
    receipt={'accepted':accepted,'replay_only':True,'graph':str(root/'graph/graph.json') if accepted else None,'candidate':str(candidate) if not accepted else None,'claims':len(data['claims']),'graphs':{name:{'nodes':len(g),'edges':g.number_of_edges()} for name,g in store.graphs.items()},'captured_raw_files':len(raw_copies),'captured_documents':len(records),'repository_baselines':baselines,'gaps':gaps,'counter_verification':{'passed':check['passed'],'verified_citations':check['verified_citations'],'errors':check['errors']},'structural_passed':structural['passed'],'authenticated_capture_proven':False,'full_repository_capture_proven':False}
    write(root/'receipts/import.json',receipt)
    return receipt
