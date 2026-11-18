---
name: coding-practices
description: Fetch applicable observed coding practices and their source evidence as a review checklist.
---

Call practices(job_id, language, category, repository), using configured scope.
Read established entries separately from weak observations and owned gaps.
Every established v2 practice needs three real pinned code locations, a
canonical example, applicability and currency. Load only applicable entries as
an on-demand checklist: enforce, follow-when-touching or
legacy-observed-do-not-change. A legacy observation is not a cleanup request.

Scans locate candidates; their frequency does not establish policy. Review
comments can explain rationale, but check adoption, withdrawals, exceptions and
current code. One persuasive comment does not waive the three-source threshold.
The fuller pass publishes JSON and Markdown; it must not claim the old trial was
comprehensive. Never invent a convention where inspected code is inconsistent.
