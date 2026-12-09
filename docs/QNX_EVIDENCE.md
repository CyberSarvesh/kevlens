# QNX evidence (running list)

Every file, function, API and output that ties Deadline to QNX 8.0. This list
becomes the "How Deadline uses QNX" section of the README. Add an entry when
the code exists and has run; never before.

| Area | File / function | QNX API or tool | Proof (real output) |
|---|---|---|---|
| Target boot | `tools/qemu-run.sh` | `mkqnximage` image, `procnto-smp-instr` | Boots QNX 8.0.0 / kernel 2.8.0 under QEMU+KVM (C-001) |
| Capture | manual, see `docs/SETUP_QNX.md` §5 | `tracelogger -w -s` | `first.kev` header and events in `docs/TRACE_FINDINGS.md` |
