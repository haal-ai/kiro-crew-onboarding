# Adopt a previous workflow data store

This procedure changes the app identity. It does not transfer native permissions, credentials, or ownership of old agent runs. Use the normal host approval flow for the new app.

## Preserve the active data store

Retain the previous app's data directory as an **active workflow data store**. Do not move it, replace it with a symlink, purge it, or treat it as a temporary backup. Saved task inputs contain absolute paths. Changing these paths can invalidate evidence hashes and native task bindings.

The new app keeps its normal host storage, API namespace, permissions, and app secret. Its workflow adapter uses the explicitly approved active store. Immutable captures, saved tasks, original native receipts, and published evidence stay at their original paths.

Before adoption, use the normal owner controls to check active and queued runs, stop schedules, and disable the previous app identity. Preserve a verified private backup until acceptance is complete. Do not copy app secrets, solution tokens, grants, browser credentials, or host authorization records.

## Configure the private binding

Use the existing private integration file. Its default location is `~/.config/kiro-crew/private-integrations.json`. `KIRO_CREW_PRIVATE_CONFIG` can select another private file. The following values are examples. Supply the approved actual paths and complete job list outside Git.

```json
{
  "onboarding": {
    "legacy_source_app": "previous-workflow-app",
    "legacy_data_root": "/absolute/path/to/active-workflow-data",
    "legacy_job_ids": ["job_0000000000000001"],
    "migration_paused": true,
    "historical_proof_file": "/absolute/path/to/private-historical-proof.json"
  }
}
```

The adapter rejects missing roots, symlinks, path aliases, mismatched job/workspace identities, and a competing populated new-app catalog. Each approved workspace must remain under `workspaces/<job_id>` in the approved root. During paused adoption, the catalog must match the full approved job set. After acceptance, new jobs can use the same active store.

`ONBOARDING_DATA_DIR` remains supported for ordinary installations. A configured adoption binding takes priority. Backend workers, direct CLI calls, MCP tools, solution clients, and new schedule payloads use the same resolver.

## Verify before work starts

The binding defaults to paused. In this state, the dashboard can list jobs, read job details, and download permitted artifacts. Worker mutations, analysis, schedules, credential export, and MCP queries remain blocked. The app does not change saved status during these reads.

Verify catalog counts, workspace identities, evidence bytes, task hashes, and the known preexisting blocked or partial states. Compare the previous and new versions in an isolated read-only acceptance harness. A missing output or stale input remains a visible failure. Adoption must not turn it into accepted evidence.

## Verify historical completion

A private historical proof uses schema version 1 and completion contract `kirocrew-result-whole-v1`. It pins the exact approved data root and original owner. Each native run entry has raw state/result hashes and per-task bindings with raw task, original receipt, output, and ingest hashes.

The proof must also pin a private normal-owner settlement record. The record must confirm that the old identity is disabled, with no active or queued native runs and no old-app schedules. The source checks its exact file hash and required fields. The proof cannot authorize a different configured source owner.

The host's durable `result_complete` flag records a whole saved answer. Some historical native state files retain `status: running` after this flag is saved. The adapter preserves those bytes. It accepts historical completion only with a **completed app receipt**, exact owner and analyst, exact submitted task, valid input/output/ingest bindings, and the reviewed settlement proof. It does not reclassify or continue an old native run. An app receipt that still says `running` remains excluded.

## Resume under the new identity

After acceptance, the owner can set `migration_paused` to `false` in private configuration. This enables normal manual work. Adopted workflows never restart automatically when the app loads. Open a saved job and use its normal action when you want work to run. Recreate schedules explicitly under the new app identity after review; do not copy protected cron records.

Validated completed historical outputs can be reused. An incomplete old execution never supplies a resumable native ID. An explicit Resume starts a fresh run owned by the new app. New receipts use `control/current-native-runs`. All receipt readers use a common overlay; the original `control/agent-runs` files remain unchanged.

Before fresh dispatch, the app locks the task and saves content-addressed copies of its previous mutable task/proposal/ingest view. It removes only the mutable proposal/ingest targets. A failure before dispatch restores that view. A durable dispatch journal records dispatch intent, accepted native ID, and binding completion. Unknown acceptance blocks another dispatch until owner review. An accepted new-ID run can repair its missing binding only after exact owner, analyst, and task checks. It cannot be silently dispatched again.

The journal commits both file bytes and parent-directory entries before dispatch. An unsupported or failed directory commit blocks the action. When an owner revises a completed task, the app durably archives only a verified bound journal with matching current-owner task, receipt, output, and ingest evidence. Unsettled or unknown dispatches block the revision before saved-task changes.

Existing task input-hash checks remain active. A changed or invalid historical input is not automatically repaired, recaptured, or approved.

## Reauthorize solution access

For adopted jobs, new solution credentials use `control/current-agent-access.token`; exports use `outputs/agent-access-current`. Old tokens are not copied or accepted. Use the enabled new app's normal **Agent access** export after verification. Update consumers to the new export and its new API namespace.

Keep the active store after uninstalling the previous app without purge. Temporary backups and task preparation folders are separate from this live dependency. Delete them only after the owner verifies the migration and the agreed recovery period.
