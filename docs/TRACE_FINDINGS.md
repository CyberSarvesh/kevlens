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
