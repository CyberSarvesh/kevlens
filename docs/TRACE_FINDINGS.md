# What a real QNX 8.0 trace contains

Observations from real captures, used to design the exporter and analyses.
Every statement here comes from a capture listed below; anything not yet seen
in a capture is marked **NOT YET OBSERVED** and must not be assumed.

## Capture C-001 · idle system, 3 s
- **Date:** 2026-12-09
- **Target:** QEMU x86_64 + KVM, 2 vCPUs, 1 GiB, image from `mkqnximage --type=qemu`
  (QNX 8.0.0, kernel 2.8.0, `procnto-smp-instr`), AMD host CPU at 3.14 GHz (as reported by `pidin info`)
- **Command:** `tracelogger -w -s 3 -f /data/first.kev` (as root), with `ls -R /proc`
  and `pidin` run during the capture to generate message traffic
- **Decoded with:** host `traceprinter` 1.02 (TRACEPARSER LIBRARY 1.02) from SDP 8.0
- **Size:** 2,048,819 bytes; ~141k lines of `traceprinter` output

### File header (from `traceprinter`)
- `TRACE_VER_MAJOR 2`, `TRACE_VER_MINOR 01`, `TRACE_ENCODING: 16 byte events`, little-endian.
- `TRACE_CYCLES_PER_SEC: 3144767092`: timestamps are CPU cycle counts, so the raw
  resolution is about 0.32 ns on this host. (Accuracy under virtualisation is a separate
  question; see open question Q5.)
- `TRACE_CPU_NUM`, `TRACE_SYSNAME`, `TRACE_NODENAME`, `TRACE_SYS_RELEASE`,
  `TRACE_KERNEL_VERSION` and `TRACE_TRACELOGGER_ARGS` are all present, so
  run-condition metadata for the evidence report can come straight from the file.

### Event classes seen
`CONTROL`, `KER_CALL`, `KER_EXIT`, `INTERRUPT`, `PROCESS`, `THREAD`, `COMM`, `SYSTEM`.

### Thread state events carry priority and policy
Every `THREAD` state event looks like
`THRUNNING pid:143370 tid:6 priority:10 policy:2`, with the *current* priority
at the moment of the transition. States seen in C-001:
`THRUNNING`, `THREADY`, `THRECEIVE`, `THREPLY`, `THINTR`, `THMUTEX`, `THSEM`,
`THCONDVAR`, `THJOIN`, `THNANOSLEEP`, `THSIGWAITINFO`, `THSIGSUSPEND`,
`THSEND_NOTIFY`, `THMUON_MUTEX`, `THDEAD`, plus `THCREATE`/`THDESTROY`.

- **`THSEND` was NOT YET OBSERVED.** In C-001 the receiving servers were always
  already receive-blocked, so clients went straight from running to `THREPLY`.
  Scenario 5 must produce send-blocked clients to confirm the event.
- **Dedicated priority-change events: NOT YET OBSERVED.** Inheritance boosts are
  expected to show up as the same `pid/tid` appearing with a higher `priority:`
  than its own, but that has not been seen yet. Scenario 4 is the test for it.

### Message passing links processes
- `COMM SND_MESSAGE rcvid:0x2 pid:143370`: client sends; `pid` is the server.
- `COMM REC_MESSAGE rcvid:0x2 pid:143370`: server receives the same `rcvid`.
- `COMM REPLY_MESSAGE tid:1 pid:679958`: reply goes back to that client thread.
- `KER_CALL MSG_SENDV`, `MSG_RECEIVEV`, `MSG_REPLYV` give the kernel-call side
  (connection ids, sizes).

The `rcvid` plus the `THREPLY` state on the client is enough to follow a client
into a server, which is the basis of cross-process blocking chains.

### Synchronisation objects
- `KER_CALL SYNC_MUTEX_LOCK` / `SYNC_MUTEX_UNLOCK` carry `sync_p` (the mutex
  address), `count` and `owner`. The owner value is an encoded word (for example
  `-2146631665`); its encoding has to be decoded from `sys/neutrino.h` before use.
- `KER_CALL SYNC_SEM_WAIT` / `SYNC_SEM_POST` appear; as expected for a counting
  semaphore, there is **no owner** field.
- `KER_CALL SYNC_CONDVAR_WAIT` / `SYNC_CONDVAR_SIGNAL` appear.
- Uncontended mutex operations do not enter the kernel, so only contended ones
  will appear. That is fine for blocking analysis, but it means we can't count
  every lock.

### Process and thread names
`PROCESS PROCCREATE_NAME` (ppid, pid, name) and `PROCTHREAD_NAME` (pid, tid,
name) are emitted at trace start for existing processes, so names resolve
without a separate `pidin` snapshot.

