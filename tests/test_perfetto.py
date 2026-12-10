import json
from collections import defaultdict

import yaml

from kevlens.analysis import analyze
from kevlens.cli import main
from kevlens.contracts import parse
from kevlens.perfetto import build
from synth import TraceBuilder


def trace():
    b = TraceBuilder().name(1, "loop")
    b.add(0, "tn", p=100, tid=1, n="worker")
    for k in range(20):
        rel = 1000 + k * 1000
        late = 400 if k == 7 else 0
        b.add(rel - 100, "th", p=100, tid=1, st="NANOSLEEP", pr=20)
        b.add(rel + late, "th", p=100, tid=1, st="RUNNING", pr=20)
        b.run(1, k, rel + late, 300)
    return b.trace()


def test_tracks_names_and_misses():
    tr = trace()
    rr = analyze(tr, parse(yaml.safe_load("version: 1\nsections:\n  loop: {period_us: 1000, deadline_us: 500}\n")))
    d = build(tr, rr)
    ev = d["traceEvents"]
    names = {(e["pid"], e.get("tid"), e["args"]["name"]) for e in ev if e["ph"] == "M" and "name" in e["args"]}
    assert (100, None, "app [100]") in names and (100, 1, "worker") in names and (0, 0, "CPU 0") in names
    secs = [e for e in ev if e.get("cat") == "kevlens" and e["ph"] == "X"]
    assert len(secs) == 20
    missed = [e for e in secs if e["name"].endswith("MISSED")]
    assert len(missed) == 1 and missed[0]["args"]["seq"] == 7
    states = [e for e in ev if e["ph"] == "X" and e["tid"] == 1_000_001]
    assert {e["name"] for e in states} == {"RUNNING", "NANOSLEEP"}


def test_slices_never_partially_overlap_on_a_track():
    ev = build(trace())["traceEvents"]
    tracks = defaultdict(list)
    for e in ev:
        if e["ph"] == "X":
            assert e["dur"] >= 0
            tracks[(e["pid"], e["tid"])].append((e["ts"], e["ts"] + e["dur"]))
    for spans in tracks.values():
        spans.sort()
        for (a0, a1), (b0, b1) in zip(spans, spans[1:]):
            assert b0 >= a1 - 1e-6 or b1 <= a1 + 1e-6


def test_cli(tmp_path):
    t = TraceBuilder().name(1, "loop").periodic(1, 10, 1000, 100).write(tmp_path / "r.jsonl")
    out = tmp_path / "r.perfetto.json"
    assert main(["perfetto", str(t), "-o", str(out)]) == 0
    assert json.loads(out.read_text())["otherData"]["source"] == "kevlens"
