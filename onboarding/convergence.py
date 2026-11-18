"""Explicit bounded diagnosis queue. Never retries the full extraction pipeline."""
from pathlib import Path
from . import jobs, review
from .common import read, write, digest, contained
from .review_diagnosis import diagnose


def claim_updates(row):
    many=row.get('proposed_claim_updates');one=row.get('proposed_claim_update')
    if many is not None:
        if one is not None or not isinstance(many,list) or any(not isinstance(x,dict) for x in many):raise ValueError('Ambiguous proposed claim update format')
        return many
    return [one] if one is not None else []



def correction_response_schema(snapshot_sha256, claims, propose_claim_updates=False, target_claim_ids=None):
    row=dict(key='exact selected finding key',decision='substantive|schema-only|owned-unknown|needs-evidence',reason='independent exact source reasoning',obligations=[dict(category='factual-falsehood|missing-local-citation|lost-condition-or-authority|missing-flow-or-scope|explicit-unknown|schema-only',reason='specific obligation',evidence=[dict(path='exact input path',locator='source lines or document passage',excerpt='verbatim source')])])
    if target_claim_ids is not None:
        # Show the same complete target identities required by collection.
        # These are templates, not pre-approved corrections.
        row['proposed_claim_updates']=[claims[cid] for cid in target_claim_ids]
    elif propose_claim_updates:
        row['proposed_claim_update']=next(iter(claims.values()),None)
    return dict(snapshot_sha256=snapshot_sha256,adjudications=[row])


