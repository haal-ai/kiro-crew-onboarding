# Maintenance and snapshot contract

onboarding is a v0.1.0 proof of concept. This contract states the required semantics. A documented contract alone does not establish a verified automatic refresh service. Consult the job acceptance matrix and receipts for implemented and exercised paths.

## Authority and immutable capture

The authoritative model is a complete registered graph set serialized as NetworkX node-link JSON. Kuzu and generated documents are disposable projections. Every accepted snapshot identifies its schema, generator, predecessor, source-store SHA256, capture manifest hash, repository baselines and review context. Stable object IDs identify correspondence between snapshots. There are no independent node or edge version chains.

Raw evidence is content-addressed and retained across refreshes. A capture manifest records source identity, exact retrieved page version or full repository commit, retrieval time, content hash and captured path. Full repository captures use one baseline per repository consistently across implementation graphs, practice citations and trace evidence. Authentication failure or a missing capture is an owned gap. It never means that a source or behaviour is absent. Never replace a cited captured version with current server HEAD during a counter-check.

## Trigger detection

Compare approved remote repository refs with the recorded full baseline SHA and record the exact commit range. Compare Confluence enumeration and page-version sets with the captured inventory, accounting for pagination, additions, deletions and unsuccessful reads. For Teams, SharePoint, HTML and local documents, compare stable identities and version/ETag/content hashes. Record each access outcome with a timeout. Failed access blocks that source refresh and retains its prior evidence and explicit freshness limitation.

A trigger is a proposed source-change record. It does not automatically accept new authority or semantic claims. No schedules or gateway configuration are changed by this application. Refresh starts through the application’s authorized job path.

## Impact and bounded refresh

Resolve changed locations to claim IDs, then to dependent primary nodes, flows, trace comparisons, practice entries and generated views. Mark affected knowledge STALE with its trigger and reason. Preserve unaffected accepted knowledge. Analyse each primary graph independently. Reconcile impacted traceability only after the refreshed primary evidence passes counter-verification.

The LLM reads only the flagged local evidence needed to resolve extraction errors, identity issues or genuine discrepancies. Every proposed resolution records the flag, before/after values, cited evidence, owner and uncertainty. Counter-check proposed citations against immutable capture and rerun deterministic checks. Structural defects prevent acceptance. Remaining semantic unknowns remain explicitly owned. Never add facts or flows just to satisfy connectivity.

## Acceptance and atomic publication

Build the candidate complete graph snapshot in a job-owned staging directory. Validate schemas, claim resolution, namespace identity, raw endpoints, NetworkX connectivity, justified orphan exceptions and baseline consistency. Verify excerpts/hashes against captured pages and code lines against the pinned tree. Review resolution and uncertainty receipts before acceptance.

Write the complete candidate snapshot and its delta against the predecessor. The delta records added, removed and changed nodes, edges, canonical links and claims. It also records source triggers, schema/baseline identities and review context. Replaying the delta over its predecessor must reproduce the candidate logically. Ordinary mutation logs and a Kuzu rebuild do not constitute snapshot history.

Build Kuzu from exactly the candidate JSON bytes under a cooperating source lock. Validate node/relationship/evidence counts and query receipts. Store the JSON hash inside the derived index. Generate Markdown/SVG and any presentation from the same accepted snapshot. Publish the accepted snapshot pointer atomically only after these checks succeed. A crash or failed validation retains the previous accepted pointer and every historical capture. Do not mutate the current snapshot in place while queries run.

## Queries and generated views

Kuzu opens with engine-enforced read-only access. Queries have bounded runtime and rows, report truncation and reject a stale source hash. Use the index bundled with the requested immutable snapshot. Never answer an explicit historical request from the current index. Graph, index and generated-view receipts must identify the same snapshot hash.

Generated paragraphs retain provenance, source qualifications and classification authority. Conflicting comparisons state the recorded code position and immediately retain “Specification says otherwise:” with both evidence sets. Static code evidence does not establish runtime/deployment behaviour. An absence claim remains bounded to the searched capture. Presentation Forge is a read-only integration dependency. All generated deck/audio/HTML files belong to the onboarding job. Offline Kokoro is preferred when its installed model exists. Missing models or renderer dependencies are explicit blockers, never implicit downloads or renderer rewrites.

## Required refresh verification before claiming automation

Exercise real changed commit and page-version detection, stale propagation through claim dependencies, a bounded refresh preserving unaffected objects, preserved historical evidence, correct delta/replay, failure rollback, and source/index/document hash consistency. Verify concurrent read isolation and interrupted-refresh recovery. Record which paths ran with real source authentication and which remain unverified. Manual capture replay establishes local pipeline behaviour only. It does not prove authenticated capture, automatic source monitoring, dashboard installation or a live installed job.
