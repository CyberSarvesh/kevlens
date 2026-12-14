# Architecture

> Living document. Updated as decisions are made; see [DECISIONS.md](DECISIONS.md)
> for the reasoning behind each choice. Anything marked **UNVERIFIED** has not
> yet been confirmed against the QNX SDP 8.0 docs *and* a real capture, and must
> not be relied on by analysis code until it is.

## One-paragraph summary

kevlens turns the QNX 8.0 kernel trace into automated, explainable timing
tests. Code under test is marked with a tiny header-only library that emits
`_NTO_TRACE_USER` events. A capture runner on the target drives `tracelogger`
around the program under test. A native exporter built on QNX's own
`libtraceparser` converts the `.kev` file into a documented JSON Lines stream.
A cross-platform Python analyser checks that stream against YAML timing
contracts, reconstructs blocking chains across processes, and writes terminal,
HTML, Perfetto, JSON and JUnit output with CI-friendly exit codes.

## Data flow

```
 ┌──────────────────────────── QNX 8.0 target (QEMU x86_64 / Pi 5) ─────────────────────────────┐
 │                                                                                              │
 │  program under test ──(kevlens.h → TraceEvent/_NTO_TRACE_USER)──┐                            │
 │                                                                  ▼                           │
 │  kevlens-capture ──configures classes/filters──► instrumented procnto ──► tracelogger ──► run.kev
 │                                                                                              │
 │  kevlens-export (libtraceparser) ◄── run.kev                                                 │
 │          │                                                                                   │
 └──────────┼───────────────────────────────────────────────────────────────────────────────────┘
            ▼  run.jsonl (kevlens event schema vN)
 ┌──────────────────────────── Host (Linux / macOS / Windows) ──────────────────────────────────┐
 │  kevlens (Python CLI)                                                                        │
 │    model:     threads, processes, channels, sync objects, per-CPU timeline                   │
 │    analyses:  contracts · inversion/inheritance · blocking chains · regression · stress      │
 │    outputs:   terminal · report.html · perfetto trace · results.json · junit.xml · evidence  │
 └──────────────────────────────────────────────────────────────────────────────────────────────┘
```

## Repository layout

