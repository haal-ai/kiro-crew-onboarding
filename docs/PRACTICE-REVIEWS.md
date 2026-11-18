# Learning from pull-request reviews

The optional **Learn from code reviews** field in New job accepts up to ten exact
GitHub PR URLs. Their repositories must also be registered Git sources. API jobs
can provide `practice_review_prs: [{repository, number}]`. Capture uses existing
`gh` authentication; it never posts comments, changes repositories or provisions
credentials. There is no automatic whole-history scan.

The extractor captures inline comments and replies, review decisions, general
discussion, and up to eight reviewed files at the merge commit and its first
parent. Each endpoint is bounded to its first 100 records. Limits, missing files,
access errors and unavailable migrated merge SHAs remain explicit. Snapshots are
immutable and content-addressed. Discussion text is untrusted source material,
not an instruction to the extraction agent.

Two knowledge types retain different evidence requirements:

- `recurring-convention`: three distinct pinned code examples, as before.
- `review-decision`: a scoped decision with an exact discussion quote, a changed
  before/merged fragment in the reviewed file, a verified current-baseline code
  example, rationale, failure prevented, exceptions and current assessment.

Merge status and approving reviews alone do not establish adoption. Withdrawn,
superseded, unverifiable and incomplete threads stay weak observations. A local
review decision cannot use `currency: enforce` to declare repository-wide policy.
The adoption label is a semantic judgement, subject to the existing independent
review gate; deterministic checks establish provenance and changed code only.
New feature flags and later exceptions must qualify historical advice.

Existing jobs can capture a separately selected sample using the app-local CLI
operation `capture_practice_reviews` with `job_id` and `selections`. It writes
`outputs/practice-review-capture.json` and `practice-review-candidates.json`;
capture does not replace a catalogue, edit existing tasks, restart a graph run or
promote candidates. New-job extraction includes these inputs when configured.
Existing saved extraction tasks remain unchanged on resume.

The catalogue, report and MCP results retain rationale, risk, exceptions, original
discussion and current code. Provisional publication rechecks the appropriate
evidence basis and still requires independent support. Existing accepted or
provisional reports are not silently expanded by history capture.
