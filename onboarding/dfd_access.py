"""Solution-bound discovery and bounded read-only access to optional code DFDs."""
import networkx as nx
from .common import read,contained,digest


def status(root,job):
    option=root/'control/code-dfd-option.json'
    enabled=read(option)['enabled'] if option.exists() else job.get('config',{}).get('code_dfd',False)
    enabled=job.get('workspace_settings',{}).get('code_dfd',enabled)
    progress=root/'control/v2-architecture-status.json'
    saved=read(progress) if progress.exists() else {}
    pointer=root/'outputs/architecture-current.json'
    publication=read(pointer) if enabled and pointer.exists() else None
    if publication:
        from .knowledge_review import graph as reviewed_graph
        publication=dict(publication)
        projected=reviewed_graph(root,read(contained(root,publication['directory'])/'architecture.json'))
        publication['gaps']=projected.get('graph',{}).get('gaps',publication.get('gaps',[]))
        publication['reconciliation']=projected.get('graph',{}).get('reconciliation',publication.get('reconciliation',{}))
    reconciled=bool(publication and publication.get('reconciliation',{}).get('reviewed'))
    from .knowledge_review import journal
    return dict(enabled=enabled,available=publication is not None,human_review_revision=journal(root)['revision'],phase=saved.get('phase','not-started') if enabled else 'disabled',reconciled=reconciled,gaps=publication.get('gaps',[]) if publication else [],error=saved.get('error') if enabled else None,publication=publication,progress_scope='Saved app progress, not a live worker heartbeat.',instruction=('Use architecture(view="dfd") for the published code flows and exact evidence. Unresolved connections and repository exclusions remain explicit.' if publication else 'Code DFD extraction is optional. Enable and run it in the application; do not substitute activity links or repository relationships for data flows.'))


def query(root,job,repository='',node_id='',depth=1,limit=50):
    state=status(root,job)
    if not state['available']:return dict(job_id=job['id'],scope=job['boundary'],dfd=state,result=None)
    path=contained(root,state['publication']['directory'])/'architecture.json';content=path.read_bytes()
    import json
    from .knowledge_review import graph as reviewed_graph
    graph=nx.node_link_graph(reviewed_graph(root,json.loads(content)),edges='edges')
    depth=max(0,min(int(depth),3));limit=max(1,min(int(limit),200))
    if repository and repository not in graph.graph['baselines']:raise ValueError('Unknown repository in this DFD')
    if node_id and node_id not in graph:raise ValueError('Unknown code DFD node')
    selected={n for n,d in graph.nodes(data=True) if not repository or d.get('repository')==repository}
    if node_id:
        if node_id not in selected:raise ValueError('Node is outside the selected repository')
        selected=set(nx.single_source_shortest_path_length(graph.to_undirected(as_view=True),node_id,cutoff=depth))
    elif repository:
        selected|={v for u in list(selected) for v in graph.to_undirected(as_view=True).neighbors(u)}
    candidates=sorted(selected,key=lambda n:(n!=node_id,str(n)));nodes=candidates[:200];chosen=set(nodes)
    edges=[dict(d,source=u,target=v,key=k) for u,v,k,d in graph.edges(keys=True,data=True) if u in chosen and v in chosen]
    kept=edges[:limit];claims={i for n in nodes for i in graph.nodes[n].get('claim_ids',[])}|{i for e in kept for i in e.get('claim_ids',[])}
    if digest(path.read_bytes())!=digest(content):raise ValueError('Code DFD changed during query')
    return dict(job_id=job['id'],scope=job['boundary'],snapshot_sha256=digest(content),dfd=state,result=dict(nodes=[dict(graph.nodes[n],id=n) for n in nodes],edges=kept,claims={i:graph.graph['claims'][i] for i in sorted(claims)},baselines={r:b['commit'] for r,b in graph.graph['baselines'].items()},total_nodes=len(candidates),total_edges=len(edges),truncated=len(candidates)>len(nodes) or len(edges)>len(kept),limitations=['Pinned static code; execution and deployment remain unverified.','Repository queries include adjacent cross-repository endpoints. Use node_id/depth for focused traversal, or SolutionClient.code_dfd_graph() for the complete frozen graph.']))