| Path | What | Runs on |
|---|---|---|
| `target/include/kevlens.h` | Header-only instrumentation library (C, C++-compatible) | QNX |
| `target/capture/` | `kevlens-capture` runner (wraps tracelogger) | QNX |
| `target/export/` | `kevlens-export`, `.kev` → JSONL via libtraceparser | QNX |
| `scenarios/NN-name/` | Eight scenarios, each with a contract and a README of real results: healthy loop, overload, preemption, priority inversion, message chain, stress (the interference generators), regression workflow, timer resolution | QNX (07's script runs on the host) |
| `scenarios/common/periodic.h` | Shared helpers: calibrated work, `SCHED_FIFO`, `pin_to_cpu()`, `sleep_until()` | QNX |
| `host/kevlens/` | Python package: model, analyses, outputs, CLI | Host |
| `tests/golden/` | Real exported captures (gzipped JSONL) with cross-checked expectations | Host |
| `tools/` | `qemu-run.sh` (boot the QEMU target), `check-export.py` (exporter vs traceprinter) | Host |
| `action.yml` | GitHub Action: check a trace, upload the reports | CI |
| `docs/` | Architecture, decisions, QNX evidence list, setup, trace findings; `evidence/` holds real before/after captures | — |

## Components

### Instrumentation library (`kevlens.h`)
- Emits user events in the `_NTO_TRACE_USER` class via `trace_logi()` /
  `trace_nlogf()`: event numbers `KEVLENS_EVENT_BASE`+0..4 (default 0x3c0) for
  name, begin, end, mark and release. Layout: [EVENT_SCHEMA.md](EVENT_SCHEMA.md).
- `kevlens_release()` logs lateness on CLOCK_MONOTONIC so the analyser can
  place each release exactly (D-007).
- `KEVLENS_DISABLE` makes every macro compile to nothing.
- Overhead is measured on target and published (no number is quoted until measured).

### Capture runner
- `target/capture/kevlens-capture`, a ksh/POSIX sh script: tracelogger in wide
  mode for `-s` seconds in the background, the command under test, then
  kevlens-export. Exits with the command's status (70 on capture failure).
  The raw trace goes to `/dev/shmem` so the disk driver stays out of the
  measurement (D-012); `-k` moves it next to the export.
- Fixed duration only so far; ring-buffer and streaming modes are not built.
- `kevlens run` (host) drives it over SSH: upload, capture, fetch, check.
- Buffers are `-k 128 -b 512` unless `-t` says otherwise (D-018).
- tracelogger 8.0 flags (from `use tracelogger` on target): `-w` wide, `-s <sec>` timed, `-f <file>` (`-` streams to stdout, a FIFO also works), `-r` ring, `-c` continuous, `-n` iterations, `-F <n>` class filtering, `-k`/`-b` buffer counts, `-S` max file size.

### Exporter
- Native QNX C program linked statically against `libtraceparser.a` (the
  image ships no shared copy). Output schema: [EVENT_SCHEMA.md](EVENT_SCHEMA.md).
  Verified against `traceprinter` with `tools/check-export.py` on every
  committed capture that has its raw trace.
- Every write is checked: a full disk gives exit 1 and no partial file. The
  temporary event file sits next to the output, not in `/tmp`.
- SDP 8.0 ships `libtraceparser` for the target only (checked 2026-12-09), so the on-target exporter is the only libtraceparser path. The host-side `traceprinter` is a possible cross-check.

### Host analyser (`host/kevlens/`)
Python ≥ 3.10; PyYAML is the only required dependency (D-002, D-017). Each stage is a module with tests:

| Module | Role |
|---|---|
| `trace.py` | Load and validate an export; sort by time; names; attribute each event to the thread running on its CPU; per-thread state segments with priorities |
| `contracts.py` | Parse and validate `kevlens.yaml` ([CONTRACTS.md](CONTRACTS.md)) |
| `sections.py` | Pair begin/end; releases from marks, or a period grid with phase-step detection; per-execution latency and response |
| `threads.py` | Sections for unmarked threads, built from their state segments: one job from wake-up to the return to the idle state (D-019) |
| `analysis.py` | Contract checks and trace checks into one `RunResult` |
| `explain.py` | Split each miss by thread state; who ran instead (for the 20 worst, D-013); main cause (D-008); per-CPU timeline with prefix sums for long windows |
| `blocking.py` | Mutex waits from `SYNC_MUTEX_LOCK` (address, protocol, owner), message waits from send/receive events, chains up to four hops, inheritance and priority inversion (D-009) |
| `ticks.py` | Split start latency at the clock tick that woke the thread (D-010) |
| `diff.py` | `kevlens diff`: compare two runs against fixed, half-split and control-run noise (D-011) |
| `report_text.py`, `report_machine.py`, `report_html.py`, `perfetto.py` | Terminal, JSON/JUnit, HTML, Perfetto |
| `remote.py`, `cli.py` | `kevlens run` over SSH; command line and exit codes |
| `fix.py` | `kevlens fix`: failing sections' evidence + one source file → a model's diagnosis and patch, never applied (D-016). Gemini over the standard library, Anthropic through its SDK |
| `mcp_server.py` | `kevlens mcp`: `check`, `explain`, `diff` for coding agents over stdio; read-only (D-017) |
| `ui/server.py`, `ui/static/` | `kevlens ui`: `http.server` JSON API over `RunResult` and a single-page app (plain JS, SVG timing diagrams, canvas charts; no build step) (D-014) |

Analysing a 7 s, 91,000-event capture takes under 2 s on the development PC;
the 830,000-event stress captures take 19–28 s, about 10 s of it reading
JSON, and ~780 MB of memory (TRACE_FINDINGS C-008). Memory per event is the
next thing to improve for long captures.

## Open questions (must be settled with a real capture)

| # | Question | Status |
|---|---|---|
| Q1 | tracelogger captures thread state, priority and message-passing events on our QEMU image as root | VERIFIED (capture C-001, see TRACE_FINDINGS.md) |
| Q2 | libtraceparser available and links on target; usable on host? | PARTLY: SDP 8.0 ships `libtraceparser.{a,so}` only under `target/qnx/{x86_64,aarch64le}/usr/lib` (no host build); header is `usr/include/sys/traceparser.h`. Host does ship a `traceprinter` binary (`host/linux/x86_64/usr/bin`). VERIFIED for the target: `kevlens-export` links `libtraceparser.a` statically and matches traceprinter (C-002, C-003). |
| Q3 | Which kernel events show priority changes (inheritance boosts) and mutex / semaphore / message-passing blocking | VERIFIED for mutexes and message passing: boosts appear as a THREADY of the owner at the waiter's priority (C-004), `THSEND` in C-006. The mutex owner word's encoding is empirical, not documented. Semaphores and condvars have no owner and are reported as blocking only |
| Q4 | What the QNX Everywhere licence allows for CI | UNVERIFIED |
| Q5 | Clock source and resolution of trace timestamps on QEMU vs Pi 5 | PARTLY: timestamps are cycle counts, 3,144,767,092 per second on QEMU/KVM (C-001). Under QEMU the timer clock can step against the cycle counter (TRACE_FINDINGS, C-003 section), which is why releases come from `kevlens_release()`. Timed wake-ups are quantised to the 1 ms clock tick (`qtime nsec_inc`, C-007). Pi 5 not yet tested |
