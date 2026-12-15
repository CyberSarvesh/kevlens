# Codelab: find and fix a priority inversion on QNX 8.0

**Time:** about 25 minutes. **Level:** you can read C and use a shell.

This lesson is also available as a step-by-step web page: https://sarveshmohite.me/codelab/

You will take a real-time program that sometimes misses its deadline, find out
from the QNX kernel trace exactly why it is late, fix it with one line, and
prove with a repeatable check that the fix works.

By the end you will know how to:

1. Capture an instrumented-kernel trace on QNX 8.0 with `tracelogger`.
2. Tell a priority inversion from other kinds of lateness.
3. Fix it with a `PTHREAD_PRIO_INHERIT` mutex.
4. Turn "it feels faster" into a pass/fail check that CI can run.

Everything below was run on QNX SDP 8.0 (Build 141) under QEMU x86_64 with two
CPUs. Every number quoted is copied from a real run; where two runs differ, the
text says so.

**Two ways to follow along**

- **Part A needs no QNX.** It uses real captures that ship in this repository.
- **Part B runs live on QNX 8.0** in QEMU, following [SETUP_QNX.md](SETUP_QNX.md).

You can do Part A alone and still finish the lesson.

## The idea in one minute

Three threads share CPU 0 and one mutex (scenario 4,
[`prio_inversion.c`](../scenarios/04-priority-inversion/prio_inversion.c)):

| Thread | Priority | Does |
|---|---|---|
| `low`  (section `low_logger`) | 10 | locks the mutex, about 3 ms of work, unlocks |
| `high` (section `high_ctrl`)  | 30 | needs the mutex for about 0.2 ms; must finish within 7 ms of its release |
| `med`  (section `med_hog`)    | 20 | about 5 ms of work; never touches the mutex |

If `low` holds the mutex when `high` asks for it, `high` must wait. That is
normal. The trouble is `med`: it has a higher priority than `low`, so it
preempts `low`, and `low` cannot finish and unlock. `high` is now waiting for
`med`, which has a lower priority than `high`. That is a **priority inversion**.
QNX lets you choose the mutex protocol: with `PTHREAD_PRIO_INHERIT` the kernel
raises `low` to `high`'s priority while `high` waits, so `med` cannot preempt
it.

The program takes `-m none` (no protocol, the bug) or `-m inherit` (the fix).

## Part A: read the evidence (no QNX needed)

### A1. Install

```sh
git clone https://github.com/CyberSarvesh/kevlens && cd kevlens
pip install .
```

### A2. Check the buggy run

`tests/golden/c004-prio-inversion-none.jsonl.gz` is a real trace of
`prio_inversion -m none -n 250` on QNX 8.0. The contract
([`kevlens.yaml`](../scenarios/04-priority-inversion/kevlens.yaml)) says
`high_ctrl` must finish within 7000 µs and no priority inversion may last
longer than 1000 µs.

```sh
kevlens check tests/golden/c004-prio-inversion-none.jsonl.gz \
    -c scenarios/04-priority-inversion/kevlens.yaml
echo "exit $?"
```

The check fails and exits 1. The lines that matter (trimmed):

```
FAIL  high_ctrl  prio 30, needs the mutex shared with low_logger
      250 executions on prio_inversion[2555927] high
    ✗ deadline 7000 µs: 19.03 ms (limit 7000.0 µs)  216 miss(es), 0 allowed
      why:
        216 miss(es): 216 by priority inversion.
        #194 (19027 µs): ... blocked 18233 µs in MUTEX; ran 254 µs. Main cause:
        priority inversion. It waited 18233 µs for mutex 0x13c56c2050
        (protocol none) held by prio_inversion[2555927] low (prio 10); it ran
        1748 µs, was ready but preempted 16486 µs. PRIORITY INVERSION:
        prio_inversion[2555927] med (prio 20) ran 11512 µs, devb-eide[65544]
        eide_driver_thread (prio 21) ran 3794 µs while a prio 30 thread waited.
```

Read that sentence slowly. It is the whole story, and every part of it comes
from the kernel's own events:

- `blocked 18233 µs in MUTEX`: `high` was blocked, not computing.
- `held by ... low (prio 10)`: who owned the mutex.
- `ready but preempted 16486 µs`: the owner wanted to run but could not.
- `med (prio 20) ran 11512 µs`: who ran instead. The QNX disk driver thread
  (prio 21) also got in, for 3794 µs.

216 of 250 executions missed, and **all 216 are attributed to priority
inversion**, so you know where to look.

### A3. Check the fixed run

```sh
kevlens check tests/golden/c004-prio-inversion-inherit.jsonl.gz \
    -c scenarios/04-priority-inversion/kevlens.yaml
echo "exit $?"
```

```
PASS  no priority inversion over 1000 µs: worst 0.0 µs
PASS  high_ctrl  prio 30, needs the mutex shared with low_logger
    ✓ deadline 7000 µs: 5872.3 µs (limit 7000.0 µs)  0 miss(es), 0 allowed
PASSED  1 section(s) met their timing contracts
```

Same program, one different mutex protocol: 0 misses of 250, exit 0.

### A4. See it

```sh
kevlens ui
```

