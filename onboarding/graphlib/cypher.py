"""Derived, rebuildable Kuzu query index. NetworkX JSON remains authoritative."""
import fcntl
import json
import os
import re
import tempfile
from pathlib import Path
import kuzu
from .store import GraphStore, DEFAULT_STORE, ROOT, digest, now

DEFAULT_INDEX=ROOT/'index/graph.kuzu'
CONFIG={'buffer_pool_size':256*1024*1024,'max_num_threads':2,'max_db_size':2*1024*1024*1024}


def ident(name):
    if not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_-]*',name): raise ValueError('Invalid table identifier')
    return '`'+name+'`'


def run(connection,query,parameters=None):
    result=connection.execute(query,parameters or {})
    result.close()


def properties(record):
    return json.dumps({k:v for k,v in record.items() if k!='evidence'},ensure_ascii=False,sort_keys=True)


def primary_objects(store,name):
    g=store.graphs[name]
    for _,data in g.nodes(data=True): yield 'node',data
    for _,_,_,data in g.edges(keys=True,data=True): yield 'edge',data
    for collection,records in g.graph.get('catalogs',{}).items():
        for data in records.values(): yield 'catalog:'+collection,data


def export_index(store_path=DEFAULT_STORE,index_path=DEFAULT_INDEX):
    """Export a consistent source snapshot to an atomically replaced embedded index."""
    store_path=Path(store_path).resolve();index_path=Path(index_path).resolve()
    if index_path==store_path: raise ValueError('Index must not overwrite the authoritative store')
    index_path.parent.mkdir(parents=True,exist_ok=True)
    with store_path.with_suffix('.lock').open('a') as source_lock:
        fcntl.flock(source_lock,fcntl.LOCK_SH)
        signature=digest(store_path);store=GraphStore(store_path)
        report={'derived':True,'source_store':str(store_path),'source_sha256':signature,'index':str(index_path),'kuzu_version':kuzu.__version__,
                'built_at':now(),'primary_tables':{},'flow_tables':{},'traceability_tables':{},'evidence_claims':len(store.meta['claims'])}
        with tempfile.TemporaryDirectory(dir=index_path.parent,prefix='.kuzu-build-') as work:
            candidate=Path(work)/'candidate.kuzu'
            db=kuzu.Database(candidate,**CONFIG);conn=kuzu.Connection(db)
            try:
                run(conn,'CREATE NODE TABLE IndexMeta(key STRING, value STRING, PRIMARY KEY(key))')
                run(conn,'CREATE NODE TABLE Evidence(id STRING, statement STRING, status STRING, sources_json STRING, PRIMARY KEY(id))')
                run(conn,'BEGIN TRANSACTION')
                for claim in store.meta['claims'].values():
                    run(conn,'CREATE (:Evidence {id:$id, statement:$statement, status:$status, sources_json:$sources})',{'id':claim['id'],'statement':claim['statement'],'status':claim['status'],'sources':json.dumps(claim['sources'],ensure_ascii=False)})
                run(conn,'COMMIT')
                for name in store.names('primary'):
                    table='g_'+name;flow_table='f_'+name
                    run(conn,f'CREATE NODE TABLE {ident(table)}(id STRING, graph_name STRING, origin STRING, kind STRING, label STRING, status STRING, claim_ids STRING[], evidence_refs STRING[], properties_json STRING, PRIMARY KEY(id))')
                    run(conn,f'CREATE REL TABLE {ident(flow_table)}(FROM {ident(table)} TO {ident(table)}, id STRING, label STRING, status STRING, claim_ids STRING[], evidence_refs STRING[])')
                    counts={'table':table,'nodes':0,'edge_objects':0,'catalog_objects':0}
                    run(conn,'BEGIN TRANSACTION')
                    for origin,data in primary_objects(store,name):
                        dd=data.get('data_dictionary',{});kind=data.get('kind','flow' if origin=='edge' else origin.split(':')[-1])
                        params={'id':data['id'],'graph':name,'origin':origin,'kind':kind,'label':data.get('label',data.get('name',dd.get('label',dd.get('name',data['id'])))),
                                'status':data.get('status','unknown'),'claims':data.get('claim_ids',[]),'properties':properties(data)}
                        run(conn,f'CREATE (:{ident(table)} {{id:$id, graph_name:$graph, origin:$origin, kind:$kind, label:$label, status:$status, claim_ids:$claims, evidence_refs:$claims, properties_json:$properties}})',params)
                        counts['nodes' if origin=='node' else 'edge_objects' if origin=='edge' else 'catalog_objects']+=1
                    for u,v,k,data in store.graphs[name].edges(keys=True,data=True):
                        dd=data.get('data_dictionary',{})
                        run(conn,f'MATCH (a:{ident(table)}),(b:{ident(table)}) WHERE a.id=$source AND b.id=$target CREATE (a)-[:{ident(flow_table)} {{id:$id,label:$label,status:$status,claim_ids:$claims,evidence_refs:$claims}}]->(b)',
                            {'source':u,'target':v,'id':k,'label':data.get('label',dd.get('label',dd.get('name',k))),'status':data.get('status','unknown'),'claims':data.get('claim_ids',[])})
                    run(conn,'COMMIT')
                    report['primary_tables'][name]=counts;report['flow_tables'][name]={'table':flow_table,'edges':store.graphs[name].number_of_edges()}
                for name in store.names('traceability'):
                    d=store.descriptor(name);table='r_'+name;source='g_'+d['source_graph'];target='g_'+d['target_graph']
                    run(conn,f'CREATE REL TABLE {ident(table)}(FROM {ident(source)} TO {ident(target)}, link_id STRING, classification STRING, label STRING, claim_ids STRING[], evidence_refs STRING[], discrepancy_ids STRING[], properties_json STRING)')
                    run(conn,'BEGIN TRANSACTION')
                    for u,v,k,data in store.graphs[name].edges(keys=True,data=True):
                        link=store.graphs[name].graph['links'][k]
                        run(conn,f'MATCH (a:{ident(source)}),(b:{ident(target)}) WHERE a.id=$source AND b.id=$target CREATE (a)-[:{ident(table)} {{link_id:$id,classification:$classification,label:$label,claim_ids:$claims,evidence_refs:$claims,discrepancy_ids:$discrepancies,properties_json:$properties}}]->(b)',
                            {'source':u,'target':v,'id':k,'classification':link['classification'],'label':link['label'],'claims':data['claim_ids'],'discrepancies':link.get('discrepancy_ids',[]),'properties':properties(link)})
                    run(conn,'COMMIT')
                    report['traceability_tables'][name]={'table':table,'edges':store.graphs[name].number_of_edges(),'link_records':len(store.graphs[name].graph['links'])}
                checks={}
                expected={item['table']:item['nodes']+item['edge_objects']+item['catalog_objects'] for item in report['primary_tables'].values()}
                for item in list(report['flow_tables'].values())+list(report['traceability_tables'].values()): expected[item['table']]=item['edges']
                expected['Evidence']=len(store.meta['claims'])
                for table,total in expected.items():
                    pattern=f'(n:{ident(table)})' if table.startswith('g_') or table=='Evidence' else f'()-[r:{ident(table)}]->()'
                    result=conn.execute('MATCH '+pattern+' RETURN count(*)')
                    actual=result.get_next()[0];result.close()
                    checks[table]={'expected':total,'actual':actual,'matched':actual==total}
                    if actual!=total: raise RuntimeError('Derived index count mismatch: '+table)
                report['verification']={'passed':True,'tables':checks}
                for key,value in (('source_sha256',signature),('source_store',str(store_path)),('export_report',json.dumps(report))):
                    run(conn,'CREATE (:IndexMeta {key:$key,value:$value})',{'key':key,'value':value})
                run(conn,'CHECKPOINT')
            finally:
                conn.close();db.close()
            if digest(store_path)!=signature: raise RuntimeError('Store changed during export; derived index not published')
            os.replace(candidate,index_path)
        return report


