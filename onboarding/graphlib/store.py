"""Registry-driven primary and traceability NetworkX graphs; schema version 2."""
from __future__ import annotations
import copy
import hashlib
import json
import os
from pathlib import Path
from datetime import datetime, timezone
import networkx as nx
from jsonschema import Draft202012Validator, FormatChecker
from .registry import check_descriptor, load
from .connectivity import connectivity_report, serialized_report, enforce

ROOT=Path(__file__).resolve().parent
DEFAULT_STORE=ROOT/'graph.json'
LINK_OPTIONS=dict(edges='edges',source='source',target='target',name='id',key='key')
LEGACY_LINK_OPTIONS=dict(edges='edges',source='__source',target='__target',name='__node',key='__key')


def read(path): return json.loads(Path(path).read_text())
def digest(path): return hashlib.sha256(Path(path).read_bytes()).hexdigest()
def now(): return datetime.now(timezone.utc).isoformat()
def qualified(graph, identifier):
    identifier=str(identifier)
    return identifier if identifier.startswith(graph+':') else graph+':'+identifier


def trace_pairs(link):
    """Legacy stores retain co-membership; new explicit pairs never cross-expand."""
    if 'correspondences' not in link:
        return [(a,b) for a in link['source_refs'] for b in link['target_refs']]
    pairs=[]
    for pair in link['correspondences']:
        a,b=pair['source'],pair['target']
        if a not in link['source_refs'] or b not in link['target_refs']:
            raise ValueError('Correspondence outside canonical reference sets')
        if not pair.get('reason') or not pair.get('claim_ids') or not set(pair['claim_ids'])<=set(link['claim_ids']):
            raise ValueError('Correspondence needs reasoning and canonical supporting claims')
        if (a,b) in pairs: raise ValueError('Duplicate explicit correspondence')
        pairs.append((a,b))
    if link['source_refs'] and link['target_refs']:
        if {a for a,b in pairs}!=set(link['source_refs']) or {b for a,b in pairs}!=set(link['target_refs']):
            raise ValueError('Every two-sided reference requires an explicit correspondence')
    return pairs


