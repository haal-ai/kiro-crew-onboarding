# Developer questions before practice rules

Use **Investigate developer practices** on a saved job to run this part alone.
It reuses captured documentation, clean pinned repository worktrees, the existing
catalogue as a search hint, and any captured PR discussions. It does not restart
the graph pipeline, change accepted evidence, reset repair budgets or replace the
current catalogue. The **Open developer guide** link appears after collection.

The questions cover logging, access checks, catching and reporting errors,
retries/rollback, state/concurrency, ownership/resources, tests, and constraints
specific to the project. Analysts follow relevant code and tests; regex frequency
does not decide whether guidance exists. Each answer records what to do, why,
scope, example, exceptions, exact sources and actual files inspected.

Outcomes are `established`, `component-specific`, `inconsistent`, and
`not-established`. Coherent differences between components are not automatically
inconsistency. Failed searches are explicitly bounded to searched evidence, not
proof that no practice exists anywhere. Neither inconsistency nor lack of an
answer creates an invented rule. Project-specific findings remain part of the
same investigation and are not restricted to frequently repeated patterns.

Three author batches run with concurrency at most two; three independent review
batches check the exact findings. Native task/result transport is authenticated,
source excerpts are counter-verified, and every question needs an exact review.
Only supported `established` or `component-specific` answers are labelled usable
guidance. Defects stay visible. There is no automatic review/repair loop.
An invalid source range or unverifiable citation is retained with the original
submitted evidence as an unaccepted finding. It cannot become usable guidance,
even if its semantic reviewer supports the prose, and it does not prevent valid
answers to the other questions from being delivered.
For a completed study with citation-bound failures, repeating the action permits
one bounded source-only follow-up. It never rewrites the guidance or scope. An
out-of-range end line can only be bound to the actual file end when the submitted
content hash already matches those exact lines. PR comment citations must match
their immutable captured snapshot and verbatim comment body. A fresh independent
review checks the corrected bindings; a new result revision retains each prior
rejection. The source follow-up is not repeated after that revision is selected.

The plan, inputs, native run IDs and status are retained under
`control/practice-studies/` and `control/practice-study-status.json`. Repeating the
action reuses the same frozen plan and completed task receipts. The standalone
practice result and its report are stored under
`outputs/practice-studies/<study>/`; the selected report has artifact hashes.
This is a bounded developer investigation, not repository-wide certification or
full onboarding acceptance. The current eight-rule legacy catalogue is retained
separately until a deliberate evidence-reviewed catalogue revision.
The existing `practices` MCP result includes a `developer_questions` supplement
with `usable_guidance` and `knowledge_gaps` kept separate. It retains the bounded
study identity and scope rather than presenting failed or missing answers as
established practices. Legacy catalogue entries remain independently available.

Routes: POST/GET `jobs/{job}/practice-study`, GET `jobs/{job}/practice-guide`,
relative to the app API. Operations are authenticated like the existing app.
Run status is separate from the graph job state. If gateway execution is lost,
repeating the practice action resumes native tasks through saved receipts.