def prepare(data, job_id, finding_keys, evidence_paths=(), propose_claim_updates=False, feedback_task=None,target_claim_ids=None):
    root, job = jobs.job_root(data, job_id)
    if job['status'] not in ('blocked', 'interrupted') or (root/'graph/snapshot.json').exists():
        raise ValueError('Diagnosis needs a stopped unaccepted job')
    if not finding_keys or len(finding_keys)>4 or len(set(finding_keys)) != len(finding_keys):
        raise ValueError('Select one to four exact findings per bounded diagnosis')
    diagnosis = diagnose(root)
    found={x['key']:x for x in diagnosis['findings']}
    if not set(finding_keys)<=set(found):
        raise ValueError('Diagnosis selection is outside retained findings')
    graph=read(root/'graph/candidate.json')
    claims={cid:graph['claims'][cid] for key in finding_keys for cid in found[key]['claim_dependencies']}
    if target_claim_ids is not None:
        if not propose_claim_updates or len(finding_keys)!=1 or found[finding_keys[0]]['kind']!='comparison' or not 1<=len(target_claim_ids)<=4 or len(set(target_claim_ids))!=len(target_claim_ids) or not set(target_claim_ids)<=set(claims):raise ValueError('Comparison correction targets must be one to four actual dependent primary claims')
        claims={cid:claims[cid] for cid in target_claim_ids}
    # Extraction findings supply their exact reason and explicit extra evidence,
    # rather than copying the entire large original repository proposal.
    sources=[];feedback=None;review_context=[]
    cap=read(root/'evidence/capture.json')
    if feedback_task is not None:
        if not propose_claim_updates:raise ValueError('Review feedback requires exact claim corrections')
        queue=read(root/'control/convergence-queue.json')
        matches=[t for t in queue['tasks'] if t['name']==feedback_task and t.get('delta_review_projection')]
        if len(matches)!=1 or feedback_task not in queue['collected']:
            raise ValueError('Feedback requires a collected independent delta review')
        reviewer=matches[0]
        if not review.task_state(data,job_id,reviewer['output'])['completed']:
            raise ValueError('Feedback reviewer is incomplete')
        transport=review.attest_review_transport(root,reviewer)
        from .delta_review import validate
        checked=validate(root,reviewer,transport)
        failed={r['id']:r for r in checked['reviews'] if r['verdict']!='supported'}
        if not set(finding_keys)<={'claim:'+cid for cid in failed}:
            raise ValueError('Feedback must select only independently rejected exact claims')
        review_context=reviewer['inputs']+[reviewer['output']]
        review_packet=read(reviewer['delta_review_projection']['packet'])
        sources+=[p for item in review_packet['items'] if 'claim:'+item['id'] in finding_keys for p in item['evidence_paths']]
        feedback=dict(task=feedback_task,transport=transport,output_sha256=digest(Path(reviewer['output']).read_bytes()),
                      failed_reviews=[failed[k.removeprefix('claim:')] for k in finding_keys])
        # A review can name an exact captured page omitted from the author's
        # inputs. Include that pinned local evidence, never fetch or invent it.
        allowed_sources={s['source_id'] for c in claims.values() for s in c['sources']}
        reasons=' '.join(found[k]['original']['reason'] for k in finding_keys)+' '+str(feedback['failed_reviews'])
        import re
        for rec in cap['records']:
            pid=str(rec.get('page_id',''))
            if rec['source_id'] in allowed_sources and pid and re.search(r'(?<![0-9])'+re.escape(pid)+r'(?![0-9])',reasons):
                sources.append(str(contained(root,rec['local_path'])))
    for claim in claims.values():
        for source in claim['sources']:
            if source.get('path'):
                b=cap['baselines'][source['repository']]
                sources.append(str(contained(root,Path(b['local_path'])/source['path'])))
            else:
                for rec in cap['records']:
                    if source['source_id']==rec['source_id'] and source['uri']==rec['uri'] and str(source['version'])==str(rec['version']):
                        sources.append(str(contained(root,rec['local_path'])))
    ancestor_context=[]
    cited_pages={s.get('uri') for c in claims.values() for s in c['sources']}
    for record in cap['records']:
        if record['uri'] not in cited_pages:continue
        for ancestor in cap['records']:
            if ancestor['source_id']==record['source_id'] and str(ancestor.get('page_id')) in {str(a) for a in record.get('ancestors',[])}:
                raw=contained(root,ancestor['local_path'])
                import re
                if re.search(r'work in progress|outdated|superseded|provisional|converted to|pending',raw.read_text(),re.I):
                    sources.append(str(raw));ancestor_context.append(dict(child_uri=record['uri'],ancestor_uri=ancestor['uri'],ancestor_version=ancestor['version'],path=str(raw),note='Inspect applicability; ancestry alone does not settle authority.'))
    sources+= [str(contained(root,p)) for p in evidence_paths]
    if any(not Path(p).is_file() for p in sources):
        raise ValueError('Diagnosis evidence must be retained local files')
    extraction_context={}
    for key in finding_keys:
        item=found[key]
        if item['kind']!='extraction':continue
        extraction=next(t for t in read(root/'control/extraction-tasks.json') if t['name']==item['id'])
        original=Path(extraction['output']);value=read(original)
        extraction_context[item['id']]=dict(proposal=str(original),proposal_sha256=digest(original.read_bytes()),metadata={k:v for k,v in value['document'].get('metadata',{}).items() if k in ('scope','task_scope','assessment_complete','extraction_complete','completion_scope','remaining_in_scope_gaps')},nodes=[{k:n[k] for k in ('id','kind','label','claim_ids') if k in n} for n in value['document']['nodes']],edges=value['document']['edges'],cited_code_paths=sorted({s['path'] for c in value.get('claims',[]) for s in c['sources'] if s.get('path')}),selected_file_citation_counts={p:sum(any(s.get('path') and str(contained(root,Path(cap['baselines'][s['repository']]['local_path'])/s['path']))==p for s in c['sources']) for c in value.get('claims',[])) for p in sources if '/repos/' in p})
        sources.append(str(original))
    packet_value=dict(capture_sha256=digest((root/'evidence/capture.json').read_bytes()),propose_claim_updates=propose_claim_updates,ancestor_context=ancestor_context,snapshot_sha256=diagnosis['snapshot_sha256'],review_sha256=diagnosis['review_sha256'],analysis_contract=diagnosis['analysis_contract'],extraction_context=extraction_context,findings=[found[k] for k in finding_keys],claims=claims,boundary=job['boundary'],evidence_paths=sorted(set(sources)),instruction='Independently corroborate ONLY selected findings. Split mixed complaints; optional primary field absence alone is schema-only. Verify source support and concrete conditions/authority. A preserved unknown is not a factual error. A missing local producer chain is distinct from an external implementation. Do not approve extraction completeness or semantic acceptance from these selected examples. Return exact evidence pointers and minimal correction obligations, without modifying graphs or files.')
    if feedback is not None:
        packet_value['review_feedback']=feedback
        packet_value['review_context_paths']=sorted(set(review_context))
        packet_value['instruction']+=' Resolve the selected independent review defects and preservation gaps as well as the original finding. Inspect the prior proposed claim and its review packet. Corroborate the feedback against immutable primary sources; a reviewer assertion alone is not factual evidence. Preserve all legitimate original facts and prior valid corrections; return only selected minimally corrected claims for fresh independent exact-delta review.'
    if target_claim_ids is not None:
        packet_value['target_claim_ids']=list(target_claim_ids)
        packet_value['instruction']+=' This original COMPARISON finding identifies obligations in the explicitly assigned primary claim IDs. Independently corroborate those exact primary assertions against their own sources. For a substantive finding return proposed_claim_updates containing each complete minimally corrected assigned claim with the SAME ID; preserve all legitimate facts and qualify authority with its own exact citations. Do not modify the comparison, unrelated claims, topology or completion metadata. For a schema-only finding return proposed_claim_updates:[] and explicit source-backed reasoning. These are primary corrections linked to the original finding, not fabricated claim-review verdicts.'
    elif propose_claim_updates:
        if any(found[k]['kind']!='claim' for k in finding_keys):raise ValueError('Claim correction proposals require claim findings only')
        packet_value['instruction']+=' For each substantive claim finding also return proposed_claim_update containing the complete minimally corrected standalone claim with the SAME id, owner, preserved legitimate facts and explicit source restrictions/authority; every material assertion needs its own exact citations. Read every supplied local source and relevant ancestor qualifier. Do not shorten away valid detail to evade verification. Schema-only findings keep the original claim byte-identical and return proposed_claim_update:null. When evidence is insufficient return needs-evidence with an owned concrete gap, never invent a correction. Proposed updates are separately verified and remain unapplied until app-owned audited projection and semantic review.'
    registration_ids={r['id'] for r in cap.get('source_register',[]) if any(r['id'] in found[k]['original']['reason'] and ('source register' in found[k]['original']['reason'].lower() or 'source_register' in found[k]['original']['reason']) for k in finding_keys)}
    if registration_ids:
        from .registration_evidence import citation
        packet_value['registration_citations']=[citation(root,cap,sid) for sid in sorted(registration_ids)]
        packet_value['evidence_paths']=sorted(set(packet_value['evidence_paths'])|{str(root/'evidence/capture.json')})
        packet_value['instruction']+=' Supplied registration_citations evidence only literal captured owner labels, not verified accountability, product implementation, examination or scope completion. Preserve the real registered role and its unresolved accountability; never invent an owner or retrieval time.'
    if propose_claim_updates: packet_value['response_contract']='complete-claim-corrections-v2'
    signature=digest(__import__('json').dumps(packet_value,sort_keys=True).encode())
    name='convergence_'+signature[:20]
    packet=root/'control/convergence-packets'/(name+'.json')
    jobs.replace_input(root,packet,packet_value)
    task=jobs.task(root,name,packet_value['instruction'],[str(packet)]+packet_value['evidence_paths']+packet_value.get('review_context_paths',[]),name+'.json',correction_response_schema(diagnosis['snapshot_sha256'],claims,propose_claim_updates,target_claim_ids))
    path=root/'control/convergence-queue.json'
    queue=read(path) if path.exists() else {'tasks':[],'collected':[]}
    if not any(t['name']==name for t in queue['tasks']):queue['tasks'].append(task)
    write(path,queue)
    return task


