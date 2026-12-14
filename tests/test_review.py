"""Faults found by reading the core; each test failed before its fix."""
import gzip
import json

import pytest

from kevlens import SCHEMA
from kevlens.analysis import analyze
from kevlens.contracts import load as load_contracts
from kevlens.contracts import parse
from kevlens.errors import ContractError, KevlensError, TraceError
from kevlens.sections import percentile
from kevlens.trace import load

HEADER = {"k": "header", "schema": SCHEMA, "cycles_per_sec": 1_000_000, "cpus": 1}  # 1 cycle = 1 µs


def running(t):
    return {"t": t, "c": 0, "k": "th", "p": 5, "tid": 1, "st": "RUNNING", "pr": 10}


def write(tmp_path, events):
    p = tmp_path / "t.jsonl"
    p.write_text("".join(json.dumps(x) + "\n" for x in [HEADER, *events]))
    return p


def loop(hang_until):
    ev = [running(0), {"t": 1, "c": 0, "k": "kl_name", "id": 1, "name": "loop"}]
    for i in range(5):
        ev += [{"t": 100 + i * 100, "c": 0, "k": "kl_b", "id": 1, "seq": i},
               {"t": 110 + i * 100, "c": 0, "k": "kl_e", "id": 1, "seq": i}]
    return ev + [{"t": 700, "c": 0, "k": "kl_b", "id": 1, "seq": 5}, running(hang_until)]


@pytest.mark.parametrize("limit", ["deadline_us", "max_exec_us", "max_response_us"])
def test_a_hung_execution_fails(tmp_path, limit):
    r = analyze(load(write(tmp_path, loop(1_000_000))),
                parse({"version": 1, "sections": {"loop": {limit: 1000}}}))
    assert not r.passed
    assert any("never finished" in c.detail for c in r.sections[0].checks)


def test_an_execution_cut_off_within_its_deadline_still_passes(tmp_path):
    r = analyze(load(write(tmp_path, loop(900))),
                parse({"version": 1, "sections": {"loop": {"deadline_us": 1000, "max_exec_us": 1000}}}))
    assert r.passed


def test_p999_is_the_nearest_rank():
    assert percentile(list(range(1, 1001)), 99.9) == 999


@pytest.mark.parametrize("value", [float("nan"), float("inf")])
def test_limits_must_be_finite(value):
    with pytest.raises(ContractError, match="finite"):
        parse({"version": 1, "sections": {"loop": {"deadline_us": value}}})


def test_a_section_listed_twice_is_an_error(tmp_path):
    p = tmp_path / "k.yaml"
    p.write_text("version: 1\nsections:\n  loop: {deadline_us: 1}\n  loop: {min_executions: 1}\n")
    with pytest.raises(ContractError, match="twice"):
        load_contracts(p)


@pytest.mark.parametrize("event", [
    5, {"c": 0, "k": "th"}, {"t": 1, "c": 0, "k": "kl_b", "id": 1},
    {"t": 1, "c": 0, "k": "th", "p": 5, "tid": 1, "st": "RUNNING", "pr": "<img src=x>"},
    {"t": 1, "c": 0, "k": "th", "p": 5, "tid": 1, "st": "<img src=x onerror=alert(1)>"},
])
def test_damaged_events_are_a_clean_error(tmp_path, event):
    with pytest.raises(TraceError, match="not a kevlens event"):
        load(write(tmp_path, [event]))


def test_a_truncated_gzip_is_a_clean_error(tmp_path):
    p = tmp_path / "t.jsonl.gz"
    p.write_bytes(gzip.compress(write(tmp_path, loop(900)).read_bytes())[:40])
    with pytest.raises(TraceError, match="cannot read"):
        load(p)


def test_an_uncontended_lock_is_not_blamed_for_a_later_wait(tmp_path):
    from kevlens.blocking import find_waits

    call = {"c": 0, "name": "SYNC_MUTEX_LOCK", "w": [0x1000, 0x10000000, 0]}
    ev = [running(0), {"t": 1, "k": "ke", **call}, {"t": 2, "k": "kx", **call},
          {**running(3), "st": "CONDVAR"}, {**running(4), "st": "MUTEX"}, running(9)]
    assert [w for w in find_waits(load(write(tmp_path, ev))) if w.kind == "mutex"] == []


