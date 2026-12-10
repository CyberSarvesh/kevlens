# Golden traces

Real captures from QNX 8.0, exported on the target with `kevlens-export`.
Tests assert numbers that were cross-checked independently, so a change to
the analyser that alters them is a change in behaviour, not noise.

| File | Capture | What it is | Independent checks |
|---|---|---|---|
| `c002-healthy-loop.jsonl.gz` | C-002, 2026-12-09, QEMU x86_64, 2 CPUs | `tracelogger -w -s 6` while `healthy_loop -n 2000` ran (SCHED_FIFO 20, period 2000 µs) | Event counts and all 13,833 THRUNNING timestamps match `traceprinter` (`tools/check-export.py`); execution times agree with the program's own `ClockCycles()` measurement (mean 427.1 vs 436.6 µs, max 834.8 vs 854.9 µs) |

| `c003-healthy-loop-release-marks.jsonl.gz` | C-003, 2026-12-10, same target | `kevlens-capture -k -s 7 ./healthy_loop -n 3000`, now logging `kevlens_release()` after every wake-up | Event counts and all 19,351 THRUNNING timestamps match `traceprinter`, which also decodes the release payloads (event 964, `d0:0x00400000 d1:0x000752bb` = id 1, seq 0, 479,931 ns late); mean execution 314.7 µs vs the program's own 315.2 µs |

SHA-256 of the uncompressed export of C-003:
`beb05c1f3cd0964d1421a58e2e868c4647ef92d5f686b740bb0515baab6d7313`
(raw `.kev`: `78113751…7d98`, not committed).

SHA-256 of the uncompressed export of C-002:
`362a16c3d5a0aaac0d7c9f117b65d70e597e13a80819e9e09fe8255b6817c191`.
The raw `.kev` (sha256 `bf731c92…9652`) is not committed.

These files contain kernel trace data (process names, thread states,
timestamps) from our own test image. They contain no QNX binaries, headers
or licence material (decision D-004).
