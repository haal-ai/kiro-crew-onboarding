"""Convergence diagnostics never alter reviewer verdicts or acceptance gates."""
from collections import Counter
from pathlib import Path
from .common import read, digest
from .analysis_contract import contract


def diagnose(root):
    root = Path(root)
    graph = read(root / 'graph/candidate.json')
    report = read(root / 'outputs/semantic-review.json')
    if report['snapshot_sha256'] != digest((root / 'graph/candidate.json').read_bytes()):
        raise ValueError('Diagnosis requires the reviewed immutable candidate')
    claims = graph['claims']
    links = {link['id']:link for g in graph.get('traceability_graphs', {}).values() for link in g.get('graph', {}).get('links', {}).values()}
    owners = {}
    path = root / 'control/extraction-tasks.json'
    for task in read(path) if path.exists() else []:
        proposal = Path(task['output'])
        if proposal.is_file():
            for claim in read(proposal).get('claims', []):
                owners.setdefault(claim['id'], []).append(task['name'])
    grouped = {}
    findings = []
    for item in report['defects']:
        key = item['kind'] + ':' + item['id']
        related = [item['id']] if item['kind'] == 'claim' else links.get(item['id'], {}).get('claim_ids', [])
        dependencies = sorted(set(related) & set(claims))
        scopes = sorted({owner for cid in dependencies for owner in owners.get(cid, [])})
        if item['kind'] == 'extraction':
            scopes = [item['id']]
        reason = item['reason'].lower()
        signals = []
        for label, words in [
            ('schema-only-demand-present', ('uncertainty:true field', 'uncertainty:true property', 'explicit uncertainty field', 'explicit uncertainty:true', 'actual uncertainty:true')),
            ('local-citation-obligation', ('without citing', 'does not cite', 'do not cite', 'uncited', 'own citation', 'own excerpt', 'sources:[]', 'citation-free')),
            ('condition-or-authority-obligation', ('restriction', 'condition', 'warning', 'authority', 'omits', 'loses')),
            ('scope-or-flow-obligation', ('unrepresented', 'no ignore notification', 'available in-scope', 'available local boundary', 'original repository extraction', 'unexamined', 'available-source gap')),
            ('unknown-or-context-obligation', ('unresolved', 'broader-team', 'dependency_context')),
        ]:
            if any(word in reason for word in words):
                signals.append(label)
        # Signals are search aids only. Mixed findings are never auto-dismissed.
        row = dict(key=key, kind=item['kind'], id=item['id'], claim_dependencies=dependencies, extraction_owners=scopes, signals=signals, adjudication='pending-independent-source-check', original=item)
        findings.append(row)
        for dependency in dependencies:
            grouped.setdefault(dependency, []).append(key)
    old_reviews = []
    history = root / 'control/input-history'
    for path in history.iterdir() if history.exists() else []:
        try:
            value = read(path)
        except (ValueError, UnicodeDecodeError):
            continue
        if isinstance(value, dict) and {'snapshot_sha256', 'reviews', 'defects'} <= value.keys():
            snapshot = history / value['snapshot_sha256']
            if snapshot.exists() and digest(snapshot.read_bytes()) == value['snapshot_sha256']:
                old_reviews.append((value, read(snapshot)))
    transitions = []
    current = {(x['kind'], x['id']):x for x in report['reviews']}
    for previous, snapshot in old_reviews:
        for item in previous['reviews']:
            key = item['kind'], item['id']
            if key not in current or current[key]['verdict'] == item['verdict']:
                continue
            unchanged = item['kind'] == 'claim' and snapshot.get('claims', {}).get(item['id']) == claims.get(item['id'])
            transitions.append(dict(kind=item['kind'], id=item['id'], previous_snapshot=previous['snapshot_sha256'], before=item['verdict'], after=current[key]['verdict'], claim_unchanged=unchanged))
    return dict(snapshot_sha256=report['snapshot_sha256'], review_sha256=digest((root / 'outputs/semantic-review.json').read_bytes()), analysis_contract=contract(), counts=dict(review_items=len(report['reviews']), findings=len(findings), kinds=dict(Counter(x['kind'] for x in findings)), claim_dependency_groups=len(grouped), cascading_groups=sum(len(v)>1 for v in grouped.values()), unchanged_claim_verdict_transitions=sum(t['claim_unchanged'] for t in transitions)), findings=findings, dependency_groups=grouped, transitions=transitions, accepted=False, review_modified=False)
