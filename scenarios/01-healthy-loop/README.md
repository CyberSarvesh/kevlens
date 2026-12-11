# Scenario 1: healthy loop

A 500 Hz control loop (prio 20, 2 ms period, about 300 µs of work) with
nothing competing with it. It is the baseline the other scenarios break.

```sh
healthy_loop [-p period_us] [-w work_us | -u units] [-n iterations] [-P priority]
kevlens check run.jsonl -c scenarios/01-healthy-loop/kevlens.yaml
```

## What kevlens reports (QEMU x86_64, capture C-003)

```
PASS  ctrl_loop
      2,977 executions, period 2000 µs
                              p50        p99        max
      execution time     310.1 µs   445.9 µs   787.6 µs
      start latency      426.6 µs   879.4 µs  1423.8 µs
        to clock tick    326.5 µs   617.1 µs  1093.2 µs
        after tick        99.5 µs   275.2 µs   773.2 µs
      response time      750.8 µs  1213.8 µs  1740.4 µs
    ✓ deadline 2000 µs: 1740.4 µs (limit 2000.0 µs)  0 miss(es), 0 allowed
```

The contract's deadline is the period. It is not a tight one for a reason:
most of the start latency is the wait for the 1 ms clock tick that expires
the timer ("to clock tick"), which the code cannot shorten. Against a 1 ms
deadline the same capture has 94 misses, 92 of them by late timer wake-up
(the sample output in the [main README](../../README.md)).

The margin depends on the machine. Under QEMU, on a loaded host, a live run
can exceed 2 ms; kevlens then says where the time went.
