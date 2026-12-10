"""Split start latency at the clock tick that woke the thread.

QNX expires timers from the clock interrupt. On our QEMU target the tick is
1 ms (``pidin syspage=qtime``: nsec_inc 0xf4240) and every timed wake-up
happens just after one, while the kernel's ``clock_cpu_N`` thread runs
(TRACE_FINDINGS C-007). A thread that asks to wake at a time between two
ticks wakes at the next one. How long that takes depends only on where the
release falls within the tick, and a program that starts at a different
moment gets a different phase: two runs of the same build measured median
start latencies of 584 µs and 985 µs.

So kevlens splits ``start_latency`` into

tick_wait    release -> the clock thread run that preceded the wake-up:
             timer resolution, fixed by the release phase;
after_tick   that clock run -> begin: interrupt handling, scheduling and
             any preemption. This is the part a code or configuration change
             can make worse, and the part ``kevlens diff`` compares.

An execution gets a split only when its thread was asleep at its release
and a clock thread ran between the release and the wake-up.
"""
from __future__ import annotations

import bisect

from .trace import BLOCKED_STATES, Trace

def clock_runs(tr: Trace) -> list[int]:
    """Times at which a kernel clock thread (``clock_cpu_N``) started running."""
    cached = getattr(tr, "_clock_runs", None)
    if cached is None:
        clocks = {k for k in tr.segments() if (tr.thread_names.get(k) or "").startswith("clock_cpu_")}
        cached = sorted(e["t"] for e in tr.events
                        if e["k"] == "th" and e["st"] == "RUNNING" and (e["p"], e["tid"]) in clocks)
        tr._clock_runs = cached
    return cached


def split(tr: Trace, sec) -> int:
    """Fill ``tick_wait_us`` and ``after_tick_us`` on the section's instances.

    Returns how many instances got a split."""
    ticks = clock_runs(tr)
    if not ticks:
        return 0
    segs = tr.segments()
    starts: dict = {}
    n = 0
    for inst in sec.instances:
        if inst.release is None or inst.thread is None or inst.begin < inst.release:
            continue
        ss = segs.get(inst.thread, [])
        if inst.thread not in starts:
            starts[inst.thread] = [s.start for s in ss]
        i = bisect.bisect_right(starts[inst.thread], inst.release) - 1
        if i < 0:
            continue
        s = ss[i]
        if s.state not in BLOCKED_STATES or s.end > inst.begin:
            continue
        wake = s.end
        j = bisect.bisect_right(ticks, wake) - 1
        if j < 0 or ticks[j] < inst.release:
            continue
        inst.tick_wait_us = tr.us(ticks[j] - inst.release)
        inst.after_tick_us = tr.us(inst.begin - ticks[j])
        n += 1
    return n
