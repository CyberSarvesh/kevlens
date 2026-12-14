"""Compare two runs: did timing get worse, and which part of it?

``kevlens diff BASE NEW`` analyses both traces with the same contracts and
compares each section's execution time, start latency and response time at
the median and the 99th percentile. A metric regresses when the new value
is more than ``threshold_pct`` percent *and* more than ``floor_us`` above
the base; both limits are needed because a 50 % change of 4 µs is noise and
a 200 µs change of a 50 ms value is too. The default floor, 50 µs, is above
the run-to-run p99 noise we measured on QEMU (28 µs after the clock tick
for the same build captured twice). A third limit comes from the data: each run is split into its first and
second half, and the change must also exceed twice the larger difference
between halves. On QEMU the p99 of 2,000 executions moved 73 µs between
two runs of the same binary, above any fixed floor we would want; the
half-split shows that spread inside each run, so p99 needs a larger change
than p50 to count, exactly when it is noisier.

Half-splits cannot see drift *between* runs: on a shared QEMU host the
same binary ran 60 % slower an hour later. ``--control`` takes a second
capture of the base build, ideally made after NEW (base, new, base again);
the spread between the two base runs then also counts as noise, for every
metric and for the miss count.

A section also regresses when it misses more deadlines than before by more
than max(2, threshold_pct % of the old count), when its contract passed
before and fails now, or when it no longer runs at all.

Response time is start latency plus execution time, so the summary line
says which of the two grew: "the code got slower" and "it starts later"
are different bugs with different owners.
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field

from .analysis import RunResult, SectionResult

METRICS = (("exec", "execution time"), ("start_latency", "start latency"),
           ("tick_wait", "  to clock tick"), ("after_tick", "  after tick"), ("response", "response time"))
# Start latency and response time include the wait for the next clock tick,
# which depends on the release phase, not on the code. When both runs have a
# tick split, those two are shown but only after_tick and exec can regress.
PHASE_DEPENDENT = ("start_latency", "tick_wait", "response")
STATS = ("p50", "p99")


@dataclass
class MetricDelta:
    metric: str
    stat: str
    base: float
    new: float
    regressed: bool
    improved: bool
    noise: float = 0.0       # run-to-run spread estimated from half-splits


    @property
    def delta(self) -> float:
        return self.new - self.base

    @property
    def pct(self) -> float | None:
        return 100.0 * self.delta / self.base if self.base else None


@dataclass
class SectionDiff:
    name: str
    base: SectionResult | None
    new: SectionResult | None
    deltas: list[MetricDelta] = field(default_factory=list)
    reasons: list[str] = field(default_factory=list)      # why it regressed
    notes: list[str] = field(default_factory=list)

    @property
    def regressed(self) -> bool:
        return bool(self.reasons)

    @property
    def improved(self) -> bool:
        return not self.regressed and any(d.improved for d in self.deltas)


@dataclass
class DiffResult:
    base: RunResult
    new: RunResult
    sections: list[SectionDiff]
    threshold_pct: float
    floor_us: float
    notes: list[str] = field(default_factory=list)
    control: RunResult | None = None

    @property
    def regressed(self) -> bool:
        return any(s.regressed for s in self.sections) or bool(self.run_reasons)

    @property
    def run_reasons(self) -> list[str]:
        out = []
        for c in self.new.trace_checks:
            if c.key == "complete" or c.passed:
                continue
            before = next((b for b in self.base.trace_checks if b.key == c.key), None)
            if before is None or before.passed:
                out.append(f"{c.label}: now fails ({c.detail.split(';')[0]})" if c.detail else f"{c.label}: now fails")
        return out


def _half_noise(sr: SectionResult, metric: str, st: str) -> float:
    """|stat(first half) - stat(second half)| of one run's values, in order."""
    from .sections import stat

    vals = sr.section.values(metric)
    if len(vals) < 40:
        return 0.0
    h = len(vals) // 2
    a, b = stat(vals[:h]), stat(vals[h:])
    return abs(a.get(st) - b.get(st)) if a and b else 0.0


def _causes(sr: SectionResult | None) -> Counter:
    return Counter(bd.cause for bd in sr.breakdowns.values()) if sr else Counter()


