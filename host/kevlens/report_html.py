"""Self-contained HTML report: one file, no scripts or network fetches,
charts drawn as inline SVG so it opens anywhere, including CI artefact viewers."""
from __future__ import annotations

import html
import math

from .analysis import METRIC_LABELS, RunResult, SectionResult
from .explain import cause_text
from .report_text import fmt_us

E = html.escape

CSS = """
:root{--bg:#fbfbfa;--fg:#1d1d1f;--mut:#6e6e73;--line:#e3e3e0;--card:#fff;--ok:#1a7f37;--bad:#c62828;
--warn:#9a6700;--acc:#3b5bdb;--run:#3b5bdb;--wait:#e8590c;--sleep:#868e96;--blk:#ae3ec9}
@media (prefers-color-scheme:dark){:root{--bg:#141416;--fg:#ececec;--mut:#9a9aa0;--line:#2c2c30;--card:#1c1c1f;
--ok:#3fb950;--bad:#ff6b6b;--warn:#d29922;--acc:#748ffc;--run:#748ffc;--wait:#ff922b;--sleep:#adb5bd;--blk:#da77f2}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--fg);
font:15px/1.5 system-ui,-apple-system,"Segoe UI",Roboto,sans-serif}
main{max-width:1060px;margin:0 auto;padding:32px 24px 64px}
h1{font-size:26px;margin:0 0 4px;letter-spacing:-.01em}h2{font-size:20px;margin:0}
h3{font-size:13px;text-transform:uppercase;letter-spacing:.06em;color:var(--mut);margin:22px 0 8px;font-weight:600}
.mut{color:var(--mut)}.mono{font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;font-size:13px}
.verdict{display:flex;align-items:center;gap:14px;margin:22px 0 8px;padding:18px 20px;border-radius:12px;
background:var(--card);border:1px solid var(--line)}
.verdict b{font-size:22px}.pill{display:inline-block;padding:2px 10px;border-radius:99px;font-weight:700;
font-size:12px;letter-spacing:.05em;color:#fff}.PASS{background:var(--ok)}.FAIL{background:var(--bad)}
.INFO{background:var(--mut)}
.meta{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:10px;margin:14px 0 6px}
.meta div{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:10px 12px}
.meta span{display:block;font-size:12px;color:var(--mut)}.meta b{font-size:15px}
section.sec{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:22px 24px;margin-top:22px}
.sechead{display:flex;align-items:center;gap:12px;flex-wrap:wrap}
table{border-collapse:collapse;width:100%}td,th{padding:6px 10px;border-bottom:1px solid var(--line);text-align:right}
th{font-weight:600;color:var(--mut);font-size:12px}td:first-child,th:first-child{text-align:left}
.checks td{text-align:left}.ok{color:var(--ok);font-weight:700}.bad{color:var(--bad);font-weight:700}
.why{border-left:3px solid var(--bad);padding:4px 0 4px 14px;margin:6px 0}
.why p{margin:6px 0}.warn{border-left:3px solid var(--warn);padding:6px 14px;margin:14px 0;background:var(--card)}
svg text{fill:var(--mut);font:11px system-ui,sans-serif}svg .grid{stroke:var(--line)}
.legend{display:flex;gap:14px;flex-wrap:wrap;font-size:12px;color:var(--mut);margin:4px 0}
.legend i{display:inline-block;width:10px;height:10px;border-radius:2px;margin-right:5px;vertical-align:-1px}
footer{margin-top:40px;font-size:12px;color:var(--mut)}
"""


def _ticks(lo: float, hi: float, n: int = 5) -> list[float]:
    if hi <= lo:
        return [lo]
    raw = (hi - lo) / n
    mag = 10 ** math.floor(math.log10(raw))
    step = next(m * mag for m in (1, 2, 2.5, 5, 10) if m * mag >= raw)
    t = math.ceil(lo / step) * step
    out = []
    while t <= hi + 1e-9:
        out.append(t)
        t += step
    return out


