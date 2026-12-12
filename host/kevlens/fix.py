"""kevlens fix: ask a model for a patch, using kevlens's evidence.

kevlens decides pass or fail from the contract. The model only proposes a
change; it never decides anything and the patch is never applied here. The
loop that proves a fix is the one you already have: rebuild, rerun on the
target, `kevlens check`.

Privacy: the failing sections' evidence (a few thousand characters of
kevlens.result/1 JSON) and the source file are sent to the model provider.
Use ``--prompt-only`` to see exactly what would be sent, and to use any
other model yourself. Two providers: Anthropic (``pip install '.[ai]'`` from a clone
and ANTHROPIC_API_KEY, or a sign-in the SDK can find) or Gemini (a key in
GEMINI_API_KEY, from the environment or a .env file; plain HTTPS from the standard library, nothing to install).
"""
from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.request
from pathlib import Path

from .errors import KevlensError

DEFAULT_MODEL = "claude-opus-5-5"          # Anthropic
DEFAULT_GEMINI_MODEL = "gemini-4-hydrogen"  # Gemini; any id from the Gemini models page works via --model
PROVIDERS = ("anthropic", "gemini")
GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
MAX_SOURCE_BYTES = 200_000
CUT_OFF = "the model's answer was cut off, so no patch was written"

SYSTEM = (
    "You fix real-time timing bugs in C programs for QNX Neutrino 8.0. You are "
    "given the result of a timing check (JSON, produced by a tool that "
    "measured a kernel trace) and the program's source. The measurements are "
    "facts; do not dispute them. Explain the cause in plain words using the "
    "evidence, then propose the smallest change to the source that removes "
    "that cause. Change only the file given. Reply with: a short diagnosis, "
    "then ONE unified diff in a fenced ```diff block that applies with "
    "`git apply` or `patch -p1` to the file as given (paths a/<file> and "
    "b/<file>). If the cause is not in this file, say so and give no diff."
)


CAP = 5   # examples kept per list; counts say how many there were


def _cap(items, n=CAP):
    if not isinstance(items, list) or len(items) <= n:
        return items
    return items[:n] + [f"... and {len(items) - n} more of the same kind"]


def failing_evidence(result: dict, section: str | None = None) -> dict:
    """The part of kevlens.result/1 that explains the failure, kept small:
    failing sections only, a few worst examples, the totals."""
    secs = []
    for s in result["sections"]:
        if section and s["name"] != section:
            continue
        if not section and str(s["status"]).upper() != "FAIL":
            continue
        d = {k: s[k] for k in ("name", "status", "executions", "period_us", "stats_us", "checks",
                               "misses", "explanations") if k in s}
        for k in ("miss_breakdowns", "worst"):
            if k in s:
                d[k] = _cap(s[k])
        secs.append(d)
    return {
        "passed": result["passed"],
        "trace": {k: result["trace"][k] for k in ("duration_s", "events", "dropped", "cpus", "qnx_release")
                  if k in result["trace"]},
        "trace_checks": [c for c in result["trace_checks"] if not c["passed"]],
        "sections": secs,
        "priority_inversion": _cap(result["priority_inversion"]),
        "warnings": result["warnings"],
    }


def build_prompt(evidence: dict, source_name: str, source: str) -> str:
    return (
        "Timing check result (JSON):\n```json\n"
        + json.dumps(evidence, indent=2, ensure_ascii=False)
        + f"\n```\n\nSource file `{source_name}`:\n```c\n{source}\n```\n"
    )


_DIFF = re.compile(r"```diff\n(.*?)```", re.S)


def split_reply(text: str) -> tuple[str, str | None]:
    """(diagnosis, patch) from a model reply; patch is None if there is no diff."""
    m = _DIFF.search(text)
    if not m:
        return text.strip(), None
    patch = m.group(1)
    if not patch.endswith("\n"):
        patch += "\n"
    diag = (text[:m.start()] + text[m.end():]).strip()
    return diag, patch


ENV_KEYS = ("GEMINI_API_KEY", "GOOGLE_API_KEY", "ANTHROPIC_API_KEY", "KEVLENS_PROVIDER", "KEVLENS_MODEL")


def load_env_file(path: str = ".env") -> list[str]:
    """Read KEY=value lines from a .env file into os.environ, for the keys
    kevlens fix knows about only. A variable already set in the real
    environment wins. Values are never printed. Returns the names it set."""
    p = Path(path)
    if not p.is_file():
        return []
    set_names = []
    for line in p.read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, val = line.partition("=")
        key = key.strip().removeprefix("export ").strip()
        val = val.strip()
        if len(val) >= 2 and val[0] == val[-1] and val[0] in "\"'":
            val = val[1:-1]
        if key in ENV_KEYS and val and key not in os.environ:
            os.environ[key] = val
            set_names.append(key)
    return set_names


def _anthropic_creds() -> bool:
    if os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN"):
        return True
    # An `ant auth login` profile also works with the SDK's default client.
    return (Path.home() / ".config" / "anthropic").exists()


def _gemini_key() -> str | None:
    return os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY") or None


def has_credentials() -> bool:
    """True if any supported provider has credentials."""
    return _anthropic_creds() or _gemini_key() is not None


