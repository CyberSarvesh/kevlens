# Timing tests for QNX 8.0: from a late thread to a CI gate

A hands-on codelab in eight labs. Each lab starts from a real trace of a real
timing bug on QNX 8.0 and teaches one QNX technique to find and fix it. By the
end you can turn "it feels slow" into a pass/fail check that fails your build.

This lesson is also available as a step-by-step web page: https://sarveshmohite.me/codelab/

## Start here

Every lab follows the same pattern: **read** a failing trace and learn what the
kernel recorded, **understand** the QNX feature behind the bug, **fix** it, and
**prove** the fix with a contract that fails before and passes after (or tells
you honestly why it does not).

| Lab | Minutes | QNX feature | The bug | Real result |
|---|---|---|---|---|
| 1 | 14 | `PTHREAD_PRIO_INHERIT` | priority inversion on a mutex | 216 of 250 deadlines missed, all by inversion |
| 2 | 8 | `TIMER_TOLERANCE` high-resolution timers | thread wakes late, on the 1 ms tick | 1914 of 2000 missed, then 52 |
| 3 | 8 | reading the diagnosis | two bugs, one symptom | which is overload, which is preemption |
| 4 | 8 | message-passing priority, `_NTO_CHF_FIXED_PRIORITY` | inversion through a chain of threads | 17 of 250 missed, a 45.7 ms wait |
| 5 | 8 | `PTHREAD_PRIO_PROTECT` (priority ceiling) | inversion across two CPUs | 248 of 250 missed, then 0 |
| 6 | 8 | regression checks | a slower build that still meets its deadline | median execution +54% |
| 7 | 7 | thread contracts | a program you cannot change | 201 of 236 jobs missed |
| 8 | 6 | CI | making all of it a gate | exit codes, reports |

Lab 1 and Lab 2 are the base. Labs 3 to 7 can be done in any order. The whole
course is about 75 minutes.

**Two ways to follow along.** The *Offline* parts need no QNX: they use real
traces that ship in the repository. The *Live* parts run on QNX 8.0 under QEMU,
following [SETUP_QNX.md](SETUP_QNX.md). You can finish every lab offline.

> **Note** Everything here was run on QNX SDP 8.0 (Build 141) under QEMU x86_64
> with two CPUs. Every number quoted is copied from a real run. Timing on QEMU
> depends on the host, so live counts vary between runs; where we saw
> variation, the text says so.

### Install

```sh
git clone https://github.com/CyberSarvesh/kevlens && cd kevlens
pip install .
```

### How to read a report

The tool is `kevlens`. `kevlens check TRACE -c CONTRACT` compares a trace with
a *contract*, a short YAML file of limits, and exits 0 (pass) or 1 (a contract
failed). It exits 2 for a usage error and 3 for an unusable trace. A report for
one section has these rows:

| Row | Meaning |
|---|---|
| execution time | how long the thread ran, from its begin mark to its end mark |
| start latency | from the intended release to the first run; split into **to clock tick** (waiting for the next 1 ms tick) and **after tick** |
| response time | release to end, roughly start latency plus execution time |
| period | time between releases |
| `why:` | for every missed deadline, the main cause the kernel's own events point to, and a count by cause |

The causes you will meet are **late timer wake-up**, **long execution**,
**waiting for a CPU**, **priority inversion**, and **blocked in state X**.

## Lab 1a · Read a priority inversion

Three threads share CPU 0 and one mutex (scenario 4,
[`prio_inversion.c`](../scenarios/04-priority-inversion/prio_inversion.c)):

| Thread | Priority | Does |
|---|---|---|
| `low` (section `low_logger`) | 10 | locks the mutex, about 3 ms of work, unlocks |
| `high` (section `high_ctrl`) | 30 | needs the mutex for about 0.2 ms; must finish within 7 ms of its release |
| `med` (section `med_hog`) | 20 | about 5 ms of work; never touches the mutex |

