"""kevlens ui: the JSON the page draws must match the analysis exactly."""
import json
import re
import threading
import urllib.request
from http.server import ThreadingHTTPServer

import pytest

from kevlens.ui.server import demo_runs, diff, execution, make_handler, run_summary, timeline, wait_target


@pytest.fixture(scope="module")
def runs():
    rs = {r.id: r for r in demo_runs()}
    assert "c004-prio-inversion-none" in rs and "c007-healthy-loop-base" in rs
    return rs


def test_summary_carries_every_execution(runs):
    s = run_summary(runs["c004-prio-inversion-none"])
    assert not s["passed"] and s["trace"]["events"] == 33_711
    hi = next(x for x in s["sections"] if x["name"] == "high_ctrl")
    assert hi["status"] == "FAIL" and len(hi["x"]["seq"]) == 250
    assert sum(hi["x"]["missed"]) == 216
    assert {c for c, m in zip(hi["x"]["cause"], hi["x"]["missed"]) if m} == {"priority_inversion"}
    assert s["inversions"]["count"] == 227
    pi = next(r for r in s["rules"] if r["key"] == "priority_inversion")
    assert not pi["passed"] and round(pi["measured"], 3) == 15605.061


def test_worst_inversion_opens_the_execution_it_delayed(runs):
    run = runs["c004-prio-inversion-none"]
    worst = run_summary(run)["inversions"]["worst"][0]
    assert wait_target(run, worst["n"]) == {"section": "high_ctrl", "seq": 194}
    ex = execution(run, "high_ctrl", 194)
    assert ex["numbers"]["missed"] and round(ex["numbers"]["response"]) == 19027
    assert ex["text"].startswith("#194 (19027 µs)")
    assert ex["cause"] == "priority inversion"
    (w,) = ex["waits"]
    assert w["kind"] == "mutex" and w["protocol"] == "none"
    assert ex["threads"][w["holder"]]["name"] == "low"
    assert [ex["threads"][c["id"]]["name"] for c in w["culprits"]][0] == "med"
    why = {ex["threads"][l["id"]]["name"]: l["why"] for l in ex["lanes"]}
    assert why["high"] == "focus" and why["low"] == "holder" and why["med"] == "ran instead"
    # every lane segment lies inside the window, in order
    for ln in ex["lanes"]:
        assert all(ex["lo"] <= s <= e <= ex["hi"] for s, e, *_ in ln["segs"])
    m = ex["marks"]
    assert m["release"] < m["tick"] < m["begin"] < m["deadline"] < m["end"]


def test_inheritance_shows_the_boost(runs):
    run = runs["c004-prio-inversion-inherit"]
    s = run_summary(run)
    hi = next(x for x in s["sections"] if x["name"] == "high_ctrl")
    worst = max(zip(hi["x"]["response"], hi["x"]["seq"]))[1]
    ex = execution(run, "high_ctrl", worst)
    (w,) = [w for w in ex["waits"] if w["kind"] == "mutex"]
    assert w["boosted_to"] == 30 and w["holder_prio"] == 10 and not w["culprits"]
    holder = next(l for l in ex["lanes"] if l["id"] == w["holder"])
    assert any(st == "RUNNING" and pr == 30 for _, _, st, pr, _ in holder["segs"])


def test_message_chain_lists_both_servers(runs):
    ex = execution(runs["c006-msg-chain-fixed"], "ctrl_request", 216)
    w = ex["waits"][0]
    names = [ex["threads"][w["holder"]]["name"]] + [ex["threads"][c["id"]]["name"] for c in w["chain"]]
    assert names == ["gateway", "worker"]


def test_timeline_is_exact_when_zoomed_and_columns_when_not(runs):
    run = runs["c004-prio-inversion-none"]
    whole = timeline(run, 0, 1e12, 600)
    assert any("cols" in c for c in whole["cpus"].values())
    for c in whole["cpus"].values():
        if "cols" in c:
            assert len(c["cols"]) == 600 and all(0 <= b <= 1.001 for b in c["busy"])
    zoom = timeline(run, 3_066_000, 3_087_000, 1200)
    assert all("runs" in c for c in zoom["cpus"].values())
    assert any(e[:2] == ["high_ctrl", 194] and e[4] == 1 for e in zoom["execs"])


def test_diff_matches_kevlens_diff(runs):
    d = diff(runs, "c007-healthy-loop-base", "c007-healthy-loop-w450", "c007-healthy-loop-base-again")
    assert d["regressed"] and d["sections"][0]["reasons"][0].startswith("execution time p50 352.6 µs → 542.3 µs")
    assert not diff(runs, "c007-healthy-loop-base", "c007-healthy-loop-base-again", None)["regressed"]


def test_http_serves_the_app_and_the_api(runs):
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(runs))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{httpd.server_address[1]}"
    try:
        page = urllib.request.urlopen(base + "/").read().decode()
        assert "<title>kevlens</title>" in page and "/app.js" in page
        assert b"Diagram" in urllib.request.urlopen(base + "/app.js").read()
        css = urllib.request.urlopen(base + "/app.css").read().decode()
        assert "googleapis" not in page + css          # the page needs no network
        fonts = re.findall(r'url\("(/fonts/[^"]+)"\)', css)
        assert len(fonts) == 6
        for path in fonts:
            res = urllib.request.urlopen(base + path)
            assert res.headers["Content-Type"] == "font/woff2" and res.read()[:4] == b"wOF2"
        with pytest.raises(urllib.error.HTTPError):
            urllib.request.urlopen(base + "/fonts/../server.py")
        listed = json.load(urllib.request.urlopen(base + "/api/runs"))
        assert {r["id"] for r in listed} == set(runs)
        ex = json.load(urllib.request.urlopen(base + "/api/run/c004-prio-inversion-none/exec?section=high_ctrl&seq=194"))
        assert ex["seq"] == 194
        with pytest.raises(urllib.error.HTTPError) as e:
            urllib.request.urlopen(base + "/api/run/nope")
        assert e.value.code == 404
    finally:
        httpd.shutdown()
        httpd.server_close()


def test_demo_finds_the_clone_from_a_subfolder(tmp_path):
    from kevlens.ui.server import REPO, find_repo
    assert find_repo(REPO / "scenarios" / "04-priority-inversion") == REPO
    assert find_repo(tmp_path) in (None, REPO)   # outside a clone: only an editable install's tree


@pytest.mark.parametrize("rid, section, cause", [
    ("c005-preemption", "ctrl_500hz", "cpu_wait"),
    ("c005-overload", "ctrl_loop", "long_exec"),
    ("c004-prio-inversion-none", "high_ctrl", "priority_inversion"),
    ("c006-msg-chain-fixed", "ctrl_request", "priority_inversion"),
])
def test_section_opens_on_its_dominant_cause(runs, rid, section, cause):
    sec = next(x for x in run_summary(runs[rid])["sections"] if x["name"] == section)
    x = sec["x"]
    i = x["seq"].index(sec["default_seq"])
    assert x["missed"][i] and x["cause"][i] == cause
    same = [r for r, c, m in zip(x["response"], x["cause"], x["missed"]) if m and c == cause]
    assert x["response"][i] == max(same)


def test_default_stays_the_documented_executions(runs):
    # the README captions and screenshots show these
    for rid, section, seq in [("c004-prio-inversion-none", "high_ctrl", 194),
                              ("c006-msg-chain-fixed", "ctrl_request", 216),
                              ("c004-prio-inversion-inherit", "high_ctrl", 110)]:
        sec = next(x for x in run_summary(runs[rid])["sections"] if x["name"] == section)
        assert sec["default_seq"] == seq
