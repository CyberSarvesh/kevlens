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

- **`THSEND`**: not seen in C-001, where servers were always already
  receive-blocked and clients went straight from running to `THREPLY`. First
  observed in C-006 (7 times, the gateway sending to a busy worker) and in the
  C-008 stress runs; see C-006.
- **Dedicated priority-change events: still NOT OBSERVED.** Inheritance shows
  up instead as a `THREADY` event of the owner carrying the waiter's
  priority, logged just before the waiter's `THMUTEX` (C-004).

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
  `-2146631665`), decoded in C-004.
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
Measured in C-009.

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
varies widely between runs (median 205 µs in one, 427 µs in the next); C-007
explains why: the release phase within the 1 ms clock tick.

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


## Capture C-004 · scenario 4, priority inversion (2026-12-10)
- **Program:** `prio_inversion -m none|inherit -n 250`: `low` (prio 10)
  holds a mutex for ~3 ms of each 10 ms frame, `high` (30) needs it 1 ms in,
  `med` (20) computes for 5 ms from 1.5 ms. All pinned to CPU 0.
- **Captured with** `kevlens-capture -k -s 4`; both exports pass
  `tools/check-export.py`. Goldens `c004-prio-inversion-{none,inherit}`.

### The mutex is in the kernel call, decoded
On x86_64 the `SYNC_MUTEX_LOCK` entry has four 32-bit words (b64 events),
the `sync_t` the thread passed in:

| Word | Meaning | Source |
|---|---|---|
| w0, w1 | mutex address, low then high | matches the address printed by the program |
| w2 | `__count`, with the `_NTO_SYNC_*` flags | `<sys/target_nto.h>`: `NONRECURSIVE` 0x80000000, `PRIOCEILING` 0x20000000, `PRIONONE` 0x10000000. Observed: 0x90000000 with `PTHREAD_PRIO_NONE`, 0x80000000 with `PTHREAD_PRIO_INHERIT` |
| w3 | `__owner` | top bit `_NTO_SYNC_WAITING` (0x80000000), `_NTO_SYNC_OWNER_MASK` 0x7fffffff |

The owner encoding below the mask is **not in the headers**; it is
empirical. In both runs the low 16 bits were the owner's tid and the bits
above them the low 15 bits of its pid: 0x70170002 for pid 0x217017 tid 2,
0x50170002 for pid 0x235017. kevlens matches that against the threads in
the trace and leaves the owner unknown if the match is not unique.
`SYNC_MUTEX_UNLOCK` is kernel call 81.

### Inheritance is visible in thread states
With `PTHREAD_PRIO_INHERIT`, when `high` blocks, the owner `low` gets a
`THREADY` event with priority 30, logged in `high`'s context just before
`high`'s `THMUTEX`. `low` then runs at 30 until it unlocks, and its next
state event shows 10 again. With `PTHREAD_PRIO_NONE` there is no boost:
`low` stays at 10 and `med` (20) runs while `high` waits.

| | `high_ctrl` response p50 / max | Inversions | What the trace shows |
|---|---|---|---|
| none | 8.25 / 19.03 ms | 227, worst 15.6 ms | `med` ran 11,512 µs while `high` waited 18,233 µs |
| inherit | 2.83 / 5.87 ms | 0 | the owner ran 3,308 µs at inherited priority 30 |

## Captures C-005 · scenarios 2 and 3, and tracing to disk (2026-12-10)
- `overload`: a 500 Hz loop whose every 50th period adds a 2.5 ms batch.
  101 misses, 89 by long execution. The period after a batch starts late
  because the loop is still busy.
- `preemption`: a 500 Hz loop at 30 with a prio 40 telemetry burst every
  37 ms. 124 misses, 97 by waiting for a CPU, and the explanations name
  `telemetry (prio 40)`. Both exports pass `tools/check-export.py`.

### The disk driver is part of the measurement when tracing to disk
In a first preemption run with the loop at prio 20 and the raw trace
written to `/data`, the worst executions waited up to 27 ms while
`devb-eide` `eide_driver_thread` (**prio 21**) ran 16.4 ms of it: the disk
driver writing the trace preempted the loop. `devb-eide` ran 187.6 ms over
the run; with the trace in `/dev/shmem` it ran 50.6 ms. `io-sock` also has
threads at prio 21. Two consequences: `kevlens-capture` now writes the raw
trace to `/dev/shmem`, and scenario loops run at 30, above system I/O.

