"""The committed C-012 before/after traces still give the verdicts we claim."""
from pathlib import Path

from kevlens.cli import main

ROOT = Path(__file__).resolve().parent.parent
E = ROOT / "docs" / "evidence" / "c012"
CONTRACT = str(ROOT / "scenarios" / "04-priority-inversion" / "kevlens.yaml")


def check(name):
    return main(["check", str(E / f"{name}.jsonl.gz"), "-c", CONTRACT, "--no-color"])


def test_original_fails_and_patched_passes(capsys):
    assert check("before") == 1
    assert check("after") == 0


def test_diff_reports_the_fix_and_its_cost(capsys):
    rc = main(["diff", str(E / "before.jsonl.gz"), str(E / "after.jsonl.gz"),
               "--control", str(E / "before-control.jsonl.gz"), "-c", CONTRACT, "--no-color"])
    out = capsys.readouterr().out
    assert rc == 1 and "BETTER  high_ctrl" in out and "WORSE  med_hog" in out
    assert "priority inversions 240 → 0" in out
