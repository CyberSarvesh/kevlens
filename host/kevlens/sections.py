"""Instrumented sections: pair begin/end marks and measure every execution.

Definitions (all in microseconds):

exec            end - begin of one execution.
period          begin of execution k+1 minus begin of execution k.
release         when execution k was *meant* to start. If the program calls
                kevlens_release() (event kind ``kl_r``), the release is exact:
                ``t_mark - late_ns``, where late_ns is how late the thread
                was at the mark on CLOCK_MONOTONIC. This is the preferred
                source (``release_source == "marks"``). Otherwise, with a
                contract period
                P, releases lie on a grid ``anchor + seq * P``. The anchor is
                the 1st percentile of ``begin_k - seq_k * P`` (the minimum when
                there are fewer than 100 executions), so the least-delayed
                executions start at latency ~0. A plain minimum would let a
                single early wake-up shift every latency; on QEMU we saw two
                of 2000 executions start ~1.1 ms ahead of the grid the other
                1998 follow (TRACE_FINDINGS C-002). Executions that begin
                before their release are counted as ``early_starts``.
                The grid may step: on QEMU we saw every release after
                execution ~1300 move ~0.95 ms earlier against the cycle
                counter and stay there. Lasting steps are found from the
                rolling median of start offsets (``phase_segments``); each
                segment gets its own anchor and each step is reported as a
                ``PhaseShift``, so one clock step does not turn every
                execution before it into a miss.
                Release-based latency counts a late wake-up once, where
                start-to-start periods would count it twice (once too long,
                once too short).
start_latency   begin - release. Split by ticks.py into tick_wait (release
                to the clock tick that woke the thread) and after_tick.
response        end - release. Compared against the deadline.

Without a period, release is taken to be the begin, so response == exec.
Percentiles use the nearest-rank method on the sorted values.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

from .trace import ThreadKey, Trace


@dataclass
class PhaseShift:
    """From execution ``seq`` on, releases follow a grid moved by ``shift_us``."""

    seq: int
    t_s: float
    shift_us: float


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
    tick_wait_us: float | None = None    # release -> clock tick that woke the thread (ticks.py)
    after_tick_us: float | None = None   # that tick -> begin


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
    # rounded first: 99.9 / 100 * 1000 is 999.0000000000001, which would ceil to 1000
    rank = max(1, math.ceil(round(q * len(sorted_vals) / 100.0, 6)))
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
    phase_shifts: list["PhaseShift"] = field(default_factory=list)
    release_marks: dict[int, int] = field(default_factory=dict)  # seq22 -> release (cycles)
    release_source: str = "begin"   # "marks", "grid", "wake" (threads.py) or "begin"
    unmarked: int = 0               # executions without a release mark (marks mode)
    unfinished: list = field(default_factory=list)  # (seq, begin, thread) with no end

    @property
    def has_releases(self) -> bool:
        """Release times exist (marks, a grid or the wake-up), so response != exec."""
        return self.release_source in ("marks", "grid", "wake")

    def values(self, metric: str) -> list[float]:
        if metric == "exec":
            return [i.exec_us for i in self.instances]
        if metric == "start_latency":
            return [i.start_latency_us for i in self.instances if i.start_latency_us is not None]
        if metric == "response":
            return [i.response_us for i in self.instances if i.response_us is not None]
        if metric in ("tick_wait", "after_tick"):
            return [getattr(i, metric + "_us") for i in self.instances if getattr(i, metric + "_us") is not None]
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
    for (sid, seq), b in open_.items():
        secs[sid].unmatched_begins += 1     # trace ended mid-execution
        secs[sid].unfinished.append((seq, b["t"], b.get("ctx")))
    cps = tr.header.cycles_per_sec
    for e in tr.kinds("kl_r"):
        sec = secs.get(e["id"])
        if sec is not None:
            sec.release_marks[e["seq22"]] = e["t"] - round(e["late_ns"] * cps / 1e9)
    for sec in secs.values():
        sec.instances.sort(key=lambda i: i.begin)
        p = sec.values("period")
        if p:
            sec.observed_period_us = tr.us(sorted(p)[len(p) // 2])
    return secs


def rolling_median(v: list[float], w: int) -> list[float]:
    h = w // 2
    out = []
    for k in range(len(v)):
        win = sorted(v[max(0, k - h):k + h + 1])
        out.append(win[len(win) // 2])
    return out


def phase_segments(offs: list[float], threshold: float, w: int = 31, persist: int = 15) -> list[int]:
    """Start indices of runs of executions that share one release phase.

    A new segment starts where the rolling median of the start offsets moves
    by more than ``threshold`` and stays there for ``persist`` executions.
    Single late or early starts do not move a median, so they are measured
    against the grid rather than absorbed into it.
    """
    if len(offs) < w + persist:
        return [0]
    m = rolling_median(offs, w)
    bounds, level = [0], m[0]
    k = 0
    while k < len(m):
        if abs(m[k] - level) > threshold and all(
                abs(m[j] - level) > threshold for j in range(k, min(len(m), k + persist))):
            bounds.append(k)
            level = sorted(m[k:k + persist])[persist // 2]
            k += persist
            continue
        k += 1
    return bounds


SEQ22 = (1 << 22) - 1


def has_release_marks(sec: Section) -> bool:
    """Marks cover at least 90% of executions."""
    if not sec.instances or not sec.release_marks:
        return False
    hit = sum((i.seq & SEQ22) in sec.release_marks for i in sec.instances)
    return hit >= 0.9 * len(sec.instances)


def apply_releases(tr: Trace, sec: Section, period_us: float | None, deadline_us: float | None) -> None:
    """Choose the best release source and derive latency, response and misses."""
    if period_us:
        sec.period_us = period_us
    if has_release_marks(sec):
        apply_marks(tr, sec, deadline_us)
    elif period_us:
        apply_period(tr, sec, period_us, deadline_us)
    else:
        apply_no_period(sec, deadline_us)


def _finish(tr: Trace, sec: Section, i: Instance, rel: float, deadline_us: float | None) -> None:
    i.release = round(rel)
    i.start_latency_us = tr.us(i.begin - rel)
    i.response_us = tr.us(i.end - rel)
    if i.start_latency_us < 0:
        sec.early_starts += 1
        sec.max_early_us = max(sec.max_early_us, -i.start_latency_us)
    if deadline_us is not None:
        i.missed = i.response_us > deadline_us


def apply_marks(tr: Trace, sec: Section, deadline_us: float | None) -> None:
    sec.release_source = "marks"
    for i in sec.instances:
        rel = sec.release_marks.get(i.seq & SEQ22)
        if rel is None:
            sec.unmarked += 1
            i.release, i.start_latency_us, i.response_us = i.begin, None, i.exec_us
            i.missed = deadline_us is not None and i.exec_us > deadline_us
            continue
        _finish(tr, sec, i, rel, deadline_us)


def apply_period(tr: Trace, sec: Section, period_us: float, deadline_us: float | None) -> None:
    """Infer releases from a fixed-period grid (no release marks)."""
    sec.period_us = period_us
    sec.release_source = "grid"
    if not sec.instances:
        return
    P = period_us * tr.header.cycles_per_sec / 1e6
    offs = [i.begin - i.seq * P for i in sec.instances]
    bounds = phase_segments(offs, threshold=max(0.1 * P, tr.cycles(200)))
    anchors: list[float] = []
    for s, e in zip(bounds, bounds[1:] + [len(offs)]):
        seg = sorted(offs[s:e])
        anchors.append(seg[0] if len(seg) < 100 else percentile(seg, 1))
    for b, (prev, cur) in zip(bounds[1:], zip(anchors, anchors[1:])):
        i = sec.instances[b]
        sec.phase_shifts.append(PhaseShift(i.seq, tr.rel_us(i.begin) / 1e6, tr.us(cur - prev)))
    seg_of = []
    for n, (s, e) in enumerate(zip(bounds, bounds[1:] + [len(offs)])):
        seg_of += [n] * (e - s)
    for i, n in zip(sec.instances, seg_of):
        _finish(tr, sec, i, anchors[n] + i.seq * P, deadline_us)


def apply_no_period(sec: Section, deadline_us: float | None) -> None:
    """Without a period the release is the begin: response == exec."""
    for i in sec.instances:
        i.release = i.begin
        i.start_latency_us = None
        i.response_us = i.exec_us
        if deadline_us is not None:
            i.missed = i.exec_us > deadline_us
