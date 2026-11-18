"""An explicit, immutable reviewed subset. Never promotes a candidate to acceptance."""
import copy
import json
from pathlib import Path
import networkx as nx
from .common import read, write, digest, contained, now
from .graphlib.store import GraphStore
from .graphlib.connectivity import connectivity_report
from .evidence import verify_claims, verify_source
from .decision_ledger import refresh, identity


def select_claims(store,decisions):
    return {cid for cid,c in store.meta['claims'].items() if (decisions.get(('claim',cid),{}).get('state')=='supported'
        or (decisions.get(('claim',cid),{}).get('state')=='owned-unknown' and c.get('status')=='unknown'))}


def project(store,decisions,path):
    result=copy.deepcopy(store);result.path=Path(path);selected=select_claims(store,decisions)
    result.meta['claims']={cid:c for cid,c in result.meta['claims'].items() if cid in selected}
    def supports(d):
        if not d.get('claim_ids') or not set(d['claim_ids'])<=selected:return False
        # Claim support does not certify the shape of an extraction's topology.
        # Keep its facts queryable but omit graph objects from unresolved scopes.
        import re
        match=re.match(r'^(?:(?:intended|implemented):)?((?:intended|repo)_\d+)(?:::|:)',d.get('id',''))
        return not match or decisions.get(('extraction',match.group(1)),{}).get('state')=='supported'
    for name in result.names('primary'):
        g=result.graphs[name];g.remove_nodes_from([n for n,d in list(g.nodes(data=True)) if not supports(d)])
        while True:
            removed=[n for n,d in g.nodes(data=True) if d.get('parent_process') and d['parent_process'] not in g]
            if not removed:break
            g.remove_nodes_from(removed)
        g.remove_edges_from([(u,v,k) for u,v,k,d in list(g.edges(keys=True,data=True)) if not supports(d)])
        g.graph['catalogs']={key:{i:d for i,d in rows.items() if supports(d)} for key,rows in g.graph.get('catalogs',{}).items()}
        edges={k for u,v,k in g.edges(keys=True)}
        for d in g.graph.get('diagrams',[]):
            d['element_ids']=[n for n in d['element_ids'] if n in g];d['flow_ids']=[k for k in d['flow_ids'] if k in edges]
        g.graph.pop('source_document',None);g.graph.pop('source_document_sha256',None)
        g.graph['baseline_nodes']={n:copy.deepcopy(d) for n,d in g.nodes(data=True)}
        g.graph['baseline_edges']={k:copy.deepcopy(d) for u,v,k,d in g.edges(keys=True,data=True)}
        result.descriptor(name)['orphan_allowlist']={n:'Provisional selection: incident exchanges were excluded as unreviewed or disputed. This reviewed object does not establish complete topology.' for n in nx.isolates(g)}
    def resolves(link,descriptor):
        try:
            for side in ('source','target'):
                for ref in link[side+'_refs']:result.resolve(descriptor[side+'_graph'],ref)
            for ref in link.get('model_refs',[]):
                suffix=ref['id'] if ref['collection'] in ('nodes','edges') else ref['collection']+':'+ref['id']
                result.resolve(ref['graph'],suffix)
            return True
        except (KeyError,ValueError):return False
    for name in result.names('traceability'):
        g=result.graphs[name];d=result.descriptor(name)
        g.graph['links']={lid:link for lid,link in g.graph['links'].items() if decisions.get(('comparison',lid),{}).get('state') in ('supported','owned-unknown') and supports(link) and resolves(link,d)}
        g.graph['baseline_links']=copy.deepcopy(g.graph['links']);g.graph.pop('source_document',None);g.graph.pop('source_document_sha256',None)
        result.rebuild_trace(name)
        d['orphan_allowlist']={n:'Reviewed one-sided provisional comparison; counterpart is unresolved within its declared scope.' for n in nx.isolates(g)}
    result.meta['source_manifest']={'provisional_source':{'sha256':digest(store.path.read_bytes())}}
    result.meta['publication']={'state':'provisional','accepted':False,'source_snapshot_sha256':digest(store.path.read_bytes()),'coverage_complete':False,'policy':'Only reviewed supported or explicitly owned-unknown claims. Disputed and unreviewed claims and their dependent exchanges are excluded.'}
    result.refresh_evidence()
    from .views import statements
    authority_exclusions=[]
    for name in result.names('traceability'):
        g=result.graphs[name]
        for lid,link in list(g.graph['links'].items()):
            try:statements(result,name,link)
            except ValueError as exc:
                authority_exclusions.append(dict(kind='comparison',id=lid,state='authority-invalid',reasons=[str(exc)]));del g.graph['links'][lid]
        g.graph['baseline_links']=copy.deepcopy(g.graph['links']);result.rebuild_trace(name)
        result.descriptor(name)['orphan_allowlist']={n:'Reviewed one-sided provisional comparison; counterpart remains unknown.' for n in nx.isolates(g)}
    result.meta['publication']['authority_exclusions']=authority_exclusions
    result.refresh_evidence();result.validate()
    return result


