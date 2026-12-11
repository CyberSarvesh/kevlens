# Scenario 8: late timer wake-ups, and the high-resolution fix

By default a QNX timer expires on the 1 ms clock tick: a thread that asks to
wake between two ticks wakes at the next one. For a control loop with a 1 ms
deadline that wait alone can use up the budget.

`hr_loop` is a 500 Hz loop woken by a periodic timer pulse. With `-H` it
first gives the timer a tolerance below one tick,
[`timer_settime()` with `TIMER_TOLERANCE`](https://www.qnx.com/developers/docs/8.0/com.qnx.doc.neutrino.prog/topic/timing_tolerance.html),
which makes it a high-resolution timer. Nothing else changes.

```sh
hr_loop [-H] [-p period_us] [-u work_units] [-n iterations] [-P priority]
kevlens run -t USER@HOST --upload target/build/x86_64/hr_loop -c scenarios/08-timer-resolution/kevlens.yaml -- ./hr_loop      # tick
kevlens run -t USER@HOST --upload target/build/x86_64/hr_loop -c scenarios/08-timer-resolution/kevlens.yaml -- ./hr_loop -H   # high-resolution
```

## What kevlens reported (QEMU x86_64, capture C-010)

2,000 executions per run, two runs of each mode:

| | tick timer | high-resolution timer |
|---|---|---|
| start latency, p50 | 788 and 1018 µs | 215 and 186 µs |
| start latency, p99 | 1214 and 1411 µs | 644 and 526 µs |
| misses of the 1 ms deadline | 1914 and 2000 | 52 and 17 |
| of those, by late timer wake-up | 1914 and 2000 | 37 and 9 |

**It still fails the contract.** The high-resolution timer removes most of
the wait, not all lateness: under QEMU some wake-ups are still late, and some
executions run long. Real hardware has not been measured.

In the report's "to clock tick" row, a high-resolution run shows the time to
the timer's own interrupt.

## Why not change the tick?

`ClockPeriod()` can only read the tick on QNX 8.0
([reference](https://www.qnx.com/developers/docs/8.0/com.qnx.doc.neutrino.lib_ref/topic/c/clockperiod.html));
the tick is set at boot with `procnto -C`. A tolerance affects only the timer
that asks for it. It needs the `PROCMGR_AID_HIGH_RESOLUTION_TIMER` ability
(root has it), and the QNX documentation warns it can add hardware
interrupts. `clock_nanosleep()` has no documented equivalent, which is why
this loop uses a timer and `MsgReceivePulse()`.
