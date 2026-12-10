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
| Capture runner | `target/capture/kevlens-capture` | `tracelogger -w -s N -f FILE` run in the background while the command runs | C-003 (`-k` keeps the .kev for cross-checking) |
| Release marks | `kevlens.h` `kevlens_release()`; exporter kind `kl_r` | `clock_gettime(CLOCK_MONOTONIC)`, `trace_logi()` | traceprinter decodes event 964 payloads in C-003 |
| Remote runs | `host/kevlens/remote.py` (`kevlens run`) | OpenSSH to the target's `sshd` (image built with `mkqnximage --ssh-ident`) | 4 s capture to verdict in ~10 s on QEMU |
| Kernel clock threads | explanations in `host/kevlens/explain.py` | `procnto-smp-instr` threads `clock_cpu_N` (prio 254), `ipi_cpu_N` (255), `idle_cpu_N` (0) seen in THRUNNING events | C-002, C-003 |

