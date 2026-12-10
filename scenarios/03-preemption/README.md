# Scenario 3: preemption

A 500 Hz control loop (prio 30) shares CPU 0 with a telemetry thread at
prio 40 that wakes every 37 ms and computes for ~1.5 ms. The two periods
drift against each other, so now and then the burst lands on a control
period and the loop waits for the CPU.

```sh
preemption [-n periods] [-B burst_us] [-P burst_period_us]
kevlens check run.jsonl -c scenarios/03-preemption/kevlens.yaml
```

## What kevlens reports (QEMU x86_64, capture C-005)

```
✗ deadline 2000 µs: 8245.2 µs (limit 2000.0 µs)  124 miss(es), 0 allowed
why:
  124 miss(es): 97 by waiting for a CPU, 23 by late timer wake-up, 4 by long execution.
  #1062 (5197 µs): ... ready but not running 3016 µs while
  preemption telemetry (prio 40) ran 2994 µs ... Main cause: waiting for a CPU.
```

The loop runs at 30 rather than lower on purpose. In a first version at
prio 20, the disk driver (`devb-eide`, prio 21) and network stack (`io-sock`,
prio 21) preempted it too, and when the raw trace was written to disk the
disk driver itself ran for up to 16 ms at a time. That finding is why
`kevlens-capture` now writes the raw trace to `/dev/shmem` by default.
