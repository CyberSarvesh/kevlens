# Scenario 7: catching a timing regression

Unit tests pass when a change makes the control loop slower. This scenario
shows `kevlens diff` failing the build instead.

```sh
make -C target
scenarios/07-regression/regress.sh root@TARGET -p 2222 -i ~/.ssh/key --known-hosts FILE
```

The script uses `kevlens run` to capture the healthy loop three times on the
target: the base build (`-u 4000` units of work per period), the candidate
(`-u 6000`, a "slower build"), and the base build again as a control. Then
it runs:

```sh
kevlens diff base.jsonl candidate.jsonl --control control.jsonl -c scenarios/07-regression/kevlens.yaml
```

Exit 0 means no regression, 1 a regression, 2 or 3 a usage error or an
unusable trace. `CANDIDATE_UNITS=4000` compares the same build with itself.

## What kevlens reports (QEMU x86_64, capture C-007)

Base build, `-w 450` candidate, and the base build captured a second time
as the control, all on a quiet host:

```
WORSE  ctrl_loop
                                  base         new          change      noise
      execution time  p50     352.6 µs    542.3 µs  +189.7 µs +54%   ±23.7 µs
      execution time  p99     552.6 µs    929.8 µs  +377.3 µs +68%  ±139.5 µs
      start latency   p50     584.4 µs    374.6 µs  -209.8 µs -36%  ±400.5 µs
        to clock tick p50     509.7 µs    303.3 µs  -206.4 µs -40%  ±402.0 µs
        after tick    p50      74.0 µs     72.0 µs    -2.0 µs  -3%    ±1.3 µs
      ...
    ✗ execution time p50 352.6 µs → 542.3 µs (+189.7 µs, +54%)
    ✗ execution time p99 552.6 µs → 929.8 µs (+377.3 µs, +68%)
    · median execution time grew by 189.7 µs: the code itself is slower
REGRESSED  ctrl_loop
```

The candidate still meets its 2 ms deadline, so `kevlens check` alone would
pass it. Base against control (the same build twice) reports no regression.

## Three kinds of noise, and what diff does about each

1. **Timer tick phase.** Releases fall at a different point of the 1 ms
   clock tick in each run, so the start latency of the same build moved
   400 µs between two captures. diff compares start and response times
   *after* the tick (see `host/kevlens/ticks.py`).
2. **Spread within a run.** The p99 of 2,000 executions is noisy. Each run
   is split into halves, and a change must exceed twice the larger
   difference between halves. That is the `noise` column.
3. **Drift between runs.** On a shared QEMU host, the same binary later ran
   with a 1,300–1,700 µs median instead of 350 µs, because another workload
   on the host was using the CPU. Half-splits cannot see that. The control
   run can, which is why the script captures base, candidate, base. Under
   that load the slower build was still flagged (+48% and +63% median
   execution, against ±170–200 µs noise). One capture had dropped kernel
   events and was refused (exit 3) rather than compared.

The work is a fixed number of units (`healthy_loop -u`) rather than
calibrated per run (`-w`): calibration differs by several percent between
runs of the same binary, which is a real change in work that diff would
rightly report.
