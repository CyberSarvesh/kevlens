"""``kevlens ui``: a local web app over real captures.

Standard library only (http.server). The browser gets JSON computed by the
same analysis as ``kevlens check``; nothing is precomputed or invented in the
page. Times are microseconds since the start of the trace.

Routes:
  GET /                              the app (static files in ./static)
  GET /api/runs                      the runs this server was started with
  GET /api/run/<id>                  verdict, sections, every execution, waits
  GET /api/run/<id>/exec?section=&seq=   one execution, taken apart
  GET /api/run/<id>/wait/<n>         the execution (or window) around wait n
  GET /api/run/<id>/timeline?t0=&t1=&px=  who ran on each CPU in a window
  GET /api/diff?base=&new=&control=  kevlens diff of two runs
"""
from __future__ import annotations

import json
import threading
import traceback
from bisect import bisect_right
from collections import Counter
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib import resources
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from .. import __version__
from ..analysis import RunResult, analyze
from ..blocking import _holder_prio, base_prio, describe_wait, segments_in
from ..contracts import load as load_contracts
from ..errors import KevlensError
from ..explain import _is_idle, breakdown, cause_text, describe
from ..report_machine import to_dict
from ..trace import load

REPO = Path(__file__).resolve().parents[3]

#: The golden captures and the scenario contract each was checked with.
DEMO = [
    ("c004-prio-inversion-none", "04-priority-inversion", "Priority inversion, no inheritance",
     "A prio 10 thread holds a mutex that a prio 30 thread needs; a prio 20 thread runs in between."),
    ("c004-prio-inversion-inherit", "04-priority-inversion", "Priority inversion, with inheritance",
     "The same program with PTHREAD_PRIO_INHERIT: the holder runs at 30 until it unlocks."),
    ("c006-msg-chain-fixed", "05-message-chain", "Message chain, fixed-priority worker",
     "Client (30) sends to a gateway, which sends to a worker whose channel keeps it at 10."),
    ("c006-msg-chain-inherit", "05-message-chain", "Message chain, default channels",
     "The same chain with default channels: each server runs at its client's priority."),
    ("c005-preemption", "03-preemption", "Preemption",
     "A 500 Hz loop at 30 and a telemetry burst at 40 on the same CPU."),
    ("c005-overload", "02-overload", "Overload",
     "A 500 Hz loop whose every 50th period does 2.5 ms of extra work."),
    ("c007-healthy-loop-base", "07-regression", "Regression: base build", "healthy_loop, 4000 units of work."),
    ("c007-healthy-loop-w450", "07-regression", "Regression: slower build", "The same loop with more work per period."),
    ("c007-healthy-loop-base-again", "07-regression", "Regression: base build again",
     "The base build captured again, as the control run."),
    ("c003-healthy-loop-release-marks", None, "Healthy loop on QEMU", "Scenario 1 with release marks (C-003)."),
    ("c014-ceiling-on", "09-priority-ceiling", "Priority ceiling, two CPUs",
     "A PTHREAD_PRIO_PROTECT mutex: its holder runs at 30, so the prio 20 thread cannot get in."),
    ("c014-ceiling-none", "09-priority-ceiling", "Two CPUs, no protocol",
     "The same program with PTHREAD_PRIO_NONE: the waiter on CPU 1 waits for the prio 20 thread on CPU 0."),
]


@dataclass
class Run:
    id: str
    label: str
    trace_path: Path
    contract_path: Path | None
    note: str = ""
    starter: bool = False          # check with the `kevlens init` contract (C-002/C-003 goldens)
    _rr: RunResult | None = None
    _err: str | None = None
    _lock: threading.Lock = field(default_factory=threading.Lock)

    def result(self) -> RunResult:
        with self._lock:
            if self._rr is None and self._err is None:
                try:
                    if self.starter:
                        import yaml
                        from ..contracts import STARTER, parse
                        c = parse(yaml.safe_load(STARTER), "kevlens init")
                    else:
                        c = load_contracts(self.contract_path) if self.contract_path else None
                    self._rr = analyze(load(self.trace_path), c)
                except KevlensError as e:
                    self._err = str(e)
            if self._err:
                raise KevlensError(self._err)
            return self._rr

    def info(self) -> dict:
        return {"id": self.id, "label": self.label, "note": self.note, "trace": str(self.trace_path),
                "contracts": "kevlens init" if self.starter else
                             str(self.contract_path) if self.contract_path else None,
                "loaded": self._rr is not None}