def test_ui_refuses_a_foreign_host_name():
    import threading
    import urllib.error
    import urllib.request
    from http.server import ThreadingHTTPServer

    from kevlens.ui.server import make_handler

    httpd = ThreadingHTTPServer(("127.0.0.1", 0), make_handler({}))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{httpd.server_address[1]}/api/runs"
    try:
        assert urllib.request.urlopen(url).status == 200
        with pytest.raises(urllib.error.HTTPError, match="403"):
            urllib.request.urlopen(urllib.request.Request(url, headers={"Host": "evil.example"}))
    finally:
        httpd.shutdown()
        httpd.server_close()


def test_control_characters_are_dropped_from_names(tmp_path):
    tr = load(write(tmp_path, [running(0), {"t": 1, "c": 0, "k": "tn", "p": 5, "tid": 1, "n": "a\x1b[31mb"},
                               {"t": 2, "c": 0, "k": "pc", "pp": 1, "p": 5, "n": "x\x00y"}]))
    assert tr.thread_names[(5, 1)] == "a[31mb" and tr.proc_names[5] == "xy"


def test_ui_diff_refuses_a_lossy_trace(tmp_path):
    from kevlens.ui.server import Run, diff

    good = write(tmp_path, loop(900))
    lossy = tmp_path / "lossy.jsonl"
    lossy.write_text(good.read_text() + json.dumps({"t": 901, "c": 0, "k": "drop", "n": 7}) + "\n")
    runs = {"good": Run("good", "good", good, None), "lossy": Run("lossy", "lossy", lossy, None)}
    with pytest.raises(KevlensError, match="unusable"):
        diff(runs, "good", "lossy", None)


def test_an_unwritable_report_is_not_a_failed_contract(tmp_path, capsys):
    from kevlens.cli import main

    rc = main(["check", str(write(tmp_path, loop(900))), "--json", str(tmp_path / "no" / "dir.json")])
    assert rc == 2
    assert "kevlens: error" in capsys.readouterr().err


def _hung_run(tmp_path, hang_until=1_000_000, contract=None):
    return analyze(load(write(tmp_path, loop(hang_until))),
                   parse(contract or {"version": 1, "sections": {"loop": {"deadline_us": 1000}}}))


def test_a_hung_execution_is_a_miss_in_every_output(tmp_path):
    from kevlens.report_html import scatter
    from kevlens.report_machine import to_dict

    r = _hung_run(tmp_path)
    sr = r.sections[0]
    assert sr.miss_count == 1 and sr.hung[0][0] == 5
    d = to_dict(r)["sections"][0]
    assert d["misses"] == 1 and d["never_finished"] == [{"seq": 5, "us_so_far": 999300.0}]
    assert any("Never finished: #5" in x and "state RUNNING" in x for x in sr.explanations)
    assert "never finished" in scatter(sr, r.trace)


def test_diff_calls_a_build_that_hangs_a_regression(tmp_path):
    from kevlens.diff import compare

    base = _hung_run(tmp_path, hang_until=900)
    new = _hung_run(tmp_path)
    d = compare(base, new)
    assert d.regressed
    assert any("never finished" in x for x in d.sections[0].reasons)


def test_a_loop_that_hangs_at_once_is_not_reported_as_never_run(tmp_path):
    ev = [running(0), {"t": 1, "c": 0, "k": "kl_name", "id": 1, "name": "loop"},
          {"t": 100, "c": 0, "k": "kl_b", "id": 1, "seq": 0}, running(1_000_000)]
    r = analyze(load(write(tmp_path, ev)),
                parse({"version": 1, "sections": {"loop": {"deadline_us": 1000}}}))
    details = {c.key: c.detail for c in r.sections[0].checks}
    assert "never finished" in details["min_executions"] and "1 miss(es)" in details["deadline_us"]
    assert r.sections[0].explanations
