import networkx as nx
"""Regenerated views with classification-driven authority and evidence sidecars."""
import hashlib
import base64
import html
import json
import re
import shutil
import subprocess
from pathlib import Path
from .common import write,digest,now
from .graphlib.store import GraphStore
from .graphlib.query import trace_items

POLICY={'aligned':'ALIGNED','partial':'PARTIAL','specified-not-found':'SPEC-ONLY','undocumented':'CODE-ONLY','conflicting':'CONFLICT','unknown':'UNKNOWN'}


def scope_matches(scope,text):
    scope=scope.casefold();text=str(text).casefold()
    return bool(re.search(r'(?<!\w)'+re.escape(scope)+r'(?!\w)',text)) if len(scope)<=3 else scope in text


def scoped_claim_ids(store,scope,kind):
    """Scope content and graph objects, never serialized field names such as uri."""
    selected=set();process_found=False
    for name in store.names('primary'):
        graph=store.graphs[name]
        hits={n for n,d in graph.nodes(data=True) if (kind!='process' or d.get('kind')=='process') and (n.casefold()==scope.casefold() or scope_matches(scope,n.rsplit(':',1)[-1]) or scope_matches(scope,d.get('label','')))}
        if hits: process_found=True
        descendants=set(hits)
        while True:
            children={n for n,d in graph.nodes(data=True) if d.get('parent_process') in descendants}
            if children<=descendants: break
            descendants|=children
        for n in descendants:
            selected.update(graph.nodes[n].get('claim_ids',[]))
            for *_,edge in list(graph.in_edges(n,data=True))+list(graph.out_edges(n,data=True)):
                selected.update(edge.get('claim_ids',[]))
    if kind=='process' and not process_found: raise ValueError('No evidence-backed process matches requested scope')
    if kind!='process':
        selected.update(cid for cid,c in store.meta['claims'].items() if cid.casefold()==scope.casefold() or scope_matches(scope,c['statement']))
    if not selected: raise ValueError('No evidence-backed comparison or claim matches requested scope')
    return selected

def citations(claims,store=None):
    out=[]
    for c in claims:
        if not c.get('sources'):
            if c.get('status') not in ('unknown','inferred') or not c.get('owner'): raise ValueError('Unresolvable provenance')
            from urllib.parse import quote
            filename=store.path.name if store is not None else 'graph.json'
            link=getattr(store,'provenance_link','../../'+filename) if store is not None else '../../'+filename
            out.append('[UNKNOWN: '+c['id']+'; owner '+c['owner']+']('+link+'#/claims/'+quote(c['id'],safe='')+')')
        for s in c['sources']:
            title=s['source_id']+' @ '+s['version']+' · '+s['locator']
            out.append('['+title.replace('[','').replace(']','')+']('+s['uri']+')')
    return ' '.join(dict.fromkeys(out))

def position(store,descriptor,link,side):
    if not link[side+'_refs']: return '',[]
    graph=descriptor[side+'_graph'];g=store.graphs[graph]
    objects=[d for _,d in g.nodes(data=True)]+[d for *_,d in g.edges(data=True)]
    objects += [d for records in g.graph.get('catalogs',{}).values() for d in records.values()]
    available={cid for obj in objects for cid in obj.get('claim_ids',[])}
    ids=[cid for cid in link['claim_ids'] if cid in available]
    claims=[store.meta['claims'][cid] for cid in ids]
    options=descriptor.get('loader_options',{});field=options.get(side+'_claim_field',graph+'_claim_ids').removesuffix('_claim_ids')+'_position'
    rows=link.get('source_record',{}).get(field,[])
    if rows:
        if any(r['claim_id'] not in ids for r in rows): raise ValueError('Position outside supporting claim scope')
        text=' '.join(r['statement'] for r in rows)
    else: text=' '.join(('Unverified: ' if not c.get('sources') else '')+c['statement'] for c in claims)
    return text,claims

