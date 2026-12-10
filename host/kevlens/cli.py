"""Command-line interface.

Exit codes (stable, for CI):
    0  every timing contract passed
    1  at least one timing contract failed
    2  usage or contract-file error
    3  the trace could not be used (missing, malformed, or incomplete)
"""
from __future__ import annotations

import argparse
import sys

from . import __version__
from .errors import KevlensError

EXIT_PASS = 0
EXIT_FAIL = 1
EXIT_USAGE = 2
EXIT_TRACE = 3


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="kevlens",
        description="Timing tests for QNX 8.0. Unit tests check that your code is "
                    "correct; kevlens checks that it is on time.",
        epilog="Exit codes: 0 pass, 1 contract failed, 2 usage error, 3 trace unusable.",
    )
    p.add_argument("--version", action="version", version=f"kevlens {__version__}")
    p.add_argument("--no-color", action="store_true", help="disable coloured output")
    sub = p.add_subparsers(dest="command", metavar="COMMAND")

    info = sub.add_parser("info", help="summarise a trace: system, processes, threads, sections")
    info.add_argument("trace", help="kevlens-export output (.jsonl or .jsonl.gz)")
    info.set_defaults(func=cmd_info)
    return p


def cmd_info(args) -> int:
    from .trace import load

    tr = load(args.trace)
    h = tr.header
    print(f"{tr.path}")
    print(f"  system     QNX {h.release} (kernel {h.kernel}) on {h.nodename}, {h.machine}, {h.cpus} CPU(s)")
    print(f"  captured   {h.date}   by {h.exporter}")
    print(f"  clock      {h.cycles_per_sec:,} cycles/s ({1e9 / h.cycles_per_sec:.2f} ns resolution)")
    print(f"  span       {tr.duration_s:.3f} s, {len(tr.events):,} events, "
          f"{'no events dropped' if not tr.dropped else f'{tr.dropped:,} EVENTS DROPPED by the kernel'}")
    segs = tr.segments()
    print(f"  processes  {len(tr.proc_names)} named, threads {len(segs)}")
    counts: dict[int, int] = {}
    for e in tr.kinds("kl_b"):
        counts[e["id"]] = counts.get(e["id"], 0) + 1
    if counts:
        print("  sections")
        for sid, n in sorted(counts.items()):
            print(f"    #{sid:<4} {tr.section_name(sid):<24} {n:,} executions")
    else:
        print("  sections   none (the program was not instrumented with kevlens.h)")
    return EXIT_PASS


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if not getattr(args, "func", None):
        parser.print_help()
        return EXIT_USAGE
    try:
        return args.func(args)
    except KevlensError as e:
        print(f"kevlens: error: {e.message}", file=sys.stderr)
        if e.hint:
            print(f"  hint: {e.hint}", file=sys.stderr)
        return e.exit_code
    except KeyboardInterrupt:
        return 130
