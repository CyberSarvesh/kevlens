"""Golden traces of scenarios 2-5 and 7 (tests/golden/README.md).

Each was captured on the QEMU x86_64 target with its scenario's program,
and its export was checked event for event against traceprinter
(tools/check-export.py) or, for C-007, against the program's own
measurement. The assertions pin the verdict and the explanation each
scenario exists to demonstrate.
"""
from functools import lru_cache
from pathlib import Path

import pytest

from kevlens.analysis import analyze
from kevlens.contracts import load as load_contracts
from kevlens.diff import compare
from kevlens.trace import load

ROOT = Path(__file__).parent.parent
GOLDEN = ROOT / "tests" / "golden"


@lru_cache(maxsize=None)
def run(name: str, scenario: str):
    tr = load(GOLDEN / f"{name}.jsonl.gz")
    assert tr.dropped == 0
    return analyze(tr, load_contracts(ROOT / "scenarios" / scenario / "kevlens.yaml"))


def section(rr, name):
    return next(s for s in rr.sections if s.name == name)


# ---- scenario 4: priority inversion -------------------------------------

def test_c004_without_inheritance_is_an_unbounded_inversion():
    rr = run("c004-prio-inversion-none", "04-priority-inversion")
    assert not rr.passed and len(rr.trace.events) == 33_711
    hi = section(rr, "high_ctrl")
    assert hi.status == "FAIL" and len(hi.misses) == 216
    assert hi.explanations[0] == "216 miss(es): 216 by priority inversion."
    text = hi.explanations[1]
    assert text.startswith("#194 (19027 µs)")
    assert "mutex 0x13c56c2050 (protocol none) held by prio_inversion[2555927] low (prio 10)" in text
    assert "PRIORITY INVERSION: prio_inversion[2555927] med (prio 20) ran 11512 µs" in text
    (pi,) = [c for c in rr.trace_checks if c.key == "priority_inversion"]
    assert not pi.passed and rr.inversions.count == 227


def test_c004_with_inheritance_passes_and_shows_the_boost():
    rr = run("c004-prio-inversion-inherit", "04-priority-inversion")
    assert rr.passed and rr.inversions.count == 0
    hi = section(rr, "high_ctrl")
    assert round(hi.stats["response"].max, 1) == 5872.3
    boosted = [w for w in rr.waits if w.kind == "mutex" and w.waiter == (2678807, 3)]
    assert boosted and all(w.protocol == "inherit" for w in boosted)
    assert max(w.boosted_to or 0 for w in boosted) == 30


# ---- scenarios 2 and 3: overload and preemption -------------------------

def test_c005_overload_is_blamed_on_execution_time():
    rr = run("c005-overload", "02-overload")
    sr = section(rr, "ctrl_loop")
    assert sr.status == "FAIL" and len(sr.misses) == 101
    assert sr.explanations[0] == "101 miss(es): 89 by long execution, 12 by late timer wake-up."
    assert len(section(rr, "batch").section.instances) == 50


def test_c005_preemption_names_the_telemetry_thread():
    rr = run("c005-preemption", "03-preemption")
    sr = section(rr, "ctrl_500hz")
    assert sr.status == "FAIL" and len(sr.misses) == 124
    assert sr.explanations[0].startswith("124 miss(es): 97 by waiting for a CPU")
    named = [bd for bd in sr.breakdowns.values() if bd.cause == "cpu_wait" and bd.ran_instead]
    assert named and all(r[0] == "preemption[4288535] telemetry" and r[1] == 40
                         for bd in named for r in bd.ran_instead[:1])


# ---- scenario 5: message-passing chain ----------------------------------

def test_c006_default_channels_pass():
    rr = run("c006-msg-chain-inherit", "05-message-chain")
    assert rr.passed and rr.inversions.count == 0


def test_c006_fixed_priority_server_is_an_inversion_through_two_hops():
    rr = run("c006-msg-chain-fixed", "05-message-chain")
    assert not rr.passed
    sr = section(rr, "ctrl_request")
    assert len(sr.misses) == 17 and sr.explanations[0] == "17 miss(es): 17 by priority inversion."
    text = sr.explanations[1]
    assert "held by msg_chain[4677655] gateway (prio 30), which waited for msg_chain[4677655] worker (prio 10)" in text
    assert "msg_chain[4677655] hog (prio 20) ran 19269 µs" in text


# ---- scenario 7 and the clock tick ---------------------------------------

@pytest.mark.parametrize("name, own_mean", [
    ("c007-healthy-loop-base", 353.9),
    ("c007-healthy-loop-base-again", 355.8),
    ("c007-healthy-loop-w450", 600.2),
])
def test_c007_execution_matches_the_programs_own_measurement(name, own_mean):
    sr = section(run(name, "07-regression"), "ctrl_loop")
    assert abs(sr.stats["exec"].mean - own_mean) < 1.0


def test_c007_tick_phase_explains_the_start_latency_difference():
    a = section(run("c007-healthy-loop-base", "07-regression"), "ctrl_loop").stats
    b = section(run("c007-healthy-loop-base-again", "07-regression"), "ctrl_loop").stats
    assert round(b["start_latency"].p50 - a["start_latency"].p50) == 400
    assert round(b["tick_wait"].p50 - a["tick_wait"].p50) == 402
    assert abs(b["after_tick"].p50 - a["after_tick"].p50) < 2


def test_c007_diff_flags_the_slower_build_only():
    base = run("c007-healthy-loop-base", "07-regression")
    again = run("c007-healthy-loop-base-again", "07-regression")
    slower = run("c007-healthy-loop-w450", "07-regression")
    assert not compare(base, again).regressed
    res = compare(base, slower, control=again)
    (sd,) = res.sections
    assert res.regressed
    assert sd.reasons[0] == "execution time p50 352.6 µs → 542.3 µs (+189.7 µs, +54%)"
    assert "median execution time grew by 189.7 µs: the code itself is slower" in sd.notes


# ---- scenario 8: tick timer against high-resolution timer -----------------

@pytest.mark.parametrize("name, misses, causes, start_p50", [
    ("c010-timer-tick", 1914, "1914 by late timer wake-up.", 788),
    ("c010-timer-highres", 52, "37 by late timer wake-up, 13 by long execution, 2 by waiting for a CPU.", 215),
])
def test_c010_high_resolution_timer_removes_most_late_wakeups(name, misses, causes, start_p50):
    rr = run(name, "08-timer-resolution")
    assert not rr.passed
    sr = section(rr, "ctrl_loop")
    assert len(sr.misses) == misses and sr.explanations[0] == f"{misses} miss(es): {causes}"
    assert round(sr.stats["start_latency"].p50) == start_p50
