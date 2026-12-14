"""Check a trace against timing contracts and produce one result object that
every output format (terminal, JSON, JUnit, HTML, Perfetto) renders."""
from __future__ import annotations

from dataclasses import dataclass, field

from . import __version__, threads
from .contracts import Contracts, SectionContract
from .sections import SEQ22, Instance, Section, Stat, apply_releases, collect, stat
from .trace import Trace

METRIC_LABELS = {
    "exec": "execution time",
    "start_latency": "start latency",
    "response": "response time",
    "period": "period",
    "tick_wait": "  to clock tick",
    "after_tick": "  after tick",
}


@dataclass
class Check:
    key: str            # e.g. "deadline_us", "p99_exec_us"
    label: str          # human readable
    limit: float | None
    measured: float | None
    unit: str
    passed: bool
    detail: str = ""


@dataclass
class SectionResult:
    section: Section
    contract: SectionContract | None
    stats: dict[str, Stat] = field(default_factory=dict)
    checks: list[Check] = field(default_factory=list)
    explanations: list[str] = field(default_factory=list)
    breakdowns: dict = field(default_factory=dict)   # seq -> explain.Breakdown
    hung: list = field(default_factory=list)         # (seq, µs so far): never finished, over deadline

    @property
    def name(self) -> str:
        return self.section.name

    @property
    def misses(self) -> list[Instance]:
        return [i for i in self.section.instances if i.missed]

    @property
    def passed(self) -> bool:
        return all(c.passed for c in self.checks)

    @property
    def status(self) -> str:
        if self.contract is None:
            return "INFO"
        return "PASS" if self.passed else "FAIL"

    @property
    def miss_count(self) -> int:
        """Deadline misses, including executions that never finished."""
        return len(self.misses) + len(self.hung)

    def worst(self, n: int = 5) -> list[Instance]:
        key = (lambda i: i.response_us) if self.section.has_releases else (lambda i: i.exec_us)
        return sorted(self.section.instances, key=lambda i: -(key(i) or 0))[:n]


@dataclass
class RunResult:
    trace: Trace
    contracts: Contracts | None
    sections: list[SectionResult]
    trace_checks: list[Check] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    version: str = __version__
    waits: list = field(default_factory=list)          # blocking.Wait, whole trace
    waits_of: dict = field(default_factory=dict)       # waiter -> [Wait]
    inversions: object = None                          # blocking.InversionSummary
    timeline: object = None

    @property
    def checked(self) -> list[SectionResult]:
        return [s for s in self.sections if s.contract is not None]

    @property
    def failed(self) -> list[SectionResult]:
        return [s for s in self.checked if not s.passed]

    @property
    def trace_ok(self) -> bool:
        """The trace itself is usable (completeness)."""
        return all(c.passed for c in self.trace_checks if c.key == "complete")

    @property
    def rules_ok(self) -> bool:
        return all(c.passed for c in self.trace_checks if c.key != "complete")

    @property
    def passed(self) -> bool:
        return self.trace_ok and self.rules_ok and not self.failed


def overdue(tr: Trace, sec: Section, limit_us: float) -> list[tuple[int, float]]:
    """Executions still running at the end of the trace that were already
    over ``limit_us``: (seq, µs so far), longest first. They have no response
    time, but they certainly exceeded the limit, so a hung loop cannot pass."""
    out = []
    for seq, begin, _ in sec.unfinished:
        start = min(sec.release_marks.get(seq & SEQ22, begin), begin)
        age = tr.us(tr.t_end - start)
        if age > limit_us:
            out.append((seq, age))
    return sorted(out, key=lambda x: -x[1])