def execute(query,store_path=DEFAULT_STORE,index_path=DEFAULT_INDEX,max_rows=10000):
    """Agent-facing Cypher, with engine-enforced read-only access and freshness check."""
    store_path=Path(store_path).resolve();index_path=Path(index_path).resolve()
    if not index_path.is_file(): raise FileNotFoundError('Build the derived Kuzu index first')
    db=kuzu.Database(index_path,read_only=True,**CONFIG);conn=kuzu.Connection(db)
    try:
        conn.set_query_timeout(10000)
        meta=conn.execute("MATCH (m:IndexMeta) WHERE m.key='source_sha256' RETURN m.value")
        signature=meta.get_next()[0];meta.close()
        if signature!=digest(store_path): raise RuntimeError('Kuzu index is stale; rebuild it from the NetworkX JSON store')
        result=conn.execute(query)
        if isinstance(result,list):
            for item in result: item.close()
            raise ValueError('Submit one Cypher query at a time')
        try:
            columns=result.get_column_names();rows=[]
            while result.has_next() and len(rows)<max_rows: rows.append(dict(zip(columns,result.get_next())))
            truncated=result.has_next()
        finally: result.close()
        return {'columns':columns,'rows':rows,'row_count':len(rows),'truncated':truncated,'source_sha256':signature}
    finally:
        conn.close();db.close()