def scatter(sr: SectionResult, tr, W=1000, H=240) -> str:
    """Each execution's response (or exec) time against time in the trace."""
    sec = sr.section
    key = "response" if sec.has_releases else "exec"
    pts = [(tr.rel_us(i.begin) / 1e6, (i.response_us if key == "response" else i.exec_us) or 0, i.missed, i.seq)
           for i in sec.instances]
    begins = {q: b for q, b, _ in sec.unfinished}
    hung = [(tr.rel_us(begins[q]) / 1e6, age, q) for q, age in sr.hung]
    if not pts and not hung:
        return ""
    L, R, T, B = 56, 12, 10, 28
    x0, x1 = 0.0, max([tr.duration_s] + [p[0] for p in pts]) or 1.0
    dl = sr.contract.deadline_us if sr.contract else None
    y1 = max([p[1] for p in pts] + [dl or 0]) * 1.08 or 1.0
    y0 = min([0.0] + [p[1] for p in pts])
    X = lambda x: L + (x - x0) / (x1 - x0) * (W - L - R)
    Y = lambda y: T + (1 - (y - y0) / (y1 - y0)) * (H - T - B)
    o = [f'<svg viewBox="0 0 {W} {H}" width="100%" role="img" aria-label="{key} time per execution">']
    for t in _ticks(y0, y1):
        o.append(f'<line class="grid" x1="{L}" x2="{W - R}" y1="{Y(t):.1f}" y2="{Y(t):.1f}"/>'
                 f'<text x="{L - 6}" y="{Y(t) + 4:.1f}" text-anchor="end">{t:g}</text>')
    for t in _ticks(x0, x1, 8):
        o.append(f'<text x="{X(t):.1f}" y="{H - 8}" text-anchor="middle">{t:g} s</text>')
    if dl is not None:
        o.append(f'<line x1="{L}" x2="{W - R}" y1="{Y(dl):.1f}" y2="{Y(dl):.1f}" stroke="var(--bad)" '
                 f'stroke-dasharray="5 4"/><text x="{W - R}" y="{Y(dl) - 5:.1f}" text-anchor="end" '
                 f'style="fill:var(--bad)">deadline {dl:g} µs</text>')
    for x, y, miss, seq in pts:
        if miss:
            continue
        o.append(f'<circle cx="{X(x):.1f}" cy="{Y(y):.1f}" r="1.8" fill="var(--acc)" opacity=".55"/>')
    for x, y, miss, seq in pts:
        if miss:
            o.append(f'<circle cx="{X(x):.1f}" cy="{Y(y):.1f}" r="4" fill="var(--bad)">'
                     f'<title>#{seq} at {x:.4f} s: {y:.1f} µs (missed)</title></circle>')
    for x, age, seq in hung:       # no response time: drawn at its age, or at the top edge
        o.append(f'<path d="M{X(x) - 6:.1f} {Y(min(age, y1)) + 10:.1f}l6 -10l6 10z" fill="none" '
                 f'stroke="var(--bad)" stroke-width="2"><title>#{seq} at {x:.4f} s: never finished, '
                 f'{age:.0f} µs so far</title></path>')
    o.append(f'<text x="12" y="{T + 8}" transform="rotate(-90 12 {T + 8})" text-anchor="end">µs</text></svg>')
    return "".join(o)


def histogram(sr: SectionResult, W=1000, H=150, bins=60) -> str:
    vals = sr.section.values("exec")
    if len(vals) < 2:
        return ""
    lo, hi = min(vals), max(vals)
    if hi == lo:
        hi = lo + 1
    w = (hi - lo) / bins
    counts = [0] * bins
    for v in vals:
        counts[min(bins - 1, int((v - lo) / w))] += 1
    L, R, T, B = 56, 12, 8, 26
    cm = max(counts)
    bw = (W - L - R) / bins
    o = [f'<svg viewBox="0 0 {W} {H}" width="100%" role="img" aria-label="execution time histogram">']
    for k, c in enumerate(counts):
        if c:
            h = (H - T - B) * (math.log1p(c) / math.log1p(cm))
            o.append(f'<rect x="{L + k * bw + .5:.1f}" y="{H - B - h:.1f}" width="{bw - 1:.1f}" height="{h:.1f}" '
                     f'fill="var(--acc)" opacity=".8"><title>{lo + k * w:.0f}–{lo + (k + 1) * w:.0f} µs: {c}</title></rect>')
    for t in _ticks(lo, hi, 8):
        x = L + (t - lo) / (hi - lo) * (W - L - R)
        o.append(f'<text x="{x:.1f}" y="{H - 8}" text-anchor="middle">{t:g} µs</text>')
    o.append(f'<text x="{L - 6}" y="{T + 10}" text-anchor="end">log n</text></svg>')
    return "".join(o)


