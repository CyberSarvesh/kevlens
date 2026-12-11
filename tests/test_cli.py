import json
import os
import subprocess
import sys
from pathlib import Path
from xml.etree import ElementTree as ET

import pytest

from kevlens.cli import main
from synth import TraceBuilder

CONTRACT = "version: 1\nsections:\n  loop: {period_us: 1000, deadline_us: 600}\n"


@pytest.fixture
def traces(tmp_path):
    ok = TraceBuilder().name(1, "loop").periodic(1, 100, 1000, 300).write(tmp_path / "ok.jsonl")
    bad = TraceBuilder().name(1, "loop").periodic(1, 100, 1000, 300, late={10: 500}).write(tmp_path / "bad.jsonl")
    c = tmp_path / "k.yaml"
    c.write_text(CONTRACT)
    return ok, bad, c


def test_pass_exit_code(traces, capsys):
    ok, _, c = traces
    assert main(["check", str(ok), "-c", str(c)]) == 0
    assert "PASSED" in capsys.readouterr().out


def test_fail_exit_code_and_worst_list(traces, capsys):
    _, bad, c = traces
    assert main(["check", str(bad), "-c", str(c), "--no-color"]) == 1
    out = capsys.readouterr().out
    assert "FAILED" in out and "#10" in out and "MISS" in out


def test_quiet_prints_one_line(traces, capsys):
    _, bad, c = traces
    main(["check", "-q", str(bad), "-c", str(c)])
    assert capsys.readouterr().out.strip().count("\n") == 0


def test_json_and_junit(traces, tmp_path):
    _, bad, c = traces
    j, x = tmp_path / "r.json", tmp_path / "r.xml"
    main(["check", str(bad), "-c", str(c), "--json", str(j), "--junit", str(x)])
    d = json.loads(j.read_text())
    assert d["schema"] == "kevlens.result/1" and d["passed"] is False
    assert d["sections"][0]["misses"] == 1 and d["sections"][0]["worst"][0]["seq"] == 10
    root = ET.parse(x).getroot()
    assert root.get("failures") == "1"
    assert root.find(".//failure") is not None


def test_dropped_events_exit_3(tmp_path):
    t = TraceBuilder().name(1, "loop").run(1, 0, 1, 1).add(5, "drop", n=3).write(tmp_path / "d.jsonl")
    assert main(["check", str(t)]) == 3
    assert main(["check", str(t), "--allow-drops"]) == 0


def test_errors_are_short_with_hints(tmp_path, capsys):
    assert main(["check", str(tmp_path / "missing.jsonl")]) == 3
    err = capsys.readouterr().err
    assert "no such file" in err and "hint:" in err and "Traceback" not in err
    raw = tmp_path / "run.kev"
    raw.write_bytes(b"\x00")
    assert main(["info", str(raw)]) == 3
    assert "kevlens-export" in capsys.readouterr().err


def test_bad_contract_exit_2(traces, tmp_path):
    ok, _, _ = traces
    c = tmp_path / "bad.yaml"
    c.write_text("version: 1\nsections: {loop: {max_exce_us: 1}}\n")
    assert main(["check", str(ok), "-c", str(c)]) == 2


def test_init_writes_starter_and_refuses_to_overwrite(tmp_path, capsys):
    p = tmp_path / "kevlens.yaml"
    assert main(["init", str(p)]) == 0 and "ctrl_loop" in p.read_text()
    assert main(["init", str(p)]) == 2
    assert "--force" in capsys.readouterr().err


def test_info(traces, capsys):
    ok, _, _ = traces
    assert main(["info", str(ok)]) == 0
    assert "loop" in capsys.readouterr().out


def test_no_command_prints_help(capsys):
    assert main([]) == 2


def test_output_survives_a_windows_code_page():
    # redirected output on Windows is cp1252, which cannot encode the marks
    root = Path(__file__).resolve().parents[1]
    r = subprocess.run(
        [sys.executable, "-m", "kevlens", "check", str(root / "tests/golden/c004-prio-inversion-inherit.jsonl.gz"),
         "-c", str(root / "scenarios/04-priority-inversion/kevlens.yaml")],
        env={**os.environ, "PYTHONIOENCODING": "cp1252"}, capture_output=True)
    assert r.returncode == 0, r.stderr.decode(errors="replace")
    assert "\u2713" in r.stdout.decode("utf-8")



def test_readme_quick_start_is_the_program_make_builds():
    root = Path(__file__).resolve().parents[1]
    source = (root / "target/example/quickstart.c").read_text(encoding="utf-8")
    assert f"```c\n{source}```" in (root / "README.md").read_text(encoding="utf-8")
