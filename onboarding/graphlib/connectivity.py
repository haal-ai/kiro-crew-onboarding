"""Deterministic topology checks. No model calls; reports include offending IDs."""
import json
import networkx as nx


class ConnectivityError(ValueError):
    def __init__(self,report):
        self.report=report
        super().__init__('CONNECTIVITY FAILED\n'+json.dumps(report,ensure_ascii=False,indent=2))


def serialized_report(payload,keys):
    """Inspect raw endpoints BEFORE NetworkX can implicitly create dangling nodes."""
    report={'passed':True,'graphs':{},'defects':[],'none_endpoints':0}
    for section in ('primary_graphs','traceability_graphs'):
        for name,graph in payload.get(section,{}).items():
            nodes={n.get(keys['name']) for n in graph.get('nodes',[])}
            defects=[];none=0
            for edge in graph.get(keys['edges'],[]):
                eid=edge.get('id',edge.get(keys['key'],'<missing-edge-id>'))
                for side,field in (('source',keys['source']),('target',keys['target'])):
                    endpoint=edge.get(field)
                    if endpoint is None: none+=1
                    if not isinstance(endpoint,str) or endpoint not in nodes:
                        defects.append({'edge_id':eid,'side':side,'endpoint':endpoint,'code':'dangling_serialized_endpoint'})
            if None in nodes: defects.append({'node_id':None,'code':'missing_serialized_node_id'})
            report['graphs'][name]={'node_count':len(nodes),'edge_count':len(graph.get(keys['edges'],[])),'none_endpoints':none,'defects':defects}
            report['none_endpoints']+=none
            report['defects'] += [dict(d,graph=name) for d in defects]
    report['passed']=not report['defects']
    return report


def connectivity_report(store):
    report={'passed':True,'graphs':{},'defects':[],'none_endpoints':0,'unresolved_primary_references':0}
    for name,g in store.graphs.items():
        descriptor=store.descriptor(name);kind=descriptor['kind']
        allow=descriptor.get('orphan_allowlist',{})
        defects=[];none=0;unresolved=0
        for u,v,k,data in g.edges(keys=True,data=True):
            for side,endpoint,attribute in (('source',u,'source'),('target',v,'destination')):
                if endpoint is None or data.get(attribute) is None: none+=1
                if not isinstance(endpoint,str) or endpoint not in g or g.nodes[endpoint].get('id')!=endpoint or data.get(attribute)!=endpoint:
                    defects.append({'code':'dangling_edge_endpoint','edge_id':str(k),'side':side,'endpoint':endpoint,'attribute_endpoint':data.get(attribute)})
                if kind=='traceability':
                    primary=descriptor[side+'_graph']
                    try:
                        if not isinstance(endpoint,str) or not endpoint.startswith(primary+':'): raise KeyError(endpoint)
                        store.resolve(primary,endpoint)
                    except (KeyError,ValueError,TypeError):
                        unresolved+=1;defects.append({'code':'unresolved_primary_reference','edge_id':str(k),'side':side,'endpoint':endpoint,'primary_graph':primary})
        required_nodes={ref for link in g.graph.get('links',{}).values() if link.get('source_refs') and link.get('target_refs') for side in ('source_refs','target_refs') for ref in link[side]}
        orphans=sorted(nx.isolates(g))
        components=sorted((sorted(component) for component in nx.weakly_connected_components(g)),key=lambda c:(-len(c),c))
        expected=[];unexpected=[]
        for node in orphans:
            reason=allow.get(node)
            if isinstance(reason,str) and reason.strip() and node not in required_nodes: expected.append({'id':node,'reason':reason})
            else:
                unexpected.append(node);defects.append({'code':'unexpected_orphan','node_id':node})
        # A counterpart makes degree > 0 mandatory even for explicitly allowlisted nodes.
        counterpart_orphans=[]
        if kind=='traceability':
            for lid,link in g.graph.get('links',{}).items():
                for side,other in (('source','target'),('target','source')):
                    if not link.get(other+'_refs'): continue
                    for node in link.get(side+'_refs',[]):
                        if node not in g or g.degree(node)==0:
                            counterpart_orphans.append({'link_id':lid,'node_id':node,'side':side})
                            defects.append({'code':'counterpart_without_incident_edge','link_id':lid,'node_id':node,'side':side})
        processes=[n for n,d in g.nodes(data=True) if d.get('kind')=='process']
        processes_without_input=sorted(n for n in processes if g.in_degree(n)==0)
        processes_without_output=sorted(n for n in processes if g.out_degree(n)==0)
        report['graphs'][name]={'kind':kind,'node_count':len(g),'edge_count':g.number_of_edges(),'orphan_list':orphans,
            'expected_orphans':expected,'defect_orphans':unexpected,'counterpart_orphans':counterpart_orphans,
            'processes_without_input':processes_without_input,'processes_without_output':processes_without_output,
            'weakly_connected_component_count':len(components),'weakly_connected_components':components,
            'none_endpoints':none,'unresolved_primary_references':unresolved,'defects':defects}
        report['none_endpoints']+=none;report['unresolved_primary_references']+=unresolved
        report['defects'] += [dict(d,graph=name) for d in defects]
    report['passed']=not report['defects']
    return report


def enforce(report):
    if not report['passed']: raise ConnectivityError(report)
    return report