def compare(base: RunResult, new: RunResult, threshold_pct: float = 10.0, floor_us: float = 50.0,
            control: RunResult | None = None) -> DiffResult:
    from .explain import cause_text

    c_by = {s.name: s for s in control.sections} if control else {}
    b_by = {s.name: s for s in base.sections}
    n_by = {s.name: s for s in new.sections}
    out = []
    for name in list(b_by) + [n for n in n_by if n not in b_by]:
        b, n = b_by.get(name), n_by.get(name)
        sd = SectionDiff(name, b, n)
        out.append(sd)
        if n is None or not n.section.instances:
            sd.reasons.append("never finishes: still running at the end of the trace"
                              if n is not None and n.section.unfinished else "no longer runs")
            continue
        if b is None:
            sd.notes.append("new section, nothing to compare with")
            continue
        ctl = c_by.get(name)
        split = "after_tick" in b.stats and "after_tick" in n.stats
        for key, _ in METRICS:
            if key not in b.stats or key not in n.stats:
                continue
            for st in STATS:
                bv, nv = b.stats[key].get(st), n.stats[key].get(st)
                d = nv - bv
                noise = max(_half_noise(b, key, st), _half_noise(n, key, st))
                if ctl is not None and key in ctl.stats:
                    noise = max(noise, abs(ctl.stats[key].get(st) - bv))
                need = max(floor_us, bv * threshold_pct / 100.0, 2 * noise)
                worse, better = d > need, -d > need
                if split and key in PHASE_DEPENDENT:
                    worse = better = False
                sd.deltas.append(MetricDelta(key, st, bv, nv, worse, better, noise))
        if split:
            tw = {st: n.stats["tick_wait"].get(st) - b.stats["tick_wait"].get(st) for st in STATS}
            if abs(tw["p50"]) > floor_us:
                sd.notes.append(
                    f"waiting for the clock tick changed by {_fmt(tw['p50'])} at the median: the releases fall "
                    "at a different point of the timer tick in the two runs. That is timer resolution, "
                    "not a regression, so start latency and response time are compared after the tick.")

        for d in sd.deltas:
            if d.regressed:
                sd.reasons.append(f"{dict(METRICS)[d.metric]} {d.stat} {_fmt(d.base)} → {_fmt(d.new)}"
                                  f" (+{_fmt(d.delta)}" + (f", +{d.pct:.0f}%)" if d.pct is not None else ")"))
        nb, nn = b.miss_count, n.miss_count     # hung executions count too
        miss_noise = abs(ctl.miss_count - nb) if ctl is not None else 0
        if n.hung and not b.hung and not (ctl is not None and ctl.hung):
            sd.reasons.append(f"{len(n.hung)} execution(s) never finished (none did before)")
        if nn - nb > max(2, nb * threshold_pct / 100.0, 2 * miss_noise):
            grew = _causes(n) - _causes(b)
            why = ", ".join(f"{c} more by {cause_text(k)}" for k, c in grew.most_common(2))
            sd.reasons.append(f"deadline misses {nb} → {nn}" + (f" ({why})" if why else ""))
        elif nn != nb:
            sd.notes.append(f"deadline misses {nb} → {nn}" +
                            (f" (the control run of the base build had {ctl.miss_count})" if ctl is not None else ""))
        if ctl is not None and b.status == "PASS" and ctl.status == "FAIL":
            sd.notes.append("the base build itself failed its contract in the control run")
        if b.status == "PASS" and n.status == "FAIL" and (ctl is None or ctl.status == "PASS"):
            sd.reasons.append("contract passed before and fails now")
        if b.section.release_source != n.section.release_source:
            sd.notes.append(f"release times from {b.section.release_source} before, "
                            f"{n.section.release_source} now: response times are not directly comparable")
        sd.notes.extend(_attribution(sd))
    res = DiffResult(base, new, out, threshold_pct, floor_us, control=control)
    bi, ni = base.inversions, new.inversions
    if bi is not None and ni is not None and abs(ni.total_us - bi.total_us) > floor_us:
        res.notes.append(f"priority inversions {bi.count} → {ni.count} "
                         f"({_fmt(bi.total_us)} → {_fmt(ni.total_us)} in total)")
    return res