## Capture C-006 · scenario 5, message-passing chain (2026-12-10)
- **Program:** `msg_chain -m inherit|fixed -n 250`: client (30) sends to a
  gateway, which sends to a worker (10) on a second channel; a prio 20 hog
  runs just after each request. Both exports pass `tools/check-export.py`.

### Server priority follows the client, unless the channel is fixed
With default channels the gateway and then the worker appear in `THRUNNING`
with **priority 30** as each receives: QNX runs a server at its client's
priority. With `_NTO_CHF_FIXED_PRIORITY` on the worker's channel, the
worker becomes `THREADY` at its own **priority 10** when the gateway sends,
the hog (20) runs first, and the client's request takes up to 46.5 ms.

### Receive ids are reused; send-blocked clients appear
- The client's `rcvid` was 1 for every request, and the worker's always
  131074. The receiving thread must be matched by time (the first `rm` of
  that rcvid at or after the send), not by rcvid alone.
- The server logs its `rm` when it actually receives. If it was not yet
  running, that is after the client entered `THREPLY`.
- `THSEND` appeared 7 times in the fixed run: the gateway sending while the
  worker had not yet called `MsgReceive()`. The server's `rm` then comes
  just after the client's `THSEND` → `THREPLY` transition.

### Blocking chains are visible end to end
While the client is in `THREPLY` on the gateway, the gateway is in
`THREPLY` on the worker, and the worker is `THREADY` while the hog and
`devb-eide` (21) run. The worst request: 45,688 µs blocked, of which the
chain's threads ran 806 µs, and the hog (19,269 µs) and `eide_driver_thread`
(22,531 µs) ran in their place.

The gateway shows priority 30 in every state event: it only ever runs on
behalf of the client, so its configured priority 15 never appears.

## Capture C-007 · timer resolution and run-to-run drift (2026-12-10)

### Timed wake-ups happen on a 1 ms clock tick
`pidin syspage=qtime` reports `nsec_inc 000f4240` (1,000,000 ns). Folding
event times modulo 1 ms shows it: in three healthy-loop runs the releases
(from `kevlens_release()`) sat at 300, 900 and 550 µs into the millisecond,
different in each run, but the wake-ups and the `clock_cpu_0` runs clustered
at 850–950 µs every time. A thread asking to wake between two ticks wakes
at the next one.

| Run (same binary) | Release phase | Start latency p50 | to clock tick | after tick |
|---|---|---|---|---|
| base | ~300 µs | 584.4 µs | 509.7 µs | 74.0 µs |
| base again | ~900 µs | 984.9 µs | 911.8 µs | 72.7 µs |

The 400 µs difference is all waiting for the tick: after the tick the two
runs differ by 1.3 µs. kevlens therefore splits start latency at the clock
thread run before each wake-up (`host/kevlens/ticks.py`), and `kevlens
diff` compares start and response times after the tick only.

### Execution of a fixed program drifts between runs on a shared host
`healthy_loop -w 300` calibrates its work at start-up: 4,095 units in one
run, 3,800 in the next, so "the same build" did different work (hence
`-u`). With fixed units, a later session on the same host measured a
median of 1,302–1,700 µs for work that took 350 µs earlier, while an
unrelated process on the Windows host used the CPU. The drift showed up
in every metric and in the miss count, which is why `kevlens diff` accepts
a control run of the base build. One capture in that session had dropped
kernel events (tracelogger starved) and was refused.

Goldens: `c007-healthy-loop-{base,base-again,w450}`; exec means 353.5,
355.4 and 599.8 µs from the trace against 353.9, 355.8 and 600.2 µs from
the program's own `ClockCycles()` measurement.

## Captures C-008 · scenario 6, stress, and analysis at scale (2026-12-10)
- **Program:** `stress` (loop at 40, or `-P 8`), with per-CPU hogs at 9,
  file I/O at 12 and message ping-pong at 15.
- **Size:** 828,293 and 833,602 events, 70 MB of JSONL each; not committed.

### Load generators can take the target down
A first version ran the hogs at prio 10, SCHED_FIFO, with no stop time.
With the loop at 8 it never ran and never stopped the load, and sshd (also
10) was starved: the target stopped answering and was restarted. Load now
stays below 10 and stops at a fixed time.

