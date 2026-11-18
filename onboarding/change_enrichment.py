"""Versioned change interpretations over immutable history; never rewrite capture."""
import copy
import json
import re
from pathlib import Path
from .common import read, write, digest, contained
from .history import load, repo_id
from .practice_reviews import slug

VERSION = 'change-enrichment-v1'
TYPES = ('fix', 'feature', 'maintenance', 'refactor', 'documentation', 'test', 'mixed', 'unknown')
LABELS = {'bug':'fix', 'bugfix':'fix', 'bug fix':'fix', 'fix':'fix', 'defect':'fix',
          'feature':'feature', 'enhancement':'feature', 'feat':'feature',
          'maintenance':'maintenance', 'chore':'maintenance', 'build':'maintenance', 'ci':'maintenance',
          'refactor':'refactor', 'refactoring':'refactor', 'docs':'documentation',
          'documentation':'documentation', 'test':'test', 'tests':'test'}
METHOD = ('Change types are declared source intent or cited agent interpretations, not proof of deployment or test success. '
          'Free-text title hints never qualify for the default typed query. Unknown and conflicting evidence remain explicit.')


def signature(value):
    return digest(json.dumps(value, sort_keys=True, ensure_ascii=False).encode())


def compact(row):
    """List queries carry outcomes and source links; patches stay on demand."""
    value=copy.deepcopy(row)
    if value.get('assessment'):
        assessment=value['assessment']
        value['assessment']={k:assessment[k] for k in ('evidence_sha256','certainty','independently_reviewed','limitation')}
        value['assessment']['citations']=[{k:c[k] for k in ('source_id','kind','uri')} for c in assessment['citations']]
    return value


def cached_pr(root, item, index):
    if not item.get('pr_number') or not item.get('uri'):return {},None
    endpoint='repos/'+slug(item['repository'])+'/pulls/'+str(item['pr_number'])
    ref=index.get(digest(endpoint.encode()))
    if not ref:return {},None
    raw=contained(root,ref['local_path']).read_bytes()
    if digest(raw)!=ref['sha256']:raise ValueError('Captured PR evidence changed')
    value=json.loads(raw)['data']
    if value.get('number')!=item['pr_number'] or value.get('html_url','').rstrip('/')!=item['uri'].rstrip('/'):
        raise ValueError('Captured PR identity mismatch')
    return value,dict(local_path=ref['local_path'],sha256=ref['sha256'])


def source_rows(root, identity, item, index):
    pr,ref=cached_pr(root,item,index)
    sources=[]
    def add(key, kind, text, uri):
        if text:sources.append(dict(id=key,kind=kind,text=str(text),uri=uri))
    uri=item.get('uri') or item.get('repository') or ''
    add('pr:title','title',item.get('title'),uri)
    add('pr:body','description',pr.get('body') or item.get('body'),uri)
    labels=pr.get('labels',item.get('labels',[]))
    for i,label in enumerate(labels):
        add('pr:label:'+str(i),'label',label.get('name') if isinstance(label,dict) else label,uri)
    for i,ticket in enumerate(item.get('requirements',[])):
        fields=ticket.get('data',{}).get('fields',{});uri=ticket.get('uri') or item.get('uri') or ''
        add('ticket:'+str(i)+':type','ticket-type',(fields.get('issuetype') or {}).get('name'),uri)
        add('ticket:'+str(i)+':summary','ticket-summary',fields.get('summary'),uri)
        if isinstance(fields.get('description'),str):add('ticket:'+str(i)+':body','ticket-description',fields['description'],uri)
    return sources,ref


def clean_summary(sources):
    for kind in ('ticket-summary','description'):
        for source in sources:
            if source['kind']!=kind:continue
            text=re.sub(r'<!--[\s\S]*?-->','',source['text'])
            for line in text.splitlines():
                line=line.strip().lstrip('>*- ').strip()
                if not line or line.startswith(('#','http://','https://','```')):continue
                if re.match(r'^(checklist|description|type of change|change type|jira|dependency|testing|test plan|n/a|none)\s*:?$',line,re.I):continue
                if re.match(r'^\[[ xX]\]',line):continue
                return dict(text=line[:500],basis='source-excerpt',source_id=source['id'],uri=source['uri'])
    return dict(text=None,basis='unavailable',reason='No useful source description captured; title is not an outcome summary.')


