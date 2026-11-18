# Create a solution mate in Crew

The app's Agent access export supplies the solution MCP profile. Use the same
profile to prepare a persistent mate with the solution binding, evidence skill,
Python client and existing Crew worker tools. The preparer writes JSON to stdout;
it does not modify Crew settings or register a mate by itself.

Run `scripts/prepare_solution_mate.py --help`. Supply the exported profile,
solution name, registered workspace, absolute project directory, an installed
coordination template, installed app root, and absolute path to
`skills/solution-mate/SKILL.md`. The profile's solution name must match. The
generated MCP transport passes public workspace selectors as CLI arguments;
some mate backends deliberately strip custom environment values. Credentials
are never placed in arguments or the generated bundle.

Through the authenticated owner dashboard:

1. Check `/api/members` for an existing solution mate. Reuse only after checking
   its job/workspace binding; do not create duplicates or overwrite another mate.
2. POST the bundle's `create` object to `/api/agents`. The native response returns
   the actual member name. This allocates private member memory and preserves
   the coordination template. Never edit the template to specialize one mate.
3. GET `/api/agents/{member}/capabilities`. Add its `revision` to the bundle's
   `capabilities` object, POST to the same path plus `/preview`, review the impact,
   then PUT with the returned `preview_token`. This creates a private inherited
   capability copy. Global MCP/client configuration is unchanged.
4. Open the member's persistent thread via POST `/api/members/{member}/thread`.
   Run a small evidence lookup, Python graph query and one read-only delegation.
   Record actual results, not merely the saved configuration. Workers need the
   solution binding explicitly; they do not inherit this mate's MCP automatically.
5. If capabilities changed after the test session started, inspect the native
   capability runtime's `saved_revision` and `loaded_revision`. A saved connection
   is not live until adopted. A fresh process may be necessary; use the native
   fresh-start operation only for the setup test context after retaining its
   receipt. Never reset an existing working conversation casually.

For a read-only leaf task, use the actual callable worker interface. Native
`spawn_run(agent=<installed-worker-template>)` can run an explicitly selected
template in the mate's workspace/memory context. Persistent `session_create`
requires the target's workspace and memory boundary to be compatible; inspect
its response. `agent_kind="template"` avoids selecting another member's private
memory. Do not loosen memory isolation to work around a refusal.

Before updating the installed app, stop starting app-dependent worker queries.
Native update reprovisions `.venv`; wait for `scripts/setup_runtime.py` to finish
before running the mate or worker's Python client. Do not mistake a temporary
missing interpreter for evidence that the entire app directory is inaccessible.
