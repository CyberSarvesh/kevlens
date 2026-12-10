# Scenario 4: priority inversion

Three SCHED_FIFO threads share CPU 0 and one mutex, in a 10 ms frame:

| Thread | Priority | Starts at | Does |
|---|---|---|---|
| `low` (section `low_logger`) | 10 | 0 ms | locks the mutex, ~3 ms of work, unlocks |
| `high` (section `high_ctrl`) | 30 | 1 ms | needs the mutex for ~0.2 ms |
| `med` (section `med_hog`) | 20 | 1.5 ms | ~5 ms of work, never touches the mutex |

```sh
prio_inversion -m none -n 250      # PTHREAD_PRIO_NONE: unbounded inversion
prio_inversion -m inherit -n 250   # PTHREAD_PRIO_INHERIT (QNX default)
kevlens check run.jsonl -c scenarios/04-priority-inversion/kevlens.yaml
```

## What kevlens reports (QEMU x86_64, captures C-004)

| | `high_ctrl` response p50 / max | Inversions | Verdict |
|---|---|---|---|
| `-m none` | 8.25 / 19.03 ms | 227 over 100 µs | **FAIL** (exit 1) |
| `-m inherit` | 2.83 / 5.87 ms | none | **PASS** (exit 0) |

With `-m none`, the worst execution reads:

> waited 18233 µs for mutex 0x13c56c2050 (protocol none) held by
> prio_inversion low (prio 10); it ran 1748 µs, was ready but preempted
> 16486 µs. PRIORITY INVERSION: med (prio 20) ran 11512 µs, devb-eide
> eide_driver_thread (prio 21) ran 3794 µs while a prio 30 thread waited

With `-m inherit`, the same wait reads "it ran 3308 µs at inherited priority
30": the kernel raised `low` to `high`'s priority, so `med` could not run.

Everything in those sentences comes from the kernel trace: the mutex
address, protocol and owner from the `SYNC_MUTEX_LOCK` call, the priorities
from thread-state events, and who ran from THRUNNING events.
