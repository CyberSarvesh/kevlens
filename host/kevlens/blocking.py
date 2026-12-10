"""Who blocked whom: mutex waits, message-passing waits and priority inversion.

Sources in the trace (all verified on QNX 8.0 captures, TRACE_FINDINGS C-004):

* Mutex: the waiter's ``SYNC_MUTEX_LOCK`` kernel-call entry is followed by
  its MUTEX state. On 64-bit targets the call's four argument words are the
  sync object: address (low, high), ``__count`` and ``__owner``. ``__count``
  carries the ``_NTO_SYNC_*`` flags of <sys/target_nto.h> (PRIONONE,
  PRIOCEILING); ``__owner`` has ``_NTO_SYNC_WAITING`` as its top bit and, as
  observed in our captures, the owner's tid in the low 16 bits and the low
  15 bits of its pid above them. The owner is matched against threads seen
  in the trace and left unknown if the match is not unique.
* Message passing: a client's SEND/REPLY state follows its ``sm`` event
  (rcvid, server pid). The server thread that received it logs ``rm`` with
  the same rcvid, which identifies the thread the client waits for.

A wait is a *priority inversion* when, while the waiter is blocked, the
holder is READY on its CPU and threads with priority below the waiter's run
there instead. Running at a priority at or above the waiter's during the
wait shows the kernel's priority inheritance at work.
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field

from .trace import ThreadKey, Trace

_NTO_SYNC_PRIOCEILING = 0x20000000
_NTO_SYNC_PRIONONE = 0x10000000
_NTO_SYNC_WAITING = 0x80000000
MUTEX_LOCK = "SYNC_MUTEX_LOCK"


@dataclass
class Wait:
    kind: str                     # "mutex", "send" or "reply"
    waiter: ThreadKey
    start: int
    end: int
    waiter_prio: int | None
    holder: ThreadKey | None      # thread waited for, when known
    holder_pid: int | None
    obj: str                      # mutex address or rcvid
    protocol: str = ""            # mutexes: "inherit", "none", "ceiling"
    culprits: list[tuple[ThreadKey, int | None, int]] = field(default_factory=list)  # who ran instead
    inverted: int = 0             # cycles lower-priority threads ran while the holder was READY
    holder_running: int = 0       # cycles the holder ran during the wait
    holder_ready: int = 0
    boosted_to: int | None = None  # highest priority the holder ran at during the wait

    @property
    def is_inversion(self) -> bool:
        return self.inverted > 0


class _OwnerIndex:
    def __init__(self, tr: Trace):
        self.by: dict[tuple[int, int], list[ThreadKey]] = {}
        for key in tr.segments():
            self.by.setdefault((key[0] & 0x7FFF, key[1]), []).append(key)

    def resolve(self, owner: int) -> ThreadKey | None:
        owner &= ~_NTO_SYNC_WAITING
        cands = self.by.get(((owner >> 16) & 0x7FFF, owner & 0xFFFF), [])
        return cands[0] if len(cands) == 1 else None


def _protocol(count: int) -> str:
    if count & _NTO_SYNC_PRIOCEILING:
        return "ceiling"
    if count & _NTO_SYNC_PRIONONE:
        return "none"
    return "inherit"


def find_waits(tr: Trace) -> list[Wait]:
    owners = _OwnerIndex(tr)
    pending_lock: dict[ThreadKey, tuple[str, int, int]] = {}
    pending_send: dict[ThreadKey, tuple[int, int]] = {}
    receiver: dict[int, ThreadKey] = {}           # rcvid -> server thread
    open_: dict[ThreadKey, Wait] = {}
    waits: list[Wait] = []
    for e in tr.events:
        k = e["k"]
        if k == "ke" and e.get("name") == MUTEX_LOCK and e.get("ctx"):
            w = e.get("w", [])
            if e.get("b64") and len(w) >= 4:
                addr = (w[1] << 32) | w[0]
                pending_lock[e["ctx"]] = (f"0x{addr:x}", w[2], w[3])
            elif len(w) >= 3:
                pending_lock[e["ctx"]] = (f"0x{w[0]:x}", w[1], w[2])
        elif k == "sm" and e.get("ctx"):
            pending_send[e["ctx"]] = (e["rcvid"], e["p"])
        elif k == "rm" and e.get("ctx"):
            receiver[e["rcvid"]] = e["ctx"]
        elif k == "th":
            key = (e["p"], e["tid"])
            st = e["st"]
            cur = open_.get(key)
            if cur is not None:
                if cur.kind == "send" and st == "REPLY":
                    cur.end = e["t"]          # server received; now waiting for its reply
                    waits.append(cur)
                    nxt = Wait("reply", key, e["t"], e["t"], cur.waiter_prio, None, cur.holder_pid, cur.obj)
                    open_[key] = nxt
                    continue
                if not (cur.kind == "mutex" and st == "MUTEX"):
                    cur.end = e["t"]
                    waits.append(open_.pop(key))
            if st == "MUTEX" and key in pending_lock and key not in open_:
                addr, count, owner = pending_lock.pop(key)
                open_[key] = Wait("mutex", key, e["t"], e["t"], e.get("pr"), owners.resolve(owner), None,
                                  addr, _protocol(count))
            elif st in ("SEND", "REPLY") and key in pending_send and key not in open_:
                rcvid, spid = pending_send.pop(key)
                open_[key] = Wait(st.lower(), key, e["t"], e["t"], e.get("pr"), None, spid, str(rcvid))
    for w in open_.values():
        w.end = tr.t_end
        waits.append(w)
    # Reply waits: the server thread is the one that received the rcvid.
    for w in waits:
        if w.kind in ("reply", "send") and w.holder is None:
            r = receiver.get(int(w.obj))
            if r is not None and r[0] == w.holder_pid:
                w.holder = r
    waits = [w for w in waits if w.end > w.start]
    waits.sort(key=lambda w: w.start)
    return waits


def _last_cpu(tr: Trace, key: ThreadKey, t: int) -> int | None:
    cpu = None
    for s in tr.segments().get(key, []):
        if s.start > t:
            break
        if s.state == "RUNNING":
            cpu = s.cpu
    return cpu


def assess(tr: Trace, waits: list[Wait], timeline) -> None:
    """Fill holder activity, inheritance and inversion for each wait."""
    from .explain import _is_idle

    for w in waits:
        if w.holder is None:
            continue
        culprits: Counter = Counter()
        for s in tr.segments().get(w.holder, []):
            lo, hi = max(s.start, w.start), min(s.end, w.end)
            if hi <= lo:
                continue
            if s.state == "RUNNING":
                w.holder_running += hi - lo
                if s.prio is not None and (w.boosted_to is None or s.prio > w.boosted_to):
                    w.boosted_to = s.prio
            elif s.state == "READY":
                w.holder_ready += hi - lo
                cpu = _last_cpu(tr, w.holder, lo)
                for (key, prio), cyc in timeline.overlap(lo, hi, cpus=None if cpu is None else [cpu]).items():
                    if key in (w.holder, w.waiter) or _is_idle(tr, key):
                        continue
                    if prio is not None and w.waiter_prio is not None and prio < w.waiter_prio:
                        culprits[(key, prio)] += cyc
        w.culprits = [(k, p, c) for (k, p), c in culprits.most_common()]
        w.inverted = sum(c for _, _, c in w.culprits)


@dataclass
class InversionSummary:
    count: int
    total_us: float
    worst: Wait | None
    by_waiter: dict[ThreadKey, int]


def summarize(tr: Trace, waits: list[Wait], min_us: float = 0.0) -> InversionSummary:
    inv = [w for w in waits if w.is_inversion and tr.us(w.inverted) >= min_us]
    by: Counter = Counter(w.waiter for w in inv)
    worst = max(inv, key=lambda w: w.inverted, default=None)
    return InversionSummary(len(inv), sum(tr.us(w.inverted) for w in inv), worst, dict(by))


def describe_wait(tr: Trace, w: Wait, lo: int | None = None, hi: int | None = None) -> str:
    """One sentence on what a wait was for and what the holder did meanwhile."""
    span = tr.us(min(w.end, hi or w.end) - max(w.start, lo or w.start))
    if w.kind == "mutex":
        what = f"mutex {w.obj}"
        if w.protocol:
            what += f" (protocol {w.protocol})"
    elif w.kind == "send":
        what = f"server {tr.process_name(w.holder_pid)}[{w.holder_pid}] to receive its message" if w.holder_pid else "a server"
    else:
        what = f"a reply from {tr.process_name(w.holder_pid)}[{w.holder_pid}]" if w.holder_pid else "a reply"
    s = f"waited {span:.0f} µs for {what}"
    if w.holder is None:
        return s + (" (holder unknown)" if w.kind == "mutex" else "")
    hp = _holder_prio(tr, w)
    s += f" held by {tr.thread_label(w.holder)}" + (f" (prio {hp})" if hp is not None else "")
    parts = [f"it ran {tr.us(w.holder_running):.0f} µs"]
    if w.boosted_to is not None and hp is not None and w.boosted_to > hp:
        parts[-1] += f" at inherited priority {w.boosted_to}"
    if w.holder_ready:
        parts.append(f"was ready but preempted {tr.us(w.holder_ready):.0f} µs")
    s += "; " + ", ".join(parts)
    if w.is_inversion:
        who = ", ".join(f"{tr.thread_label(k)} (prio {p}) ran {tr.us(c):.0f} µs" for k, p, c in w.culprits[:2])
        s += f". PRIORITY INVERSION: {who} while a prio {w.waiter_prio} thread waited"
    return s


_BASE: dict[tuple[int, ThreadKey], int | None] = {}


def base_prio(tr: Trace, key: ThreadKey) -> int | None:
    """A thread's usual priority: the one it spent most time at.

    Not the priority just before a wait: with inheritance, the kernel logs
    the holder's boost a moment before the waiter's MUTEX state."""
    ck = (id(tr), key)
    if ck not in _BASE:
        tally: Counter = Counter()
        for s in tr.segments().get(key, []):
            if s.prio is not None:
                tally[s.prio] += s.end - s.start
        _BASE[ck] = tally.most_common(1)[0][0] if tally else None
    return _BASE[ck]


def _holder_prio(tr: Trace, w: Wait) -> int | None:
    return base_prio(tr, w.holder) if w.holder else None
