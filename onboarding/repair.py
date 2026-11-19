"""Bounded repairs target only proposals flagged by deterministic/semantic checks."""
from . import native_runs
import copy
import re
from . import jobs,model,review,practices
from .common import read,write,digest,contained
from .evidence import verify_claims


def tasks(data,job_id,phase,error,attempt):
    if attempt not in (1,2): raise ValueError('Repair budget exhausted')
    root,_=jobs.job_root(data,job_id)
    targets_path=root/'control/repair-targets.json'
    applied_path=root/'outputs/repair-receipts.json'
    applied={r['repair_task'] for r in read(applied_path)} if applied_path.exists() else set()
    if targets_path.exists():
        pending=[t for t in read(targets_path) if t['repair']['name'] not in applied]
        if pending: return [t['repair'] for t in pending]
    # Resume cannot reset the bounded budget or overwrite previous repair receipts.
    used=max([int(m[1]) for p in (root/'control/tasks').glob('repair_*.json') if (m:=re.fullmatch(r'repair_(\d+)_.*',p.stem))]+[0])
    if used>=2:
        jobs.replace_input(root,root/'outputs/repair-budget-exhausted.json',{'attempts_used':used,'limit':2,'phase':phase,'cause':error,'repair_dispatched':False})
        raise ValueError('Repair budget exhausted: two persisted repair attempts already completed; '+phase+' failed: '+error[:500])
    attempt=used+1
    cap=read(root/'evidence/capture.json')
    originals=read(root/'control/extraction-tasks.json')
    reconciliation=root/'control/reconciliation-batches.json'
    resolution=root/'control/resolution-batches.json'
    if reconciliation.exists():
        batches=read(reconciliation)
        originals+=batches['tasks']+batches.get('residual_tasks',[])
    if resolution.exists(): originals+=read(resolution)
    for name,manifest in (('reconciliation',reconciliation),('resolutions',resolution)):
        path=root/'control/tasks'/(name+'.json')
        if not manifest.exists() and path.exists(): originals.append(read(path))
    flags={}
    if phase=='primary':
        owners={}
        for task in originals:
            if not task['name'].startswith(('intended_','repo_')) and task['name']!='practices': continue
            issues=[]
            try:
                value=read(task['output'])
            except Exception as exc:
                flags[task['name']]=[{'kind':'proposal','id':task['name'],'reason':str(exc)[:1500]}]
                continue
            from .runner import validate_triage
            try: validate_triage(task,value)
            except Exception as exc: issues.append(str(exc))
            if task['name']=='practices':
                try:
                    practices.validate(value['entries'],root,cap['records'],cap['baselines'])
                except Exception as exc: issues.append(str(exc))
            else:
                try:
                    claims={c['id']:c for c in value['claims']}
                    for cid in claims: owners.setdefault(cid,[]).append(task['name'])
                    check=verify_claims(claims,root,cap['records'],cap['baselines'])
                    if not check['passed']: issues.extend(str(e) for e in check['errors'])
                except Exception as exc: issues.append(str(exc))
                try:
                    model.build(root/'control/shard-validation'/task['name'],[{'descriptor':model.descriptor(task['name'],orphan_allowlist=value.get('orphan_allowlist',{})),'document':value['document']}],claims,cap['baselines'])
                except Exception as exc: issues.append(str(exc))
            if issues: flags[task['name']]=[{'kind':'proposal','id':task['name'],'reason':e[:1500]} for e in issues]
        for cid,names in owners.items():
            if len(names)>1:
                for name in names: flags.setdefault(name,[]).append({'kind':'proposal','id':name,'reason':'Duplicate cross-shard claim identity: '+cid})
    elif phase=='review' and (root/'outputs/semantic-review.json').exists():
        for issue in read(root/'outputs/semantic-review.json')['defects']:
            for task in originals:
                path=contained(root,task['output'])
                if not path.exists(): continue
                value=read(path)
                ids={c['id'] for c in value.get('claims',[])} if issue['kind']=='claim' else {e['id'] for e in value.get('entries',[])} if issue['kind']=='practice' else {x['id'] for x in value.get('document',{}).get('links',[])}
                if issue['id'] in ids or issue['id'].removeprefix('traceability:') in ids:
                    flags.setdefault(task['name'],[]).append(issue)
    elif phase=='reconciliation' and reconciliation.exists():
        from .reconciliation import collect_links
        for side,group in (('intended',batches['tasks']),('implemented',batches.get('residual_tasks',[]))):
            for task in group:
                try: collect_links(data,job_id,[task],side)
                except Exception as exc:
                    flags[task['name']]=[{'kind':'proposal','id':task['name'],'reason':str(exc)[:1500]}]
    elif phase=='resolution' and resolution.exists():
        for task in read(resolution):
            flags[task['name']]=[{'kind':'proposal','id':task['name'],'reason':error[:1500]}]
    elif phase in ('reconciliation','resolution'):
        name='reconciliation' if phase=='reconciliation' else 'resolutions'
        flags[name]=[{'kind':'proposal','id':name,'reason':error[:1500]}]
    if phase=='review' and (root/'graph/candidate.json').exists():
        from .graphlib.store import GraphStore
        store=GraphStore(root/'graph/candidate.json');by_name={t['name']:t for t in originals}
        for issue in read(root/'outputs/semantic-review.json')['defects']:
            if issue['kind']!='comparison': continue
            for graph in store.names('traceability'):
                link=store.graphs[graph].graph['links'].get(issue['id'])
                if not link: continue
                target_graph=store.descriptor(graph)['target_graph']
                references=list(link['target_refs'])
                if not references:
                    references=[ref for ref,obj in store.graphs[target_graph].nodes(data=True) if set(obj.get('claim_ids',[]))&set(link['claim_ids'])]
                for ref in references:
                    obj=store.resolve(target_graph,ref);owner=obj.get('origin_graph')
                    if owner not in by_name or not owner.startswith('repo_'): continue
                    task=by_name[owner];object_id=ref.split(owner+'::',1)[-1]
                    if object_id not in {n['id'] for n in read(task['output'])['document']['nodes']}: continue
                    repository=next((repo for repo,b in cap['baselines'].items() if str(contained(root,b['local_path'])) in task['inputs']),None)
                    if repository is None: continue
                    cid='graph:reconciliation-evidence-'+digest((issue['id']+owner).encode())[:16]
                    group=flags.setdefault(owner,[])
                    if not any(f['id']==cid for f in group):
                        group.append({'kind':'claim','id':cid,'new_evidence':True,'repository':repository,'reason':issue['reason']})
                    if not any(f.get('kind')=='object' and f['id']==object_id for f in group):
                        group.append({'kind':'object','id':object_id,'reason':issue['reason']})
    result=[];targets=[]
    for original in originals:
        name=original['name']
        if name not in flags: continue
        path=contained(root,original['output']);before=digest(path.read_bytes()) if path.exists() else None
        repair_name='repair_'+str(attempt)+'_'+name
        packet=root/'control/repair-packets'/(repair_name+'.json')
        write(packet,{'flags':flags[name],'original':original,'error':error[:1500]})
        task=jobs.task(root,repair_name,'Repair ONLY flagged items in this packet. Re-read the exact local evidence. Preserve every unrelated claim/flow/comparison/practice. Do not invent facts or flows to satisfy validation. Keep genuine discrepancies and owned unknowns. Return replacement containing the original proposal envelope, with bounded corrections. Optional new_evidence claim slots may be filled ONLY under the exact flagged id, using exact pinned citations from the specified repository, and attached ONLY to flagged existing objects. Keep their stable object ids; omit unused optional slots. No other new claims are permitted.',[str(packet),str(path)]+original['inputs'],repair_name+'.json',{'replacement':original['schema']})
        result.append(task);targets.append({'repair':task,'original':original,'before_sha256':before,'flags':flags[name]})
    write(root/'control/repair-targets.json',targets)
    return result