If `low` holds the mutex when `high` asks for it, `high` waits. That is normal.
The trouble is `med`: it outranks `low`, so it preempts `low`, and `low` cannot
finish and unlock. `high` is now waiting for `med`, which has a lower priority
than `high`. That is a **priority inversion**.

**Offline.** `tests/golden/c004-prio-inversion-none.jsonl.gz` is a real trace
of `prio_inversion -m none -n 250`. The contract
([`kevlens.yaml`](../scenarios/04-priority-inversion/kevlens.yaml)) says
`high_ctrl` must finish within 7000 µs and no priority inversion may last longer
than 1000 µs.

```sh
kevlens check tests/golden/c004-prio-inversion-none.jsonl.gz \
    -c scenarios/04-priority-inversion/kevlens.yaml
echo "exit $?"
```

It fails and exits 1. The lines that matter (trimmed):

```text
FAIL  no priority inversion over 1000 µs: worst 15.61 ms
FAIL  high_ctrl  prio 30, needs the mutex shared with low_logger
      250 executions on prio_inversion[2555927] high
    ✗ deadline 7000 µs: 19.03 ms (limit 7000.0 µs)  216 miss(es), 0 allowed
      worst response times:
        #194    at   3.0675 s    19.03 ms  (started 550.9 µs late, ran 18.48 ms) MISS
      #194 (19027 µs): ... blocked 18233 µs in MUTEX; ran 254 µs. Main cause:
      priority inversion. It waited 18233 µs for mutex 0x13c56c2050
      (protocol none) held by prio_inversion[2555927] low (prio 10); it ran
      1748 µs, was ready but preempted 16486 µs. PRIORITY INVERSION:
      prio_inversion[2555927] med (prio 20) ran 11512 µs, devb-eide[65544]
      eide_driver_thread (prio 21) ran 3794 µs while a prio 30 thread waited.
```

Read that sentence slowly. Every part of it comes from the kernel's own events:

- `blocked 18233 µs in MUTEX`: `high` was blocked, not computing.
- `held by ... low (prio 10)`: who owned the mutex.
- `ready but preempted 16486 µs`: the owner wanted to run but could not.
- `med (prio 20) ran 11512 µs`: who ran instead. The QNX disk driver thread
  (prio 21) also got in, for 3794 µs.

216 of 250 executions missed, and **all 216 are attributed to priority
inversion**, so you know where to look.

Now the fixed run:

```sh
kevlens check tests/golden/c004-prio-inversion-inherit.jsonl.gz \
    -c scenarios/04-priority-inversion/kevlens.yaml
```

```text
PASS  no priority inversion over 1000 µs: worst 0.0 µs
PASS  high_ctrl  prio 30, needs the mutex shared with low_logger
    ✓ deadline 7000 µs: 5872.3 µs (limit 7000.0 µs)  0 miss(es), 0 allowed
```

Same program, one different mutex protocol: 0 misses of 250.

**Look at it.** `kevlens ui` opens the same traces in your browser. Open the
no-inheritance capture and pick execution #194: the timing diagram shows `high`
blocked, `low` ready but not running, and `med` running in its place.

<details><summary>Check yourself: which thread kept <code>low</code> from unlocking, and how does its priority compare with <code>high</code>?</summary><p><code>med</code>, at priority 20: lower than <code>high</code> (30) but higher than <code>low</code> (10). The QNX disk driver thread at priority 21 also ran for a while.</p></details>

## Lab 1b · Fix it, then read the result honestly

**Live.** Build and boot the instrumented kernel in QEMU:

```sh
source ~/qnx800/qnxsdp-env.sh
make -C target                   # qcc builds every scenario
tools/qemu-run.sh -d             # boots procnto-smp-instr in the background
```

> **Note** The image runs `procnto-smp-instr`, the instrumented QNX kernel. A
> normal kernel does not log thread-state changes; this one does, and that is
> what makes every lab in this course possible.

`kevlens run` copies the program to the target, starts `tracelogger` there, runs
your command, fetches the trace and checks it:

