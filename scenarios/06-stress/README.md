# Scenario 6: a control loop under load

A 500 Hz loop (~300 µs of work, prio 40 by default) runs while the system is
kept busy below it:

| Load | Priority | What it does |
|---|---|---|
| `hog_cpu0`, `hog_cpu1` | 9 | one per CPU, pinned: 4 ms of computing, 1 ms asleep |
| `file_io` | 12 | two 256 KiB write/read cycles in `/dev/shmem`, then 1 ms asleep |
| `ping`, `pong` | 15 | ten message round trips, then 1 ms asleep |

```sh
stress            # loop at prio 40, above all load
stress -P 8       # loop below the hogs
kevlens check run.jsonl -c scenarios/06-stress/kevlens.yaml
```

## What kevlens reports (QEMU x86_64, capture C-008)

| | p99 / max response | Verdict |
|---|---|---|
| prio 40 | 2.23 / 7.62 ms | **PASS** (exit 0) |
| prio 8 | 1757.9 / 1763.4 ms | **FAIL** (exit 1): 2,413 misses, 2,263 by waiting for a CPU |

At prio 8 the explanations name the hogs:

> ready but not running 1499845 µs while stress hog_cpu1 (prio 9) ran
> 422893 µs, stress hog_cpu0 (prio 9) ran 359115 µs

At prio 40 nothing in the trace runs in the loop's place. The handful of
slow executions (up to 6.3 ms of a 300 µs computation) show the loop
RUNNING alone on its CPU the whole time: the host did not run QEMU's
virtual CPU, and the guest cannot see that. The contract therefore checks
the tail (p99 within 3 ms) and a 10 ms bound rather than a 2 ms hard
deadline, which on QEMU would test the host.

## Lessons from building it

* The first version ran the hogs at prio 10 with no stop time. With the
  loop at 8 the loop never ran, so it never told the load to stop, and the
  hogs starved everything else at 10, sshd included: the target had to be
  restarted. Load threads now stay below 10 and stop at a fixed time.
* An unthrottled ping-pong produced a 262 MB trace in 5 s, because every
  kernel call is a trace event. Bursts with 1 ms pauses give ~36 MB.
* Exporting that trace overflowed the 64 MB `/data` disk, which is why the
  exporter now fails cleanly on a full disk and keeps its temporary file
  next to its output.
* Analysing the starved run took 6 minutes: thousands of misses, each
  rescanning the same 1.7 s of context switches. Only the 20 worst misses
  now get the "who ran instead" detail; all of them still get a cause.
  Both runs analyse in 20–28 s (about 10 s of it is reading 830k events).