def breakdown_bars(sr: SectionResult, W=1000) -> str:
    bds = sorted(sr.breakdowns.values(), key=lambda b: -b.window_us)[:12]
    if not bds:
        return ""
    L, R, rowh = 80, 12, 22
    H = rowh * len(bds) + 26
    dl = sr.contract.deadline_us if sr.contract else None
    mx = max(max(b.window_us for b in bds), dl or 0) * 1.05
    X = lambda v: L + v / mx * (W - L - R)
    o = [f'<svg viewBox="0 0 {W} {H}" width="100%" role="img" aria-label="where the time went in missed executions">']
    for r, b in enumerate(bds):
        y = 4 + r * rowh
        x = L
        o.append(f'<text x="{L - 8}" y="{y + 13}" text-anchor="end">#{b.seq}</text>')
        parts = [("late wake-up", b.late_wakeup_us, "var(--sleep)"), ("waiting for CPU", b.cpu_wait_us, "var(--wait)")]
        parts += [(f"blocked {k}", v, "var(--blk)") for k, v in b.blocked_us.items()]
        parts.append(("running", b.running_us, "var(--run)"))
        for name, v, col in parts:
            if v <= 0:
                continue
            w = X(v) - L
            o.append(f'<rect x="{x:.1f}" y="{y}" width="{w:.1f}" height="16" fill="{col}">'
                     f'<title>#{b.seq} {name}: {v:.0f} µs</title></rect>')
            x += w
    if dl:
        o.append(f'<line x1="{X(dl):.1f}" x2="{X(dl):.1f}" y1="0" y2="{H - 22}" stroke="var(--bad)" '
                 f'stroke-dasharray="4 3"/><text x="{X(dl):.1f}" y="{H - 8}" text-anchor="middle" '
                 f'style="fill:var(--bad)">deadline</text>')
    o.append("</svg>")
    legend = ('<div class="legend"><span><i style="background:var(--sleep)"></i>late wake-up</span>'
              '<span><i style="background:var(--wait)"></i>waiting for a CPU</span>'
              '<span><i style="background:var(--blk)"></i>blocked</span>'
              '<span><i style="background:var(--run)"></i>running</span></div>')
    return legend + "".join(o)


def _section(rr: RunResult, sr: SectionResult) -> str:
    tr = rr.trace
    sec = sr.section
    o = [f'<section class="sec" id="s-{E(sr.name)}"><div class="sechead">'
         f'<span class="pill {sr.status}">{sr.status}</span><h2>{E(sr.name)}</h2>']
    if sr.contract and sr.contract.description:
        o.append(f'<span class="mut">{E(sr.contract.description)}</span>')
    o.append("</div>")
    threads = ", ".join(tr.thread_label(t) for t in sorted(sec.threads)) or "-"
    per = f" · period {sec.period_us:g} µs" if sec.period_us else ""
    o.append(f'<p class="mut">{len(sec.instances):,} executions on <span class="mono">{E(threads)}</span>{per}</p>')

    if sr.explanations:
        o.append('<h3>Why it failed</h3><div class="why">')
        o += [f"<p>{E(x)}</p>" for x in sr.explanations]
        o.append("</div>")

    if sr.checks:
        o.append('<h3>Contract</h3><table class="checks"><tr><th></th><th>check</th><th>measured</th>'
                 '<th>limit</th><th></th></tr>')
        for c in sr.checks:
            mark = '<span class="ok">✓</span>' if c.passed else '<span class="bad">✗</span>'
            m = fmt_us(c.measured) if c.unit == "µs" else E(str(c.measured))
            lim = fmt_us(c.limit) if c.unit == "µs" else f"≥ {c.limit}"
            o.append(f"<tr><td>{mark}</td><td>{E(c.label)}</td><td>{m}</td><td>{lim}</td>"
                     f'<td class="mut">{E(c.detail)}</td></tr>')
        o.append("</table>")

    if sr.stats:
        o.append('<h3>Distribution</h3><table><tr><th></th><th>n</th><th>min</th><th>p50</th><th>p90</th>'
                 '<th>p99</th><th>p99.9</th><th>max</th><th>mean</th></tr>')
        for m in ("exec", "start_latency", "tick_wait", "after_tick", "response", "period"):
            s = sr.stats.get(m)
            if s:
                o.append(f"<tr><td>{METRIC_LABELS[m]}</td><td>{s.n:,}</td>" + "".join(
                    f"<td>{fmt_us(s.get(k))}</td>" for k in ("min", "p50", "p90", "p99", "p999", "max", "mean")) +
                    "</tr>")
        o.append("</table>")

    if sec.instances:
        what = "Response time (release to end)" if sec.has_releases else "Execution time"
        o.append(f"<h3>{what} of every execution</h3>{scatter(sr, tr)}")
        o.append(f"<h3>Execution time histogram</h3>{histogram(sr)}")
    if sr.breakdowns:
        o.append(f"<h3>Where the time went in missed executions</h3>{breakdown_bars(sr)}")
        o.append('<table><tr><th>execution</th><th>at</th><th>response</th><th>late wake-up</th>'
                 '<th>waiting for CPU</th><th>blocked</th><th>running</th><th>main cause</th></tr>')
        insts = {i.seq: i for i in sec.instances}
        for b in sorted(sr.breakdowns.values(), key=lambda b: -b.window_us)[:20]:
            i = insts[b.seq]
            blk = ", ".join(f"{k} {v:.0f}" for k, v in b.blocked_us.items()) or "-"
            o.append(f"<tr><td>#{b.seq}</td><td>{tr.rel_us(i.begin) / 1e6:.4f} s</td><td>{fmt_us(i.response_us)}</td>"
                     f"<td>{fmt_us(b.late_wakeup_us)}</td><td>{fmt_us(b.cpu_wait_us)}</td><td>{E(blk)}</td>"
                     f"<td>{fmt_us(b.running_us)}</td><td>{E(cause_text(b.cause))}</td></tr>")
        o.append("</table>")
    o.append("</section>")
    return "".join(o)


