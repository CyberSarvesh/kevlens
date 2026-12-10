"""Regression tests on a real QNX 8.0 capture (tests/golden/README.md).

Expected values were cross-checked against traceprinter and the program's
own measurements before being written here.
"""
from pathlib import Path

import pytest
import yaml

from kevlens.analysis import analyze
from kevlens.contracts import STARTER, parse
from kevlens.trace import load

GOLDEN = Path(__file__).parent / "golden" / "c002-healthy-loop.jsonl.gz"


@pytest.fixture(scope="module")
def tr():
    return load(GOLDEN)


@pytest.fixture(scope="module")
def rr(tr):
    return analyze(tr, parse(yaml.safe_load(STARTER)))


def test_trace_header_and_size(tr):
    assert tr.header.release == "8.0.0" and tr.header.cpus == 2
    assert tr.header.cycles_per_sec == 3_144_767_092
    assert len(tr.events) == 64_376
    assert tr.dropped == 0
    assert round(tr.duration_s, 3) == 5.998


def test_sections_are_attributed_to_the_program_that_printed_its_pid(tr, rr):
    (sr,) = rr.sections
    assert sr.name == "ctrl_loop"
    assert sr.section.threads == {(1323029, 1)}
    assert tr.process_name(1323029) == "healthy_loop"


def test_execution_times_match_the_programs_own_measurement(rr):
    s = rr.sections[0].stats["exec"]
    assert s.n == 2000
    # healthy_loop measured mean 436.6 us, max 854.9 us including two trace_logi calls.
    assert round(s.mean, 1) == 427.1
    assert round(s.max, 1) == 834.8


def test_contract_verdict_and_explanations(rr):
    sr = rr.sections[0]
    assert sr.status == "FAIL"
    assert len(sr.misses) == 8
    worst = sr.worst(1)[0]
    assert worst.seq == 387 and round(worst.response_us, 1) == 1604.9
    bd = sr.breakdowns[387]
    assert bd.cause == "late_wakeup" and round(bd.late_wakeup_us) == 801
    assert bd.ran_instead[0][0] == "procnto-smp-instr[1] clock_cpu_1" and bd.ran_instead[0][1] == 254
    assert sr.explanations[0] == "8 miss(es): 5 by long execution, 3 by late timer wake-up."


def test_early_starts_are_reported(rr):
    sec = rr.sections[0].section
    assert sec.early_starts == 19
    assert any("began before their release" in w for w in rr.warnings)


# ---- C-003: same program, now logging kevlens_release() marks --------------

GOLDEN_C003 = Path(__file__).parent / "golden" / "c003-healthy-loop-release-marks.jsonl.gz"


@pytest.fixture(scope="module")
def rr3():
    return analyze(load(GOLDEN_C003), parse(yaml.safe_load(STARTER)))


def test_c003_uses_exact_release_times(rr3):
    assert len(rr3.trace.events) == 91_483 and rr3.trace.dropped == 0
    sec = rr3.sections[0].section
    assert sec.release_source == "marks" and sec.unmarked == 0
    assert sec.threads == {(1859607, 1)}
    # Measured on CLOCK_MONOTONIC by the program itself: it never woke early.
    assert sec.early_starts == 0
    assert not any("inferred" in w for w in rr3.warnings)


def test_c003_numbers(rr3):
    sr = rr3.sections[0]
    # healthy_loop printed a self-measured mean execution of 315.2 us.
    assert round(sr.stats["exec"].mean, 1) == 314.7
    lat = sr.stats["start_latency"]
    assert (round(lat.min, 1), round(lat.p50, 1), round(lat.max, 1)) == (280.9, 426.6, 1423.8)
    assert len(sr.misses) == 94
    w = sr.worst(1)[0]
    assert w.seq == 754 and round(w.response_us, 1) == 1740.4
    assert sr.breakdowns[754].cause == "late_wakeup"
    assert sr.explanations[0] == ("94 miss(es): 92 by late timer wake-up, 1 by waiting for a CPU, "
                                  "1 by long execution.")