### Every kernel call is an event
An unthrottled ping-pong plus a `clock_gettime()` in each loop produced a
**262 MB** raw trace in 5 s. Throttled to bursts with 1 ms pauses: 36 MB.
The JSONL export is about twice the raw size and overflowed the 64 MB
`/data` disk (`/tmp` is a link into it), which the exporter now detects and
avoids by keeping its temporary file next to its output.

### Results
| Loop priority | p99 / max response | Misses (10 ms) | Main cause |
|---|---|---|---|
| 40 | 2.23 / 7.62 ms | 0 | (passes p99 3 ms) |
| 8 | 1757.9 / 1763.4 ms | 2,413 | waiting for a CPU, `hog_cpu1`/`hog_cpu0` (prio 9) |

At prio 40, the slowest executions (up to 6.3 ms for 300 µs of work) show
the loop `THRUNNING` alone on its CPU throughout, with no other thread,
interrupt thread or state change in between: time the host took from the
virtual CPU, which the guest cannot see.

### Analysis cost
The starved run took 6 minutes to analyse: 2,494 misses whose windows all
covered the same 1.7 s of context switches. After indexing thread segments
and detailing only the 20 worst misses, the two runs analyse in 19 and 28 s,
about 10 s of it reading 830k JSON events, and use ~780 MB of memory.

## C-009 · cost of the kevlens.h calls (2026-12-11)
- **Program:** `target/bench/overhead.c`, run by `tools/overhead.sh` on the
  QEMU x86_64 target (2 vCPUs, host not idle): 30 batches of 1,000 calls,
  then 500 single begin+end pairs, each straight after a 2 ms sleep. Built
  with `-O2`, normal priority (not FIFO). Three complete runs.
- **Recording check:** in every traced run the export held all 30,500 begin,
  30,500 end and 30,000 release events, with 0 dropped by the kernel.

Medians per call, three runs (warm = tight loop):

| | compiled out | not tracing | tracing |
|---|---|---|---|
| begin+end pair, warm | 0 ns | 7–8 ns | 525–654 ns |
| `kevlens_release`, warm | 0 ns | 20–27 ns | 326–381 ns |
| begin+end pair, cold (after a sleep) | 10 ns | 331–371 ns | 11.1–33.5 µs |

The cold figures include the two `ClockCycles()` reads (10 ns, the compiled-out
column). Tracing cold pairs had a p99 of 36–199 µs and one sample of 1.1 ms.

**What it means.** A tight-loop number would have been flattering: a periodic
loop makes its calls right after waking, where a recorded pair costs tens of
microseconds on this virtual machine. That agrees with C-002, where the
program's own timing exceeded the trace's by about 10 µs per execution. Not
yet explained: why a cold recorded call costs so much more than a warm one
(not measured on real hardware either).

## C-010 · high-resolution timer against the clock tick (2026-12-11)
- **Program:** `scenarios/08-timer-resolution/hr_loop.c`: 500 Hz, SCHED_FIFO
  20, 4,000 units of work, woken by a periodic `timer_create()` pulse. `-H`
  adds `timer_settime(TIMER_TOLERANCE)` with 1 ns before arming.
- **Runs:** tick, high-resolution, tick, high-resolution; 2,000 executions
  each, QEMU x86_64, 2 vCPUs.

| run | start latency p50 / p99 | to clock interrupt p50 | misses of 1 ms |
|---|---|---|---|
| tick 1 | 788.5 / 1213.7 µs | 676.0 µs | 1914 |
| tick 2 | 1018.4 / 1411.4 µs | 904.0 µs | 2000 |
| high-resolution 1 | 215.2 / 644.3 µs | 103.5 µs | 52 |
| high-resolution 2 | 185.8 / 525.8 µs | 87.2 µs | 17 |

- The tolerance was accepted for root without any extra call.
- High resolution did not make the loop pass: 37 and 9 of its misses are still
  late wake-ups. Not explained; not measured on real hardware.
- **Analyser gap found and fixed:** a pulse-driven loop waits in RECEIVE, not
  NANOSLEEP, and its misses were reported as "blocked in state RECEIVE".

## Captures C-011 · dropped events and tracelogger buffers (2026-12-12)
- **Program:** scenario 4 (`prio_inversion -n 250`, `-m none` default), QEMU
  x86_64, `-s 6`, trace in `/dev/shmem`.
- **Symptom:** some captures lost thousands of events, so `check` refused them
  (exit 3).
- **Buffers in question:** `use tracelogger` gives `-k` (kernel buffers per
  CPU, default 8 of ~16k) and `-b` (tracelogger buffers, default 64 of ~11k).

