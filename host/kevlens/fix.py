"""kevlens fix: ask a model for a patch, using kevlens's evidence.

kevlens decides pass or fail from the contract. The model only proposes a
change; it never decides anything and the patch is never applied here. The
loop that proves a fix is the one you already have: rebuild, rerun on the
target, `kevlens check`.

Privacy: the failing sections' evidence (a few thousand characters of
kevlens.result/1 JSON) and the source file are sent to the model provider.
Use ``--prompt-only`` to see exactly what would be sent, and to use any
other model yourself. Needs ``pip install 'kevlens[ai]'`` and a key in
ANTHROPIC_API_KEY (or a sign-in the Anthropic SDK can find).
"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path

from .errors import KevlensError

DEFAULT_MODEL = "claude-opus-5-5"
MAX_SOURCE_BYTES = 200_000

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


def call_model(prompt: str, model: str) -> str:
    """One request to the Anthropic Messages API through the official SDK."""
    try:
        import anthropic
    except ImportError as e:
        raise KevlensError("kevlens fix needs the Anthropic SDK",
                           "pip install 'kevlens[ai]'  (or use --prompt-only)") from e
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
    return "".join(b.text for b in msg.content if b.type == "text")


def has_credentials() -> bool:
    if os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN"):
        return True
    # An `ant auth login` profile also works with the SDK's default client.
    return (Path.home() / ".config" / "anthropic").exists()


def read_source(path: str) -> tuple[str, str]:
    p = Path(path)
    if not p.is_file():
        raise KevlensError(f"source file not found: {path}")
    if p.stat().st_size > MAX_SOURCE_BYTES:
        raise KevlensError(f"{path} is larger than {MAX_SOURCE_BYTES // 1000} KB",
                           "pass the one file that holds the timing-critical code")
    return p.name, p.read_text(encoding="utf-8", errors="replace")
