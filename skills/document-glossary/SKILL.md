---
name: document-glossary
description: Read an existing documentation glossary and preserve missing-access uncertainty.
---

Call documentation_glossary(job_id). Definitions must come from explicit
existing documentation glossaries, with source URL, captured version and raw
content hash. Parsed text/HTML is an extraction, not a verbatim quotation unless
verified against the captured bytes. Keep conflicting definitions visible.

Do not reconstruct a glossary from code names or expand acronyms from intuition.
An empty capture or inaccessible source does not prove that no glossary exists.
Omit unsupported definitions and retain an owned access/coverage gap. Use the
app's source audit to identify the authorised connection that needs restoration;
never copy credentials or change gateway/identity configuration.
