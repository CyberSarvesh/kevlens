"""Explain deadline misses from the kernel's own record of thread states.

For each missed execution, the window from its release to its end is split
by the section thread's state:

late wake-up   still in NANOSLEEP after the release, or still in RECEIVE and
               then woken by the clock thread (a loop driven by timer pulses):
               the timer expired late;
waiting for CPU  READY: runnable, but other threads held every CPU;
blocked        any other blocking state (MUTEX, SEND, REPLY, SEM, ...);
running        RUNNING.

For READY time we also report who ran instead, on every CPU, weighted by
overlap, and whether a CPU sat idle meanwhile. A miss is attributed to the
largest of: late wake-up, waiting for CPU, each blocking state, and running
time beyond the section's median execution time.
"""
from __future__ import annotations

from bisect import bisect_right
from collections import Counter, defaultdict
from dataclasses import dataclass, field

from .ticks import woken_by_clock
from .trace import ThreadKey, Trace

CAUSE_TEXT = {
    "priority_inversion": "priority inversion",
    "late_wakeup": "late timer wake-up",
    "cpu_wait": "waiting for a CPU",
    "long_exec": "long execution",
}


@dataclass
class Breakdown:
    seq: int
    window_us: float
    late_wakeup_us: float = 0.0
    timer_pulse: bool = False    # the late wake-up was a timer pulse, not a sleep
    cpu_wait_us: float = 0.0
    running_us: float = 0.0
    blocked_us: dict[str, float] = field(default_factory=dict)
    ran_instead: list[tuple[str, int | None, float]] = field(default_factory=list)  # label, prio, µs
    idle_us: float = 0.0
    cause: str = ""
    cause_us: float = 0.0
    detailed: bool = True                             # ran_instead and idle_us were computed
    waits: list = field(default_factory=list)         # blocking.Wait objects within the window
    wait_text: list[str] = field(default_factory=list)

    def as_dict(self) -> dict:
        return {"seq": self.seq, "window_us": round(self.window_us, 3),
                "late_wakeup_us": round(self.late_wakeup_us, 3), "cpu_wait_us": round(self.cpu_wait_us, 3),
                "running_us": round(self.running_us, 3),
                "blocked_us": {k: round(v, 3) for k, v in self.blocked_us.items()},
                "ran_instead": [{"thread": l, "prio": p, "us": round(u, 3)} for l, p, u in self.ran_instead],
                "idle_cpu_us": round(self.idle_us, 3), "cause": self.cause, "cause_us": round(self.cause_us, 3), "detailed": self.detailed,
                "waits": [{"kind": w.kind, "object": w.obj, "protocol": w.protocol or None,
                           "holder": None if w.holder is None else list(w.holder),
                           "inversion": w.is_inversion, "boosted_to": w.boosted_to} for w in self.waits],
                "wait_text": self.wait_text}


class CpuTimeline:
    """Which thread ran on each CPU, from THRUNNING events.

    Short windows are answered by walking the runs inside them. Long ones
    (a starved thread can be READY for seconds) use per-thread prefix sums:
    the cost is then the number of distinct threads on the CPU times log n,
    not the number of context switches in the window."""

    def __init__(self, tr: Trace):
        self.tr = tr
        per: dict[int, list[tuple[int, ThreadKey, int | None]]] = defaultdict(list)
        for e in tr.events:
            if e["k"] == "th" and e["st"] == "RUNNING":
                per[e["c"]].append((e["t"], (e["p"], e["tid"]), e.get("pr")))
        self.per = dict(per)
        self.starts = {c: [x[0] for x in v] for c, v in self.per.items()}
        self._by_key: dict[int, dict] = {}

    def _keyed(self, c: int) -> dict:
        """(thread, prio) -> (starts, ends, cumulative cycles) for one CPU."""
        if c not in self._by_key:
            runs, out = self.per[c], {}
            for i, (t, key, prio) in enumerate(runs):
                e = runs[i + 1][0] if i + 1 < len(runs) else self.tr.t_end
                st, en, cum = out.setdefault((key, prio), ([], [], [0]))
                st.append(t)
                en.append(e)
                cum.append(cum[-1] + e - t)
            self._by_key[c] = out
        return self._by_key[c]

    def overlap(self, a: int, b: int, cpus=None) -> dict[tuple[ThreadKey, int | None], int]:
        """Cycles each (thread, prio) ran within [a, b), summed over ``cpus`` (default all)."""
        out: Counter = Counter()
        for c, runs in self.per.items():
            if cpus is not None and c not in cpus:
                continue
            st = self.starts[c]
            i = max(0, bisect_right(st, a) - 1)
            j = bisect_right(st, b)
            if j - i > 256:
                for kp, (ks, ke, cum) in self._keyed(c).items():
                    lo, hi = bisect_right(ke, a), bisect_right(ks, b)
                    if hi <= lo:
                        continue
                    tot = cum[hi] - cum[lo]
                    tot -= max(0, a - ks[lo])                 # first run started before a
                    tot -= max(0, ke[hi - 1] - b)             # last run ends after b
                    if tot > 0:
                        out[kp] += tot
                continue
            while i < len(runs) and runs[i][0] < b:
                s = max(runs[i][0], a)
                e = min(runs[i + 1][0] if i + 1 < len(runs) else self.tr.t_end, b)
                if e > s:
                    out[(runs[i][1], runs[i][2])] += e - s
                i += 1
        return out


