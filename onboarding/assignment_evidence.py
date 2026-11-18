"""Native assignment inventories prove bounded source scope, never source facts."""
from pathlib import Path
from .common import read, digest, contained


def matches(root, source):
    uri=source.get('uri','')
    return isinstance(uri,str) and Path(uri).is_absolute() and Path(uri).parent==Path(root)/'evidence/shards'


def verify(root, source, records):
    root=Path(root);path=contained(root,Path(source['uri']))
    if path.parent!=contained(root,'evidence/shards') or not path.is_file():
        raise ValueError('Assignment citation escapes the native shard inventory')
    signature=digest(path.read_bytes())
    if source['version']!=signature:raise ValueError('Assignment inventory hash changed')
    tasks=[t for t in read(root/'control/extraction-tasks.json')
           if t['name'].startswith('intended_') and str(path) in t['inputs']
           and t.get('input_hashes',{}).get(str(path))==signature]
    if len(tasks)!=1:raise ValueError('Assignment inventory lacks one exact native input binding')
    from .review import attest_review_transport
    transport=attest_review_transport(root,tasks[0],allow_archived_inputs=True)
    rows=read(path)
    if not isinstance(rows,list) or not rows:raise ValueError('Assignment inventory must enumerate captured documents')
    seen=set()
    keys=('source_id','source_type','uri','version','sha256','local_path','owner')
    for row in rows:
        if not isinstance(row,dict) or row.get('source_id')!=source['source_id'] or row.get('source_type')=='git':
            raise ValueError('Assignment inventory contains another source or repository content')
        found=[r for r in records if r.get('sha256')==row.get('sha256') and r.get('source_id')==source['source_id']]
        identity=(row.get('uri'),row.get('version'),row.get('sha256'))
        if len(found)!=1 or identity in seen or any(row.get(k)!=found[0].get(k) for k in keys):
            raise ValueError('Assignment inventory differs from the captured document identities')
        if digest(contained(root,row['local_path']).read_bytes())!=row['sha256']:
            raise ValueError('Assignment inventory captured document changed')
        seen.add(identity)
    if source.get('excerpt') and source['excerpt'] not in path.read_text():
        raise ValueError('Assignment inventory excerpt mismatch')
    return dict(source_id=source['source_id'],evidence_kind='native-assignment-inventory',
                inventory_sha256=signature,documents=len(rows),assignment=tasks[0]['name'],
                native_transport=transport,scope='Assigned document inventory only; not upstream body, implementation or completion proof',verified=True)
