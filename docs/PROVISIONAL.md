# Provisional knowledge

The app can publish a reviewed subset while full onboarding acceptance remains incomplete. Use **Publish provisional package** in a saved job, then **Open review package**. The report contains a business overview, technical architecture, bounded context diagram, source-linked questions, practices and unresolved issues.

Publication validates the source graph and exact captured citations. Claims without supporting independent review are excluded, as are disputed facts and dependent exchanges. Reviewed, explicitly owned unknowns may remain qualified. Catalogue rules need independent support and at least three distinct pinned citations. Weak observations are not established rules.

The release freezes source snapshot, capture, scope, contract context and decision ledger. Conflicting verdicts on unchanged content become disagreements; they do not silently replace the established verdict. A bounded independent adjudication must cite exact evidence and account for every competing observation. Previous verdicts remain available. Changed evidence or scope has a separate decision identity.

Queries and generation must explicitly select `publication="provisional"`. Accepted publication remains the default. Provisional JSON, index, practices and reports live under an immutable `outputs/provisional/<release>/` directory. No accepted graph or acceptance receipt is created, no correction budget is reset, and original evidence and failures remain intact. The report is incomplete topology, not a claim that the full configured scope was examined.

The graph and practices are accessible to agents through the existing read-only MCP tools with the explicit publication parameter. **Verify agent access** in the Graph tab retrieves real practices as a checklist and checks a real graph query and engine-rejected write. Server receipts independently establish that those tools were invoked. This is a provisional integration proof, not complete solution acceptance.

This application remains a v0.1.0 proof of concept and needs further work before deployment and maintenance.

## Newcomer explanations

A job may provide `outputs/newcomer-guide.json` (schema version 1). It contains
plain-language `sections` and `glossary` entries with a title, text and supporting
`claim_ids`. `claim_sha256` binds every cited claim to its exact reviewed content
using `decision_ledger.identity`. Excluded or changed claims reject publication
until the explanation is reconsidered. This guard binds evidence; it is not an
independent semantic review of the editorial wording.

The introduction should explain the problem, participants, selected components
and a concrete documented journey before showing internal terminology. Keep
source facts expandable. Label teaching scenarios and separate them from runtime
observations. A glossary may explain a sourced role without guessing an acronym's
full name. Optional `expansion` values must occur in their cited claim statements.
The synthetic template under `examples/newcomer-guide.json` is an authoring example. Replace its fictional claims and placeholder identities with actual reviewed job claims before publication. It is not accepted evidence or an application-wide domain assumption. Jobs without a guide explicitly report that
the newcomer introduction has not been authored.

The guide content hash participates in the immutable release identity. Each
release retains its own guide and integrity receipt, so older reports do not
change when editorial explanations are updated.