def resolve_provider(explicit: str | None = None) -> str:
    """--provider, else $KEVLENS_PROVIDER, else by credentials: an Anthropic
    key, then a Gemini key, then an `ant auth login` profile."""
    name = explicit or os.environ.get("KEVLENS_PROVIDER")
    if name:
        if name not in PROVIDERS:
            raise KevlensError(f"unknown provider {name!r}", "use one of: " + ", ".join(PROVIDERS))
        return name
    if os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN"):
        return "anthropic"
    if _gemini_key():     # a key you set beats a profile directory that may be stale
        return "gemini"
    return "anthropic"


def default_model(provider: str) -> str:
    return DEFAULT_GEMINI_MODEL if provider == "gemini" else DEFAULT_MODEL


def call_model(prompt: str, model: str, provider: str = "anthropic") -> str:
    """One request to the chosen provider; returns the reply text."""
    if provider == "gemini":
        return _call_gemini(prompt, model)
    return _call_anthropic(prompt, model)


def _call_anthropic(prompt: str, model: str) -> str:
    """One request to the Anthropic Messages API through the official SDK."""
    try:
        import anthropic
    except ImportError as e:
        raise KevlensError("kevlens fix needs the Anthropic SDK",
                           "in your kevlens clone: pip install '.[ai]'  (or use --prompt-only, or --provider gemini)") from e
    client = anthropic.Anthropic()
    try:
        with client.messages.stream(
            model=model,
            max_tokens=16000,
            system=SYSTEM,
            output_config={"effort": "medium"},
            messages=[{"role": "user", "content": prompt}],
        ) as stream:
            msg = stream.get_final_message()
    except anthropic.AuthenticationError as e:
        raise KevlensError("the model provider rejected the credentials",
                           "set ANTHROPIC_API_KEY, or sign in with `ant auth login`") from e
    except anthropic.RateLimitError as e:
        raise KevlensError("rate limited by the model provider", "try again later") from e
    except anthropic.APIConnectionError as e:
        raise KevlensError("could not reach the model provider", str(e)) from e
    except anthropic.APIStatusError as e:
        raise KevlensError(f"model provider error {e.status_code}", e.message) from e
    if msg.stop_reason == "refusal":
        raise KevlensError("the model declined this request")
    if msg.stop_reason == "max_tokens":
        raise KevlensError(CUT_OFF, "pass a smaller source file or use --section")
    return "".join(b.text for b in msg.content if b.type == "text")


def gemini_request(prompt: str) -> dict:
    """The generateContent body. No sampling parameters: newer Gemini models
    ignore them."""
    return {
        "systemInstruction": {"parts": [{"text": SYSTEM}]},
        "contents": [{"role": "user", "parts": [{"text": prompt}]}],
        "generationConfig": {"maxOutputTokens": 16000},
    }


def gemini_text(data: dict) -> str:
    """The reply text from a generateContent response, or a KevlensError if the
    prompt or the answer was blocked or cut off."""
    block = (data.get("promptFeedback") or {}).get("blockReason")
    if block:
        raise KevlensError(f"the model declined this request ({block})")
    cands = data.get("candidates") or []
    if not cands:
        raise KevlensError("the model returned no answer")
    c = cands[0]
    reason = c.get("finishReason")
    text = "".join(p.get("text", "") for p in (c.get("content") or {}).get("parts", []))
    if reason == "MAX_TOKENS":
        raise KevlensError(CUT_OFF, "pass a smaller source file or use --section")
    if reason not in (None, "STOP", "FINISH_REASON_UNSPECIFIED"):
        raise KevlensError(f"the model stopped early ({reason})", c.get("finishMessage", ""))
    if not text:
        raise KevlensError("the model returned an empty answer")
    return text


def _call_gemini(prompt: str, model: str) -> str:
    """One request to the Gemini API over HTTPS (standard library only). The
    key goes in a header, never in the URL."""
    key = _gemini_key()
    if not key:
        raise KevlensError("no Gemini key found", "set GEMINI_API_KEY")
    req = urllib.request.Request(
        GEMINI_URL.format(model=model),
        data=json.dumps(gemini_request(prompt)).encode("utf-8"),
        headers={"Content-Type": "application/json", "x-goog-api-key": key},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=300) as r:
            data = json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        try:
            msg = json.loads(e.read().decode("utf-8")).get("error", {}).get("message", "")
        except Exception:
            msg = ""
        if e.code in (400, 401, 403):
            raise KevlensError(f"the model provider rejected the request ({e.code})",
                               msg or "check GEMINI_API_KEY and the model id") from e
        if e.code == 429:
            raise KevlensError("rate limited by the model provider", msg or "try again later") from e
        raise KevlensError(f"model provider error {e.code}", msg) from e
    except (urllib.error.URLError, TimeoutError) as e:
        raise KevlensError("could not reach the model provider", str(e)) from e
    return gemini_text(data)


def read_source(path: str) -> tuple[str, str]:
    p = Path(path)
    if not p.is_file():
        raise KevlensError(f"source file not found: {path}")
    if p.stat().st_size > MAX_SOURCE_BYTES:
        raise KevlensError(f"{path} is larger than {MAX_SOURCE_BYTES // 1000} KB",
                           "pass the one file that holds the timing-critical code")
    return p.name, p.read_text(encoding="utf-8", errors="replace")