```sh
KH=$HOME/qnx-images/x86_64/local/ssh-ident
KEY=$HOME/.ssh/qnx_vm_ed25519
T="-t root@127.0.0.1 -p 2222 -i $KEY --known-hosts $KH"
C=scenarios/04-priority-inversion/kevlens.yaml

kevlens run $T --upload target/build/x86_64/prio_inversion -s 6 -c $C \
    --out captures/codelab -- ./prio_inversion -m none -n 250
```

Four live runs of `-m none` missed **171, 111, 109 and 164** of 250 deadlines,
all by priority inversion. Now the fix. The program picks the mutex protocol
with:

```c
pthread_mutexattr_t ma;
pthread_mutexattr_init(&ma);
int rc = pthread_mutexattr_setprotocol(&ma, protocol);   /* PTHREAD_PRIO_INHERIT */
pthread_mutex_init(&lock, &ma);
```

Switching `protocol` from `PTHREAD_PRIO_NONE` to `PTHREAD_PRIO_INHERIT` is the
whole fix:

```sh
kevlens run $T --upload target/build/x86_64/prio_inversion -s 6 -c $C \
    --out captures/codelab -- ./prio_inversion -m inherit -n 250
```

**The honest part.** On the QEMU machine used to write this, the strict contract
(`allowed_misses: 0`) did **not** always exit 0 with `-m inherit`. Seven live
runs missed **1, 1, 4, 1, 1, 1 and 4** of 250 deadlines, against 109 to 171
without inheritance. The inversion check read `0.0 µs` every time, so these are
not inversions; the cause line read "blocked in state MUTEX".

`high` still waits for `low` to finish its roughly 3 ms critical section.
Priority inheritance bounds the wait to the holder's critical section. It does
not make the wait zero, and under QEMU that wait is occasionally too long. If
your system can tolerate a few late frames, say so in the contract:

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

Saved as `tolerant.yaml` and run on the same captures, this contract **passes
all six** repeat `-m inherit` runs and **still fails all three** repeat
`-m none` runs.

> **Warning** The limit of 5 was chosen after looking at these runs. It shows
> that a contract can separate the two cases, not that 5 is right for your
> system. Choose the budget from your requirements first.

<details><summary>Check yourself: why is "1 miss, blocked in MUTEX" a different finding from "216 misses, all priority inversion"?</summary><p>The first is a bounded wait that was slightly too long on a noisy host. The second is an unbounded wait, caused by a lower-priority thread running instead of the lock holder. They need different fixes.</p></details>

Stop the VM when you are done with the live labs:

```sh
kill "$(cat ~/qnx-images/x86_64/output/qemu.pid)"
```

## Lab 2 · The clock tick

By default a QNX timer expires on the **1 ms clock tick**: a thread that asks to
wake between two ticks wakes at the next one. For a control loop with a 1 ms
deadline, that wait alone can use up the budget. Scenario 8 is a 500 Hz loop
(prio 20) woken by a periodic timer. Its contract: start within 500 µs of the
release, finish within 1 ms.

```sh
kevlens check tests/golden/c010-timer-tick.jsonl.gz \
    -c scenarios/08-timer-resolution/kevlens.yaml
```

```text
FAIL  ctrl_loop  500 Hz loop, prio 20, woken by a periodic timer pulse
      2,000 executions on hr_loop[5472279] tid 1, period 2000 µs
                              p50        p99        max
      execution time     371.6 µs   597.9 µs   904.6 µs
      start latency      788.5 µs  1213.7 µs  1459.2 µs
        to clock tick    676.0 µs   943.6 µs  1190.5 µs
        after tick       108.5 µs   308.6 µs   563.7 µs
      response time     1176.7 µs  1647.6 µs  1859.8 µs
    ✗ deadline 1000 µs: 1859.8 µs (limit 1000.0 µs)  1914 miss(es), 0 allowed
        1914 miss(es): 1914 by late timer wake-up.
```

