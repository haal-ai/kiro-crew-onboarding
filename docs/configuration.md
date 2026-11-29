# Configuration and private data

## Install and configure

Install Solution Onboarding through Kiro Crew's normal app manager. Python 3.11+, Node/npm, Git, and an authorized GitHub CLI are prerequisites. The app provisions its own Python and Node dependencies in the installed destination. Run `scripts/install.sh` through the approved installation flow to retry setup. Do not install analysis packages into gateway Python.

Enter repository URLs, issue-tracker locations, source boundaries, and output locations in the workspace configuration. Use approved host credentials and normal provider sign-in. Keep private service addresses, tenant identifiers, tokens, recordings, and browser profiles outside Git. Never put credentials in a URL, deck, test fixture, prompt, or source file.

GitHub uses existing authorized CLI access. Browser-backed Jira, Confluence, and authenticated HTML sources use the approved browser connection. Microsoft reads require the documented installed provider and its existing authorization. Missing access remains a visible source gap.

## Runtime locations

The app's native data directory holds job state, captured evidence, pinned repository snapshots, review journals, schedules, and account-specific access bindings. Updates must preserve it. The MCP server and exported solution client accept `ONBOARDING_DATA_DIR`; the solution client also uses `ONBOARDING_JOB_ID`, `ONBOARDING_GATEWAY_URL`, and optional `ONBOARDING_SOLUTION_NAME`. Bind these to an existing authorized job. They do not grant access to an unrelated solution.

The normal MCP launcher derives the installed app directory. It does not require a developer checkout or a particular user home path. Keep all exported solution keys, `.app_secret`, host grants, and runtime outputs private.

## Migrate a legacy app identity

This release uses app identity `onboarding`. An installation with a different app identity is a migration, rather than an ordinary update. The app identity determines its install directory, native data location, API namespace, MCP registration, and permission grants.

Use the explicit private active-data binding in [Adopt a previous workflow data store](legacy-data-adoption.md). Start in paused mode. Verify the original job paths and evidence hashes, disable the previous identity through normal owner controls, and pin the historical completion and inactive-owner proof. Do not move hashed workspaces or copy credentials, host grants, or protected schedules. The new app uses fresh native permissions and solution access. After acceptance, manual work can resume under the new identity. The original data folder remains the active store and must not be purged.

## Development and verification

Run the declared dependency setup in an isolated development environment, then `python -m pytest -q tests`. The suite uses synthetic temporary data; live provider access and inference need separate authorized evaluation. On macOS, use a canonical temporary directory, such as `TMPDIR=/private/tmp`, to avoid `/var` and `/private/var` aliases in exact-path fixture assertions.

Run `node --check` on the UI modules and renderer. `scripts/verify_workspace_settings_ui.py` provides an offline interaction fixture using an existing local React installation; configure its fixture vendor path when that dependency is elsewhere. It does not establish live dashboard acceptance.

Historical pilot evidence, runtime screenshots, and private architecture examples are excluded from source. `examples/newcomer-guide.json` is explicitly fictional and contains placeholder claim identities; bind it to actual reviewed job evidence before publication. The optional `scripts/verify_local.py` replay requires a separately supplied authorized evidence fixture and `ONBOARDING_VERIFY_SCOPE` for a non-default solution name. The optional retained-counterexample test accepts an authorized private fixture through `ONBOARDING_PILOT_PROOF`; it skips when no fixture is supplied. Do not publish captured outputs.

`config/job.presentation-forge.example.json` is a ready job for onboarding the public Presentation Forge app (`haal-ai/kiro-crew-presentation-forge`). Copy it, then adjust the boundary if needed.
