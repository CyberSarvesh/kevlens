# Scenario 2: overload

One SCHED_FIFO thread (prio 30, pinned to CPU 0) runs a 500 Hz loop. A normal
period does ~300 µs of work; every 50th period also runs a batch of ~2.5 ms,
which is more than the 2 ms period. Nothing else interferes: the loop simply
has more work than time.

```sh
overload [-n periods] [-b batch_every] [-w work_us] [-W batch_us]
kevlens check run.jsonl -c scenarios/02-overload/kevlens.yaml
```

## What kevlens reports (QEMU x86_64, capture C-005)

```
✗ deadline 2000 µs: 4659.9 µs (limit 2000.0 µs)  101 miss(es), 0 allowed
✗ p99 execution time: 2977.3 µs (limit 1000.0 µs)
why:
  101 miss(es): 89 by long execution, 12 by late timer wake-up.
  #1149 (4660 µs): still asleep 1103 µs after its release; ... ran 3543 µs.
  Main cause: long execution.
```

The batch periods miss because of their own execution time. The period after
each batch then starts late (the loop is still busy), which the explanation
attributes to long execution as well. The 12 late-wake-up misses are periods
where the QEMU timer added more than usual to an otherwise normal period.