def _inversions(rr: RunResult) -> str:
    from .blocking import describe_wait

    inv = rr.inversions
    if inv is None or not inv.count:
        return ""
    tr = rr.trace
    worst = sorted((w for w in rr.waits if w.is_inversion), key=lambda w: -w.inverted)[:8]
    rows = "".join(
        f"<tr><td>{tr.rel_us(w.start) / 1e6:.4f} s</td><td>{E(tr.thread_label(w.waiter))}</td>"
        f"<td>{w.waiter_prio}</td><td>{E(tr.thread_label(w.holder)) if w.holder else '?'}</td>"
        f"<td>{fmt_us(tr.us(w.end - w.start))}</td><td class=bad>{fmt_us(tr.us(w.inverted))}</td>"
        f"<td>{E(', '.join(f'{tr.thread_label(k)} ({p})' for k, p, _ in w.culprits[:2]))}</td></tr>"
        for w in worst)
    return (f'<section class="sec"><div class="sechead"><span class="pill FAIL">INVERSION</span>'
            f'<h2>Priority inversion</h2></div><p>{inv.count:,} wait(s) where a lower-priority thread '
            f'ran while the lock holder was ready: {fmt_us(inv.total_us)} in total.</p>'
            f'<div class="why"><p>{E(describe_wait(tr, worst[0]))}</p></div>'
            '<h3>Worst inversions</h3><table><tr><th>at</th><th>waiter</th><th>prio</th><th>holder</th>'
            f'<th>wait</th><th>inverted</th><th>ran instead</th></tr>{rows}</table></section>')


def render(rr: RunResult) -> str:
    tr, h = rr.trace, rr.trace.header
    if not rr.contracts:
        verdict, word = "INFO", "No contracts: measurements only"
    elif rr.passed:
        verdict, word = "PASS", f"All {len(rr.checked)} section(s) met their timing contracts"
    else:
        verdict = "FAIL"
        word = (f"{len(rr.failed)} of {len(rr.checked)} section(s) failed" if rr.failed
                else "The trace is unusable")
    o = ["<!DOCTYPE html><html lang=en><head><meta charset=utf-8>",
         '<meta name=viewport content="width=device-width,initial-scale=1">',
         f"<title>kevlens · {verdict} · {E(tr.path.rsplit('/', 1)[-1])}</title><style>{CSS}</style></head><body><main>",
         f'<h1>kevlens timing report</h1><div class="mut mono">{E(tr.path)}</div>',
         f'<div class="verdict"><span class="pill {verdict}">{verdict}</span><b>{E(word)}</b></div>',
         '<div class="meta">',
         f"<div><span>target</span><b>QNX {E(h.release)}</b> · {E(h.nodename)}</div>",
         f"<div><span>machine</span><b>{E(h.machine)}</b> · {h.cpus} CPU</div>",
         f"<div><span>captured</span><b>{E(h.date) or '-'}</b></div>",
         f"<div><span>trace</span><b>{tr.duration_s:.3f} s</b> · {len(tr.events):,} events</div>",
         f"<div><span>dropped events</span><b class=\"{'bad' if tr.dropped else 'ok'}\">{tr.dropped:,}</b></div>",
         f"<div><span>contracts</span><b class=mono>{E(rr.contracts.path) if rr.contracts else 'none'}</b></div>",
         "</div>"]
    for c in rr.trace_checks:
        if not c.passed:
            o.append(f'<div class="warn"><b class="bad">Trace unusable:</b> {E(c.label)}. {E(c.detail)}</div>')
    for w in rr.warnings:
        o.append(f'<div class="warn"><b>Warning:</b> {E(w)}</div>')
    o.append(_inversions(rr))
    for sr in rr.sections:
        o.append(_section(rr, sr))
    o.append(f'<footer>Generated by kevlens {E(rr.version)} from a QNX kernel trace exported with '
             f'{E(h.exporter)}. Times are derived from {h.cycles_per_sec:,} Hz CPU cycle timestamps. '
             '<a href="https://github.com/CyberSarvesh/kevlens">github.com/CyberSarvesh/kevlens</a></footer>')
    o.append("</main></body></html>\n")
    return "".join(o)


def write_html(rr: RunResult, path: str) -> None:
    with open(path, "w", encoding="utf-8") as f:
        f.write(render(rr))