Open the capture C-004 with no inheritance, pick the worst execution (#194) and
look at the timing diagram: `high` is blocked on the mutex, `low` is ready but
not running, and `med` is drawn running in its place. Then open the inherit
capture and find the label where `low` runs at the boosted priority 30.

## Part B: do it live on QNX 8.0

### B1. Build and boot

Follow [SETUP_QNX.md](SETUP_QNX.md) once to get SDP 8.0 and a QEMU image. Then,
from the repository root:

```sh
source ~/qnx800/qnxsdp-env.sh
make -C target                   # qcc builds every scenario, including prio_inversion
tools/qemu-run.sh -d             # boots the instrumented kernel in QEMU, about 25 s
```

The image runs `procnto-smp-instr`, the instrumented QNX kernel. A normal
kernel does not log thread-state changes; this one does, and that is what makes
the rest possible.

### B2. Run the bug

`kevlens run` copies the program to the target, starts `tracelogger` there,
runs your command, fetches the trace and checks it:

```sh
KH=$HOME/qnx-images/x86_64/local/ssh-ident
KEY=$HOME/.ssh/qnx_vm_ed25519
T="-t root@127.0.0.1 -p 2222 -i $KEY --known-hosts $KH"
C=scenarios/04-priority-inversion/kevlens.yaml

kevlens run $T --upload target/build/x86_64/prio_inversion -s 6 -c $C \
    --out captures/codelab -- ./prio_inversion -m none -n 250
echo "exit $?"
```

You should see the same story as Part A, with your own numbers. Four live runs
of `-m none` on the machine used to write this missed **171, 111, 109 and 164**
of 250 deadlines, every one attributed to priority inversion. The exact count
changes between runs, because the timing of the three threads is not identical
each time; the diagnosis does not change.

### B3. Apply the fix

Look at how the program picks the protocol
([`prio_inversion.c`](../scenarios/04-priority-inversion/prio_inversion.c)):

```c
pthread_mutexattr_t ma;
pthread_mutexattr_init(&ma);
int rc = pthread_mutexattr_setprotocol(&ma, protocol);
...
pthread_mutex_init(&lock, &ma);
```

`protocol` is `PTHREAD_PRIO_NONE` for `-m none` and `PTHREAD_PRIO_INHERIT` for
`-m inherit`. Switching the protocol is the entire fix. In your own code it is
the same one line: pass `PTHREAD_PRIO_INHERIT` to `pthread_mutexattr_setprotocol`
before you create the mutex.

```sh
kevlens run $T --upload target/build/x86_64/prio_inversion -s 6 -c $C \
    --out captures/codelab -- ./prio_inversion -m inherit -n 250
echo "exit $?"
```

The inversion check passes:

```
PASS  no priority inversion over 1000 µs: worst 0.0 µs
```

### B4. Read the result honestly

Here is something worth learning from. On the QEMU machine used to write this,
the strict contract (`allowed_misses: 0`) did **not** always exit 0 with
`-m inherit`. Seven live runs missed **1, 1, 4, 1, 1, 1 and 4** of 250
deadlines; the checked-in capture C-004 (Part A) missed 0. Compare that
to 109 to 171 misses without inheritance.

The report says what those few are. They are not priority inversion (the
inversion check read 0.0 µs in every run). A typical line is:

```
1 miss(es): 1 by blocked in state MUTEX.
```

`high` still has to wait for `low` to finish its roughly 3 ms critical section
and unlock, and under QEMU, whose timing depends on the host, that wait is
occasionally longer than the margin. Priority inheritance bounds the wait to the
holder's critical section. It does not make the wait zero.

This is a real engineering decision, and the check lets you make it explicitly.
If your system can tolerate a small number of late frames, say so in the
contract. Copy the scenario contract and add one line:

```yaml
version: 1
priority_inversion: {max_us: 1000}
sections:
  high_ctrl:
    description: prio 30, needs the mutex shared with low_logger
    deadline_us: 7000
    allowed_misses: 5
    min_executions: 100
```

```sh
kevlens check captures/codelab/<one of your inherit captures>.jsonl -c tolerant.yaml
```

Run on each capture above, this contract **passes all six** repeat `-m inherit`
runs (1 to 4 misses, 5 allowed) and **still fails all three** repeat `-m none`
runs (109, 111 and 164 misses). One caution: the limit of 5 was chosen after
looking at these runs, so it shows the contract can separate the two cases, not
that 5 is right for your system. Choose the budget from your requirements first.

### B5. Stop the VM

```sh
kill "$(cat ~/qnx-images/x86_64/output/qemu.pid)"
```

## What just happened under the hood

- The instrumented kernel `procnto-smp-instr` logged every thread state change,
  mutex wait and clock tick as a trace event.
- `tracelogger` on the target wrote those events to a `.kev` file.
- `libtraceparser` read the file on the host. kevlens's exporter turns it into
  JSON lines, and its output was checked event for event against QNX's own
  `traceprinter`.
- `kevlens.h` (included by `prio_inversion.c`) writes a begin and end mark into
  the same trace around each `high` execution, so the checker knows where each
  execution starts and ends. Contracts can also name a thread in a program that
  never included the header, with less detail.
- The checker pairs marks with the kernel's events, adds up where the time went
  for each late execution, and names the cause.

## Check your understanding

1. In the buggy trace, which thread prevented `low` from unlocking the mutex, and
   what was its priority relative to `high`?
2. Why does `PTHREAD_PRIO_INHERIT` not make the wait zero?
3. In B4, why is "1 miss, not priority inversion" a different finding from "216
   misses, all priority inversion"?

## Go further

- **Scenario 9** ([README](../scenarios/09-priority-ceiling/README.md)) does the
  same job with a priority-ceiling mutex (`PTHREAD_PRIO_PROTECT`) across two
  CPUs, where inheritance is not the right tool. Real captures there show 0 of
  250 misses with a ceiling and 248 without.
- Put the check in CI: `kevlens check` exits 0 on pass and 1 on a failed
  contract, and the repository includes a GitHub Action.
- Write a contract for your own thread. `kevlens init` writes a starter file.

## Limits

All captures in this lesson are from QEMU x86_64. Timing there depends on the
host machine. The target code cross-compiles for `aarch64le` but has not been
run on ARM hardware.
