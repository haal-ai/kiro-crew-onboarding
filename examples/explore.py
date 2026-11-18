"""Extend this read-only registry-driven example for additional analysis."""
import argparse
import json
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from onboarding.jobs import job_root
from onboarding.graphlib.store import GraphStore
from onboarding.graphlib.cypher import execute,ident
from onboarding.common import digest


def explore(data,job_id,graph=None):
    root,job=job_root(data,job_id);path=root/'graph/graph.json';store=GraphStore(path)
    name=graph or store.names('primary')[0]
    if store.descriptor(name)['kind']!='primary': raise ValueError('Choose a primary graph')
    table=ident('g_'+name)
    result=execute('MATCH (n:'+table+') RETURN n.id AS id, n.origin AS origin LIMIT 10',path,root/'graph/index/graph.kuzu')
    import networkx as nx
    return {'snapshot_sha256':digest(path.read_bytes()),'registry':store.meta['manifest'],'query':result,'weak_components':nx.number_weakly_connected_components(store.graphs[name]),'scope':job['boundary']}

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--data-dir',required=True,type=Path);p.add_argument('--job-id',required=True);p.add_argument('--graph');a=p.parse_args()
    print(json.dumps(explore(a.data_dir,a.job_id,a.graph),indent=2))
