---
name: history-exploration
description: Find historical needs and changed files in a configured onboarding git-history job.
---

Read the configured job's guidance/history.json pointer. Call the installed
read-only MCP tools history_coverage(job_id), history_search(job_id, text, limit)
and history_neighbors(job_id, node_id). Use returned stable IDs, never guessed
IDs or acronym identity. Read the frozen window, baselines, automation policy,
all/non-bot denominators and gaps first. Default history is twelve months.

Each selected PR is a need, including ticketless PR intent. Confidence is member
commits touching a file divided by all PR member commits: a scoping hint, not
causality. Lexical matches are navigation leads. See the app's
examples/history-cookbook.md for additional NetworkX traversals. No legacy
accepted specification graph is required. Product sources stay read-only.
