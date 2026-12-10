# Decision log

Format: one entry per decision that would be expensive to reverse. Newest last.

---

## D-001 · Primary target is QEMU x86_64 on a WSL2 Ubuntu host
**Date:** 2026-12-09 · **Status:** accepted

The development host is Windows 11 with WSL2 (Ubuntu 22.04). KVM is available
inside WSL2 (`/dev/kvm` exists), so QEMU can run with hardware acceleration.
QNX SDP 8.0 will be installed on the Linux side of WSL, not on Windows, so that
build scripts are the same ones a Linux user runs.

**Consequences:** timing numbers from a VM inside a VM-hosted Linux are noisy.
Contracts and regression thresholds must be calibrated per platform, and any
headline numbers we publish should also be shown on Raspberry Pi 5 if time allows (Tier 3).

## D-002 · Host analyser in Python
**Date:** 2026-12-09 · **Status:** accepted

Python over Rust because of the 5-day schedule: faster iteration, `pipx install`
on all three host OSes, and mature libraries for HTML templating, statistics
(distribution comparison for regression detection), and Protobuf (Perfetto).
Performance on large traces is handled with columnar data and is measured and
published rather than assumed.

**Revisit if:** analysing a realistic 60 s capture takes more than ~10 s.

## D-003 · MIT licence
**Date:** 2026-12-09 · **Status:** accepted

The brief allows Apache-2.0 or MIT. MIT is short, GitHub detects it reliably,
and nothing in the project relies on Apache-2.0's patent grant.

## D-004 · No QNX artefacts in the repository
**Date:** 2026-12-09 · **Status:** accepted

QNX SDP under QNX Everywhere is non-commercial and licensed per user. The repo
never contains SDP binaries, licence files, QNX headers or built QEMU images
(enforced by `.gitignore`). Hosted CI runs only the host-side analyser against
golden traces; anything that needs the SDP runs on a self-hosted runner owned
by a licensed user. Exact licence terms are to be checked before designing CI (ARCHITECTURE Q4).

## D-005 · Project name: kevlens
**Date:** 2026-12-09 · **Status:** accepted

The working title "Deadline" clashed on PyPI (`deadline` is the AWS Deadline
Cloud client), as did `punctual` and `tardy`. "kevlens" refers to QNX's `.kev`
trace files, is free on PyPI, and keeps the QNX trademark out of the product
name (we describe it as a tool *for* QNX). Package, CLI and header share the
name: `kevlens`, `kevlens.h`, `kevlens-capture`, `kevlens-export`.

## D-006 · Static libtraceparser, names generated at build time
**Date:** 2026-12-09 · **Status:** accepted

The QEMU image ships no shared `libtraceparser`, so `kevlens-export` links
`libtraceparser.a` statically; nothing from the SDP has to be copied to the
target separately. Thread-state and kernel-call names come from the SDP's
`<sys/states.h>` and `<sys/kercalls.h>` via `gen-names.sh` at build time, so
the names always match the installed SDP and no QNX header text is
committed (D-004).

## D-007 · Release times from the program, not inferred
**Date:** 2026-12-10 · **Status:** accepted

Start latency and response time need each execution's release. Inferring
it from a period grid gave verdicts that depended on which group of
wake-ups the anchor landed on (TRACE_FINDINGS, C-003 section). The program
knows its release exactly, so `kevlens_release()` logs it. It records
lateness on CLOCK_MONOTONIC at the call rather than an absolute time,
so no conversion between CLOCK_MONOTONIC and ClockCycles is needed and a
step between the two clocks cannot corrupt it. The grid remains as a
fallback, with phase-step detection, and every report says which source it
used.

**Revisit if:** the two `trace_logi()` calls per execution plus one
`clock_gettime()` prove too expensive on real hardware.

## D-008 · Explanations from thread states, attributed by largest share
**Date:** 2026-12-10 · **Status:** accepted

A miss is explained by splitting release-to-end into the section thread's
kernel states: asleep after release (late wake-up), READY (waiting for a
CPU, with who ran instead), blocking states, and running. The "main cause"
is the largest of those, counting only running time beyond the section's
median. This is simple enough to state in one sentence, and every number
in it can be checked in Perfetto. It does not yet follow blocking chains
across processes (planned).

