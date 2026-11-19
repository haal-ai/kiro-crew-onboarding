# Solution Onboarding

**v0.1.2 proof of concept. Further work is required before deployment and maintenance. Full acceptance has not been met.**

The default workspace follows merged pull requests to changed files, then uses that history to investigate a new need against pinned code. Product sources stay read-only. The earlier specification comparison implementation and saved evidence are retained for compatibility, but are not offered in the onboarding interface.

## Git-history-first workspace

Create a workspace with repository URLs and an optional trusted Jira entry point. History defaults to twelve calendar months; knowledge concentration uses six months independently. Each build freezes its window and repository revisions. Ticket intent, pull-request intent, code observations and inference remain distinct. Need-to-file confidence measures commit overlap, not causality.

Quick need analysis accepts text, a text-file upload or a Jira issue ID. Its dossier retains related changes, inspected code, people to ask, exact citations and independent review results. Useful supported findings can be published alongside explicitly unaccepted findings. The interface does not offer a specification/document comparison.

### Optional code data-flow diagrams

Select **Extract data-flow diagrams from code** when creating a workspace, or use **Architecture → Code data-flow diagrams → Extract code DFDs** later. This is off by default. Each pinned repository gets its own extraction and independent review, with two concurrent app tasks at most. Repository results are retained, including excluded scopes. A separate solution-level reconciliation proposes only cross-repository data exchanges between retained nodes, requires exact code evidence from both endpoints, and receives its own independent review before publication. Similar names, build dependencies and state-machine transitions do not establish data exchanges. Ambiguous connections remain explicit; disconnected or partial diagrams are valid scoped results.

Interrupted execution resumes the same saved task identities, including reconciliation and its review. A rejected review blocks publication rather than triggering an unbounded repair loop. The earlier published graph remains available until a new reconciliation passes. Saved repository graphs are preserved separately from the reconciled graph. Existing `architecture(view="graph")` solution MCP access reads the published diagram and its evidence/limitations; no history recapture or specification comparison is required.

### Human review of published knowledge

**Review knowledge** lets the dashboard user confirm, edit, remove from view, and restore glossary terms, unresolved DFD connections, practices, and explanations/types of work done. The app records reviewer identity, time, original-content fingerprint and prior decisions in a workspace-owned audit journal. Evidence fields, original captures and extraction outputs stay immutable. App-authenticated callers cannot submit human corrections. Concurrent changes or source changes during editing require reload.

Published UI and solution MCP/Python queries apply the same corrections. Human wording remains labelled and is not recertified as independently code-verified. A confirmed connection adds a separately labelled user edge only when its endpoints identify existing nodes and its payload is specified; otherwise the confirmation remains a note. The source-derived SVG stays unchanged and human-confirmed connections are listed separately. Re-extraction preserves corrections, flags changed underlying information for review, and retains the audit of items that no longer exist. Removed items can be shown and restored from the review screen.

Separate actions produce a code-derived architecture, a language- and scope-specific practice catalogue, knowledge concentration signals, and a glossary harvested only from explicit documentation. Missing access and rejected extraction scopes remain visible. A recurring practice needs three distinct verified source locations and an independently verified canonical example; an evidenced review decision has a separate authority contract.

The Architecture tab starts with a reviewed repository explanation: purpose, typed links between repositories, internal components, external dependencies and starting points for common work. Each fact retains its code citations, revision, conditions and independent review; rejected facts remain marked. The full data-flow graph is a separate detailed view. Agents can request `code_architecture` with `view=overview`, then `view=repository` and a canonical repository URL to reuse this map before reading the relevant code.

Prerequisites are Python 3.11+, Node/npm, Git, and GitHub CLI (`gh`) with existing authorized repository access. Jira and Confluence use an already authorized Chrome debugging session on port 9222; sign in to the configured service in that browser. The app does not mint tokens or copy credentials between browser profiles. Its Python environment, Node dependencies and access helpers are app-owned. Pilot evidence is not a runtime dependency.

Capability skills are included for history exploration, handling a need, code architecture, coding practices, knowledge risk, document glossaries and optional specification checks. Read-only MCP tools expose the same saved evidence. Local pilot receipts are private runtime evidence and do not establish acceptance of another deployment.

## Verification scope

The source suite checks graph integrity, citation binding, read-only queries, review transport, recovery, scoped access, and view generation with temporary fixtures. Passing these checks does not establish live source access, dashboard installation, agent mounting, independent semantic acceptance, or production readiness. Each deployment needs its own authorized end-to-end evaluation.

See [packaging](docs/PACKAGING.md), [configuration](docs/configuration.md), and the [maintenance contract](docs/MAINTENANCE.md). Historical pilot receipts remain private and are excluded from source snapshots.

## Prepare and verify

Destination-local Python and Node dependencies are provisioned automatically on first backend/MCP use. Python 3.11+, npm and package-network access are required. Run scripts/install.sh for an explicit setup retry; failures return an actionable setup state. Install through the dashboard's own Apps installation path, using this repository as the source. No token minting, gateway restart, credentials copying or gateway configuration changes are part of setup. The app includes an analyst definition, reusable skill, examples and app-owned steering.

