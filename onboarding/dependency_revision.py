"""Retain completed comparison evidence and revise only affected dependencies."""
from . import native_runs
import copy
from pathlib import Path
from . import jobs, review
from .common import read, write, digest, now
from .graphlib.store import GraphStore


def checkpoint(root):
    root=Path(root);history=root/'control/reassessments.json'
    if not history.exists(): return None
    revision=read(history)[-1];signature=revision['analysis_fingerprint']
    path=root/'control/dependency-revisions'/(signature+'.json')
    active=root/'control/reviewed-primary-active.json'
    if active.exists():
        from .reviewed_activation import _receipt
        selected=read(active);receipt_path,receipt=_receipt(root,selected['stage_id'])
        if digest(receipt_path.read_bytes())!=selected['receipt_sha256']:raise ValueError('Active reviewed receipt changed before dependency checkpoint')
        contextual=root/'control/dependency-revisions'/('reviewed-'+selected['stage_id']+'.json')
        if contextual.exists():return contextual
        candidate=root/'graph/candidate.json';report=root/'outputs/semantic-review.json'
        if candidate.exists() and report.exists() and digest(candidate.read_bytes())==receipt['snapshot_sha256'] and read(report)['snapshot_sha256']==receipt['snapshot_sha256']:
            path=contextual;revision=dict(analysis_fingerprint=selected['stage_id'],reason='Authenticated reviewed-stage activation against the current independently reviewed base; original failures and spent repair budgets retained.',diagnosed_defect_ids=[x['id'] for x in read(report)['defects']],reviewed_stage=selected['stage_id'],repair_budget_reset=False)
    if path.exists(): return path
    if not (root/'proposals/reconciliation.json').exists(): return None
    # Archive original inputs before primary staging changes shared files. The
    # original task/run/result hashes remain attestable against these exact bytes.
    manifest=read(root/'control/reconciliation-batches.json')
    tasks=manifest['tasks']+manifest.get('residual_tasks',[])
    resolutions=root/'control/resolution-batches.json'
    if resolutions.exists(): tasks+=read(resolutions)
    receipts=[]
    for task in tasks:
        run=read(native_runs.receipt(root,task['name']))
        if run['state']!='completed' or run['task_sha256']!=digest((root/'control/tasks'/(task['name']+'.json')).read_bytes()) or run['output_sha256']!=digest(Path(task['output']).read_bytes()):
            raise ValueError('Dependency reuse requires completed original task: '+task['name'])
        inputs={}
        for source,sha in task['input_hashes'].items():
            current=Path(source)
            archive=root/'control/input-history'/sha;archive.parent.mkdir(parents=True,exist_ok=True)
            content=current.read_bytes() if current.is_file() and digest(current.read_bytes())==sha else archive.read_bytes()
            if digest(content)!=sha: raise ValueError('Original dependency input changed')
            if archive.exists() and archive.read_bytes()!=content: raise ValueError('Dependency input archive collision')
            if not archive.exists(): archive.write_bytes(content)
            inputs[source]=str(archive)
        transport=review.attest_review_transport(root,task,allow_archived_inputs=True)
        proposal_bytes=Path(task['output']).read_bytes();proposal_archive=root/'control/input-history'/digest(proposal_bytes)
        if not proposal_archive.exists(): proposal_archive.write_bytes(proposal_bytes)
        receipts.append({'task':task,'run':run,'proposal_archive':str(proposal_archive),'archived_inputs':inputs,'transport':transport})
    value={'contract':'dependency-revision-v1','created_at':now(),'revision':revision,
           'candidate':read(root/'graph/candidate.json'),
           'semantic_review':read(root/'outputs/semantic-review.json'),
           'reconciliation':read(root/'proposals/reconciliation.json'),
           'completed_dependencies':receipts,
           'resolution_receipt':read(root/'outputs/resolution-receipt.json')}
    write(path,value);return path


def validate_checkpoint(path):
    value=read(path)
    for item in value['completed_dependencies']:
        if item.get('transport'):
            root=Path(item['task']['output']).parents[1]
            if review.attest_review_transport(root,item['task'],allow_archived_inputs=True)!=item['transport']:
                raise ValueError('Retained dependency transport changed')
        if digest(Path(item['proposal_archive']).read_bytes())!=item['run']['output_sha256']:
            raise ValueError('Retained dependency proposal changed')
        for source,archive in item['archived_inputs'].items():
            if digest(Path(archive).read_bytes())!=item['task']['input_hashes'][source]:
                raise ValueError('Retained dependency evidence changed')
    return value


