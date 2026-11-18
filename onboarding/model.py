"""Generic registry construction, canonical comparisons and atomic acceptance."""
import copy
import json
from pathlib import Path
from .common import write,read,now,digest
from .graphlib.store import GraphStore
from .graphlib.connectivity import connectivity_report,enforce

LABELS={'partially-implemented':'partial','undocumented-implementation':'undocumented'}
CLASSIFICATIONS=['aligned','partial','undocumented','specified-not-found','conflicting','unknown']
NODE_SCHEMA={'type':'object','required':['id','kind','label','status','claim_ids'],'properties':{'id':{'type':'string','minLength':1},'kind':{'type':'string'},'label':{'type':'string','minLength':1},'claim_ids':{'type':'array','items':{'type':'string'}},'status':{'enum':['supported','inferred','unknown','stale','accepted']}}}
EDGE_SCHEMA={'type':'object','required':['id','source','destination','claim_ids'],'properties':{'id':{'type':'string'},'source':{'type':'string'},'destination':{'type':'string'},'claim_ids':{'type':'array','items':{'type':'string'}}}}
LINK_SCHEMA={'type':'object','required':['id','classification','source_refs','target_refs','claim_ids','scope'],'properties':{'classification':{'enum':CLASSIFICATIONS},'source_refs':{'type':'array','items':{'type':'string'}},'target_refs':{'type':'array','items':{'type':'string'}},'scope':{'type':'string','minLength':1}}}

def descriptor(name,kind='primary',**kwargs):
    return dict(name=name,kind=kind,loader='onboarding.graphlib.loaders:json_graph',node_schema=NODE_SCHEMA,edge_schema=EDGE_SCHEMA,**({'link_schema':LINK_SCHEMA} if kind=='traceability' else {}),**kwargs)

def build(root,proposals,claims,baselines):
    """Stage a candidate; failed validation never replaces the last accepted graph."""
    root=Path(root);path=root/'graph/candidate.json';obj=GraphStore.__new__(GraphStore);obj.path=path;obj.graphs={}
    from .jobs import preserve_input
    preserve_input(root,path)
    schema=read(Path(__file__).parent/'graphlib/evidence.schema.json')
    obj.meta={'schema_version':2,'created_at':read(path).get('created_at',now()) if path.exists() else now(),'manifest':{'graphs':{}},'claims':claims,'evidence_schema':schema,'evidence_metadata':{'baselines':baselines},'audit':[],'source_manifest':{}}
    primary=[p for p in proposals if p['descriptor']['kind']=='primary'];traces=[p for p in proposals if p['descriptor']['kind']=='traceability']
    for p in primary+traces:
        d=copy.deepcopy(p['descriptor']);d['loader']='onboarding.graphlib.loaders:json_graph'
        if d['kind']=='traceability':
            for link in p['document']['links']:
                original=link['classification'];link['classification']=LABELS.get(original,original);link.setdefault('source_classification',original)
                if link['classification']!='aligned' and (not link.get('owner') or not link.get('next_evidence')): raise ValueError('Non-aligned comparison needs an owner and next evidence')
                if not link.get('source_refs') and not link.get('target_refs'): raise ValueError('Empty comparison')
        obj._register(d,p['document'])
    obj.refresh_evidence();obj.save();enforce(connectivity_report(obj))
    return obj


def accept(root,store,verification):
    root=Path(root)
    if not verification.get('passed'): raise ValueError('Counter-verification failed')
    report=store.verify()
    if not report['passed']: raise ValueError('Graph round-trip failed')
    path=root/'graph/graph.json'
    if path.exists(): raise FileExistsError('Accepted graph exists; refresh requires a new snapshot')
    store.path=path;store.save();sha=digest(path.read_bytes())
    snap={'schema_version':1,'sha256':sha,'accepted_at':now(),'graphs':store.names(),'baselines':store.meta['evidence_metadata'].get('baselines',{}),'counter_verification':verification,'validation':report,'deployment_proven':False}
    write(root/'graph/snapshot.json',snap);return snap


def aggregate(proposals,name='implemented'):
    nodes=[];edges=[];ids=set();counts={}
    for p in proposals:
        origin=p['descriptor']['name'];ns=p['document']['nodes'];es=p['document']['edges'];counts[origin]={'nodes':len(ns),'edges':len(es)}
        mapping={n['id']:origin+'::'+n['id'] for n in ns}
        for n in ns:
            record=copy.deepcopy(n);record['id']=mapping[n['id']];record['origin_graph']=origin
            if record.get('parent_process'): record['parent_process']=mapping[record['parent_process']]
            if record['id'] in ids: raise ValueError('Duplicate aggregate identity')
            ids.add(record['id']);nodes.append(record)
        for e in es:
            record=copy.deepcopy(e);record.update(id=origin+'::'+e['id'],source=mapping[e['source']],destination=mapping[e['destination']],origin_graph=origin);edges.append(record)
    if len(nodes)!=sum(c['nodes'] for c in counts.values()) or len(edges)!=sum(c['edges'] for c in counts.values()): raise ValueError('Aggregate counts failed')
    allow={}
    for p in proposals:
        origin=p['descriptor']['name']
        for key,reason in p['descriptor'].get('orphan_allowlist',{}).items():
            short=key.removeprefix(origin+':');allow[name+':'+origin+'::'+short]=reason
    return {'descriptor':descriptor(name,orphan_allowlist=allow),'document':{'nodes':nodes,'edges':edges,'metadata':{'repository_graph_counts':counts,'cross_repository_identity':'No equivalence inferred from similar names'}}}


def trace_proposal(value):
    """Retain owned one-sided canonical records without inventing counterpart edges."""
    allow=copy.deepcopy(value.get('orphan_allowlist',{}))
    for link in value['document']['links']:
        if 'correspondences' not in link:
            if len(link.get('source_refs',[]))>1 or len(link.get('target_refs',[]))>1:
                raise ValueError('Many-to-many comparisons require explicit evidenced correspondences')
        sources=link.get('source_refs',[]);targets=link.get('target_refs',[])
        classification=LABELS.get(link['classification'],link['classification'])
        one_sided=(sources and not targets and classification in ('specified-not-found','unknown')) or (targets and not sources and classification in ('undocumented','unknown'))
        if not one_sided or not all(link.get(k) for k in ('scope','owner','next_evidence','claim_ids')): continue
        reason='One-sided canonical comparison '+link['id']+' ('+classification+'); inspected scope: '+link['scope']+'; owner: '+link['owner']+'; next evidence: '+link['next_evidence']
        for node in sources+targets:
            allow[node]=allow[node]+'; '+reason if node in allow else reason
    return {'descriptor':descriptor('traceability',kind='traceability',source_graph='intended',target_graph='implemented',orphan_allowlist=allow),'document':value['document']}
