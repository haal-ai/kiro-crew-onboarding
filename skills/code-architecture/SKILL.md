---
name: code-architecture
description: Read or request a code-derived architecture and data-flow view with pinned evidence.
---

Use code_architecture(job_id) on the installed app MCP after the authorised
Architecture action has published a view. Read baselines, claims, component
scope and review/source gaps. JSON is the authoritative derived view; SVG,
Graphviz and Markdown accompany it. The app-local WASM renderer is the fallback
when native Graphviz is absent.

Start with code_architecture(job_id, view="overview") for each repository's
purpose and typed relationships. Then use view="repository", repository=the
canonical URL for components, external dependencies and starting points. Each
fact retains sources, pinned revision, source checks and independent review.
Only usable:true facts are supported guidance; retain unknowns and rejected
facts as limitations. Runtime exchanges, build/configuration links and deployment
references are different relationships. The repository map saves repeated
discovery; it does not replace checking cited code before a change.

An exchange must carry actual data. Call hierarchy and state-machine control
transitions are different relationships. Separate components need no invented
edge to make the diagram connected. Static code does not prove deployed
behaviour. This action is independent of specification reconciliation and must
not silently enable that workflow. Product repositories remain read-only.
