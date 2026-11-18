---
name: handle-need
description: Investigate a change or defect through past PRs, pinned code, and evidence-cited dossiers.
---

With a solution connection exported from **Agent access**, tools are already
bound to that solution. `find_related_code(text)` returns saved candidate scope.
`analyze_need(text, kind, fictitious, spec_check)` starts the app-owned workflow;
poll `analysis_status(request_id)` and use the completed result's investigation
ID with `need_dossier(investigation_id)`. Preserve the request ID across polls.
Never treat queued, interrupted or blocked work as a completed analysis.

With the original app-wide MCP, use the configured job ID. handle_need(job_id, text, limit) returns historical
candidate scope, without claiming fresh investigation. need_dossier(job_id,
investigation_id) reads an existing dossier; omit investigation_id only for the
latest result. For a fresh investigation use the authorised app's Quick need analysis
action with text, uploaded text or a Jira ID. Resume the same case to collect its
saved task instead of duplicating it.

Keep Jira requirement, PR intent, code observation and inference distinct. Read
the exact pinned revision, newly inspected excerpts, who-to-ask evidence and
remaining gaps. Unaccepted findings are not guidance. Label fictitious cases.
Review identity and approval do not prove execution, tests or deployment.
Documentation checks are optional, off by default, and preserve both positions.
