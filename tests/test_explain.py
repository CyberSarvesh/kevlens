import yaml

from kevlens.analysis import analyze
from kevlens.contracts import parse
from synth import TraceBuilder

C = parse(yaml.safe_load("version: 1\nsections:\n  loop: {period_us: 1000, deadline_us: 500}\n"))
APP, HOG, IDLE = (100, 1), (200, 1), (1, 9)


def base():
    b = TraceBuilder()
    b.add(0, "pc", pp=0, p=1, n="procnto-smp-instr").add(0, "tn", p=1, tid=9, n="idle_cpu_0")
    b.add(0, "pc", pp=1, p=200, n="/usr/bin/hog")
    return b.name(1, "loop")


def th(b, t, key, st, pr=20, c=0):
    b.add(t, "th", c=c, p=key[0], tid=key[1], st=st, pr=pr)


def period(b, k, wake, start, exec_us, preempt=None):
    """One activation released at k*1000 us: sleep until wake, READY until start."""
    rel = k * 1000
    th(b, rel - 200, APP, "NANOSLEEP")
    th(b, rel - 200, IDLE, "RUNNING", pr=0)
    if preempt:
        th(b, wake - 1, HOG, "RUNNING", pr=preempt)
    th(b, wake, APP, "READY")
    th(b, start, APP, "RUNNING")
    b.run(1, k, start, exec_us)


def test_late_wakeup_is_the_cause():
    b = base()
    for k in range(1, 60):
        late = 450 if k == 30 else 0
        period(b, k, k * 1000 + late, k * 1000 + late, 100)
    rr = analyze(b.trace(), C)
    sr = rr.sections[0]
    (bd,) = sr.breakdowns.values()
    assert bd.seq == 30 and bd.cause == "late_wakeup"
    assert round(bd.late_wakeup_us) == 450
    assert "late timer wake-up" in sr.explanations[0]


def test_preemption_names_the_thread_that_ran():
    b = base()
    for k in range(1, 60):
        hog = k == 20
        start = k * 1000 + (420 if hog else 0)
        period(b, k, k * 1000, start, 100, preempt=50 if hog else None)
    rr = analyze(b.trace(), C)
    sr = rr.sections[0]
    (bd,) = sr.breakdowns.values()
    assert bd.cause == "cpu_wait" and round(bd.cpu_wait_us) == 420
    assert bd.ran_instead[0][0] == "hog[200] tid 1" and bd.ran_instead[0][1] == 50
    assert "hog[200] tid 1 (prio 50)" in sr.explanations[1]


def test_blocking_state_is_reported():
    # Execution 41 blocks on a mutex for 500 us in the middle.
    b2 = base()
    for k in range(1, 60):
        if k == 41:
            rel = k * 1000
            th(b2, rel - 200, APP, "NANOSLEEP")
            th(b2, rel, APP, "RUNNING")
            b2.add(rel, "kl_b", id=1, seq=k)
            th(b2, rel + 50, APP, "MUTEX")
            th(b2, rel + 550, APP, "RUNNING")
            b2.add(rel + 600, "kl_e", id=1, seq=k)
        else:
            period(b2, k, k * 1000, k * 1000, 100)
    rr = analyze(b2.trace(), C)
    (bd,) = rr.sections[0].breakdowns.values()
    assert bd.seq == 41 and bd.cause == "blocked:MUTEX" and round(bd.blocked_us["MUTEX"]) == 500
    assert "blocked 500 µs in MUTEX" in rr.sections[0].explanations[1]


def test_healthy_trace_has_no_explanations():
    b = base()
    for k in range(1, 60):
        period(b, k, k * 1000, k * 1000, 100)
    rr = analyze(b.trace(), C)
    assert rr.passed and not rr.sections[0].explanations
