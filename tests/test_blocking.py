"""Mutex and message-passing waits, priority inversion and inheritance."""
import pytest
import yaml

from kevlens.analysis import analyze
from kevlens.blocking import describe_wait, find_waits
from kevlens.contracts import parse
from kevlens.errors import ContractError
from synth import TraceBuilder

PID = 0x217017
HIGH, MED, LOW = (PID, 3), (PID, 4), (PID, 2)
PRIONONE = 0x10000000
NONREC = 0x80000000


def owner_word(key, waiting=True):
    return (0x80000000 if waiting else 0) | ((key[0] & 0x7FFF) << 16) | key[1]


def th(b, t, key, st, pr):
    b.add(t, "th", c=0, p=key[0], tid=key[1], st=st, pr=pr)


def frame(inherit: bool, med_runs: bool = True):
    """low holds the lock from 0; high blocks at 100; med (if any) runs 200..900;
    low unlocks at 1000 (or 300 with inheritance); high finishes 100 us later."""
    b = TraceBuilder(pid=PID, tid=2, name="prio_inversion")
    for key, n in ((LOW, "low"), (HIGH, "high"), (MED, "med")):
        b.add(0, "tn", p=key[0], tid=key[1], n=n)
    b.name(1, "high_ctrl")
    th(b, 0, LOW, "RUNNING", 10)
    th(b, 100, HIGH, "RUNNING", 30)
    b.release(1, 0, 100, 100).add(100, "kl_b", id=1, seq=0)
    b.add(101, "ke", c=0, n=80, name="SYNC_MUTEX_LOCK", b64=1,
          w=[0x2050, 0x13, NONREC | (0 if inherit else PRIONONE), owner_word(LOW)])
    if inherit:
        th(b, 102, LOW, "READY", 30)
        th(b, 102, HIGH, "MUTEX", 30)
        th(b, 102, LOW, "RUNNING", 30)
        unlock = 300
    else:
        th(b, 102, HIGH, "MUTEX", 30)
        th(b, 102, LOW, "RUNNING", 10)
        if med_runs:
            th(b, 200, LOW, "READY", 10)
            th(b, 200, MED, "RUNNING", 20)
            th(b, 900, MED, "NANOSLEEP", 20)
            th(b, 900, LOW, "RUNNING", 10)
        unlock = 1000
    th(b, unlock, HIGH, "READY", 30)
    th(b, unlock + 1, LOW, "READY", 10)
    th(b, unlock + 1, HIGH, "RUNNING", 30)
    b.add(unlock + 100, "kl_e", id=1, seq=0)
    th(b, unlock + 101, HIGH, "NANOSLEEP", 30)
    th(b, unlock + 101, LOW, "RUNNING", 10)
    return b


C = parse(yaml.safe_load(
    "version: 1\npriority_inversion: {max_us: 50}\nsections:\n  high_ctrl: {deadline_us: 500}\n"))


def test_mutex_wait_owner_and_protocol_are_decoded():
    (w,) = [w for w in find_waits(frame(False).trace()) if w.kind == "mutex"]
    assert w.waiter == HIGH and w.holder == LOW
    assert w.obj == "0x1300002050" and w.protocol == "none"
    assert w.waiter_prio == 30


def test_inversion_is_detected_and_explained():
    rr = analyze(frame(False).trace(), C)
    (w,) = [w for w in rr.waits if w.kind == "mutex"]
    assert w.is_inversion and w.culprits[0][0] == MED and w.culprits[0][1] == 20
    assert round(rr.trace.us(w.inverted)) == 700
    sr = rr.sections[0]
    assert sr.breakdowns[0].cause == "priority_inversion"
    text = sr.explanations[1]
    assert "held by prio_inversion[2191383] low (prio 10)" in text
    assert "PRIORITY INVERSION: prio_inversion[2191383] med (prio 20) ran 700 µs" in text
    (pi,) = [c for c in rr.trace_checks if c.key == "priority_inversion"]
    assert not pi.passed and not rr.passed


def test_inheritance_is_shown_and_is_not_an_inversion():
    rr = analyze(frame(True).trace(), C)
    (w,) = [w for w in rr.waits if w.kind == "mutex"]
    assert w.protocol == "inherit" and not w.is_inversion and w.boosted_to == 30
    (pi,) = [c for c in rr.trace_checks if c.key == "priority_inversion"]
    assert pi.passed and rr.passed


def test_blocking_without_preemption_is_not_an_inversion():
    rr = analyze(frame(False, med_runs=False).trace(), C)
    (w,) = [w for w in rr.waits if w.kind == "mutex"]
    assert not w.is_inversion and round(rr.trace.us(w.holder_running)) == 898


def test_unresolvable_owner_is_left_unknown():
    b = frame(False)
    b.add(0, "th", c=1, p=PID + 0x8000, tid=2, st="RUNNING", pr=5)   # same low 15 pid bits, same tid
    (w,) = [w for w in find_waits(b.trace()) if w.kind == "mutex"]
    assert w.holder is None


def test_message_passing_wait_names_the_receiving_server_thread():
    b = TraceBuilder(pid=500, tid=1, name="client")
    b.add(0, "pc", pp=1, p=600, n="/usr/bin/server")
    th(b, 0, (600, 1), "RECEIVE", 15)
    th(b, 10, (500, 1), "RUNNING", 20)
    b.add(11, "sm", c=0, rcvid=7, p=600)
    th(b, 12, (500, 1), "SEND", 20)
    th(b, 12, (600, 1), "RUNNING", 20)
    b.add(13, "rm", c=0, rcvid=7, p=500)
    th(b, 13, (500, 1), "REPLY", 20)
    th(b, 400, (600, 1), "RECEIVE", 15)
    th(b, 400, (500, 1), "READY", 20)
    waits = find_waits(b.trace())
    kinds = [(w.kind, w.holder) for w in waits if w.waiter == (500, 1)]
    assert ("reply", (600, 1)) in kinds


