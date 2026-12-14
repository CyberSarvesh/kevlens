"""Machine-readable reports: JSON (schema kevlens.result/1) and JUnit XML."""
from __future__ import annotations

import json
from xml.etree import ElementTree as ET

from .analysis import RunResult

RESULT_SCHEMA = "kevlens.result/1"


def _r(v):
    return None if v is None else round(v, 3)


def to_dict(rr: RunResult, worst: int = 10) -> dict:
    tr, h = rr.trace, rr.trace.header
    secs = []
    for sr in rr.sections:
        sec = sr.section
        d = {
            "name": sr.name,
            "id": sec.sid if sec.sid >= 0 else None,
            "status": sr.status,
            "executions": len(sec.instances),
            "threads": [tr.thread_label(t) for t in sorted(sec.threads)],
            "period_us": sec.period_us,
            "release_source": sec.release_source,
            "stats_us": {m: s.as_dict() for m, s in sr.stats.items()},
            "checks": [{"key": c.key, "label": c.label, "limit": c.limit, "measured": _r(c.measured),
                        "unit": c.unit, "passed": c.passed, "detail": c.detail} for c in sr.checks],
            "misses": sr.miss_count,
            "early_starts": sec.early_starts,
            "phase_shifts": [{"seq": p.seq, "t_s": round(p.t_s, 6), "shift_us": round(p.shift_us, 3)}
                             for p in sec.phase_shifts],
            "worst": [{"seq": i.seq, "t_s": round(tr.rel_us(i.begin) / 1e6, 6),
                       "exec_us": _r(i.exec_us), "start_latency_us": _r(i.start_latency_us),
                       "response_us": _r(i.response_us), "missed": i.missed}
                      for i in sr.worst(worst)],
        }
        if sr.hung:
            d["never_finished"] = [{"seq": q, "us_so_far": _r(age)} for q, age in sr.hung]
        if sr.explanations:
            d["explanations"] = sr.explanations
            d["miss_breakdowns"] = [b.as_dict() for b in sr.breakdowns.values()]
        secs.append(d)
    return {
        "schema": RESULT_SCHEMA,
        "kevlens": rr.version,
        "passed": rr.passed,
        "trace": {"path": tr.path, "duration_s": round(tr.duration_s, 6), "events": len(tr.events),
                  "dropped": tr.dropped, "cycles_per_sec": h.cycles_per_sec, "cpus": h.cpus,
                  "qnx_release": h.release, "node": h.nodename, "machine": h.machine},
        "contracts": rr.contracts.path if rr.contracts else None,
        "trace_checks": [{"key": c.key, "passed": c.passed, "measured": c.measured, "detail": c.detail}
                         for c in rr.trace_checks],
        "sections": secs,
        "priority_inversion": _inversions(rr),
        "warnings": rr.warnings,
    }


def _wait_dict(rr: RunResult, w) -> dict:
    tr = rr.trace
    return {"kind": w.kind, "waiter": tr.thread_label(w.waiter), "waiter_prio": w.waiter_prio,
            "holder": tr.thread_label(w.holder) if w.holder else None, "object": w.obj,
            "protocol": w.protocol or None, "t_s": round(tr.rel_us(w.start) / 1e6, 6),
            "wait_us": round(tr.us(w.end - w.start), 3), "inverted_us": round(tr.us(w.inverted), 3),
            "boosted_to": w.boosted_to,
            "ran_instead": [{"thread": tr.thread_label(k), "prio": p, "us": round(tr.us(c), 3)}
                            for k, p, c in w.culprits[:5]]}


def _inversions(rr: RunResult) -> dict:
    inv = rr.inversions
    if inv is None:
        return {"count": 0, "total_us": 0.0, "worst": None}
    worst = sorted((w for w in rr.waits if w.is_inversion), key=lambda w: -w.inverted)[:10]
    return {"count": inv.count, "total_us": round(inv.total_us, 3),
            "worst": [_wait_dict(rr, w) for w in worst]}


def write_json(rr: RunResult, path: str) -> None:
    with open(path, "w", encoding="utf-8") as f:
        json.dump(to_dict(rr), f, indent=2, ensure_ascii=False)
        f.write("\n")


def to_junit(rr: RunResult) -> ET.Element:
    """One <testcase> per contract check, grouped in a <testsuite> per section."""
    suites = ET.Element("testsuites", name="kevlens")
    tr = ET.SubElement(suites, "testsuite", name="trace")
    for c in rr.trace_checks:
        tc = ET.SubElement(tr, "testcase", classname="kevlens.trace", name=c.label)
        if not c.passed:
            ET.SubElement(tc, "failure", message=c.detail or c.label).text = c.detail
    tr.set("tests", str(len(rr.trace_checks)))
    tr.set("failures", str(sum(not c.passed for c in rr.trace_checks)))
    total = len(rr.trace_checks)
    fails = sum(not c.passed for c in rr.trace_checks)
    for sr in rr.checked:
        s = ET.SubElement(suites, "testsuite", name=sr.name)
        nfail = 0
        for c in sr.checks:
            tc = ET.SubElement(s, "testcase", classname=f"kevlens.{sr.name}", name=c.label)
            if not c.passed:
                nfail += 1
                unit = f" {c.unit}" if c.unit else ""
                msg = f"{c.label}: measured {_r(c.measured)}{unit}, limit {c.limit}{unit}"
                if c.detail:
                    msg += f" ({c.detail})"
                f = ET.SubElement(tc, "failure", message=msg)
                lines = [msg]
                for i in sr.worst(5):
                    lines.append(f"  #{i.seq} at {rr.trace.rel_us(i.begin) / 1e6:.4f}s exec={_r(i.exec_us)}us "
                                 f"response={_r(i.response_us)}us")
                lines += sr.explanations
                f.text = "\n".join(lines)
        s.set("tests", str(len(sr.checks)))
        s.set("failures", str(nfail))
        total += len(sr.checks)
        fails += nfail
    suites.set("tests", str(total))
    suites.set("failures", str(fails))
    return suites


def write_junit(rr: RunResult, path: str) -> None:
    root = to_junit(rr)
    ET.indent(root)
    ET.ElementTree(root).write(path, encoding="utf-8", xml_declaration=True)
