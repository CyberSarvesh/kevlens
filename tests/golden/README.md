# Golden traces

Real captures from QNX 8.0, exported on the target with `kevlens-export`.
Tests assert numbers that were cross-checked independently, so a change to
the analyser that alters them is a change in behaviour, not noise.

| File | Capture | What it is | Independent checks |
|---|---|---|---|
| `c002-healthy-loop.jsonl.gz` | C-002, 2026-12-09, QEMU x86_64, 2 CPUs | `tracelogger -w -s 6` while `healthy_loop -n 2000` ran (SCHED_FIFO 20, period 2000 µs) | Event counts and all 13,833 THRUNNING timestamps match `traceprinter` (`tools/check-export.py`); execution times agree with the program's own `ClockCycles()` measurement (mean 427.1 vs 436.6 µs, max 834.8 vs 854.9 µs) |

| `c003-healthy-loop-release-marks.jsonl.gz` | C-003, 2026-12-10, same target | `kevlens-capture -k -s 7 ./healthy_loop -n 3000`, now logging `kevlens_release()` after every wake-up | Event counts and all 19,351 THRUNNING timestamps match `traceprinter`, which also decodes the release payloads (event 964, `d0:0x00400000 d1:0x000752bb` = id 1, seq 0, 479,931 ns late); mean execution 314.7 µs vs the program's own 315.2 µs |


Scenario captures, 2026-12-10, same QEMU x86_64 target, each taken with
`kevlens-capture` (raw trace in `/dev/shmem`) and checked by
`tests/test_golden_scenarios.py` against the scenario's own contract:

| File | Program | Independent check | SHA-256 (uncompressed) |
|---|---|---|---|
| `c004-prio-inversion-none.jsonl.gz` | `prio_inversion -m none -n 250` | traceprinter: all checks passed | `7619ca33…37b383` |
| `c004-prio-inversion-inherit.jsonl.gz` | `prio_inversion -m inherit -n 250` | traceprinter: all checks passed | `8c37d652…6ac31c` |
| `c005-overload.jsonl.gz` | `overload` | traceprinter: all checks passed | `5f02aedc…68e51e1` |
| `c005-preemption.jsonl.gz` | `preemption` | traceprinter: all checks passed | `9e63f6b3…2b72b21e` |
| `c006-msg-chain-inherit.jsonl.gz` | `msg_chain -m inherit -n 250` | traceprinter: all checks passed | `e1b5e8f7…4518da7` |
| `c006-msg-chain-fixed.jsonl.gz` | `msg_chain -m fixed -n 250` | traceprinter: all checks passed | `b1c7dbd6…70ebcaa` |
| `c007-healthy-loop-base.jsonl.gz` | `healthy_loop -n 2000` | exec mean 353.5 µs vs the program's own 353.9 µs | `c7a399e5…bf03bcabc` |
| `c007-healthy-loop-base-again.jsonl.gz` | the same build, run again | exec mean 355.4 vs 355.8 µs | `be692cd5…a632fbe6ca` |
| `c007-healthy-loop-w450.jsonl.gz` | `healthy_loop -n 2000 -w 450` | exec mean 599.8 vs 600.2 µs | `4192f18a…02132a8e759b` |

The C-007 runs were captured without keeping the raw `.kev`, so they have
no traceprinter check; the program's own `ClockCycles()` measurement is the
independent check. The two base runs are the same binary: their start
latency differs by 400 µs because of the clock-tick phase
(TRACE_FINDINGS C-007). The scenario 6 stress captures (70 MB each) are
too large to commit.

SHA-256 of the uncompressed export of C-003:
`beb05c1f3cd0964d1421a58e2e868c4647ef92d5f686b740bb0515baab6d7313`
(raw `.kev`: `78113751…7d98`, not committed).

SHA-256 of the uncompressed export of C-002:
`362a16c3d5a0aaac0d7c9f117b65d70e597e13a80819e9e09fe8255b6817c191`.
The raw `.kev` (sha256 `bf731c92…9652`) is not committed.

These files contain kernel trace data (process names, thread states,
timestamps) from our own test image. They contain no QNX binaries, headers
or licence material (decision D-004).

## C-010: one loop, tick timer and high-resolution timer

`kevlens run ... -s 6 -- ./hr_loop` and `./hr_loop -H` (scenario 8) on the
same QEMU target, 2026-12-11; the first run of each mode, 0 dropped events.
Not cross-checked against `traceprinter`. SHA-256 of the files:
`c010-timer-tick` `493c7f8f...53f68bc`, `c010-timer-highres`
`17319b00...f65e09`.

## C-013 and C-014: no instrumentation, and a priority ceiling

Taken with `kevlens run -s 5` on the same QEMU target, 2026-12-14. Not
cross-checked against `traceprinter`. SHA-256 of the uncompressed exports:

| File | Program | SHA-256 |
|---|---|---|
| `c013-bare-no-kevlens-h.jsonl.gz` | `prio_inversion -n 250` built with `-DKEVLENS_DISABLE` | `1c88ac41…8b8efb13` |
| `c014-ceiling-on.jsonl.gz` | `ceiling -m ceiling -n 250` | `8604e13d…826a4e0` |
| `c014-ceiling-none.jsonl.gz` | `ceiling -m none -n 250` | `3be598af…b9542a4` |

