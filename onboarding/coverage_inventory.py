"""Finite pinned coverage denominator, separate from semantic acceptance.

No pattern silently drops files. Citation overlap is reported separately from
reviewed dispositions. This module performs blocking git/file I/O; async callers
must offload it, like other capture/analysis operations.
"""
import hashlib
import json
import subprocess
from pathlib import Path
from .common import contained, read, digest
from .analysis_contract import contract


def _signature(value):
    return digest(json.dumps(value, sort_keys=True).encode())


def build(root, max_chars=12000):
    if not isinstance(max_chars, int) or max_chars < 256:
        raise ValueError('Coverage chunks need a positive bounded text budget')
    root = Path(root)
    capture = read(root / 'evidence/capture.json')
    job = read(root / 'control/job.json')
    graph_path = root / 'graph/candidate.json'
    claims = read(graph_path).get('claims', {}) if graph_path.exists() else {}
    tasks = read(root / 'control/extraction-tasks.json')
    units = []
    entries = []
    for record in capture['records']:
        path = contained(root, record['local_path'])
        raw = path.read_bytes()
        if digest(raw) != record['sha256']:
            raise ValueError('Captured document changed: ' + record['local_path'])
        owners = []
        for task in tasks:
            if not task['name'].startswith('intended_'):
                continue
            for source in task['inputs']:
                p = Path(source)
                if p.parent == root / 'evidence/shards' and p.is_file():
                    if any(x.get('sha256') == record['sha256'] for x in read(p)):
                        owners.append(task['name'])
        refs = sorted(cid for cid, c in claims.items() if any(s['source_id'] == record['source_id'] and s['uri'] == record['uri'] and s['version'] == record['version'] for s in c['sources']))
        entries.append(dict(kind='document', source_id=record['source_id'], version=record['version'], locator=record['uri'], path=record['local_path'], content_sha256=digest(raw), owners=owners, citation_claims=refs, raw=raw))
    for repository, baseline in sorted(capture['baselines'].items()):
        tree = contained(root, baseline['local_path'])
        result = subprocess.run(['git', '-C', str(tree), 'ls-tree', '-r', '-z', baseline['commit']], capture_output=True, check=True, timeout=60)
        owners = sorted(t['name'] for t in tasks if t['name'].startswith('repo_') and str(tree) in t['inputs'])
        for row in result.stdout.split(b'\0'):
            if not row:
                continue
            meta, filename = row.split(b'\t', 1)
            mode, kind, blob = meta.decode().split()
            filename = filename.decode('utf-8', errors='surrogateescape')
            entry = dict(kind='code', source_id=baseline['source_id'], version=baseline['commit'], locator=filename, path=str(Path(baseline['local_path']) / filename), repository=repository, git_mode=mode, blob=blob, owners=owners)
            if mode == '160000':
                entries.append(dict(entry, content_sha256=None, limitation='pinned-gitlink-not-materialized', raw=None, citation_claims=[]))
                continue
            path = tree / filename
            # Symlinks are data, never followed outside the captured tree.
            if mode == '120000':
                raw = subprocess.run(['git', '-C', str(tree), 'cat-file', 'blob', blob], capture_output=True, check=True, timeout=60).stdout
            else:
                raw = contained(tree, filename).read_bytes()
            algorithm = hashlib.sha1 if len(blob) == 40 else hashlib.sha256
            if algorithm(b'blob ' + str(len(raw)).encode() + b'\0' + raw).hexdigest() != blob:
                raise ValueError('Pinned file changed: ' + filename)
            refs = sorted(cid for cid, c in claims.items() if any(s['source_id'] == baseline['source_id'] and s['version'] == baseline['commit'] and s.get('path') == filename for s in c['sources']))
            entries.append(dict(entry, content_sha256=digest(raw), citation_claims=refs, raw=raw))
    for entry in entries:
        raw = entry.pop('raw')
        entry['id'] = _signature({k: entry[k] for k in ('source_id', 'version', 'locator', 'content_sha256')})
        text = None
        if raw is not None:
            try:
                text = raw.decode('utf-8') if b'\0' not in raw else None
            except UnicodeDecodeError:
                pass
            if text is None:
                entry['limitation'] = 'non-text-content-requires-explicit-disposition'
        chunks = [(0, 0)] if text is None or not text else [(start, min(start + max_chars, len(text))) for start in range(0, len(text), max_chars)]
        for start, end in chunks:
            unit = dict(entry_id=entry['id'], char_start=start, char_end=end,
                        line_start=text.count('\n', 0, start) + 1 if text is not None else None,
                        line_end=text.count('\n', 0, max(start, end - 1)) + 1 if text is not None else None,
                        chunk_sha256=digest(text[start:end].encode()) if text is not None else None)
            unit['id'] = _signature(unit)
            units.append(unit)
    identity = dict(contract_sha256=contract()['sha256'], boundary=job['boundary'], capture_sha256=digest((root / 'evidence/capture.json').read_bytes()), entries=[{k:v for k,v in e.items() if k != 'citation_claims'} for e in entries], units=units)
    return dict(identity, inventory_sha256=_signature(identity), citation_map={e['id']:e['citation_claims'] for e in entries}, counts=dict(documents=sum(e['kind']=='document' for e in entries), tracked_files=sum(e['kind']=='code' for e in entries), units=len(units), cited_entries=sum(bool(e['citation_claims']) for e in entries), limitations=sum(bool(e.get('limitation')) for e in entries)), semantic_complete=False)


