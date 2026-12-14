"""Terminal report: what passed, what failed, and the worst offenders."""
from __future__ import annotations

import os
import sys

from .analysis import METRIC_LABELS, RunResult, SectionResult


class Style:
    def __init__(self, enabled: bool):
        self.on = enabled

    def _c(self, code: str, s: str) -> str:
        return f"\033[{code}m{s}\033[0m" if self.on else s

    def red(self, s): return self._c("31;1", s)
    def green(self, s): return self._c("32;1", s)
    def yellow(self, s): return self._c("33", s)
    def dim(self, s): return self._c("2", s)
    def bold(self, s): return self._c("1", s)


def use_color(stream, disabled: bool) -> bool:
    if disabled or os.environ.get("NO_COLOR"):
        return False
    return hasattr(stream, "isatty") and stream.isatty()


def fmt_us(v: float | None) -> str:
    if v is None:
        return "-"
    if v >= 10_000:
        return f"{v / 1000:.2f} ms"
    return f"{v:.1f} µs"


def _badge(st: Style, status: str) -> str:
    return {"PASS": st.green("PASS"), "FAIL": st.red("FAIL"), "INFO": st.dim("INFO")}[status]


def _section(out, st: Style, rr: RunResult, sr: SectionResult, worst: int) -> None:
    tr = rr.trace
    sec = sr.section
    threads = ", ".join(tr.thread_label(t) for t in sorted(sec.threads)) or "-"
    desc = f"  {st.dim(sr.contract.description)}" if sr.contract and sr.contract.description else ""
    print(f"\n{_badge(st, sr.status)}  {st.bold(sr.name)}{desc}", file=out)
    if sec.instances:
        per = f", period {sec.period_us:g} µs" if sec.period_us else ""
        print(st.dim(f"      {len(sec.instances):,} executions on {threads}{per}"), file=out)
    if sr.stats:
        print(st.dim(f"      {'':<16}{'p50':>11}{'p99':>11}{'max':>11}"), file=out)
        for m in ("exec", "start_latency", "tick_wait", "after_tick", "response", "period"):
            s = sr.stats.get(m)
            if s:
                print(f"      {METRIC_LABELS[m]:<16}{fmt_us(s.p50):>11}{fmt_us(s.p99):>11}{fmt_us(s.max):>11}",
                      file=out)
    for c in sr.checks:
        mark = st.green("✓") if c.passed else st.red("✗")
        if c.unit == "µs":
            body = f"{c.label}: {fmt_us(c.measured)} (limit {fmt_us(c.limit)})"
        else:
            body = f"{c.label}: {c.measured} (need ≥ {c.limit})"
        detail = f"  {st.dim(c.detail)}" if c.detail else ""
        print(f"    {mark} {body}{detail}", file=out)
    if sr.status == "FAIL" and (sec.instances or sr.hung) and worst:
        key = "response" if sec.has_releases else "exec"
        if sec.instances:
            print(st.dim(f"      worst {key} times:"), file=out)
        for i in sr.worst(worst):
            val = i.response_us if sec.has_releases else i.exec_us
            extra = ""
            if i.start_latency_us is not None:
                extra = f"  (started {fmt_us(i.start_latency_us)} late, ran {fmt_us(i.exec_us)})"
            flag = st.red(" MISS") if i.missed else ""
            print(f"        #{i.seq:<6} at {tr.rel_us(i.begin) / 1e6:8.4f} s  {fmt_us(val):>10}{extra}{flag}",
                  file=out)
        expl = sr.explanations
        if expl:
            print(st.dim("      why:"), file=out)
            for line in expl:
                print(f"        {line}", file=out)


def render(rr: RunResult, out=None, color: bool | None = None, worst: int = 5) -> None:
    out = out or sys.stdout
    st = Style(use_color(out, False) if color is None else color)
    tr, h = rr.trace, rr.trace.header
    print(st.bold(f"kevlens {rr.version}") + st.dim(
        f"  {tr.path}\n  QNX {h.release} on {h.nodename} ({h.machine}, {h.cpus} CPU) · "
        f"{tr.duration_s:.3f} s · {len(tr.events):,} events"), file=out)
    if rr.contracts:
        print(st.dim(f"  contracts: {rr.contracts.path}"), file=out)

    for c in rr.trace_checks:
        if c.key == "complete":
            if not c.passed:
                print(f"\n{st.red('FAIL')}  {c.label}: {c.measured:,} events dropped  {st.dim(c.detail)}", file=out)
            elif c.measured:
                print(f"\n{st.yellow('WARN')}  {c.measured:,} events dropped (allowed by --allow-drops)", file=out)
        else:
            badge = st.green("PASS") if c.passed else st.red("FAIL")
            print(f"\n{badge}  {c.label}: worst {fmt_us(c.measured)}", file=out)
            if c.detail:
                print(f"      {c.detail}", file=out)

    for sr in rr.sections:
        _section(out, st, rr, sr, worst)

    inv = rr.inversions
    if inv is not None and inv.count and not any(c.key == "priority_inversion" for c in rr.trace_checks):
        print(f"\n{st.yellow('NOTE')}  {inv.count:,} priority inversion(s), {fmt_us(inv.total_us)} in total "
              "(add 'priority_inversion: {max_us: N}' to the contract to fail on them)", file=out)

    for w in rr.warnings:
        print(f"\n{st.yellow('warning:')} {w}", file=out)

    n = len(rr.checked)
    nf = len(rr.failed)
    print(file=out)
    if not rr.contracts:
        print(st.dim("No contracts given; nothing to pass or fail. "
                     "Add limits with: kevlens init && kevlens check -c kevlens.yaml TRACE"), file=out)
    elif rr.passed:
        print(st.green(f"PASSED") + f"  {n} section(s) met their timing contracts", file=out)
    else:
        bad = ", ".join(s.name for s in rr.failed)
        parts = [f"{nf} of {n} section(s) failed: {bad}"] if nf else []
        parts += [c.label for c in rr.trace_checks if not c.passed and c.key != "complete"]
        if not rr.trace_ok:
            parts.append("the trace is unusable")
        what = "; ".join(parts)
        print(st.red("FAILED") + f"  {what}", file=out)