def pending(data, job_id, limit=4):
    root,_=jobs.job_root(data,job_id);path=root/'control/convergence-queue.json'
    if not path.exists():return []
    queue=read(path)
    # A completed queue remains a stop barrier. It must never fall through to
    # an unchanged broad retry on a later Run click.
    if not isinstance(limit,int) or not 1<=limit<=4:raise ValueError('Bounded diagnosis runs at most four tasks at once')
    return [t for t in queue['tasks'] if t['name'] not in queue['collected']][:limit]


def collect(data, job_id, partial=False):
    root,_=jobs.job_root(data,job_id);path=root/'control/convergence-queue.json';queue=read(path)
    rows=[];flows=[];updates=[];flow_reviews=[];claim_reviews=[];supplemental=[];retained_tasks=[]
    aggregate_path=root/'outputs/convergence-adjudications.json';previous=read(aggregate_path) if aggregate_path.exists() else None
    current=digest((root/'graph/candidate.json').read_bytes()) if previous is not None and queue['collected'] else None
    from .convergence_history import stale,retained
    for task in queue['tasks']:
        if task['name'] in queue['collected'] and previous is not None and stale(root,task,current):
            historical,proof=retained(root,task,previous)
            rows.extend(historical['adjudications']);updates.extend(historical['proposed_claim_updates']);flows.extend(historical['proposed_flow_deltas']);flow_reviews.extend(historical['independent_flow_reviews']);claim_reviews.extend(historical['independent_claim_reviews']);supplemental.extend(historical['supplemental_pinned_evidence'])
            retained_tasks.append(dict(task=task['name'],native_proof=proof,current_approval=False))
            continue
        if not review.task_state(data,job_id,task['output'])['completed']:
            if partial:continue
            raise ValueError('Bounded diagnosis lacks completed native analyst receipt')
        transport=review.attest_review_transport(root,task)
        if task.get('decision_adjudication'):
            from .decision_ledger import apply_adjudication
            apply_adjudication(root,task,transport)
            if task['name'] not in queue['collected']:queue['collected'].append(task['name'])
            continue
        if task.get('review_contract_projection'):
            from .review_reuse import validate_contract
            validate_contract(root,task,transport)
            if task['name'] not in queue['collected']:queue['collected'].append(task['name'])
            continue
        if task.get('delta_review_projection'):
            from .delta_review import validate
            claim_reviews.append(validate(root,task,transport))
            if task['name'] not in queue['collected']:queue['collected'].append(task['name'])
            continue
        if task.get('flow_review_projection'):
            spec=task['flow_review_projection'];value=read(task['output'])
            if spec['snapshot_sha256']!=digest((root/'graph/candidate.json').read_bytes()) or spec['proposal_sha256']!=digest(Path(spec['proposal']).read_bytes()) or value.get('proposal_sha256')!=spec['proposal_sha256']:raise ValueError('Stale additive flow review')
            expected={(x['kind'],x['id']) for x in spec['expected']};seen=set()
            for row in value['reviews']:
                key=row['kind'],row['id']
                if key not in expected or key in seen or row.get('verdict') not in ('supported','owned-unknown','defect') or not row.get('reason'):raise ValueError('Flow review omitted, duplicated or invented an object')
                seen.add(key)
            if seen!=expected:raise ValueError('Flow review omitted appended objects')
            flow_reviews.append(dict(task=task['name'],proposal=spec['proposal'],proposal_sha256=spec['proposal_sha256'],reviews=value['reviews'],passed=all(r['verdict']=='supported' for r in value['reviews']),original_scope_complete=False))
            if task['name'] not in queue['collected']:queue['collected'].append(task['name'])
            continue
        if task.get('flow_projection'):
            spec=task['flow_projection']
            if spec['review_snapshot_sha256']!=digest((root/'graph/candidate.json').read_bytes()):raise ValueError('Stale flow proposal')
            ingest=read(root/'control/result-ingest'/(task['name']+'.json'))
            projection=ingest.get('projection',{})
            if projection.get('contract')!='additive-flow-projection-v1' or not projection.get('verified_citations'):raise ValueError('Flow proposal lacks verified additive evidence')
            flows.append(dict(task=task['name'],output=task['output'],output_sha256=digest(Path(task['output']).read_bytes()),projection=projection,applied_to_primary=False,independent_semantic_review='pending'))
            if task['name'] not in queue['collected']:queue['collected'].append(task['name'])
            continue
        packet=read(task['inputs'][0]);value=read(task['output'])
        if packet['snapshot_sha256']!=digest((root/'graph/candidate.json').read_bytes()) or packet['review_sha256']!=digest((root/'outputs/semantic-review.json').read_bytes()) or value.get('snapshot_sha256')!=packet['snapshot_sha256']:
            raise ValueError('Stale diagnosis cannot adjudicate changed findings')
        if packet.get('capture_sha256') and packet['capture_sha256']!=digest((root/'evidence/capture.json').read_bytes()):raise ValueError('Diagnosis capture changed')
        expected={f['key'] for f in packet['findings']};seen=set()
        for row in value['adjudications']:
            proposed=claim_updates(row)
            if row['key'] not in expected or row['key'] in seen or row.get('decision') not in ('substantive','schema-only','owned-unknown','needs-evidence') or not row.get('reason') or not row.get('obligations'):
                raise ValueError('Diagnosis omitted, duplicated or invented a finding or obligation')
            for obligation in row['obligations']:
                if obligation.get('category') not in packet['analysis_contract']['finding_classes'] or not obligation.get('reason') or not obligation.get('evidence'):
                    raise ValueError('Diagnosis obligation lacks source reasoning')
                for evidence in obligation['evidence']:
                    source=Path(evidence['path'])
                    if not evidence.get('locator') or not evidence.get('excerpt'):
                        raise ValueError('Diagnosis evidence lacks an exact locator or excerpt')
                    if proposed:
                        from .delta_review import structural_evidence
                        if any(structural_evidence(root,dict(after=update),source,evidence['excerpt'],task['inputs'][0],task['inputs']) for update in proposed):
                            supplemental.append(dict(contract='same-baseline-structural-evidence-v1',task=task['name'],finding_key=row['key'],path=str(source),excerpt_sha256=digest(evidence['excerpt'].encode()),author_output_sha256=digest(Path(task['output']).read_bytes()),semantic_acceptance=False))
                            continue
                    if str(source) not in task['inputs']:
                        extra=verify_supplement(root,packet,row,evidence)
                        supplemental.append(dict(extra,task=task['name'],finding_key=row['key'],author_output_sha256=digest(Path(task['output']).read_bytes())))
                    text=source.read_text()
                    try:
                        doc=__import__('json').loads(text)
                        if isinstance(doc,dict):text+='\n'+doc.get('body',{}).get('storage',{}).get('value','')
                    except ValueError:pass
                    if evidence['excerpt'] not in text:raise ValueError('Diagnosis excerpt absent from immutable input')
            if packet.get('target_claim_ids') and row['decision']=='substantive' and {u.get('id') for u in proposed}!=set(packet['target_claim_ids']):raise ValueError('Comparison correction omitted or invented a target claim')
            if len({u.get('id') for u in proposed})!=len(proposed):raise ValueError('Correction duplicated a target claim')
            for update in proposed:
                target=update.get('id','')
                assigned=target in packet.get('target_claim_ids',[]) if packet.get('target_claim_ids') else row['key']=='claim:'+target
                if not packet.get('propose_claim_updates') or row['decision']!='substantive' or not assigned:
                    raise ValueError('Correction proposal is outside the exact substantive finding targets')
                from .source_binding import bind
                from .evidence import verify_claims
                from jsonschema import validate
                bound,_=bind(root,{'claims':[update]},read(root/'evidence/capture.json'))
                update=bound['claims'][0];validate(update,packet['analysis_contract']['claim_schema'])
                cap=read(root/'evidence/capture.json');check=verify_claims({update['id']:update},root,cap['records'],cap['baselines'])
                if not check['passed']:raise ValueError('Correction citation verification failed: '+str(check['errors']))
                updates.append(dict(task=task['name'],claim=update,counter_verification=check,applied=False))
            if not proposed and packet.get('propose_claim_updates') and row['decision']=='substantive':
                raise ValueError('Substantive correction task omitted its proposed claim delta')
            seen.add(row['key']);rows.append(row)
        if seen!=expected:raise ValueError('Diagnosis omitted selected findings')
        if task['name'] not in queue['collected']:queue['collected'].append(task['name'])
    write(path,queue)
    result=dict(adjudications=rows,proposed_claim_updates=updates,proposed_flow_deltas=flows,independent_flow_reviews=flow_reviews,independent_claim_reviews=claim_reviews,supplemental_pinned_evidence=supplemental,retained_collected_tasks=retained_tasks,accepted=False,original_review_modified=False,repair_budget_reset=False)
    jobs.replace_input(root,root/'outputs/convergence-adjudications.json',result)
    return result