def _section_checks(tr: Trace, sr: SectionResult) -> None:
    sec, c = sr.section, sr.contract
    assert c is not None
    n = len(sec.instances)
    sr.checks.append(Check(
        "min_executions", "executions observed", c.min_executions, n, "",
        n >= c.min_executions,
        "" if n >= c.min_executions else
        f"{len(sec.unfinished)} execution(s) began and never finished" if sec.unfinished else
        "the section ran too rarely to judge; was it instrumented and did tracing cover it?"))
    if c.deadline_us is not None:
        hung = sr.hung = overdue(tr, sec, c.deadline_us)
        misses = sr.miss_count
        worst = max([i.response_us for i in sec.instances if i.response_us is not None]
                    + [age for _, age in hung], default=None)
        sr.checks.append(Check(
            "deadline_us", f"deadline {c.deadline_us:g} µs", c.deadline_us, worst, "µs",
            misses <= c.allowed_misses,
            f"{misses} miss(es), {c.allowed_misses} allowed"
            + (f"; {len(hung)} never finished (#{hung[0][0]} still running after {hung[0][1]:.0f} µs)"
               if hung else "")))
    for lim in c.limits:
        s = sr.stats.get(lim.metric)
        measured = s.get(lim.stat) if s else None
        hung = overdue(tr, sec, lim.value_us) if lim.stat == "max" and lim.metric in ("exec", "response") else []
        if hung and lim.metric == "exec":   # exec counts from begin, not release
            begins = {q: b for q, b, _ in sec.unfinished}
            hung = [(q, tr.us(tr.t_end - begins[q])) for q, _ in hung
                    if tr.us(tr.t_end - begins[q]) > lim.value_us]
        if hung:
            measured = max([measured or 0.0] + [age for _, age in hung])
        ok = measured is not None and measured <= lim.value_us
        label = f"{lim.stat} {METRIC_LABELS[lim.metric].strip()}"
        if lim.metric in ("tick_wait", "after_tick"):
            label = f"{lim.stat} start latency {'after the clock tick' if lim.metric == 'after_tick' else 'to the clock tick'}"
        why = ""
        if measured is None:
            if lim.metric in ("tick_wait", "after_tick"):
                why = ("no clock-tick split: needs release times, the thread asleep at its releases "
                       "and a kernel clock thread run before each wake-up")
            elif lim.metric in ("start_latency", "response"):
                why = "no release times: add period_us or call kevlens_release()"
            else:
                why = "no measurements"
        if hung:
            why = f"{len(hung)} execution(s) never finished"
        sr.checks.append(Check(lim.key, label, lim.value_us, measured, "µs", ok, why))
    if c.period_us and sec.observed_period_us:
        drift = abs(sec.observed_period_us - c.period_us) / c.period_us
        if drift > 0.01:
            sr.checks.append(Check(
                "period_us", "observed period matches contract", c.period_us,
                sec.observed_period_us, "µs", False,
                f"median start-to-start period is {sec.observed_period_us:.1f} µs; "
                "release-based checks assume the contract period"))


def _result(tr: Trace, sec: Section, c: SectionContract | None) -> SectionResult:
    """Statistics and contract checks of one section."""
    from .ticks import split as tick_split

    sr = SectionResult(sec, c)
    if (sec.release_source in ("marks", "grid")
            and tick_split(tr, sec) >= 0.9 * len(sec.instances)):
        metrics = ("exec", "start_latency", "tick_wait", "after_tick", "response")
    else:
        metrics = ("exec", "start_latency", "response")
    for metric in metrics:
        s = stat(sec.values(metric))
        if s:
            sr.stats[metric] = s
    per = sec.values("period")
    if per:
        sr.stats["period"] = stat([tr.us(p) for p in per])
    if c:
        _section_checks(tr, sr)
    return sr


