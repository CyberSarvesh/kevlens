"""kevlens fix: prompt building, reply parsing and the no-key path.

The model call is mocked: no network, no key. What a real model says is
recorded separately, only from real runs.
"""
import json
from pathlib import Path

import pytest

from kevlens import fix as fx
from kevlens.analysis import analyze
from kevlens.cli import main
from kevlens.contracts import load as load_contracts
from kevlens.report_machine import to_dict
from kevlens.trace import load

ROOT = Path(__file__).resolve().parent.parent
NONE = ROOT / "tests" / "golden" / "c004-prio-inversion-none.jsonl.gz"
INHERIT = ROOT / "tests" / "golden" / "c004-prio-inversion-inherit.jsonl.gz"
CONTRACT = ROOT / "scenarios" / "04-priority-inversion" / "kevlens.yaml"
SOURCE = ROOT / "scenarios" / "04-priority-inversion" / "prio_inversion.c"


def _result(trace):
    return to_dict(analyze(load(str(trace)), load_contracts(str(CONTRACT))), worst=3)


def test_evidence_keeps_only_failing_sections_and_the_cause():
    ev = fx.failing_evidence(_result(NONE))
    assert ev["passed"] is False and ev["sections"]
    assert all(s["status"] == "FAIL" for s in ev["sections"])
    assert ev["priority_inversion"]
    assert len(json.dumps(ev)) < 40_000


def test_prompt_contains_evidence_and_source_and_nothing_else_of_ours():
    ev = fx.failing_evidence(_result(NONE))
    p = fx.build_prompt(ev, "prio_inversion.c", "int main(void){return 0;}")
    assert "priority_inversion" in p and "int main(void)" in p
    assert "prio_inversion.c" in p


def test_split_reply_extracts_the_diff():
    reply = "The mutex has no protocol.\n```diff\n--- a/x.c\n+++ b/x.c\n@@ -1 +1 @@\n-a\n+b\n```\nDone."
    diag, patch = fx.split_reply(reply)
    assert "no protocol" in diag and "Done." in diag and "```" not in diag
    assert patch.startswith("--- a/x.c") and patch.endswith("\n")
    assert fx.split_reply("No change needed.") == ("No change needed.", None)


def test_prompt_only_prints_and_calls_no_model(monkeypatch, capsys):
    monkeypatch.setattr(fx, "call_model", lambda *a, **k: pytest.fail("model called"))
    rc = main(["fix", str(NONE), "-c", str(CONTRACT), "--source", str(SOURCE), "--prompt-only"])
    out = capsys.readouterr().out
    assert rc == 0 and "priority_inversion" in out and "pthread" in out


def test_no_credentials_is_a_clean_usage_error(monkeypatch, capsys, tmp_path):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("ANTHROPIC_AUTH_TOKEN", raising=False)
    monkeypatch.setattr(fx, "has_credentials", lambda: False)
    monkeypatch.setattr(fx, "call_model", lambda *a, **k: pytest.fail("model called"))
    rc = main(["fix", str(NONE), "-c", str(CONTRACT), "--source", str(SOURCE), "--out", str(tmp_path)])
    err = capsys.readouterr().err
    assert rc == 2 and "no model credentials" in err and "--prompt-only" in err
    assert not (tmp_path / "kevlens-fix.patch").exists()


def test_passing_trace_has_nothing_to_fix(monkeypatch, capsys):
    monkeypatch.setattr(fx, "call_model", lambda *a, **k: pytest.fail("model called"))
    rc = main(["fix", str(INHERIT), "-c", str(CONTRACT), "--source", str(SOURCE)])
    assert rc == 0 and "nothing to fix" in capsys.readouterr().out


def test_mocked_model_writes_patch_and_diagnosis_but_applies_nothing(monkeypatch, capsys, tmp_path):
    seen = {}

    def fake(prompt, model, provider="anthropic"):
        seen["prompt"], seen["model"], seen["provider"] = prompt, model, provider
        return "Cause: no priority inheritance.\n```diff\n--- a/prio_inversion.c\n+++ b/prio_inversion.c\n@@ -1 +1 @@\n-x\n+y\n```"

    before = SOURCE.read_text()
    monkeypatch.setattr(fx, "has_credentials", lambda: True)
    monkeypatch.setattr(fx, "call_model", fake)
    monkeypatch.setenv("KEVLENS_MODEL", "some-model")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "x")
    monkeypatch.delenv("KEVLENS_PROVIDER", raising=False)
    rc = main(["fix", str(NONE), "-c", str(CONTRACT), "--source", str(SOURCE), "--out", str(tmp_path)])
    assert rc == 0
    assert seen["provider"] == "anthropic"
    assert seen["model"] == "some-model" and "priority_inversion" in seen["prompt"]
    assert (tmp_path / "kevlens-fix.patch").read_text().startswith("--- a/prio_inversion.c")
    assert "priority inheritance" in (tmp_path / "kevlens-fix.md").read_text()
    assert SOURCE.read_text() == before


