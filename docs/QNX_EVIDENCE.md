# QNX evidence (running list)

Every file, function, API and output that ties kevlens to QNX 8.0. This list
becomes the "How kevlens uses QNX" section of the README. Add an entry when
the code exists and has run; never before.

| Area | File / function | QNX API or tool | Proof (real output) |
|---|---|---|---|
| Target boot | `tools/qemu-run.sh` | `mkqnximage` image, `procnto-smp-instr` | Boots QNX 8.0.0 / kernel 2.8.0 under QEMU+KVM (C-001) |
| Capture | manual, see `docs/SETUP_QNX.md` §5 | `tracelogger -w -s` | `first.kev` header and events in `docs/TRACE_FINDINGS.md` |
| Instrumentation | `target/include/kevlens.h`: `kevlens_name/begin/end/mark` | `trace_logi()`, `trace_nlogf()`, `_NTO_TRACE_USER` class | `USREVENT :EVENT:960 STR:"1 ctrl_loop"` in traceprinter output of C-002 |
| Exporter | `target/export/kevlens-export.c`: `main()`, `cb_thread()`, `cb_comm()`, `cb_user()`, `full_time()` | `traceparser_init/cs/cs_range/get_info`, `libtraceparser.a`, `_NTO_TRACE_GETCPU/GETEVENT` | C-002: 64,376 events, matches traceprinter (`tools/check-export.py`) |
| Name tables | `target/export/gen-names.sh` | `<sys/states.h>`, `<sys/kercalls.h>` from `$QNX_TARGET` at build time | `build/<arch>/kl_names.h` |
| Build | `target/Makefile` | `qcc -Vgcc_ntox86_64` / `-Vgcc_ntoaarch64le`, SDP 8.0 GCC 12.2.0 | builds with `-Wall -Wextra -Werror` |
| Scenario 1 | `scenarios/01-healthy-loop/healthy_loop.c` | `pthread_setschedparam(SCHED_FIFO)`, `clock_nanosleep(TIMER_ABSTIME)`, `ClockCycles()`, `SYSPAGE_ENTRY(qtime)` | C-002 |
| Capture runner | `target/capture/kevlens-capture` | `tracelogger -w -s N -f FILE` run in the background while the command runs; raw trace in `/dev/shmem` | C-003 (`-k` keeps the .kev for cross-checking); C-005: `devb-eide` time 187.6 → 50.6 ms with the trace in RAM; C-011: with `-k 128 -b 512` 0 of 36 captures dropped events, with the defaults 11 of 36, via `kevlens run` |
| Release marks | `kevlens.h` `kevlens_release()`; exporter kind `kl_r` | `clock_gettime(CLOCK_MONOTONIC)`, `trace_logi()` | traceprinter decodes event 964 payloads in C-003 |
| Remote runs | `host/kevlens/remote.py` (`kevlens run`) | OpenSSH to the target's `sshd` (image built with `mkqnximage --ssh-ident`) | 4 s capture to verdict in ~10 s on QEMU |
| Kernel clock threads | explanations in `host/kevlens/explain.py` | `procnto-smp-instr` threads `clock_cpu_N` (prio 254), `ipi_cpu_N` (255), `idle_cpu_N` (0) seen in THRUNNING events | C-002, C-003 |
| Thread pinning | `scenarios/common/periodic.h` `pin_to_cpu()` | `ThreadCtl(_NTO_TCTL_RUNMASK)` | every scenario thread runs on CPU 0 in C-004–C-006 (`c` field of its THRUNNING events) |
| Scenario 2 | `scenarios/02-overload/overload.c` | `SCHED_FIFO`, `clock_nanosleep(TIMER_ABSTIME)` | C-005, golden `c005-overload` |
| Scenario 3 | `scenarios/03-preemption/preemption.c` | two `SCHED_FIFO` priorities on one CPU | C-005, golden `c005-preemption` |
| Scenario 4 | `scenarios/04-priority-inversion/prio_inversion.c` | `pthread_mutexattr_setprotocol(PTHREAD_PRIO_NONE / PTHREAD_PRIO_INHERIT)`, `pthread_setname_np()` | C-004, goldens `c004-*` |
| Mutex waits | `host/kevlens/blocking.py` `find_waits()`, `_OwnerIndex`, `_protocol()` | `SYNC_MUTEX_LOCK` kernel-call arguments (`sync_t`), `_NTO_SYNC_PRIONONE/PRIOCEILING/WAITING` from `<sys/target_nto.h>` | C-004: protocol flags 0x90000000 / 0x80000000; owner resolved for every mutex wait |
| Priority inheritance | `blocking.assess()` (`boosted_to`) | kernel boost visible as THREADY at the waiter's priority | C-004 inherit: "ran 3308 µs at inherited priority 30" |
| Scenario 5 | `scenarios/05-message-chain/msg_chain.c` | `ChannelCreate(_NTO_CHF_FIXED_PRIORITY)`, `ConnectAttach(_NTO_SIDE_CHANNEL)`, `MsgSend/MsgReceive/MsgReply` | C-006, goldens `c006-*` |
| Message waits and chains | `blocking.find_waits()`, `_pieces()` | `COMM SND_MESSAGE` / `REC_MESSAGE` (rcvid, pid), THSEND / THREPLY states | C-006: client → gateway → worker chain, 7 THSEND waits resolved |
| Clock tick | `host/kevlens/ticks.py` | timers expire from the clock interrupt; `qtime nsec_inc` 0xf4240 (`pidin syspage=qtime`); `clock_cpu_N` runs | C-007: start latency of one build 584 vs 985 µs, after the tick 74.0 vs 72.7 µs |
| Scenario 6 | `scenarios/06-stress/stress.c` | `_syspage_ptr->num_cpu`, `/dev/shmem` file I/O, channels | C-008: prio 40 passes, `-P 8` fails naming the prio 9 hogs |
| Regression runs | `scenarios/07-regression/regress.sh`, `host/kevlens/diff.py` | `kevlens run` over SSH to the target | C-007 goldens; CI step "scenario verdicts" |
| Exporter on small targets | `kevlens-export.c` write checks, temporary file next to the output | `/tmp` → `/data/var/tmp` on the QEMU image | full `/data`: exit 1, no partial file (tested by filling `/data`) |
| Instrumentation overhead | `target/bench/overhead.c`, `tools/overhead.sh` | `ClockCycles()`, `SYSPAGE_ENTRY(qtime)`, `trace_logi()` with and without `tracelogger` | C-009: all 90,500 events recorded, 0 dropped |
| High-resolution timer | `scenarios/08-timer-resolution/hr_loop.c` | `timer_settime(TIMER_TOLERANCE)`, `SIGEV_PULSE`, `ChannelCreate()`, `MsgReceivePulse()`, ability `PROCMGR_AID_HIGH_RESOLUTION_TIMER` ([docs](https://www.qnx.com/developers/docs/8.0/com.qnx.doc.neutrino.prog/topic/timing_tolerance.html)) | C-010: start latency p50 788-1018 µs with the tick timer, 186-215 µs with the tolerance |
| Uninstrumented threads | `host/kevlens/threads.py`, `threads:` contracts | the instrumented kernel's thread states (NANOSLEEP, RECEIVE, READY, RUNNING) and thread names (`pthread_setname_np`) | C-013: jobs match the instrumented executions within 15-47 µs at the median |
| Scenario 9 | `scenarios/09-priority-ceiling/ceiling.c` | `pthread_mutexattr_setprotocol(PTHREAD_PRIO_PROTECT)`, `pthread_mutexattr_setprioceiling()`, `ThreadCtl(_NTO_TCTL_RUNMASK)` on two CPUs | C-014, goldens `c014-*`: passes with the ceiling, fails without |
