"""Read-only graph exploitation over the same app service used by the UI."""
from __future__ import annotations
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from mcp.server.fastmcp import FastMCP
from onboarding.service import mcp_dispatch
from onboarding.data_binding import resolve_data_root, require_unpaused

mcp = FastMCP("onboarding")
DATA = resolve_data_root()


def dispatch(name: str, **arguments):
    require_unpaused()
    from onboarding.query_receipts import record
    try:
        result=mcp_dispatch(name, arguments, data_dir=DATA)
    except Exception as exc:
        record(DATA,arguments,name,error=exc)
        raise
    record(DATA,arguments,name,result=result)
    return result


@mcp.tool()
def need_dossier(job_id: str, investigation_id: str = '') -> dict:
    """Read an existing independently reviewed need dossier; rejected findings remain explicit."""
    return dispatch('need_dossier',job_id=job_id,investigation_id=investigation_id)


@mcp.tool()
def code_architecture(job_id: str, view: str = 'graph', repository: str = '') -> dict:
    """Read graph, overview (repo purposes/typed relations), or repository (internals/external dependencies/starting points). Keep review and source limits."""
    return dispatch('code_architecture',job_id=job_id,view=view,repository=repository)


@mcp.tool()
def documentation_glossary(job_id: str) -> dict:
    """Read definitions harvested only from explicit documentation glossaries, with sources."""
    return dispatch('documentation_glossary',job_id=job_id)


@mcp.tool()
def change_details(job_id: str, change_id: str, file_offset: int = 0, file_limit: int = 10) -> dict:
    """Read captured change declarations and member-commit patch evidence, with coverage limits."""
    return dispatch('change_details',job_id=job_id,change_id=change_id,file_offset=file_offset,file_limit=file_limit)


@mcp.tool()
def history_search(job_id: str, text: str, limit: int = 8) -> dict:
    """Find past merged human PR needs; lexical relevance is not equivalence."""
    return dispatch('history_search',job_id=job_id,text=text,limit=limit)


@mcp.tool()
def handle_need(job_id: str, text: str, limit: int = 8) -> dict:
    """Read graph-derived similar needs and ranked files. Fresh investigation uses the app UI."""
    return dispatch('handle_need',job_id=job_id,text=text,limit=limit)


@mcp.tool()
def history_neighbors(job_id: str, node_id: str) -> dict:
    """Read need/file relationships with member commit evidence and confidence semantics."""
    return dispatch('history_neighbors',job_id=job_id,node_id=node_id)


@mcp.tool()
def knowledge_risk(job_id: str) -> dict:
    """Read six-month authorship concentration, not exclusive-knowledge claims."""
    return dispatch('knowledge_risk',job_id=job_id)


@mcp.tool()
def history_coverage(job_id: str) -> dict:
    """Read fixed-window coverage, bot policy, gaps and pinned baselines."""
    return dispatch('history_coverage',job_id=job_id)


@mcp.tool()
def find_conflicts(job_id: str, graph: str = "traceability", publication: str = "accepted") -> dict:
    """Find canonical conflicting comparisons with provenance and snapshot identity."""
    return dispatch("find_conflicts", job_id=job_id, graph=graph, publication=publication)


@mcp.tool()
def subgraph_touching(job_id: str, node_id: str, graph: str = "implemented", depth: int = 1, publication: str = "accepted") -> dict:
    """Return a bounded evidence-backed neighborhood of a stable graph node."""
    return dispatch("subgraph_touching", job_id=job_id, node_id=node_id, graph=graph, depth=depth, publication=publication)


@mcp.tool()
def evidence_for(job_id: str, node_id: str, graph: str = "implemented", publication: str = "accepted") -> dict:
    """Resolve node or claim evidence against immutable captured sources."""
    return dispatch("evidence_for", job_id=job_id, node_id=node_id, graph=graph, publication=publication)


@mcp.tool()
def neighbors(job_id: str, node_id: str, graph: str = "implemented", depth: int = 1, publication: str = "accepted") -> dict:
    """Read neighbors with source scope and snapshot identity."""
    return dispatch("neighbors", job_id=job_id, node_id=node_id, graph=graph, depth=depth, publication=publication)


@mcp.tool()
def trace(job_id: str, node_id: str, graph: str = "traceability", depth: int = 3, publication: str = "accepted") -> dict:
    """Follow evidence-backed traceability links within bounded scope."""
    return dispatch("trace", job_id=job_id, node_id=node_id, graph=graph, depth=depth, publication=publication)


@mcp.tool()
def undocumented_in_code(job_id: str, graph: str = "traceability", publication: str = "accepted") -> dict:
    """Find code-only comparisons, preserving qualified search scope."""
    return dispatch("undocumented_in_code", job_id=job_id, graph=graph, publication=publication)


@mcp.tool()
def cypher(job_id: str, query: str, graph: str = "implemented", limit: int = 100, publication: str = "accepted") -> dict:
    """Run bounded arbitrary Cypher using an engine-enforced read-only index. Stale indices fail."""
    return dispatch("cypher", job_id=job_id, query=query, graph=graph, limit=limit, publication=publication)


@mcp.tool()
def overview(job_id: str, profile: str = "presentable", lens: str = "BUSINESS", scope: str = "", publication: str = "accepted") -> dict:
    """Generate a local derived overview without mutating the authoritative graph."""
    return dispatch("overview", job_id=job_id, profile=profile, lens=lens, scope=scope, publication=publication)


@mcp.tool()
def generate(job_id: str, kind: str = "overview", profile: str = "presentable", lens: str = "BUSINESS", scope: str = "", publication: str = "accepted") -> dict:
    """Generate an evidence-linked graph view; profile and lens remain independent."""
    return dispatch("generate", job_id=job_id, kind=kind, profile=profile, lens=lens, scope=scope, publication=publication)


@mcp.tool()
def practices(job_id: str, language: str = "", category: str = "", repository: str = "", publication: str = "accepted") -> dict:
    """Fetch pinned practices plus question-led developer guidance; knowledge gaps stay separate."""
    return dispatch("practices", job_id=job_id, language=language, category=category, repository=repository, publication=publication)


if __name__ == "__main__":
    mcp.run(transport="stdio")