def test_help_documents_what_is_sent(capsys):
    with pytest.raises(SystemExit):
        main(["fix", "--help"])
    out = " ".join(capsys.readouterr().out.split())
    assert "sent to the model provider" in out and "--prompt-only" in out


def _clear(monkeypatch):
    for k in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "GEMINI_API_KEY", "GOOGLE_API_KEY", "KEVLENS_PROVIDER"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setattr(fx, "_anthropic_creds", lambda: False)


def test_provider_follows_whichever_key_is_set(monkeypatch):
    _clear(monkeypatch)
    monkeypatch.setenv("GEMINI_API_KEY", "k")
    assert fx.has_credentials() and fx.resolve_provider() == "gemini"
    monkeypatch.setenv("ANTHROPIC_API_KEY", "a")
    assert fx.resolve_provider() == "anthropic"          # Anthropic first when both keys exist
    assert fx.resolve_provider("gemini") == "gemini"     # --provider wins
    with pytest.raises(Exception):
        fx.resolve_provider("nope")
    assert fx.default_model("gemini") == fx.DEFAULT_GEMINI_MODEL


def test_gemini_cli_path_uses_gemini_default_model(monkeypatch, tmp_path):
    _clear(monkeypatch)
    monkeypatch.setenv("GEMINI_API_KEY", "k")
    seen = {}

    def fake(prompt, model, provider="anthropic"):
        seen["model"], seen["provider"] = model, provider
        return "Cause.\n```diff\n--- a/x.c\n+++ b/x.c\n@@ -1 +1 @@\n-a\n+b\n```"

    monkeypatch.setattr(fx, "call_model", fake)
    rc = main(["fix", str(NONE), "-c", str(CONTRACT), "--source", str(SOURCE), "--out", str(tmp_path)])
    assert rc == 0 and seen == {"model": fx.DEFAULT_GEMINI_MODEL, "provider": "gemini"}
    assert "(gemini)" in (tmp_path / "kevlens-fix.md").read_text()


def test_gemini_request_keeps_key_out_of_body_and_url(monkeypatch):
    _clear(monkeypatch)
    monkeypatch.setenv("GEMINI_API_KEY", "SECRET-KEY")
    body = fx.gemini_request("hello")
    assert body["contents"][0]["parts"][0]["text"] == "hello"
    assert body["systemInstruction"]["parts"][0]["text"] == fx.SYSTEM
    assert "temperature" not in body["generationConfig"]
    captured = {}

    class Resp:
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def read(self): return json.dumps({"candidates": [{"content": {"parts": [{"text": "ok"}]}, "finishReason": "STOP"}]}).encode()

    def fake_open(req, timeout=None):
        captured["url"], captured["headers"] = req.full_url, dict(req.header_items())
        return Resp()

    monkeypatch.setattr(fx.urllib.request, "urlopen", fake_open)
    assert fx.call_model("hi", "gemini-4-hydrogen", "gemini") == "ok"
    assert "SECRET-KEY" not in captured["url"] and ":generateContent" in captured["url"]
    assert captured["headers"]["X-goog-api-key"] == "SECRET-KEY"


def test_gemini_blocked_or_cut_off_answers_are_errors():
    with pytest.raises(Exception, match="declined"):
        fx.gemini_text({"promptFeedback": {"blockReason": "SAFETY"}})
    with pytest.raises(Exception, match="no answer"):
        fx.gemini_text({})
    with pytest.raises(Exception, match="stopped early"):
        fx.gemini_text({"candidates": [{"finishReason": "SAFETY", "content": {"parts": [{"text": "x"}]}}]})
    assert fx.gemini_text({"candidates": [{"finishReason": "STOP", "content": {"parts": [{"text": "a"}, {"text": "b"}]}}]}) == "ab"


def test_env_file_sets_known_keys_without_overriding_real_env(monkeypatch, tmp_path):
    for k in fx.ENV_KEYS:
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("KEVLENS_MODEL", "from-shell")
    f = tmp_path / ".env"
    f.write_text("# c\nexport GEMINI_API_KEY='abc123'\nKEVLENS_MODEL=from-file\nPATH=/evil\nANTHROPIC_API_KEY=\n")
    names = fx.load_env_file(str(f))
    import os
    assert names == ["GEMINI_API_KEY"] and os.environ["GEMINI_API_KEY"] == "abc123"
    assert os.environ["KEVLENS_MODEL"] == "from-shell" and os.environ["PATH"] != "/evil"
    assert fx.load_env_file(str(tmp_path / "missing")) == []


def test_a_gemini_key_beats_a_leftover_anthropic_profile(monkeypatch):
    _clear(monkeypatch)
    monkeypatch.setattr(fx, "_anthropic_creds", lambda: True)   # profile directory only
    monkeypatch.setenv("GEMINI_API_KEY", "k")
    assert fx.resolve_provider() == "gemini"


def test_a_cut_off_answer_is_an_error_not_a_half_patch():
    with pytest.raises(Exception, match="cut off"):
        fx.gemini_text({"candidates": [{"finishReason": "MAX_TOKENS", "content": {"parts": [{"text": "```diff"}]}}]})
