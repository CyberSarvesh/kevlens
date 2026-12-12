"""kevlens as an MCP server, so a coding agent can check, explain and compare
timing traces itself.

Needs the optional extra: ``pip install '.[mcp]'`` from a clone. Everything here is
read-only: the tools load a trace and return the same ``kevlens.result/1``
JSON that ``kevlens check --json`` writes. Pass/fail comes from the contract
checks, never from a model.
"""
from __future__ import annotations

from pathlib import Path

from .errors import KevlensError


def _analyse(trace: str, contracts: str | None, allow_drops: bool = False):
    from .analysis import analyze
    from .contracts import load as load_contracts
    from .trace import load

    if contracts:
        c = load_contracts(contracts)
    elif Path("kevlens.yaml").exists():
        c = load_contracts("kevlens.yaml")
    else:
        c = None
    return analyze(load(trace), c, allow_drops=allow_drops)


def tool_check(trace: str, contracts: str | None = None, worst: int = 5) -> dict:
    """Check a trace against its timing contracts; returns kevlens.result/1."""
    from .report_machine import to_dict

    return to_dict(_analyse(trace, contracts), worst=worst)


def tool_explain(trace: str, contracts: str | None = None, section: str | None = None) -> dict:
    """Why each failing section missed, in plain words, with the evidence."""
    d = tool_check(trace, contracts, worst=3)
    out = []
    for s in d["sections"]:
        if section and s["name"] != section:
            continue
        if s["status"] != "FAIL" and not section:
            continue
        out.append({
            "section": s["name"],
            "status": s["status"],
            "checks": s["checks"],
            "misses": s["misses"],
            "explanations": s.get("explanations", []),
            "miss_breakdowns": s.get("miss_breakdowns", []),
            "worst": s.get("worst", []),
        })
    return {"passed": d["passed"], "warnings": d["warnings"], "sections": out,
            "priority_inversion": d["priority_inversion"]}


def tool_diff(base: str, new: str, contracts: str | None = None) -> dict:
    """Compare two traces of the same program; flags real regressions only."""
    from .diff import compare, to_dict

    a, b = _analyse(base, contracts), _analyse(new, contracts)
    for path, rr in ((base, a), (new, b)):
        if not rr.trace_ok:  # same refusal as `kevlens diff`
            raise KevlensError(f"{path} is unusable (dropped events or no data); nothing compared")
    return to_dict(compare(a, b))


def build_server():
    try:
        from mcp.server.mcpserver import MCPServer
    except ImportError as e:  # pragma: no cover - exercised without the extra
        raise KevlensError(
            "kevlens mcp needs the optional MCP SDK; in your kevlens clone: pip install '.[mcp]'") from e

    server = MCPServer(
        "kevlens",
        instructions=(
            "Timing checks for QNX 8.0 traces. Call check first; if a section "
            "failed, call explain. Verdicts come from the contract, not a model."),
    )
    server.tool(name="check", description=tool_check.__doc__)(tool_check)
    server.tool(name="explain", description=tool_explain.__doc__)(tool_explain)
    server.tool(name="diff", description=tool_diff.__doc__)(tool_diff)
    return server


def serve() -> None:
    build_server().run("stdio")
