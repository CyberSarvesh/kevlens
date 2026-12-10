"""Build small synthetic kevlens traces with exactly known timing.

Clock: 1 cycle = 1 ns (cycles_per_sec = 1e9), so microseconds * 1000 = cycles.
These are test fixtures, clearly synthetic; the real-capture tests live in
test_golden.py.
"""
from __future__ import annotations

import json
from pathlib import Path

from kevlens.trace import Header, Trace, build

CPS = 1_000_000_000


def header(**over) -> dict:
    h = {"k": "header", "schema": "kevlens.events/1", "exporter": "synthetic",
         "user_event_base": 960, "input": "synthetic.kev", "cycles_per_sec": str(CPS),
         "cpus": "1", "nodename": "synth", "release": "8.0.0", "kernel": "2.8.0",
         "machine": "test", "date": "", "logged_file": ""}
    h.update(over)
    return h


class TraceBuilder:
    def __init__(self, pid: int = 100, tid: int = 1, name: str = "app"):
        self.events: list[dict] = []
        self.pid, self.tid = pid, tid
        self.add(0, "pc", pp=1, p=pid, n=f"/usr/bin/{name}")
        self.add(0, "th", p=pid, tid=tid, st="RUNNING", pr=20, po=1)

    def add(self, t_us: float, k: str, c: int = 0, **f) -> "TraceBuilder":
        self.events.append({"t": round(t_us * 1000), "c": c, "k": k, **f})
        return self

    def name(self, sid: int, name: str, t_us: float = 0) -> "TraceBuilder":
        return self.add(t_us, "kl_name", id=sid, name=name)

    def run(self, sid: int, seq: int, begin_us: float, exec_us: float) -> "TraceBuilder":
        self.add(begin_us, "kl_b", id=sid, seq=seq)
        return self.add(begin_us + exec_us, "kl_e", id=sid, seq=seq)

    def release(self, sid: int, seq: int, release_us: float, at_us: float) -> "TraceBuilder":
        """kevlens_release() called at at_us for a release at release_us."""
        return self.add(at_us, "kl_r", id=sid, seq22=seq & ((1 << 22) - 1),
                        late_ns=round((at_us - release_us) * 1000))

    def periodic(self, sid: int, n: int, period_us: float, exec_us: float,
                 start_us: float = 1000, late: dict[int, float] | None = None,
                 long: dict[int, float] | None = None, marks: bool = False,
                 wake_us: float = 0) -> "TraceBuilder":
        """n executions released every period_us; each starts wake_us + late[k]
        after its release. With marks, kevlens_release() is logged at the start."""
        late, long = late or {}, long or {}
        for k in range(n):
            rel = start_us + k * period_us
            b = rel + wake_us + late.get(k, 0)
            if marks:
                self.release(sid, k, rel, b)
            self.run(sid, k, b, long.get(k, exec_us))
        return self

    def trace(self, **hdr) -> Trace:
        h = header(**hdr)
        return build("synthetic", Header.from_dict(h, "synthetic"), [dict(e) for e in self.events])

    def write(self, path: Path, **hdr) -> Path:
        with path.open("w") as f:
            f.write(json.dumps(header(**hdr)) + "\n")
            for e in self.events:
                f.write(json.dumps(e) + "\n")
        return path
