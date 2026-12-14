/* kevlens ui. Every number on screen comes from the server's analysis of a
   real trace (host/kevlens/ui/server.py); the page only draws it. */
"use strict";

const $ = (s, r = document) => r.querySelector(s);
const esc = s => String(s ?? "").replace(/[&<>"]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
async function api(path) {
  const r = await fetch(path);
  const j = await r.json();
  if (!r.ok) throw new Error(j.error || r.statusText);
  return j;
}
function fmt(us) {
  if (us == null || isNaN(us)) return "–";
  const a = Math.abs(us);
  if (a >= 1e6) return (us / 1e6).toFixed(3) + " s";
  if (a >= 1000) return (us / 1000).toFixed(a >= 1e5 ? 0 : a >= 1e4 ? 1 : 2) + " ms";
  return (a >= 100 ? us.toFixed(0) : us.toFixed(1)) + " µs";
}
const plural = (n, w) => `${n.toLocaleString()} ${w}${n === 1 ? "" : "s"}`;
const css = n => getComputedStyle(document.documentElement).getPropertyValue(n).trim();
const C = {};
function loadColors() {
  for (const k of ["paper", "sheet", "ink", "graphite", "rule", "faint", "signal", "deadline", "ready", "blocked", "kernel", "pass"])
    C[k] = css("--" + k);
}
const OTHER = ["#7A8B99", "#A27C4B", "#5E8C6A", "#8F6D9E", "#B5655B", "#4F7F8F"];
function hashColor(id) {
  let h = 0;
  for (const c of id) h = (h * 31 + c.charCodeAt(0)) >>> 0;
  return OTHER[h % OTHER.length];
}
const BLOCKED = new Set(["MUTEX", "REPLY", "SEND", "SEM", "CONDVAR", "JOIN", "INTR", "MUON_MUTEX", "SEND_NOTIFY", "WAITPAGE", "WAITCTX"]);
const CAUSE_COLOR = { late_wakeup: "#9AA3AC", cpu_wait: "#D99A00", long_exec: "#1F5FBF", priority_inversion: "#C8102E" };

const S = { runs: [], sums: {}, run: null, section: null, seq: null, exec: null, tab: "run" };

// ---------------------------------------------------------------- routing
function readHash() {
  const h = new URLSearchParams(location.hash.slice(1));
  return { run: h.get("run"), section: h.get("s"), seq: h.has("seq") ? +h.get("seq") : null, tab: h.get("tab") || "run" };
}
function writeHash() {
  const h = new URLSearchParams();
  if (S.run) h.set("run", S.run);
  if (S.section) h.set("s", S.section);
  if (S.seq != null) h.set("seq", S.seq);
  if (S.tab !== "run") h.set("tab", S.tab);
  history.replaceState(null, "", "#" + h.toString());
}

// ---------------------------------------------------------------- tooltip
const tip = $("#tip");
function showTip(html, ev) {
  tip.innerHTML = html;
  tip.hidden = false;
  const r = tip.getBoundingClientRect();
  let x = ev.clientX + 14, y = ev.clientY + 14;
  if (x + r.width > innerWidth - 8) x = ev.clientX - r.width - 14;
  if (y + r.height > innerHeight - 8) y = ev.clientY - r.height - 14;
  tip.style.left = x + "px";
  tip.style.top = y + "px";
}
const hideTip = () => { tip.hidden = true; };

// ---------------------------------------------------------------- rail
function verdictMark(sum) {
  if (!sum) return `<span class="v info">…</span>`;
  return sum.passed ? `<span class="v pass">passes</span>` : `<span class="v fail">fails</span>`;
}
function renderRail() {
  const rail = $("#rail");
  let h = `<h2>Captures</h2>`;
  for (const r of S.runs) {
    h += `<button class="pick" data-run="${esc(r.id)}" aria-current="${r.id === S.run}">
      <span class="t">${esc(r.label)}</span>${verdictMark(S.sums[r.id])}
      <span class="s">${esc(r.id)}</span></button>`;
  }
  const sum = S.sums[S.run];
  if (sum) {
    h += `<h2>Sections</h2>`;
    for (const s of sum.sections) {
      const n = s.x.seq.length + s.hung.length, m = s.x.missed.reduce((a, b) => a + b, s.hung.length);
      const st = s.status === "FAIL" ? "fail" : s.status === "PASS" ? "pass" : "info";
      const what = !n ? "never ran" : s.status === "INFO" ? "no contract" : m ? `${m} of ${n} missed` : `${n.toLocaleString()} on time`;
      h += `<button class="pick" data-section="${esc(s.name)}" aria-current="${s.name === S.section}">
        <span class="t">${esc(s.name)}</span><span class="v ${st}">${s.status.toLowerCase()}</span>
        <span class="s">${what}</span></button>`;
    }
    const rules = sum.rules.filter(r => r.key !== "complete");
    if (rules.length) {
      h += `<h2>Run-wide rules</h2>`;
      for (const r of rules)
        h += `<div class="rule"><span class="${r.passed ? "pass" : "fail"}">${r.passed ? "✓" : "✗"}</span> ${esc(r.label)}${r.measured != null ? `: worst <span class="num">${fmt(r.measured)}</span>` : ""}</div>`;
    }
    h += `<h2>Priority inversions</h2>`;
    if (!sum.inversions.count) h += `<div class="empty">None in this trace.</div>`;
    else {
      h += `<div class="empty">${plural(sum.inversions.count, "wait")}, ${fmt(sum.inversions.total_us)} in total. Worst:</div>`;
      for (const w of sum.inversions.worst.slice(0, 8)) {
        const wt = sum.threads[w.waiter], c = w.culprits[0] && sum.threads[w.culprits[0].id];
        h += `<button class="pick" data-wait="${w.n}">
          <span class="t">${esc(wt ? wt.name : w.waiter)} waited ${fmt(w.wait_us)}</span><span class="v fail num">${fmt(w.inverted_us)}</span>
          <span class="s">at ${(w.t / 1e6).toFixed(4)} s${c ? `, ${esc(c.name)} (prio ${w.culprits[0].prio}) ran instead` : ""}</span></button>`;
      }
    }
  }
  rail.innerHTML = h;
}
$("#rail").addEventListener("click", async e => {
  const b = e.target.closest("button");
  if (!b) return;
  if (b.dataset.run) return selectRun(b.dataset.run);
  if (b.dataset.section) return selectSection(b.dataset.section);
  if (b.dataset.wait) {
    const t = await api(`/api/run/${S.run}/wait/${b.dataset.wait}`);
    if (t.section) { setTab("run"); S.section = t.section; renderRail(); renderRun(); selectExec(t.seq); }
  }
});

// ---------------------------------------------------------------- tabs
function setTab(t) {
  S.tab = t;
  for (const b of document.querySelectorAll(".tabs button")) b.setAttribute("aria-selected", b.dataset.tab === t);
  for (const v of ["run", "timeline", "compare"]) $("#view-" + v).hidden = v !== t;
  if (t === "timeline") Timeline.show();
  if (t === "compare") Compare.show();
  writeHash();
}
document.querySelector(".tabs").addEventListener("click", e => {
  const b = e.target.closest("button[data-tab]");
  if (b) setTab(b.dataset.tab);
});

// ---------------------------------------------------------------- run
async function summary(id) {
  if (!S.sums[id]) S.sums[id] = await api(`/api/run/${id}`);
  return S.sums[id];
}
async function selectRun(id, section, seq) {
  S.run = id; S.exec = null;
  renderRail();
  const v = $("#view-run");
  const info = S.runs.find(r => r.id === id);
  v.innerHTML = `<div class="loading">Analysing ${esc(info ? info.label : id)}…</div>`;
  let sum;
  try { sum = await summary(id); } catch (err) { v.innerHTML = `<div class="error">${esc(err.message)}</div>`; return; }
  if (S.run !== id) return;
  const t = sum.trace;
  $("#system").textContent = `QNX ${t.qnx_release} on ${t.node}, ${t.cpus} CPUs, ${t.duration_s.toFixed(2)} s, ${t.events.toLocaleString()} kernel events`;
  const pick = sum.sections.find(s => s.name === section) || sum.sections.find(s => s.status === "FAIL")
    || sum.sections.find(s => s.status === "PASS") || sum.sections[0];
  S.section = pick ? pick.name : null;
  renderRail();
  renderRun();
  if (pick) selectExec(seq != null && pick.x.seq.includes(seq) ? seq : pick.default_seq);
  if (S.tab === "timeline") Timeline.show(true);
}
function selectSection(name) {
  S.section = name; S.exec = null;
  renderRail(); renderRun();
  selectExec(curSection().default_seq);
}
const curSection = () => S.sums[S.run]?.sections.find(s => s.name === S.section);
function worstIndex(sec, onlyMissed) {
  const x = sec.x, val = x.response[0] != null ? x.response : x.exec;
  let best = -1;
  for (let i = 0; i < x.seq.length; i++) {
    if (onlyMissed && !x.missed[i]) continue;
    if (best < 0 || val[i] > val[best]) best = i;
  }
  return best;
}
function worstSeq(sec) {
  if (!sec || !sec.x.seq.length) return null;
  const i = worstIndex(sec, true);
  return sec.x.seq[i >= 0 ? i : worstIndex(sec, false)];
}

function headline(sum, sec) {
  const failedRules = sum.rules.filter(r => r.key !== "complete" && !r.passed);
  if (!sec) return { h: sum.passed ? "Every rule passed" : "A run-wide rule failed", lede: "" };
  const hung = sec.hung.length;
  const n = sec.x.seq.length + hung, m = sec.x.missed.reduce((a, b) => a + b, hung);
  const resp = sec.stats.response || sec.stats.exec;
  let h;
  if (!n) return { h: `${sec.name} never ran`, lede: "The contract names it, but the trace holds no execution of it." };
  if (sec.status === "INFO") h = `${sec.name}: ${plural(n, "execution")}, no contract`;
  else if (m) h = `${sec.name} missed ${m} of ${n.toLocaleString()} deadlines`;
  else if (sec.status === "FAIL") h = `${sec.name} met its deadlines but broke a limit`;
  else h = `${sec.name} met all ${n.toLocaleString()} deadlines`;
  let lede = sec.summary ? sec.summary.replace(/^\d+ miss\(es\): /, "Causes: ") : "";
  if (!m && resp && sec.deadline_us) lede = `Worst response ${fmt(resp.max)} against a ${fmt(sec.deadline_us)} deadline; p99 ${fmt(resp.p99)}.`;
  if (hung && /miss\(es\)/.test(sec.summary)) lede += ` ${plural(hung, "execution")} never finished.`;
  for (const r of failedRules) {
    if (r.key === "priority_inversion")
      lede += ` ${plural(sum.inversions.count, "priority inversion")}; the worst lasted ${fmt(r.measured)}.`;
    else lede += ` ${r.detail}.`;
  }
  return { h, lede: lede.trim() };
}

function renderRun() {
  const v = $("#view-run"), sum = S.sums[S.run], sec = curSection();
  if (!sum) return;
  const hl = headline(sum, sec);
  const info = S.runs.find(r => r.id === S.run);
  let h = `<div class="verdict">
    <h1>${esc(hl.h)}</h1>
    <div class="stamp ${sum.passed ? "pass" : "fail"}">${sum.passed ? "PASS" : "FAIL"}</div>
    <p class="lede">${esc(hl.lede || info?.note || "")}</p></div>`;
  if (!sec) { v.innerHTML = h; return; }
  if (!sec.x.seq.length) { v.innerHTML = h + `<section class="sheet"><div class="stats">${statsTable(sec)}</div></section>`; return; }
  const useResp = sec.x.response[0] != null;
  h += `<section class="sheet"><header><h2>Every execution</h2>
      <span class="sub">${useResp ? "response time" : "execution time"} of each run of ${esc(sec.name)}, in trace order. Click one to take it apart.</span></header>
    <div class="overview"><div><div class="strip"><canvas id="strip" aria-label="Response time of every execution"></canvas></div>
      <div class="legend"><span><i style="background:${C.graphite}"></i>on time</span><span><i style="background:${C.deadline}"></i>missed</span>
      ${sec.hung.length ? `<span style="color:${C.deadline}">△ never finished</span>` : ""}
      ${sec.deadline_us ? `<span><i style="background:none;border-top:2px dashed ${C.deadline};height:0;width:16px"></i>deadline ${fmt(sec.deadline_us)}</span>` : ""}</div></div>
    <div class="stats">${statsTable(sec)}</div></div></section>
    <section class="sheet" id="dissect"><div class="loading" style="padding:20px">Loading execution…</div></section>`;
  v.innerHTML = h;
  Strip.draw();
}
function statsTable(sec) {
  const rows = [["exec", "execution"], ["start_latency", "start latency"], ["tick_wait", "  to clock tick"], ["after_tick", "  after tick"], ["response", "response"]];
  let h = `<table><tr><th>µs</th><th>p50</th><th>p99</th><th>max</th></tr>`;
  for (const [k, l] of rows) {
    const s = sec.stats[k];
    if (!s) continue;
    h += `<tr><td>${l.startsWith("  ") ? "&emsp;" + esc(l.trim()) : esc(l)}</td><td>${fmt(s.p50)}</td><td>${fmt(s.p99)}</td><td>${fmt(s.max)}</td></tr>`;
  }
  h += `</table><ul class="checks">`;
  for (const c of sec.checks)
    h += `<li><span class="m ${c.passed ? "pass" : "fail"}">${c.passed ? "✓" : "✗"}</span><span>${esc(c.label)}${c.measured != null ? `: <span class="num">${c.unit === "µs" ? fmt(c.measured) : c.measured.toLocaleString()}</span>` : ""}${c.detail ? ` <span style="color:var(--graphite)">(${esc(c.detail)})</span>` : ""}</span></li>`;
  return h + `</ul>`;
}

// strip chart: one dot per execution
const Strip = {
  pts: [],
  draw() {
    const cv = $("#strip"), sec = curSection();
    if (!cv || !sec) return;
    const dpr = devicePixelRatio || 1, W = cv.clientWidth, H = cv.clientHeight;
    cv.width = W * dpr; cv.height = H * dpr;
    const g = cv.getContext("2d");
    g.scale(dpr, dpr);
    const x = sec.x, val = x.response[0] != null ? x.response : x.exec;
    const t0 = 0, t1 = S.sums[S.run].trace.duration_s * 1e6;
    let vmax = Math.max(...val.filter(v => v != null));
    if (sec.deadline_us) vmax = Math.max(vmax, sec.deadline_us * 1.2);
    vmax *= 1.06;
    const L = 58, R = 12, T = 10, B = 24;
    const X = t => L + (t - t0) / (t1 - t0) * (W - L - R), Y = v => T + (1 - v / vmax) * (H - T - B);
    g.font = `13px ${css("--cond")}`;
    g.fillStyle = C.graphite; g.strokeStyle = C.faint; g.lineWidth = 1;
    for (const v of niceTicks(0, vmax, 5)) {
      const y = Math.round(Y(v)) + .5;
      g.beginPath(); g.moveTo(L, y); g.lineTo(W - R, y); g.stroke();
      g.textAlign = "right"; g.fillText(fmt(v), L - 6, y + 4);
    }
    g.textAlign = "center";
    for (const t of niceTicks(t0, t1, 8)) g.fillText((t / 1e6).toFixed(1) + " s", X(t), H - 6);
    if (sec.deadline_us) {
      const y = Math.round(Y(sec.deadline_us)) + .5;
      g.strokeStyle = C.deadline; g.setLineDash([5, 4]); g.lineWidth = 1.5;
      g.beginPath(); g.moveTo(L, y); g.lineTo(W - R, y); g.stroke(); g.setLineDash([]);
    }
    this.pts = [];
    for (let i = 0; i < val.length; i++) {
      if (val[i] == null) continue;
      const px = X(x.begin[i]), py = Y(val[i]);
      this.pts.push([px, py, i]);
      g.fillStyle = x.missed[i] ? C.deadline : "rgba(91,102,114,.55)";
      g.beginPath(); g.arc(px, py, x.missed[i] ? 2.6 : 2, 0, 7); g.fill();
    }
    this.hung = [];
    for (const u of sec.hung) {   // no response time: drawn at its age, or at the top edge
      const px = X(u.begin), py = Y(Math.min(u.us, vmax));
      this.hung.push([px, py, u]);
      g.strokeStyle = C.deadline; g.lineWidth = 2;
      g.beginPath(); g.moveTo(px - 6, py + 10); g.lineTo(px, py); g.lineTo(px + 6, py + 10); g.closePath(); g.stroke();
    }
    const si = x.seq.indexOf(S.seq);
    if (si >= 0 && val[si] != null) {
      g.strokeStyle = C.signal; g.lineWidth = 2;
      g.beginPath(); g.arc(X(x.begin[si]), Y(val[si]), 7, 0, 7); g.stroke();
      g.beginPath(); g.moveTo(X(x.begin[si]), T); g.lineTo(X(x.begin[si]), H - B); g.globalAlpha = .25; g.stroke(); g.globalAlpha = 1;
    }
  },
  hit(ev) {
    const r = ev.target.getBoundingClientRect(), mx = ev.clientX - r.left, my = ev.clientY - r.top;
    let best = null, bd = 1e9;
    for (const [px, py, i] of this.pts) {
      const d = (px - mx) ** 2 + ((py - my) / 3) ** 2;
      if (d < bd) { bd = d; best = i; }
    }
    return bd < 400 ? best : null;
  },
  hungAt(ev) {
    const r = ev.target.getBoundingClientRect(), mx = ev.clientX - r.left, my = ev.clientY - r.top;
    const h = (this.hung || []).find(([px, py]) => Math.abs(px - mx) < 9 && my > py - 4 && my < py + 14);
    return h ? h[2] : null;
  },
};
document.addEventListener("mousemove", ev => {
  if (ev.target.id !== "strip") return;
  const i = Strip.hit(ev), sec = curSection();
  const u = Strip.hungAt(ev);
  if (u) return showTip(`<b>#${u.seq}</b> at ${(u.begin / 1e6).toFixed(4)} s<br><span style="color:#FF8A9A">never finished</span>: <span class="num">${fmt(u.us)}</span> so far`, ev);
  if (i == null) return hideTip();
  const x = sec.x;
  showTip(`<b>#${x.seq[i]}</b> at ${(x.begin[i] / 1e6).toFixed(4)} s<br>response <span class="num">${fmt(x.response[i])}</span>, ran <span class="num">${fmt(x.exec[i])}</span>
    ${x.missed[i] ? `<br><span style="color:#FF8A9A">missed: ${esc((x.cause[i] || "").replace("_", " "))}</span>` : ""}`, ev);
});
document.addEventListener("mouseout", ev => { if (ev.target.id === "strip") hideTip(); });
document.addEventListener("click", ev => {
  if (ev.target.id !== "strip") return;
  const i = Strip.hit(ev);
  if (i != null) selectExec(curSection().x.seq[i]);
});

// ---------------------------------------------------------------- one execution
let execToken = 0;
async function selectExec(seq) {
  if (seq == null) return;
  S.seq = seq; writeHash(); Strip.draw();
  const tok = ++execToken;
  let ex;
  try { ex = await api(`/api/run/${S.run}/exec?section=${encodeURIComponent(S.section)}&seq=${seq}`); }
  catch (err) { const d = $("#dissect"); if (d) d.innerHTML = `<div class="error" style="padding:20px">${esc(err.message)}</div>`; return; }
  if (tok !== execToken) return;
  S.exec = ex;
  renderExec(true);
}
function nextMiss(dir) {
  const sec = curSection(), x = sec.x;
  let i = x.seq.indexOf(S.seq);
  for (let k = 0; k < x.seq.length; k++) {
    i = (i + dir + x.seq.length) % x.seq.length;
    if (x.missed[i]) return x.seq[i];
  }
  return null;
}
function renderExec(animate) {
  const d = $("#dissect"), ex = S.exec, sec = curSection();
  if (!d || !ex) return;
  const nb = ex.numbers, anyMiss = sec.x.missed.some(Boolean);
  const title = `#${ex.seq} of ${esc(ex.section)}`;
  const sub = nb.missed ? `missed its deadline by ${fmt(nb.response - nb.deadline)}` :
    nb.response != null ? `on time, ${fmt(nb.response)} after its release` : `ran ${fmt(nb.exec)}`;
  d.innerHTML = `<header><h2>${title}</h2><span class="sub ${nb.missed ? "fail" : ""}">${sub}</span>
    <div class="tools">
      <button class="btn" data-go="prev" ${ex.prev == null ? "disabled" : ""} title="Previous execution (←)">Previous</button>
      <button class="btn" data-go="next" ${ex.next == null ? "disabled" : ""} title="Next execution (→)">Next</button>
      ${anyMiss ? `<button class="btn" data-go="miss" title="Next missed execution (m)">Next miss</button>` : ""}
      <button class="btn" data-go="worst" title="Worst execution (w)">Worst</button>
      <button class="btn" data-go="timeline" title="Show this window in the CPU timeline">Open in timeline</button>
    </div></header>
    <div class="diagram" id="diagram"></div>
    <div class="story" id="story"></div>`;
  Diagram.render($("#diagram"), ex, animate);
  renderStory($("#story"), ex);
}
document.addEventListener("click", e => {
  const b = e.target.closest("[data-go]");
  if (!b || !S.exec) return;
  const ex = S.exec, g = b.dataset.go;
  if (g === "prev") selectExec(ex.prev);
  if (g === "next") selectExec(ex.next);
  if (g === "miss") selectExec(nextMiss(1));
  if (g === "worst") selectExec(worstSeq(curSection()));
  if (g === "timeline") { Timeline.view = [ex.lo, ex.hi]; Timeline.key = S.run; setTab("timeline"); }
});
document.addEventListener("keydown", e => {
  if (S.tab !== "run" || !S.exec || e.target.closest("select, input, textarea")) return;
  if (e.key === "ArrowLeft" && S.exec.prev != null) selectExec(S.exec.prev);
  else if (e.key === "ArrowRight" && S.exec.next != null) selectExec(S.exec.next);
  else if (e.key === "m") selectExec(nextMiss(1));
  else if (e.key === "w") selectExec(worstSeq(curSection()));
  else return;
  e.preventDefault();
});

function roleColor(why, role) {
  if (why === "focus") return C.signal;
  if (why === "holder") return C.blocked;
  if (why === "ran instead") return C.deadline;
  return role === "subject" ? "#6F93CF" : C.kernel;
}

// the datasheet timing diagram
const Diagram = {
  render(host, ex, animate) {
    const W = Math.max(640, host.clientWidth), G = 210, R = 20;
    const lo = ex.lo, hi = ex.hi, ref = ex.marks.release ?? ex.marks.begin;
    const X = t => G + (t - lo) / (hi - lo) * (W - G - R);
    const LH = 50, LG = 8, top0 = 138, CH = 20, AX = 66;
    const lanes = ex.lanes, cpus = Object.keys(ex.cpus);
    const laneTop = i => top0 + i * (LH + LG);
    const cpuTop = top0 + lanes.length * (LH + LG) + 26;
    const H = cpuTop + cpus.length * (CH + 6) + 12;
    const o = [];
    o.push(`<svg viewBox="0 0 ${W} ${H}" height="${H}" role="img" aria-label="Timing diagram of execution ${ex.seq}">
      <defs>
        <pattern id="hReady" width="6" height="6" patternUnits="userSpaceOnUse" patternTransform="rotate(45)"><rect width="6" height="6" fill="${C.ready}" opacity=".18"/><line x1="0" y1="0" x2="0" y2="6" stroke="${C.ready}" stroke-width="2.2"/></pattern>
        <pattern id="hBlock" width="7" height="7" patternUnits="userSpaceOnUse"><rect width="7" height="7" fill="${C.blocked}" opacity=".12"/><path d="M0 0L7 7M7 0L0 7" stroke="${C.blocked}" stroke-width="1"/></pattern>
        <marker id="ar" viewBox="0 0 8 8" refX="7.5" refY="4" markerWidth="8" markerHeight="8" orient="auto-start-reverse"><path d="M0 0L8 4L0 8z" fill="context-stroke"/></marker>
      </defs>`);
    // time axis, relative to the release
    o.push(`<line x1="${G}" x2="${W - R}" y1="${AX}" y2="${AX}" stroke="${C.ink}"/>`);
    for (const t of niceTicks(lo - ref, hi - ref, Math.max(4, Math.floor((W - G) / 110)))) {
      const x = X(t + ref);
      o.push(`<line x1="${x}" x2="${x}" y1="${AX - 4}" y2="${AX + 4}" stroke="${C.ink}"/><text x="${x}" y="${AX - 8}" text-anchor="middle" font-size="13">${t === 0 ? "0" : (t > 0 ? "+" : "−") + fmt(Math.abs(t))}</text>`);
      o.push(`<line x1="${x}" x2="${x}" y1="${top0 - 6}" y2="${H - 8}" stroke="${C.faint}"/>`);
    }
    o.push(`<text x="${G - 12}" y="${AX - 8}" text-anchor="end" font-size="13" fill="${C.graphite}">time since release</text>`);

    // markers: lines under the lanes and labels, so they never cut through text
    const m = ex.marks, nb = ex.numbers, markLabels = [];
    const marks = [["release", m.release, C.ink, "released"], ["tick", m.tick, C.graphite, "clock tick"],
      ["begin", m.begin, C.signal, "started"], ["end", m.end, C.signal, "finished"], ["deadline", m.deadline, C.deadline, "deadline"]]
      .filter(x => x[1] != null && x[1] >= lo && x[1] <= hi);
    const rowEnd = [-1e9, -1e9, -1e9];
    for (const [k, t, color, label] of marks.sort((a, b) => a[1] - b[1])) {
      const x = X(t), half = label.length * 3.4 + 6;
      let row = rowEnd.findIndex(e => x - half > e);
      if (row < 0) row = 2;
      rowEnd[row] = x + half;
      const dash = k === "tick" ? `stroke-dasharray="2 3"` : k === "deadline" ? "" : `stroke-dasharray="6 3"`;
      o.push(`<line x1="${x}" x2="${x}" y1="${16 + row * 15}" y2="${H - 8}" stroke="${color}" stroke-width="${k === "deadline" ? 2 : 1.2}" ${dash} opacity=".9"/>`);
      markLabels.push(`<text x="${x}" y="${12 + row * 15}" text-anchor="middle" font-size="12.5" fill="${color}" style="paint-order:stroke" stroke="${C.sheet}" stroke-width="4">${label}</text>`);
    }

    // dimension lines (start latency, response) under the axis
    const dim = (a, b, y, label, color) => {
      if (a == null || b == null || X(b) - X(a) < 2) return;
      const xa = X(a), xb = X(b);
      o.push(`<line x1="${xa}" x2="${xa}" y1="${y - 7}" y2="${y + 7}" stroke="${color}"/><line x1="${xb}" x2="${xb}" y1="${y - 7}" y2="${y + 7}" stroke="${color}"/>`);
      o.push(`<line x1="${xa + 1}" x2="${xb - 1}" y1="${y}" y2="${y}" stroke="${color}" stroke-width="1.2" marker-start="url(#ar)" marker-end="url(#ar)"/>`);
      const tx = Math.min(Math.max((xa + xb) / 2, G + 60), W - R - 60);
      o.push(`<text x="${tx}" y="${y - 4}" text-anchor="middle" font-size="13" style="paint-order:stroke" stroke="${C.sheet}" stroke-width="4" fill="${color}">${esc(label)}</text>`);
    };
    if (m.release != null) {
      dim(m.release, m.begin, AX + 26, `start latency ${fmt(nb.latency)}`, C.ink);
      if (nb.missed && m.deadline != null) {
        dim(m.release, m.deadline, AX + 52, `deadline ${fmt(nb.deadline)}`, C.ink);
        dim(m.deadline, m.end, AX + 52, `${fmt(nb.response - nb.deadline)} late`, C.deadline);
      } else dim(m.release, m.end, AX + 52, `response ${fmt(nb.response)}`, C.ink);
    } else dim(m.begin, m.end, AX + 26, `execution ${fmt(nb.exec)}`, C.ink);

    // lanes
    lanes.forEach((ln, i) => {
      const th = ex.threads[ln.id] || { name: ln.id, proc: "", prio: null, role: "other" };
      const y = laneTop(i), col = roleColor(ln.why, th.role);
      const yh = y + 8, ym = y + 26, yl = y + LH - 6;
      if (i % 2 === 0) o.push(`<rect x="0" y="${y - 4}" width="${W}" height="${LH + LG}" fill="${C.paper}" opacity=".45"/>`);
      o.push(`<rect x="0" y="${y + 4}" width="4" height="${LH - 8}" fill="${col}"/>`);
      o.push(`<text class="lane-name" x="14" y="${y + 20}">${esc(trim(th.name, 22))}</text>`);
      o.push(`<text class="lane-sub" x="14" y="${y + 37}">${esc(trim(th.proc, 20))}${th.prio != null ? `, prio ${th.prio}` : ""}</text>`);
      o.push(`<text class="why" x="${G - 10}" y="${y + 20}" text-anchor="end" fill="${col}">${esc(ln.why)}</text>`);
      let path = "", px = null;
      for (const [s, e, st, pr, cpu] of ln.segs) {
        const xa = X(s), xb = Math.max(X(e), xa + .6), w = xb - xa;
        const lev = st === "RUNNING" ? yh : st === "READY" ? ym : yl;
        const data = `data-k="seg" data-st="${esc(st)}" data-pr="${pr ?? ""}" data-cpu="${cpu ?? ""}" data-s="${s}" data-e="${e}" data-th="${esc(ln.id)}"`;
        if (st === "RUNNING") o.push(`<rect class="seg" ${data} x="${xa}" y="${yh}" width="${w}" height="${yl - yh}" fill="${col}" opacity=".82"/>`);
        else if (st === "READY") o.push(`<rect class="seg" ${data} x="${xa}" y="${ym}" width="${w}" height="${yl - ym}" fill="url(#hReady)"/>`);
        else if (BLOCKED.has(st)) o.push(`<rect class="seg" ${data} x="${xa}" y="${yl - 10}" width="${w}" height="10" fill="url(#hBlock)"/>`);
        else o.push(`<rect class="seg" ${data} x="${xa}" y="${yh}" width="${w}" height="${yl - yh}" fill="transparent"/>`);
        if (w > 44 && st !== "RUNNING") o.push(`<text x="${xa + 4}" y="${(st === "READY" ? ym : yl - 10) - 3}" font-size="12" fill="${C.graphite}" pointer-events="none">${st === "NANOSLEEP" ? "asleep" : st === "READY" ? "ready" : st}</text>`);
        if (st === "RUNNING" && pr != null && th.prio != null && pr > th.prio && w > 8)
          o.push(`<text x="${xa + w / 2}" y="${yh - 2}" text-anchor="middle" font-size="12" font-weight="600" fill="${C.pass}" pointer-events="none">↑${pr}</text>`);
        else if (st === "RUNNING" && w > 70)
          o.push(`<text x="${xa + 5}" y="${yh + 15}" font-size="12.5" fill="#fff" pointer-events="none">running${pr != null ? ` at ${pr}` : ""}</text>`);
        if (px !== null && Math.abs(px - xa) < 1) path += ` L${xa.toFixed(1)} ${lev}`;
        else path += ` M${xa.toFixed(1)} ${lev}`;
        path += ` L${xb.toFixed(1)} ${lev}`;
        px = xb;
      }
      if (path) o.push(`<path class="wave ${ln.why === "focus" ? "focus" : ""} ${animate ? "draw" : ""}" d="${path}"/>`);
    });

    // waits: bracket on the waiter's lane, connector to the holder
    const laneIx = id => lanes.findIndex(l => l.id === id);
    ex.waits.slice(0, 2).forEach((w, k) => {
      const wi = laneIx(w.waiter);
      if (wi < 0) return;
      const xa = X(w.start), xb = X(w.end), y = laneTop(wi) + LH - 2 + k * 3;
      o.push(`<path d="M${xa} ${y - 5}V${y}H${xb}V${y - 5}" fill="none" stroke="${C.blocked}" stroke-width="1.6"/>`);
      const hi2 = w.holder ? laneIx(w.holder) : -1;
      if (hi2 >= 0) {
        const yt = laneTop(hi2) + 4;
        o.push(`<line x1="${xa + 1}" x2="${xa + 1}" y1="${y}" y2="${yt}" stroke="${C.blocked}" stroke-dasharray="2 3" marker-end="url(#ar)"/>`);
      }
      // inverted time: shade the culprit lanes during the wait
      for (const c of w.culprits) {
        const ci = laneIx(c.id);
        if (ci < 0) continue;
        const yc = laneTop(ci);
        o.push(`<rect x="${xa}" y="${yc - 3}" width="${Math.max(1, xb - xa)}" height="${LH + 2}" fill="${C.deadline}" opacity=".07"/>`);
        o.push(`<line x1="${xa}" x2="${xb}" y1="${yc - 3}" y2="${yc - 3}" stroke="${C.deadline}" stroke-width="1.5"/>`);
      }
    });

    // CPU lanes
    o.push(`<text x="14" y="${cpuTop - 8}" font-size="13" fill="${C.graphite}">who ran on each CPU</text>`);
    const laneColor = {};
    lanes.forEach(l => { const th = ex.threads[l.id]; laneColor[l.id] = roleColor(l.why, th && th.role); });
    cpus.forEach((c, i) => {
      const y = cpuTop + i * (CH + 6);
      o.push(`<text x="14" y="${y + 15}" font-size="14">CPU ${c}</text><rect x="${G}" y="${y}" width="${W - G - R}" height="${CH}" fill="none" stroke="${C.faint}"/>`);
      for (const [s, e, id, pr] of ex.cpus[c].runs || []) {
        const th = ex.threads[id];
        if (th && th.role === "idle") continue;
        const xa = X(s), w = Math.max(.6, X(e) - xa);
        const fill = laneColor[id] || (th && th.role === "kernel" ? C.kernel : hashColor(id));
        o.push(`<rect class="seg" data-k="run" data-th="${esc(id)}" data-pr="${pr ?? ""}" data-s="${s}" data-e="${e}" data-cpu="${c}" x="${xa}" y="${y + 1}" width="${w}" height="${CH - 2}" fill="${fill}" opacity="${laneColor[id] ? .9 : .55}"/>`);
        if (w > 64 && th) o.push(`<text x="${xa + 4}" y="${y + 14}" font-size="12" fill="#fff" pointer-events="none">${esc(trim(th.name, Math.floor(w / 6.5)))}</text>`);
      }
    });

    o.push(...markLabels);   // labels on top of everything
    o.push(`</svg>`);
    host.innerHTML = o.join("");
    for (const p of host.querySelectorAll(".wave.draw")) p.style.setProperty("--len", Math.ceil(p.getTotalLength()));
    host.onmousemove = ev => {
      const t = ev.target.closest("[data-k]");
      if (!t) return hideTip();
      const th = ex.threads[t.dataset.th] || { label: t.dataset.th };
      const s = +t.dataset.s, e = +t.dataset.e, ref2 = ex.marks.release ?? ex.marks.begin;
      const st = t.dataset.k === "run" ? "running" : stateText(t.dataset.st);
      showTip(`<b>${esc(th.label)}</b><br>${st}${t.dataset.pr ? ` at prio ${t.dataset.pr}` : ""}${t.dataset.cpu ? ` on CPU ${t.dataset.cpu}` : ""}
        <br><span class="num">${fmt(e - s)}</span>, from ${fmtRel(s - ref2)} to ${fmtRel(e - ref2)}`, ev);
    };
    host.onmouseleave = hideTip;
  },
};
const fmtRel = d => (d >= 0 ? "+" : "−") + fmt(Math.abs(d));
function stateText(st) {
  return { RUNNING: "running", READY: "ready, waiting for a CPU", NANOSLEEP: "asleep", MUTEX: "blocked on a mutex",
    REPLY: "waiting for a reply", SEND: "waiting for the server to receive", RECEIVE: "waiting for a message",
    SEM: "blocked on a semaphore", CONDVAR: "waiting on a condition variable", JOIN: "waiting to join" }[st] || st;
}
const trim = (s, n) => (s && s.length > n ? s.slice(0, Math.max(1, n - 1)) + "…" : s || "");

function renderStory(host, ex) {
  const bd = ex.breakdown;
  if (!bd) { host.innerHTML = ""; return; }
  const parts = [["asleep after release", bd.late_wakeup_us, "#9AA3AC"], ["ready, no CPU", bd.cpu_wait_us, C.ready]];
  for (const [st, us] of Object.entries(bd.blocked_us)) parts.push([stateText(st), us, C.blocked]);
  parts.push(["running", bd.running_us, C.signal]);
  const total = parts.reduce((a, p) => a + p[1], 0) || 1;
  const nb = ex.numbers;
  let left = `<div class="cause">${nb.missed ? "Missed because of" : "Main share of the time:"} <b>${esc(ex.cause)}</b></div>
    <div class="bar" aria-label="Where the time went">${parts.filter(p => p[1] > 0).map(p => `<span title="${esc(p[0])}: ${fmt(p[1])}" style="width:${p[1] / total * 100}%;background:${p[2]}"></span>`).join("")}</div>
    <div class="keys">${parts.filter(p => p[1] >= .05).map(p => `<i style="background:${p[2]}"></i><span>${esc(p[0])}</span><span class="num">${fmt(p[1])}</span>`).join("")}</div>
    <h3>The kernel's account</h3><div class="account">${sentences(ex.text)}</div>`;
  let right = "";
  if (ex.waits.length) {
    const w = ex.waits[0];
    const node = (id, prio, cls, extra = "") => {
      const th = ex.threads[id] || { name: id, proc: "" };
      return `<div class="node ${cls}"><div class="n">${esc(th.name)}</div><div class="p">${esc(th.proc)}${prio != null ? `, prio ${prio}` : ""}${extra}</div></div>`;
    };
    const what = w.kind === "mutex" ? `mutex${w.protocol ? ` (${w.protocol})` : ""}` : w.kind === "send" ? "send" : "reply";
    right += `<div class="chain"><h3>What it waited for</h3><div class="links">${node(w.waiter, w.waiter_prio, "focus")}
      <div class="arrow">${what}<br>${fmt(w.end - w.start)}</div>${node(w.holder, w.holder_prio, "holder")}`;
    for (const c of w.chain) right += `<div class="arrow">reply</div>${node(c.id, c.prio, "holder")}`;
    right += `</div>`;
    if (w.culprits.length) {
      right += `<div class="instead"><h3 style="margin-top:0">Ran instead, below the waiter's priority ${w.waiter_prio}</h3>`;
      for (const c of w.culprits) {
        const th = ex.threads[c.id] || { label: c.id };
        right += `<div><span class="num">${fmt(c.us)}</span> ${esc(th.label)} (prio ${c.prio})</div>`;
      }
      right += `<div style="color:var(--graphite);margin-top:4px">${fmt(w.inverted_us)} of priority inversion in this wait.</div></div>`;
    } else if (w.boosted_to != null && w.holder_prio != null && w.boosted_to > w.holder_prio) {
      right += `<div class="inherit">The holder ran at ${w.protocol === "ceiling" ? "the mutex's ceiling" : "inherited"} priority <b>${w.boosted_to}</b> (its own is ${w.holder_prio}), so nothing below the waiter got in. No inversion.</div>`;
    } else {
      right += `<div class="inherit">No thread below the waiter's priority ran in the holder's place: plain blocking, not inversion.</div>`;
    }
    right += `</div>`;
  } else if (bd.ran_instead.length) {
    right += `<div class="chain"><h3>Held its CPU while it was ready</h3><div class="instead" style="border-color:var(--ready)">`;
    for (const r of bd.ran_instead) right += `<div><span class="num" style="color:var(--ink)">${fmt(r.us)}</span> ${esc(r.thread)}${r.prio != null ? ` (prio ${r.prio})` : ""}</div>`;
    right += `</div></div>`;
  }
  if (nb.tick_wait != null) {
    right += `<h3>Release and the clock tick</h3><div class="keys">
      <i style="background:#9AA3AC"></i><span>release to the clock tick that woke it</span><span class="num">${fmt(nb.tick_wait)}</span>
      <i style="background:${C.ink}"></i><span>tick to start</span><span class="num">${fmt(nb.after_tick)}</span></div>
      <p style="color:var(--graphite);font-size:14px;max-width:52ch">An ordinary timer expires on the 1 ms clock tick, so the first part then depends on where the release falls within the tick, not on the code. A high-resolution timer does not wait for the tick.</p>`;
  }
  host.innerHTML = `<div>${left}</div><div>${right}</div>`;
}
function sentences(text) {
  if (!text) return "";
  return text.split(/(?<=\.) (?=[A-Z#])/).map(s => `<p>${esc(s)}</p>`).join("");
}

// ---------------------------------------------------------------- scales
function niceTicks(a, b, n) {
  const span = b - a;
  if (!(span > 0)) return [a];
  const raw = span / n, p = 10 ** Math.floor(Math.log10(raw));
  const step = [1, 2, 2.5, 5, 10].map(m => m * p).find(s => s >= raw) || 10 * p;
  const out = [];
  for (let t = Math.ceil(a / step) * step; t <= b + 1e-9; t += step) out.push(Math.abs(t) < step * 1e-9 ? 0 : t);
  return out;
}

// ---------------------------------------------------------------- CPU timeline
const Timeline = {
  view: null, data: null, key: null, pending: 0,
  show(reset) {
    const v = $("#view-timeline"), sum = S.sums[S.run];
    if (!sum) { v.innerHTML = `<div class="loading">Pick a capture first.</div>`; return; }
    const dur = sum.trace.duration_s * 1e6;
    if (reset || !this.view || (this.key && this.key !== S.run) || this.view[1] > dur) this.view = [0, dur];
    if (this.key !== S.run) this.data = null;
    this.key = S.run;
    v.innerHTML = `<section class="sheet"><header><h2>Who ran on each CPU</h2><span class="sub" id="tl-range"></span>
      <div class="tools"><button class="btn" id="tl-fit">Whole trace</button></div></header>
      <div class="tl-wrap"><canvas id="tl"></canvas></div>
      <div class="legend"><span><i style="background:${C.signal}"></i>instrumented threads</span><span><i style="background:${C.kernel}"></i>QNX kernel (procnto)</span><span><i style="background:${OTHER[1]}"></i>other threads, one colour each</span><span><i style="background:${C.deadline}"></i>missed deadline</span></div>
      <p class="hint">Scroll to zoom, drag to move. When there are more context switches than pixels, each column shows the thread that ran longest in it and its height shows how busy the CPU was. Click an execution to take it apart.</p></section>`;
    $("#tl-fit").onclick = () => { this.view = [0, dur]; this.fetch(); };
    const cv = $("#tl");
    cv.onwheel = ev => {
      ev.preventDefault();
      const r = cv.getBoundingClientRect(), f = (ev.clientX - r.left - this.L) / (r.width - this.L - 12);
      const [a, b] = this.view, span = b - a, k = ev.deltaY > 0 ? 1.35 : 1 / 1.35;
      const ns = Math.min(dur, Math.max(20, span * k)), c = a + f * span;
      let na = c - f * ns;
      na = Math.max(0, Math.min(dur - ns, na));
      this.view = [na, na + ns];
      this.draw(); this.fetch();
    };
    let drag = null;
    cv.onmousedown = ev => { drag = { x: ev.clientX, v: [...this.view] }; cv.classList.add("drag"); };
    window.onmouseup = () => { if (drag) { drag = null; cv.classList.remove("drag"); this.fetch(); } };
    cv.onmousemove = ev => {
      if (drag) {
        const r = cv.getBoundingClientRect(), span = drag.v[1] - drag.v[0];
        let d = -(ev.clientX - drag.x) / (r.width - this.L - 12) * span;
        d = Math.max(-drag.v[0], Math.min(dur - drag.v[1], d));
        this.view = [drag.v[0] + d, drag.v[1] + d];
        this.draw();
        return;
      }
      this.hover(ev);
    };
    cv.onmouseleave = hideTip;
    cv.onclick = ev => {
      const h = this.hitExec(ev);
      if (h) { setTab("run"); if (S.section !== h[0]) { S.section = h[0]; renderRail(); renderRun(); } selectExec(h[1]); }
    };
    this.fetch();
  },
  L: 110,
  async fetch() {
    const cv = $("#tl");
    if (!cv) return;
    const tok = ++this.pending, px = Math.max(100, Math.round(cv.clientWidth - this.L - 12));
    const [a, b] = this.view;
    await new Promise(r => setTimeout(r, 90));
    if (tok !== this.pending) return;
    const d = await api(`/api/run/${S.run}/timeline?t0=${a.toFixed(2)}&t1=${b.toFixed(2)}&px=${px}`);
    if (tok !== this.pending) return;
    this.data = d;
    this.draw();
  },
  draw() {
    const cv = $("#tl");
    if (!cv) return;
    const dpr = devicePixelRatio || 1, W = cv.clientWidth, H = cv.clientHeight;
    cv.width = W * dpr; cv.height = H * dpr;
    const g = cv.getContext("2d");
    g.scale(dpr, dpr);
    const [a, b] = this.view, L = this.L, R = 12;
    const X = t => L + (t - a) / (b - a) * (W - L - R);
    $("#tl-range").textContent = `${(a / 1e6).toFixed(4)} s to ${(b / 1e6).toFixed(4)} s, ${fmt(b - a)} shown`;
    g.font = `13px ${css("--cond")}`;
    g.fillStyle = C.graphite; g.textAlign = "center";
    for (const t of niceTicks(a, b, 8)) {
      const x = X(t);
      g.fillText((b - a) > 2e5 ? (t / 1e6).toFixed(2) + " s" : ((t / 1e3).toFixed(b - a > 2e4 ? 0 : 1)) + " ms", x, 16);
      g.fillStyle = C.faint; g.fillRect(Math.round(x), 22, 1, H - 22); g.fillStyle = C.graphite;
    }
    const d = this.data;
    if (!d) return;
    const cpus = Object.keys(d.cpus);
    const laneH = 46, top = 34;
    this.rows = [];
    g.textAlign = "left";
    const colorOf = id => {
      const th = d.threads[id];
      if (!th) return C.kernel;
      if (th.role === "subject") return C.signal;
      if (th.role === "kernel") return C.kernel;
      return hashColor(id);
    };
    cpus.forEach((c, i) => {
      const y = top + i * (laneH + 10), cd = d.cpus[c];
      g.fillStyle = C.ink; g.font = `500 14px ${css("--text")}`; g.fillText(`CPU ${c}`, 12, y + 27);
      g.strokeStyle = C.faint; g.strokeRect(L + .5, y + .5, W - L - R, laneH);
      this.rows.push({ y, c });
      if (cd.runs) {
        for (const [s, e, id] of cd.runs) {
          const th = d.threads[id];
          if (th && th.role === "idle") continue;
          const xa = X(s), w = Math.max(.7, X(e) - xa);
          g.fillStyle = colorOf(id); g.globalAlpha = th && th.role === "subject" ? .95 : .7;
          g.fillRect(xa, y + 3, w, laneH - 6);
          g.globalAlpha = 1;
          if (w > 60 && th) { g.fillStyle = "#fff"; g.font = `12px ${css("--cond")}`; g.fillText(trim(th.name, Math.floor(w / 6.5)), xa + 4, y + 26); }
        }
      } else {
        const cw = (W - L - R) / cd.cols.length;
        cd.cols.forEach((id, k) => {
          if (!id) return;
          const bh = Math.max(1, cd.busy[k] * (laneH - 6));
          g.fillStyle = colorOf(id); g.globalAlpha = .8;
          g.fillRect(L + k * cw, y + laneH - 3 - bh, Math.max(cw, .8), bh);
        });
        g.globalAlpha = 1;
      }
    });
    // executions lane
    const ey = top + cpus.length * (laneH + 10) + 6;
    g.fillStyle = C.ink; g.font = `500 14px ${css("--text")}`; g.fillText("executions", 12, ey + 18);
    this.execY = ey;
    const names = [...new Set(d.execs.map(x => x[0]))];
    this.execRows = names;
    names.forEach((n, j) => {
      g.fillStyle = C.graphite; g.font = `12px ${css("--cond")}`; g.fillText(trim(n, 14), 12, ey + 36 + j * 16);
    });
    g.save();
    g.beginPath(); g.rect(L, 0, W - L - R, H); g.clip();
    for (const [n, , s, e, miss] of d.execs) {
      const j = names.indexOf(n), xa = X(s), w = Math.max(1.5, X(e) - xa);
      g.fillStyle = miss ? C.deadline : C.signal; g.globalAlpha = miss ? 1 : .55;
      g.fillRect(xa, ey + 26 + j * 16, w, 12);
    }
    g.restore();
    g.globalAlpha = 1;
  },
  hitExec(ev) {
    const d = this.data;
    if (!d) return null;
    const r = ev.target.getBoundingClientRect(), mx = ev.clientX - r.left, my = ev.clientY - r.top;
    const [a, b] = this.view, X = t => this.L + (t - a) / (b - a) * (r.width - this.L - 12);
    for (const [n, seq, s, e, miss] of d.execs) {
      const j = this.execRows.indexOf(n), y = this.execY + 26 + j * 16;
      if (my >= y - 2 && my <= y + 14 && mx >= X(s) - 2 && mx <= Math.max(X(e), X(s) + 1.5) + 2) return [n, seq, s, e, miss];
    }
    return null;
  },
  hover(ev) {
    const d = this.data;
    if (!d) return;
    const h = this.hitExec(ev);
    if (h) return showTip(`<b>${esc(h[0])} #${h[1]}</b>${h[4] ? ` <span style="color:#FF8A9A">missed</span>` : ""}<br>ran <span class="num">${fmt(h[3] - h[2])}</span> from ${(h[2] / 1e6).toFixed(4)} s<br>click to take it apart`, ev);
    const r = ev.target.getBoundingClientRect(), mx = ev.clientX - r.left, my = ev.clientY - r.top;
    const row = (this.rows || []).find(rw => my >= rw.y && my <= rw.y + 46);
    if (!row) return hideTip();
    const [a, b] = this.view, t = a + (mx - this.L) / (r.width - this.L - 12) * (b - a), cd = d.cpus[row.c];
    if (cd.runs) {
      const run = cd.runs.find(x => x[0] <= t && x[1] >= t);
      if (!run) return hideTip();
      const th = d.threads[run[2]] || { label: run[2] };
      showTip(`<b>${esc(th.label)}</b><br>CPU ${row.c}${run[3] != null ? `, prio ${run[3]}` : ""}<br><span class="num">${fmt(run[1] - run[0])}</span> at ${(run[0] / 1e6).toFixed(6)} s`, ev);
    } else {
      const k = Math.floor((mx - this.L) / ((r.width - this.L - 12) / cd.cols.length));
      const id = cd.cols[k], th = id && d.threads[id];
      if (!th) return hideTip();
      showTip(`<b>${esc(th.label)}</b> ran longest here<br>CPU ${row.c} busy ${(cd.busy[k] * 100).toFixed(0)}% of this column<br>zoom in for single context switches`, ev);
    }
  },
};

// ---------------------------------------------------------------- compare
const Compare = {
  metric: "exec",
  show() {
    const v = $("#view-compare");
    const opts = sel => `<option value="">none</option>` + S.runs.map(r => `<option value="${esc(r.id)}" ${r.id === sel ? "selected" : ""}>${esc(r.label)}</option>`).join("");
    const has = id => S.runs.some(r => r.id === id);
    const base = this.base || (has("c007-healthy-loop-base") ? "c007-healthy-loop-base" : S.runs[0]?.id);
    const neu = this.neu || (has("c007-healthy-loop-w450") ? "c007-healthy-loop-w450" : S.runs[1]?.id);
    const ctl = this.ctl ?? (has("c007-healthy-loop-base-again") ? "c007-healthy-loop-base-again" : "");
    v.innerHTML = `<div class="verdict"><h1>Did the new build get slower?</h1>
      <p class="lede">kevlens diff compares two captures of the same program. A change counts only when it is larger than the noise measured within each run and, with a control run of the base build, between two runs of it.</p></div>
      <section class="sheet"><div class="form">
        <label>Base, the known-good run<select id="cmp-base">${opts(base)}</select></label>
        <label>New, the run to check<select id="cmp-new">${opts(neu)}</select></label>
        <label>Control, the base build again (optional)<select id="cmp-ctl">${opts(ctl)}</select></label>
        <button class="btn primary" id="cmp-go">Compare</button></div>
        <div id="cmp-out"></div></section>`;
    $("#cmp-go").onclick = () => this.run();
    if (base && neu) this.run();
  },
  async run() {
    this.base = $("#cmp-base").value; this.neu = $("#cmp-new").value; this.ctl = $("#cmp-ctl").value;
    const out = $("#cmp-out");
    if (!this.base || !this.neu) { out.innerHTML = `<p class="hint">Pick a base and a new run.</p>`; return; }
    out.innerHTML = `<div class="loading" style="padding:10px 20px">Analysing and comparing…</div>`;
    try {
      const q = `/api/diff?base=${encodeURIComponent(this.base)}&new=${encodeURIComponent(this.neu)}${this.ctl ? `&control=${encodeURIComponent(this.ctl)}` : ""}`;
      const [d] = await Promise.all([api(q), summary(this.base), summary(this.neu), this.ctl ? summary(this.ctl) : null]);
      this.d = d;
      this.render();
      renderRail();
    } catch (err) { out.innerHTML = `<div class="error" style="padding:10px 20px">${esc(err.message)}</div>`; }
  },
  render() {
    const d = this.d, out = $("#cmp-out");
    const labels = { exec: "execution time", start_latency: "start latency", after_tick: "start latency after the tick", tick_wait: "start latency to the tick", response: "response time" };
    let h = `<div style="padding:4px 20px 12px"><div style="font:500 28px/1.2 var(--cond);margin:6px 0">
      <span class="${d.regressed ? "fail" : "pass"}">${d.regressed ? "Regression found" : "No regression"}</span></div></div>`;
    const reasons = [...d.run_reasons, ...d.sections.flatMap(s => s.reasons.map(r => `${s.name}: ${r}`))];
    const notes = [...d.notes, ...d.sections.flatMap(s => s.notes)];
    if (reasons.length) h += `<ul class="reasons">${reasons.map(r => `<li class="fail">✗ ${esc(r)}</li>`).join("")}</ul>`;
    if (notes.length) h += `<ul class="reasons">${notes.map(r => `<li>${esc(r)}</li>`).join("")}</ul>`;
    h += `<table class="dtable"><tr><th>section</th><th style="text-align:left">metric</th><th>base</th><th>new</th><th>change</th><th>noise</th><th>change against noise</th><th></th></tr>`;
    for (const s of d.sections) for (const x of s.deltas) {
      const ch = x.new_us - x.base_us, need = x.noise_us;
      const scale = Math.max(Math.abs(ch), need * 2, (d.floor_us || 50) * 2);
      const bar = `<span class="noisebar"><span style="position:absolute;left:${50 - need / scale * 50}%;width:${need / scale * 100}%;top:2px;bottom:2px;background:${C.faint}"></span>
        <span style="position:absolute;left:50%;top:0;bottom:0;width:1px;background:${C.graphite}"></span>
        <span style="position:absolute;${ch >= 0 ? "left:50%" : `right:50%`};width:${Math.abs(ch) / scale * 50}%;top:3px;bottom:3px;background:${x.regressed ? C.deadline : x.improved ? C.pass : C.graphite}"></span></span>`;
      h += `<tr class="${x.regressed ? "reg" : x.improved ? "imp" : ""}"><td>${esc(s.name)}</td><td style="text-align:left;font-family:var(--text);font-size:14px">${x.stat} ${esc(labels[x.metric] || x.metric)}</td>
        <td>${fmt(x.base_us)}</td><td>${fmt(x.new_us)}</td><td>${ch >= 0 ? "+" : "−"}${fmt(Math.abs(ch))}</td><td>±${fmt(need)}</td><td>${bar}</td>
        <td>${x.regressed ? `<span class="fail">slower</span>` : x.improved ? `<span class="pass">faster</span>` : ""}</td></tr>`;
    }
    h += `</table><header style="display:flex;gap:14px;align-items:baseline;padding:4px 20px 6px"><h2 style="margin:0;font:600 20px var(--cond)">Distribution</h2>
      <span class="sub" style="color:var(--graphite);font-size:14px">share of executions at or below each time</span>
      <span style="margin-left:auto;display:flex;gap:6px">${["exec", "after_tick", "response"].map(m => `<button class="btn ${m === this.metric ? "primary" : ""}" data-metric="${m}">${labels[m]}</button>`).join("")}</span></header>
      <div class="cdf"><canvas id="cdf"></canvas></div>
      <div class="legend"><span><i style="background:${C.graphite}"></i>base</span><span><i style="background:${C.deadline}"></i>new</span>${this.ctl ? `<span><i style="background:${C.signal}"></i>control</span>` : ""}</div>`;
    out.innerHTML = h;
    for (const b of out.querySelectorAll("[data-metric]")) b.onclick = () => { this.metric = b.dataset.metric; this.render(); };
    this.cdf();
  },
  cdf() {
    const cv = $("#cdf");
    const dpr = devicePixelRatio || 1, W = cv.clientWidth, H = cv.clientHeight;
    cv.width = W * dpr; cv.height = H * dpr;
    const g = cv.getContext("2d");
    g.scale(dpr, dpr);
    const name = this.d.sections[0]?.name, m = this.metric;
    const series = [[this.base, C.graphite], [this.neu, C.deadline], [this.ctl, C.signal]].filter(s => s[0]).map(([id, col]) => {
      const sec = S.sums[id].sections.find(s => s.name === name) || S.sums[id].sections[0];
      return [(sec?.x[m] || []).filter(v => v != null).sort((a, b) => a - b), col];
    }).filter(s => s[0].length);
    if (!series.length) return;
    const vmax = Math.max(...series.map(([v]) => v[Math.floor((v.length - 1) * .998)])) * 1.04;
    const vmin = Math.min(...series.map(([v]) => v[0]));
    const L = 50, R = 14, T = 8, B = 24, X = v => L + (v - vmin) / (vmax - vmin) * (W - L - R), Y = p => T + (1 - p) * (H - T - B);
    g.font = `13px ${css("--cond")}`; g.fillStyle = C.graphite; g.strokeStyle = C.faint;
    for (const p of [0, .25, .5, .75, 1]) { const y = Y(p); g.fillRect(L, Math.round(y), W - L - R, 1); g.textAlign = "right"; g.fillText((p * 100) + "%", L - 6, y + 4); }
    g.textAlign = "center";
    for (const t of niceTicks(vmin, vmax, 8)) g.fillText(fmt(t), X(t), H - 6);
    for (const [vals, col] of series) {
      g.strokeStyle = col; g.lineWidth = 2; g.beginPath();
      vals.forEach((v, i) => { const x = X(Math.min(v, vmax)), y = Y((i + 1) / vals.length); i ? g.lineTo(x, y) : g.moveTo(x, y); });
      g.stroke();
    }
  },
};

// ---------------------------------------------------------------- start
addEventListener("resize", () => {
  clearTimeout(window._rz);
  window._rz = setTimeout(() => {
    if (S.tab === "run") { Strip.draw(); if (S.exec) renderExec(false); }
    if (S.tab === "timeline") Timeline.draw();
    if (S.tab === "compare" && Compare.d) Compare.cdf();
  }, 120);
});
(async function start() {
  loadColors();
  S.runs = await api("/api/runs");
  const h = readHash();
  S.tab = h.tab;
  renderRail();
  const first = S.runs.find(r => r.id === h.run) || S.runs[0];
  if (first) await selectRun(first.id, h.section, h.seq);
  setTab(S.tab);
  // fill in the verdicts of the other captures, one at a time
  for (const r of S.runs) {
    if (!S.sums[r.id]) { try { await summary(r.id); renderRail(); } catch (e) { /* shown when opened */ } }
  }
})();
