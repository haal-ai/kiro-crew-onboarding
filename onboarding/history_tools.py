"""Bounded read-only history queries; no accepted spec/code graph prerequisite."""
import re
import json
import math
from datetime import datetime, timezone
from collections import Counter
from .common import read, digest
from .history import load, SEMANTICS


def tokens(text):
    text=re.sub(r'([a-z0-9])([A-Z])',r'\1 \2',str(text));text=re.sub(r'([A-Z])([A-Z][a-z])',r'\1 \2',text)
    values=re.findall(r'[a-z0-9]+(?:-[a-z0-9]+)*',text.casefold())
    stop={'the','and','for','with','this','that','from','need','change','how','would','should','could','when','what','which','into','current','today','explain','where','who','ask','investigate','investigation','correction','touch','happen','test','scenario','production','incident','reported','not'}
    normalized={v[:-1] if len(v)>4 and v.endswith('s') and not v.endswith('ss') else v for v in values if len(v)>=3}
    return normalized-stop


def search(root,text,limit=8):
    graph,signature=load(root);words=tokens(text)
    from .change_enrichment import enrich,compact
    enrichment=enrich(root,graph,signature)['changes']
    rows=[];documents=[];frequency=Counter()
    for identity,item in graph.nodes(data=True):
        if item.get('kind')!='need':continue
        if enrichment.get(identity,{}).get('hidden'):continue
        item=dict(item,title=enrichment.get(identity,{}).get('display_title',item.get('title')))
        title=' '.join(str(item.get(k,'')) for k in ('title','ticket_candidates'));intent=''
        intent+=str(enrichment.get(identity,{}).get('outcome',{}).get('text') or '')
        for requirement in item.get('requirements',[]):
            f=requirement.get('data',{}).get('fields',{})
            intent+=' '+json.dumps([f.get('summary'),f.get('description'),requirement.get('acceptance_criteria'),requirement.get('comments')],ensure_ascii=False)
        paths=' '.join(graph.nodes[n].get('path','') for n in graph.successors(identity))
        strong=tokens(title+' '+intent);body=tokens(item.get('body',''));file_terms=tokens(paths);terms=strong|body|file_terms
        documents.append((identity,item,strong,body,file_terms));frequency.update(terms)
    explicit={t.lower() for t in re.findall(r'\b[A-Z][A-Z0-9_]{1,}\b',text)}
    weights={w:(2 if w in explicit else 1)*(1+math.log((len(documents)+1)/(frequency[w]+1))) for w in words}
    for identity,item,strong,body,file_terms in documents:
        hits=words & (strong|body|file_terms)
        if not hits:continue
        score=sum(weights[w]*(3 if w in strong else 1.5 if w in body else 1) for w in hits)/(3*sum(weights.values()) or 1)
        rows.append(dict(item,**compact(enrichment.get(identity,{})),id=identity,match_score=score,matched_terms=sorted(hits)))
    rows.sort(key=lambda r:(-r['match_score'],r['id']))
    return dict(snapshot_sha256=signature,method='Rarity-weighted lexical retrieval across PR/Jira intent and changed-file names, with camel-case splitting and conservative plural folding. A retrieval hint, not semantic equivalence.',matches=rows[:max(1,min(int(limit),20))],search_terms={w:weights[w] for w in words if frequency[w]},unmatched_terms=sorted(w for w in words if not frequency[w]),semantics=SEMANTICS)


