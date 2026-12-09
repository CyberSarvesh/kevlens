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

## Repository layout (planned)

| Path | What | Runs on |
|---|---|---|
| `target/include/kevlens.h` | Header-only instrumentation library (C, C++-compatible) | QNX |
| `target/capture/` | `kevlens-capture` runner (wraps tracelogger) | QNX |
| `target/export/` | `kevlens-export`, `.kev` → JSONL via libtraceparser | QNX |
| `target/stress/` | Interference generators (CPU, memory, threads, message storms) | QNX |
| `scenarios/NN-name/` | Sample programs that each cause one timing problem + expected result | QNX |
| `host/kevlens/` | Python package: model, analyses, outputs, CLI | Host |
| `tests/golden/` | Real `.kev` + exported `.jsonl` captures with hand-checked expectations | Host |
| `docs/` | Architecture, decisions, QNX evidence list, setup, codelab | — |

## Components

### Instrumentation library (`kevlens.h`)
- Emits user events in the `_NTO_TRACE_USER` class via `trace_logi()` /
  `trace_nlogf()`: event numbers `KEVLENS_EVENT_BASE`+0..3 (default 0x3c0) for
  name, begin, end and mark. Layout: [EVENT_SCHEMA.md](EVENT_SCHEMA.md).
- `KEVLENS_DISABLE` makes every macro compile to nothing.
- Overhead is measured on target and published (no number is quoted until measured).

### Capture runner
- Needs root (tracelogger requirement). Checks this up front and explains the fix.
- Modes: fixed duration, ring buffer, stream-to-stdout.
- tracelogger 8.0 flags (from `use tracelogger` on target): `-w` wide, `-s <sec>` timed, `-f <file>` (`-` streams to stdout, a FIFO also works), `-r` ring, `-c` continuous, `-n` iterations, `-F <n>` class filtering, `-k`/`-b` buffer counts, `-S` max file size.

### Exporter
- Native QNX C program linked statically against `libtraceparser.a` (the
  image ships no shared copy). Output schema: [EVENT_SCHEMA.md](EVENT_SCHEMA.md).
  Verified against `traceprinter` with `tools/check-export.py`.
- SDP 8.0 ships `libtraceparser` for the target only (checked 2026-12-09), so the on-target exporter is the only libtraceparser path. The host-side `traceprinter` is a possible cross-check.

### Host analyser
- Python ≥ 3.10, installable with `pipx`. See D-002.
- Pure functions over an immutable event model, so every analysis can be golden-tested on recorded traces.

## Open questions (must be settled with a real capture)

| # | Question | Status |
|---|---|---|
| Q1 | tracelogger captures thread state, priority and message-passing events on our QEMU image as root | VERIFIED (capture C-001, see TRACE_FINDINGS.md) |
| Q2 | libtraceparser available and links on target; usable on host? | PARTLY: SDP 8.0 ships `libtraceparser.{a,so}` only under `target/qnx/{x86_64,aarch64le}/usr/lib` (no host build); header is `usr/include/sys/traceparser.h`. Host does ship a `traceprinter` binary (`host/linux/x86_64/usr/bin`). Linking still to be tested. |
| Q3 | Which kernel events show priority changes (inheritance boosts) and mutex / semaphore / message-passing blocking | PARTLY: blocking states, sync calls and COMM events confirmed in C-001. Inheritance boosts and `THSEND` not yet observed; scenarios 4 and 5 will test them |
| Q4 | What the QNX Everywhere licence allows for CI | UNVERIFIED |
| Q5 | Clock source and resolution of trace timestamps on QEMU vs Pi 5 | PARTLY: timestamps are cycle counts, 3,144,767,092 per second on QEMU/KVM (C-001). Accuracy under virtualisation not yet measured |