def find_repo(start: Path | None = None) -> Path | None:
    """The clone holding the golden captures: the current folder or one
    above it (after ``pip install .`` the package no longer sits in the
    clone), else the source tree of an editable install."""
    start = (start or Path.cwd()).resolve()
    for base in (start, *start.parents, REPO):
        if (base / "tests" / "golden").is_dir() and (base / "scenarios").is_dir():
            return base
    return None


def demo_runs(repo: Path | None = None) -> list[Run]:
    repo = repo or find_repo()
    if repo is None:
        return []
    golden = repo / "tests" / "golden"
    runs = []
    for stem, scen, label, note in DEMO:
        p = golden / f"{stem}.jsonl.gz"
        if not p.exists():
            continue
        c = repo / "scenarios" / scen / "kevlens.yaml" if scen else None
        if c is not None and not c.exists():
            c = None
        runs.append(Run(stem, label, p, c, note, starter=scen is None))
    return runs


# ---- serialisation --------------------------------------------------------

def _r(v, n=1):
    return None if v is None else round(v, n)


def _key(k) -> str:
    return f"{k[0]}/{k[1]}"


def _thread(tr, k, roles) -> dict:
    return {"label": tr.thread_label(k), "proc": f"{tr.process_name(k[0])}[{k[0]}]",
            "name": tr.thread_names.get(k) or f"tid {k[1]}", "prio": base_prio(tr, k),
            "role": roles.get(k) or ("idle" if _is_idle(tr, k) else "kernel" if k[0] == 1 else "other")}


def _roles(rr: RunResult) -> dict:
    roles = {}
    for sr in rr.sections:
        for k in sr.section.threads:
            roles[k] = "subject"
    return roles


def default_seq(sr) -> int | None:
    """The execution a section opens on: the worst miss of its most common
    cause, so the first thing shown is what the section is typically doing
    wrong and not a one-off (a host stall, say). Without misses, the worst."""
    ins = [i for i in sr.section.instances if i.thread]
    if not ins:
        return None
    size = lambda i: i.response_us if i.response_us is not None else i.exec_us
    missed = [i for i in ins if i.missed and i.seq in sr.breakdowns]
    if missed:
        causes = Counter(sr.breakdowns[i.seq].cause for i in missed)
        top = causes.most_common(1)[0][0]
        ins = [i for i in missed if sr.breakdowns[i.seq].cause == top]
    return max(ins, key=size).seq


def run_summary(run: Run) -> dict:
    rr = run.result()
    tr = rr.trace
    us = lambda t: _r(tr.rel_us(t))
    roles = _roles(rr)
    secs = []
    for sr in rr.sections:
        ins = sr.section.instances
        c = sr.contract
        secs.append({
            "name": sr.name, "status": sr.status,
            "deadline_us": c.deadline_us if c else None,
            "description": (c.description if c else "") or "",
            "threads": [_key(k) for k in sorted(sr.section.threads)],
            "release_source": sr.section.release_source,
            "stats": {m: s.as_dict() for m, s in sr.stats.items()},
            "checks": [{"label": ch.label, "limit": ch.limit, "measured": _r(ch.measured, 3),
                        "unit": ch.unit, "passed": ch.passed, "detail": ch.detail} for ch in sr.checks],
            "summary": sr.explanations[0] if sr.explanations else None,
            "default_seq": default_seq(sr),
            "hung": [{"seq": q, "us": _r(age), "begin": us({k: b for k, b, _ in sr.section.unfinished}[q])}
                     for q, age in sr.hung],
            "x": {   # one entry per execution, column-wise
                "seq": [i.seq for i in ins],
                "begin": [us(i.begin) for i in ins],
                "release": [us(i.release) if i.release is not None else None for i in ins],
                "exec": [_r(i.exec_us) for i in ins],
                "latency": [_r(i.start_latency_us) for i in ins],
                "after_tick": [_r(i.after_tick_us) for i in ins],
                "response": [_r(i.response_us) for i in ins],
                "missed": [1 if i.missed else 0 for i in ins],
                "cause": [sr.breakdowns[i.seq].cause if i.missed and i.seq in sr.breakdowns else None for i in ins],
            },
        })
    inv = sorted(((n, w) for n, w in enumerate(rr.waits) if w.is_inversion), key=lambda nw: -nw[1].inverted)
    threads = {_key(k): _thread(tr, k, roles) for k in tr.segments()}
    d = to_dict(rr, worst=5)
    return {
        "id": run.id, "label": run.label, "note": run.note, "passed": rr.passed,
        "trace": d["trace"], "contracts": d["contracts"], "warnings": rr.warnings,
        "rules": [{"key": c.key, "label": c.label, "limit": c.limit, "passed": c.passed,
                   "measured": c.measured, "detail": c.detail}
                  for c in rr.trace_checks],
        "sections": secs, "threads": threads,
        "inversions": {"count": len(inv), "total_us": _r(sum(tr.us(w.inverted) for _, w in inv)),
                       "worst": [{"n": n, "t": us(w.start), "wait_us": _r(tr.us(w.end - w.start)),
                                  "inverted_us": _r(tr.us(w.inverted)), "waiter": _key(w.waiter),
                                  "holder": _key(w.holder) if w.holder else None, "kind": w.kind,
                                  "culprits": [{"id": _key(k), "prio": p, "us": _r(tr.us(c))}
                                               for k, p, c in w.culprits[:3]]}
                                 for n, w in inv[:12]]},
        "waits": {"mutex": sum(w.kind == "mutex" for w in rr.waits),
                  "message": sum(w.kind != "mutex" for w in rr.waits)},
        "kevlens": __version__,
    }


