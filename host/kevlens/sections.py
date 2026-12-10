"""Instrumented sections: pair begin/end marks and measure every execution.

Definitions (all in microseconds):

exec            end - begin of one execution.
period          begin of execution k+1 minus begin of execution k.
release         when execution k was *meant* to start. With a contract period
                P, releases lie on a grid ``anchor + seq * P``. The anchor is
                the 1st percentile of ``begin_k - seq_k * P`` (the minimum when
                there are fewer than 100 executions), so the least-delayed
                executions start at latency ~0. A plain minimum would let a
                single early wake-up shift every latency; on QEMU we saw two
                of 2000 executions start ~1.1 ms ahead of the grid the other
                1998 follow (TRACE_FINDINGS C-002). Executions that begin
                before their release are counted as ``early_starts``.
                Release-based latency counts a late wake-up once, where
                start-to-start periods would count it twice (once too long,
                once too short).
start_latency   begin - release.
response        end - release. Compared against the deadline.

Without a period, release is taken to be the begin, so response == exec.
Percentiles use the nearest-rank method on the sorted values.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

from .trace import ThreadKey, Trace


@dataclass
class Instance:
    seq: int
    begin: int                  # cycles
    end: int                    # cycles
    thread: ThreadKey | None
    exec_us: float
    release: int | None = None  # cycles
    start_latency_us: float | None = None
    response_us: float | None = None
    missed: bool = False


@dataclass
class Stat:
    n: int
    mean: float
    min: float
    p50: float
    p90: float
    p99: float
    p999: float
    max: float

    def get(self, name: str) -> float:
        return getattr(self, name)

    def as_dict(self) -> dict:
        return {k: round(getattr(self, k), 3) if k != "n" else self.n
                for k in ("n", "mean", "min", "p50", "p90", "p99", "p999", "max")}


def percentile(sorted_vals: list[float], q: float) -> float:
    """Nearest-rank percentile, q in (0, 100]."""
    if not sorted_vals:
        return math.nan
    rank = max(1, math.ceil(q / 100.0 * len(sorted_vals)))
    return sorted_vals[min(rank, len(sorted_vals)) - 1]


def stat(values: list[float]) -> Stat | None:
    if not values:
        return None
    v = sorted(values)
    return Stat(len(v), sum(v) / len(v), v[0], percentile(v, 50), percentile(v, 90),
                percentile(v, 99), percentile(v, 99.9), v[-1])


@dataclass
class Section:
    sid: int
    name: str
    instances: list[Instance] = field(default_factory=list)
    unmatched_begins: int = 0
    unmatched_ends: int = 0
    threads: set = field(default_factory=set)
    period_us: float | None = None
    observed_period_us: float | None = None
    early_starts: int = 0
    max_early_us: float = 0.0

    def values(self, metric: str) -> list[float]:
        if metric == "exec":
            return [i.exec_us for i in self.instances]
        if metric == "start_latency":
            return [i.start_latency_us for i in self.instances if i.start_latency_us is not None]
        if metric == "response":
            return [i.response_us for i in self.instances if i.response_us is not None]
        if metric == "period":
            b = sorted(i.begin for i in self.instances)
            return [(y - x) for x, y in zip(b, b[1:])]  # cycles; converted by caller
        raise ValueError(metric)


def collect(tr: Trace) -> dict[int, Section]:
    """Pair kevlens begin/end marks per (section, sequence number)."""
    secs: dict[int, Section] = {}
    open_: dict[tuple[int, int], dict] = {}
    for e in tr.kinds("kl_b", "kl_e"):
        sid = e["id"]
        sec = secs.setdefault(sid, Section(sid, tr.section_name(sid)))
        key = (sid, e["seq"])
        if e["k"] == "kl_b":
            if key in open_:
                sec.unmatched_begins += 1  # begun twice without an end
            open_[key] = e
        else:
            b = open_.pop(key, None)
            if b is None:
                sec.unmatched_ends += 1     # trace started mid-execution
                continue
            sec.instances.append(Instance(e["seq"], b["t"], e["t"], b.get("ctx"),
                                          tr.us(e["t"] - b["t"])))
            if b.get("ctx"):
                sec.threads.add(b["ctx"])
    for (sid, _), _b in open_.items():
        secs[sid].unmatched_begins += 1     # trace ended mid-execution
    for sec in secs.values():
        sec.instances.sort(key=lambda i: i.begin)
        p = sec.values("period")
        if p:
            sec.observed_period_us = tr.us(sorted(p)[len(p) // 2])
    return secs


def apply_period(tr: Trace, sec: Section, period_us: float, deadline_us: float | None) -> None:
    """Derive release, start latency and response for every execution."""
    sec.period_us = period_us
    if not sec.instances:
        return
    P = period_us * tr.header.cycles_per_sec / 1e6
    offsets = sorted(i.begin - i.seq * P for i in sec.instances)
    anchor = offsets[0] if len(offsets) < 100 else percentile(offsets, 1)
    for i in sec.instances:
        rel = anchor + i.seq * P
        i.release = round(rel)
        i.start_latency_us = tr.us(i.begin - rel)
        i.response_us = tr.us(i.end - rel)
        if i.start_latency_us < 0:
            sec.early_starts += 1
            sec.max_early_us = max(sec.max_early_us, -i.start_latency_us)
        if deadline_us is not None:
            i.missed = i.response_us > deadline_us


def apply_no_period(sec: Section, deadline_us: float | None) -> None:
    """Without a period the release is the begin: response == exec."""
    for i in sec.instances:
        i.release = i.begin
        i.start_latency_us = None
        i.response_us = i.exec_us
        if deadline_us is not None:
            i.missed = i.exec_us > deadline_us