Look at the two rows under *start latency*. Of the 788.5 µs median wait to
start, 676.0 µs is **waiting for the clock tick** and only 108.5 µs is the
kernel getting the thread onto a CPU. The code is not slow (execution time is
372 µs). The timer is. That is why kevlens splits start latency at the tick.

**The fix is a QNX call.** `hr_loop -H` gives the timer a tolerance below one
tick, which makes it a high-resolution timer. Nothing else changes
([`hr_loop.c`](../scenarios/08-timer-resolution/hr_loop.c)):

```c
/* Only an inactive timer takes a tolerance, so set it before arming. */
struct itimerspec tolerance = { .it_value = { .tv_nsec = 1 } };
timer_settime(timer, TIMER_TOLERANCE, &tolerance, NULL);
```

> **Note** The tolerance needs the `PROCMGR_AID_HIGH_RESOLUTION_TIMER`
> ability, which root has by default on the QEMU image.

```sh
kevlens check tests/golden/c010-timer-highres.jsonl.gz \
    -c scenarios/08-timer-resolution/kevlens.yaml
```

```text
      start latency      215.2 µs   644.3 µs  2052.3 µs
        to clock tick    103.5 µs   371.2 µs   789.6 µs
    ✗ deadline 1000 µs: 2982.8 µs (limit 1000.0 µs)  52 miss(es), 0 allowed
        52 miss(es): 37 by late timer wake-up, 13 by long execution, 2 by waiting for a CPU.
```

The median wait to the tick fell from 676 to 104 µs and the misses from 1914 to
**52**. It still fails. Notice what changed in the `why:` line: with the big
cause removed, the report now shows the **remaining** causes, 13 by long
execution and 2 by waiting for a CPU. Fixing the dominant cause is not the end;
it makes the next ones visible.

**Live.** Run both on QNX:

```sh
C=scenarios/08-timer-resolution/kevlens.yaml
kevlens run $T --upload target/build/x86_64/hr_loop -s 6 -c $C -- ./hr_loop -n 2000
kevlens run $T --upload target/build/x86_64/hr_loop -s 6 -c $C -- ./hr_loop -H -n 2000
```

Two live runs of each: the tick timer missed **806 and 2000** of 2000 deadlines
(all late timer wake-ups); with `-H`, **9 and 23**. The tick numbers vary a lot
between runs, because it depends on where each release falls inside the tick.
The direction does not vary.

<details><summary>Check yourself: why does the report split start latency at the clock tick?</summary><p>Because "started late" can mean two different things with two different fixes. Waiting for the tick is a timer-resolution problem (use a high-resolution timer); waiting after the tick is scheduling (priorities, CPU contention, preemption).</p></details>

## Lab 3 · Same symptom, different cause

Two control loops (500 Hz, prio 30, pinned to CPU 0) both miss their 2 ms
deadline. Both reports say the loop was late. Your job is to tell what is wrong
in each from the report alone, because the fixes are different.

```sh
kevlens check tests/golden/c005-overload.jsonl.gz -c scenarios/02-overload/kevlens.yaml
kevlens check tests/golden/c005-preemption.jsonl.gz -c scenarios/03-preemption/kevlens.yaml
```

The key lines:

```text
# overload
    ✗ deadline 2000 µs: 4659.9 µs (limit 2000.0 µs)  101 miss(es), 0 allowed
        101 miss(es): 89 by long execution, 12 by late timer wake-up.
        #1149 (4660 µs): ... ready but not running 14 µs ...; ran 3543 µs.
        Main cause: long execution.

# preemption
    ✗ deadline 2000 µs: 8245.2 µs (limit 2000.0 µs)  124 miss(es), 0 allowed
        124 miss(es): 97 by waiting for a CPU, 23 by late timer wake-up, 4 by long execution.
        #1746 (8245 µs): ... ready but not running 1577 µs while preemption[4288535]
        telemetry (prio 40) ran 1560 µs ...; ran 440 µs.
```

