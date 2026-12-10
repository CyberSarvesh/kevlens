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
| `<stat>_<metric>_us` | A limit on a statistic. `stat` is `max`, `p50`, `p90`, `p99` or `p999`; `metric` is one of the four below. |

| Metric | Definition |
|---|---|
| `exec` | `kevlens_begin` to `kevlens_end` of one execution (includes any preemption inside it). |
| `start_latency` | Release to `kevlens_begin`. |
| `response` | Release to `kevlens_end`. Compared with `deadline_us`. |
| `period` | `kevlens_begin` of one execution to the next. |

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

## Exit codes

| Code | Meaning |
|---|---|
| 0 | every contract passed |
| 1 | at least one contract failed |
| 2 | usage error or invalid contract file |
| 3 | the trace is unusable (missing, malformed, or the kernel dropped events; `--allow-drops` downgrades drops to a warning) |
