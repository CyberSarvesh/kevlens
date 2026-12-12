"""The MCP server, driven by the official MCP client over stdio.

Skipped when the optional `mcp` extra is not installed.
"""
import json
import sys
from pathlib import Path

import pytest

pytest.importorskip("mcp")
anyio = pytest.importorskip("anyio")

from mcp import ClientSession, StdioServerParameters  # noqa: E402
from mcp.client.stdio import stdio_client  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
GOLDEN = ROOT / "tests" / "golden"
NONE = str(GOLDEN / "c004-prio-inversion-none.jsonl.gz")
INHERIT = str(GOLDEN / "c004-prio-inversion-inherit.jsonl.gz")
CONTRACT = str(ROOT / "scenarios" / "04-priority-inversion" / "kevlens.yaml")


def _run(coro):
    return anyio.run(coro)


async def _session_calls(calls):
    params = StdioServerParameters(command=sys.executable, args=["-m", "kevlens", "mcp"])
    out = []
    async with stdio_client(params) as (r, w):
        async with ClientSession(r, w) as s:
            await s.initialize()
            tools = await s.list_tools()
            for name, args in calls:
                res = await s.call_tool(name, args)
                out.append(res)
    return tools, out


def _payload(res):
    if getattr(res, "structured_content", None):
        sc = res.structured_content
        return sc.get("result", sc)
    return json.loads(res.content[0].text)


def test_lists_three_tools_with_schemas():
    async def go():
        return await _session_calls([])

    tools, _ = _run(go)
    names = {t.name for t in tools.tools}
    assert names == {"check", "explain", "diff"}
    for t in tools.tools:
        assert "trace" in json.dumps(t.input_schema if hasattr(t, "input_schema") else t.inputSchema) \
            or t.name == "diff"


def test_check_and_explain_a_real_failing_capture():
    async def go():
        return await _session_calls([
            ("check", {"trace": NONE, "contracts": CONTRACT}),
            ("explain", {"trace": NONE, "contracts": CONTRACT}),
            ("check", {"trace": INHERIT, "contracts": CONTRACT}),
        ])

    _, (chk, exp, ok) = _run(go)
    d = _payload(chk)
    assert d["schema"] == "kevlens.result/1" and d["passed"] is False
    e = _payload(exp)
    assert e["passed"] is False and e["sections"]
    assert e["priority_inversion"]
    assert _payload(ok)["passed"] is True


def test_diff_two_captures():
    async def go():
        return await _session_calls([("diff", {"base": INHERIT, "new": NONE, "contracts": CONTRACT})])

    _, (res,) = _run(go)
    assert isinstance(_payload(res), dict)


def test_explain_leaves_out_sections_that_passed():
    from kevlens.mcp_server import tool_explain

    inherit = str(ROOT / "tests" / "golden" / "c004-prio-inversion-inherit.jsonl.gz")
    out = tool_explain(inherit, str(ROOT / "scenarios" / "04-priority-inversion" / "kevlens.yaml"))
    assert out["passed"] and out["sections"] == []


def test_diff_refuses_a_trace_with_dropped_events(tmp_path):
    import gzip

    from kevlens.errors import KevlensError
    from kevlens.mcp_server import tool_diff

    good = ROOT / "tests" / "golden" / "c004-prio-inversion-none.jsonl.gz"
    lossy = tmp_path / "lossy.jsonl"
    with gzip.open(good, "rt", encoding="utf-8") as f:
        text = f.read()
    lossy.write_text(text + '{"t":1,"c":0,"k":"drop","n":7}\n', encoding="utf-8")
    with pytest.raises(KevlensError, match="unusable"):
        tool_diff(str(good), str(lossy))