def reviewed_additions(root,previous=None):
    """Only authenticated active overlays authorize bounded topology additions."""
    from .reviewed_activation import overlays
    root=Path(root);values=overlays(root);allowed={}
    for name,value in values.items():
        original=read(next(t['output'] for t in read(root/'control/extraction-tasks.json') if t['name']==name))
        for graph,prefix in ((name,name+':'),('implemented' if name.startswith('repo_') else 'intended',('implemented' if name.startswith('repo_') else 'intended')+':'+name+'::')):
            bucket=allowed.setdefault(graph,dict(nodes=set(),edges=set()))
            for kind in ('nodes','edges'):
                old={x['id'] for x in original['document'][kind]}
                bucket[kind].update(prefix+x['id'] for x in value['document'][kind] if x['id'] not in old)
    if previous is not None:
        for graph,bucket in allowed.items():
            if graph in previous.graphs:
                bucket['nodes']-=set(previous.graphs[graph])
                bucket['edges']-={attrs.get('id',str((a,b))) for a,b,attrs in previous.graphs[graph].edges(data=True)}
    if sum(len(v[k]) for v in allowed.values() for k in v)>128:
        raise ValueError('Reviewed topology exceeds bounded additive revision limit')
    return allowed


def affected(previous,current,links,flagged,additions=None):
    changed={cid for cid in set(previous.meta['claims'])|set(current.meta['claims'])
             if previous.meta['claims'].get(cid)!=current.meta['claims'].get(cid)}
    refs=set();additions=additions or {}
    for name in previous.names('primary'):
        if name not in current.graphs: raise ValueError('Scoped revision changed primary topology')
        before,after=previous.graphs[name],current.graphs[name]
        added_nodes=set(after)-set(before)
        old_edges={attrs.get('id',str((a,b))):(a,b,attrs) for a,b,attrs in before.edges(data=True)}
        new_edges={attrs.get('id',str((a,b))):(a,b,attrs) for a,b,attrs in after.edges(data=True)}
        permitted=additions.get(name,dict(nodes=set(),edges=set()))
        if (set(before)-set(after) or set(old_edges)-set(new_edges)
                or added_nodes!=set(permitted['nodes'])
                or set(new_edges)-set(old_edges)!=set(permitted['edges'])):
            raise ValueError('Scoped revision changed primary topology outside reviewed additions')
        for eid,(a,b,attrs) in new_edges.items():
            if eid in old_edges and old_edges[eid][:2]!=(a,b):
                raise ValueError('Scoped revision rewired primary topology')
            if eid not in old_edges or attrs!=old_edges[eid][2]:refs.update((a,b))
        refs.update(added_nodes)
        for ref,attrs in after.nodes(data=True):
            if ref not in before or attrs!=before.nodes[ref] or changed.intersection(attrs.get('claim_ids',[])):
                refs.add(ref)
        for a,b,attrs in after.edges(data=True):
            if changed.intersection(attrs.get('claim_ids',[])): refs.update((a,b))
    if set(previous.names('primary'))!=set(current.names('primary')):
        raise ValueError('Scoped revision changed primary topology')
    flags={cid.removeprefix('traceability:') for cid in flagged}
    selected=[link['id'] for link in links if link['id'] in flags or changed.intersection(link['claim_ids'])
              or refs.intersection(link['source_refs']+link['target_refs'])]
    return sorted(selected),sorted(changed)


