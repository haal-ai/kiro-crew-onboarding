"""Optional, evidence-bound editorial explanations for a first-time reader.

The guide explains reviewed facts; it never adds facts to the knowledge graph.
Changing a cited fact invalidates the guide until its wording is reconsidered.
"""
from pathlib import Path
from .common import read
from .decision_ledger import identity


def load(root, claims):
    path = Path(root) / 'outputs/newcomer-guide.json'
    if not path.exists():
        return None
    guide = read(path)
    if guide.get('schema_version') != 1:
        raise ValueError('Unsupported newcomer guide version')
    sections = guide.get('sections', [])
    if not sections:
        raise ValueError('Newcomer guide needs evidence-linked sections')
    for item in sections + guide.get('glossary', []):
        refs = item.get('claim_ids', [])
        if not refs or not item.get('text') or not item.get('title'):
            raise ValueError('Newcomer explanation needs text, title and reviewed facts')
        for cid in refs:
            if cid not in claims:
                raise ValueError('Newcomer guide references an excluded fact: ' + cid)
            if guide.get('claim_sha256', {}).get(cid) != identity(claims[cid]):
                raise ValueError('Newcomer guide fact changed; reconsider explanation: ' + cid)
        if item in guide.get('glossary', []) and item.get('expansion'):
            expansion = item['expansion'].casefold()
            if not any(expansion in claims[cid]['statement'].casefold() for cid in refs):
                raise ValueError('Acronym expansion is not established by its cited facts')
    return guide
