"""Contracts on threads of programs without kevlens.h (threads.py)."""
import json
from pathlib import Path

import pytest

from kevlens import SCHEMA
from kevlens.analysis import analyze
from kevlens.contracts import parse
from kevlens.errors import ContractError
from kevlens.trace import load

GOLDEN = Path(__file__).parent / "golden"
HEADER = {"k": "header", "schema": SCHEMA, "cycles_per_sec": 1_000_000, "cpus": 1}  # 1 cycle = 1 µs


def state(t, st, tid=2, p=5):
    return {"t": t, "c": 0, "k": "th", "p": p, "tid": tid, "st": st, "pr": 10}


def trace(tmp_path, events):
    head = [{"t": 0, "c": 0, "k": "pc", "p": 5, "n": "/bin/app"},
            {"t": 0, "c": 0, "k": "tn", "p": 5, "tid": 2, "n": "ctl"}]
    path = tmp_path / "t.jsonl"
    path.write_text("".join(json.dumps(x) + "\n" for x in [HEADER, *head, *events]))
    return load(path)


def contract(**over):
    return parse({"version": 1, "threads": {"app/ctl": {"deadline_us": 100, **over}}})


def job(wake, run, sleep):
    return [state(wake, "READY"), state(run, "RUNNING"), state(sleep, "NANOSLEEP")]


def test_a_job_runs_from_wake_up_to_the_next_sleep(tmp_path):
    ev = [state(0, "RUNNING"), state(10, "NANOSLEEP"), *job(100, 105, 150),
          state(200, "READY"), state(202, "RUNNING"), state(210, "MUTEX"),   # a wait inside the job
          state(320, "READY"), state(321, "RUNNING"), state(330, "NANOSLEEP"),
          state(400, "NANOSLEEP", tid=3)]
    sr = analyze(trace(tmp_path, ev), contract()).sections[0]
    first, second = sr.section.instances         # the part before the first sleep is not a job
    assert (first.response_us, first.start_latency_us, first.exec_us, first.missed) == (50, 5, 45, False)
    assert (second.response_us, second.missed) == (130, True)
    assert sr.status == "FAIL" and "MUTEX" in "".join(sr.explanations)


def test_a_thread_that_never_goes_back_to_sleep_fails(tmp_path):
    ev = [state(0, "NANOSLEEP"), *job(100, 101, 120), state(200, "READY"), state(201, "RUNNING"),
          state(5000, "RUNNING", tid=3)]
    r = analyze(trace(tmp_path, ev), contract())
    assert not r.passed and r.sections[0].hung == [(1, 4800.0)]


def test_a_thread_that_exits_is_not_hung(tmp_path):
    ev = [state(0, "NANOSLEEP"), *job(100, 101, 120), state(200, "RUNNING"), state(210, "DEAD"),
          state(5000, "RUNNING", tid=3)]
    r = analyze(trace(tmp_path, ev), contract())
    assert r.passed and len(r.sections[0].section.instances) == 1


def test_idle_can_be_another_state(tmp_path):
    ev = [state(0, "RECEIVE"), state(100, "READY"), state(101, "RUNNING"), state(130, "RECEIVE"),
          state(400, "RUNNING", tid=3)]
    r = analyze(trace(tmp_path, ev), contract(idle="RECEIVE"))
    assert r.passed and r.sections[0].section.instances[0].response_us == 30
    r = analyze(trace(tmp_path, ev), contract())                 # default: NANOSLEEP
    assert not r.passed and "RECEIVE" in r.sections[0].checks[0].detail


def test_a_missing_thread_lists_the_ones_seen(tmp_path):
    r = analyze(trace(tmp_path, [state(0, "RUNNING"), state(9, "NANOSLEEP")]),
                parse({"version": 1, "threads": {"app/nope": {}}}))
    assert not r.passed
    assert "app/ctl" in r.sections[0].checks[0].detail


def test_two_threads_of_one_name_are_an_error(tmp_path):
    ev = [{"t": 0, "c": 0, "k": "pc", "p": 6, "n": "/bin/app"},
          {"t": 0, "c": 0, "k": "tn", "p": 6, "tid": 2, "n": "ctl"},
          state(1, "RUNNING"), state(2, "RUNNING", p=6)]
    with pytest.raises(ContractError, match="matches 2 threads"):
        analyze(trace(tmp_path, ev), contract())


@pytest.mark.parametrize("name, body", [
    ("ctl", {}),                                  # no process
    ("app/ctl", {"idle": "RUNNING"}),             # not a waiting state
    ("app/ctl", {"period_us": 1000}),
    ("app/ctl", {"max_after_tick_us": 10}),
])
def test_thread_contract_mistakes(name, body):
    with pytest.raises(ContractError):
        parse({"version": 1, "threads": {name: body}})


@pytest.mark.parametrize("run", ["none", "inherit"])
def test_thread_jobs_agree_with_the_instrumented_sections(run):
    """Real capture C-004: the same thread measured with and without its marks."""
    tr = load(GOLDEN / f"c004-prio-inversion-{run}.jsonl.gz")
    r = analyze(tr, parse({"version": 1, "sections": {"high_ctrl": {"deadline_us": 7000}},
                           "threads": {"prio_inversion/high": {"deadline_us": 7000}}}))
    by = {s.name: s for s in r.sections}
    marks, jobs = by["high_ctrl"].section.instances, by["prio_inversion/high"].section.instances
    inside = [[m for m in marks if j.begin <= m.begin and m.end <= j.end] for j in jobs]
    assert sum(map(len, inside)) == 249           # the last one ends with the thread exiting
    merged = sum(len(g) == 2 for g in inside)     # overruns: no sleep between two jobs
    assert (len(jobs), merged) == {"none": (236, 13), "inherit": (249, 0)}[run]
    gaps = sorted(tr.us(j.end - g[0].end) for j, g in zip(jobs, inside) if len(g) == 1)
    assert gaps[len(gaps) // 2] < 50 and gaps[-1] < 600
    assert by["prio_inversion/high"].passed == (run == "inherit")