def _segs(tr, key, lo, hi) -> list:
    out = []
    for s in segments_in(tr, key, lo, hi):
        a, b = max(s.start, lo), min(s.end, hi)
        if b > a:
            out.append([_r(tr.rel_us(a), 2), _r(tr.rel_us(b), 2), s.state, s.prio, s.cpu])
    return out


def _cpu_runs(rr, lo, hi, px: int = 0) -> dict:
    """Runs per CPU in [lo, hi). With ``px``, a window with many more runs
    than pixels comes back as columns: the thread that ran longest in each,
    and how busy (not idle) the CPU was."""
    tr, tl = rr.trace, rr.timeline
    out = {}
    for c, runs in sorted(tl.per.items()):
        st = tl.starts[c]
        i = max(0, bisect_right(st, lo) - 1)
        j = min(len(runs), bisect_right(st, hi))
        if px and j - i > 3 * px:
            width = (hi - lo) / px
            top = [dict() for _ in range(px)]
            busy = [0.0] * px
            for n in range(i, j):
                s = max(runs[n][0], lo)
                e = min(runs[n + 1][0] if n + 1 < len(runs) else tr.t_end, hi)
                key = runs[n][1]
                idle = _is_idle(tr, key)
                while s < e:
                    col = min(px - 1, int((s - lo) / width))
                    edge = min(e, lo + (col + 1) * width)
                    if not idle:
                        busy[col] += edge - s
                        top[col][key] = top[col].get(key, 0) + edge - s
                    s = edge if edge > s else e
            out[c] = {"cols": [_key(max(t, key=t.get)) if t else None for t in top],
                      "busy": [round(b / width, 3) for b in busy]}
            continue
        lst = []
        for n in range(i, j):
            s = max(runs[n][0], lo)
            e = min(runs[n + 1][0] if n + 1 < len(runs) else tr.t_end, hi)
            if e > s:
                lst.append([_r(tr.rel_us(s), 2), _r(tr.rel_us(e), 2), _key(runs[n][1]), runs[n][2]])
        out[c] = {"runs": lst}
    return out


def _wait_json(tr, w, lo, hi) -> dict:
    return {"kind": w.kind, "object": w.obj, "protocol": w.protocol or None,
            "start": _r(tr.rel_us(max(w.start, lo)), 2), "end": _r(tr.rel_us(min(w.end, hi)), 2),
            "waiter": _key(w.waiter), "waiter_prio": w.waiter_prio,
            "holder": _key(w.holder) if w.holder else None, "holder_prio": _holder_prio(tr, w),
            "chain": [{"id": _key(k), "prio": base_prio(tr, k), "us": _r(tr.us(w.chain_us.get(k, 0)))}
                      for k in w.chain],
            "holder_running_us": _r(tr.us(w.holder_running)), "holder_ready_us": _r(tr.us(w.holder_ready)),
            "inverted_us": _r(tr.us(w.inverted)), "boosted_to": w.boosted_to,
            "culprits": [{"id": _key(k), "prio": p, "us": _r(tr.us(c))} for k, p, c in w.culprits[:4]],
            "text": describe_wait(tr, w, lo, hi)}


def _lanes(rr, focus, waits, lo, hi) -> list:
    """Threads worth a lane: the focus thread, everything it waited for, and
    the threads that took most CPU time in the window."""
    tr = rr.trace
    order, why = [focus], {focus: "focus"}
    for w in waits:
        for k in ([w.holder] if w.holder else []) + list(w.chain):
            if k not in why:
                order.append(k)
                why[k] = "holder"
        for k, _, _ in w.culprits[:3]:
            if k not in why:
                order.append(k)
                why[k] = "ran instead"
    ran = rr.timeline.overlap(lo, hi)
    per: dict = {}
    for (k, _), c in ran.items():
        per[k] = per.get(k, 0) + c
    for k, c in sorted(per.items(), key=lambda kc: -kc[1]):
        if len(order) >= 7:
            break
        if k not in why and not _is_idle(tr, k) and c >= 0.01 * (hi - lo):
            order.append(k)
            why[k] = "also ran"
    return [{"id": _key(k), "why": why[k], "segs": _segs(tr, k, lo, hi)} for k in order]