def _is_idle(tr: Trace, key: ThreadKey) -> bool:
    name = tr.thread_names.get(key, "")
    return key[0] == 1 and name.startswith("idle")


def breakdown(tr: Trace, tl: CpuTimeline, inst, median_exec_us: float,
              waits_of: dict | None = None, detail: bool = True) -> Breakdown | None:
    """Where the window of one execution went. ``detail`` also names the
    threads that ran instead and the idle time, which needs the CPU timeline
    and is what costs time when a starved thread has thousands of misses."""
    if inst.thread is None:
        return None
    a = min(inst.release if inst.release is not None else inst.begin, inst.begin)
    b = inst.end
    bd = Breakdown(inst.seq, tr.us(b - a))
    ready: list[tuple[int, int]] = []
    from .blocking import segments_in

    for s in segments_in(tr, inst.thread, a, b):
        lo, hi = max(s.start, a), min(s.end, b)
        if hi <= lo:
            continue
        d = tr.us(hi - lo)
        if s.state == "RUNNING":
            bd.running_us += d
        elif s.state == "READY":
            bd.cpu_wait_us += d
            ready.append((lo, hi))
        elif s.state == "NANOSLEEP" and lo < inst.begin:
            bd.late_wakeup_us += d
        elif (s.state == "RECEIVE" and inst.release is not None and lo < inst.begin
              and woken_by_clock(tr, s.end)):
            bd.late_wakeup_us += d
            bd.timer_pulse = True
        else:
            bd.blocked_us[s.state] = bd.blocked_us.get(s.state, 0.0) + d
    from .blocking import _last_cpu

    others: Counter = Counter()
    bd.detailed = detail
    for lo, hi in (ready if detail else ()):
        # Who held the thread's own CPU (the one it last ran on); idle time on
        # any CPU is reported separately, as a hint about affinity or migration.
        cpu = _last_cpu(tr, inst.thread, lo)
        for (key, prio), cyc in tl.overlap(lo, hi).items():
            if key == inst.thread:
                continue
            if _is_idle(tr, key):
                bd.idle_us += tr.us(cyc)
        own = tl.overlap(lo, hi, cpus=None if cpu is None else [cpu])
        for (key, prio), cyc in own.items():
            if key != inst.thread and not _is_idle(tr, key):
                others[(key, prio)] += cyc
    bd.ran_instead = [(tr.thread_label(k), p, tr.us(c)) for (k, p), c in others.most_common(3)]
    cands = {"late_wakeup": bd.late_wakeup_us, "cpu_wait": bd.cpu_wait_us,
             "long_exec": max(0.0, bd.running_us - median_exec_us)}
    from .blocking import describe_wait

    bd.waits = [w for w in (waits_of or {}).get(inst.thread, []) if w.start < b and w.end > a]
    bd.wait_text = [describe_wait(tr, w, a, b) for w in sorted(bd.waits, key=lambda w: -(w.end - w.start))[:2]]
    inverted_states = {"MUTEX" if w.kind == "mutex" else w.kind.upper() for w in bd.waits if w.is_inversion}
    for st, d in bd.blocked_us.items():
        cands["priority_inversion" if st in inverted_states else f"blocked:{st}"] = d
    bd.cause, bd.cause_us = max(cands.items(), key=lambda kv: kv[1])
    return bd


