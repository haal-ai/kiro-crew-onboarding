"""Captured owner labels prove registration metadata, never implementation."""
import json
from pathlib import Path
from .common import read,digest

PREFIX='capture://source-register/'


def matches(source):
    return isinstance(source.get('uri'),str) and source['uri'].startswith(PREFIX)


def citation(root,capture,source_id):
    rows=[r for r in capture['source_register'] if r['id']==source_id]
    if len(rows)!=1 or not rows[0].get('owner') or not capture.get('captured_at'):raise ValueError('Captured source owner registration is unavailable')
    return dict(source_id=source_id,uri=PREFIX+source_id,version=digest((Path(root)/'evidence/capture.json').read_bytes()),locator='source_register[id='+source_id+'].owner',retrieved_at=capture['captured_at'],excerpt='"owner": '+json.dumps(rows[0]['owner'],ensure_ascii=False))


def verify(root,source,capture=None):
    root=Path(root);capture=capture or read(root/'evidence/capture.json')
    expected=citation(root,capture,source['source_id'])
    if set(source)!=set(expected) or any(source.get(k)!=v for k,v in expected.items()):
        raise ValueError('Source registration citation differs from captured ownership metadata')
    return dict(source_id=source['source_id'],evidence_kind='captured-source-owner-registration',capture_sha256=expected['version'],scope='Literal registered owner label only; not verified accountability, implementation, source examination or scope completion',verified=True)