def statements(store,traceability,link):
    classification=link['classification']
    if classification not in POLICY: raise ValueError('Unknown authority classification')
    desc=store.descriptor(traceability);spec,sc=position(store,desc,link,'source');code,cc=position(store,desc,link,'target')
    if classification in ('aligned','partial','conflicting') and (not spec or not code or not any(c.get('sources') for c in sc) or not any(c.get('sources') for c in cc)): raise ValueError('Two-sided authority requires both evidence positions')
    if classification=='specified-not-found' and (not spec or not any(c.get('sources') for c in sc)): raise ValueError('SPEC-ONLY requires specification evidence')
    if classification=='undocumented' and (not code or not any(c.get('sources') for c in cc)): raise ValueError('CODE-ONLY requires implementation evidence')
    scope=link.get('scope') or link.get('source_record',{}).get('scope_note') or 'Captured comparison scope only'
    both=list({c['id']:c for c in sc+cc}.values())
    if not both: raise ValueError('Comparison lacks evidence')
    citations(both,store)  # Source-free uncertainty requires an owner and explicit local record.
    if classification=='conflicting': text='Code behaviour: '+code+' '+citations(cc,store)+' **Specification says otherwise:** '+spec+' '+citations(sc,store)
    elif classification=='aligned': text=spec+' '+citations(sc,store)+' Implementation: '+code+' '+citations(cc,store)
    elif classification=='specified-not-found': text='Specification: '+spec+' '+citations(sc,store)+' Code counterpart not found in the bounded search. '+(code+' '+citations(cc,store) if code else '')
    elif classification=='undocumented': text='Code: '+code+' '+citations(cc,store)+' Documentation counterpart not found in the captured scope. '+(spec+' '+citations(sc,store) if spec else '')
    else: text='Specification position: '+(spec or 'unresolved')+' '+citations(sc,store)+' Code position: '+(code or 'unresolved')+' '+citations(cc,store)
    return {'comparison_id':link['id'],'traceability_graph':traceability,'classification':classification,'positions':{'specification':spec,'implementation':code},'text':'['+POLICY[classification]+'] '+text+' Scope: '+scope,'claim_ids':[c['id'] for c in both],'sources':[s for c in both for s in c['sources']]}

def diagram(store,graph,profile,scope=None):
    g=store.graphs[graph];nodes=set(g)
    if scope:
        hits={n for n,d in g.nodes(data=True) if n.casefold()==scope.casefold() or scope_matches(scope,n.rsplit(':',1)[-1]) or scope_matches(scope,d.get('label',''))}
        nodes=hits|{v for n in hits for v in list(g.predecessors(n))+list(g.successors(n))}
        if not nodes:
            # A comparison/topic ID need not be a structural node label.
            # Keep a real scoped context rather than emitting an empty diagram.
            mmd,dot,coverage=diagram(store,graph,profile,None)
            coverage['scope_note']='No structural label matched topic; showing captured context, no inferred relationships'
            return mmd,dot,coverage
    elif profile=='presentable':
        # A lexical cut of all external roles can erase every exchange. Select
        # one connected evidenced context, never join disjoint shard identities.
        connected=[set(c) for c in nx.weakly_connected_components(g) if len(c)>1]
        if connected:
            component=max(connected,key=lambda c:(len(c),sum(g.degree(n) for n in c),sorted(c)))
            processes=[n for n in component if g.nodes[n].get('kind')=='process']
            seed=sorted(processes or component,key=lambda n:(-g.degree(n),n))[0]
            nodes={seed};frontier=[seed]
            while frontier and len(nodes)<10:
                current=frontier.pop(0)
                adjacent=set(g.predecessors(current))|set(g.successors(current))
                for neighbor in sorted(adjacent-nodes,key=lambda n:(-g.degree(n),n)):
                    nodes.add(neighbor);frontier.append(neighbor)
                    if len(nodes)>=10:break
        else:nodes=set(sorted(g)[:10])
    eligible=[(u,v,k,d) for u,v,k,d in g.edges(keys=True,data=True) if u in nodes and v in nodes]
    groups={}
    for u,v,k,d in eligible:groups.setdefault((u,v),[]).append((k,d))
    if profile=='presentable':
        groups=dict(sorted(groups.items(),key=lambda pair:(-len(pair[1]),pair[0]))[:12])
        incident={n for pair in groups for n in pair}
        if incident:nodes=incident
    mapping={n:'n'+hashlib.sha256(n.encode()).hexdigest()[:16] for n in nodes}
    mermaid=['flowchart LR'];dot=['digraph Context {','rankdir=LR; graph [pad="0.25",nodesep="0.45",ranksep="0.7"]; node [shape=box,style="rounded,filled",fillcolor="#eaf1ff",fontname="Helvetica",fontsize=14]; edge [fontname="Helvetica",fontsize=12];']
    import textwrap
    for n in sorted(nodes):
        label=g.nodes[n]['label'];safe=re.sub(r'[\[\]"<>\n]',' ',label)
        mermaid.append('  '+mapping[n]+'["'+safe+'"]');dot.append(mapping[n]+' [label='+json.dumps(textwrap.fill(label,28) if profile=='presentable' else label)+'];')
    displayed=[]
    for (u,v),flows in groups.items():
        if profile=='presentable':
            label=str(len(flows))+' evidenced exchanges' if len(flows)>1 else flows[0][1].get('label',flows[0][1].get('data_dictionary',{}).get('label',''))
            labels=[(label,flows)]
        else:labels=[(d.get('label',d.get('data_dictionary',{}).get('label','')),[(k,d)]) for k,d in flows]
        for label,records in labels:
            compact=(label[:51]+'…') if profile=='presentable' and len(label)>54 else label
            safe_label=html.escape(re.sub(r'[\r\n]+',' ',compact),quote=True).replace('|','&#124;')
            mermaid.append('  '+mapping[u]+(' -->|"'+safe_label+'"| ' if safe_label else ' --> ')+mapping[v]);dot.append(mapping[u]+' -> '+mapping[v]+' [label='+json.dumps(textwrap.fill(compact,32))+'];')
            displayed.append(dict(source=u,target=v,label=compact,flow_ids=[k for k,d in records],full_labels=[d.get('label','') for k,d in records]))
    dot.append('}');selected_ids={k for row in displayed for k in row['flow_ids']}
    return '\n'.join(mermaid)+'\n','\n'.join(dot),{'graph':graph,'selected_nodes':len(nodes),'total_nodes':len(g),'selected_edges':len(selected_ids),'drawn_arrows':len(displayed),'grouped_exchanges':displayed,'omitted_context_flow_ids':[k for u,v,k,d in eligible if k not in selected_ids],'selection':'bounded connected context from one evidenced component; parallel exchanges grouped; other components omitted; no inferred edges' if profile=='presentable' else 'verification scope'}


