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
    p.add_subparsers(dest="command", metavar="COMMAND")
    return p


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
