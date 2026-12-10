"""kevlens diff and the clock-tick split of start latency."""
import json

import yaml

from kevlens.analysis import analyze
from kevlens.cli import main
from kevlens.contracts import parse
from kevlens.diff import compare
from synth import TraceBuilder

APP, CLOCK = (100, 1), (1, 5)


def loop(phase_us: float, exec_us: float = 300, after_us: float = 70, n: int = 200, slow: dict | None = None):
    """A 2 ms loop whose releases sit ``phase_us`` into a 1 ms clock tick; the
    clock thread runs at each tick and the loop starts ``after_us`` later."""
    slow = slow or {}
    b = TraceBuilder(pid=100, tid=1, name="loop")
    b.add(0, "pc", pp=0, p=1, n="procnto-smp-instr")
    b.add(0, "tn", p=1, tid=5, n="clock_cpu_0")
    b.name(1, "ctrl_loop")
    b.add(1, "th", c=0, p=100, tid=1, st="NANOSLEEP", pr=20)
    for k in range(n):
        rel = 10_000 + 2000 * k + phase_us
        tick = 10_000 + 2000 * k + 1000          # the next 1 ms tick after the release
        b.add(tick, "th", c=0, p=1, tid=5, st="RUNNING", pr=254)
        b.add(tick + 2, "th", c=0, p=1, tid=5, st="RECEIVE", pr=254)
        b.add(tick + 2, "th", c=0, p=100, tid=1, st="READY", pr=20)
        start = tick + after_us
        b.add(start, "th", c=0, p=100, tid=1, st="RUNNING", pr=20)
        b.release(1, k, rel, start)
        b.run(1, k, start, slow.get(k, exec_us))
        b.add(start + slow.get(k, exec_us) + 1, "th", c=0, p=100, tid=1, st="NANOSLEEP", pr=20)
    return b.trace()


def test_start_latency_is_split_at_the_clock_tick():
    rr = analyze(loop(phase_us=300), None)
    sr = rr.sections[0]
    assert round(sr.stats["tick_wait"].p50) == 700
    assert round(sr.stats["after_tick"].p50) == 70
    assert round(sr.stats["start_latency"].p50) == 770


def test_explanation_names_the_tick_share_of_a_late_wakeup():
    c = parse(yaml.safe_load("version: 1\nsections:\n  ctrl_loop: {deadline_us: 1000}\n"))
    rr = analyze(loop(phase_us=100), c)    # 900 us to the tick + 70 + 300 exec > 1000
    assert "(900 µs of it until the clock tick that woke it)" in rr.sections[0].explanations[1]


def test_a_different_tick_phase_is_not_a_regression():
    res = compare(analyze(loop(phase_us=900), None), analyze(loop(phase_us=300), None))
    assert not res.regressed
    (sd,) = res.sections
    assert any("timer resolution, not a regression" in n for n in sd.notes)


def test_slower_code_is_a_regression_and_is_attributed_to_execution():
    res = compare(analyze(loop(phase_us=500), None), analyze(loop(phase_us=500, exec_us=450), None))
    (sd,) = res.sections
    assert sd.regressed
    assert any(r.startswith("execution time p50 300.0 µs → 450.0 µs") for r in sd.reasons)
    assert any("the code itself is slower" in n for n in sd.notes)


def test_later_start_after_the_tick_is_a_regression():
    res = compare(analyze(loop(phase_us=500), None), analyze(loop(phase_us=500, after_us=200), None))
    (sd,) = res.sections
    assert sd.regressed and any("after the clock tick" in n for n in sd.notes)


def test_small_changes_stay_under_the_floor():
    res = compare(analyze(loop(phase_us=500), None), analyze(loop(phase_us=500, exec_us=340), None))
    assert not res.regressed       # +40 us is under the 50 us floor


def test_more_misses_and_a_newly_failing_contract_regress():
    c = parse(yaml.safe_load("version: 1\nsections:\n  ctrl_loop: {deadline_us: 1200}\n"))
    base = analyze(loop(phase_us=500), c)
    new = analyze(loop(phase_us=500, slow={5: 900, 6: 900, 7: 900}), c)
    (sd,) = compare(base, new).sections
    assert "deadline misses 0 → 3" in " ".join(sd.reasons)
    assert "contract passed before and fails now" in sd.reasons


def test_missing_section_regresses():
    empty = TraceBuilder(pid=100, tid=1, name="loop").trace()
    (sd,) = compare(analyze(loop(phase_us=500), None), analyze(empty, None)).sections
    assert sd.reasons == ["no longer runs"]


