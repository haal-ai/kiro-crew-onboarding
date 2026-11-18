"""Import adapters. New domains register adapters; the store remains domain-neutral."""
import copy


def json_graph(document, descriptor, context):
    """Generic envelope: nodes[], edges[], optional catalogs/diagrams/metadata."""
    return copy.deepcopy(document)


def dfd(document, descriptor, context):
    catalog={c['id']:c for c in document['dictionary']}
    edges=[]
    for flow in document['flows']:
        d=copy.deepcopy(flow)
        did=d.get('data_dictionary_id',d.get('dictionary_id'))
        d['data_dictionary']=copy.deepcopy(catalog[did])
        edges.append(d)
    return {'nodes':copy.deepcopy(document['elements']),'edges':edges,
            'metadata':{k:copy.deepcopy(v) for k,v in document.items() if k not in ('elements','flows')},
            'diagrams':copy.deepcopy(document['diagrams']),
            'catalogs':{'dictionary':list(catalog.values())}}


def reconciliation(document, descriptor, context):
    """Adapt existing comparison records without inferring equivalence."""
    options=descriptor['loader_options']
    source=descriptor['source_graph']; target=descriptor['target_graph']
    links=[]; catalogs={source:{},target:{}}
    discrepancies=document.get('discrepancies',[])
    for item in document['items']:
        a=item[options['source_claim_field']]; b=item[options['target_claim_field']]
        for graph,ids in ((source,a),(target,b)):
            for cid in ids:
                claim=context['claims'][cid]
                catalogs[graph][cid]={'id':cid,'kind':'claim','claim_id':cid,'label':claim['statement'],
                                      'status':claim['status'],'claim_ids':[cid]}
        refs=[]
        for graph,field in ((source,options['source_refs_field']),(target,options['target_refs_field'])):
            for ref in item.get(field,[]):
                refs.append({'graph':graph,'collection':{'elements':'nodes','flows':'edges'}.get(ref['collection'],ref['collection']), 'id':ref['id']})
        links.append({'id':item['id'],'label':item['title'],'classification':options.get('classification_aliases',{}).get(item['classification'],item['classification']),
                      'source_classification':item['classification'], 'claim_ids':list(dict.fromkeys(a+b)),
                      'source_refs':[source+':claim:'+cid for cid in a], 'target_refs':[target+':claim:'+cid for cid in b],
                      'model_refs':refs,'discrepancy_ids':[d['id'] for d in discrepancies if d.get('reconciliation_id')==item['id']],
                      'source_record':copy.deepcopy(item)})
    return {'links':links,'primary_catalogs':{g:{'claim':list(cs.values())} for g,cs in catalogs.items()},
            'metadata':copy.deepcopy(document),'relation_semantics':'co-membership in an explicit source comparison, not inferred functional equivalence'}