def tasks(root,template,path):
    root=Path(root);prior=validate_checkpoint(path);signature=digest((root/'graph/candidate.json').read_bytes())
    manifest_path=root/'control/reconciliation-batches.json'
    existing=read(manifest_path)
    links=prior['reconciliation']['document']['links']
    current_review=read(root/'outputs/semantic-review.json')
    finding_rows=prior.get('semantic_review',{}).get('defects',[])+current_review.get('defects',[])
    retained=root/'control/semantic-review-reuse.json'
    if retained.exists():finding_rows += [r['review'] for r in read(retained)['rows'] if r['review']['kind']=='comparison' and r['review']['verdict']!='supported']
    diagnosed=set(prior['revision'].get('diagnosed_defect_ids',[]))|{item['id'] for item in finding_rows}
    failed={x['id'].removeprefix('traceability:') for x in prior.get('semantic_review',{}).get('defects',[]) if x['kind']=='comparison'}
    current_failed={x['id'].removeprefix('traceability:') for x in current_review.get('defects',[]) if x['kind']=='comparison'}
    resolved={x['id'].removeprefix('traceability:') for x in prior.get('semantic_review',{}).get('reviews',[]) if x['kind']=='comparison' and x['verdict'] in ('supported','owned-unknown')}-failed-current_failed
    diagnosed={x for x in diagnosed if x.removeprefix('traceability:') not in resolved}
    if existing.get('mode')=='dependency-delta-v1' and existing['primary_sha256']==signature:
        # Later original review findings must not disappear behind an older
        # dependency checkpoint. Append disjoint tasks; never reshuffle live ones.
        original_ids={x['id'] for x in links}
        missing=sorted(({x.removeprefix('traceability:') for x in diagnosed}&original_ids)-set(existing['affected_ids']))
        if not missing:return existing['tasks']
        for start in range(0,len(missing),12):
            ids=missing[start:start+12];name='reconcile_flags_'+signature[:12]+'_'+digest(__import__('json').dumps(ids).encode())[:10]
            packet=root/'control/reconciliation-packets'/(name+'.json')
            write(packet,{'assigned_ids':ids,'previous_links':[x for x in links if x['id'] in ids],
                          'changed_claim_ids':existing['changed_claim_ids'],'diagnosis':prior['revision']['reason'],
                          'flags':[x for x in finding_rows if x['id'].removeprefix('traceability:') in ids]})
            snapshot=root/'control/dependency-revisions'/(signature+'-primary.json');claims=root/'control/dependency-revisions'/(signature+'-claims.json')
            existing['tasks'].append(jobs.task(root,name,template['instructions']+' Reassess ONLY these assigned original failed comparisons against the current primary evidence and shared contract. Preserve exact existing IDs and valid facets. Do not change unrelated comparisons, invent topology, or treat a failed verdict as a pass.',[str(packet),str(snapshot),str(claims),str(root/'evidence/capture.json')],name+'.json',template['schema']))
        existing['affected_ids']=sorted(set(existing['affected_ids'])|set(missing));existing['retained_comparisons']=len(links)-len(existing['affected_ids'])
        jobs.replace_input(root,manifest_path,existing)
        return existing['tasks']
    old_path=root/'control/dependency-revisions'/(digest(Path(path).read_bytes())+'-candidate.json')
    if not old_path.exists(): write(old_path,prior['candidate'])
    previous=GraphStore(old_path);current=GraphStore(root/'graph/candidate.json')
    additions=reviewed_additions(root,previous)
    selected,changed=affected(previous,current,links,diagnosed,additions)
    snapshot=root/'control/dependency-revisions'/(signature+'-primary.json');write(snapshot,read(root/'graph/candidate.json'))
    claims=root/'control/dependency-revisions'/(signature+'-claims.json');write(claims,read(root/'evidence/claims.json'))
    result=[]
    for start in range(0,len(selected),12):
        ids=selected[start:start+12];name='reconcile_delta_'+signature[:12]+'_'+str(start//12+1)
        packet=root/'control/reconciliation-packets'/(name+'.json')
        write(packet,{'assigned_ids':ids,'previous_links':[x for x in links if x['id'] in ids],
                      'changed_claim_ids':changed,'diagnosis':prior['revision']['reason'],
                      'flags':[x for x in finding_rows if x['id'].removeprefix('traceability:') in ids]})
        result.append(jobs.task(root,name,template['instructions']+' Revise ONLY the assigned existing canonical comparisons. Return exactly their existing IDs, preserving their compared facets and all valid uncertainty. Read changed primary claims and new supporting caller facets; retain supported partial correspondence. Do not emit unrelated comparisons or invent topology. Preserve source_classification when still applicable, but do not let a previous classification override the evidence.',[str(packet),str(snapshot),str(claims),str(root/'evidence/capture.json')],name+'.json',template['schema']))
    added_refs={side:sorted(set(current.graphs[side])-set(previous.graphs[side])) for side in ('intended','implemented') if side in current.graphs and side in previous.graphs}
    for side,refs in added_refs.items():
        for start in range(0,len(refs),12):
            name='reconcile_added_'+side+'_'+signature[:12]+'_'+str(start//12+1)
            packet=root/'control/reconciliation-packets'/(name+'.json')
            write(packet,{'assigned_refs':refs[start:start+12],'side':side,'changed_claim_ids':changed})
            instruction=template['instructions']+' Reconcile ONLY the assigned new '+side+' references. Cover every assigned reference. Counterparts may use any evidenced existing opposite-side node. Preserve existing canonical comparisons; emit only new facet-specific records, with IDs prefixed '+name+'::. Never invent a counterpart or treat citation overlap as completeness.'
            result.append(jobs.task(root,name,instruction,[str(packet),str(snapshot),str(claims),str(root/'evidence/capture.json')],name+'.json',template['schema']))
    state={'mode':'dependency-delta-v1','created_at':now(),'primary_sha256':signature,'checkpoint':str(path),
           'affected_ids':selected,'changed_claim_ids':changed,'added_refs':added_refs,'tasks':result,'residual_tasks':[],
           'retained_comparisons':len(links)-len(selected),'repair_allowance_reset':False}
    jobs.replace_input(root,manifest_path,state)
    return result


def residual_tasks(data,job_id):
    """Keep displaced external roles as native one-sided canonical facets."""
    root,_=jobs.job_root(data,job_id);path=root/'control/reconciliation-batches.json';state=read(path)
    prior=validate_checkpoint(state['checkpoint']);original=prior['reconciliation']['document']['links']
    replacements={};added=[]
    for task in state['tasks']:
        if not review.task_state(data,job_id,task['output'])['completed']:raise ValueError('Residual coverage waits for completed dependency tasks')
        packet=read(task['inputs'][0]);links=read(task['output'])['document']['links']
        if 'assigned_ids' in packet:replacements.update((x['id'],x) for x in links)
        else:added.extend(links)
    projected=[replacements.get(x['id'],x) for x in original]+added
    signature=state['primary_sha256'];result=[]
    for side,field in (('intended','source_refs'),('implemented','target_refs')):
        missing=sorted({ref for x in original for ref in x[field]}-{ref for x in projected for ref in x[field]})
        for start in range(0,len(missing),12):
            refs=missing[start:start+12];name='reconcile_retained_'+side+'_'+signature[:12]+'_'+digest(__import__('json').dumps(refs).encode())[:10]
            packet=root/'control/reconciliation-packets'/(name+'.json')
            write(packet,dict(assigned_refs=refs,side=side,one_sided=True,previous_links=[x for x in original if set(x[field])&set(refs)]))
            snapshot=root/'control/dependency-revisions'/(signature+'-primary.json');claims=root/'control/dependency-revisions'/(signature+'-claims.json')
            schema=state['tasks'][0]['schema']
            result.append(jobs.task(root,name,'Retain ONLY the assigned original primary roles displaced by corrected facet-specific pairings. Examine the current immutable primary and original links. Return native one-sided unknown or specified-not-found (intended) / undocumented (implemented) canonical records: references on the assigned side ONLY, empty opposite refs and correspondences. Preserve real source facts and authority; do not invent an implementation identity for an external participant. Cover every assigned reference with current cited claim_ids, concrete scope, owner, impact and next_evidence. IDs must start '+name+'::. These records preserve coverage; they do not assert missing implementation or close source limitations.',[str(packet),str(snapshot),str(claims),str(root/'evidence/capture.json')],name+'.json',schema))
    state['residual_tasks']=result;jobs.replace_input(root,path,state);return result


def assemble(data,job_id,state):
    root,_=jobs.job_root(data,job_id);prior=validate_checkpoint(state['checkpoint'])
    replacements={};additions=[]
    for task in state['tasks']+state.get('residual_tasks',[]):
        if not review.task_state(data,job_id,task['output'])['completed']: raise ValueError('Dependency delta lacks completed analyst receipt')
        packet=read(task['inputs'][0]);links=read(task['output'])['document']['links']
        if 'assigned_refs' in packet:
            side='source_refs' if packet['side']=='intended' else 'target_refs'
            expected=set(packet['assigned_refs']);seen=set()
            for link in links:
                refs=set(link[side])
                opposite='target_refs' if side=='source_refs' else 'source_refs'
                if packet.get('one_sided') and (link[opposite] or link.get('correspondences')):raise ValueError('Retained external role cannot invent a counterpart')
                if not refs or not refs<=expected or not link['id'].startswith(task['name']+'::'):
                    raise ValueError('Added comparison outside assigned topology')
                seen.update(refs)
            if seen!=expected:raise ValueError('Added comparison omitted reviewed topology')
            additions.extend(links);continue
        expected=set(packet['assigned_ids'])
        if len(links)!=len(expected) or {x['id'] for x in links}!=expected: raise ValueError('Dependency delta changed assigned identities')
        replacements.update((x['id'],x) for x in links)
    original=prior['reconciliation'];result=copy.deepcopy(original)
    result['document']['links']=[copy.deepcopy(replacements.get(x['id'],x)) for x in original['document']['links']]
    old_ids={x['id'] for x in result['document']['links']};new_ids=[x['id'] for x in additions]
    if len(new_ids)!=len(set(new_ids)) or old_ids.intersection(new_ids):raise ValueError('Added comparison identity collision')
    result['document']['links'].extend(copy.deepcopy(additions))
    for side in ('source_refs','target_refs'):
        before_refs={ref for x in original['document']['links'] for ref in x[side]}
        after_refs={ref for x in result['document']['links'] for ref in x[side]}
        allowed=set(state.get('added_refs',{}).get('intended' if side=='source_refs' else 'implemented',[]))
        if not before_refs<=after_refs or not after_refs-before_refs<=allowed:
            raise ValueError('Dependency delta changed primary reference coverage')
    state=dict(state,added_comparison_ids=new_ids)
    jobs.replace_input(root,root/'control/reconciliation-batches.json',state)
    jobs.replace_input(root,root/'proposals/reconciliation.json',result)
    write(root/'outputs/dependency-revision.json',dict(state,passed=True,untouched_comparisons_preserved=True))
    return {'comparisons':len(result['document']['links']),'recomputed':len(replacements)}
