from collections import Counter

import pytest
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


def test_timeline_long_windows_match_the_direct_walk():
    """The prefix-sum path for long windows gives the same answer as walking runs."""
    import random

    from kevlens.explain import CpuTimeline

    rnd = random.Random(7)
    b = TraceBuilder(pid=100, tid=1, name="app")
    t = 0.0
    for _ in range(3000):
        t += rnd.uniform(1, 50)
        b.add(t, "th", c=rnd.randrange(2), p=100, tid=rnd.randrange(1, 6), st="RUNNING", pr=rnd.choice([10, 20]))
    tr = b.trace()
    tl = CpuTimeline(tr)
    for _ in range(40):
        a = int(rnd.uniform(0, t) * 1000)
        z = a + int(rnd.uniform(0, t / 2) * 1000)
        fast = tl.overlap(a, z, cpus=[0])
        slow = Counter()
        runs = tl.per[0]
        for i, (s, key, prio) in enumerate(runs):
            e = runs[i + 1][0] if i + 1 < len(runs) else tr.t_end
            d = min(e, z) - max(s, a)
            if d > 0:
                slow[(key, prio)] += d
        assert dict(fast) == dict(slow)


def test_only_the_worst_misses_get_the_costly_detail(monkeypatch):
    import kevlens.explain as ex

    monkeypatch.setattr(ex, "DETAILED_MISSES", 2)
    b = TraceBuilder()
    b.name(1, "loop").periodic(1, 10, 2000, 100, marks=True, long={3: 900, 5: 800, 7: 700, 8: 600})
    c = parse(yaml.safe_load("version: 1\nsections:\n  loop: {deadline_us: 550}\n"))
    sr = analyze(b.trace(), c).sections[0]
    assert len(sr.breakdowns) == 4
    detailed = {seq for seq, bd in sr.breakdowns.items() if bd.detailed}
    assert detailed >= {3, 5}
    assert all(bd.cause for bd in sr.breakdowns.values())


@pytest.mark.parametrize("waker, cause", [("clock", "late_wakeup"), ("other", "blocked:RECEIVE")])
def test_pulse_driven_loop_woken_late(waker, cause):
    # blocked in MsgReceivePulse at the release: a late timer only if the
    # clock thread is what woke it
    b = TraceBuilder().name(1, "loop")
    b.add(0, "tn", p=1, tid=5, n="clock_cpu_0")
    b.add(500, "th", p=100, tid=1, st="RECEIVE", pr=20)
    waking = {"p": 1, "tid": 5} if waker == "clock" else {"p": 200, "tid": 1}
    b.add(1890, "th", st="RUNNING", pr=254, po=1, **waking)
    b.add(1900, "th", p=100, tid=1, st="READY", pr=20)
    b.add(1910, "th", st="READY", pr=254, **waking)
    b.add(1920, "th", p=100, tid=1, st="RUNNING", pr=20, po=1)
    b.release(1, 0, 1000, 1925).run(1, 0, 1930, 100)
    bd = analyze(b.trace(), C).sections[0].breakdowns[0]
    assert bd.cause == cause