def cause_text(cause: str) -> str:
    if cause.startswith("blocked:"):
        return f"blocked in state {cause.split(':', 1)[1]}"
    return CAUSE_TEXT.get(cause, cause)


def describe(tr: Trace, inst, bd: Breakdown) -> str:
    parts = []
    if bd.late_wakeup_us >= 1:
        tick = ""
        if inst.tick_wait_us is not None and inst.tick_wait_us >= 1:
            # a pulse timer may be high-resolution: its interrupt is not the tick
            what = "clock interrupt" if bd.timer_pulse else "clock tick"
            tick = f" ({inst.tick_wait_us:.0f} µs of it until the {what} that woke it)"
        parts.append(f"still asleep {bd.late_wakeup_us:.0f} µs after its release{tick}")
    if bd.cpu_wait_us >= 1:
        who = ""
        if bd.ran_instead:
            who = " while " + ", ".join(
                f"{l}{f' (prio {p})' if p is not None else ''} ran {u:.0f} µs" for l, p, u in bd.ran_instead[:2])
        idle = f"; a CPU was idle for {bd.idle_us:.0f} µs of that" if bd.idle_us >= 1 else ""
        parts.append(f"ready but not running {bd.cpu_wait_us:.0f} µs{who}{idle}")
    for st, d in sorted(bd.blocked_us.items(), key=lambda kv: -kv[1]):
        if d >= 1:
            parts.append(f"blocked {d:.0f} µs in {st}")
    parts.append(f"ran {bd.running_us:.0f} µs")
    text = f"#{inst.seq} ({inst.response_us:.0f} µs): " + "; ".join(parts) + f". Main cause: {cause_text(bd.cause)}."
    for wt in bd.wait_text:
        text += f" It {wt}."
    return text


DETAILED_MISSES = 20   # the HTML report shows up to 20 breakdowns


def explain(rr, max_detail: int = 5) -> None:
    """Fill ``explanations`` and ``breakdowns`` of every failing section.

    Every miss gets a cause; the DETAILED_MISSES worst also get the threads
    that ran instead (TRACE_FINDINGS C-008: a starved loop with 2,494 misses
    took 6 minutes when every miss was detailed)."""
    tl = None
    for sr in rr.sections:
        misses = sr.misses
        if not misses and not sr.hung:
            continue
        tl = tl or getattr(rr, "timeline", None) or CpuTimeline(rr.trace)
        med = sr.stats["exec"].p50 if "exec" in sr.stats else 0.0
        bds = {}
        ranked = sorted(misses, key=lambda i: -(i.response_us or i.exec_us or 0))
        detailed = {i.seq for i in ranked[:max(DETAILED_MISSES, max_detail)]}
        for i in misses:
            bd = breakdown(rr.trace, tl, i, med, getattr(rr, "waits_of", None), i.seq in detailed)
            if bd:
                bds[i.seq] = bd
        sr.breakdowns = bds
        lines = []
        if bds:
            causes = Counter(bd.cause for bd in bds.values())
            summary = ", ".join(f"{n} by {cause_text(c)}" for c, n in causes.most_common())
            lines = [f"{len(bds)} miss(es): {summary}."]
            worst = sorted(misses, key=lambda i: -(i.response_us or 0))[:max_detail]
            lines += [describe(rr.trace, i, bds[i.seq]) for i in worst if i.seq in bds]
        if sr.hung:
            lines.append(f"{len(sr.hung)} execution(s) never finished.")
            lines += [t for seq, age in sr.hung[:max_detail]
                      if (t := describe_hung(rr, tl, sr, seq, age, med))]
        sr.explanations = lines


def describe_hung(rr, tl, sr, seq: int, age_us: float, median_exec_us: float) -> str | None:
    """Where an unfinished execution's time went, up to the end of the trace."""
    from .sections import Instance

    tr = rr.trace
    begin, thread = next((b, t) for q, b, t in sr.section.unfinished if q == seq)
    end = tr.t_end
    inst = Instance(seq, begin, end, thread, tr.us(end - begin),
                    release=end - tr.cycles(age_us), response_us=age_us)
    bd = breakdown(tr, tl, inst, median_exec_us, getattr(rr, "waits_of", None))
    if bd is None:
        return None
    last = tr.segments().get(thread, [])
    state = f" When the trace ends it is in state {last[-1].state}." if last else ""
    return "Never finished: " + describe(tr, inst, bd) + state
