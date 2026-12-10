"""Export a trace for the Perfetto UI (ui.perfetto.dev) or chrome://tracing.

Uses the Chrome JSON trace-event format, which Perfetto imports directly:
https://docs.google.com/document/d/1CvAClvFfyA5R-PhYUmn5OOQtYMH4h6I0nSsKchNAySU

Tracks:
* "CPUs" process: one track per CPU showing which thread ran;
* one process per QNX process, with per thread:
    - the thread's own track: kevlens sections (missed executions marked);
    - "<thread> state": the kernel thread state (RUNNING, READY, MUTEX, ...).
Times are microseconds since the start of the trace.
"""
from __future__ import annotations

import json

from .analysis import RunResult
from .trace import Trace

CPU_PID = 0
STATE_TID_OFFSET = 1_000_000
#: Perfetto colour names for states (the "cname" reserved palette).
STATE_COLOR = {"RUNNING": "thread_state_running", "READY": "thread_state_runnable",
               "NANOSLEEP": "thread_state_sleeping", "MUTEX": "thread_state_uninterruptible",
               "SEM": "thread_state_uninterruptible", "CONDVAR": "thread_state_iowait",
               "SEND": "thread_state_iowait", "REPLY": "thread_state_iowait",
               "RECEIVE": "thread_state_sleeping"}


def _meta(pid, tid, name, kind):
    d = {"ph": "M", "pid": pid, "name": kind, "args": {"name": name}}
    if tid is not None:
        d["tid"] = tid
    return d


def build(tr: Trace, rr: RunResult | None = None, states: bool = True) -> dict:
    ev: list[dict] = []
    t0 = tr.t_start
    us = lambda t: round(tr.us(t - t0), 3)

    ev.append(_meta(CPU_PID, None, "CPUs", "process_name"))
    ev.append({"ph": "M", "pid": CPU_PID, "name": "process_sort_index", "args": {"sort_index": -1}})
    for c in range(tr.header.cpus):
        ev.append(_meta(CPU_PID, c, f"CPU {c}", "thread_name"))

    # Per-CPU: who ran, from consecutive THRUNNING events.
    last: dict[int, tuple[int, tuple[int, int], int | None]] = {}
    for e in tr.events:
        if e["k"] == "th" and e["st"] == "RUNNING":
            c = e["c"]
            if c in last:
                t, key, pr = last[c]
                if e["t"] > t:
                    ev.append({"ph": "X", "pid": CPU_PID, "tid": c, "ts": us(t), "dur": us(e["t"]) - us(t),
                               "name": tr.thread_label(key), "args": {"prio": pr}})
            last[c] = (e["t"], (e["p"], e["tid"]), e.get("pr"))
    for c, (t, key, pr) in last.items():
        ev.append({"ph": "X", "pid": CPU_PID, "tid": c, "ts": us(t), "dur": us(tr.t_end) - us(t),
                   "name": tr.thread_label(key), "args": {"prio": pr}})

    seen_pids = set()
    segs = tr.segments()
    for key in sorted(segs):
        pid, tid = key
        if pid not in seen_pids:
            seen_pids.add(pid)
            ev.append(_meta(pid, None, f"{tr.process_name(pid)} [{pid}]", "process_name"))
        tname = tr.thread_names.get(key) or f"tid {tid}"
        ev.append(_meta(pid, tid, tname, "thread_name"))
        if not states:
            continue
        ev.append(_meta(pid, tid + STATE_TID_OFFSET, f"{tname} state", "thread_name"))
        for s in segs[key]:
            if s.end <= s.start:
                continue
            d = {"ph": "X", "pid": pid, "tid": tid + STATE_TID_OFFSET, "ts": us(s.start),
                 "dur": us(s.end) - us(s.start), "name": s.state, "args": {"prio": s.prio, "cpu": s.cpu}}
            if s.state in STATE_COLOR:
                d["cname"] = STATE_COLOR[s.state]
            ev.append(d)

    if rr is not None:
        for sr in rr.sections:
            for i in sr.section.instances:
                if not i.thread:
                    continue
                pid, tid = i.thread
                args = {"seq": i.seq, "exec_us": round(i.exec_us, 3)}
                if i.response_us is not None:
                    args["response_us"] = round(i.response_us, 3)
                if i.start_latency_us is not None:
                    args["start_latency_us"] = round(i.start_latency_us, 3)
                bd = sr.breakdowns.get(i.seq) if i.missed else None
                if bd:
                    args["cause"] = bd.cause
                d = {"ph": "X", "pid": pid, "tid": tid, "ts": us(i.begin), "dur": us(i.end) - us(i.begin),
                     "name": sr.name + (" MISSED" if i.missed else ""), "cat": "kevlens", "args": args}
                if i.missed:
                    d["cname"] = "terrible"
                    if i.release is not None:
                        ev.append({"ph": "i", "s": "t", "pid": pid, "tid": tid, "ts": us(i.release),
                                   "name": f"{sr.name} #{i.seq} released", "cat": "kevlens"})
                ev.append(d)
    else:
        for e in tr.kinds("kl_b", "kl_e"):
            if e.get("ctx"):
                pid, tid = e["ctx"]
                ev.append({"ph": "B" if e["k"] == "kl_b" else "E", "pid": pid, "tid": tid, "ts": us(e["t"]),
                           "name": tr.section_name(e["id"]), "cat": "kevlens"})

    for e in tr.kinds("kl_m"):
        if e.get("ctx"):
            pid, tid = e["ctx"]
            ev.append({"ph": "i", "s": "t", "pid": pid, "tid": tid, "ts": us(e["t"]),
                       "name": f"{tr.section_name(e['id'])} mark", "args": {"value": e["v"]}, "cat": "kevlens"})

    return {"traceEvents": ev, "displayTimeUnit": "ns",
            "otherData": {"source": "kevlens", "trace": tr.path, "qnx_release": tr.header.release,
                          "node": tr.header.nodename, "cycles_per_sec": tr.header.cycles_per_sec}}


def write(tr: Trace, path: str, rr: RunResult | None = None, states: bool = True) -> int:
    doc = build(tr, rr, states)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(doc, f, separators=(",", ":"))
    return len(doc["traceEvents"])