<details><summary>Answer: what is each one, and what would you change?</summary>
<p><b>Overload</b>: the loop itself ran 3543 µs in one period. Nothing took the CPU from it (it was ready for only 14 µs): it simply had more work than time. <code>89 by long execution</code> says so. Change the code: shorten the batch, or move it off the control thread.</p>
<p><b>Preemption</b>: the loop was <em>ready</em> for 1577 µs while a priority 40 <code>telemetry</code> thread ran 1560 µs. It ran only 440 µs itself. <code>97 by waiting for a CPU</code> names the thread that took the CPU. Change the system: lower or move the telemetry thread, or pin it to another CPU. kevlens tells you the cause and the culprit; it does not choose the fix.</p>
<p>The scenario README for each ([02](../scenarios/02-overload/README.md), [03](../scenarios/03-preemption/README.md)) records the same diagnosis.</p></details>

> **Tip** When a miss says **ready but not running**, ask *who ran instead*. The
> report names the thread and its priority. When it says **ran** for a long
> time, look at your own code.

## Lab 4 · An inversion through message passing

QNX threads talk by sending messages. A client blocks until the server replies;
when it does, the server's thread normally runs at the client's priority, so a
low-priority server does not slow a high-priority client. Scenario 5
([`msg_chain.c`](../scenarios/05-message-chain/msg_chain.c)) builds a chain:

```text
client (prio 30) --send--> gateway --send--> worker (prio 10)
                        and a prio 20 hog computes about 4 ms after each request
```

`-m inherit` uses default channels. `-m fixed` creates the worker's channel with
the QNX flag `_NTO_CHF_FIXED_PRIORITY`, so the worker keeps **its own** priority
10 instead of the client's:

```c
chid_worker = ChannelCreate(fixed ? _NTO_CHF_FIXED_PRIORITY : 0);
```

```sh
kevlens check tests/golden/c006-msg-chain-fixed.jsonl.gz -c scenarios/05-message-chain/kevlens.yaml
```

```text
FAIL  no priority inversion over 1000 µs: worst 42.04 ms
FAIL  ctrl_request  prio 30 client, request goes client -> gateway -> worker
    ✗ deadline 6000 µs: 46.52 ms (limit 6000.0 µs)  17 miss(es), 0 allowed
        17 miss(es): 17 by priority inversion.
        #216 (46524 µs): ... blocked 45688 µs in REPLY; ran 17 µs. Main cause:
        priority inversion. It waited 45688 µs for a reply ... held by
        msg_chain gateway (prio 30), which waited for msg_chain worker (prio 10)
```

Read the chain: the client is `blocked in REPLY`, waiting for the gateway; the
gateway is waiting for the worker; the worker is priority 10, so the prio 20 hog
and the QNX disk driver run first. kevlens follows the chain from the client
down to the thread that is actually holding it up.

With default channels, the same program:

```sh
kevlens check tests/golden/c006-msg-chain-inherit.jsonl.gz -c scenarios/05-message-chain/kevlens.yaml
```

```text
PASS  no priority inversion over 1000 µs: worst 0.0 µs
    ✓ deadline 6000 µs: 5260.3 µs (limit 6000.0 µs)  0 miss(es), 0 allowed
```

**Live.** Two live runs each: `-m inherit` met every deadline both times (0
misses of 250); `-m fixed` missed **95 and 121**, all by priority inversion.

```sh
C=scenarios/05-message-chain/kevlens.yaml
kevlens run $T --upload target/build/x86_64/msg_chain -s 6 -c $C -- ./msg_chain -m inherit -n 250
kevlens run $T --upload target/build/x86_64/msg_chain -s 6 -c $C -- ./msg_chain -m fixed -n 250
```

<details><summary>Check yourself: when would you want <code>_NTO_CHF_FIXED_PRIORITY</code> anyway?</summary><p>When a server must keep a fixed priority regardless of who calls it, for example to protect its own deadlines from a low-priority client's callers. The price is exactly what this lab shows: a high-priority client can now wait behind unrelated mid-priority work. The point of the check is to see that price in numbers, not to ban the flag.</p></details>

