# Cypher and NetworkX cookbook

v0.1.0 proof of concept. Run examples/explore.py with --data-dir, --job-id and --graph to discover the actual registry and table names. No pilot-specific names or counts are assumed.

Primary objects use g_<registered-name>; origin distinguishes node, edge and catalog objects. Directed flows use f_<name>. Traceability uses r_<name>; link_id is canonical and may project to multiple relationships. Evidence(id, statement, status, sources_json) contains exact provenance. Canonical one-sided comparisons may have no binary relationship; use the named tools or NetworkX link records for complete counts.

MATCH (n:`g_implemented`) RETURN n.id, n.origin, n.claim_ids LIMIT 20

MATCH (a:`g_implemented`)-[f:`f_implemented`]->(b) RETURN a.id, f.id, b.id LIMIT 20

MATCH (e:Evidence) RETURN e.id, e.sources_json LIMIT 10

Substitute registry-discovered identifiers; never interpolate unvalidated source text into identifiers. The engine opens read-only and rejects writes, bounds query time, reports truncation, and rejects changed JSON until a verified rebuild. Snapshot SHA and source scope accompany results. Extend the executable example with NetworkX algorithms on a loaded GraphStore; do not mutate the authoritative snapshot. Future TESTS/TASKS descriptors use the same primary/traceability APIs and establish coverage only when real evidence is loaded.
