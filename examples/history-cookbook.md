# Extending read-only history exploration

## Connect to one named solution

In the app's **Agent access** tab, create a connection for the selected solution.
Import its MCP JSON into the agent's client. That connection is already bound to
the workspace, so its tools take no `job_id`. Start with `solution_overview`, use
`search_changes` and `change_neighbors` for the Git-derived graph, then
`search_practices` and `practice_details` for scoped conventions and examples.
`architecture` offers overview, repository and graph views.

`find_related_code` only reads saved evidence. `analyze_need` launches the same
app-owned workflow as **Quick need analysis** and returns a request ID. Poll
`analysis_status(request_id)` and read `need_dossier(investigation_id)` when it
completes. This requires the enabled local app and exported workspace access.
It uses native app-scoped authentication; no browser login is copied.

Download the Python examples ZIP and setup guide from the same tab. The scripts
`solution_graph.py`, `solution_practices.py` and `solution_analysis.py` demonstrate
custom read-only NetworkX traversals, graph/practice joins, and asynchronous
analysis. `onboarding.solution_client.SolutionClient` is the shared Python client
used by the solution MCP server. Keep snapshot hashes and evidence when building
larger analyses. These exports currently connect locally on the same machine.

The sections below also document the original app-wide MCP, whose older tool
names retain an explicit `job_id` for compatibility.

## Reuse the repository architecture map

After the Architecture tab publishes a repository explanation, call
`code_architecture(job_id, view="overview")`. Read each repository's purpose and
the typed relationships before choosing where to investigate. Then call
`code_architecture(job_id, view="repository", repository=canonical_repository_url)`
for internal components, external dependencies, entry points and suggested
starting points. `view="graph"` retains the detailed data-flow graph.

Reuse only facts marked `usable: true`. Every fact includes exact pinned code
citations, source-check status, independent review and limitations. An unaccepted
fact or an unexamined area remains a gap. A build/configuration/deployment link is
not automatically a runtime data exchange. Check the cited revision against the
code you are changing; the saved map reduces discovery work without asserting
that deployment or execution was verified.

## Follow historical needs to files

Discover the actual job schema and window through `history_coverage(job_id)`.
Use `history_search(job_id, text, limit=8)` to locate candidate past needs, then
`history_neighbors(job_id, node_id)` for member-commit/file evidence. Use
`handle_need(job_id, text)` for ranked graph-derived files. Fresh investigation
is a separate app action; lexical similarity is not semantic equivalence.

The authoritative NetworkX JSON is job-owned `history/need-change.json`. Example
local analysis (replace the path with the configured job pointer):

```python
import json
from pathlib import Path
import networkx as nx

pointer = json.loads(Path('/absolute/job/guidance/history.json').read_text())
graph = nx.node_link_graph(json.loads(Path(pointer['graph']).read_text()), edges='edges')
needs = [(identity, attrs) for identity, attrs in graph.nodes(data=True)
         if attrs.get('kind') == 'need']
for identity, need in needs:
    for _, file_id, evidence in graph.out_edges(identity, data=True):
        if evidence['confidence'] >= 0.5:
            print(need['uri'], graph.nodes[file_id]['path'], evidence['commits'])
```

Confidence is commits-touching-file / PR-member-commits, not causality. The graph
does not assert test success, deployment, business acceptance or complete code
understanding. File paths may have been renamed/deleted; inspect the recorded
baseline before claiming current behaviour. Keep imported evidence's retrieval
time and original hash. Never mutate the graph to make a query pass.

Kuzu/Cypher remains an optional derived index for the earlier structural graph;
do not imply it indexes this history graph unless an explicit index is built.