## Capture C-002 · scenario 1 (healthy loop), 6 s
- **Date:** 2026-12-09, same target as C-001
- **Command:** `tracelogger -w -s 6 -f /data/kevlens/s1.kev`, then
  `healthy_loop -n 2000` (SCHED_FIFO 20, period 2000 µs, ~300 µs of work)
- **Exported on target:** `kevlens-export -o s1.jsonl s1.kev`: 64,376 events in
  0.49 s, 0 dropped, 0 timestamps rebuilt (the parser's 64-bit clock was
  always consistent with the low 32 bits)

### Exporter vs traceprinter
`tools/check-export.py` passed: every thread state, COMM, kernel call, process
and user event count matches `traceprinter` exactly, and all 13,833 `THRUNNING`
timestamps are identical.

### Trace-derived timing vs the program's own measurement
| | kevlens spans (trace) | `ClockCycles()` in the program |
|---|---|---|
| mean execution | 427.1 µs | 436.6 µs |
| max execution | 834.8 µs | 854.9 µs |

The program's own window also contains the two `trace_logi()` calls, so it
should read slightly longer, and it does (about 10 µs). This suggests each
`trace_logi()` costs on the order of 5 µs on QEMU/KVM. **That is too large to
ignore**, and must be measured directly before we publish overhead numbers.

### Observations that shape the analyser
- `THCREATE` events carry only pid/tid (no priority/policy), even in wide mode.
- Work calibrated for 300 µs took ~430 µs on average while tracing under QEMU,
  and up to 835 µs. Virtualisation and tracing both cost time; contracts for
  QEMU runs need realistic budgets.
- Start-to-start period of the loop ranged 460–3563 µs (mean 1999.9 µs) even
  though the loop uses absolute-time `clock_nanosleep()`: one late wake-up is
  followed by an early-looking next period. Jitter must therefore be measured
  against the *intended release time*, not only start-to-start, or a single
  late wake-up is counted twice.

## Captures C-003 and the release-time question (2026-12-10)

### Release grids are a guess, and two runs guessed differently
Without knowing when each execution was meant to start, kevlens inferred
releases from a fixed 2000 µs grid anchored at the least-delayed executions.
Two QEMU runs of the same program broke that in different ways:

- **C-002**: 2 of 2000 executions started ~1.1 ms ahead of the grid the
  other 1998 follow. Anchoring at the minimum would shift every latency by
  ~1 ms; anchoring at the 1st percentile does not.
- **An uncommitted run of 1,480 executions**: about 1.5 % of executions sat
  ~1.1 ms ahead of the main group, and from execution ~1300 the whole grid
  moved ~0.95 ms earlier against the cycle counter and stayed there. The
  1st-percentile anchor landed on the moved grid and 1,267 executions
  looked like misses. The period, fitted over the whole run, was 1999.989 µs
  (6 ppm from nominal), so this was a step, not drift.

From begin/end marks alone it is impossible to tell whether the outliers
woke early or the main group woke late.

### Ground truth: kevlens_release()
`kevlens_release()` logs, at wake-up, how late the thread is on
CLOCK_MONOTONIC. `clock_gettime(CLOCK_MONOTONIC)` has nanosecond resolution
here (952 distinct values of `late_ns mod 1000` in 2,981 samples).

| Run | Executions | Woke early | Start latency min / p50 / p99 / max |
|---|---|---|---|
| first run with marks | 2,981 | 0 | 40 / 205 / 436 / 1,664 µs (at the mark) |
| C-003 (golden) | 2,977 | 0 | 281 / 427 / 879 / 1,424 µs |

The program **never** woke before its release. Wake-up latency on QEMU/KVM
varies widely between runs (median 205 µs in one, 427 µs in the next).

On the first run with marks, analysing the same trace with the marks hidden
(grid mode) understated start latency by 124 µs at the median and found 17
of the 19 real misses: a grid measures jitter relative to the least-delayed
wake-up, not latency.

### Where the time goes in a miss
Explanations from C-002 and C-003 show the same pattern on QEMU: the thread
stays in NANOSLEEP well past its release, then sits READY on its CPU while
the kernel's per-CPU clock thread (`procnto-smp-instr` `clock_cpu_N`,
priority 254) runs, **even though the other CPU is idle** for that time.
In C-003, 92 of 94 misses are dominated by the late wake-up.

### Cross-checks of C-003
- `tools/check-export.py`: all counts match `traceprinter`, all 19,351
  THRUNNING timestamps identical. traceprinter decodes the release event
  independently: event 964, `d0:0x00400000 d1:0x000752bb` = id 1, seq 0,
  479,931 ns late.
- Mean execution time 314.7 µs from the trace vs 315.2 µs measured by the
  program with `ClockCycles()`.

