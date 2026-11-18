"""Audit actual MCP transport calls, independently of an analyst's reply."""
import json
import uuid
from . import jobs
from .common import write, now, digest


def record(data,arguments,name,result=None,error=None):
    root,_=jobs.job_root(data,arguments['job_id'])
    graph=root/'graph/graph.json'
    if arguments.get('publication')=='provisional':
        from .provisional import resolve
        graph=resolve(root,'provisional')[0]
    error_snapshot=digest(graph.read_bytes()) if error is not None and graph.is_file() else None
    receipt={'at':now(),'transport':'installed-app-mcp-stdio','tool':name,
             'arguments':arguments,'publication_state':arguments.get('publication','accepted'),'ok':error is None,
             'result_sha256':digest(json.dumps(result,sort_keys=True,default=str).encode()) if error is None else None,
             'snapshot_sha256':result.get('snapshot_sha256',result.get('source_sha256')) if isinstance(result,dict) else error_snapshot,
             'error':str(error)[:500] if error else None}
    write(root/'receipts/mcp'/(uuid.uuid4().hex+'.json'),receipt)
    return receipt
