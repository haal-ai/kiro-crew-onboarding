"""Parallel closure of explicitly recorded extraction gaps; no synthetic acceptance."""
from . import native_runs
import copy
from pathlib import Path
from . import jobs,review
from .common import read,write,digest,now
from .revisions import fingerprint
from .claim_patch import materialize
from .evidence import verify_claims


def prepare(data,job_id,task_name,reason):
    root,job=jobs.job_root(data,job_id)
    if job['status'] not in ('blocked','interrupted') or (root/'graph/snapshot.json').exists(): raise ValueError('Scope completion requires a stopped, unaccepted job')
    if not reason or len(reason.strip())<40: raise ValueError('Scope completion requires a concrete diagnosis')
    manifest=root/'control/extraction-tasks.json';originals=read(manifest)
    original=next(t for t in originals if t['name']==task_name)
    if not review.task_state(data,job_id,original['output'])['completed']: raise ValueError('Scope completion requires an authentic collected partial proposal; resume existing runs')
    if not original.get('completion_batches'): review.attest_review_transport(root,original)
    value=read(original['output']);metadata=value['document'].get('metadata',{});gaps=metadata.get('remaining_in_scope_gaps')
    if metadata.get('extraction_complete') is not False or not isinstance(gaps,list) or not gaps or any(not isinstance(g,dict) or not g.get('scope') or not g.get('gap') or not g.get('owner') for g in gaps):
        raise ValueError('Scope completion requires explicit owned local extraction gaps')
    if original.get('completion_batches'):
        previous_packet=read(original['inputs'][0]);prior_scopes=metadata.get('completion_evidence',{}).get('scope_batches',[])
        if not any(scope.get('closed') is True for scope in prior_scopes) or gaps==previous_packet['recorded_gaps']:
            raise ValueError('Unchanged scope reassessment is not permitted; no closed scope progress')
    for receipt_path in native_runs.receipts(root):
        run=read(receipt_path)
        if run['state']!='running' or jobs.cancelled_run(root,run['spawn_id']): continue
        import os
        state=Path(os.environ.get('KIROCREW_HOME',str(Path.home()/'.kiro/crew')))/'subagents'/run['spawn_id']/'state.json'
        if not state.exists() or not read(state).get('result_complete'): raise ValueError('Scope completion cannot revise active analyst inputs')
    cap=read(root/'evidence/capture.json')
    repository=next((repo for repo,b in cap['baselines'].items() if str(root/b['local_path']) in original['inputs']),None)
    if not repository: raise ValueError('Scope owner must have one assigned pinned repository')
    raw=Path(original['output']).read_bytes();preimage=root/'control/reassessment-inputs'/(digest(raw)+'.json')
    if not preimage.exists():preimage.parent.mkdir(parents=True,exist_ok=True);preimage.write_bytes(raw)
    if preimage.read_bytes()!=raw: raise ValueError('Scope preimage changed')
    signature=digest((digest(raw)+fingerprint()).encode());batches=[];slots={}
    schema={'claim_updates':[],'new_claims':[{'id':'one assigned slot ID','statement':'exact qualified local facts and conditional outcomes','status':'supported|inferred|unknown','owner':'supplied accountable role','sources':[{'source_id':'captured repository source ID','version':'full captured commit','path':'exact relative file path','symbol':'actual symbol when available','line_start':1,'line_end':1,'excerpt_sha256':'computed SHA256 of exact pinned lines'}]}],'node_claim_updates':[{'id':'exact existing owned raw node ID','claim_ids':['assigned new claim ID']}],
            'completion_metadata':{'assessment_complete':False,'extraction_complete':False,'completion_scope':'Assigned recorded gap only','completion_evidence':{'examined_files':[],'conditional_chains':[],'coverage_limitations':[]},'remaining_in_scope_gaps':[]}}
    for index,gap in enumerate(gaps,1):
        own_slots={'graph:scope-evidence-'+digest((signature+str(index)+str(slot)).encode())[:16]:gap for slot in range(4)}
        slots.update(own_slots);name=task_name+'_scope_'+signature[:10]+'_'+str(index)
        packet=root/'control/scope-packets'/(name+'.json');write(packet,{'assigned_gap':gap,'reason':reason,'preimage_sha256':digest(raw),'slots':own_slots})
        instructions='Examine and close ONLY the exact assigned available-local-source gap in the packet. This is code-only evidence from the assigned pinned repository; preserve the configured solution boundary and external implementation/execution unknowns. Read every named local operation and its enclosing eligibility, producer, encoder, profile, reply, error and non-error bypass chains needed for this gap. Locate remaining concrete local paths if the packet identifies a partial chain. Return sparse claims only; never re-emit inherited claims or topology. New claims use only assigned slots and attach to existing owned nodes. Use compact code citations with computed exact-line hashes for long ranges, retaining a short exact excerpt only when useful. Never invent hashes or facts.'
        task=jobs.task(root,name,instructions,[str(packet),str(preimage),str(root/'evidence/capture.json'),str(root/cap['baselines'][repository]['local_path'])],name+'.json',schema)
        task['completion_projection']={'sparse':True,'preimage':str(preimage),'claim_ids':[],'new_claim_slots':own_slots,'repository':repository,'review_snapshot_sha256':None}
        task['instructions']+=' For this auxiliary scope task, the two completion flags concern ONLY its assigned recorded gap. Other batches examine the other gaps; the app combines their results and a separate independent reviewer audits the original repository scope. A claim that the entire repository is complete is outside this task. completion_evidence must include nonempty examined_files and conditional_chains lists. Put only genuinely unfinished available-local-source examination in remaining_in_scope_gaps; retain external dependencies and deployed behavior as explicit limitations, not invented implementation. Return ONLY claim_updates:[], new_claims, node_claim_updates and completion_metadata.'
        write(root/'control/tasks'/(name+'.json'),task);batches.append(task)
    packet=root/'control/scope-packets'/(task_name+'-'+signature+'-manifest.json')
    write(packet,{'preimage':str(preimage),'original_task_sha256':digest((root/'control/tasks'/(task_name+'.json')).read_bytes()),'recorded_gaps':gaps,'tasks':batches,'reason':reason})
    parent=jobs.task(root,task_name,'App-owned assembly of authentic scope batches for the original configured IMPLEMENTED DFD of the entire assigned pinned repository within the solution boundary. Batches close recorded gaps; independent acceptance must still examine original-scope completeness. No separate analyst is launched for this parent.',[str(packet),str(preimage),str(root/'evidence/capture.json'),str(root/cap['baselines'][repository]['local_path'])],Path(original['output']).name,original['schema'])
    parent.update(completion_batches=batches,completion_assembly={'preimage':str(preimage),'claim_ids':[],'new_claim_slots':slots,'repository':repository,'review_snapshot_sha256':None})
    write(root/'control/tasks'/(task_name+'.json'),parent);jobs.replace_input(root,manifest,[parent if t['name']==task_name else t for t in originals])
    history=root/'control/reassessments.json';items=read(history) if history.exists() else []
    receipt={'created_at':now(),'analysis_fingerprint':fingerprint(),'reason':reason,'tasks':[{'name':task_name,'mode':'recorded-scope-batches','batches':[t['name'] for t in batches],'packet':str(packet),'previous_proposal_sha256':digest(raw)}],'repair_budget_reset':False,'diagnosed_defect_ids':[item['id'] for item in read(root/'outputs/semantic-review.json')['defects']] if (root/'outputs/semantic-review.json').exists() else []}
    write(history,items+[receipt]);jobs.event(data,job,'reassessment','Prepared disjoint analysts for '+str(len(batches))+' explicitly recorded local gaps; existing claims and repair history retained',job['progress'],'blocked')
    return receipt