def _attribution(sd: SectionDiff) -> list[str]:
    """Which part of response time moved: the code itself, or its start."""
    d = {(x.metric, x.stat): x for x in sd.deltas}
    e = d.get(("exec", "p50"))
    if e and e.regressed:
        return [f"median execution time grew by {_fmt(e.delta)}: the code itself is slower"]
    for st in STATS:
        a = d.get(("after_tick", st))
        if a and a.regressed:
            return [f"the thread runs later after the clock tick ({st} +{_fmt(a.delta)}): look at "
                    "interrupt handling and interference, not the code"]
    for st in STATS:
        r, e, s = d.get(("response", st)), d.get(("exec", st)), d.get(("start_latency", st))
        if not r or not r.regressed or not e or not s:
            continue
        if e.delta >= 0.6 * r.delta:
            return [f"response time grew because execution grew ({st} exec +{_fmt(e.delta)}): "
                    "the code itself is slower"]
        if s.delta >= 0.6 * r.delta:
            return [f"response time grew because it starts later ({st} start latency +{_fmt(s.delta)}): "
                    "look at wake-up and interference, not the code"]
        return [f"response time grew from both a later start (+{_fmt(s.delta)}) and longer execution "
                f"(+{_fmt(e.delta)}) at {st}"]
    return []


def _fmt(us: float) -> str:
    a = abs(us)
    if a >= 10000:
        return f"{us / 1000:.2f} ms"
    if a >= 1000:
        return f"{us:.0f} µs"
    return f"{us:.1f} µs"


def render(res: DiffResult, out, color: bool = False) -> None:
    from .report_text import Style

    st = Style(color)
    b, n = res.base.trace, res.new.trace
    print(f"kevlens diff  (regression: > {res.threshold_pct:g}%, > {res.floor_us:g} µs and > 2× noise worse)",
          file=out)
    print(f"  base  {b.path}  ({b.header.nodename}, {b.duration_s:.3f} s)", file=out)
    print(f"  new   {n.path}  ({n.header.nodename}, {n.duration_s:.3f} s)", file=out)
    if res.control is not None:
        c = res.control.trace
        print(f"  ctrl  {c.path}  (base build again; base-vs-control spread counts as noise)", file=out)
    for sd in res.sections:
        badge = (st.red("WORSE") if sd.regressed else st.green("BETTER") if sd.improved else st.dim("SAME "))
        print(f"\n{badge}  {sd.name}", file=out)
        if sd.deltas:
            print(f"      {'':16s}{'':4s}{'base':>12s}{'new':>12s}{'change':>16s}{'noise':>11s}", file=out)
            for x in sd.deltas:
                pct = f"{x.pct:+.0f}%" if x.pct is not None else ""
                line = (f"      {dict(METRICS)[x.metric]:16s}{x.stat:4s}{_fmt(x.base):>12s}{_fmt(x.new):>12s}"
                        f"{(('+' if x.delta >= 0 else '') + _fmt(x.delta)):>11s} {pct:>4s}"
                        f"{('±' + _fmt(x.noise)) if x.noise else '':>11s}")
                print(st.red(line) if x.regressed else st.green(line) if x.improved else line, file=out)
        for r in sd.reasons:
            print(f"    {st.red('✗')} {r}", file=out)
        for note in sd.notes:
            print(f"    · {note}", file=out)
    for r in res.run_reasons:
        print(f"\n{st.red('WORSE')}  {r}", file=out)
    for note in res.notes:
        print(f"\n· {note}", file=out)
    print("", file=out)
    worse = [s.name for s in res.sections if s.regressed]
    if res.regressed:
        what = ", ".join(worse) if worse else "run-wide rules"
        print(st.red("REGRESSED") + f"  {what}", file=out)
    else:
        print(st.green("NO REGRESSION") + f"  {len(res.sections)} section(s) compared", file=out)


def to_dict(res: DiffResult) -> dict:
    return {
        "schema": "kevlens.diff/1",
        "base": res.base.trace.path, "new": res.new.trace.path,
        "control": res.control.trace.path if res.control is not None else None,
        "threshold_pct": res.threshold_pct, "floor_us": res.floor_us,
        "regressed": res.regressed,
        "run_reasons": res.run_reasons, "notes": res.notes,
        "sections": [{
            "name": s.name, "regressed": s.regressed, "improved": s.improved,
            "reasons": s.reasons, "notes": s.notes,
            "deltas": [{"metric": d.metric, "stat": d.stat, "base_us": round(d.base, 3),
                        "new_us": round(d.new, 3), "noise_us": round(d.noise, 3),
                        "regressed": d.regressed, "improved": d.improved}
                       for d in s.deltas],
        } for s in res.sections],
    }
