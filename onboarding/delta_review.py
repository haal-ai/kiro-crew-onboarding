"""Bounded independent review of proposed corrections; never applies a claim."""
import json
from pathlib import Path
from . import jobs, review
from .common import read, write, digest
from .analysis_contract import contract


def prepare(data, job_id, selections):
    root, job = jobs.job_root(data, job_id)
    if job['status'] not in ('blocked', 'interrupted') or (root/'graph/snapshot.json').exists():
        raise ValueError('Correction review requires a stopped unaccepted job')
    if not selections or len(selections)>4 or len({s['claim_id'] for s in selections})!=len(selections):
        raise ValueError('Select one to four distinct exact claim deltas')
    aggregate=read(root/'outputs/convergence-adjudications.json')
    queue=read(root/'control/convergence-queue.json'); original=read(root/'graph/candidate.json')
    items=[]; inputs=[]
    for selected in selections:
        matches=[u for u in aggregate['proposed_claim_updates'] if u['task']==selected['task'] and u['claim']['id']==selected['claim_id']]
        if len(matches)!=1: raise ValueError('Correction selection is absent or ambiguous')
        author=next(t for t in queue['tasks'] if t['name']==selected['task'])
        if not review.task_state(data,job_id,author['output'])['completed']: raise ValueError('Correction author is incomplete')
        transport=review.attest_review_transport(root,author)
        packet=read(author['inputs'][0]); cid=selected['claim_id']
        from .convergence import claim_updates
        raw=[u for row in read(author['output'])['adjudications'] if row['key']=='claim:'+cid or cid in packet.get('target_claim_ids',[]) for u in claim_updates(row) if u.get('id')==cid]
        if len(raw)!=1: raise ValueError('Authenticated author omitted selected correction')
        from .source_binding import bind
        bound,_=bind(root,{'claims':raw},read(root/'evidence/capture.json'))
        if bound['claims'][0]!=matches[0]['claim']:raise ValueError('Aggregate correction differs from authenticated author')
        items.append(dict(id=cid,before=original['claims'][cid],after=matches[0]['claim'],
                          findings=[f for f in packet['findings'] if f['key']=='claim:'+cid or (cid in packet.get('target_claim_ids',[]) and cid in f['claim_dependencies'])],
                          evidence_paths=packet['evidence_paths'],author_task=author,author_transport=transport))
        extras=[]
        for row in read(author['output'])['adjudications']:
            if row['key']!='claim:'+cid and cid not in packet.get('target_claim_ids',[]):continue
            for obligation in row['obligations']:
                for evidence in obligation['evidence']:
                    if evidence['path'] not in author['inputs']:
                        if structural_evidence(root,dict(after=matches[0]['claim']),Path(evidence['path']),evidence['excerpt'],author['inputs'][0],author['inputs']):
                            continue
                        from .convergence import verify_supplement
                        extras.append(verify_supplement(root,packet,row,evidence)['path'])
        items[-1]['evidence_paths']=sorted(set(items[-1]['evidence_paths']+extras))
        inputs.extend(author['inputs']+[author['output']]+extras)
    value=dict(snapshot_sha256=digest((root/'graph/candidate.json').read_bytes()),analysis_contract=contract(),items=items)
    signature=digest(json.dumps(value,sort_keys=True).encode());name='delta_review_'+signature[:20]
    retained=root/'control/tasks'/(name+'.json')
    if retained.exists():
        task=read(retained)
        if task not in queue['tasks']: raise ValueError('Retained correction review is outside queue')
        return task
    packet=root/'control/delta-review-packets'/(name+'.json');write(packet,value)
    task=jobs.task(root,name,'Independently review ONLY these exact proposed claim changes. Read the immutable local sources and compare BEFORE with AFTER. Check complete semantic support, authority, conditions and preservation of every legitimate original fact. Optional primary fields are not required. Judge each complete new claim, not just the changed words or cited excerpt. Report supported only when both support and preservation pass; otherwise identify a concrete defect or evidence gap. Never apply changes, approve global coverage or re-review unchanged claims.',
                   [str(packet)]+sorted(set(inputs)),name+'.json',dict(snapshot_sha256=value['snapshot_sha256'],reviews=[dict(id='exact selected claim ID',verdict='supported|defect|owned-unknown',reason='source-specific semantic and preservation reasoning',preservation='preserved|lost|unresolved',evidence=[dict(path='exact source input',excerpt='verbatim evidence',locator='exact passage or lines')])]))
    task['delta_review_projection']=dict(packet=str(packet),snapshot_sha256=value['snapshot_sha256'])
    write(retained,task);queue['tasks'].append(task);write(root/'control/convergence-queue.json',queue)
    return task


