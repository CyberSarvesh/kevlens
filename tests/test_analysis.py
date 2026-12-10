import math

import yaml

from kevlens.analysis import analyze
from kevlens.contracts import parse
from kevlens.sections import collect, percentile, stat
from synth import TraceBuilder


def contracts(text: str):
    return parse(yaml.safe_load("version: 1\nsections:\n" + text))


def check(sr, key):
    return next(c for c in sr.checks if c.key == key)


def test_percentile_nearest_rank():
    v = list(range(1, 101))
    assert percentile(v, 50) == 50
    assert percentile(v, 99) == 99
    assert percentile(v, 100) == 100
    assert percentile([7], 99) == 7
    assert math.isnan(percentile([], 50))
    s = stat([3.0, 1.0, 2.0])
    assert (s.min, s.p50, s.max, s.mean) == (1.0, 2.0, 3.0, 2.0)


def test_exec_times_are_paired_by_sequence():
    tr = TraceBuilder().name(1, "loop").run(1, 0, 10, 5).run(1, 1, 30, 7).trace()
    sec = collect(tr)[1]
    assert sec.name == "loop"
    assert [round(i.exec_us, 3) for i in sec.instances] == [5, 7]
    assert sec.threads == {(100, 1)}


def test_unmatched_marks_at_trace_edges_are_counted_not_paired():
    b = TraceBuilder().name(1, "loop")
    b.add(5, "kl_e", id=1, seq=0)          # began before the capture
    b.run(1, 1, 10, 2)
    b.add(50, "kl_b", id=1, seq=2)         # still running when it ended
    sec = collect(b.trace())[1]
    assert len(sec.instances) == 1
    assert (sec.unmatched_begins, sec.unmatched_ends) == (1, 1)


def test_healthy_periodic_section_passes():
    tr = TraceBuilder().name(1, "loop").periodic(1, 200, 1000, 300).trace()
    rr = analyze(tr, contracts("  loop: {period_us: 1000, deadline_us: 500, max_start_latency_us: 10}"))
    (sr,) = rr.sections
    assert sr.status == "PASS" and rr.passed
    assert round(sr.stats["response"].max, 3) == 300
    assert round(sr.stats["start_latency"].max, 3) == 0


def test_late_release_counts_once_against_the_grid():
    # Execution 50 starts 400 us late. Start-to-start periods show it twice
    # (1400 then 600); release-based latency shows it once.
    tr = TraceBuilder().name(1, "loop").periodic(1, 200, 1000, 300, late={50: 400}).trace()
    rr = analyze(tr, contracts("  loop: {period_us: 1000, deadline_us: 600}"))
    (sr,) = rr.sections
    lat = [round(i.start_latency_us) for i in sr.section.instances]
    assert lat.count(400) == 1 and lat.count(0) == 199
    assert [i.seq for i in sr.misses] == [50]
    assert round(sr.stats["period"].max) == 1400 and round(sr.stats["period"].min) == 600
    d = check(sr, "deadline_us")
    assert not d.passed and round(d.measured) == 700 and "1 miss(es)" in d.detail


def test_allowed_misses():
    tr = TraceBuilder().name(1, "loop").periodic(1, 200, 1000, 300, long={3: 900, 9: 900}).trace()
    ok = analyze(tr, contracts("  loop: {period_us: 1000, deadline_us: 800, allowed_misses: 2}"))
    bad = analyze(tr, contracts("  loop: {period_us: 1000, deadline_us: 800, allowed_misses: 1}"))
    assert ok.passed and not bad.passed


def test_single_early_start_does_not_shift_every_latency():
    tr = TraceBuilder().name(1, "loop").periodic(1, 500, 1000, 100, late={7: -600}).trace()
    rr = analyze(tr, contracts("  loop: {period_us: 1000}"))
    (sr,) = rr.sections
    assert sr.section.early_starts == 1
    assert round(sr.stats["start_latency"].p50) == 0
    assert any("began before their release" in w for w in rr.warnings)


def test_percentile_limit():
    long = {k: 500 for k in range(0, 1000, 50)}   # 2% of executions take 500 us
    tr = TraceBuilder().name(1, "w").periodic(1, 1000, 1000, 100, long=long).trace()
    rr = analyze(tr, contracts("  w: {p90_exec_us: 150, p99_exec_us: 150}"))
    (sr,) = rr.sections
    assert check(sr, "p90_exec_us").passed
    assert not check(sr, "p99_exec_us").passed


def test_without_period_response_is_exec_time():
    tr = TraceBuilder().name(1, "job").run(1, 0, 10, 50).run(1, 1, 500, 120).trace()
    rr = analyze(tr, contracts("  job: {deadline_us: 100}"))
    (sr,) = rr.sections
    assert [i.seq for i in sr.misses] == [1]
    assert "start_latency" not in sr.stats


def test_contract_for_a_section_missing_from_the_trace_fails():
    tr = TraceBuilder().name(1, "loop").run(1, 0, 10, 5).trace()
    rr = analyze(tr, contracts("  loop: {max_exec_us: 10}\n  ghost: {max_exec_us: 10}"))
    ghost = next(s for s in rr.sections if s.name == "ghost")
    assert ghost.status == "FAIL" and "no section named 'ghost'" in ghost.checks[0].detail
    assert not rr.passed


def test_min_executions():
    tr = TraceBuilder().name(1, "loop").run(1, 0, 10, 5).trace()
    rr = analyze(tr, contracts("  loop: {min_executions: 2}"))
    assert not rr.passed


def test_dropped_events_fail_the_trace_unless_allowed():
    b = TraceBuilder().name(1, "loop").run(1, 0, 10, 5).add(20, "drop", n=12)
    assert not analyze(b.trace(), None).passed
    assert analyze(b.trace(), None, allow_drops=True).passed


def test_uncontracted_sections_are_reported_but_never_fail():
    tr = TraceBuilder().name(1, "loop").run(1, 0, 10, 5000).trace()
    rr = analyze(tr, None)
    assert rr.sections[0].status == "INFO" and rr.passed