def execution(run: Run, name: str, seq: int) -> dict:
    rr = run.result()
    tr = rr.trace
    sr = next((s for s in rr.sections if s.name == name), None)
    if sr is None:
        raise KeyError(f"no section {name!r}")
    inst = next((i for i in sr.section.instances if i.seq == seq), None)
    if inst is None or inst.thread is None:
        raise KeyError(f"no execution #{seq} of {name}")
    dl = sr.contract.deadline_us if sr.contract else None
    rel = inst.release if inst.release is not None else inst.begin
    a = min(rel, inst.begin)
    b = max(inst.end, rel + tr.cycles(dl) if dl else inst.end)
    pad = int((b - a) * 0.08) + tr.cycles(40)
    lo, hi = a - pad, b + pad
    med = sr.stats["exec"].p50 if "exec" in sr.stats else 0.0
    bd = breakdown(tr, rr.timeline, inst, med, rr.waits_of, detail=True)
    us = lambda t: _r(tr.rel_us(t), 2)
    text = None
    if bd is not None:
        if inst.response_us is not None:
            text = describe(tr, inst, bd)
        else:
            text = f"#{inst.seq}: ran {bd.running_us:.0f} µs. Main cause: {cause_text(bd.cause)}."
    waits = sorted(bd.waits if bd else [], key=lambda w: -(w.end - w.start))
    lanes = _lanes(rr, inst.thread, waits, lo, hi)
    roles = _roles(rr)
    ids = {l["id"] for l in lanes}
    cpus = _cpu_runs(rr, lo, hi)
    for c in cpus.values():
        ids.update(r[2] for r in c.get("runs", []))
    keys = {_key(k): k for k in tr.segments()}
    instances = sr.section.instances
    k = instances.index(inst)
    return {
        "section": name, "seq": seq, "thread": _key(inst.thread),
        "lo": us(lo), "hi": us(hi),
        "marks": {"release": us(inst.release) if inst.release is not None else None,
                  "begin": us(inst.begin), "end": us(inst.end),
                  "deadline": us(rel + tr.cycles(dl)) if dl else None,
                  "tick": us(inst.release + tr.cycles(inst.tick_wait_us)) if inst.tick_wait_us is not None else None},
        "numbers": {"exec": _r(inst.exec_us), "latency": _r(inst.start_latency_us),
                    "response": _r(inst.response_us), "tick_wait": _r(inst.tick_wait_us),
                    "after_tick": _r(inst.after_tick_us), "deadline": dl, "missed": inst.missed},
        "breakdown": bd.as_dict() if bd else None,
        "cause": cause_text(bd.cause) if bd else None,
        "text": text,
        "waits": [_wait_json(tr, w, lo, hi) for w in waits[:4]],
        "lanes": lanes, "cpus": cpus,
        "threads": {i: _thread(tr, keys[i], roles) for i in ids if i in keys},
        "prev": instances[k - 1].seq if k > 0 else None,
        "next": instances[k + 1].seq if k + 1 < len(instances) else None,
    }


def wait_target(run: Run, n: int) -> dict:
    """Which execution contains wait n, so the page can open it."""
    rr = run.result()
    w = rr.waits[n]
    for sr in rr.sections:
        if w.waiter not in sr.section.threads:
            continue
        for i in sr.section.instances:
            a = i.release if i.release is not None else i.begin
            if i.thread == w.waiter and a <= w.end and i.end >= w.start:
                return {"section": sr.name, "seq": i.seq}
    return {"section": None, "seq": None}


def timeline(run: Run, t0: float, t1: float, px: int) -> dict:
    rr = run.result()
    tr = rr.trace
    lo, hi = tr.t_start + tr.cycles(max(0.0, t0)), tr.t_start + tr.cycles(t1)
    if hi <= lo:
        hi = lo + 1
    cpus = _cpu_runs(rr, lo, hi, px)
    roles = _roles(rr)
    ids = set()
    for c in cpus.values():
        ids.update(r[2] for r in c.get("runs", []))
        ids.update(x for x in c.get("cols", []) if x)
    keys = {_key(k): k for k in tr.segments()}
    execs = []
    for sr in rr.sections:
        for i in sr.section.instances:
            if i.end >= lo and i.begin <= hi:
                execs.append([sr.name, i.seq, _r(tr.rel_us(i.begin), 2), _r(tr.rel_us(i.end), 2),
                              1 if i.missed else 0])
        if len(execs) > 6000:
            break
    return {"t0": _r(tr.rel_us(lo), 2), "t1": _r(tr.rel_us(hi), 2), "cpus": cpus, "execs": execs,
            "threads": {i: _thread(tr, keys[i], roles) for i in ids if i in keys}}