## Lab 5 · A ceiling across two CPUs

Scenario 4 protected the mutex with priority **inheritance**: the holder is
raised only when a higher thread is waiting. Scenario 9
([`ceiling.c`](../scenarios/09-priority-ceiling/ceiling.c)) uses the other POSIX
protocol, `PTHREAD_PRIO_PROTECT`: the mutex has a **ceiling** priority (30), and
whoever holds it runs at that priority whether or not anyone is waiting. Here
`low` and `med` share CPU 0 and `high` waits from CPU 1.

```c
pthread_mutexattr_setprotocol(&ma, PTHREAD_PRIO_PROTECT);
pthread_mutexattr_setprioceiling(&ma, CEILING);   /* 30 */
```

```sh
kevlens check tests/golden/c014-ceiling-none.jsonl.gz -c scenarios/09-priority-ceiling/kevlens.yaml
kevlens check tests/golden/c014-ceiling-on.jsonl.gz   -c scenarios/09-priority-ceiling/kevlens.yaml
```

```text
# without a ceiling (-m none)
    ✗ deadline 7000 µs: 59.49 ms (limit 7000.0 µs)  248 miss(es), 0 allowed
        248 miss(es): 248 by priority inversion.

# with the ceiling
PASS  no priority inversion over 1000 µs: worst 0.0 µs
    ✓ deadline 7000 µs: 4367.8 µs (limit 7000.0 µs)  0 miss(es), 0 allowed
```

**Live.** Two live runs each: with the ceiling, **0 and 0** misses of 250;
without it, **249 and 250**, all by priority inversion.

```sh
C=scenarios/09-priority-ceiling/kevlens.yaml
kevlens run $T --upload target/build/x86_64/ceiling -s 5 -c $C -- ./ceiling -m ceiling -n 250
kevlens run $T --upload target/build/x86_64/ceiling -s 5 -c $C -- ./ceiling -m none -n 250
```

**Two things worth knowing.**

1. **The kernel does not log a ceiling boost as an event.** None of `low`'s 250
   locks is followed by a state record of `low` within 10 µs; the next record,
   which carries priority 30, comes 43 µs later at the earliest and 865 µs at
   the median. Until then the trace shows the holder at its old priority, so
   kevlens counts an inversion only while the holder is ready and its record
   says otherwise. This is a limit of what the trace records, written down in
   the repository's findings (C-014) rather than guessed at.
2. **The deadline here is 7 ms for a reason.** At 5 ms, repeat runs with the
   ceiling missed between 0 and 11 of 250. At 7 ms, the same runs had 0. A
   contract that sits right on the jitter of the machine is a flaky contract;
   measure the spread, then set the limit.

<details><summary>Check yourself: why can't the check just say "use a ceiling"?</summary><p>Because it only knows what the kernel recorded: who held the mutex, who waited, and who ran instead. It reports that, and the fix (inheritance, a ceiling, a different design) is your engineering decision, made with the numbers in front of you.</p></details>

## Lab 6 · Catch a regression that still meets its deadline

Unit tests pass when a change makes your loop slower. A deadline check passes
too, as long as the loop is still fast enough. **`kevlens diff`** compares two
runs and fails when the code got measurably worse, even with the deadline met.

```sh
G=tests/golden
kevlens diff $G/c007-healthy-loop-base.jsonl.gz $G/c007-healthy-loop-w450.jsonl.gz \
    --control $G/c007-healthy-loop-base-again.jsonl.gz \
    -c scenarios/07-regression/kevlens.yaml
echo "exit $?"
```

```text
WORSE  ctrl_loop
                                  base         new          change      noise
      execution time  p50     352.6 µs    542.3 µs  +189.7 µs +54%   ±23.7 µs
      execution time  p99     552.6 µs    929.8 µs  +377.3 µs +68%  ±139.5 µs
      start latency   p50     584.4 µs    374.6 µs  -209.8 µs -36%  ±400.5 µs
      ...
    ✗ execution time p50 352.6 µs → 542.3 µs (+189.7 µs, +54%)
    · median execution time grew by 189.7 µs: the code itself is slower
REGRESSED  ctrl_loop
exit 1
```

