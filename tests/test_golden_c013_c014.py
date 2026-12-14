\
"""Real captures: a program without kevlens.h (C-013) and a priority-ceiling
mutex (C-014)."""
from pathlib import Path

from kevlens.analysis import analyze
from kevlens.blocking import describe_wait
from kevlens.contracts import load as load_contracts
from kevlens.contracts import parse
from kevlens.trace import load

ROOT = Path(__file__).parent.parent
GOLDEN = ROOT / "tests" / "golden"
CEILING = ROOT / "scenarios" / "09-priority-ceiling" / "kevlens.yaml"


def test_c013_a_program_without_kevlens_h_fails_its_thread_contract():
    tr = load(GOLDEN / "c013-bare-no-kevlens-h.jsonl.gz")
    assert not [e for e in tr.events if e["k"].startswith("kl_")]     # built with KEVLENS_DISABLE
    r = analyze(tr, parse({"version": 1, "priority_inversion": {"max_us": 1000},
                           "threads": {"prio_bare/high": {"deadline_us": 7000}}}))
    sr = r.sections[0]
    assert not r.passed
    assert (len(sr.section.instances), sr.miss_count) == (236, 201)
    assert "201 by priority inversion" in sr.explanations[0]
    assert "med (prio 20)" in r.trace_checks[-1].detail


def test_c014_the_ceiling_keeps_the_medium_thread_off_the_holder():
    r = analyze(load(GOLDEN / "c014-ceiling-on.jsonl.gz"), load_contracts(CEILING))
    assert r.passed and r.inversions.count == 0
    high = [w for w in r.waits if w.kind == "mutex" and r.trace.thread_names.get(w.waiter) == "high"]
    assert len(high) == 242
    assert {(w.protocol, w.boosted_to) for w in high} == {("ceiling", 30)}
    assert "at the ceiling priority 30" in describe_wait(r.trace, high[0])


def test_c014_the_same_program_without_protection_fails():
    r = analyze(load(GOLDEN / "c014-ceiling-none.jsonl.gz"), load_contracts(CEILING))
    hi = next(s for s in r.sections if s.name == "high_ctrl")
    assert not r.passed and hi.miss_count == 248
    assert "248 by priority inversion" in hi.explanations[0]