def assemble(data,job_id,name):
    root,_=jobs.job_root(data,job_id);task=read(root/'control/tasks'/(name+'.json'));spec=task['completion_assembly'];before=read(spec['preimage']);old_ids={c['id'] for c in before['claims']}
    fresh=[];attachments={};remaining=[];evidence=[];proof=[];complete=True
    for batch in task['completion_batches']:
        if not review.task_state(data,job_id,batch['output'])['completed']: raise ValueError('Scope batch lacks a completed analyst receipt')
        transport=review.attest_review_transport(root,batch);value=read(batch['output']);m=value['document']['metadata'];facts=[c for c in value['claims'] if c['id'] not in old_ids]
        details=m.get('completion_evidence',{})
        if not details.get('examined_files') or not details.get('conditional_chains'): raise ValueError('Scope batch lacks concrete examined-file and conditional-chain evidence')
        closed=m.get('assessment_complete') is True and m.get('extraction_complete') is True and not m.get('remaining_in_scope_gaps')
        if closed and not facts: raise ValueError('Closed local gap requires supporting primary evidence')
        complete=complete and closed;remaining.extend(m.get('remaining_in_scope_gaps',[]));fresh.extend(facts)
        if not closed and not m.get('remaining_in_scope_gaps'): remaining.append({'scope':batch['name'],'gap':'Assigned examination remains incomplete','owner':'solution-owner'})
        for node in value['document']['nodes']:
            extra=[cid for cid in node['claim_ids'] if cid not in old_ids]
            if extra:attachments.setdefault(node['id'],[]).extend(extra)
        evidence.append({'task':batch['name'],'scope':m.get('completion_scope'),'evidence':details,'closed':closed})
        proof.append({'name':batch['name'],'output_sha256':digest(Path(batch['output']).read_bytes()),'transport':transport})
    delta={'claim_updates':[],'new_claims':fresh,'node_claim_updates':[{'id':nid,'claim_ids':list(dict.fromkeys(ids))} for nid,ids in attachments.items()]}
    projected,projection=materialize(root,dict(task,claim_projection=spec),delta)
    projected['document']['metadata'].update(assessment_complete=complete,extraction_complete=complete,
        completion_scope=('All '+str(len(task['completion_batches']))+' recorded local-source gaps reported closed' if complete else 'Recorded local-source gap examination remains incomplete')+'; prior qualified facts, topology and coverage history retained. Independent original-scope acceptance remains required.',
        completion_evidence={'scope_batches':evidence,'inherited_completion_evidence':before['document']['metadata'].get('completion_evidence')},remaining_in_scope_gaps=remaining)
    cap=read(root/'evidence/capture.json');check=verify_claims({c['id']:c for c in projected['claims']},root,cap['records'],cap['baselines'])
    if not check['passed']: raise ValueError('Combined scoped extraction failed exact-source verification')
    write(task['output'],projected)
    receipt={'contract':'completed-scope-batches-v1','state':'completed','task_sha256':digest((root/'control/tasks'/(name+'.json')).read_bytes()),'output_sha256':digest(Path(task['output']).read_bytes()),'batches':proof,'recorded_at':now(),'scope_complete':complete,'counter_verification':check,'projection':projection}
    write(native_runs.receipt(root,name,write=True),receipt);write(root/'outputs/scope-completion.json',receipt)
    return {'completed_batches':len(proof),'scope_complete':complete,'remaining_gaps':remaining,'verified_citations':check['verified_citations']}


