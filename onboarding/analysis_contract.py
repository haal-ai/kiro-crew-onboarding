"""One explicit extraction/review contract; no solution-specific assumptions."""
from pathlib import Path
from .common import read, digest


def contract():
    schema = read(Path(__file__).parent / 'graphlib/evidence.schema.json')
    value = {
        'version': 'analysis-contract-v1',
        'claim_schema': schema,
        'primary_authority': {
            'uncertainty_field': 'optional; absence alone is not a defect',
            'required_semantics': 'Preserve concrete authority, conditions and unresolved positions in the standalone statement and its own exact source citations. Status unknown/inferred and qualified prose are valid representations. Missing warning evidence or lost conditions are substantive defects regardless of field presence.',
        },
        'comparison_authority': 'Provisional, WIP, outdated or converted-unverified documentation requires uncertainty:true and a concrete reason on the comparison; both positions need their own claim evidence.',
        'dfd': 'DFD edges assert data exchanges with meaningful payload and source-supported endpoints. FSM control transitions remain applicability claims; parent_process records hierarchy. Do not invent data exchanges from registration, callback OK returns or control adjacency. Context reads and writes must identify the actual evidenced store, not assume an enclosing process produces or consumes them.',
        'coverage': 'Configured source boundary is fixed. Every captured document and pinned tracked file remains in the inventory. Citation overlap is evidence availability, never proof of examination or semantic completeness. Each unit needs an evidence-bearing disposition: modeled, context, no-structural-content, owned-gap, or captured-limitation. Only unmaterialized pinned gitlinks qualify for captured-limitation, with exact pinned commit and accountable next evidence; this never establishes their implementation or global semantic acceptance. Available unexamined local producer chains block completion. Binary, gitlink and unavailable content remain explicit limitations.',
        'repository_evidence': 'File-content citations use exact pinned lines. Structural tree/gitlink assertions instead use the exact repository tree URI at the captured commit and the complete git ls-tree row for that path. A tree entry proves only its mode, path and pinned object hash; it never proves submodule content, invocation or deployed behavior. A complete tracked-inventory assertion uses the repository tree-root URI and every ordered git ls-tree -r row at that commit. Do not invent file line numbers for structural evidence.',
        'finding_classes': ['factual-falsehood', 'missing-local-citation', 'lost-condition-or-authority', 'missing-flow-or-scope', 'explicit-unknown', 'schema-only'],
        'review': 'Do not reject correct qualified primary facts only for an optional field preference. Separate mixed findings into substantive obligations. Preserve both intended-source positions without inventing a code conflict. Do not expand scope or require topology granularity without citing the configured assignment and source relationship. Every proposed defect needs exact local evidence and the violated contract obligation.',
    }
    import json
    return dict(value, sha256=digest(json.dumps(value, sort_keys=True).encode()))