Run the local interpreter with scripts/test_views.py and -m unittest discover -s tests -v. scripts/verify_local.py exercises retained pilot evidence only when an authorized external test fixture is present; see its configurable scope in the configuration guide. scripts/verify_native.py uses the already-installed gateway interpreter for an isolated native route harness. No extra libraries are installed into that interpreter.

## Job artifacts and resume

### Incremental knowledge updates

Existing workspaces expose **Workspace settings** next to **Update now**. Set the
Git history period (1–120 months, default 12) and optional code data-flow diagrams
there, then save. The next manual or scheduled update uses these preferences;
changing the period rescans that full period rather than merely relabeling the
graph. Settings never erase prior snapshots. Disabling code DFD hides its MCP and
Python access and stops future update extraction, while retaining saved evidence.
Settings are locked during analysis and until an interrupted update is completed.

After the initial activity capture completes, **Update now** checks configured Git
repositories and retrieves newly merged work since the last successful capture.
It creates a separate snapshot, retains the rolling activity window, and reuses
immutable commit evidence. Old PR discussions and documents are retained as
previously captured; this is not a full source recapture.

If code DFD extraction is enabled, changed repositories are extracted and reviewed
again, then reconciled at solution level. Unchanged repositories reuse only
authenticated, accepted reviews at the same commit. If all code is unchanged,
the reviewed DFD can be reused. Failures keep the previous snapshot published;
**Resume update** continues the staged candidate. Human corrections and the mate's
solution connection survive publication. Practices and repository explanations
keep their stated older revisions until their own analysis is run again.

**Automatic updates** uses the native app-owned Crew scheduler. The suggested
schedule is daily at 03:00 in the selected timezone; custom five-field cron
expressions are supported. Scheduling is off until explicitly enabled and saved.
The app and Crew must be running, with source access still authorized. No cron
is created merely by installing the app. The scheduled callback dispatches the
same durable update controller as the manual button, using solution-scoped app
authentication. Concurrent updates reuse the existing candidate.

The configurable job workspace holds control/tasks and proposal ownership, evidence/raw content-addressed immutable bytes, capture/claim registers, repos pinned at full SHAs, graph registry and authoritative node-link JSON, rebuildable index, outputs, generated views and guidance. The app data directory persists job history/progress. Interrupted jobs expose a resume state; existing evidence and valid proposals are reused. Independent intended, repository and practice proposals are dispatched concurrently through the existing ctx.spawn connection only. No paid CLI fallback is used.

### Audited analysis revisions

For a stopped, unaccepted job, **Create analysis revision** verifies document hashes and pinned worktrees, copies the retained capture into a separate job, and starts fresh app-owned extraction. It preserves original source identities, scope, capture times, attachment gaps and unmaterialized gitlinks. It copies no rejected proposals or accepted state. The original rejection and exhausted repair history remain intact. Repeated creation for the same parent and analysis fingerprint returns the same revision. Each revision has its own maximum of two persisted repair attempts; Resume reuses its existing tasks and allowance.

Traceability comparisons retain canonical reference sets and explicit, evidence-bearing facet pairs. The binary graph and Kuzu index project only those pairs. Broader dependency context stays scoped separately from solution topology. All document shards return type, authority and solution relevance; unsupported scope and historical/proposed authority remain qualified. Citation excerpts remain exact, with every failing source/version/locator reported for repair.

After snapshot acceptance, **Graph → Verify mounted tools** dispatches the app analyst against the actual MCP tools. Server-side receipts, rather than the analyst's claimed success, establish named-query, Cypher, generation and write-rejection results. Stale-index verification remains a separate check. Business/process/topic/technical views and actual narrated Forge output still require their own live artifact checks.

## Limits still requiring deployment verification

Verify source capture, authorized connector access, parallel extraction, independent review, and actual agent-mounted MCP calls in the target installation. Supplied repository, Jira, Confluence, Teams, or SharePoint locations need their own capture evidence. An isolated test or partial replay does not establish a complete capture or accepted solution analysis.

## Local configuration and release checks

Keep deployment-specific URLs, tenant identifiers, credentials, and personal paths outside this repository.
Use the app configuration or documented environment settings. Keep local configuration in an ignored file or in the host credential store.
Do not place access tokens or passwords in `app.json`, sample data, tests, screenshots, or generated reports.

Before installation, install the declared dependencies and run the repository tests and manifest validation.
Use Kiro Crew's normal app update command for updates that keep the same app identity. See the configuration guide before migrating an installation with a different app identity.
Keep runtime `data/`, browser profiles, account databases, and generated evidence separate from source code.

The release process publishes reviewed file snapshots with independent distribution history.
Only `latest` and `next` are maintained release branches. Do not mirror development history or private configuration into a distribution repository.

## Previous identity adoption

See [the active-data adoption procedure](docs/legacy-data-adoption.md) before replacing a previous app identity. It preserves original evidence paths and historical receipts, starts paused, and requires normal owner approval for new permissions and solution access.