class GraphStore:
    def __init__(self,path=DEFAULT_STORE):
        self.path=Path(path)
        data=read(self.path)
        if data['schema_version']!=2: raise ValueError('Use the explicit migration for a version 1 store')
        self.meta={k:v for k,v in data.items() if k not in ('primary_graphs','traceability_graphs')}
        keys=data.get('node_link_format',LEGACY_LINK_OPTIONS)
        enforce(serialized_report(data,keys))
        self.graphs={name:nx.node_link_graph(g,**keys) for section in ('primary_graphs','traceability_graphs') for name,g in data[section].items()}
        for graph in self.graphs.values():
            for nid,record in graph.nodes(data=True): record['id']=nid
            for u,v,k,record in graph.edges(keys=True,data=True): record.update(id=k,source=u,destination=v)
        if set(data['primary_graphs'])!=set(self.names('primary')) or set(data['traceability_graphs'])!=set(self.names('traceability')): raise ValueError('Persisted sections disagree with manifest')
        self.validate()

    def names(self,kind=None):
        return [n for n,d in self.meta['manifest']['graphs'].items() if kind is None or d['kind']==kind]

    def descriptor(self,name): return self.meta['manifest']['graphs'][name]

    @classmethod
    def import_sources(cls,workspace=ROOT.parent,path=DEFAULT_STORE,manifest=ROOT/'manifest.json'):
        path=Path(path)
        if path.exists(): raise FileExistsError('Import refuses to overwrite the maintained source of truth')
        config=read(manifest)
        obj=cls.__new__(cls);obj.path=path;obj.graphs={}
        evidence_path=Path(workspace)/config['claims_source']
        evidence=read(evidence_path)
        claims={c['id']:c for c in evidence['claims']}
        if len(claims)!=len(evidence['claims']): raise ValueError('Duplicate claim ID')
        obj.meta={'schema_version':2,'created_at':now(),'manifest':{'graphs':{}},'claims':claims,
                  'evidence_metadata':{k:v for k,v in evidence.items() if k!='claims'},
                  'evidence_schema':read(ROOT/'evidence.schema.json'),'audit':[],
                  'source_manifest':{'claims':{'path':str(evidence_path),'sha256':digest(evidence_path)}}}
        for kind in ('primary','traceability'):
            for descriptor in config['graphs']:
                if descriptor['kind']!=kind: continue
                source=Path(workspace)/descriptor['source']
                obj._register(descriptor,read(source))
                obj.meta['source_manifest'][descriptor['name']]={'path':str(source),'sha256':digest(source)}
        obj.refresh_evidence();obj.save()
        return obj

    def _register(self,descriptor,document):
        d=check_descriptor(descriptor);name=d['name']
        if name in self.graphs: raise ValueError('Graph already registered: '+name)
        if d['kind']=='traceability':
            for endpoint in (d['source_graph'],d['target_graph']):
                if endpoint not in self.names('primary'): raise ValueError('Trace endpoint must be a registered primary graph')
        adapted=load(d,document,{'claims':self.meta['claims'],'store':self})
        required=('nodes','edges') if d['kind']=='primary' else ('links',)
        if not isinstance(adapted,dict) or any(not isinstance(adapted.get(key),list) for key in required): raise ValueError('Loader must return explicit record lists')
        g=nx.MultiDiGraph(metadata=copy.deepcopy(adapted.get('metadata',{})),source_document=copy.deepcopy(document),source_document_sha256=hashlib.sha256(json.dumps(document,sort_keys=True,ensure_ascii=False).encode()).hexdigest())
        self.meta['manifest']['graphs'][name]=d;self.graphs[name]=g
        if d['kind']=='primary':
            g.graph.update(catalogs={},diagrams=[],baseline_nodes={},baseline_edges={})
            for node in adapted.get('nodes',[]): self._add_primary_node(name,node)
            for edge in adapted.get('edges',[]):
                raw=copy.deepcopy(edge);eid=qualified(name,raw['id'])
                u=qualified(name,raw['source']);v=qualified(name,raw['destination'])
                if u not in g or v not in g: raise ValueError('Orphan edge '+eid)
                if eid in g.graph['baseline_edges']: raise ValueError('Duplicate edge ID')
                raw.update(id=eid,source_id=edge['id'],source=u,destination=v,claim_ids=raw.get('claim_ids',[]))
                g.add_edge(u,v,key=eid,**raw);g.graph['baseline_edges'][eid]=copy.deepcopy(raw)
            self._add_catalogs(name,adapted.get('catalogs',{}))
            for diagram in adapted.get('diagrams',[]):
                diagram=copy.deepcopy(diagram)
                diagram['element_ids']=[qualified(name,n) for n in diagram['element_ids']]
                diagram['flow_ids']=[qualified(name,e) for e in diagram['flow_ids']]
                g.graph['diagrams'].append(diagram)
        else:
            g.graph.update(links={},baseline_links={},relation_semantics=adapted.get('relation_semantics','explicit source-to-target link'))
            for primary,catalogs in adapted.get('primary_catalogs',{}).items():
                if primary not in (d['source_graph'],d['target_graph']): raise ValueError('Catalog outside trace scope')
                self._add_catalogs(primary,catalogs)
            for link in adapted.get('links',[]):
                link=copy.deepcopy(link);lid=qualified(name,link['id'])
                if lid in g.graph['links']: raise ValueError('Duplicate trace link')
                link.update(id=lid,source_id=link['id'],claim_ids=link.get('claim_ids',[]))
                g.graph['links'][lid]=link;g.graph['baseline_links'][lid]=copy.deepcopy(link)
            self.rebuild_trace(name)

    def _add_primary_node(self,name,node):
        g=self.graphs[name];data=copy.deepcopy(node);nid=qualified(name,node['id'])
        if nid in g: raise ValueError('Duplicate node '+nid)
        data.update(id=nid,source_id=node['id'],claim_ids=data.get('claim_ids',[]))
        if data.get('parent_process') is not None: data['parent_process']=qualified(name,data['parent_process'])
        g.add_node(nid,**data)
        g.graph['baseline_nodes'][nid]=copy.deepcopy(data)

    def _add_catalogs(self,name,catalogs):
        g=self.graphs[name]
        for collection,records in catalogs.items():
            existing=g.graph['catalogs'].setdefault(collection,{})
            for record in records:
                nid=name+':'+collection+':'+str(record['id'])
                value=copy.deepcopy(record);value.update(id=nid,source_id=record['id'],claim_ids=record.get('claim_ids',[]))
                if nid in existing and {k:v for k,v in existing[nid].items() if k!='evidence'}!=value: raise ValueError('Conflicting catalog record '+nid)
                existing[nid]=value

    def resolve(self,graph,identifier):
        g=self.graphs[graph];identifier=qualified(graph,identifier)
        if identifier in g: return g.nodes[identifier]
        for *_,data in g.edges(keys=True,data=True):
            if data['id']==identifier: return data
        for records in g.graph.get('catalogs',{}).values():
            if identifier in records: return records[identifier]
        raise KeyError(identifier)

    def rebuild_trace(self,name):
        g=self.graphs[name];d=self.descriptor(name)
        g.clear_edges();g.remove_nodes_from(list(g))
        for link in g.graph['links'].values():
            for side in ('source','target'):
                graph=d[side+'_graph']
                for identifier in link[side+'_refs']:
                    if not identifier.startswith(graph+':'): raise ValueError('Trace endpoint namespace mismatch')
                    record=self.resolve(graph,identifier)
                    g.add_node(identifier,id=identifier,kind='reference',graph=graph,reference=identifier,label=record.get('label',record.get('name',identifier)),status=record.get('status','unknown'),claim_ids=copy.deepcopy(record.get('claim_ids',[])))
            for u,v in trace_pairs(link):
                pair=next((p for p in link.get('correspondences',[]) if p['source']==u and p['target']==v),None)
                g.add_edge(u,v,key=link['id'],id=link['id'],link_id=link['id'],source=u,destination=v,classification=link['classification'],claim_ids=copy.deepcopy(pair['claim_ids'] if pair else link['claim_ids']))

    def refresh_evidence(self):
        for name in self.names('primary'):
            for records in self.graphs[name].graph.get('catalogs',{}).values():
                for data in records.values():
                    if data.get('claim_id') in self.meta['claims']:
                        c=self.meta['claims'][data['claim_id']];data.update(label=c['statement'],status=c['status'])
        for name in self.names('traceability'): self.rebuild_trace(name)
        for g in self.graphs.values():
            records=list(dict(g.nodes(data=True)).values())+[d for *_,d in g.edges(keys=True,data=True)]+list(g.graph.get('links',{}).values())
            records += [d for catalog in g.graph.get('catalogs',{}).values() for d in catalog.values()]
            for data in records: data['evidence']=[copy.deepcopy(self.meta['claims'][cid]) for cid in data.get('claim_ids',[])]

    def validate(self):
        enforce(connectivity_report(self))
        if set(self.graphs)!=set(self.names()): raise ValueError('Manifest/store mismatch')
        claims=self.meta['claims'];validator=Draft202012Validator(self.meta['evidence_schema'],format_checker=FormatChecker())
        for cid,c in claims.items():
            if cid!=c['id']: raise ValueError('Claim key mismatch')
            validator.validate(c)
            for s in c['sources']:
                if not all(str(s.get(k,'')).strip() for k in ('source_id','uri','version','locator','retrieved_at')): raise ValueError('Incomplete source '+cid)
                inventory_uri=s.get('repository','').removesuffix('.git')+'/tree/'+str(s.get('commit',''))
                if s['uri']==inventory_uri and not s.get('path'):
                    import re
                    if s.get('version')!=s.get('commit') or not re.fullmatch(r'[0-9a-f]{40}',s.get('commit','')) or 'excerpt' not in s or any(not re.fullmatch(r'[0-7]{6} (?:blob|commit) [0-9a-f]{40}\t.+',line) for line in s['excerpt'].splitlines()):
                        raise ValueError('Incomplete pinned tree-inventory evidence '+cid)
                    continue
                tree_uri=s.get('repository','').removesuffix('.git')+'/tree/'+str(s.get('commit',''))+'/'+str(s.get('path',''))
                if s['uri']==tree_uri and 'line_start' not in s and 'line_end' not in s:
                    import re
                    pattern=r'(?:160000 commit|040000 tree) [0-9a-f]{40}\t'+re.escape(s.get('path',''))
                    if s.get('version')!=s.get('commit') or not re.fullmatch(r'[0-9a-f]{40}',s.get('commit','')) or not re.fullmatch(pattern,s.get('excerpt','')):
                        raise ValueError('Incomplete pinned tree-entry evidence '+cid)
                    continue
                if s.get('repository') or s.get('commit') or 'github.com' in s['uri']:
                    if not all(s.get(k) for k in ('repository','commit','path','line_start','line_end')) or not 0<s['line_start']<=s['line_end']: raise ValueError('Incomplete code evidence '+cid)
                    # Both common exact-line spellings retain optional human context.
                    # The pinned file/range and excerpt are independently verified.
                    locators=(s['path']+':L'+str(s['line_start'])+'-L'+str(s['line_end']),s['path']+':'+str(s['line_start'])+'-'+str(s['line_end']))
                    if s['line_start']==s['line_end']:locators+=(s['path']+':L'+str(s['line_start']),s['path']+':'+str(s['line_start']))
                    exact=any(s['locator']==loc or s['locator'].startswith(loc+';') for loc in locators)
                    if not s.get('symbol') and (not exact or not (s.get('excerpt') or s.get('excerpt_sha256'))): raise ValueError('Code evidence needs a symbol or exact evidenced line locator '+cid)
                elif 'atlassian.net' in s['uri'] and not (s.get('excerpt') or s.get('excerpt_sha256')): raise ValueError('Page excerpt required')
        for name,g in self.graphs.items():
            d=check_descriptor(self.descriptor(name))
            if 'source_document_sha256' in g.graph and hashlib.sha256(json.dumps(g.graph['source_document'],sort_keys=True,ensure_ascii=False).encode()).hexdigest()!=g.graph['source_document_sha256']: raise ValueError('Source snapshot changed')
            for nid,data in g.nodes(data=True):
                Draft202012Validator(d['node_schema']).validate(data)
                if any(not isinstance(data.get(k),str) or not data[k].strip() for k in ('id','kind','label','status')): raise ValueError('Incomplete node record')
                if nid!=data['id']: raise ValueError('Node identity mismatch')
                if d['kind']=='primary' and not nid.startswith(name+':'): raise ValueError('Node namespace mismatch')
                if data.get('parent_process') is not None and data['parent_process'] not in g: raise ValueError('Orphan parent')
            for u,v,k,data in g.edges(keys=True,data=True):
                Draft202012Validator(d['edge_schema']).validate(data)
                if data['id']!=k or data['source']!=u or data['destination']!=v: raise ValueError('Edge identity mismatch')
            records=list(dict(g.nodes(data=True)).values())+[e for *_,e in g.edges(keys=True,data=True)]
            records += [e for catalog in g.graph.get('catalogs',{}).values() for e in catalog.values()]
            records += list(g.graph.get('links',{}).values())
            for data in records:
                ids=data.get('claim_ids',[])
                if not isinstance(ids,list) or len(ids)!=len(set(ids)) or any(cid not in claims for cid in ids): raise ValueError('Unresolved/duplicate claim')
                if data.get('evidence',[])!=[claims[cid] for cid in ids]: raise ValueError('Evidence projection mismatch')
            if d['kind']=='primary':
                edge_ids=[k for _,_,k in g.edges(keys=True)]
                if len(edge_ids)!=len(set(edge_ids)): raise ValueError('Duplicate primary edge ID')
                object_ids=list(g)+edge_ids+[nid for records in g.graph.get('catalogs',{}).values() for nid in records]
                if len(object_ids)!=len(set(object_ids)): raise ValueError('Ambiguous primary object identity')
                for diagram in g.graph.get('diagrams',[]):
                    if not set(diagram['element_ids'])<=set(g) or not set(diagram['flow_ids'])<=set(edge_ids): raise ValueError('Orphan diagram member')
            else:
                for primary in (d['source_graph'],d['target_graph']):
                    if primary not in self.names('primary'): raise ValueError('Missing primary graph')
                expected=set();nodes=set()
                for lid,link in g.graph['links'].items():
                    Draft202012Validator(d['link_schema']).validate(link)
                    if lid!=link['id']: raise ValueError('Link ID mismatch')
                    for side in ('source','target'):
                        primary=d[side+'_graph']
                        for ref in link[side+'_refs']:
                            if not ref.startswith(primary+':'): raise ValueError('Wrong trace namespace')
                            self.resolve(primary,ref);nodes.add(ref)
                    expected.update((a,b,lid) for a,b in trace_pairs(link))
                    for ref in link.get('model_refs',[]):
                        suffix=ref['id'] if ref['collection'] in ('nodes','edges') else ref['collection']+':'+ref['id']
                        self.resolve(ref['graph'],suffix)
                if expected!=set(g.edges(keys=True)) or nodes!=set(g): raise ValueError('Trace expansion differs from link records')
                for u,v,k,data in g.edges(keys=True,data=True):
                    link=g.graph['links'][k]
                    pair=next((p for p in link.get('correspondences',[]) if p['source']==u and p['target']==v),None)
                    if data['classification']!=link['classification'] or data['claim_ids']!=(pair['claim_ids'] if pair else link['claim_ids']): raise ValueError('Inconsistent trace edge')
        return True

    def save(self):
        self.validate();self.meta['node_link_format']=copy.deepcopy(LINK_OPTIONS);data=copy.copy(self.meta)
        for kind,section in (('primary','primary_graphs'),('traceability','traceability_graphs')):
            data[section]={n:nx.node_link_data(self.graphs[n],**LINK_OPTIONS) for n in self.names(kind)}
        enforce(serialized_report(data,LINK_OPTIONS))
        self.path.parent.mkdir(parents=True,exist_ok=True);tmp=self.path.with_suffix('.json.tmp')
        with tmp.open('w') as f:
            json.dump(data,f,ensure_ascii=False,indent=2,sort_keys=True);f.write('\n')
        os.replace(tmp,self.path)

    def record(self,operation,target,details):
        self.meta['audit'].append({'at':now(),'operation':operation,'target':target,'details':copy.deepcopy(details)})

    def edge(self,graph,edge_id):
        edge_id=qualified(graph,edge_id)
        if self.descriptor(graph)['kind']=='traceability': return self.graphs[graph].graph['links'][edge_id]
        return self.resolve(graph,edge_id)

    def verify(self):
        self.validate();result={'graphs':{},'orphan_check':'passed','evidence_resolution':'passed','unresolved_claims':0,'claims':len(self.meta['claims'])}
        audited={a['target'] for a in self.meta['audit']}
        for name,g in self.graphs.items():
            if self.descriptor(name)['kind']=='primary':
                ns=g.graph['baseline_nodes'];es=g.graph['baseline_edges'];actual_edges={k:d for _,_,k,d in g.edges(keys=True,data=True)}
                preserved=all(n in g and all(g.nodes[n].get(k)==v for k,v in d.items()) for n,d in ns.items() if n not in audited)
                preserved &= all(e in actual_edges and all(actual_edges[e].get(k)==v for k,v in d.items()) for e,d in es.items() if e not in audited)
                result['graphs'][name]={'kind':'primary','source':{'nodes':len(ns),'edges':len(es)},'actual':{'nodes':len(g),'edges':g.number_of_edges()},'matched':set(ns)==set(g) and set(es)==set(actual_edges),'source_content_preserved':preserved}
            else:
                links=g.graph['links'];baseline=g.graph['baseline_links']
                preserved=all(lid in links and all(links[lid].get(k)==v for k,v in link.items()) for lid,link in baseline.items() if lid not in audited)
                result['graphs'][name]={'kind':'traceability','nodes':len(g),'edges':g.number_of_edges(),'source_items':len(baseline),'represented_items':len(links),'matched':set(links)==set(baseline),'source_content_preserved':preserved}
        result['connectivity']=connectivity_report(self)
        result['inputs_unchanged']=all(digest(m['path'])==m['sha256'] for m in self.meta['source_manifest'].values())
        reload=GraphStore(self.path)
        result['round_trip']=self.meta==reload.meta and all(nx.node_link_data(g,**LINK_OPTIONS)==nx.node_link_data(reload.graphs[n],**LINK_OPTIONS) for n,g in self.graphs.items())
        result['passed']=all(d['matched'] and d['source_content_preserved'] for d in result['graphs'].values()) and result['inputs_unchanged'] and result['round_trip']
        return result