def generate(root,profile='presentable',lens='BUSINESS',scope=None,kind='overview',traceability=None,config=None,review_candidate=False,publication='accepted',store_path=None,publication_info=None):
    if profile not in ('presentable','verification') or lens not in ('BUSINESS','TECHNICAL'): raise ValueError('Invalid independent profile/lens')
    if kind not in ('overview','architecture','process','topic','presentation'): raise ValueError('Invalid view kind')
    root=Path(root)
    if store_path is None:
        if review_candidate:store_path=root/'graph/candidate.json'
        else:
            from .provisional import resolve
            store_path,_,_,publication_info=resolve(root,publication)
    publication_info=publication_info or {}
    provisional=publication_info.get('publication_state')=='provisional'
    store=GraphStore(store_path);signature=digest(store.path.read_bytes())
    if provisional:
        from urllib.parse import quote
        store.provenance_link='/api/apps/onboarding/jobs/'+quote(root.name,safe='')+'/artifact?path='+quote(str(store.path.relative_to(root)),safe='')
    traces=store.names('traceability') if traceability is None else [traceability]
    rows=[]
    for t in traces:
        for link in trace_items(store,traceability=t): rows.append(statements(store,t,link))
    selected_claims=scoped_claim_ids(store,scope,kind) if scope else set(store.meta['claims'])
    if scope: rows=[r for r in rows if selected_claims.intersection(r['claim_ids'])]
    # Retain claims outside trace comparisons, including jobs with one source class.
    represented_claims={cid for row in rows for cid in row['claim_ids']}
    primary_rows=[]
    for cid,claim in store.meta['claims'].items():
        if cid in represented_claims: continue
        if cid not in selected_claims: continue
        sources=claim.get('sources',[])
        code=any(source.get('repository') for source in sources)
        tag='CODE-ONLY' if code else 'SPEC-ONLY'
        primary_rows.append({'comparison_id':'claim:'+cid,'traceability_graph':None,'record_kind':'unreconciled-primary-claim','classification':'unknown',
            'positions':{'specification':'' if code else claim['statement'],'implementation':claim['statement'] if code else ''},
            'text':'['+tag+'] '+claim['statement']+' '+citations([claim],store)+' Correspondence is unverified; no canonical comparison establishes agreement or absence.',
            'claim_ids':[cid],'sources':sources})
    rows+=primary_rows
    # Verification is exhaustive. Presentable selects per-process records and always retains conflicts.
    selected=rows
    if profile=='presentable' and not scope:
        ids={r['comparison_id'] for r in rows if r['classification']=='conflicting'}
        for name in store.names('primary'):
            g=store.graphs[name]
            for n,data in g.nodes(data=True):
                if data.get('kind')!='process': continue
                matches=[r for r in rows if set(r['claim_ids'])&set(data.get('claim_ids',[]))]
                if matches: ids.add(matches[0]['comparison_id'])
        selected=[r for r in rows if r['comparison_id'] in ids]
    stamp=now().replace(':','').replace('+','_');output=root/'graph/generated'/(stamp+'-'+kind+'-'+lens.lower());output.mkdir(parents=True)
    title={'overview':'Solution overview','architecture':'Solution structure & architecture','process':'Process detail','topic':'Topic drill-down','presentation':'Solution briefing'}[kind]
    lines=['# '+title,'', 'v0.1.0 proof of concept · '+profile+' · '+lens,'','Snapshot: '+signature+'. Static source evidence does not prove deployed runtime behaviour.','']
    if review_candidate: lines+=['Unaccepted candidate for independent review; this is not an accepted onboarding snapshot.','']
    if provisional: lines+=['PROVISIONAL REVIEWED SUBSET · NOT FULL ACCEPTANCE. Disputed and unreviewed claims are excluded. Coverage and topology are incomplete.','']
    preferred='intended' if lens=='BUSINESS' else 'implemented'
    graph=next((n for n in store.names('primary') if n==preferred),store.names('primary')[0])
    mmd,dot,coverage=diagram(store,graph,profile,scope)
    (output/'context.mmd').write_text(mmd);(output/'context.dot').write_text(dot)
    if shutil.which('dot'): proc=subprocess.run(['dot','-Tsvg'],input=dot,text=True,capture_output=True,timeout=60,check=True)
    else: proc=subprocess.run(['node',str(Path(__file__).parent/'render.mjs')],input=dot,text=True,capture_output=True,timeout=90,check=True)
    (output/'context.svg').write_text(proc.stdout)
    lines+=['![Context](context.svg)','','```mermaid',mmd.rstrip(),'```','']
    if lens=='BUSINESS': lines+=['## Capabilities and behaviour','']
    else:
        lines+=['## Registered architecture views','']
        for n in store.names('primary'):
            g=store.graphs[n];lines+=['- '+n+': '+str(len(g))+' elements, '+str(g.number_of_edges())+' evidence-backed flows.']
        lines+=['']
    for row in selected: lines+=['### '+row['comparison_id'],'',row['text'],'']
    represented={r['comparison_id'] for r in selected};omitted=[r['comparison_id'] for r in rows if r['comparison_id'] not in represented]
    lines+=['## Coverage and unresolved boundaries','',str(sum(bool(r['traceability_graph']) for r in selected))+' canonical comparisons rendered; '+str(sum(not r['traceability_graph'] for r in selected))+' unreconciled primary claims. Available records: '+str(len(rows))+'.', 'Omitted from this selective view: '+(', '.join(omitted) or 'none')+'.','Unknowns remain owned in the reconciliation artifacts. Missing tests/tasks/delivery sources do not establish coverage.','']
    (output/'document.md').write_text('\n'.join(lines))
    receipt={'source_state':'provisional' if provisional else 'review-candidate' if review_candidate else 'published-graph','snapshot_sha256':signature,'generator':'onboarding/0.1.0','schema_version':2,'profile':profile,'lens':lens,'scope':scope,'kind':kind,'paragraphs':selected,'canonical_comparisons':sum(bool(r['traceability_graph']) for r in selected),'unreconciled_primary_claims':sum(not r['traceability_graph'] for r in selected),'omitted_comparison_ids':omitted,'diagram':coverage,'output':str(output.relative_to(root))}
    receipt['publication_state']='provisional' if provisional else 'review-candidate' if review_candidate else 'accepted'
    receipt['accepted']=not (provisional or review_candidate)
    if kind=='presentation':
        from .presentation import render_presentation
        deck=presentation_deck(store,selected,graph,title,signature,output/'context.svg',lens,include_unmatched=not scope)
        if provisional:
            deck['slides'][0]['subtitle']='Provisional reviewed subset · incomplete coverage'
            for slide in deck['slides']: slide['notes']+=' Provisional subset, not full acceptance.'
        if review_candidate:
            deck['slides'][0]['subtitle']='Captured solution · candidate for independent review'
            for slide in deck['slides']: slide['notes']+=' Unaccepted candidate; independent semantic review pending.'
        processes=[{'id':n,'label':d['label'],'documented':any('Process graph object: '+n+';' in slide['notes'] for slide in deck['slides'])} for n,d in store.graphs[graph].nodes(data=True) if d.get('kind')=='process']
        if not scope and any(not p['documented'] for p in processes): raise ValueError('Presentation omitted a captured process')
        receipt['processes']=processes
        receipt['presentation']=render_presentation(deck,output/'presentation',config)
    if digest(store.path.read_bytes())!=signature: raise RuntimeError('Graph changed while generating views')
    write(output/'provenance.json',receipt)
    return receipt


