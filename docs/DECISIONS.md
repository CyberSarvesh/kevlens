# Decision log

Format: one entry per decision that would be expensive to reverse. Newest last.

---

## D-001 · Primary target is QEMU x86_64 on a WSL2 Ubuntu host
**Date:** 2026-12-09 · **Status:** accepted

The development host is Windows 11 with WSL2 (Ubuntu 22.04). KVM is available
inside WSL2 (`/dev/kvm` exists), so QEMU can run with hardware acceleration.
QNX SDP 8.0 will be installed on the Linux side of WSL, not on Windows, so that
build scripts are the same ones a Linux user runs.

**Consequences:** timing numbers from a VM inside a VM-hosted Linux are noisy.
Contracts and regression thresholds must be calibrated per platform, and any
headline numbers we publish should also be shown on Raspberry Pi 5 if time allows (Tier 3).

## D-002 · Host analyser in Python
**Date:** 2026-12-09 · **Status:** accepted

Python over Rust because of the 5-day schedule: faster iteration, `pipx install`
on all three host OSes, and mature libraries for HTML templating, statistics
(distribution comparison for regression detection), and Protobuf (Perfetto).
Performance on large traces is handled with columnar data and is measured and
published rather than assumed.

**Revisit if:** analysing a realistic 60 s capture takes more than ~10 s.

## D-003 · MIT licence
**Date:** 2026-12-09 · **Status:** accepted

The brief allows Apache-2.0 or MIT. MIT is short, GitHub detects it reliably,
and nothing in the project relies on Apache-2.0's patent grant.

## D-004 · No QNX artefacts in the repository
**Date:** 2026-12-09 · **Status:** accepted

QNX SDP under QNX Everywhere is non-commercial and licensed per user. The repo
never contains SDP binaries, licence files, QNX headers or built QEMU images
(enforced by `.gitignore`). Hosted CI runs only the host-side analyser against
golden traces; anything that needs the SDP runs on a self-hosted runner owned
by a licensed user. Exact licence terms are to be checked before designing CI (ARCHITECTURE Q4).

## D-005 · Project name: kevlens
**Date:** 2026-12-09 · **Status:** accepted

The working title "Deadline" clashed on PyPI (`deadline` is the AWS Deadline
Cloud client), as did `punctual` and `tardy`. "kevlens" refers to QNX's `.kev`
trace files, is free on PyPI, and keeps the QNX trademark out of the product
name (we describe it as a tool *for* QNX). Package, CLI and header share the
name: `kevlens`, `kevlens.h`, `kevlens-capture`, `kevlens-export`.

## D-006 · Static libtraceparser, names generated at build time
**Date:** 2026-12-09 · **Status:** accepted

The QEMU image ships no shared `libtraceparser`, so `kevlens-export` links
`libtraceparser.a` statically; nothing from the SDP has to be copied to the
target separately. Thread-state and kernel-call names come from the SDP's
`<sys/states.h>` and `<sys/kercalls.h>` via `gen-names.sh` at build time, so
the names always match the installed SDP and no QNX header text is
committed (D-004).

## D-007 · Release times from the program, not inferred
**Date:** 2026-12-10 · **Status:** accepted

Start latency and response time need each execution's release. Inferring
it from a period grid gave verdicts that depended on which group of
wake-ups the anchor landed on (TRACE_FINDINGS, C-003 section). The program
knows its release exactly, so `kevlens_release()` logs it. It records
lateness on CLOCK_MONOTONIC at the call rather than an absolute time,
so no conversion between CLOCK_MONOTONIC and ClockCycles is needed and a
step between the two clocks cannot corrupt it. The grid remains as a
fallback, with phase-step detection, and every report says which source it
used.

**Revisit if:** the two `trace_logi()` calls per execution plus one
`clock_gettime()` prove too expensive on real hardware.

## D-008 · Explanations from thread states, attributed by largest share
**Date:** 2026-12-10 · **Status:** accepted

A miss is explained by splitting release-to-end into the section thread's
kernel states: asleep after release (late wake-up), READY (waiting for a
CPU, with who ran instead), blocking states, and running. The "main cause"
is the largest of those, counting only running time beyond the section's
median. This is simple enough to state in one sentence, and every number
in it can be checked in Perfetto. Blocking is followed through mutex
owners and message-passing servers since D-009.

## D-009 · Priority inversion is measured, not inferred from priorities
**Date:** 2026-12-10 · **Status:** accepted

A wait counts as a priority inversion only when, during the wait, the
holder is READY on its CPU and threads with a priority *below the waiter's*
run there instead. The inverted time is what those threads ran. Blocking on
a lower-priority holder that is itself running is not an inversion, nor is
preemption by threads above the waiter: both are bounded by the holder's
own work and are reported as plain blocking. Chains (client → gateway →
worker) are followed up to four hops, and the end of the chain is what is
measured, against the first waiter's priority.

The holder comes from the trace, not from assumptions: the mutex owner word
of `SYNC_MUTEX_LOCK` (left unknown when the empirical decoding does not
match exactly one thread), and the thread that logged the matching receive.

**Alternatives:** flagging every wait on a lower-priority holder. Rejected:
with inheritance working (C-004 inherit), every wait would be flagged.
**Revisit if:** priority-ceiling mutexes appear in a capture (decoded as
`ceiling`, but not yet exercised).

## D-010 · Start latency is split at the clock tick
**Date:** 2026-12-10 · **Status:** accepted

