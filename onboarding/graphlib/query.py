"""Read-only operations over any registered primary or traceability graph."""
import json
import re
import networkx as nx
from .store import qualified
from .registry import select_trace


def get_node(store,graph,node_id):
    return dict(store.graphs[graph].nodes[qualified(graph,node_id)] if store.descriptor(graph)['kind']=='primary' else store.graphs[graph].nodes[node_id])


def neighbors(store,graph,node_id):
    g=store.graphs[graph]
    node_id=qualified(graph,node_id) if store.descriptor(graph)['kind']=='primary' else node_id
    return {n:dict(g.nodes[n]) for n in sorted(set(g.predecessors(node_id))|set(g.successors(node_id)))}


def trace_items(store,classification=None,traceability=None):
    traceability=select_trace(store,traceability)
    return [dict(d) for d in store.graphs[traceability].graph['links'].values() if classification is None or d['classification']==classification]


def nodes_by_status(store,graph,status):
    return {n:dict(d) for n,d in store.graphs[graph].nodes(data=True) if d.get('status')==status}


def nodes_by_classification(store,graph,classification,traceability=None):
    items=trace_items(store,classification,traceability)
    references={n for link in items for side in ('source_refs','target_refs') for n in link[side]}
    claims={cid for link in items for cid in link['claim_ids']}
    return {n:dict(d) for n,d in store.graphs[graph].nodes(data=True) if n in references or set(d.get('claim_ids',[]))&claims}


def find_conflicts(store,traceability=None):
    # Canonical link records, independent of binary projection fan-out.
    return trace_items(store,'conflicting',traceability)


def unlinked_nodes(store,graph,traceability,side='target'):
    traceability=select_trace(store,traceability)
    d=store.descriptor(traceability)
    if side not in ('source','target') or d[side+'_graph']!=graph: raise ValueError('Graph does not match trace side')
    links=trace_items(store,traceability=traceability)
    linked={ref for link in links if link['classification'] not in ('undocumented','specified-not-found','unknown') for ref in link[side+'_refs']}
    linked_claims={cid for ref in linked for cid in store.resolve(graph,ref).get('claim_ids',[])}
    return {n:dict(data) for n,data in store.graphs[graph].nodes(data=True) if n not in linked and not set(data.get('claim_ids',[]))&linked_claims}


def undocumented_in_code(store,graph=None,traceability=None):
    traceability=select_trace(store,traceability)
    return unlinked_nodes(store,graph or store.descriptor(traceability)['target_graph'],traceability)


def specified_not_found(store,traceability=None):
    return trace_items(store,'specified-not-found',traceability)


def evidence_for(store,graph,target,edge=False):
    return (store.edge(graph,target) if edge else get_node(store,graph,target))['evidence']


def subgraph_touching(store,keyword,graphs=None):
    pattern=re.compile(r'(?<!\w)'+re.escape(keyword)+r'(?!\w)',re.I)
    matches=lambda d: bool(pattern.search(json.dumps(d,ensure_ascii=False)))
    result={}
    for graph in store.names() if graphs is None else graphs:
        g=store.graphs[graph];nodes={n for n,d in g.nodes(data=True) if matches(d)}
        matched_links={link['id'] for link in g.graph.get('links',{}).values() if matches(link)}
        edges=[(u,v,k,d) for u,v,k,d in g.edges(keys=True,data=True) if matches(d) or k in matched_links or u in nodes or v in nodes]
        for u,v,*_ in edges: nodes.update((u,v))
        result[graph]={'nodes':[dict(g.nodes[n]) for n in sorted(nodes)],'edges':[dict(d,key=k) for u,v,k,d in edges],
                       'links':[dict(link) for lid,link in g.graph.get('links',{}).items() if lid in matched_links or any(n in nodes for n in link['source_refs']+link['target_refs'])]}
    return result


def path_between(store,graph,source,destination,undirected=False):
    g=store.graphs[graph]
    if store.descriptor(graph)['kind']=='primary': source=qualified(graph,source);destination=qualified(graph,destination)
    return nx.shortest_path(g.to_undirected() if undirected else g,source,destination)

trace=path_between