def validate_dispositions(inventory, dispositions, claims, graph_refs=()):
    """Fail closed; no automatic credit for citations, metadata or self-report flags."""
    units = {u['id']:u for u in inventory['units']}
    entries = {e['id']:e for e in inventory['entries']}
    expected = set(units)
    seen = set()
    gaps = []; limitations = []
    for item in dispositions:
        uid = item['unit_id']
        if uid not in expected or uid in seen or item.get('inventory_sha256') != inventory['inventory_sha256']:
            raise ValueError('Stale, duplicated or unknown coverage disposition')
        if item.get('disposition') not in ('modeled', 'context', 'no-structural-content', 'owned-gap', 'captured-limitation') or not item.get('reason') or not item.get('evidence'):
            raise ValueError('Coverage disposition needs local evidence and reasoning')
        unit=units[uid];entry=entries[unit['entry_id']]
        evidence=item['evidence']
        if not isinstance(evidence,dict) or evidence.get('content_sha256') != entry['content_sha256'] or evidence.get('chunk_sha256') != unit['chunk_sha256']:
            raise ValueError('Coverage evidence must bind the exact pinned unit')
        if item['disposition'] == 'modeled' and (not item.get('claim_ids') or not set(item['claim_ids']) <= set(claims)):
            raise ValueError('Modeled coverage needs real primary claims')
        if item['disposition'] == 'modeled':
            if not item.get('graph_refs') or not set(item['graph_refs']) <= set(graph_refs):
                raise ValueError('Modeled coverage needs real graph objects')
            for cid in item['claim_ids']:
                if not any(s['source_id']==entry['source_id'] and s['version']==entry['version'] and (s.get('path')==entry['locator'] if entry['kind']=='code' else s['uri']==entry['locator']) for s in claims[cid]['sources']):
                    raise ValueError('Coverage claim belongs to another source unit')
        if item['disposition']=='captured-limitation':
            # Only genuinely unavailable pinned content qualifies. Available
            # binary/non-text content still requires examination or an open gap.
            if entry.get('limitation')!='pinned-gitlink-not-materialized' or entry.get('git_mode')!='160000' or evidence.get('git_blob')!=entry.get('blob') or not entry.get('blob'):
                raise ValueError('Captured limitation must identify an unavailable pinned gitlink')
            if not item.get('owner') or not item.get('next_evidence'):
                raise ValueError('Captured limitation needs accountable ownership and next evidence')
            limitations.append(item)
        if entry.get('limitation') and item['disposition'] not in ('owned-gap','captured-limitation'):
            raise ValueError('Unavailable source content remains an owned gap or explicit captured limitation')
        if item['disposition'] == 'owned-gap':
            if not item.get('owner') or not item.get('next_evidence'):
                raise ValueError('Coverage gap must be owned')
            gaps.append(item)
        seen.add(uid)
    return dict(passed=seen == expected and not gaps, total=len(expected), assessed=len(seen), pending=sorted(expected-seen), owned_gaps=gaps, captured_limitations=limitations, semantic_acceptance='independent review still required')


def signal_inventory(root, inventory, call_names):
    """Pinned lexical leads only; declarations and dead code need context audit."""
    import re
    names=sorted(set(call_names))
    if not 1<=len(names)<=32 or any(not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]*',n) for n in names):
        raise ValueError('Supply one to thirty-two literal API identifiers')
    pattern=re.compile(r'\b('+ '|'.join(re.escape(n) for n in names)+r')\s*\(')
    signals=[];unexamined=[]
    for entry in inventory['entries']:
        if entry['kind']!='code':continue
        if entry.get('limitation') or entry.get('git_mode')=='120000':
            unexamined.append(entry['id']);continue
        raw=contained(Path(root),entry['path']).read_bytes()
        if digest(raw)!=entry['content_sha256']:raise ValueError('Signal scan source changed')
        for number,line in enumerate(raw.decode().splitlines(),1):
            for match in pattern.finditer(line):
                signals.append(dict(entry_id=entry['id'],source_id=entry['source_id'],version=entry['version'],path=entry['locator'],line=number,symbol=match.group(1),excerpt=line,
                                    unit_ids=[u['id'] for u in inventory['units'] if u['entry_id']==entry['id'] and u['line_start']<=number<=u['line_end']],
                                    citation_claim_ids=inventory['citation_map'].get(entry['id'],[])))
    return dict(inventory_sha256=inventory['inventory_sha256'],call_names=names,signals=signals,unexamined_entries=unexamined,
                signal_files=len({s['entry_id'] for s in signals}),semantic_complete=False,
                interpretation='API spelling signals are not proven calls, missing flows, examined coverage or semantic acceptance. Citation overlap is evidence availability only.')