def classify(sources):
    signals=[];hints=[]
    for s in sources:
        text=s['text'].strip();kind=None
        if s['kind'] in ('label','ticket-type'):
            label=re.sub(r'^(type|kind)\s*[:/]\s*','',text.casefold())
            kind=LABELS.get(label)
        if s['kind'] in ('title','description'):
            m=re.match(r'^(fix|feat|chore|build|ci|refactor|docs|test)(?:\([^\n)]*\))?!?\s*:',text,re.I)
            if m:kind=LABELS.get(m[1].casefold())
            if s['kind']=='description':
                for m in re.finditer(r'^\s*(?:[-*]\s*)?(?:\[[xX]\]\s*|(?:type|change type)\s*:\s*)(bug\s*fix|bugfix|fix|feature|enhancement|maintenance|refactor(?:ing)?|documentation|tests?)\b[^\n]*',text,re.I|re.M):
                    value=LABELS.get(re.sub(r'\s+',' ',m[1].casefold()))
                    if value:signals.append(dict(type=value,source_id=s['id'],quote=m[0].strip(),uri=s['uri']))
        if kind:signals.append(dict(type=kind,source_id=s['id'],quote=text if s['kind'] in ('label','ticket-type') else text.splitlines()[0],uri=s['uri']))
        if s['kind']=='title' and re.search(r'\b(fix(?:es|ed)?|correct(?:ion)?|resolve[sd]?|protect when empty|handle.*error)\b',text,re.I):
            hints.append(dict(type='fix',source_id=s['id'],quote=text,uri=s['uri']))
    types=sorted({s['type'] for s in signals})
    return dict(type=types[0] if len(types)==1 else 'mixed' if types else 'unknown',
                certainty='declared' if len(types)==1 else 'conflicting' if types else 'unknown',
                evidence=signals,title_hints=hints,diff_assessed=False,
                limitation='Declarations describe intended work; they do not verify changed behavior.' if types else 'No explicit change-type declaration found in captured evidence.')


def packet(root,change_id,file_offset=0,file_limit=10):
    graph,graph_hash=load(root)
    if change_id not in graph or graph.nodes[change_id].get('kind')!='need':raise ValueError('Select a captured change ID')
    item=dict(graph.nodes[change_id]);index_path=root/'history/api-index.json'
    index=read(index_path) if index_path.exists() else {}
    sources,ref=source_rows(root,change_id,item,index);files=[];gaps=[];input_hashes={}
    for sha in item.get('commits',[]):
        if not re.fullmatch('[a-f0-9]{40}',sha):raise ValueError('Invalid captured commit identity')
        path=root/'history/details'/repo_id(item['repository'])/(sha+'.json')
        if not path.exists():gaps.append('Missing captured commit '+sha);continue
        raw=path.read_bytes();detail=json.loads(raw)
        if detail.get('sha')!=sha:raise ValueError('Captured commit identity mismatch')
        for evidence in detail.get('raw_evidence',[]):
            if digest(contained(root,evidence['local_path']).read_bytes())!=evidence['sha256']:raise ValueError('Captured commit source changed')
        input_hashes[str(path.relative_to(root))]=digest(raw)
        if not detail.get('complete'):gaps.append('Incomplete captured file list for '+sha)
        for i,f in enumerate(detail.get('files',[])):
            patch=f.get('patch');sid='patch:'+sha+':'+str(i)
            uri=item['repository'].rstrip('/')+'/commit/'+sha
            files.append(dict(source_id=sid,commit=sha,path=f['filename'],status=f.get('status'),
                              uri=uri,patch=patch,patch_state='captured-fragment' if patch else 'missing',
                              additions=f.get('additions'),deletions=f.get('deletions')))
    if ref:input_hashes[ref['local_path']]=ref['sha256']
    evidence_hash=signature(dict(snapshot=graph_hash,change_id=change_id,sources=sources,input_hashes=input_hashes))
    offset=max(0,int(file_offset));limit=max(1,min(20,int(file_limit)));selected=files[offset:offset+limit]
    for f in selected:
        original=f.get('patch') or '';f['patch']=original[:24000] if original else None;f['truncated']=len(original)>24000
    if digest((root/'history/need-change.json').read_bytes())!=graph_hash:raise ValueError('History changed during evidence query')
    return dict(change_id=change_id,snapshot_sha256=graph_hash,evidence_sha256=evidence_hash,
                title=item.get('title'),uri=item['uri'],merged_at=item.get('merged_at'),repository=item['repository'],
                sources=sources,files=selected,file_total=len(files),file_offset=offset,
                next_file_offset=offset+len(selected) if offset+len(selected)<len(files) else None,
                gaps=gaps,patch_limitations='Captured member-commit patch fragments may be absent or truncated; they are not a verified net PR diff or proof of deployed behavior.',
                declared_classification=classify(sources))