The candidate still passes `kevlens check` against its 2 ms deadline (its
response time is 1662 µs), so a deadline check alone would have let it through.

Look at the `noise` column and the `start latency` row. Start latency went
**down** 36%, but the noise is ±400 µs: that row is just where the releases fell
inside the clock tick. kevlens does not blame you for it. A change counts only
if it is more than 10%, more than 50 µs, **and** more than twice the measured
noise. That is how it separates "the code is slower" from "the host was busy".

Why a control run? Capture **base, candidate, base again**. The spread between
the two base runs measures drift on the machine. Compare the build with itself:

```sh
kevlens diff $G/c007-healthy-loop-base.jsonl.gz $G/c007-healthy-loop-base-again.jsonl.gz \
    -c scenarios/07-regression/kevlens.yaml
```

```text
NO REGRESSION  1 section(s) compared
```

**Live.** The scenario ships a script that captures base, candidate and control
on the target and diffs them:

```sh
scenarios/07-regression/regress.sh root@127.0.0.1 -p 2222 -i $KEY --known-hosts $KH
echo "exit $?"                                  # 1: a regression
CANDIDATE_UNITS=4000 scenarios/07-regression/regress.sh root@127.0.0.1 \
    -p 2222 -i $KEY --known-hosts $KH           # same build twice: exit 0
```

On our run, the slower build was flagged (median execution +49%, noise ±3.7 µs)
and the same build compared with itself exited 0. This time the slower build
also missed 78 deadlines, so its contract failed as well; the checked-in capture
is the clearer example of what `diff` adds, because there the deadline holds.

<details><summary>Check yourself: why not just compare the two medians?</summary><p>Because the run-to-run noise on a shared machine can be as large as the change you are looking for. In the first table, start latency "improved" by 210 µs for no reason at all. Measuring the noise is what makes the verdict trustworthy.</p></details>

## Lab 7 · Check code you cannot change

Everything so far used a thread that called `kevlens_begin()` and
`kevlens_end()` from `kevlens.h`. Often you cannot change the program: it is a
third-party binary or a service nobody wants to touch. The kernel trace still
records every thread's state changes, so a contract can name a **thread**.

`tests/golden/c013-bare-no-kevlens-h.jsonl.gz` is scenario 4 built with
`-DKEVLENS_DISABLE`: the process is called `prio_bare`, it has no marks at all,
and the trace has no kevlens events. Write the contract yourself, `threads.yaml`:

```yaml
version: 1
priority_inversion: {max_us: 1000}
threads:
  prio_bare/high:          # process/thread
    deadline_us: 7000      # from waking to going back to sleep
    min_executions: 100
```

```sh
kevlens info tests/golden/c013-bare-no-kevlens-h.jsonl.gz        # "sections none"
kevlens check tests/golden/c013-bare-no-kevlens-h.jsonl.gz -c threads.yaml
```

```text
FAIL  no priority inversion over 1000 µs: worst 8181.9 µs
      230 inversion(s) over 1000 µs; worst: prio_bare[1396759] high at 2.6930 s
      waited 10449 µs for mutex 0x479b3bc050 (protocol none) held by ... low (prio 10)
FAIL  prio_bare/high
      236 executions on prio_bare[1396759] high
    ✗ deadline 7000 µs: 11.10 ms (limit 7000.0 µs)  201 miss(es), 0 allowed
warning: prio_bare/high: not instrumented, so each job is timed from the moment
the thread woke; a timer that fires late is not counted.
```

On a program that never included the header, kevlens still found the inversion:
201 of 236 jobs missed, all by priority inversion, naming `med`. The check only
needed a process and thread name (the ones the program sets with
`pthread_setname_np()`).