def timeline(root,repository='',text='',offset=0,limit=20,change_type='',certainty='supported',since='',until=''):
    """Newest merged work first, projected without shipping full Jira payloads."""
    from .change_enrichment import enrich,compact,TYPES,METHOD
    if change_type and change_type not in TYPES:raise ValueError('Unsupported change type')
    if certainty not in ('supported','any','declared','assessed'):raise ValueError('Unsupported certainty filter')
    for bound in (since,until):
        if bound:
            if not re.fullmatch(r'\d{4}-\d{2}-\d{2}',bound):raise ValueError('Use YYYY-MM-DD date bounds')
            datetime.fromisoformat(bound)
    if since and until and since>until:raise ValueError('Date bounds are reversed')
    graph,signature=load(root);enriched=enrich(root,graph,signature);rows=[];unresolved=[];repositories=set(graph.graph.get('window',{}).get('baselines',{}));total=0;contributors=Counter()
    def timestamp(item):
        try:return datetime.fromisoformat(item.get('merged_at','').replace('Z','+00:00')).astimezone(timezone.utc).timestamp()
        except (ValueError,TypeError,AttributeError):return float('-inf')
    for identity,item in graph.nodes(data=True):
        if item.get('kind')!='need':continue
        if enriched['changes'][identity].get('hidden'):continue
        item=dict(item,title=enriched['changes'][identity].get('display_title',item.get('title')))
        total+=1;repositories.add(item.get('repository',''))
        if repository and item.get('repository')!=repository:continue
        stamp=timestamp(item);day=datetime.fromtimestamp(stamp,timezone.utc).date().isoformat() if math.isfinite(stamp) else ''
        if (since and (not day or day<since)) or (until and (not day or day>until)):continue
        contributors[item.get('author') or 'Author not recorded']+=1
        extra=enriched['changes'][identity];classification=extra['classification']
        terms=' '.join(str(item.get(k,'')) for k in ('title','body','ticket_candidates'))+' '+str(extra['outcome'].get('text') or '')
        if text.strip().casefold() not in terms.casefold():continue
        if classification['certainty'] not in ('declared','assessed','user-confirmed'):
            unresolved.append(dict(id=identity,title=item.get('title'),merged_at=item.get('merged_at'),uri=item.get('uri'),classification=classification))
        if change_type and classification['type']!=change_type:continue
        if change_type and not (change_type in ('unknown','mixed') and certainty=='supported') and certainty!='any' and classification['certainty'] not in (('declared','assessed','user-confirmed') if certainty=='supported' else (certainty,)):continue
        rows.append((identity,dict(item,**compact(extra))))
    rows.sort(key=lambda row:(-timestamp(row[1]),row[0]))
    offset=max(0,int(offset));limit=max(1,min(50,int(limit)));items=[]
    for identity,item in rows[offset:offset+limit]:
        files=sorted({graph.nodes[n].get('path','') for n in graph.successors(identity) if graph.nodes[n].get('kind')=='file'})
        body=item.get('body') or ''
        items.append(dict(id=identity,repository=item.get('repository'),title=item.get('title'),uri=item.get('uri'),merged_at=item.get('merged_at'),author=item.get('author'),pr_number=item.get('pr_number'),provenance=item.get('provenance'),classification=item['classification'],outcome=item['outcome'],assessment=item.get('assessment'),tickets=[dict(key=r.get('key'),uri=r.get('uri'),summary=r.get('data',{}).get('fields',{}).get('summary')) for r in item.get('requirements',[])],ticket_candidates=item.get('ticket_candidates',[]),body=body[:4000],body_truncated=len(body)>4000,files=files[:100],file_count=len(files),commit_count=len(item.get('commits',[]))))
    if digest((root/'history/need-change.json').read_bytes())!=signature:raise ValueError('History snapshot changed during query')
    unresolved.sort(key=lambda r:(-timestamp(r),r['id']))
    for item in items:
        item.update(change_type=item['classification']['type'],outcome_summary=item['outcome'].get('text'))
    newer=[r for r in unresolved if not items or timestamp(r)>timestamp(items[-1])]
    notice=('Latest identified '+change_type+' changes in captured history; '+str(len(newer))+' newer changes have unresolved type, so absence of newer '+change_type+' changes is not established.') if change_type and newer else 'Captured merged work only; classification does not prove release, deployment or successful execution.'
    return dict(snapshot_sha256=signature,enrichment_sha256=enriched['input_sha256'],result=dict(items=items,total=total,matched=len(rows),offset=offset,next_offset=offset+len(items) if offset+len(items)<len(rows) else None,repositories=sorted(repositories),window=graph.graph.get('window',{}),date_filter=dict(since=since,until=until,inclusive=True),classification_method=METHOD,scope_notice=notice,unclassified_in_scope=len(unresolved),unclassified_newest=unresolved[:5],unclassified_newer_than_last_match=len(newer),contributor_scope=sum(contributors.values()),contributors=[dict(name=name,pull_requests=count,identity_state='unresolved' if name=='Author not recorded' or re.fullmatch('[A-Za-z0-9]{30,}',name) else 'github-handle') for name,count in sorted(contributors.items(),key=lambda x:(-x[1],x[0]))]),semantics=SEMANTICS)