Timers expire on the clock tick, so the wait for the next tick depends on
where a release falls within it, which changes from run to run (C-007:
400 µs between two runs of one build). kevlens keeps `start_latency` as
measured, because deadlines care about it, and adds `tick_wait` and
`after_tick`, using the clock thread run before each wake-up as the tick.
The split is only shown when at least 90 % of executions have one.
`kevlens diff` compares start and response times after the tick, and
deadline misses in full.

**Revisit if:** a target uses a tickless or high-resolution timer mode
where no clock thread runs before wake-ups (the split then disappears
rather than being wrong).

## D-011 · Regressions must beat three kinds of noise
**Date:** 2026-12-10 · **Status:** accepted

A metric regresses in `kevlens diff` only when the change exceeds all of:
`--threshold` percent (10), `--floor` µs (50), twice the half-split spread
within either run, and, with `--control`, the spread between two runs of
the base build. Fixed limits alone either flagged the same build compared
with itself (p99 moved 73 µs) or would hide real changes in quiet metrics;
the data-driven terms adapt per metric. The recommended order is base,
candidate, base again, so host drift lands between the two base runs.

**Revisit if:** runs are too short for halves to be meaningful (under 40
executions the half-split is skipped).

## D-012 · Raw traces go to RAM during capture
**Date:** 2026-12-10 · **Status:** accepted

`kevlens-capture` writes the `.kev` to `/dev/shmem` when it exists. Writing
to disk woke `devb-eide` at priority 21, above the loops under test, for up
to 16 ms (C-005): the measurement changed what it measured. The export is
written where `-o` says and its temporary file sits next to it.

**Revisit if:** traces outgrow target RAM; a long capture would then need
tracelogger's ring mode or a disk on another controller.

## D-013 · Every miss gets a cause, the worst 20 get the details
**Date:** 2026-12-10 · **Status:** accepted

Naming who ran while a thread was READY needs the CPU timeline for the
whole window. A starved loop had 2,494 misses sharing one 1.7 s backlog,
and detailing all of them took 6 minutes (C-008). Causes come from the
thread's own states and stay exact for every miss; "ran instead" and idle
time are computed for the 20 worst, which is what the reports show. JSON
breakdowns carry `detailed` so consumers can tell.

## D-014 · The UI is a local server over the same analysis
**Date:** 2026-12-10 · **Status:** accepted

`kevlens ui` serves JSON computed by the same `analyze()` as `kevlens check`
from `http.server`, and the page only draws it. A static HTML file could not
take an arbitrary execution apart on demand (the timing diagram of one
execution needs the CPU timeline and wait chains at that moment), and a
second implementation in JavaScript could drift from the CLI's verdicts.
Tests compare the API with the golden numbers. The page uses no framework
and no build step, so `pip install .` is still all it takes. The Latin
subsets of Barlow and Barlow Condensed (SIL Open Font License,
`static/fonts/OFL.txt`) are bundled, 132 KB, so the page makes no network
request. The server binds to 127.0.0.1 only.

**Alternatives:** a JS framework with a bundler (adds a toolchain to a
Python package); Perfetto alone (shows the trace, not why a deadline was
missed).

## D-015 · Fix late wake-ups per timer, not by changing the tick

Scenario 8 uses a timer tolerance. The first plan was to shorten the tick with
`ClockPeriod()`, but on QNX 8.0 that call only reads it ("new" must be NULL);
the tick is a boot option (`procnto -C`).

**Alternatives:** rebuilding the image with another tick (changes the target
every earlier capture came from, and every thread on it); busy-waiting to the
release time (burns a CPU).

## D-016 · A model proposes a patch; the contract decides

`kevlens fix` sends the failing evidence and one source file to a model and
writes the answer and a patch to files. It applies nothing, and no verdict
comes from a model: only rebuilding, rerunning and `kevlens check` show
whether a patch worked. `--prompt-only` shows exactly what would be sent.

**Alternatives:** applying and rebuilding automatically (changes the user's
code unasked, and needs a target in the loop); letting the model judge the
trace (verdicts would stop being reproducible).

## D-017 · Model and MCP support are optional

The analyser, `check`, `ui` and CI need only PyYAML. The Anthropic SDK and the
MCP SDK are extras (`kevlens[ai]`, `kevlens[mcp]`) imported when first used.
Gemini needs one HTTPS request, so it uses the standard library.

**Alternatives:** one install with everything (more to break on a machine that
only wants to check a trace).

## D-018 · Larger tracelogger buffers by default

With the default buffers, 11 of 36 captures through `kevlens run` dropped
events; with `-k 128 -b 512`, 0 of 36 (TRACE_FINDINGS C-011). Why the drops
did not reproduce in a loop on the target is still unexplained.

**Alternatives:** retrying a lossy capture (hides the cause and doubles the
time); accepting drops with `--allow-drops` (judges a trace with holes in it).

## D-019 · Thread contracts build ordinary sections from thread states

A thread without `kevlens.h` is measured from the kernel's state records: a
job starts when it leaves its idle state (NANOSLEEP unless the contract says
otherwise) and ends when it returns. The result is a `Section`, so checks,
explanations and reports need no second code path. Threads are matched by
`process/thread` name, never by pid, so a contract holds across runs; a name
matching two threads is an error. The release source is `wake`: it gets no
clock-tick split, because the kernel cannot know when the program meant to
wake.

**Alternatives:** guessing the intended release from a period grid (an overrun
shifts every later job); matching by pid (changes every run).

## D-020 · An execution that never finished is a miss once it is overdue

It has no response time, so it is kept apart from the measured executions and
their statistics, and added to the miss count.

**Alternatives:** ignoring it (a hung loop passes); giving it the trace end as
its end (distorts every percentile with a number that depends on when the
capture stopped).