**What you give up.** An un-instrumented thread cannot reveal a **late timer**:
the release is the wake-up, so time between when the loop meant to wake and when
the kernel woke it is not counted. A loop already late for its next period does
not sleep, so two jobs are measured as one, and the last job before a thread
exits is not counted. kevlens prints that warning every time. A report that
states what it cannot see is more useful than one that pretends.

<details><summary>Check yourself: you must monitor a service whose source you do not have. Which of the lab 1 to 5 bugs can a thread contract catch, and which can it not?</summary><p>It catches anything that happens <em>after</em> the thread wakes: priority inversion, preemption, long execution, blocking on a mutex or a reply. It cannot catch a timer that fires late, because it does not know when the thread meant to wake. For that you need <code>kevlens_release()</code> in the source.</p></details>

## Lab 8 · Make it a gate

Everything above is an exit code, which is what CI understands: 0 pass, 1 a
failed contract (or regression), 2 usage error, 3 unusable trace.

**Start a contract for your own code.** `kevlens init` writes one:

```sh
kevlens init                       # writes kevlens.yaml
```

```yaml
version: 1
sections:
  ctrl_loop:                    # the name passed to kevlens_name()
    description: 500 Hz control loop
    period_us: 2000             # it is released every 2 ms
    deadline_us: 1000           # each run must finish within 1 ms of its release
    allowed_misses: 0
    max_start_latency_us: 500   # release jitter
    p99_exec_us: 800
    min_executions: 100
```

Edit the limits from your **requirements**, run on the target, look at the
numbers, and only then decide the budget (Labs 1b and 5 showed what happens when
a limit sits on the machine's jitter).

**Check on every push.** The repository ships a GitHub Action,
[`action.yml`](../action.yml). Its own CI uses it exactly like this, on a
passing and a failing trace, and requires the failing one to fail the step with
kevlens exit code 1:

```yaml
- uses: actions/checkout@v4
- name: timing check
  uses: ./                      # from another repository: CyberSarvesh/kevlens@main
  with:
    trace: tests/golden/c004-prio-inversion-inherit.jsonl.gz
    contracts: scenarios/04-priority-inversion/kevlens.yaml
```

The Action installs kevlens, runs the check, uploads an HTML and a JUnit report
as an artifact, and exposes the exit code as an output.

> **Note** In this repository the trace is checked in. For your own project,
> capture it on the target with `kevlens run`, or in a job that can reach one,
> and give the Action that file. The repository's own CI does not boot QNX, so
> the live captures are a step you add where your hardware or emulator lives.

## Wrap-up and challenges

You have used the QNX instrumented kernel, `tracelogger`, mutex protocols
(`PTHREAD_PRIO_INHERIT`, `PTHREAD_PRIO_PROTECT`), high-resolution timers
(`TIMER_TOLERANCE`), message-passing priority (`_NTO_CHF_FIXED_PRIORITY`) and
thread names, to find and prove six different kinds of lateness.

What each tool is for:

| You want to know... | Use |
|---|---|
| is it on time, and if not, why | `kevlens check` |
| the same, on a program you cannot change | a `threads:` contract |
| did my change make it worse | `kevlens diff --control` |
| the picture behind a miss | `kevlens ui` |
| on every push | the GitHub Action |

**Challenges** (no answers given here; check yourself against the report):

1. In Lab 2, write a contract for `hr_loop -H` that you think is honest about the
   52 remaining misses, and justify the number.
2. Write a `threads:` contract for the gateway thread in Lab 4 (hint: it waits
   in `RECEIVE`, so use `idle: RECEIVE`). Does it agree with the client's
   verdict?
3. Take Lab 6's regression and find the smallest extra work (`-u` units) that
   `diff` flags. How does it compare with the noise column?

> **Warning (limits)** All captures here are from QEMU x86_64. Timing there
> depends on the host machine. The target code cross-compiles for `aarch64le`
> but has not been run on ARM hardware.

Repository: https://github.com/CyberSarvesh/kevlens (MIT). Written during the
QNX Global Hackathon 2026.
