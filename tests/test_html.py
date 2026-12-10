import re

import yaml

from kevlens.analysis import analyze
from kevlens.contracts import parse
from kevlens.report_html import render
from synth import TraceBuilder

C = parse(yaml.safe_load("version: 1\nsections:\n  loop: {period_us: 1000, deadline_us: 600, description: '<b>x</b>'}\n"))


def page(**late):
    b = TraceBuilder().name(1, "loop").periodic(1, 100, 1000, 300, late=late or None)
    return render(analyze(b.trace(), C))


def test_self_contained_no_scripts_or_remote_assets():
    h = page()
    assert "<script" not in h
    assert not re.search(r'(src|href)="https?://(?!github.com/CyberSarvesh)', h)
    assert "@import" not in h


def test_verdicts():
    assert "All 1 section(s) met" in page()
    h = page(**{"5": 0})
    bad = render(analyze(TraceBuilder().name(1, "loop").periodic(1, 100, 1000, 300, late={5: 400}).trace(), C))
    assert 'class="pill FAIL"' in bad and "1 of 1 section(s) failed" in bad
    assert "deadline 600 µs" in bad and "<circle" in bad
    assert h  # renders


def test_user_text_is_escaped():
    h = page()
    assert "<b>x</b>" not in h and "&lt;b&gt;x&lt;/b&gt;" in h