def query(root,name,arguments):
    if name=='change_details':
        from .change_enrichment import packet,enrich
        result=packet(root,arguments['change_id'],arguments.get('file_offset',0),arguments.get('file_limit',10))
        result['enrichment']=enrich(root)['changes'][arguments['change_id']]
        return dict(snapshot_sha256=result['snapshot_sha256'],result=result,semantics=SEMANTICS)
    if name=='repository_ai_assets':
        from .repository_signals import scan
        return dict(result=scan(root))
    if name=='history_timeline':return timeline(root,**{k:v for k,v in arguments.items() if k in ('repository','text','offset','limit','change_type','certainty','since','until')})
    if name=='history_search':return search(root,arguments.get('text',''),arguments.get('limit',8))
    graph,signature=load(root)
    if name=='knowledge_risk':
        from .risk_subjects import summarize
        result=read(root/'outputs/knowledge-risk.json')
        result.update(summarize(root,result))
    elif name=='history_neighbors':
        identity=arguments['node_id']
        if identity not in graph:raise ValueError('Unknown history node')
        ids={identity}|set(graph.predecessors(identity))|set(graph.successors(identity))
        ids=sorted(ids)[:500];sub=graph.subgraph(ids)
        from .change_enrichment import enrich
        enrichment=enrich(root,graph,signature)['changes']
        if enrichment.get(identity,{}).get('hidden'):raise ValueError('This change was removed from published knowledge by a user')
        ids=[i for i in ids if not enrichment.get(i,{}).get('hidden')];sub=graph.subgraph(ids)
        result=dict(nodes=[dict(sub.nodes[n],**enrichment.get(n,{}),id=n) for n in ids],edges=[dict(d,source=u,target=v) for u,v,d in sub.edges(data=True)],truncated=len(ids)==500)
    elif name=='handle_need':
        # MCP never performs fresh network access or starts an analyst. The UI
        # investigation builds the dossier; this tool returns the evidence scope.
        found=search(root,arguments.get('text',''),arguments.get('limit',8));files={}
        for need in found['matches']:
            for _,target,edge in graph.out_edges(need['id'],data=True):
                row=files.setdefault(target,dict(graph.nodes[target],id=target,rank=0,history_evidence=[]))
                row['rank']+=need['match_score']*edge['confidence']
                row['history_evidence'].append(dict(edge,need_id=need['id'],pr_uri=need['uri']))
        for row in files.values():row['rank']+=sum(weight for word,weight in found['search_terms'].items() if word in tokens(row['path']))
        result=dict(similar_needs=found['matches'],files=sorted(files.values(),key=lambda x:(-x['rank'],x['id']))[:30],search_terms=found['search_terms'],freshly_read=False,limitations=['Graph-derived scope only. Run Investigate in the app for fresh PR evidence and pinned code analysis.'])
    elif name=='history_coverage':result=read(root/'outputs/history-coverage.json')
    else:raise ValueError('Unsupported history tool')
    if digest((root/'history/need-change.json').read_bytes())!=signature:raise ValueError('History snapshot changed during query')
    return dict(snapshot_sha256=signature,result=result,semantics=SEMANTICS)
