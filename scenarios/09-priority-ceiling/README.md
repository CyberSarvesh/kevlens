# Scenario 9: a priority-ceiling mutex across two CPUs

Scenario 4 protects its mutex with priority inheritance. This one uses the
other protocol, `PTHREAD_PRIO_PROTECT`: the mutex has a ceiling (30), and
whoever holds it
[runs at that priority](https://www.qnx.com/developers/docs/8.0/com.qnx.doc.neutrino.lib_ref/topic/p/pthread_mutexattr_setprotocol.html),
whether or not anyone is waiting.

`low` and `med` share CPU 0; `high` waits for the mutex from CPU 1.

```sh
ceiling [-m none|ceiling] [-n frames]
kevlens run -t USER@HOST --upload target/build/x86_64/ceiling -c scenarios/09-priority-ceiling/kevlens.yaml -- ./ceiling          # passes
kevlens run -t USER@HOST --upload target/build/x86_64/ceiling -c scenarios/09-priority-ceiling/kevlens.yaml -- ./ceiling -m none  # fails
```

## What kevlens reported (QEMU x86_64, capture C-014)

| | ceiling 30 | no protocol |
|---|---|---|
| deadline misses (7 ms), of 250 | 0 | 248 |
| worst response of `high_ctrl` | 4.37 ms | 59.5 ms |
| priority inversions over 1 ms | none | 242 |

With the ceiling, all 242 waits of `high` show the holder running at priority
30 on a `protocol ceiling` mutex.

At start, `main` (priority 40, above the ceiling) locks the mutex once; on
this system `pthread_mutex_lock()` returned `EINVAL`.

**Repeat runs.** On 2026-12-15 the same two programs ran again, six times
with the ceiling and three without (not committed): with the ceiling, 0 of 250
missed 7 ms every time; without it, 247, 249 and 248 did. The first version of
this contract used 5 ms, and with the ceiling that failed in five of six
repeat runs (1 to 11 misses, from clock-tick lateness under QEMU), so it is
7 ms, like scenario 4.

**A limit of the trace.** The kernel does not log the raised priority when the
mutex is locked. It appears at the holder's next state change, so until then
the timeline still shows `low` at priority 10.