def narrative(row):
    """Use recorded graph positions verbatim; do not speak citation metadata."""
    spec=row['positions']['specification'];code=row['positions']['implementation']
    kind=row['classification']
    if kind=='aligned': return spec
    if kind=='conflicting': return 'Implemented behaviour: '+code+' Specification says otherwise: '+spec
    if kind=='partial': return 'Partial correspondence. Specification: '+spec+' Implementation: '+code
    if kind=='specified-not-found': return 'Specification only: '+spec+' A counterpart was not found in the inspected code scope.'
    if kind=='undocumented': return 'Implementation only: '+code+' A counterpart was not found in the captured documentation scope.'
    return 'Correspondence remains unknown. Specification: '+(spec or 'unresolved')+' Implementation: '+(code or 'unresolved')


def presentation_deck(store,rows,graph,title,signature,context_svg,lens,include_unmatched=False):
    """Existing Forge layouts; narrative comes only from graph claim positions."""
    if not rows: raise ValueError('No evidence-backed presentation content')
    def notes(chosen):
        return 'Snapshot '+signature+'; '+json.dumps([{'comparison':r['comparison_id'],'traceability_graph':r['traceability_graph'],'classification':r['classification'],'sources':r['sources']} for r in chosen],ensure_ascii=False)
    g=store.graphs[graph]
    groups=[];assigned=set()
    for node,data in g.nodes(data=True):
        if data.get('kind')!='process': continue
        claims=set(data.get('claim_ids',[]))
        matched=[r for r in rows if claims.intersection(r['claim_ids'])]
        if matched:
            groups.append((data['label'],matched,node))
            assigned.update(i for i,r in enumerate(rows) if r in matched)
        elif include_unmatched: groups.append((data['label'],[],node))
    remaining=[r for i,r in enumerate(rows) if i not in assigned]
    if remaining: groups.append(('Additional recorded behaviour',remaining,None))
    image='data:image/svg+xml;base64,'+base64.b64encode(Path(context_svg).read_bytes()).decode()
    labels=[d['label'] for _,d in g.nodes(data=True) if d.get('kind')=='process']
    context_text='Captured process scope: '+', '.join(labels[:8])+'.' if labels else 'The context preserves captured entities and their recorded relationships.'
    slides=[{'layout':'title','title':title,'subtitle':'Evidence-backed solution understanding','badge':'v0.1.0 proof of concept','narration':context_text,'notes':notes(rows),'caption':'Captured evidence · '+signature[:12]},
            {'layout':'image_text','title':'Solution context','image':image,'image_theme_tint':'none','subtitle':'Recorded relationships','body':html.escape(context_text),'narration':context_text,'notes':notes(rows),'caption':'Selective context. No inferred connections. Snapshot '+signature[:12]}]
    for label,items,node in groups:
        process_note=' Process graph object: '+node+';' if node else ''
        if not items:
            slides.append({'layout':'bullets','title':html.escape(label),'bullets':['Detailed behaviour remains unverified in this scope.'],'narration':label+'. Detailed behaviour remains unverified in this scope.','notes':'Snapshot '+signature+';'+process_note,'caption':'UNKNOWN · '+signature[:12]})
            continue
        # Short, inspectable pages rather than a dense single slide per process.
        for offset in range(0,len(items),2):
            chosen=items[offset:offset+2];spoken=[narrative(r) for r in chosen]
            slide={'layout':'bullets','title':html.escape(label),'bullets':[html.escape(value) for value in spoken],
                   'narration':' '.join(spoken),'notes':notes(chosen)+process_note,'caption':' · '.join(POLICY[r['classification']] for r in chosen)+' · '+signature[:12]}
            if lens=='TECHNICAL': slide['callout']='Pinned source evidence; deployed runtime behaviour remains unproven.'
            slides.append(slide)
    return {'title':title,'maturity':'PoC','confidentiality':'Internal','slides':slides}