def unchanged_scope(value,flags):
    value=copy.deepcopy(value)
    if any(f['kind']=='proposal' for f in flags): return None
    claims={f['id'] for f in flags if f['kind']=='claim'}
    links={f['id'].removeprefix('traceability:') for f in flags if f['kind']=='comparison'}
    entries={f['id'] for f in flags if f['kind']=='practice'}
    objects={f['id'] for f in flags if f['kind']=='object'}
    if 'claims' in value: value['claims']=[c for c in value['claims'] if c['id'] not in claims]
    for key in ('nodes','edges'):
        if key in value.get('document',{}): value['document'][key]=[x for x in value['document'][key] if x['id'] not in objects and not claims.intersection(x.get('claim_ids',[]))]
    if 'links' in value.get('document',{}): value['document']['links']=[x for x in value['document']['links'] if x['id'].removeprefix('traceability:') not in links]
    if 'entries' in value: value['entries']=[e for e in value['entries'] if e['id'] not in entries]
    return value



def bounded_metadata(original,replacement,flags):
    """Keep unflagged envelope/graph metadata verbatim; never relax item scope."""
    if any(f['kind']=='proposal' for f in flags): return replacement,[]
    value=copy.deepcopy(replacement);discarded=[]
    for before,after,prefix,allowed in ((original,value,'',{'claims','document','entries'}),
            (original.get('document',{}),value.get('document',{}),'document.',{'nodes','edges','links'})):
        for key in set(before)|set(after):
            if key in allowed: continue
            if before.get(key)!=after.get(key):
                discarded.append(prefix+key)
                if key in before: after[key]=copy.deepcopy(before[key])
                else: after.pop(key,None)
    return value,sorted(discarded)