def task_state(data,job_id,task):
    root,_=jobs.job_root(data,job_id);output=Path(task['output']);receipt_path=native_runs.receipt(root,task['name'])
    state={'ready':output.is_file(),'completed':False}
    if not output.is_file() or not receipt_path.is_file():return state
    receipt=read(receipt_path)
    if receipt.get('contract')!='completed-scope-batches-v1' or receipt.get('state')!='completed' or receipt['task_sha256']!=digest((root/'control/tasks'/(task['name']+'.json')).read_bytes()) or receipt['output_sha256']!=digest(output.read_bytes()):return state
    for source,sha in task['input_hashes'].items():
        if digest(Path(source).read_bytes())!=sha:raise ValueError('Composite scope input changed')
    proof={p['name']:p for p in receipt['batches']}
    if len(proof)!=len(receipt['batches']) or set(proof)!={b['name'] for b in task['completion_batches']}: raise ValueError('Composite scope batch identity changed')
    for batch in task['completion_batches']:
        if not review.task_state(data,job_id,batch['output'])['completed'] or proof[batch['name']]['output_sha256']!=digest(Path(batch['output']).read_bytes()) or review.attest_review_transport(root,batch)!=proof[batch['name']]['transport']:
            raise ValueError('Composite scope analyst evidence changed')
    state['completed']=True;return state
