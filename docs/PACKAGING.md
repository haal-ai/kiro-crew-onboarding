# Installation and integration contract

This is a **v0.1.0 proof of concept**. Syntax checks and standalone tool calls do not establish installed live acceptance.

## Source package

Keep the application in its own source git repository. Its manifest registers external routes through `backend.hooks.routes`, returning `AppRoute` objects with relative paths and handlers accepting `(request, ctx)`. The UI default-exports a React component. Heavy dependencies belong in the app-local `.venv`; the setup script never installs analysis libraries into the gateway interpreter.

Local dashboard/CLI installation copies files without running registry `setup.onInstall`; the native copy excludes `.venv` and `node_modules`. Registry setup in the source checkout therefore cannot provision the destination. The backend worker and MCP launcher now run the app-owned destination setup before first use. This creates only the destination `.venv` and `node_modules`, with bounded subprocesses off the gateway event loop. Python 3.11+ and npm must already be available. No dependency is installed into gateway Python.

`scripts/install.sh` is the explicit retry path and registry hook. Setup uses a cross-process lock, a requirements/package-lock fingerprint, dependency import verification, and a five-minute cooldown after failure. Only successful setup writes its ready receipt. Existing job data remains intact; setup state lives under `data/setup`. Missing prerequisites/network produce HTTP 503 with an exact destination setup command. Dependency updates invalidate readiness; a native reinstall stripping generated directories provisions them again. Installer output stays private because package-index URLs can contain credentials.

## Exact dashboard action

1. Open the existing authorised Kiro Crew dashboard and its **Apps** page.
2. Choose the existing **Install app** action and select the local source repository `/path/to/onboarding-source`.
3. Complete installation and setup, then enable **Solution Onboarding**.
4. Open its **Onboarding** page. Create a job with real entry locations and the agreed solution boundary. Select **Run onboarding**.
5. Inspect its source access results, progress, owned gaps and artifact receipts. Generate each required view and verify the actual output.
6. In an authorised agent session with the app MCP server mounted, invoke named graph queries and an arbitrary read-only Cypher traversal. Verify write rejection and stale-index rejection. Keep the real agent transcript and result receipts.

The existing working registry UI uses `POST /api/apps/install` with JSON `{source: <absolute repository>}`, then `POST /api/apps/onboarding/enable`. Updates use `POST /api/apps/onboarding/update` with the same source shape. These are native dashboard actions. A worker must not impersonate the dashboard, mint a token, change approval or identity configuration, or restart the gateway to trigger them. If no authorised app-install interface is available, installation remains a human-only blocker.

## MCP launcher

The manifest invokes Bash with the fixed command `exec "$HOME/.kiro/crew/apps/onboarding/scripts/mcp.sh"`. The shell expands the user's own home directory; there is no username or source-repository dependency. The launcher derives the installed app root, adds that root to `PYTHONPATH`, and executes the app-local interpreter with `mcp/server.py`. `ONBOARDING_DATA_DIR` defaults to the app's `data` directory, matching the backend's native `ctx.data_dir` and may be explicitly bound by an authorised caller.

The MCP SDK is pinned to `mcp==1.26.0`; its availability was confirmed through `python3 -m pip index versions mcp` on 2026-10-16. The server calls the shared `onboarding.service.mcp_dispatch(name, arguments, data_dir=Path(...))` contract. It exposes exploitation and local derived generation only; captured evidence and authoritative graphs have no mutation tool.

Actual native manifest registration, installed shell-launch policy and agent reachability remain unverified until the dashboard installation and live agent calls succeed. A successful direct stdio protocol test is useful evidence but does not prove mounting into an agent.

## Presentation Forge

Use the existing installed Presentation Forge CLI through its own dedicated interpreter, with bounded subprocess execution offloaded from the gateway event loop. Its `/brief` route only creates a handoff and seed prompt; that route alone does not generate a narrated deck. Verify actual rendered HTML and embedded narration, retaining output hashes and per-slide nonempty audio counts. Missing runtime dependencies, synthesis authentication or unavailable narration must remain visible limitations.

## Safety boundaries and verification limits

No Kiro Crew core, gateway configuration, source product repository or installed runtime file was changed by packaging work. No dashboard identity, credential, approval setting or Shared MCP Gateway configuration was modified. Analyst write scope is expressed in its prompt and backend proposal validation; the agent JSON alone is not an operating-system path guard.

Keep installation receipts privately and distinguish isolated render checks from actual host/browser checks. Dictation uses the browser's available Web Speech API, requires browser microphone permission, and may depend on the browser's speech service. Text entry remains available when dictation is unsupported. Draft inputs persist in browser local storage; job state and history are supplied by the backend.

## Approved Microsoft connection dependency

Microsoft reads use the existing installed Virtual Working Engineer provider (a proof of concept) through onboarding/ms_connection.py. The bridge runs in that provider's existing interpreter, calls its cached/silent authentication API, sends GET only, and returns source bytes rather than credentials. No origin source checkout is required. A supplied Teams channel or SharePoint folder needs its own authorized capture proof. Missing provider/sign-in/permission remains a diagnosed source gap. HTML authentication reuses approved CDP 9222 cookies in memory after an access gate.

The source analyst explicitly grants @onboarding:onboarding. That fixes the declaration but does not prove installed mounting. Live acceptance requires the enabled app's actual AppContext.spawn, completed run receipts, independent semantic review, and real agent MCP calls. No current worker may mint a gateway token or instantiate a replacement gateway to simulate this.
