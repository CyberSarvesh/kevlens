# kevlens: timing tests for QNX 8.0

[![ci](https://github.com/CyberSarvesh/kevlens/actions/workflows/ci.yml/badge.svg)](https://github.com/CyberSarvesh/kevlens/actions/workflows/ci.yml)

**Unit tests check that your code is correct. kevlens checks that it is on time.**

Real-time code fails by being late, and a late run leaves no stack trace.
kevlens turns the QNX 8.0 kernel trace into a pass/fail timing test: you state
the deadlines, it checks every execution in CI, and when one is missed it says
**why**, from the kernel's own record of every thread.

**Who it helps.** Teams whose control loops must be on time: robot arms,
vehicle controllers, medical devices. A late run there is a safety problem,
not a slow page, and it leaves no stack trace. **Why QNX.** The instrumented
QNX 8.0 kernel records every thread state change, mutex wait and message, so
kevlens can say *which* thread held up a deadline. Other systems give you a
number; this gives you the cause.

| | |
|---|---|
| **Tested on** | QNX SDP 8.0 (Build 141), QNX 8.0.0 under QEMU x86_64 (2 CPUs) |
| **Toolchain** | `qcc` with GCC 12.2.0 (`gcc_ntox86_64`); also cross-compiles for `aarch64le` (not yet run on ARM hardware) |
| **QNX parts used** | instrumented kernel `procnto-smp-instr`, `tracelogger`, `libtraceparser`, user trace events, `TIMER_TOLERANCE` timers, pulses, `PTHREAD_PRIO_INHERIT` and `PTHREAD_PRIO_PROTECT` |
| **Evidence** | [docs/QNX_EVIDENCE.md](docs/QNX_EVIDENCE.md) lists each use with the capture that shows it |
| **Licence** | MIT |

**Try it** on real captures, no QNX needed:

```sh
git clone https://github.com/CyberSarvesh/kevlens && cd kevlens
pip install .
kevlens ui
```

In the first capture a priority 30 thread misses **216 of 250** deadlines.
The same program with priority inheritance meets all of them in the checked-in
capture. Live QEMU reruns show a few stray misses (1 to 4 of 250, none caused by
priority inversion), against 109 to 171 without inheritance; see the
[codelab](docs/CODELAB.md).

<p align="center"><img src="docs/img/ui-inversion.png" width="880" alt="kevlens ui: execution #194 of high_ctrl drawn as a timing diagram. high (prio 30) is blocked 18.2 ms on a mutex held by low (prio 10), which sits ready while med (prio 20) and devb-eide (prio 21) run; the miss is attributed to priority inversion."></p>

<sub>One missed deadline from golden capture C-004, taken apart by `kevlens ui`:
the prio 30 thread waits 18.2 ms on a mutex held by a prio 10 thread, while
a prio 20 thread runs 11.5 ms in its place. A real QNX 8.0 trace; every
number comes from the kernel's events.</sub>

## See it

`kevlens ui` opens the scenario captures in your browser.

<p align="center"><img src="docs/img/ui-overview.png" width="880" alt="kevlens ui: the captures with their verdicts, the headline 'high_ctrl missed 216 of 250 deadlines', and the response time of every execution against the 7 ms deadline."></p>

`kevlens ui` runs a small local web app (standard library only) over real
traces. Pick any execution and it is drawn as a datasheet timing diagram:
every thread involved as a signal (running, ready, blocked, asleep), the
release, clock tick, start, end and deadline marked and dimensioned, the
threads that ran instead shaded, and priority-inheritance boosts labelled.
Beside it: where the time went, what it waited for (through message-passing
chains), and the kernel's account in words. There is also a zoomable CPU
timeline and a "Compare runs" view of `kevlens diff`. Open your own capture
with `kevlens ui run.jsonl.gz -c kevlens.yaml`.

| The same program with `PTHREAD_PRIO_INHERIT` | A message chain with a fixed-priority server |
|---|---|
| <img src="docs/img/ui-inheritance.png" alt="With inheritance, the holder low runs at inherited priority 30 (marked with an up arrow 30) until it unlocks, so the waiter is on time and no inversion is reported."> | <img src="docs/img/ui-chain.png" alt="client (prio 30) waits 45.7 ms for a reply from gateway, which waits for worker (prio 10), while devb-eide and a prio 20 hog run in its place: priority inversion through two hops."> |
| The holder runs at the waiter's priority (↑30) until it unlocks: passes. | client → gateway → worker; the worker's channel keeps it at 10 while a prio 20 hog runs: 40.5 ms late. |

<p align="center"><img src="docs/img/ui-compare.png" width="760" alt="Compare runs: the slower build's execution time grew 189.7 µs at the median against ±23.7 µs of measured noise, so kevlens reports a regression, while the 206 µs start-latency change is attributed to the clock-tick phase and ignored."></p>

Screenshots are made from the golden captures with `tools/ui-screenshots.py`.

## In CI

```
$ kevlens check run.jsonl.gz -c kevlens.yaml
FAIL  ctrl_loop  500 Hz control loop
      2,977 executions on healthy_loop[1859607] tid 1, period 2000 µs
                              p50        p99        max
      execution time     310.1 µs   445.9 µs   787.6 µs
      start latency      426.6 µs   879.4 µs  1423.8 µs
      response time      750.8 µs  1213.8 µs  1740.4 µs
    ✗ deadline 1000 µs: 1740.4 µs (limit 1000.0 µs)  94 miss(es), 0 allowed
    ✓ p99 execution time: 445.9 µs (limit 800.0 µs)
      why:
        94 miss(es): 92 by late timer wake-up, 1 by waiting for a CPU, 1 by long execution.
        #754 (1740 µs): still asleep 1187 µs after its release; ready but not running
        158 µs while procnto-smp-instr[1] clock_cpu_1 (prio 254) ran 158 µs; a CPU was
        idle for 158 µs of that; ran 395 µs. Main cause: late timer wake-up.

FAILED  1 of 1 section(s) failed: ctrl_loop          (exit code 1)
```

That output is real (lightly trimmed): golden capture C-003 in
[`tests/golden`](tests/golden), a 500 Hz loop on QNX 8.0 under QEMU/KVM.

## How it works

```
 your program ──kevlens.h──▶ user trace events ┐
                                                ├─▶ tracelogger ─▶ run.kev
 QNX kernel (procnto-smp-instr) ─ scheduling, ──┘        │
   messages, mutexes, kernel calls                       ▼ on the target
                                                  kevlens-export (libtraceparser)
                                                         │ run.jsonl
                                                         ▼ on your PC / CI
              kevlens.yaml ──▶ kevlens check ──▶ terminal · JSON · JUnit · HTML · Perfetto
```

| Part | Where | What it does |
|---|---|---|
| [`kevlens.h`](target/include/kevlens.h) | your QNX program | Header-only. `kevlens_begin/end` mark an execution, `kevlens_release` records when it was meant to start, `kevlens_name` names a section. Compiles to nothing with `KEVLENS_DISABLE` or off QNX. |
| [`kevlens-capture`](target/capture/kevlens-capture) | QNX target | Runs `tracelogger` while your program runs, then exports the trace. |
| [`kevlens-export`](target/export/kevlens-export.c) | QNX target | Converts `.kev` to JSON Lines with QNX's own `libtraceparser`. Verified event-for-event against `traceprinter`. |
| [`kevlens`](host/kevlens) (Python) | PC or CI | Checks contracts, explains misses, writes reports. Needs only Python 3.10+ and PyYAML. |

## Quick start

**1. Instrument** the code you care about. This is the whole of
[`target/example/quickstart.c`](target/example/quickstart.c):

```c
#include <stdint.h>
#include <time.h>
#include <kevlens.h>

#define CTRL_LOOP 1

static volatile uint32_t sink;

static void control_step(void)          /* stands in for your work */
{
    for (uint32_t i = 0; i < 100000; i++) {
        sink += i;
    }
}

int main(void)
{
    struct timespec next;
    clock_gettime(CLOCK_MONOTONIC, &next);
    kevlens_name(CTRL_LOOP, "ctrl_loop");

    for (uint32_t i = 0; i < 2000; i++) {
        next.tv_nsec += 2000000;                            /* 2 ms period */
        if (next.tv_nsec >= 1000000000) {
            next.tv_nsec -= 1000000000;
            next.tv_sec++;
        }
        clock_nanosleep(CLOCK_MONOTONIC, TIMER_ABSTIME, &next, NULL);
        kevlens_release(CTRL_LOOP, i, &next);               /* when it should have started */
        kevlens_begin(CTRL_LOOP, i);
        control_step();
        kevlens_end(CTRL_LOOP, i);
    }
    return 0;
}
```

**2. Build** the target tools and your program with the QNX SDP
(see [docs/SETUP_QNX.md](docs/SETUP_QNX.md) for a QEMU target). `make` builds
the example too:

```sh
source ~/qnx800/qnxsdp-env.sh
make -C target                  # or ARCH=aarch64le for a Raspberry Pi 5
# your own program:  qcc -Vgcc_ntox86_64 -Ikevlens/target/include -o my_app my_app.c
```

**3. Install** the analyser and write a contract:

```sh
pip install .                   # from a clone of this repository
kevlens init                    # writes kevlens.yaml; edit the limits
```

**4. Capture and check** in one step, over SSH:

```sh
kevlens run -t root@my-qnx-board --upload target/build/x86_64/quickstart -s 10 \
    --html report.html --junit junit.xml -- ./quickstart
```

For the QEMU target of [SETUP_QNX.md](docs/SETUP_QNX.md), use
`-t root@127.0.0.1 -p 2222 -i ~/.ssh/qnx_vm_ed25519 --known-hosts ~/qnx-images/x86_64/local/ssh-ident`.

What these steps printed from a fresh clone, on that target (trimmed):

```
FAIL  ctrl_loop  500 Hz control loop
      2,000 executions on quickstart[5173271] tid 1, period 2000 µs
                              p50        p99        max
      execution time      34.6 µs    94.5 µs   152.3 µs
      start latency      768.3 µs   956.8 µs  1487.1 µs
        to clock tick    677.0 µs   781.1 µs  1356.8 µs
        after tick        87.5 µs   186.9 µs   334.1 µs
      response time      804.1 µs  1011.4 µs  1563.0 µs
    ✗ deadline 1000 µs: 1563.0 µs (limit 1000.0 µs)  24 miss(es), 0 allowed
    ✗ max start latency: 1487.1 µs (limit 500.0 µs)
      why:
        24 miss(es): 24 by late timer wake-up.
```

It fails, and the report says why: the program is quick, but its timer
expires only on the 1 ms clock tick. [Scenario 8](scenarios/08-timer-resolution)
shows the QNX 8.0 fix.

or capture on the target yourself (`kevlens-capture -s 10 ./my_app`) and run
`kevlens check run.jsonl` anywhere.

## Without changing the program

The kernel already records every thread's state, so a thread can be checked in
a program that never included `kevlens.h`, a server waiting for messages too:

```yaml
version: 1
threads:
  prio_bare/high:          # process/thread
    idle: NANOSLEEP        # where it waits for work; RECEIVE for servers
    deadline_us: 7000      # from waking to going back to sleep
```

On scenario 4 built with `KEVLENS_DISABLE` this fails 201 of 236 jobs, all by
priority inversion, naming `med` (C-013). It measures from the wake-up, so a
late timer is not counted; [the limits](docs/CONTRACTS.md#threads-that-are-not-instrumented)
are worth reading before relying on it.

## Ask a model for a fix (optional)

```bash
echo 'GEMINI_API_KEY=...' > .env   # git-ignored; or export it in your shell (see .env.example)
kevlens fix run.jsonl.gz -c kevlens.yaml --source my_loop.c
```

`kevlens fix` builds a prompt from the failing sections' evidence (the same
facts `check` prints: what blocked the thread, who held the mutex, which timer
woke it late) plus the one source file, asks a model for a diagnosis and a
patch, and writes `kevlens-fix.md` and `kevlens-fix.patch`. It never applies
the patch. The model proposes; the contract decides: rebuild, rerun on the
target and `kevlens check` to find out whether it worked, and a wrong patch
shows up as a failing check.

- **What leaves your machine:** the evidence excerpt (about 14 KB for the
  priority-inversion capture) and the source file go to the model provider.
  `--prompt-only` prints exactly that text and calls nothing, so you can use
  any model you like.
- **Providers:** Gemini (`GEMINI_API_KEY`; plain HTTPS from the standard
  library, nothing extra to install) or Anthropic (`pip install
  '.[ai]'` in your clone, then `ANTHROPIC_API_KEY` or an `ant auth login` sign-in).
  It uses whichever has a key (Anthropic first if both); pick one with
  `--provider gemini|anthropic` or `$KEVLENS_PROVIDER`. With no key it says so
  and exits 2. The model is `--model`, else `$KEVLENS_MODEL`, else
  `gemini-4-hydrogen` or `claude-opus-5-5`.
- **Where the key lives:** the shell environment, or a `.env` file in the folder
  you run from (`.env` is git-ignored; `.env.example` shows the format). Only
  the keys above are read from it, and a variable already set in the shell wins.
- **Gemini data use:** Google's terms say content sent on the free (unpaid)
  tier may be used to improve its products and read by human reviewers; paid
  use is not. Look at `--prompt-only` first, and do not send code you cannot
  share.
- **Optional:** `pip install .`, `check`, `ui` and the tests need no network and
  no key. The tests for `fix` mock both providers. The Gemini path has also
  been run against the live API (`gemini-4-hydrogen`, 2026-12-12); the
  Anthropic path has not.

**It has been tried for real:** [docs/evidence/c012](docs/evidence/c012/README.md)
has a failing trace, the patch Gemini proposed, the passing trace after it,
and what that evidence does not show.

## Use it from a coding agent (MCP)

`kevlens mcp` is an MCP server over stdio with three read-only tools:
`check` (the `kevlens.result/1` JSON), `explain` (why each failing section
missed, with the evidence) and `diff` (two traces, real regressions only).
The verdict comes from your contract, never from a model.

```bash
pip install '.[mcp]'          # from your clone; kevlens is not on PyPI
```

Add it to your agent's MCP configuration, for example:

```json
{ "mcpServers": { "kevlens": { "command": "kevlens", "args": ["mcp"] } } }
```

The tests drive it with the official MCP client over stdio against the real
priority-inversion captures.

## In GitHub Actions

Commit a trace (or fetch one from your test target) and add one step. It
installs kevlens, fails the job when a contract fails, and uploads the HTML,
JUnit and JSON reports as an artifact:

```yaml
- uses: CyberSarvesh/kevlens@main
  with:
    trace: captures/run.jsonl.gz
    contracts: kevlens.yaml
```

Linux runners. This repository's own CI uses it on a golden capture, passing
and failing.

## Commands

| Command | Purpose |
|---|---|
| `kevlens check TRACE [-c kevlens.yaml]` | Check a trace. `--html`, `--junit`, `--json`, `--perfetto` write reports. Exit 0 pass, 1 fail, 2 bad contract, 3 unusable trace. |
| `kevlens run -t USER@HOST -- CMD` | Upload, capture on the target, fetch, check. |
| `kevlens diff BASE NEW [--control BASE2]` | Compare two runs; exit 1 on a timing regression beyond the measured noise. |
| `kevlens ui [TRACE...]` | Explore traces in the browser: every execution, timing diagrams of misses, blocking chains, CPU timeline, run comparison. With no trace, the golden scenario captures. |
| `kevlens info TRACE` | What is in a trace: system, processes, sections. |
| `kevlens perfetto TRACE` | Open the trace in [ui.perfetto.dev](https://ui.perfetto.dev): CPU tracks, per-thread states, sections with misses highlighted. |
| `kevlens init` | Write a starter contract. |
| `kevlens fix TRACE --source FILE.c` | Ask a model for a patch for what failed (optional; sends evidence and source to the provider). |
| `kevlens mcp` | MCP server over stdio so a coding agent can check, explain and compare traces (optional). |

## Scenarios

Nine scenarios in [`scenarios/`](scenarios): a healthy baseline, seven timing
problems and a regression workflow, each with a contract and a README of what
kevlens reported on real runs:

| # | Scenario | What kevlens says |
|---|---|---|
| 1 | healthy loop | passes its 2 ms period; against a 1 ms deadline, misses are late timer wake-ups |
| 2 | overload | 101 misses, 89 by long execution |
| 3 | preemption | 124 misses, 97 by waiting for a CPU, naming the prio 40 thread |
| 4 | priority inversion | without inheritance: 216 misses, all priority inversion, naming the medium-priority thread; with `PTHREAD_PRIO_INHERIT`: passes on the checked-in capture, showing the boost; live QEMU reruns miss 1 to 4 of 250, none by inversion |
| 5 | message-passing chain | client → gateway → worker; a fixed-priority worker channel inverts through two hops (worst wait 45.7 ms) |
| 6 | stress | CPU, file and message load; prio 40 passes, prio 8 fails blaming the hogs |
| 7 | regression | base, candidate and control runs; `kevlens diff` flags the slower build only |
| 8 | late timer wake-up | with the 1 ms tick 1914 of 2,000 executions miss; with a QNX 8.0 high-resolution timer (`TIMER_TOLERANCE`) 52 do |
| 9 | priority ceiling, two CPUs | with a `PTHREAD_PRIO_PROTECT` mutex: passes, the holder at the ceiling priority; without: 248 of 250 miss by priority inversion |

Example, scenario 4 without inheritance (golden C-004):

```
#194 (19027 µs): ... blocked 18233 µs in MUTEX; ran 254 µs. Main cause: priority
inversion. It waited 18233 µs for mutex 0x13c56c2050 (protocol none) held by
prio_inversion[2555927] low (prio 10); it ran 1748 µs, was ready but preempted
16486 µs. PRIORITY INVERSION: prio_inversion[2555927] med (prio 20) ran 11512 µs,
devb-eide[65544] eide_driver_thread (prio 21) ran 3794 µs while a prio 30 thread waited.
```

## Reports

- **Terminal**: verdict, distribution, every check, worst executions, why they missed.
- **HTML**: one self-contained file (no scripts, no network). Response time of
  every execution against the deadline, histogram, and a "where the time
  went" bar for each miss.
- **JUnit**: one test case per contract check, so CI shows timing failures as
  test failures.
- **JSON**: schema `kevlens.result/1` for your own tooling.
- **Perfetto**: the whole trace with kevlens sections and misses marked.

## What is verified

Every claim about QNX is checked against the SDP 8.0 documentation and real
captures. See [docs/QNX_EVIDENCE.md](docs/QNX_EVIDENCE.md) for where each QNX
feature is used and [docs/TRACE_FINDINGS.md](docs/TRACE_FINDINGS.md) for what
the captures showed, including the mistakes along the way.

- The exporter's output matches `traceprinter` for every event count, with
  identical timestamps (`tools/check-export.py`).
- Execution times from the trace agree with the program's own `ClockCycles()`
  measurement (314.7 vs 315.2 µs mean on C-003).
- 186 tests, including golden tests that pin the verdicts and explanations
  of sixteen real captures, and a CI step that checks the scenario contracts'
  exit codes on them through the command line (the stress scenario has no
  committed capture).
- Priority inheritance, server priority inheritance, `THSEND` and the 1 ms
  clock tick were each confirmed in a capture before the analyser relied on
  them ([TRACE_FINDINGS](docs/TRACE_FINDINGS.md) C-004 to C-008).

## Status

Works today, on QNX 8.0 under QEMU x86_64: instrumentation, capture, export,
contracts on marked sections and on unmarked threads, release-based latency
split at the clock tick, miss explanations,
mutex and message-passing blocking chains, priority-inversion detection,
run-to-run regression checks, all nine scenarios, all five report formats
and CI. Not done yet:

- testing on a Raspberry Pi 5: the target code cross-compiles for `aarch64le`
  with `-Werror` (SDP 8.0 Build 141) but has not run on ARM hardware;
- lower memory use for very long captures (~780 MB for 830,000 events).

## What the instrumentation costs

Measured on the QEMU target ([C-009](docs/TRACE_FINDINGS.md)), median of
three runs, for one `kevlens_begin` + `kevlens_end` pair:

| | tight loop | right after a sleep, as a periodic loop does |
|---|---|---|
| `KEVLENS_DISABLE` | nothing | nothing |
| compiled in, no trace being recorded | 7–8 ns | 0.33–0.37 µs |
| while `tracelogger` records | 0.5–0.65 µs | 11–34 µs |

The last cell is the one to budget for. It is measured under virtualisation;
it has not been measured on real hardware.

## Documentation

[Architecture](docs/ARCHITECTURE.md) ·
[Timing contracts](docs/CONTRACTS.md) ·
[Event schema](docs/EVENT_SCHEMA.md) ·
[QNX setup](docs/SETUP_QNX.md) ·
[Codelab: find and fix a priority inversion](docs/CODELAB.md) ·
[Decision log](docs/DECISIONS.md) ·
[Changelog](CHANGELOG.md)

## Licence

MIT. kevlens is an independent project for the QNX Global Hackathon and is
not affiliated with or endorsed by BlackBerry QNX. QNX is a trademark of
BlackBerry Limited. The repository contains no QNX SDP files.