def verify_supplement(root, packet, row, evidence):
    """Audit newly found code against the SAME captured claim baseline, not paths alone."""
    from .source_binding import bind
    from .common import command
    cap_path=root/'evidence/capture.json'
    if packet.get('capture_sha256')!=digest(cap_path.read_bytes()):raise ValueError('Supplemental capture changed')
    update=row.get('proposed_claim_update');original=packet['claims'].get(row['key'].removeprefix('claim:'))
    if not update or not original or row['key']!='claim:'+update['id'] or row['decision']!='substantive':
        raise ValueError('Supplemental evidence needs an exact substantive claim correction')
    cap=read(cap_path);bound,_=bind(root,{'claims':[update]},cap)
    allowed={s['source_id'] for s in original['sources']}
    for citation in bound['claims'][0]['sources']:
        if not citation.get('path') or citation['source_id'] not in allowed:continue
        baseline=cap['baselines'][citation['repository']]
        path=contained(root,Path(baseline['local_path'])/citation['path'])
        if str(path)!=evidence['path']:continue
        text=command(['git','show',baseline['commit']+':'+citation['path']],cwd=contained(root,baseline['local_path']))
        if path.read_bytes()!=text.encode():raise ValueError('Supplemental working file differs from pinned Git blob')
        lines=text.splitlines(keepends=True);excerpt=''.join(lines[citation['line_start']-1:citation['line_end']])
        if evidence['excerpt'] not in excerpt:continue
        return dict(contract='same-baseline-supplement-v1',path=str(path),source_id=citation['source_id'],commit=baseline['commit'],file_sha256=digest(text.encode()),line_start=citation['line_start'],line_end=citation['line_end'],semantic_acceptance=False)
    raise ValueError('Diagnosis evidence is outside exact inputs or every exact cited pinned range of the same-baseline correction')


