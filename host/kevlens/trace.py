"""Load a kevlens export and build the model every analysis works on.

The exporter is deliberately literal (docs/EVENT_SCHEMA.md); this module adds
the interpretation that needs the whole trace:

* events sorted by time (the SAT guide warns file order is not chronological);
* process and thread names;
* for every event, the thread that was running on its CPU at that moment
  (user events such as kevlens begin/end carry no pid/tid of their own);
* per-thread state segments: from one state change to the next, with the
  priority the thread had during that segment.
"""
from __future__ import annotations

import gzip
import io
import json
import re
import zlib
from bisect import bisect_right
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterator

from . import SCHEMA
from .errors import TraceError

ThreadKey = tuple[int, int]  # (pid, tid)

#: Thread states in which a thread is waiting for someone else. Used to
#: separate "blocked" from "preempted" (READY) and "running".
BLOCKED_STATES = frozenset({
    "SEND", "RECEIVE", "REPLY", "MUTEX", "SEM", "CONDVAR", "JOIN", "INTR",
    "NANOSLEEP", "SIGSUSPEND", "SIGWAITINFO", "WAITPAGE", "MQ_SEND", "MQ_RECEIVE",
    "RWLOCK_READ", "RWLOCK_WRITE", "BARRIER", "WAITCTX", "PIPE", "MUON_MUTEX",
    "SEND_NOTIFY", "STOPPED",
})


@dataclass(frozen=True)
class Header:
    cycles_per_sec: int
    cpus: int
    nodename: str
    release: str
    kernel: str
    machine: str
    date: str
    logged_file: str
    exporter: str
    user_event_base: int
    raw: dict

    @classmethod
    def from_dict(cls, d: dict, path: str) -> "Header":
        if d.get("k") != "header":
            raise TraceError(f"{path}: the first line is not a kevlens header",
                             "export the .kev with kevlens-export, not traceprinter")
        if d.get("schema") != SCHEMA:
            raise TraceError(f"{path}: schema {d.get('schema')!r} is not supported "
                             f"(this kevlens reads {SCHEMA})",
                             "use kevlens-export from the same kevlens release")
        try:
            cps = int(d["cycles_per_sec"])
            cpus = int(d["cpus"])
        except (KeyError, ValueError):
            raise TraceError(f"{path}: header lacks cycles_per_sec or cpus") from None
        if cps <= 0:
            raise TraceError(f"{path}: header has cycles_per_sec={cps}")
        return cls(cps, cpus, d.get("nodename", ""), d.get("release", ""),
                   d.get("kernel", ""), d.get("machine", ""), d.get("date", ""),
                   d.get("logged_file", ""), d.get("exporter", ""),
                   int(d.get("user_event_base", 0x3C0)), d)


@dataclass
class Segment:
    """A thread stayed in ``state`` from ``start`` to ``end`` (cycles)."""

    start: int
    end: int
    state: str
    prio: int | None
    cpu: int


@dataclass
class Trace:
    path: str
    header: Header
    events: list[dict]          # sorted by t; each has "ctx" (pid, tid) or None
    proc_names: dict[int, str] = field(default_factory=dict)
    thread_names: dict[ThreadKey, str] = field(default_factory=dict)
    section_names: dict[int, str] = field(default_factory=dict)
    dropped: int = 0
    _segments: dict[ThreadKey, list[Segment]] | None = None
    _starts: dict[ThreadKey, list[int]] | None = None

    # ---- time ---------------------------------------------------------
    @property
    def t_start(self) -> int:
        return self.events[0]["t"] if self.events else 0

    @property
    def t_end(self) -> int:
        return self.events[-1]["t"] if self.events else 0

    @property
    def duration_s(self) -> float:
        return (self.t_end - self.t_start) / self.header.cycles_per_sec

    def us(self, cycles: float) -> float:
        """Convert a cycle count (a duration) to microseconds."""
        return cycles * 1e6 / self.header.cycles_per_sec

    def cycles(self, us: float) -> int:
        return round(us * self.header.cycles_per_sec / 1e6)

    def rel_us(self, t: int) -> float:
        """Microseconds since the start of the trace."""
        return self.us(t - self.t_start)

    # ---- names --------------------------------------------------------
    def process_name(self, pid: int) -> str:
        name = self.proc_names.get(pid)
        return name.rsplit("/", 1)[-1] if name else f"pid {pid}"

    def thread_label(self, key: ThreadKey) -> str:
        pid, tid = key
        tname = self.thread_names.get(key)
        base = f"{self.process_name(pid)}[{pid}]"
        return f"{base} {tname}" if tname else f"{base} tid {tid}"

    def section_name(self, sid: int) -> str:
        return self.section_names.get(sid, f"section#{sid}")

    # ---- thread states ------------------------------------------------
    def segments(self) -> dict[ThreadKey, list[Segment]]:
        """Per-thread state segments, built on first use."""
        if self._segments is None:
            self._segments = _build_segments(self)
        return self._segments

    def state_at(self, key: ThreadKey, t: int) -> Segment | None:
        segs = self.segments().get(key)
        if not segs:
            return None
        if self._starts is None:
            self._starts = {k: [s.start for s in v] for k, v in self.segments().items()}
        i = bisect_right(self._starts[key], t) - 1
        return segs[i] if i >= 0 and segs[i].start <= t < segs[i].end else None

    def threads(self) -> list[ThreadKey]:
        return sorted(self.segments())

    def kinds(self, *kinds: str) -> Iterator[dict]:
        ks = set(kinds)
        return (e for e in self.events if e["k"] in ks)


# ---- loading -------------------------------------------------------------

