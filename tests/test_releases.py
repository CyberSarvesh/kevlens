"""Where release times come from: kevlens_release() marks, or a period grid."""
import yaml

from kevlens.analysis import analyze
from kevlens.contracts import parse
from kevlens.sections import phase_segments
from synth import TraceBuilder


def contracts(text):
    return parse(yaml.safe_load("version: 1\nsections:\n" + text))


def test_marks_give_absolute_latency_that_a_grid_cannot():
    # Every wake-up is 150 us late, one is 450 us late. A grid sees only the
    # 300 us of jitter; marks see the real lateness.
    b = TraceBuilder().name(1, "loop").periodic(1, 200, 1000, 100, wake_us=150, late={9: 300}, marks=True)
    c = contracts("  loop: {period_us: 1000, deadline_us: 400}")
    sr = analyze(b.trace(), c).sections[0]
    assert sr.section.release_source == "marks"
    assert round(sr.stats["start_latency"].p50) == 150
    assert round(sr.stats["start_latency"].max) == 450
    assert [i.seq for i in sr.misses] == [9]

    tr = b.trace()
    tr.events = [e for e in tr.events if e["k"] != "kl_r"]
    g = analyze(tr, c)
    assert g.sections[0].section.release_source == "grid"
    assert round(g.sections[0].stats["start_latency"].max) == 300
    assert any("inferred from a 1000 µs grid" in w for w in g.warnings)


def test_marks_work_without_a_period():
    b = TraceBuilder().name(1, "job")
    b.release(1, 0, 100, 130).run(1, 0, 130, 50)
    b.release(1, 1, 5000, 5400).run(1, 1, 5400, 50)
    rr = analyze(b.trace(), contracts("  job: {max_start_latency_us: 100}"))
    sr = rr.sections[0]
    assert [round(i.start_latency_us) for i in sr.section.instances] == [30, 400]
    assert not rr.passed


def test_latency_limit_without_any_release_source_explains_itself():
    b = TraceBuilder().name(1, "job").run(1, 0, 10, 5)
    sr = analyze(b.trace(), contracts("  job: {max_start_latency_us: 100}")).sections[0]
    (lat,) = [c for c in sr.checks if c.key == "max_start_latency_us"]
    assert not lat.passed and "kevlens_release()" in lat.detail


def test_sequence_numbers_beyond_22_bits_still_match():
    seq = (1 << 22) + 5
    b = TraceBuilder().name(1, "loop").release(1, seq, 100, 120).run(1, seq, 120, 10)
    sr = analyze(b.trace(), contracts("  loop: {deadline_us: 100}")).sections[0]
    assert sr.section.release_source == "marks" and round(sr.section.instances[0].start_latency_us) == 20


def test_grid_rebases_after_a_lasting_phase_step_and_reports_it():
    # From execution 300 on, every release is 900 us later on the cycle clock.
    late = {k: 900 for k in range(300, 600)}
    b = TraceBuilder().name(1, "loop").periodic(1, 600, 2000, 100, late=late)
    rr = analyze(b.trace(), contracts("  loop: {period_us: 2000, deadline_us: 500}"))
    sec = rr.sections[0].section
    assert [(p.seq, round(p.shift_us)) for p in sec.phase_shifts] == [(300, 900)]
    assert rr.passed
    assert any("grid moved by +900 µs" in w for w in rr.warnings)


def test_isolated_late_starts_do_not_create_phase_steps():
    late = {k: 900 for k in range(10, 600, 40)}
    b = TraceBuilder().name(1, "loop").periodic(1, 600, 2000, 100, late=late)
    rr = analyze(b.trace(), contracts("  loop: {period_us: 2000, deadline_us: 500}"))
    assert rr.sections[0].section.phase_shifts == []
    assert len(rr.sections[0].misses) == len(late)


def test_phase_segments_short_input():
    assert phase_segments([0.0] * 10, threshold=1.0) == [0]