def recover_missing_corrections(data, job_id):
    """Replace only completed comparison diagnoses missing requested claim deltas."""
    import copy
    root,job=jobs.job_root(data,job_id)
    if job['status'] not in ('blocked','interrupted') or (root/'graph/snapshot.json').exists():
        raise ValueError('Recovery requires a stopped unaccepted job')
    queue_path=root/'control/convergence-queue.json';before=read(queue_path)
    recovery=[]
    for task in before['tasks']:
        if task['name'] in before['collected'] or task.get('delta_review_projection') or task.get('flow_projection') or task.get('flow_review_projection'): continue
        packet=read(task['inputs'][0])
        if not packet.get('target_claim_ids') or packet.get('response_contract')=='complete-claim-corrections-v2': continue
        state=review.task_state(data,job_id,task['output'])
        if not state['completed']: raise ValueError('Recovery refuses an active or incomplete author')
        transport=review.attest_review_transport(root,task)
        value=read(task['output']);rows=value.get('adjudications',[])
        expected={f['key'] for f in packet['findings']}
        if {r.get('key') for r in rows}!=expected or len(rows)!=len(expected):raise ValueError('Recovery finding identities changed')
        if not rows or any(r.get('decision')!='substantive' or claim_updates(r) for r in rows):raise ValueError('Recovery only handles omitted correction payloads')
        recovery.append((task,packet,transport))
    if not recovery: return dict(replacements=[],accepted=False)
    replacement=[]
    for task,packet,transport in recovery:
        fresh=prepare(data,job_id,[f['key'] for f in packet['findings']],packet['evidence_paths'],True,target_claim_ids=packet['target_claim_ids'])
        replacement.append(dict(previous_task=task['name'],replacement_task=fresh['name'],previous_output=task['output'],previous_output_sha256=digest(Path(task['output']).read_bytes()),transport=transport,reason='Diagnosis-only response omitted required complete primary claim replacements'))
    queue=read(queue_path);old={r['previous_task'] for r in replacement}
    queue.setdefault('superseded_tasks',[]).extend(copy.deepcopy(t) for t in before['tasks'] if t['name'] in old)
    queue['tasks']=[t for t in queue['tasks'] if t['name'] not in old]
    queue.setdefault('correction_contract_recoveries',[]).extend(replacement)
    archive=root/'control/convergence-queue-history'/(digest(queue_path.read_bytes())+'.json')
    write(archive,read(queue_path));write(queue_path,queue)
    return dict(replacements=replacement,accepted=False,repair_budget_reset=False)
