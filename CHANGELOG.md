# Changelog

All notable changes to kevlens. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/); versions follow
[Semantic Versioning](https://semver.org/).

## [Unreleased]

### Changed
- `kevlens-capture` now gives `tracelogger` bigger buffers by default
  (`-k 128 -b 512`); with its own defaults the kernel dropped events on our
  target. `-t` (or `kevlens run --tracelogger-args`) overrides.

### Fixed
- An execution that never finished was ignored, so a hung loop could pass its
  contract. It now counts as a miss once it is over the limit, everywhere: the
  check, the explanations, the HTML report, the web app and `kevlens diff`,
  which reported a build that hangs as no worse. In the JSON result `misses`
  now includes these, and `never_finished` lists them.
- Contracts with a repeated key or a non-finite limit are rejected.
- Damaged traces give an error, not a traceback; event fields are type-checked.
- p99.9 picked one rank too high; a mutex that was locked without waiting
  could be blamed for a later wait; `diff` crashed on a zero base value.
- `kevlens ui` answers only to localhost names.
- MCP `diff` compared traces with dropped events; it now refuses them, like
  `kevlens diff`. MCP `explain` listed passing sections too.
- `kevlens fix` used an `ant` profile directory in preference to a Gemini key,
  and accepted a cut-off answer.
- `kevlens-capture -h` stopped short of the exit codes.

### Added
- Scenario 9: a priority-ceiling (`PTHREAD_PRIO_PROTECT`) mutex across two
  CPUs, with captures; explanations call its boost the ceiling priority.
- Contracts on threads (`threads:`): deadlines and limits for programs that do
  not use `kevlens.h`, measured from the thread's wake-up to its next sleep or
  receive.
- `kevlens fix` (optional, `kevlens[ai]`): builds a prompt from the failing
  sections' evidence and one source file, writes a diagnosis and a patch,
  never applies it. `--prompt-only` shows what would be sent. Works with
  Gemini (`GEMINI_API_KEY`, standard library only) or Anthropic (`kevlens[ai]`);
  `--provider` picks. Tests mock the models; only the Gemini path has been
  run against a live API.
- `kevlens mcp` (optional, `kevlens[mcp]`): MCP server over stdio with `check`,
  `explain` and `diff`, tested with the official MCP client.
- `action.yml`: a composite GitHub Action that checks a trace and uploads the
  HTML, JUnit and JSON reports; used in this repository's own CI.
- `kevlens.h`: header-only instrumentation library using QNX user trace events.
- `kevlens-export`: on-target `.kev` to JSON Lines exporter built on libtraceparser
  (schema `kevlens.events/1`).
- Scenario 1 (healthy periodic loop) and `tools/check-export.py`.
- `kevlens_release()`: exact release times, exported as kind `kl_r`.
- `kevlens-capture`: on-target capture runner (tracelogger + kevlens-export).
- Host analyser (`pip install .`, Python 3.10+, PyYAML only):
  - `kevlens info`, `check`, `run`, `perfetto`, `init`;
  - YAML timing contracts (deadline, allowed misses, percentile limits);
  - release-based latency from marks, or a period grid with phase-step detection;
  - every deadline miss explained from kernel thread states;
  - terminal, JSON (`kevlens.result/1`), JUnit, self-contained HTML and Perfetto outputs;
  - stable exit codes for CI.
- Golden tests on real QNX 8.0 captures C-002 and C-003; GitHub Actions CI.
- Scenarios 2–7: overload, preemption, priority inversion (`-m none|inherit`),
  message-passing chain (`-m inherit|fixed`), stress (`-P`), regression
  workflow (`regress.sh`); scenario 1 gained `-u` for a fixed amount of work.
- Blocking analysis: mutex waits decoded from `SYNC_MUTEX_LOCK` (address,
  protocol, owner), message waits from send/receive events including
  send-blocked clients, chains up to four hops, inheritance boosts.
- Priority inversion: cause `priority_inversion` in miss explanations and a
  `priority_inversion: {max_us}` contract rule; reported in every format.
- Start latency split at the clock tick (`tick_wait`, `after_tick`), usable
  in contract limits.
- `kevlens diff`: regression check between two runs, with half-split noise,
  a control run, and attribution of what got slower; JSON `kevlens.diff/1`.
- Golden captures C-004 to C-007 with tests and a CI step that checks each
  scenario's verdict.
- Overhead benchmark (`target/bench/overhead.c`, `tools/overhead.sh`) and its
  results (C-009).
- Scenario 8: late wake-ups fixed with a high-resolution timer (C-010).
- Fixed: late timer pulses were reported as 'blocked in state RECEIVE'.
- Fixed: on Windows, piped output crashed on the check marks and exited 1.
- `kevlens ui`: a local web app over real captures with timing diagrams of
  any execution, blocking chains, a zoomable CPU timeline and run comparison.
  Fonts are bundled; the page makes no network request.

### Changed
- `kevlens-capture` writes the raw trace to `/dev/shmem` (the disk driver at
  priority 21 disturbed the measurement); `-k` moves it next to the export.
- Only the 20 worst misses get the "ran instead" detail; causes are still
  computed for every miss. Analysis of 830,000 events: minutes → under 30 s.

### Fixed
- `kevlens-export` checks every write, removes a partial output on failure,
  and keeps its temporary file next to the output instead of in `/tmp`.