def catalogue(root,decisions,capture):
    original=read(root/'outputs/practices.json');accepted=[];excluded=[]
    for entry in original['established']:
        state=decisions.get(('practice',entry['id']),{}).get('state','unreviewed')
        keys={(s['repository'],s['commit'],s['path'],s['line_start'],s['line_end']) for s in entry['sources']}
        for s in entry['sources']+[entry['canonical_example']]:verify_source(s,root,capture['records'],capture['baselines'])
        from .practices import establishment
        if not establishment(entry,root,capture['baselines']):raise ValueError('Established practice lacks verified recurrence or adopted-review evidence')
        if state=='supported':accepted.append(entry)
        else:excluded.append(dict(id=entry['id'],state=state,rule=entry['rule']))
    return dict(schema_version=1,publication_state='provisional',established=accepted,weak_observations=original.get('weak_observations',[]),excluded=excluded,baselines=original['baselines'],reviewer_contract=original['reviewer_contract'])


def publish(data,job_id):
    from . import jobs
    root,job=jobs.job_root(data,job_id);root=Path(root);source=root/'graph/candidate.json';signature=digest(source.read_bytes())
    # Both serialized endpoints and full structural/evidence projection validation must pass.
    store=GraphStore(source);capture=read(root/'evidence/capture.json')
    verification=verify_claims(store.meta['claims'],root,capture['records'],capture['baselines'])
    if not verification['passed']:raise ValueError('Provisional publication refuses invalid source citations: '+str(verification['errors'][:3]))
    decisions,ledger=refresh(root,store)
    if not select_claims(store,decisions):raise ValueError('No independently reviewed claims available for provisional publication')
    catalog=catalogue(root,decisions,capture)
    guide_path=root/'outputs/newcomer-guide.json'
    guide_hash=digest(guide_path.read_bytes()) if guide_path.exists() else None
    frozen=dict(policy_version='reviewed-subset-v6-review-decisions',newcomer_guide_sha256=guide_hash,source_snapshot_sha256=signature,capture_sha256=digest((root/'evidence/capture.json').read_bytes()),scope=job['boundary'],decision_context_sha256=ledger['context_sha256'],ledger_sha256=ledger['ledger_sha256'],practices_sha256=digest((root/'outputs/practices.json').read_bytes()))
    release=identity(frozen);directory=root/'outputs/provisional'/release;directory.mkdir(parents=True,exist_ok=True)
    existing=directory/'publication.json'
    if existing.exists():
        receipt=read(existing)
        if receipt['graph_sha256']!=digest((directory/'graph.json').read_bytes()):raise ValueError('Immutable provisional release changed')
        for relative,signature in receipt.get('artifact_sha256',{}).items():
            if digest(contained(directory,relative).read_bytes())!=signature:raise ValueError('Immutable provisional artifact changed')
        write(root/'outputs/provisional-current.json',receipt);return receipt
    graph=project(store,decisions,directory/'graph.json');graph.save();write(directory/'practices.json',catalog)
    from .analysis_contract import contract
    write(directory/'review-contract.json',contract())
    issues=[]
    for cid in store.meta['claims']:
        state=decisions.get(('claim',cid),{}).get('state','unreviewed')
        if cid not in graph.meta['claims']:issues.append(dict(kind='claim',id=cid,state=state,reasons=[o['reason'] for o in decisions.get(('claim',cid),{}).get('observations',[])]))
    for key,item in decisions.items():
        if key[0] in ('extraction','comparison','practice') and item['state'] not in ('supported','owned-unknown'):
            issues.append(dict(kind=key[0],id=key[1],state=item['state'],reasons=[o['reason'] for o in item['observations']]))
    issues+=graph.meta['publication'].get('authority_exclusions',[])
    scope_findings=read(root/'outputs/semantic-review.json').get('defects',[]) if (root/'outputs/semantic-review.json').exists() else []
    write(directory/'issues.json',dict(publication_state='provisional',coverage_complete=False,items=issues,recorded_review_findings=scope_findings,captured_gaps=job.get('gaps',[]),scope_note='Retained findings refer to their original reviewed revision; current decisions are recorded separately. Source capture is not proof of analysis completeness.'))
    from .graphlib.cypher import export_index
    export_index(directory/'graph.json',directory/'index/graph.kuzu')
    scopes=[item for (kind,_),item in decisions.items() if kind=='extraction']
    receipt=dict(frozen,release_id=release,created_at=now(),publication_state='provisional',accepted=False,coverage_complete=False,graph_sha256=digest((directory/'graph.json').read_bytes()),directory=str(directory.relative_to(root)),claims_included=len(graph.meta['claims']),claims_total=len(store.meta['claims']),claims_excluded=len(store.meta['claims'])-len(graph.meta['claims']),practices_included=len(catalog['established']),practices_excluded=len(catalog['excluded']),issues=len(issues),scope_total=len(scopes),scope_unresolved=sum(item['state']!='supported' for item in scopes),disagreements=sum(i['state']=='disputed' for i in decisions.values()),observations=ledger['observations'],validation=connectivity_report(graph),report_path=str((directory/'report.html').relative_to(root)))
    if digest(source.read_bytes())!=signature:raise ValueError('Candidate changed during publication; retry against the new revision')
    from .provisional_report import render
    render(root,job,directory,graph,receipt,catalog,read(directory/'issues.json'))
    if (digest(guide_path.read_bytes()) if guide_path.exists() else None)!=guide_hash:raise ValueError('Newcomer guide changed during publication; retry')
    if digest(source.read_bytes())!=signature:raise ValueError('Candidate changed during report generation; release not selected')
    receipt['artifact_sha256']={name:digest((directory/name).read_bytes()) for name in ('report.html','practices.json','practices.md','questions.json','issues.json','views.json','review-contract.json')}
    if (directory/'newcomer-guide.json').exists():receipt['artifact_sha256']['newcomer-guide.json']=digest((directory/'newcomer-guide.json').read_bytes())
    write(directory/'publication.json',receipt)
    # A small atomic pointer selects the immutable release. Accepted graph files are untouched.
    write(root/'outputs/provisional-current.json',receipt)
    return receipt


def resolve(root,publication='accepted'):
    root=Path(root)
    if publication=='accepted':return root/'graph/graph.json',root/'graph/index/graph.kuzu',root/'outputs/practices.json',{'publication_state':'accepted'}
    if publication!='provisional':raise ValueError('Choose accepted or provisional publication explicitly')
    receipt=read(root/'outputs/provisional-current.json');directory=contained(root,receipt['directory']);graph=directory/'graph.json'
    if receipt.get('accepted') is not False or receipt.get('publication_state')!='provisional' or digest(graph.read_bytes())!=receipt['graph_sha256']:raise ValueError('Provisional release identity changed')
    for relative,signature in receipt.get('artifact_sha256',{}).items():
        if digest(contained(directory,relative).read_bytes())!=signature:raise ValueError('Provisional artifact identity changed')
    return graph,directory/'index/graph.kuzu',directory/'practices.json',receipt