| How captured | tracelogger buffers | Captures with drops |
|---|---|---|
| `kevlens run` (first A/B) | defaults | 4 of 20 |
| `kevlens run`, interleaved | defaults | 7 of 16 |
| `kevlens run`, interleaved | `-k 128 -b 512` | 0 of 16 |
| `kevlens run`, new default | `-k 128 -b 512` | 0 of 20 |
| `kevlens-capture` in a loop on the target | defaults, `-k 32`, `-k 64 -b 256`, `-k 128 -b 512` | 0 of 8 each |

The last row did not reproduce the drops at all, even with the defaults, and
we have not found why captures driven over `kevlens run` are different
(uploading files first made no difference). The interleaved A/B through
`kevlens run` is what the default change rests on. `-k 128` is about 2 MB of
kernel memory per CPU; pass smaller values with `-t` on a small target.

## Captures C-012 · before and after a model's patch (2026-12-12)
- **Files:** [`docs/evidence/c012/`](evidence/c012/README.md) holds the traces,
  the reports, `gemini-4-hydrogen`'s unedited answer and the caveats.
- **Verdicts:** 10 runs of the original all exit 1, 10 runs of the patched
  build all exit 0, no dropped events (new default buffers, C-011).
- **`kevlens diff`:** `high_ctrl` BETTER (misses 188 → 0, inversions 240 → 0);
  `med_hog` WORSE, so the command exits 1. Expected: priority inheritance
  makes `med` wait.

## Captures C-013 · a thread measured without its marks (2026-12-14)
- **What:** golden captures C-004, the `high` thread checked twice: by its
  `kevlens_begin/release` marks, and by its kernel states alone
  (`threads: {prio_inversion/high: ...}`, job = wake-up to next NANOSLEEP).
- **Agreement:** where a job holds exactly one instrumented execution, it
  starts 12 µs (none) / 47 µs (inherit) before the begin mark and ends 15 /
  29 µs after the end mark at the median; the largest gap is 551 µs.
- **Differences, both expected:** without inheritance 13 jobs hold two
  executions (the loop was already late, so it never slept): 236 jobs, 190
  misses, against 250 executions and 216 misses. The last execution is not a
  job: the thread exits instead of sleeping.
- **Response time** is shorter without marks, by the time the release waits for
  the clock tick (p50 2834 µs against 1813 µs with inheritance): the kernel
  cannot know when the program meant to wake.
- **A program with no marks at all:** `prio_inversion.c` built with
  `-DKEVLENS_DISABLE` and captured with `kevlens run`
  (`c013-bare-no-kevlens-h`, no `kl_*` events) fails the thread contract:
  201 misses of 236 jobs, all by priority inversion, naming `med`.

- **Server threads (`idle: RECEIVE`), on golden C-006:** `msg_chain/gateway`
  has 250 jobs for 250 requests; `msg_chain/worker` 250 with default channels
  (median response 881 µs, against 875 µs by its marks) and 243 with the
  fixed-priority channel, where it falls behind and a queued message runs two
  requests together.

## Captures C-014 · a priority-ceiling mutex (2026-12-14)
- **What:** scenario 9, `ceiling` and `ceiling -m none`, one run each.
- **Repeats (2026-12-15, not committed):** six more runs with the ceiling and
  three without. At a 7 ms deadline: 0 misses of 250 with the ceiling every
  time, 247 to 249 without. At 5 ms the ceiling runs missed 0 to 11, so the
  contract uses 7 ms.
- **Result:** ceiling 30: 0 misses, worst response 4368 µs, 242 waits of
  `high`, every one `protocol ceiling` with the holder at 30. No protocol:
  248 misses of 250, all by priority inversion.
- **Flags:** the `SYNC_MUTEX_LOCK` entry carries `_NTO_SYNC_PRIOCEILING`
  (0x20000000) in the count word; the kernel is called for every lock of a
  ceiling mutex, contended or not.
- **The boost is not an event.** None of `low`'s 250 locks is followed by a
  state record of `low` within 10 µs; the next one, which carries priority
  30, comes 43 µs later at the earliest and 865 µs at the median. Until then kevlens shows the holder at its old
  priority. No inversion is derived from that: inversion is only counted
  while the holder is READY, and those records carry 30.
- **Above the ceiling:** `pthread_mutex_lock()` from priority 40 returned 22
  (`EINVAL`).