def analyze(tr: Trace, contracts: Contracts | None, allow_drops: bool = False) -> RunResult:
    secs = collect(tr)
    results: list[SectionResult] = []
    for sid in sorted(secs):
        sec = secs[sid]
        c = contracts.for_section(sid, sec.name) if contracts else None
        apply_releases(tr, sec, c.period_us if c else None, c.deadline_us if c else None)
        results.append(_result(tr, sec, c))

    for n, c in enumerate(contracts.threads if contracts else []):
        sec, why = threads.build(tr, c.name, c.idle, c.deadline_us, sid=-2 - n)
        sr = _result(tr, sec, c)
        if why:     # nothing to judge: say what was looked for instead of the usual hint
            sr.checks[0] = Check("min_executions", "executions observed", c.min_executions, 0, "",
                                 False, why)
        results.append(sr)

    rr = RunResult(tr, contracts, results)
    rr.trace_checks.append(Check(
        "complete", "trace is complete (no events dropped)", 0, tr.dropped, "events",
        tr.dropped == 0 or allow_drops,
        "" if tr.dropped == 0 else
        "the kernel dropped events; enlarge tracelogger buffers (kevlens-capture -t, or kevlens run --tracelogger-args) or shorten the capture"))

    if contracts:
        for c in contracts.sections:
            if not any(c.matches(s.section.sid, s.section.name) for s in results):
                empty = Section(-1, c.name)
                sr = SectionResult(empty, c)
                sr.checks.append(Check(
                    "min_executions", "executions observed", c.min_executions, 0, "", False,
                    f"no section named {c.name!r} in the trace; check kevlens_name() is called "
                    "after tracing starts"))
                results.append(sr)
    for s in results:
        for ps in s.section.phase_shifts:
            rr.warnings.append(
                f"{s.name}: from execution #{ps.seq} (at {ps.t_s:.4f} s) releases follow a grid moved by "
                f"{ps.shift_us:+.0f} µs against the CPU cycle counter, and stay there. Latencies after it are "
                "measured against the moved grid. A step in the timer clock relative to ClockCycles() "
                "(seen under virtualisation) or a loop that re-bases its own release time can cause this.")
        if s.section.release_source == "grid" and s.section.instances:
            rr.warnings.append(
                f"{s.name}: release times are inferred from a {s.section.period_us:g} µs grid. "
                "Call kevlens_release() after each wake-up for exact release times.")
        if (s.contract and s.contract.deadline_us is not None
                and s.section.release_source == "begin" and s.section.instances):
            rr.warnings.append(
                f"{s.name}: no release times, so the deadline is applied to execution time only; "
                "add period_us or call kevlens_release() to count late starts")
        if s.section.release_source == "wake" and s.section.instances:
            rr.warnings.append(
                f"{s.name}: not instrumented, so each job is timed from the moment the thread woke; "
                "a timer that fires late is not counted. kevlens_release() records the intended time.")
        if s.section.unmarked:
            rr.warnings.append(f"{s.name}: {s.section.unmarked} execution(s) had no release mark; "
                               "their response time is their execution time")
        if s.section.early_starts and s.section.max_early_us > 50:
            rr.warnings.append(
                f"{s.name}: {s.section.early_starts} execution(s) began before their release "
                f"(up to {s.section.max_early_us:.0f} µs early); the release grid assumes "
                f"period {s.section.period_us:g} µs. An early timer expiry or a clock-source "
                "mismatch can cause this.")
        if s.section.unmatched_begins or s.section.unmatched_ends:
            rr.warnings.append(
                f"{s.name}: {s.section.unmatched_begins} begin(s) and {s.section.unmatched_ends} "
                "end(s) without a partner (executions cut off at the trace edges have no "
                "response time; one already over its limit still fails)")
    if not results:
        rr.warnings.append("no kevlens sections found: instrument the program with kevlens.h")
    from .blocking import assess, find_waits, summarize
    from .explain import CpuTimeline, explain

    rr.timeline = CpuTimeline(tr)
    rr.waits = find_waits(tr)
    assess(tr, rr.waits, rr.timeline)
    for w in rr.waits:
        rr.waits_of.setdefault(w.waiter, []).append(w)
    rr.inversions = summarize(tr, rr.waits)
    pi = contracts.priority_inversion_max_us if contracts else None
    if pi is not None:
        bad = summarize(tr, rr.waits, min_us=pi)
        detail = ""
        if bad.worst is not None:
            from .blocking import describe_wait
            w = bad.worst
            detail = (f"{bad.count} inversion(s) over {pi:g} µs; worst: {tr.thread_label(w.waiter)} "
                      f"at {tr.rel_us(w.start) / 1e6:.4f} s {describe_wait(tr, w)}")
        worst_us = tr.us(bad.worst.inverted) if bad.worst else 0.0
        rr.trace_checks.append(Check("priority_inversion", f"no priority inversion over {pi:g} µs", pi,
                                     round(worst_us, 3), "µs", bad.count == 0, detail))
    explain(rr)
    return rr
