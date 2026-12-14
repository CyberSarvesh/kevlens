"""Timing contracts for threads that were not instrumented.

The kernel trace records every thread's state changes, so a periodic or
event-driven thread can be measured without kevlens.h. One *job* is:

    release   the thread leaves its idle state (the kernel makes it ready)
    begin     it first runs
    end       it goes back to the idle state

The idle state is where the thread waits for its next piece of work:
NANOSLEEP for a loop that sleeps until its next period (the default), RECEIVE
for a server or a loop driven by pulses. Waiting for anything else (a mutex, a
reply) happens inside the job and counts against it.

What this cannot see: the release is the wake-up, so a timer that fires late
is not counted (kevlens_release() records when the program *meant* to wake).
A loop that is already late does not sleep at all, so its jobs run together
and are measured as one long one.

The result is an ordinary Section, so checks, explanations, reports and the
web app treat it like an instrumented one.
"""
from __future__ import annotations

from .errors import ContractError
from .sections import Instance, Section
from .trace import ThreadKey, Trace

_GONE = ("DEAD", "DESTROY")


def match(tr: Trace, name: str) -> list[ThreadKey]:
    """Threads called ``process/thread`` or ``process/tid N``."""
    process, _, thread = name.rpartition("/")
    return [k for k in tr.threads()
            if tr.process_name(k[0]) == process
            and (tr.thread_names.get(k) == thread or thread == f"tid {k[1]}")]


def available(tr: Trace, limit: int = 12) -> str:
    """Named threads that are not the kernel's, to help write a contract."""
    names = sorted({f"{tr.process_name(k[0])}/{tr.thread_names[k]}" for k in tr.threads()
                    if k in tr.thread_names and k[0] != 1})
    more = f" and {len(names) - limit} more" if len(names) > limit else ""
    return (", ".join(names[:limit]) + more) or "none"


def jobs(tr: Trace, key: ThreadKey, sec: Section, idle: tuple[str, ...]) -> None:
    """Fill ``sec`` with the thread's jobs. A job already running when the
    trace starts is skipped; one still running when it ends is unfinished."""
    was_idle, release, begin = False, None, None
    for s in tr.segments().get(key, []):
        if s.state in _GONE:
            was_idle, release = False, None        # the thread exited: not a hang
            continue
        if s.state in idle:
            if release is not None and begin is not None:
                seq = len(sec.instances)
                sec.instances.append(Instance(seq, begin, s.start, key, tr.us(s.start - begin),
                                              release=release,
                                              start_latency_us=tr.us(begin - release),
                                              response_us=tr.us(s.start - release)))
            was_idle, release = True, None
            continue
        if was_idle:
            was_idle, release, begin = False, s.start, None
        if release is not None and begin is None and s.state == "RUNNING":
            begin = s.start
    if release is not None:
        seq = len(sec.instances)
        sec.release_marks[seq] = release
        sec.unfinished.append((seq, release if begin is None else begin, key))


def build(tr: Trace, name: str, idle: tuple[str, ...], deadline_us: float | None,
          sid: int) -> tuple[Section, str]:
    """The section for one thread contract, and why it is empty if it is."""
    sec = Section(sid, name)
    sec.release_source = "wake"
    found = match(tr, name)
    if len(found) > 1:
        raise ContractError(f"thread contract {name!r} matches {len(found)} threads: "
                            + ", ".join(tr.thread_label(k) for k in found),
                            "give the threads different names with pthread_setname_np(), "
                            "or capture one instance of the program")
    if not found:
        return sec, f"no thread {name!r} in the trace; threads seen: {available(tr)}"
    sec.threads.add(found[0])
    jobs(tr, found[0], sec, idle)
    if deadline_us is not None:
        for i in sec.instances:
            i.missed = i.response_us > deadline_us
    begins = [i.begin for i in sec.instances]
    gaps = sorted(y - x for x, y in zip(begins, begins[1:]))
    if gaps:
        sec.observed_period_us = tr.us(gaps[len(gaps) // 2])
    why = ""
    if not sec.instances and not sec.unfinished:
        seen = sorted({s.state for s in tr.segments()[found[0]]})
        why = (f"no complete job: the thread never woke from {' or '.join(idle)} and returned to it "
               f"(states seen: {', '.join(seen)}); set 'idle' to the state it waits for work in")
    return sec, why
