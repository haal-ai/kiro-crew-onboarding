"""Audited human corrections layered over retained extraction evidence."""
import copy
import fcntl
import json
import uuid
from pathlib import Path
from . import jobs
from .common import read,write,contained,digest,now

FIELDS={
    'glossary':('term','meaning','notes'),
    'practice':('rule','applicability','rationale','exceptions','limitations','currency'),
    'connection':('source','destination','label','reason'),
    'change':('title','summary','change_type'),
}


def signature(value):return digest(json.dumps(value,sort_keys=True,ensure_ascii=False).encode())


def review_root(root):
    lineage=root/'control/update-lineage.json'
    return Path(read(lineage)['owner_workspace']) if lineage.exists() else root


def journal(root):
    path=review_root(root)/'control/human-knowledge-reviews.json'
    return read(path) if path.exists() else dict(revision=0,events=[])


def identities(kind,rows):
    counts={};result=[]
    for row in rows:
        if kind in ('practice','change'):identity=row['id']
        else:
            key=([row.get('term'),row.get('section'),row.get('locator'),row.get('source',{}).get('source_id'),row.get('source',{}).get('uri')] if kind=='glossary' else [row.get('id'),row.get('source'),row.get('destination')])
            base=kind+':'+signature(key)[:24];index=counts.get(base,0);counts[base]=index+1
            identity=base+(':'+str(index) if index else '')
        result.append((identity,row))
    return result


def project(root,kind,rows,include_removed=False):
    history=journal(root);latest={e['item_id']:e for e in history['events'] if e['kind']==kind};result=[]
    for identity,original in identities(kind,rows):
        value=copy.deepcopy(original);event=latest.get(identity)
        if event:
            if event['removed'] and not include_removed:continue
            value.update(event['overrides'])
            value['human_review']=dict(item_id=identity,action=event['action'],actor=event['actor'],at=event['at'],note=event['note'],removed=event['removed'],needs_review=event['base_sha256']!=signature(original),code_verified=False if event['overrides'] or kind=='connection' else None,authority='Human confirmation/correction; does not establish independent code verification or deployment.',revision=history['revision'])
            if kind=='practice' and event['overrides']:value['review_status']='user-edited-not-reverified'
        result.append(value)
    return result


def raw(root,kind):
    if kind not in FIELDS:raise ValueError('Unknown knowledge kind')
    if kind=='glossary':
        path=root/'outputs/glossary.json';return read(path).get('entries',[]) if path.exists() else []
    if kind=='practice':
        pointer=root/'outputs/practices-current.json'
        return read(contained(root,read(pointer)['directory'])/'practices.json').get('established',[]) if pointer.exists() else []
    if kind=='connection':
        pointer=root/'outputs/architecture-current.json'
        return read(contained(root,read(pointer)['directory'])/'architecture.json').get('graph',{}).get('reconciliation',{}).get('unresolved',[]) if pointer.exists() else []
    from .history import load
    from .change_enrichment import _enrich
    if not (root/'history/need-change.json').exists():return []
    graph,sha=load(root);enriched=_enrich(root,graph,sha)
    return [dict(id=i,title=d.get('title',''),summary=enriched['changes'][i]['outcome'].get('text') or '',change_type=enriched['changes'][i]['classification']['type'],uri=d.get('uri'),repository=d.get('repository')) for i,d in graph.nodes(data=True) if d.get('kind')=='need']


def catalog(data,job_id,kind):
    root,_=jobs.knowledge_root(data,job_id);rows=raw(root,kind);history=journal(root)
    effective=project(root,kind,rows,include_removed=True);entries=[]
    for (identity,original),value in zip(identities(kind,rows),effective):
        entries.append(dict(id=identity,base_sha256=signature(original),original=original,value=value,removed=bool(value.get('human_review',{}).get('removed')),history=[e for e in history['events'] if e['kind']==kind and e['item_id']==identity]))
    present={e['id'] for e in entries}
    orphaned=sorted({e['item_id'] for e in history['events'] if e['kind']==kind}-present)
    nodes=[]
    if kind=='connection' and (root/'outputs/architecture-current.json').exists():
        graph_path=contained(root,read(root/'outputs/architecture-current.json')['directory'])/'architecture.json'
        nodes=[dict(id=n['id'],label=n.get('label',n['id'])) for n in read(graph_path).get('nodes',[])]
    return dict(kind=kind,revision=history['revision'],fields=FIELDS[kind],entries=entries,orphaned_reviews=orphaned,connection_nodes=nodes,notice='Corrections affect published knowledge, not original source evidence. Changed or missing source items require review; corrections are never silently discarded.')


