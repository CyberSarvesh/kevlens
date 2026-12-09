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