def diff(runs: dict, base: str, new: str, control: str | None) -> dict:
    from ..diff import compare, to_dict as diff_dict
    ids = [base, new] + ([control] if control else [])
    results = [runs[i].result() for i in ids]
    for i, rr in zip(ids, results):
        if not rr.trace_ok:  # same refusal as `kevlens diff`
            raise KevlensError(f"{i} is unusable (dropped events or no data); nothing compared")
    return diff_dict(compare(results[0], results[1], control=results[2] if control else None))


# ---- HTTP -----------------------------------------------------------------

STATIC = {"/": ("index.html", "text/html; charset=utf-8"),
          "/app.css": ("app.css", "text/css; charset=utf-8"),
          "/app.js": ("app.js", "text/javascript; charset=utf-8"),
          **{f"/fonts/{fam}-{w}.woff2": (f"fonts/{fam}-{w}.woff2", "font/woff2")
             for fam in ("Barlow", "BarlowCondensed") for w in (400, 500, 600)}}


def make_handler(runs: dict):
    class Handler(BaseHTTPRequestHandler):
        server_version = f"kevlens/{__version__}"

        def log_message(self, fmt, *args):  # quiet: the terminal shows the URL only
            pass

        def _send(self, code: int, body: bytes, ctype: str):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _json(self, obj, code=200):
            self._send(code, json.dumps(obj, separators=(",", ":")).encode(), "application/json")

        def do_GET(self):
            u = urlparse(self.path)
            q = {k: v[0] for k, v in parse_qs(u.query).items()}
            parts = [p for p in u.path.split("/") if p]
            host = (self.headers.get("Host") or "").rsplit(":", 1)[0]
            if host not in ("127.0.0.1", "localhost", "[::1]"):
                return self._json({"error": "kevlens ui answers only to localhost"}, 403)
            try:
                if u.path in STATIC:
                    name, ctype = STATIC[u.path]
                    body = resources.files("kevlens.ui").joinpath("static", *name.split("/")).read_bytes()
                    return self._send(200, body, ctype)
                if parts[:2] == ["api", "runs"]:
                    return self._json([r.info() for r in runs.values()])
                if parts[:2] == ["api", "diff"]:
                    return self._json(diff(runs, q["base"], q["new"], q.get("control") or None))
                if len(parts) >= 3 and parts[:2] == ["api", "run"]:
                    run = runs[parts[2]]
                    rest = parts[3:]
                    if not rest:
                        return self._json(run_summary(run))
                    if rest == ["exec"]:
                        return self._json(execution(run, q["section"], int(q["seq"])))
                    if rest[0] == "wait" and len(rest) == 2:
                        return self._json(wait_target(run, int(rest[1])))
                    if rest == ["timeline"]:
                        return self._json(timeline(run, float(q.get("t0", 0)), float(q.get("t1", 1e12)),
                                                   max(50, min(4000, int(q.get("px", 1200))))))
                self._json({"error": f"not found: {u.path}"}, 404)
            except KeyError as e:
                self._json({"error": f"not found: {e}"}, 404)
            except KevlensError as e:
                self._json({"error": str(e)}, 422)
            except Exception as e:  # report, keep serving
                traceback.print_exc()
                self._json({"error": f"{type(e).__name__}: {e}"}, 500)

    return Handler


def serve(runs: list[Run], host: str = "127.0.0.1", port: int = 8765, open_browser: bool = True,
          preload: bool = True) -> int:
    by_id = {r.id: r for r in runs}
    httpd = ThreadingHTTPServer((host, port), make_handler(by_id))
    url = f"http://{host}:{httpd.server_address[1]}/"
    print(f"kevlens ui: {len(runs)} run(s) at {url}  (Ctrl+C to stop)", flush=True)
    if preload and runs:   # analyse in the background so the first click is quick
        def warm():
            for r in runs:
                try:
                    r.result()
                except KevlensError:
                    pass
        threading.Thread(target=warm, daemon=True).start()
    if open_browser:
        import webbrowser
        webbrowser.open(url)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()
    return 0
