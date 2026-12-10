# kevlens event schema `kevlens.events/1`

`kevlens-export` (runs on QNX, built on libtraceparser) turns a `.kev` file
into JSON Lines in this schema. The host analyser reads only this format.

The exporter is deliberately *faithful*: it renders what the kernel recorded
and does not interpret it. Deciding what an event means (who was blocked on
whom, which thread was running) is the analyser's job, where it can be tested
on recorded traces.

Any change to field names or meanings bumps the schema version.

## Line 1: header

```json
{"k":"header","schema":"kevlens.events/1","exporter":"kevlens-export 0.1.0",
 "user_event_base":960,"input":"s1.kev","date":"Wed Dec  9 06:56:17 2026",
 "boot_date":"...","ver_major":"2","ver_minor":"01","encoding":"16 byte events",
 "cycles_per_sec":"3144767092","cpus":"2","sysname":"QNX","nodename":"...",
 "release":"8.0.0","version":"...","machine":"x86pc","kernel":"2.8.0",
 "logged_file":"/data/kevlens/s1.kev"}
```

Header values other than `schema`, `exporter`, `user_event_base` and `input`
are the trace file's own header keywords, copied as strings exactly as
libtraceparser returns them (`traceparser_get_info()`).

## Event lines

Every event has:

| Field | Meaning |
|---|---|
| `t` | Timestamp in CPU clock cycles, full 64 bits. Divide by `cycles_per_sec` for seconds. |
| `c` | CPU the event was logged on. |
| `k` | Event kind, below. |

Events appear in file order, which the SAT guide warns is *not* strictly
chronological. Consumers must sort by `t` (stable sort).

### Timestamps
libtraceparser gives callbacks the low 32 bits of the clock. The exporter uses
the parser's running 64-bit clock (`_TRACEPARSER_INFO_CLK`) after checking that
its low bits equal the event's timestamp. If they ever disagree, it rebuilds
the time from the most recent `CONTROL TIME` event as the SAT guide describes,
and reports how many timestamps it had to rebuild.

### Kinds

| `k` | Source (`<sys/trace.h>`) | Fields |
|---|---|---|
| `th` | `_NTO_TRACE_THREAD`, any state | `p` pid, `tid`, `st` state name (from `<sys/states.h>`, e.g. `RUNNING`, `READY`, `MUTEX`, `SEM`, `SEND`, `REPLY`, `RECEIVE`, `CREATE`), and in wide mode `pr` priority, `po` policy |
| `pc` | `_NTO_TRACE_PROCCREATE[_NAME]` | `pp` parent pid, `p` pid, `n` name (when present) |
| `pd` | `_NTO_TRACE_PROCDESTROY` | `pp`, `p` |
| `tn` | `_NTO_TRACE_PROCTHREAD_NAME` | `p`, `tid`, `n` thread name |
| `sm` | `_NTO_TRACE_COMM_SMSG` | `rcvid`, `p` (pid of the server) |
| `rm` | `_NTO_TRACE_COMM_RMSG` | `rcvid`, `p` (pid of the client) |
| `rp` | `_NTO_TRACE_COMM_REPLY` | `tid`, `p` (the client thread being replied to) |
| `me` | `_NTO_TRACE_COMM_ERROR` | `tid`, `p` (the client unblocked with an error) |
| `cm` | other `_NTO_TRACE_COMM` events (pulses, signals) | `e` event number, `w` raw words |
| `ke` / `kx` | `_NTO_TRACE_KERCALLENTER` / `KERCALLEXIT` | `n` kernel call number, `name` (from `<sys/kercalls.h>`, e.g. `SYNC_MUTEX_LOCK`), `b64` present for 64-bit variants, `w` raw argument words as listed in the SAT guide's *Current Trace Events and Data* |
| `sys` | `_NTO_TRACE_SYSTEM` | `e` event number, `w` raw words |
| `drop` | `_NTO_TRACE_CONTROLDROPPED` | `n` events the kernel dropped. Any `drop` means the trace is incomplete; the analyser must say so. |
| `u` | `_NTO_TRACE_USER`, not kevlens | `e` event number, `w` raw words |
| `kl_name` | kevlens.h `kevlens_name()` | `id`, `name` |
| `kl_b` | kevlens.h `kevlens_begin()` | `id`, `seq` |
| `kl_e` | kevlens.h `kevlens_end()` | `id`, `seq` |
| `kl_m` | kevlens.h `kevlens_mark()` | `id`, `v` |
| `kl_r` | kevlens.h `kevlens_release()` | `id`, `seq22` (sequence number modulo 2^22), `late_ns`: how late the thread was at the mark, on CLOCK_MONOTONIC, signed. The release time is `t - late_ns * cycles_per_sec / 1e9`. |

kevlens user events use event numbers `user_event_base` .. `user_event_base+4`
(default `0x3c0` = 960) within the user class.

Not exported in version 1: `_NTO_TRACE_INT` (interrupt entry/exit) and the
control class's buffer bookkeeping events. Thread `INTR` states are exported.

## Validation

`tools/check-export.py run.jsonl run.txt` compares an export with the output
of the SDP's own `traceprinter` on the same `.kev`: per-kind event counts must
match exactly and every `THRUNNING` timestamp must be identical.
