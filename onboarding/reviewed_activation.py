"""Select independently reviewed overlays without rewriting native proposals."""
import re
from pathlib import Path
from . import jobs
from .common import read, write, digest, contained
from .reviewed_assembly import stage, _native


def _receipt(root, stage_id):
    if not isinstance(stage_id, str) or not re.fullmatch(r'[0-9a-f]{64}', stage_id):
        raise ValueError('Invalid reviewed stage identity')
    path=contained(root, root/'outputs/reviewed-assemblies'/stage_id/'receipt.json')
    value=read(path)
    if value.get('contract')!='reviewed-primary-assembly-v1' or value.get('stage_id')!=stage_id:
        raise ValueError('Reviewed assembly receipt identity changed')
    return path, value


def activate(data, job_id, stage_id):
    root,job=jobs.job_root(data,job_id)
    if job['status'] not in ('blocked','interrupted') or (root/'graph/snapshot.json').exists():
        raise ValueError('Activation needs a stopped unaccepted job')
    queue=read(root/'control/convergence-queue.json')
    if any(t['name'] not in queue['collected'] for t in queue['tasks']):
        raise ValueError('Activation waits for the retained bounded queue')
    path,receipt=_receipt(root,stage_id)
    existing=root/'control/reviewed-primary-active.json'
    if existing.exists() and read(existing).get('stage_id')==stage_id:
        overlays(root)
        return dict(read(existing),applied=True,original_proposals_replaced=False)
    # Rebuild from authenticated authors, independent exact-delta reviews,
    # original preimages and freshly checked pinned citations, never trust a
    # client-supplied receipt or a prior pass flag alone.
    rebuilt=stage(data,job_id,receipt.get('requested_claim_ids',receipt['claim_ids']),bool(receipt['flow_tasks']))
    if rebuilt['stage_id']!=stage_id:
        raise ValueError('Reviewed assembly is stale')
    activation=dict(contract='reviewed-primary-activation-v1',stage_id=stage_id,
                    receipt_sha256=digest(path.read_bytes()),accepted=False,
                    original_scope_complete=False)
    previous=root/'control/reviewed-primary-active.json'
    if previous.exists():
        old=read(previous)
        if old!=activation:
            archive=root/'control/reviewed-primary-history'/(digest(previous.read_bytes())+'.json')
            if not archive.exists():write(archive,old)
    write(previous,activation)
    return dict(activation,applied=True,original_proposals_replaced=False)


def overlays(root):
    """Revalidate immutable selection on every primary build; scope gates remain."""
    root=Path(root);active=root/'control/reviewed-primary-active.json'
    if not active.exists():return {}
    value=read(active)
    if value.get('contract')!='reviewed-primary-activation-v1':
        raise ValueError('Unknown reviewed activation contract')
    path,receipt=_receipt(root,value['stage_id'])
    if digest(path.read_bytes())!=value['receipt_sha256']:
        raise ValueError('Active reviewed receipt changed')
    if digest((root/'evidence/capture.json').read_bytes())!=receipt['capture_sha256']:
        raise ValueError('Active reviewed capture changed')
    queue={t['name']:t for t in read(root/'control/convergence-queue.json')['tasks']}
    for proof in receipt['native_proofs']:
        if _native(root,queue[proof['task']])!=proof:
            raise ValueError('Active reviewed native proof changed')
    originals={t['name']:t for t in read(root/'control/extraction-tasks.json')}
    result={}
    for name,parent in receipt['parents'].items():
        if name not in originals or originals[name]['output']!=parent['original_output']:
            raise ValueError('Active reviewed parent identity changed')
        original=contained(root,Path(parent['original_output']))
        staged=contained(root,path.parent/(name+'.json'))
        if digest(original.read_bytes())!=parent['original_sha256']:
            raise ValueError('Active reviewed original proposal changed')
        if digest(staged.read_bytes())!=parent['output_sha256']:
            raise ValueError('Active reviewed projection changed')
        result[name]=read(staged)
    return result


def resume_check(data,job_id):
    """A reviewed stopped candidate requires a real new activation, not a retry."""
    root,_=jobs.job_root(data,job_id);overlays(root)
    active=read(root/'control/reviewed-primary-active.json');_,receipt=_receipt(root,active['stage_id'])
    candidate=root/'graph/candidate.json';report=root/'outputs/semantic-review.json'
    if candidate.exists() and report.exists():
        value=read(report);signature=digest(candidate.read_bytes())
        if value['snapshot_sha256']==signature and signature!=receipt['snapshot_sha256']:
            raise ValueError('This activated candidate already has an independent review; stage supported targeted corrections or scope closure before continuing. Unchanged regeneration is blocked.')
    return dict(allowed=True,stage_id=active['stage_id'],repair_budget_reset=False)