@pytest.mark.parametrize("text", [
    "version: 1\npriority_inversion: 5\nsections: {}",
    "version: 1\npriority_inversion: {max: 5}",
])
def test_priority_inversion_rule_is_validated(text):
    with pytest.raises(ContractError, match="priority_inversion"):
        parse(yaml.safe_load(text))


def test_priority_inversion_rule_alone_is_a_valid_contract():
    c = parse(yaml.safe_load("version: 1\npriority_inversion: {max_us: 0}\n"))
    assert c.priority_inversion_max_us == 0 and c.sections == []


def test_reports_include_inversions():
    import json

    from kevlens.report_html import render
    from kevlens.report_machine import to_dict

    rr = analyze(frame(False).trace(), C)
    d = json.loads(json.dumps(to_dict(rr)))
    pi = d["priority_inversion"]
    assert pi["count"] == 1 and pi["worst"][0]["holder"].endswith("low")
    assert pi["worst"][0]["ran_instead"][0]["prio"] == 20
    assert "Priority inversion" in render(rr)


def chain(fixed: bool):
    """client -> gateway -> worker; with a fixed-priority worker channel the
    prio 20 hog preempts the prio 10 worker for 750 us."""
    P = 500
    CL, GW, WK, HOG = (P, 1), (P, 3), (P, 2), (P, 4)
    b = TraceBuilder(pid=P, tid=1, name="msg_chain")
    for key, n in ((CL, "client"), (GW, "gateway"), (WK, "worker"), (HOG, "hog")):
        b.add(0, "tn", p=P, tid=key[1], n=n)
    th(b, 1, WK, "RUNNING", 10)
    b.add(5, "rm", c=0, rcvid=1, p=P)          # an older message with the same rcvid
    th(b, 6, WK, "RECEIVE", 10)
    th(b, 6, GW, "RECEIVE", 15)
    th(b, 10, CL, "RUNNING", 30)
    b.add(10, "sm", c=0, rcvid=1, p=P)
    th(b, 11, CL, "REPLY", 30)
    th(b, 11, GW, "RUNNING", 30)
    b.add(12, "rm", c=0, rcvid=1, p=P)
    b.add(50, "sm", c=0, rcvid=9, p=P)
    th(b, 51, WK, "READY", 10 if fixed else 30)
    th(b, 51, GW, "REPLY", 30)
    if fixed:
        th(b, 51, HOG, "RUNNING", 20)
        th(b, 801, HOG, "NANOSLEEP", 20)
        th(b, 801, WK, "RUNNING", 10)
        done = 900
    else:
        th(b, 51, WK, "RUNNING", 30)
        done = 150
    b.add(done - 98, "rm", c=0, rcvid=9, p=P) if not fixed else b.add(802, "rm", c=0, rcvid=9, p=P)
    th(b, done, GW, "READY", 30)
    th(b, done, WK, "RECEIVE", 10)
    th(b, done, GW, "RUNNING", 30)
    th(b, done + 5, CL, "READY", 30)
    th(b, done + 6, GW, "RECEIVE", 30)
    th(b, done + 6, CL, "RUNNING", 30)
    th(b, done + 10, CL, "NANOSLEEP", 30)
    return b, CL, GW, WK, HOG


def test_reply_holder_is_matched_by_time_when_rcvids_are_reused():
    b, CL, GW, WK, _ = chain(True)
    (w,) = [w for w in find_waits(b.trace()) if w.waiter == CL]
    assert w.kind == "reply" and w.holder == GW


def test_blocking_chain_is_followed_to_the_preempted_worker():
    b, CL, GW, WK, HOG = chain(True)
    rr = analyze(b.trace(), parse(yaml.safe_load("version: 1\npriority_inversion: {max_us: 100}\n")))
    (w,) = [w for w in rr.waits if w.waiter == CL]
    assert w.chain == [WK]
    assert w.culprits[0][:2] == (HOG, 20) and round(rr.trace.us(w.inverted)) == 750
    text = describe_wait(rr.trace, w)
    assert "held by msg_chain[500] gateway" in text and "which waited for msg_chain[500] worker (prio 10)" in text
    assert "were ready but preempted" in text and "hog (prio 20) ran 750 µs" in text
    assert not rr.passed


def test_chain_with_inheritance_has_no_inversion():
    b, CL, *_ = chain(False)
    rr = analyze(b.trace(), parse(yaml.safe_load("version: 1\npriority_inversion: {max_us: 0}\n")))
    (w,) = [w for w in rr.waits if w.waiter == CL]
    assert not w.is_inversion and rr.passed


def test_send_wait_holder_is_the_server_that_then_receives():
    """Server busy: the client is SEND-blocked until the server receives, and
    the server's rm is logged just after the client moves to REPLY."""
    b = TraceBuilder(pid=500, tid=1, name="client")
    th(b, 0, (600, 1), "RUNNING", 15)
    th(b, 10, (500, 1), "RUNNING", 20)
    b.add(11, "sm", c=0, rcvid=4, p=600)
    th(b, 12, (500, 1), "SEND", 20)
    th(b, 12, (600, 1), "RUNNING", 20)
    th(b, 300, (500, 1), "REPLY", 20)       # server calls MsgReceive ...
    b.add(301, "rm", c=0, rcvid=4, p=500)   # ... and logs the receive after
    th(b, 600, (500, 1), "READY", 20)
    waits = {w.kind: w for w in find_waits(b.trace()) if w.waiter == (500, 1)}
    assert waits["send"].holder == (600, 1) and waits["reply"].holder == (600, 1)