def save_assessment(root,change_id,evidence_sha256,change_type,summary,rationale,citations):
    if change_type not in TYPES:raise ValueError('Unsupported change type')
    if not isinstance(summary,str) or not 1<=len(summary.strip())<=700:raise ValueError('Use a concise outcome of 1–700 characters')
    if not isinstance(rationale,str) or not 1<=len(rationale.strip())<=2000:raise ValueError('Explain what changed and why the type fits')
    if not isinstance(citations,list) or not 1<=len(citations)<=12:raise ValueError('Supply one to twelve exact evidence quotations')
    first=packet(root,change_id)
    if evidence_sha256!=first['evidence_sha256']:raise ValueError('Change evidence changed; inspect it again')
    sources={s['id']:s for s in first['sources']};offset=0
    # Only read further pages when the assessment cites their patch IDs.
    wanted={c.get('source_id') for c in citations if isinstance(c,dict)}
    while True:
        page=first if offset==0 else packet(root,change_id,offset,20)
        for f in page['files']:
            if f['patch']:sources[f['source_id']]=dict(id=f['source_id'],kind='patch',text=f['patch'],uri=f['uri'])
        if wanted<=set(sources) or page['next_file_offset'] is None:break
        offset=page['next_file_offset']
    checked=[]
    for c in citations:
        if not isinstance(c,dict) or c.get('source_id') not in sources:raise ValueError('Unknown citation source')
        source=sources[c['source_id']];quote=c.get('quote')
        if not isinstance(quote,str) or not 8<=len(quote)<=4000 or quote not in source['text']:raise ValueError('Citation must quote the captured evidence exactly (8–4000 characters)')
        checked.append(dict(source_id=source['id'],kind=source['kind'],quote=quote,uri=source['uri']))
    if not any(c['kind']=='patch' and any(line.startswith(('+','-')) and not line.startswith(('+++','---')) for line in c['quote'].splitlines()) for c in checked):
        raise ValueError('An assessed change needs an exact added or removed patch passage; title or description alone is insufficient')
    latest=packet(root,change_id)
    if latest['evidence_sha256']!=evidence_sha256:raise ValueError('Change evidence changed while recording assessment')
    value=dict(version=VERSION,change_id=change_id,snapshot_sha256=first['snapshot_sha256'],evidence_sha256=evidence_sha256,
               type=change_type,summary=summary.strip(),rationale=rationale.strip(),citations=checked,
               certainty='assessed',diff_assessed=True,independently_reviewed=False,
               limitation='Cited agent interpretation of captured evidence; no independent review, execution, release or deployment is implied.')
    path=root/'history/change-assessments'/(digest(change_id.encode())+'.json')
    if path.exists():
        previous=read(path)
        if previous.get('evidence_sha256')==evidence_sha256:
            if previous==value:return previous
            raise ValueError('An assessment already exists for unchanged evidence. Reuse it; a conflicting interpretation needs an explicit reviewed revision, not an overwrite.')
        write(root/'history/change-assessment-history'/digest(change_id.encode())/(signature(previous)+'.json'),previous)
    write(path,value)
    return value


def _enrich(root,graph=None,graph_hash=None):
    if graph is None:graph,graph_hash=load(root)
    index_path=root/'history/api-index.json';index=read(index_path) if index_path.exists() else {}
    paths=sorted((root/'history/change-assessments').glob('*.json'))
    assessments={v['change_id']:v for v in (read(p) for p in paths)}
    current_packets={identity:packet(root,identity) for identity in assessments}
    key=signature(dict(version=VERSION,snapshot=graph_hash,index=digest(index_path.read_bytes()) if index_path.exists() else None,
                       assessments=[digest(p.read_bytes()) for p in paths],
                       assessment_inputs={identity:p['evidence_sha256'] for identity,p in current_packets.items()}))
    destination=root/'outputs/change-enrichment.json'
    if destination.exists():
        cached=read(destination)
        if cached.get('input_sha256')==key:
            for ref in cached.get('source_references',[]):
                if digest(contained(root,ref['local_path']).read_bytes())!=ref['sha256']:raise ValueError('Captured enrichment source changed')
            return cached
    rows={};references=[]
    for identity,item in graph.nodes(data=True):
        if item.get('kind')!='need':continue
        sources,ref=source_rows(root,identity,item,index)
        if ref:references.append(ref)
        row=dict(classification=classify(sources),outcome=clean_summary(sources))
        annotation=assessments.get(identity)
        if annotation:
            current=current_packets[identity]
            if annotation.get('version')==VERSION and annotation.get('snapshot_sha256')==graph_hash and annotation.get('evidence_sha256')==current['evidence_sha256']:
                row.update(classification={k:annotation[k] for k in ('type','certainty','diff_assessed','independently_reviewed','limitation')},
                           outcome=dict(text=annotation['summary'],basis='cited-agent-assessment'),assessment=annotation)
            else:row['assessment_gap']='Saved assessment is stale; it is not used.'
        rows[identity]=row
    value=dict(version=VERSION,snapshot_sha256=graph_hash,input_sha256=key,changes=rows,source_references=references,method=METHOD,
               counts={kind:sum(r['classification']['type']==kind for r in rows.values()) for kind in TYPES})
    write(destination,value);return value


def enrich(root,graph=None,graph_hash=None):
    if graph is None:graph,graph_hash=load(root)
    from .knowledge_review import changes
    return changes(root,_enrich(root,graph,graph_hash),graph)