def _open(path: Path) -> io.TextIOBase:
    if path.suffix == ".gz":
        return io.TextIOWrapper(gzip.open(path), encoding="utf-8")
    return path.open(encoding="utf-8")


#: Fields each event kind must have, so that a damaged or hand-made file gives
#: a clear error and never puts arbitrary values where numbers are expected.
REQUIRED = {
    "th": (("p", int), ("tid", int), ("st", str)),
    "tn": (("p", int), ("tid", int), ("n", str)),
    "kl_b": (("id", int), ("seq", int)),
    "kl_e": (("id", int), ("seq", int)),
    "kl_m": (("id", int), ("v", int)),
    "kl_r": (("id", int), ("seq22", int), ("late_ns", int)),
    "sm": (("rcvid", int), ("p", int)),
    "rm": (("rcvid", int),),
}


#: Thread states are kernel names or STATE_<n> (kevlens-export); nothing else.
_STATE = re.compile(r"[A-Z][A-Z0-9_]*")


def _printable(name) -> str:
    """Names end up in terminals, XML and HTML; drop control characters."""
    return "".join(ch for ch in str(name) if ch.isprintable())


def _bad(e) -> bool:
    """Called once per event, so the common case does as little as possible."""
    try:
        k = e["k"]
        if type(e["t"]) is not int or type(e["c"]) is not int or type(k) is not str:
            return True
        need = REQUIRED.get(k)
        if need:
            for field_name, kind in need:
                if type(e[field_name]) is not kind:
                    return True
        if k == "th" and not _STATE.fullmatch(e["st"]):
            return True
        if "pr" in e and type(e["pr"]) is not int:
            return True
        if "w" in e:
            for word in e["w"]:
                if type(word) is not int:
                    return True
        return k == "drop" and type(e.get("n", 0)) is not int
    except (KeyError, TypeError):    # not an object, or a field is missing
        return True


def load(path: str | Path) -> Trace:
    """Read a kevlens export (.jsonl or .jsonl.gz)."""
    p = Path(path)
    if not p.exists():
        raise TraceError(f"{p}: no such file",
                         "export a capture first: kevlens-export -o run.jsonl run.kev")
    if p.suffix == ".kev":
        raise TraceError(f"{p} is a raw tracelogger file",
                         f"convert it on the target first: kevlens-export -o {p.stem}.jsonl {p.name}")
    try:
        header, events = _read(p)
    except (OSError, EOFError, UnicodeDecodeError, zlib.error) as e:
        raise TraceError(f"{p}: cannot read it ({type(e).__name__}: {e})",
                         "is the file complete? copy it from the target again") from None
    if not events:
        raise TraceError(f"{p}: the trace contains no events")
    return build(str(p), header, events)


def _read(p: Path) -> tuple[Header, list[dict]]:
    events: list[dict] = []
    with _open(p) as f:
        first = f.readline()
        if not first.strip():
            raise TraceError(f"{p}: file is empty")
        try:
            head = json.loads(first)
            if not isinstance(head, dict):
                raise TraceError(f"{p}: the first line is not a kevlens header")
            header = Header.from_dict(head, str(p))
        except json.JSONDecodeError:
            raise TraceError(f"{p}: not JSON Lines", "is this a kevlens-export output file?") from None
        for n, line in enumerate(f, start=2):
            if not line.strip():
                continue
            try:
                event = json.loads(line)
            except json.JSONDecodeError:
                raise TraceError(f"{p}:{n}: malformed line (truncated export?)",
                                 "re-run kevlens-export; check the target had disk space") from None
            if _bad(event):
                raise TraceError(f"{p}:{n}: not a kevlens event (a field is missing or has the wrong type)",
                                 "re-run kevlens-export; do not edit the file by hand")
            events.append(event)
    return header, events


def build(path: str, header: Header, events: list[dict]) -> Trace:
    # Stable sort keeps file order for equal timestamps.
    events.sort(key=lambda e: e["t"])
    tr = Trace(path, header, events)
    running: dict[int, ThreadKey] = {}
    for e in events:
        k = e["k"]
        if k == "th" and e.get("st") == "RUNNING":
            running[e["c"]] = (e["p"], e["tid"])
        e["ctx"] = running.get(e["c"])
        if k == "pc" and "n" in e and "p" in e:
            tr.proc_names[e["p"]] = _printable(e["n"])
        elif k == "tn":
            tr.thread_names[(e["p"], e["tid"])] = _printable(e["n"])
        elif k == "kl_name" and "id" in e and "name" in e:  # unparsable names are kept "raw"
            tr.section_names[e["id"]] = _printable(e["name"])
        elif k == "drop":
            tr.dropped += e.get("n", 0)
    return tr


def _build_segments(tr: Trace) -> dict[ThreadKey, list[Segment]]:
    segs: dict[ThreadKey, list[Segment]] = {}
    last_prio: dict[ThreadKey, int] = {}
    for e in tr.events:
        if e["k"] != "th":
            continue
        key = (e["p"], e["tid"])
        st = e["st"]
        prio = e.get("pr", last_prio.get(key))
        if prio is not None:
            last_prio[key] = prio
        lst = segs.setdefault(key, [])
        if lst:
            lst[-1].end = e["t"]
        if st in ("DESTROY", "DEAD"):
            # The thread is gone; keep a zero-length marker so it is visible.
            lst.append(Segment(e["t"], e["t"], st, prio, e["c"]))
            continue
        lst.append(Segment(e["t"], tr.t_end, st, prio, e["c"]))
    for lst in segs.values():
        lst[:] = [s for s in lst if s.end > s.start or s.state in ("DESTROY", "DEAD")]
    return segs