def validate(root, task, transport):
    spec=task['delta_review_projection'];packet=read(spec['packet']);value=read(task['output'])
    if digest((root/'graph/candidate.json').read_bytes())!=spec['snapshot_sha256'] or value.get('snapshot_sha256')!=spec['snapshot_sha256']:
        raise ValueError('Stale correction review snapshot')
    expected={i['id']:i for i in packet['items']};seen=set()
    for item in packet['items']:
        author=review.attest_review_transport(root,item['author_task'])
        if author!=item['author_transport'] or author['spawn_id']==transport['spawn_id']:
            raise ValueError('Correction reviewer must be independent of its authenticated author')
    for row in value['reviews']:
        if row['id'] not in expected or row['id'] in seen or row.get('verdict') not in ('supported','defect','owned-unknown') or not row.get('reason') or row.get('preservation') not in ('preserved','lost','unresolved') or not row.get('evidence'):
            raise ValueError('Correction review omitted or duplicated an item or its preservation reasoning')
        if row['verdict']=='supported' and row['preservation']!='preserved': raise ValueError('Supported correction lost original facts')
        source_evidence=0
        for evidence in row['evidence']:
            source=Path(evidence['path'])
            if not evidence.get('locator') or not evidence.get('excerpt'):
                raise ValueError('Correction review evidence lacks locator or excerpt')
            if structural_evidence(root,expected[row['id']],source,evidence['excerpt'],spec['packet'],task['inputs']):
                source_evidence+=1
                continue
            if str(source)==spec['packet'] and str(source) in task['inputs']:
                item=expected[row['id']];excerpt=evidence['excerpt']
                if (row['verdict']=='supported' or row['preservation']=='preserved'
                    or excerpt not in item.get('before',{}).get('statement','')
                    or excerpt in item['after'].get('statement','')):
                    raise ValueError('Review packet only evidences an unresolved removed statement')
                # The packet proves the actual removed text, never that text's
                # factual truth. Native transport separately binds its hash.
                continue
            if str(source) not in expected[row['id']]['evidence_paths'] or str(source) not in task['inputs'][1:]:
                raise ValueError('Correction review evidence is outside immutable source inputs')
            source_evidence+=1
            text=source.read_text()
            try:
                decoded=json.loads(text)
                if isinstance(decoded,dict):text+='\n'+decoded.get('body',{}).get('storage',{}).get('value','')
            except ValueError:pass
            if evidence['excerpt'] not in text:raise ValueError('Correction review excerpt is absent')
        if not source_evidence:raise ValueError('Correction review still requires immutable primary-source evidence')
        seen.add(row['id'])
    if seen!=set(expected):raise ValueError('Correction review omitted selected claims')
    return dict(task=task['name'],reviews=value['reviews'],claims=[dict(id=i['id'],sha256=digest(json.dumps(i['after'],sort_keys=True).encode())) for i in packet['items']],passed=all(r['verdict']=='supported' for r in value['reviews']),applied=False,original_scope_complete=False)


def structural_evidence(root, item, source, excerpt, packet_path, inputs):
    """Tree evidence is recomputed, whether addressed by packet or repo root."""
    own=[s for s in item['after'].get('sources',[])
         if s.get('excerpt')==excerpt and '/tree/' in s.get('uri','')]
    if not own:return False
    from .evidence import verify_source
    from .common import contained
    cap=read(root/'evidence/capture.json')
    for citation in own:
        proof=verify_source(citation,root,cap['records'],cap['baselines'])
        if proof.get('evidence_kind') not in ('git-tree-entry','git-tree-inventory'):
            raise ValueError('Structural evidence lacks a pinned Git proof')
        packet=str(source)==packet_path and str(source) in inputs
        repository=any(source.resolve()==contained(root,b['local_path'])
                       and b['source_id']==proof.get('source_id') and b['commit']==proof.get('commit')
                       for b in cap['baselines'].values())
        if not (packet or repository):return False
    return True


def followup(data, job_id, review_task, claim_ids):
    """Queue only substantiated failed deltas, preserving all older receipts."""
    if not claim_ids or len(claim_ids)>4 or len(set(claim_ids))!=len(claim_ids):
        raise ValueError('Follow-up selects one to four distinct rejected claims')
    from .convergence import prepare
    return prepare(data,job_id,['claim:'+cid for cid in claim_ids],
                   propose_claim_updates=True,feedback_task=review_task)