def save(data,job_id,kind,item_id,action,base_sha256,revision,changes=None,note='',actor=''):
    root,_=jobs.knowledge_root(data,job_id)
    if kind not in FIELDS or action not in ('confirm','edit','remove','restore'):raise ValueError('Invalid knowledge review action')
    if not isinstance(actor,str) or not actor.strip():raise ValueError('Authenticated reviewer is required')
    if type(revision) is not int:raise ValueError('Review revision must be an integer')
    if not isinstance(note,str) or len(note)>2000:raise ValueError('Review note must be at most 2,000 characters')
    changes=changes or {}
    if not isinstance(changes,dict) or set(changes)-set(FIELDS[kind]):raise ValueError('Only the displayed knowledge fields are editable; evidence and identities stay immutable')
    if action!='edit' and changes:raise ValueError('Only edit accepts changed fields')
    if any(not isinstance(v,str) or len(v)>6000 for v in changes.values()):raise ValueError('Each changed field must be text of at most 6,000 characters')
    if any(k in changes and not changes[k].strip() for k in ('term','meaning','rule','title','reason')):raise ValueError('The main explanation cannot be empty')
    if 'change_type' in changes:
        from .change_enrichment import TYPES
        if changes['change_type'] not in TYPES:raise ValueError('Unknown change type')
    if 'currency' in changes and changes['currency'] not in ('enforce','follow-when-touching','legacy-observed-do-not-change'):raise ValueError('Unknown practice currency')
    lock=review_root(root)/'control/human-knowledge-reviews.lock';lock.parent.mkdir(parents=True,exist_ok=True)
    with lock.open('a') as stream:
        fcntl.flock(stream,fcntl.LOCK_EX)
        current=journal(root)
        if current['revision']!=revision:raise ValueError('Knowledge changed while you were editing. Reload before saving.')
        originals=dict(identities(kind,raw(root,kind)))
        if item_id not in originals:raise ValueError('The source item no longer exists. Reload the review list.')
        if signature(originals[item_id])!=base_sha256:raise ValueError('Source information changed while you were editing. Reload before saving.')
        previous=next((e for e in reversed(current['events']) if e['kind']==kind and e['item_id']==item_id),None)
        overrides=dict(previous['overrides']) if previous else {}
        if action=='restore':overrides={}
        elif action=='edit':overrides.update(changes)
        event=dict(event_id=uuid.uuid4().hex,kind=kind,item_id=item_id,action=action,actor=actor.strip(),at=now(),note=note,base_sha256=base_sha256,overrides=overrides,removed=action=='remove')
        current['events'].append(event);current['revision']+=1;write(review_root(root)/'control/human-knowledge-reviews.json',current)
    return dict(revision=current['revision'],event=event)


def glossary(root,value):
    value=copy.deepcopy(value);value['entries']=project(root,'glossary',value.get('entries',[]));value['human_review_revision']=journal(root)['revision'];return value


def practices(root,value):
    value=copy.deepcopy(value);value['established']=project(root,'practice',value.get('established',[]));value['human_review_revision']=journal(root)['revision'];return value


def graph(root,value):
    value=copy.deepcopy(value);metadata=value.get('graph',{});reconciliation=metadata.get('reconciliation',{})
    originals=reconciliation.get('unresolved',[]);items=project(root,'connection',originals);unresolved=[];confirmed=[]
    nodes={n['id'] for n in value.get('nodes',[])}
    for item in items:
        human=item.get('human_review',{})
        if human.get('action')=='confirm' and not human.get('needs_review'):
            confirmed.append(item)
            if item.get('source') in nodes and item.get('destination') in nodes and item.get('label'):
                identity='user:'+human['item_id']
                value['edges'].append(dict(id=identity,key=identity,source=item['source'],target=item['destination'],label=item['label'],claim_ids=[],human_review=human,evidence_kind='user-confirmed',code_verified=False))
            else:item['topology_note']='Human confirmation retained; endpoints and payload must identify existing graph nodes before an arrow can be shown.'
        else:unresolved.append(item)
    if originals:
        metadata['gaps']=[g for g in metadata.get('gaps',[]) if signature(g) not in {signature(x) for x in originals}]+unresolved
        reconciliation['unresolved']=unresolved;reconciliation['user_confirmed_connections']=confirmed
    metadata['human_review_revision']=journal(root)['revision']
    return value


def changes(root,value,source_graph):
    if not any(e['kind']=='change' for e in journal(root)['events']):return value
    value=copy.deepcopy(value)
    rows=[dict(id=i,title=d.get('title',''),summary=value['changes'][i]['outcome'].get('text') or '',change_type=value['changes'][i]['classification']['type'],uri=d.get('uri'),repository=d.get('repository')) for i,d in source_graph.nodes(data=True) if d.get('kind')=='need']
    for row in project(root,'change',rows,include_removed=True):
        human=row.get('human_review')
        if not human:continue
        target=value['changes'][row['id']];target['human_review']=human;target['hidden']=human['removed'];target['display_title']=row['title']
        if human['action']=='restore':continue
        target['outcome']=dict(text=row['summary'],basis='user-curated',human_review=human)
        target['classification'].update(type=row['change_type'],certainty='user-review-needed' if human['needs_review'] else 'user-confirmed',independently_reviewed=False,human_review=human)
    value['human_review_revision']=journal(root)['revision']
    value['input_sha256']=signature([value['input_sha256'],value['human_review_revision']])
    value['counts']={kind:sum(r['classification']['type']==kind and not r.get('hidden') for r in value['changes'].values()) for kind in value['counts']}
    return value


def view(data,job_id,kind):
    root,_=jobs.knowledge_root(data,job_id)
    if kind=='glossary':return glossary(root,read(root/'outputs/glossary.json'))
    if kind=='practice':return practices(root,read(contained(root,read(root/'outputs/practices-current.json')['directory'])/'practices.json'))
    if kind=='connection':return graph(root,read(contained(root,read(root/'outputs/architecture-current.json')['directory'])/'architecture.json'))
    raise ValueError('Use the timeline for change views')
