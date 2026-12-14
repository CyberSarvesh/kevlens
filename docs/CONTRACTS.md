# Timing contracts

A timing contract is a small YAML file, versioned next to your code, that
says how fast each instrumented section must be. `kevlens check` (and
`kevlens run`) compare a trace against it and exit non-zero on a violation,
so a timing regression fails CI the same way a broken unit test does.

```yaml
version: 1
sections:
  ctrl_loop:                    # the name passed to kevlens_name(), or "#<id>"
    description: 500 Hz control loop
    period_us: 2000             # released every 2 ms
    deadline_us: 1000           # each run must finish within 1 ms of its release
    allowed_misses: 0
    max_start_latency_us: 500   # release jitter
    p99_exec_us: 800
    min_executions: 100
priority_inversion: {max_us: 0}  # optional, applies to the whole trace
```

`kevlens init` writes this file as a starting point.

## Keys

| Key | Meaning |
|---|---|
| `period_us` | Activation period. Used to infer releases when the program does not log them, and to warn when the observed period disagrees by more than 1 %. |
| `deadline_us` | Each execution must end within this long after its release. |
| `allowed_misses` | How many deadline misses are tolerated (default 0). |
| `min_executions` | Fail if the section ran fewer times than this (default 1). Catches a section that silently stopped running. |
| `description` | Free text shown in reports. |
| `<stat>_<metric>_us` | A limit on a statistic. `stat` is `max`, `p50`, `p90`, `p99` or `p999`; `metric` is one of the six below. |

| Metric | Definition |
|---|---|
| `exec` | `kevlens_begin` to `kevlens_end` of one execution (includes any preemption inside it). |
| `start_latency` | Release to `kevlens_begin`. |
| `tick_wait` | Release to the kernel clock-thread run that preceded the wake-up: the timer resolution part of start latency. |
| `after_tick` | That clock-thread run to `kevlens_begin`: start latency without the timer resolution. Use it to bound scheduling latency independently of where releases fall within the tick (DECISIONS D-010). |
| `response` | Release to `kevlens_end`. Compared with `deadline_us`. |
| `period` | `kevlens_begin` of one execution to the next. |

`tick_wait` and `after_tick` exist only when release times are known, the
thread was asleep at at least 90 % of its releases and a clock thread ran
before each wake-up; a limit on them fails with that explanation otherwise.

Percentiles use the nearest-rank method. A section in the trace without a
contract is still measured and reported, but never fails. A contract whose
section never appears in the trace fails, with a hint.

## Where release times come from

Start latency and response time are measured from each execution's
*release*, the moment it was meant to start. kevlens uses, in order:

1. **`kevlens_release()` marks** (recommended). The program calls
   `kevlens_release(id, seq, &release)` right after waking, with the
   CLOCK_MONOTONIC time it slept until. The mark records how late the thread
   is on CLOCK_MONOTONIC, so the release lands exactly on the trace's time
   axis. Reports show `release_source: marks`.
2. **A period grid**, when there are no marks but `period_us` is set.
   Releases are assumed to be `anchor + seq × period`, anchored at the
   least-delayed executions. This measures *jitter*, not absolute latency:
   on capture C-003 it understated start latency by about 124 µs (the
   minimum wake-up latency) and found 17 of the 19 real misses. Lasting
   steps of the grid are detected and reported. Reports warn when the grid
   is used.
3. **Nothing**: release = begin, so response = exec, and latency limits fail
   with a message saying what to add.

## Priority inversion

```yaml
priority_inversion: {max_us: 1000}
```

A top-level rule for the whole trace. It fails when any thread waits on a
mutex owner or message-passing server that sits READY while threads with a
priority below the waiter's run on its CPU for more than `max_us` in total
during that wait. Waits are followed through chains (a client waiting for a
gateway that waits for a worker), up to four hops. Waiting on a holder that
runs, or that is preempted only by threads above the waiter, is blocking,
not inversion (DECISIONS D-009). A contract may consist of this rule alone.

Without the rule, inversions are still reported, as a note.

## Comparing two runs

`kevlens diff BASE NEW [--control BASE2] [-c contracts.yaml]` compares
each section's `exec`, `start_latency`, `after_tick` and `response` at p50
and p99, and exits 1 on a regression. A change counts only when it exceeds
`--threshold` percent (10), `--floor` µs (50), twice the half-split noise
of either run and, with `--control` (the base build captured again,
best after NEW), the spread between the two base runs. Start latency and
response time are judged after the clock tick when both runs have the
split. More misses, a newly failing contract or rule, and a section that
no longer runs also regress. See `scenarios/07-regression`.

## Exit codes

| Code | Meaning |
|---|---|
| 0 | every contract passed |
| 1 | at least one contract failed (`check`, `run`) or a regression was found (`diff`) |
| 2 | usage error or invalid contract file |
| 3 | the trace is unusable (missing, malformed, or the kernel dropped events; `--allow-drops` downgrades drops to a warning) |

## Threads that are not instrumented

The kernel trace records every thread's state changes, so a thread can be
checked in a program that never included `kevlens.h`:

```yaml
version: 1
threads:
  prio_inversion/high:        # process/thread, or process/tid N
    idle: NANOSLEEP           # the state it waits for work in (the default)
    deadline_us: 7000         # from waking to going back to sleep
    min_executions: 100
```

One **job** is: the thread leaves its idle state (release), first runs
(begin) and returns to the idle state (end). Use `idle: NANOSLEEP` for a loop
that sleeps until its next period, `idle: RECEIVE` for a server or a loop
driven by pulses, or a list of states. Waiting for anything else (a mutex, a
reply) is part of the job. Misses are explained like any section's.

Thread names are the ones set with `pthread_setname_np()`; a name matching two
threads is an error. `period_us`, `tick_wait` and `after_tick` do not apply.

What it cannot see, compared with `kevlens_begin()` / `kevlens_release()`:

- **A late timer.** The release is the wake-up, so time between the moment the
  loop meant to wake and the kernel waking it is not counted.
- **Overruns.** A loop already late for its next period does not sleep, so two
  jobs are measured as one long one (13 times in capture C-004, C-013).
- **The last job** before a thread exits is not counted.

## Executions that never finish

An execution with a begin and no end has no response time. If it was already
over `deadline_us` (or `max_exec_us` / `max_response_us`) when the trace
ended, it counts against that limit, so a hung loop fails. One that was still
within the limit is ignored as cut off by the end of the trace.

A section or key written twice in the file is an error.

