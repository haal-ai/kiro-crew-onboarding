"""Read-only graph exploitation shared by stdio MCP and app-local callers."""
from pathlib import Path
import networkx as nx
from . import jobs
from .data_binding import resolve_data_root, require_unpaused
from .common import digest,read
from .graphlib.store import GraphStore,qualified
from .graphlib import query


def mcp_dispatch(name,arguments,data_dir):
    require_unpaused()
    data_dir=resolve_data_root(data_dir)
    a=dict(arguments);root,job=jobs.knowledge_root(Path(data_dir),a.pop('job_id'))
    if name=='code_architecture' and a.get('view') in ('dfd-status','dfd'):
        from . import dfd_access
        if a.pop('view')=='dfd-status':return dict(job_id=job['id'],scope=job['boundary'],dfd=dfd_access.status(root,job))
        return dfd_access.query(root,job,**a)
    if name=='code_architecture' and a.get('view','graph')!='graph':
        from .architecture_guide import query as architecture_query
        from .common import contained
        pointer=read(root/'outputs/architecture-guide-current.json');path=contained(root,pointer['directory'])/'guide.json'
        return dict(job_id=job['id'],snapshot_sha256=digest(path.read_bytes()),result=architecture_query(root,a['view'],a.get('repository','')),publication_state='reviewed-scoped-architecture',accepted=False)
    if name in ('need_dossier','code_architecture','documentation_glossary'):
        from .common import contained
        if name=='need_dossier':
            from .need_assist import valid_id
            identifier=a.get('investigation_id') or read(root/'outputs/need-current.json')['id']
            path=root/'outputs/needs'/valid_id(identifier)/'dossier.json'
        elif name=='code_architecture':path=contained(root,read(root/'outputs/architecture-current.json')['directory'])/'architecture.json'
        else:path=root/'outputs/glossary.json'
        value=read(path)
        from . import knowledge_review
        if name=='documentation_glossary':value=knowledge_review.glossary(root,value)
        elif name=='code_architecture':value=knowledge_review.graph(root,value)
        return dict(job_id=job['id'],snapshot_sha256=digest(path.read_bytes()),human_review_revision=knowledge_review.journal(root)['revision'],scope=job['boundary'],result=value,publication_state='scoped-evidence-with-human-corrections',accepted=False)
    if name in ('repository_ai_assets','history_timeline','history_search','history_neighbors','history_coverage','handle_need','knowledge_risk','change_details'):
        from .history_tools import query as history_query
        return dict(history_query(root,name,a),job_id=job['id'],scope=job['boundary'],publication_state='history-evidence',accepted=False)
    if name=='practices' and job.get('config',{}).get('workflow')=='history-v2':
        from .common import contained
        pointer=root/'outputs/practices-current.json'
        if not pointer.exists():raise ValueError('Run the code-practices capability first')
        path=contained(root,read(pointer)['directory'])/'practices.json'
        from .knowledge_review import practices
        cat=practices(root,read(path))
        return dict(job_id=job['id'],publication_state='code-practices',snapshot_sha256=digest(path.read_bytes()),human_review_revision=cat.get('human_review_revision',0),result=dict(cat,established=[e for e in cat['established'] if all(not a.get(k) or a[k] in str(e.get(k,'')) for k in ('language','category','repository'))]))
    from .provisional import resolve
    publication=a.pop('publication','accepted')
    path,index,catalogue,publication_info=resolve(root,publication)
    store=GraphStore(path);signature=digest(path.read_bytes())
    graph=a.pop('graph',None)
    if name in ('overview','generate'):
        from .views import generate
        result=generate(root,config=job.get('config',{}),publication=publication,**a)
    elif name=='cypher':
        from .graphlib.cypher import execute
        if graph: store.descriptor(graph)
        result=execute(a['query'],path,index,max_rows=max(1,min(int(a.get('limit',100)),1000)))
    elif name=='practices':
        cat=read(catalogue)
        result=dict(cat,established=[e for e in cat['established'] if all(not a.get(k) or a[k] in str(e.get(k,'')) for k in ('language','category','repository'))])
        from .practice_questions import published_guidance
        result['developer_questions']=published_guidance(root,a.get('repository',''))
    elif name in ('find_conflicts','undocumented_in_code'):
        graph=graph or store.names('traceability')[0]
        result=query.trace_items(store,'conflicting' if name=='find_conflicts' else 'undocumented',graph)
    elif name=='evidence_for':
        graph=graph or 'implemented';target=a['node_id']
        result=store.meta['claims'][target] if target in store.meta['claims'] else query.evidence_for(store,graph,target)
    elif name in ('neighbors','trace','subgraph_touching'):
        graph=graph or 'implemented';g=store.graphs[graph];node=a['node_id'];depth=max(0,min(int(a.get('depth',1)),5))
        if store.descriptor(graph)['kind']=='primary': node=qualified(graph,node)
        if node not in g: raise ValueError('Unknown stable node ID')
        distances=nx.single_source_shortest_path_length(g.to_undirected(as_view=True),node,cutoff=depth)
        selected=sorted(distances)[:500];sg=g.subgraph(selected)
        result={'nodes':[dict(g.nodes[n],id=n) for n in selected],'edges':[dict(d,source=u,target=v,key=k) for u,v,k,d in sg.edges(keys=True,data=True)],'truncated':len(distances)>500}
        if name=='trace': result['canonical_links']=[x for x in query.trace_items(store,traceability=graph) if set(x['source_refs']+x['target_refs'])&set(selected)]
    else: raise ValueError('Unsupported read-only tool')
    if digest(path.read_bytes())!=signature: raise RuntimeError('Snapshot changed during query')
    return {'job_id':job['id'],'snapshot_sha256':signature,'graph':graph,'scope':job['boundary'],'limitations':job.get('limitations',[]),'publication_state':publication,'accepted':publication=='accepted','coverage_complete':publication_info.get('coverage_complete',publication=='accepted'),'result':result}
