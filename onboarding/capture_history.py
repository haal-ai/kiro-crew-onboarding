"""Retain byte-identical analyst inputs while triage remains a derived view."""
import json
from .common import read, write, digest, now
from .triage import classify


def preserve(root):
    path=root/'evidence/capture.json';raw=path.read_bytes();current=digest(raw)
    task_path=root/'control/extraction-tasks.json'
    tasks=read(task_path) if task_path.exists() else []
    expected={t['input_hashes'][str(path)] for t in tasks if str(path) in t.get('input_hashes',{})}
    if len(expected)>1: raise ValueError('Extraction tasks disagree on capture input identity')
    signature=next(iter(expected),current);original=raw;recovered=False
    archive=root/'control/capture-inputs'/(signature+'.json')
    if archive.exists():
        original=archive.read_bytes()
    elif signature!=current:
        # Compatibility with earlier app versions that embedded updated triage.
        # Recovery is allowed only when the exact recorded task hash matches.
        value=json.loads(raw);value['triage']=[classify(r,root) for r in value['records']]
        original=(json.dumps(value,indent=2,ensure_ascii=False)+'\n').encode()
        recovered=True
    if digest(original)!=signature: raise ValueError('Original capture input cannot be reproduced at its recorded hash')
    archive.parent.mkdir(parents=True,exist_ok=True)
    if not archive.exists():
        with archive.open('xb') as output: output.write(original)
        archive.chmod(0o444)
    receipt={'recorded_at':now(),'analyst_input_sha256':signature,'current_manifest_sha256':current,
             'archive':str(archive.relative_to(root)),'byte_hash_verified':True,
             'compatibility_recovery':recovered,'current_capture_modified':False,
             'triage_view':'evidence/space-index.json'}
    receipt_path=root/'control/capture-history.json'
    history=read(receipt_path) if receipt_path.exists() else []
    if not any(x['analyst_input_sha256']==signature and x['current_manifest_sha256']==current for x in history):
        write(receipt_path,history+[receipt])
    return receipt