def test_cli_diff_exit_codes_and_json(tmp_path, capsys):
    base = tmp_path / "base.jsonl"
    slow = tmp_path / "slow.jsonl"
    same = tmp_path / "same.jsonl"

    def write(path, **kw):
        tr = loop(**kw)
        with path.open("w") as f:
            f.write(json.dumps({"k": "header", "schema": "kevlens.events/1", "cycles_per_sec": "1000000000",
                                "cpus": "1", "sysname": "QNX", "nodename": "t", "release": "8.0.0",
                                "machine": "x86pc", "kernel": "2.8.0"}) + "\n")
            for e in tr.events:
                f.write(json.dumps({k: v for k, v in e.items() if k != "ctx"}) + "\n")

    write(base, phase_us=500)
    write(slow, phase_us=500, exec_us=600)
    write(same, phase_us=100)
    assert main(["diff", str(base), str(same), "--no-color"]) == 0
    out = tmp_path / "d.json"
    assert main(["diff", str(base), str(slow), "--no-color", "--json", str(out)]) == 1
    d = json.loads(out.read_text())
    assert d["schema"] == "kevlens.diff/1" and d["regressed"] and d["sections"][0]["name"] == "ctrl_loop"
    assert "REGRESSED  ctrl_loop" in capsys.readouterr().out


def test_noisy_runs_need_a_larger_change_to_regress():
    import random

    rnd = random.Random(3)
    # Executions alternate between 300 and 300 + 0..400 us at random: a
    # wide p99 that moves between halves. A +60 us shift of the median
    # stays a regression; the same shift hidden in p99 noise does not.
    noisy = {k: 300 + rnd.choice([0, 0, 0, rnd.uniform(0, 400)]) for k in range(400)}
    base = analyze(loop(phase_us=500, n=400, slow=noisy), None)
    noisy2 = {k: v + 60 for k, v in noisy.items()}
    res = compare(base, analyze(loop(phase_us=500, n=400, slow=noisy2), None))
    (sd,) = res.sections
    d = {(x.metric, x.stat): x for x in sd.deltas}
    assert d[("exec", "p50")].regressed
    assert d[("exec", "p99")].noise > 0


def test_a_couple_of_extra_misses_are_not_a_regression():
    c = parse(yaml.safe_load("version: 1\nsections:\n  ctrl_loop: {deadline_us: 1200}\n"))
    base = analyze(loop(phase_us=500, slow={5: 900}), c)
    new = analyze(loop(phase_us=500, slow={5: 900, 6: 900, 7: 900}), c)
    (sd,) = compare(base, new).sections
    assert not sd.regressed and "deadline misses 1 → 3" in sd.notes


def test_control_run_spread_counts_as_noise():
    base = analyze(loop(phase_us=500, exec_us=300), None)
    new = analyze(loop(phase_us=500, exec_us=380), None)          # +80 us: a regression alone
    assert compare(base, new).regressed
    drifted = analyze(loop(phase_us=500, exec_us=350), None)       # the base build again, 50 us slower
    res = compare(base, new, control=drifted)
    assert not res.regressed                                       # 80 < 2 x 50
    much = analyze(loop(phase_us=500, exec_us=520), None)
    assert compare(base, much, control=drifted).regressed          # 220 > 2 x 50


def test_contract_limit_on_latency_after_the_clock_tick():
    c = parse(yaml.safe_load("version: 1\nsections:\n  ctrl_loop: {p99_after_tick_us: 100, p99_start_latency_us: 500}\n"))
    sr = analyze(loop(phase_us=100), c).sections[0]      # 900 us to the tick, 70 us after it
    checks = {ch.key: ch for ch in sr.checks}
    assert checks["p99_after_tick_us"].passed and checks["p99_after_tick_us"].label == "p99 start latency after the clock tick"
    assert not checks["p99_start_latency_us"].passed


def test_tick_limit_without_a_split_says_why():
    b = TraceBuilder()
    b.name(1, "ctrl_loop").periodic(1, 50, 2000, 100, marks=True)   # no thread states, no clock thread
    c = parse(yaml.safe_load("version: 1\nsections:\n  ctrl_loop: {max_after_tick_us: 100}\n"))
    (ch,) = [x for x in analyze(b.trace(), c).sections[0].checks if x.key == "max_after_tick_us"]
    assert not ch.passed and "no clock-tick split" in ch.detail
