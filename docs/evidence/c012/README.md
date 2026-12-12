# C-012: a failing timing check, a model's patch, and the check passing

Scenario 4 (priority inversion) on QNX 8.0 under QEMU x86_64, 2026-12-12.
The traces here are real captures; check them yourself, no QNX needed:

```bash
kevlens check docs/evidence/c012/before.jsonl.gz -c scenarios/04-priority-inversion/kevlens.yaml   # exit 1
kevlens check docs/evidence/c012/after.jsonl.gz  -c scenarios/04-priority-inversion/kevlens.yaml   # exit 0
kevlens diff  docs/evidence/c012/before.jsonl.gz docs/evidence/c012/after.jsonl.gz \
  --control docs/evidence/c012/before-control.jsonl.gz -c scenarios/04-priority-inversion/kevlens.yaml
```

| File | What it is |
|---|---|
| `gemini-answer.md`, `gemini-fix.patch` | What `gemini-4-hydrogen` answered to `kevlens fix`, unedited. Its input was the earlier C-004 capture, not these traces. |
| `before.jsonl.gz`, `before-control.jsonl.gz` | Two runs of the original program |
| `after.jsonl.gz` | The program with the patch applied |
| `*.check.txt`, `*.html`, `diff.txt` | kevlens output for those traces |
| `verdicts-20-runs.txt` | Exit codes of 10 + 10 runs: original always 1, patched always 0, no dropped events |

GitHub shows the `.html` reports as source: download them and open them in a
browser.

## What was done
`prio_inversion.c` and a copy with the patch applied were built with `qcc`
(`-Werror`, same flags) and run with the same command line,
`prio_inversion -n 250`. The patch changes one line, the default mutex
protocol, from `PTHREAD_PRIO_NONE` to `PTHREAD_PRIO_INHERIT`.
`git apply --check` passes when run from the scenario folder (the patch uses
bare file names; its hunk applies 3 lines below where it says).

## Read this before quoting it
- The fix is small: the scenario already offers it as `-m inherit`. It shows
  the loop works, not that the model can solve a hard timing bug.
- `diff.txt` exits 1: `med_hog` is WORSE. That is what inheritance does, since
  `med` no longer runs while `low` holds the mutex that `high` needs.
- One machine, one QEMU setup. Not a benchmark.