def completed_repair(root,task,path,original):
    """Bind completion to original inputs, including a retained pre-write image."""
    task_path=root/'control/tasks'/(task['name']+'.json')
    saved=read(task_path);receipt=read(native_runs.receipt(root,task['name']))
    if saved!=task or receipt['task_sha256']!=digest(task_path.read_bytes()) or receipt['state']!='completed' or receipt.get('output_sha256')!=digest(contained(root,task['output']).read_bytes()):
        raise ValueError('Repair lacks completed background-agent evidence')
    for source,signature in saved.get('input_hashes',{}).items():
        source_path=contained(root,source)
        content=original.read_bytes() if source_path==path else source_path.read_bytes()
        if digest(content)!=signature: raise ValueError('Completed repair input changed: '+task['name'])
    return receipt


def apply(data,job_id):
    root,_=jobs.job_root(data,job_id);receipts=[]
    history_path=root/'outputs/repair-receipts.json'
    history=read(history_path) if history_path.exists() else []
    applied={r['repair_task'] for r in history}
    for target in read(root/'control/repair-targets.json'):
        task=target['repair']
        if task['name'] in applied: continue
        path=contained(root,target['original']['output']);before=digest(path.read_bytes()) if path.exists() else None
        archive=root/'control/superseded-proposals'/(target['original']['name']+'-'+str(target['before_sha256'])+'.json')
        original_path=path
        if before!=target['before_sha256']:
            if not archive.exists() or digest(archive.read_bytes())!=target['before_sha256']:
                raise ValueError('Proposal changed while repair was running')
            original_path=archive
        original=read(original_path);raw=read(task['output'])['replacement']
        replacement,discarded=bounded_metadata(original,raw,target['flags'])
        if original_path!=path and read(path)!=replacement:
            raise ValueError('Proposal changed while repair was running')
        state=completed_repair(root,task,path,original_path)
        objects={f['id'] for f in target['flags'] if f['kind']=='object'}
        nodes={n['id']:n for n in replacement.get('document',{}).get('nodes',[])}
        if not objects<=set(nodes): raise ValueError('Repair removed a flagged stable object')
        for flag in target['flags']:
            if not flag.get('new_evidence'): continue
            for claim in replacement.get('claims',[]):
                if claim['id']!=flag['id']: continue
                if not claim.get('sources') or any(s.get('repository')!=flag['repository'] for s in claim['sources']):
                    raise ValueError('New repair evidence must cite its assigned pinned repository')
                if not any(flag['id'] in nodes[n].get('claim_ids',[]) for n in objects):
                    raise ValueError('New repair evidence is outside the flagged objects')
        if unchanged_scope(original,target['flags'])!=unchanged_scope(replacement,target['flags']): raise ValueError('Repair changed unflagged scope')
        if original_path==path: write(archive,original)
        write(path,replacement)
        receipt=review.record_run(data,job_id,target['original']['name'],state['spawn_id'],'completed')
        receipts.append(dict(receipt,repair_task=task['name'],target=str(path),flags=target['flags'],discarded_unflagged_metadata=discarded,recovered_prewrite=original_path!=path))
        write(history_path,history+receipts)
    return receipts
