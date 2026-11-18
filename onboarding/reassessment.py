"""Audited same-job reassessment bound to unfinished or independently flagged extraction."""
from pathlib import Path
from . import jobs
from .common import read,write,digest,now
from .revisions import fingerprint


def prepare(data,job_id,claim_ids=None,reason=None,task_names=None,defect_ids=None,scope_facets=None):
    root,job=jobs.job_root(data,job_id)
    if job['status'] not in ('blocked','interrupted') or (root/'graph/snapshot.json').exists():
        raise ValueError('Reassessment requires a stopped, unaccepted job')
    manifest=root/'control/extraction-tasks.json';tasks=read(manifest)
    signature=fingerprint();history_path=root/'control/reassessments.json'
    history=read(history_path) if history_path.exists() else []
    if any(r['analysis_fingerprint']==signature for r in history):
        raise ValueError('Unchanged reassessment revision is not permitted')
    requested=set(claim_ids or []);requested_defects=set(defect_ids or [])|requested;extra=set(task_names or []);issues={}
    if requested_defects or extra:
        report=read(root/'outputs/semantic-review.json')
        if not reason or len(reason.strip())<40 or report['snapshot_sha256']!=digest((root/'graph/candidate.json').read_bytes()):
            raise ValueError('Flagged reassessment needs a concrete diagnosis and current independent review')
        issues={x['id']:x for x in report['defects']}
        if not requested_defects or not requested_defects<=issues.keys() or any(issues[c]['kind']!='claim' for c in requested): raise ValueError('Reassessment claim or comparison is not independently flagged')
        if not extra<={t['name'] for t in tasks if t['name'].startswith(('intended_','repo_'))}: raise ValueError('Reassessment evidence owner is not a primary extraction task')
    scope_facets=scope_facets or {}
    if set(scope_facets)-{t['name'] for t in tasks} or any(not isinstance(facets,list) or not facets or any(not isinstance(f,str) or len(f.strip())<20 for f in facets) for facets in scope_facets.values()):
        raise ValueError('Scoped completion needs concrete diagnosed extraction facets')
    selected=[];proposal_bytes={};proposal_values={};proposal_origins={}
    for task in tasks:
        if not task['name'].startswith(('intended_','repo_')): continue
        output=Path(task['output']);origin='completed-proposal'
        if not output.exists():
            spec=task.get('completion_projection');run_path=root/'control/agent-runs'/(task['name']+'.json')
            if not spec or not run_path.exists() or not jobs.cancelled_run(root,read(run_path)['spawn_id']): continue
            output=Path(spec['preimage'])
            if digest(output.read_bytes())!=task['input_hashes'].get(str(output)): raise ValueError('Cancelled extraction preimage changed')
            origin='immutable-preimage-of-natively-cancelled-run'
        raw=output.read_bytes();value=read(output);proposal_bytes[task['name']]=raw;proposal_values[task['name']]=value;proposal_origins[task['name']]=origin
        metadata=value.get('document',{}).get('metadata',{})
        flagged=requested.intersection(c['id'] for c in value.get('claims',[]))
        if task['name'] in extra or flagged or task['name'] in {cid for cid in requested_defects if issues[cid]['kind']=='extraction'} or (any(metadata.get(k) is False for k in ('assessment_complete','extraction_complete'))) or metadata.get('remaining_in_scope_gaps'):
            selected.append(task)
    if not selected: raise ValueError('No incomplete or independently flagged extraction to reassess')
    if requested-{c['id'] for t in selected for c in proposal_values[t['name']].get('claims',[])}: raise ValueError('Flagged claim has no extraction owner')
    # A stopped job can still have a live analyst after an external interruption.
    for receipt in (root/'control/agent-runs').glob('*.json'):
        run=read(receipt)
        if run['state']!='running': continue
        import os
        state=Path(os.environ.get('KIROCREW_HOME',str(Path.home()/'.kiro/crew')))/'subagents'/run['spawn_id']/'state.json'
        if (not state.exists() or not read(state).get('result_complete')) and not jobs.cancelled_run(root,run['spawn_id']):
            raise ValueError('Reassessment cannot revise a job with active analysts')
    receipt={'created_at':now(),'analysis_fingerprint':signature,'reason':reason or 'Document triage was incorrectly accepted while extraction explicitly remained incomplete. Reassess only those shards under the fail-closed completeness contract.','tasks':[],'repair_budget_reset':False,'diagnosed_defect_ids':sorted(requested_defects)}
    updated={}
    for task in selected:
        prior=proposal_bytes[task['name']];preimage=root/'control/reassessment-inputs'/(digest(prior)+'.json')
        preimage.parent.mkdir(parents=True,exist_ok=True)
        if preimage.exists() and preimage.read_bytes()!=prior: raise ValueError('Reassessment preimage changed')
        if not preimage.exists(): preimage.write_bytes(prior)
        packet=root/'control/reassessment-packets'/(task['name']+'-'+signature+'.json')
        write(packet,{'reason':receipt['reason'],'previous_task_sha256':digest((root/'control/tasks'/(task['name']+'.json')).read_bytes()),'previous_proposal_sha256':digest(prior),'previous_proposal_origin':proposal_origins[task['name']],'flags':[issues[cid] for cid in sorted(requested_defects) if task['name'] in extra or cid==task['name'] or cid in {c['id'] for c in proposal_values[task['name']].get('claims',[])}]})
        previous=read(preimage);meta=previous.get('document',{}).get('metadata',{})
        unfinished=bool(any(meta.get(k) is False for k in ('assessment_complete','extraction_complete')) or meta.get('remaining_in_scope_gaps') or task['name'] in {cid for cid in requested_defects if issues[cid]['kind']=='extraction'})
        own_flags=requested.intersection(c['id'] for c in previous.get('claims',[]))
        slots={};repository=None
        if (task['name'] in extra or unfinished) and task['name'].startswith('repo_') and (root/'evidence/capture.json').exists():
            cap=read(root/'evidence/capture.json')
            repository=next((repo for repo,b in cap['baselines'].items() if str(root/b['local_path']) in task['inputs']),None)
            if repository:
                slots={'graph:reassessment-evidence-'+digest((cid+task['name']).encode())[:16]:issues[cid] for cid in sorted(requested_defects) if issues[cid]['kind']=='comparison'}
        facets=scope_facets.get(task['name'],[])
        if facets and (not unfinished or not repository): raise ValueError('New scoped extraction facets require an explicitly incomplete pinned repository')
        for facet in facets:
            cid='graph:scope-evidence-'+digest((task['name']+facet).encode())[:16]
            slots[cid]={'kind':'extraction','id':task['name'],'reason':facet}
        sparse=unfinished and bool(repository) and bool(slots or own_flags)
        claim_only=(bool(own_flags) or bool(slots)) and not unfinished and (task['name'] not in extra or bool(slots))
        schema={'claim_updates':[{'id':'exact flagged claim ID','statement':'corrected fully qualified claim','status':'supported|inferred|unknown','owner':'accountable role','sources':[]}]} if claim_only else task['schema']
        if claim_only and slots: schema.update(new_claims=[],node_claim_updates=[])
        if sparse:
            schema={'claim_updates':[],'completion_metadata':{'assessment_complete':False,'extraction_complete':False,'completion_scope':'Original configured scope examined','completion_evidence':{},'remaining_in_scope_gaps':[]}}
            if slots: schema.update(new_claims=[],node_claim_updates=[])
        revised=jobs.task(root,task['name'],task['instructions']+' Audited reassessment: correct the independently flagged claims in the packet under the diagnosed reusable contract fix, preserving unrelated verified content. For explicitly unfinished extraction: read all supplied LOCAL documents; triage completion alone is not graph extraction. Extract evidenced in-scope exchanges with exact ordering and qualified authority. Keep dependency-only internals in context. Set document.metadata.assessment_complete and extraction_complete truthfully, and document scope limitations. A tool failure remains an incomplete assessment; do not report it as completed source analysis.',task['inputs']+[str(packet),str(preimage)],Path(task['output']).name,schema)
        if claim_only:
            revised['instructions']+=' For this claim-only revision return ONLY the assigned schema fields; claim_updates must contain exactly the flagged existing claim IDs. Re-read their local sources and provide complete corrected claim objects. The app preserves every other claim, graph object and metadata field from the immutable preimage; do not return a replacement document or triage updates.'
            revised['claim_projection']={'preimage':str(preimage),'claim_ids':sorted(own_flags),'review_snapshot_sha256':report['snapshot_sha256']}
            if slots:
                revised['claim_projection'].update(new_claim_slots=slots,repository=repository)
                revised['instructions']+=' Optional new_claims may use only the assigned new_claim_slots IDs in the task projection and exact citations from its assigned repository. Omit slots not needed. node_claim_updates may only add these new IDs to existing owned node IDs; do not add nodes, edges or change existing metadata. Existing claim_updates must still match exactly the flagged existing claim IDs (possibly empty). Inspect the complete conditional producer/encoder/client-profile/reply chain and every bypass before writing each new claim.'
            write(root/'control/tasks'/(task['name']+'.json'),revised)
        if unfinished:
            revised['completion_projection']={'preimage':str(preimage),'claim_ids':sorted(own_flags),'new_claim_slots':slots,'repository':repository,'review_snapshot_sha256':report['snapshot_sha256'] if requested_defects else None,'sparse':sparse}
            if sparse:
                revised['instructions']+=' Return ONLY the sparse delta schema, never re-emit the prior extraction. Examine the original configured scope, all diagnosed remaining scope facets and supplied caller chains. claim_updates must match the assigned flagged IDs exactly; use only assigned new_claim_slots for new evidence and attach only to existing owned nodes. completion_metadata must contain all five specified fields, preserving genuine remaining in-scope gaps. The app materializes every untouched claim, graph object and metadata field from the immutable preimage. Set both completion flags false if original-scope examination is unfinished. Do not merely repeat known gaps without examining their pinned local implementations. Assigned slots and concrete facet diagnoses: '+str(slots)
            else:
                revised['instructions']+=' Return the full prior extraction envelope, keeping all unflagged claims and every existing graph object and metadata field unchanged. Add only assigned missing-evidence claim slots to existing nodes. Completion may revise only assessment_complete, extraction_complete, completion_scope, completion_evidence and remaining_in_scope_gaps metadata. Examine the original configured in-scope modules/exchanges, not just flagged examples; record examined scope and any remaining gaps truthfully. Do not invent topology to mark completion.'
            write(root/'control/tasks'/(task['name']+'.json'),revised)
        updated[task['name']]=revised
        receipt['tasks'].append({'name':task['name'],'packet':str(packet),'previous_task_sha256':read(packet)['previous_task_sha256'],'previous_proposal_sha256':read(packet)['previous_proposal_sha256'],'mode':'flagged-claims' if claim_only else 'scoped-extraction','claim_ids':sorted(own_flags),'new_claim_slots':sorted(slots)})
    jobs.replace_input(root,manifest,[updated.get(t['name'],t) for t in tasks])
    write(history_path,history+[receipt])
    jobs.event(data,job,'reassessment','Audited scoped extraction revision prepared; prior proposals, task receipts and spent repair budgets retained',job['progress'],'blocked')
    return receipt
