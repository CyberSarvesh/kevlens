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

    chk = sub.add_parser("check", help="check a trace against timing contracts (the CI command)")
    chk.add_argument("trace", help="kevlens-export output (.jsonl or .jsonl.gz)")
    chk.add_argument("-c", "--contracts", metavar="YAML",
                     help="contract file (default: ./kevlens.yaml if it exists)")
    chk.add_argument("--json", metavar="FILE", help="also write a JSON result (schema kevlens.result/1)")
    chk.add_argument("--junit", metavar="FILE", help="also write JUnit XML for CI test reports")
    chk.add_argument("--html", metavar="FILE", help="also write a self-contained HTML report")
    chk.add_argument("--perfetto", metavar="FILE",
                     help="also write a trace for ui.perfetto.dev with sections and misses marked")
    chk.add_argument("--worst", type=int, default=5, metavar="N",
                     help="list the N worst executions of failing sections (default 5)")
    chk.add_argument("--allow-drops", action="store_true",
                     help="do not fail when the kernel dropped trace events")
    chk.add_argument("-q", "--quiet", action="store_true", help="print only the final verdict")
    # Also accepted after the subcommand; SUPPRESS keeps "kevlens --no-color check" working.
    chk.add_argument("--no-color", action="store_true", default=argparse.SUPPRESS,
                     help="disable coloured output")
    chk.set_defaults(func=cmd_check)

    df = sub.add_parser("diff", help="compare two runs and fail on a timing regression")
    df.add_argument("base", help="trace of the known-good run")
    df.add_argument("new", help="trace of the run to check")
    df.add_argument("-c", "--contracts", metavar="YAML",
                    help="contract file used for both runs (default: ./kevlens.yaml if it exists)")
    df.add_argument("--threshold", type=float, default=10.0, metavar="PCT",
                    help="a metric regresses when it is more than PCT %% worse (default 10)")
    df.add_argument("--floor", type=float, default=50.0, metavar="US",
                    help="... and more than US microseconds worse (default 50)")
    df.add_argument("--control", metavar="TRACE",
                    help="a second run of the base build (best captured after NEW); the spread between "
                         "the two base runs counts as noise")
    df.add_argument("--json", metavar="FILE", help="also write the comparison as JSON (schema kevlens.diff/1)")
    df.add_argument("--allow-drops", action="store_true",
                    help="do not fail when the kernel dropped trace events")
    df.add_argument("--no-color", action="store_true", default=argparse.SUPPRESS,
                    help="disable coloured output")
    df.set_defaults(func=cmd_diff)

    pf = sub.add_parser("perfetto", help="convert a trace for ui.perfetto.dev / chrome://tracing")
    pf.add_argument("trace", help="kevlens-export output (.jsonl or .jsonl.gz)")
    pf.add_argument("-o", "--output", metavar="FILE", help="output file (default: TRACE stem + .perfetto.json)")
    pf.add_argument("-c", "--contracts", metavar="YAML", help="mark executions that miss their contract")
    pf.add_argument("--no-states", action="store_true", help="omit per-thread kernel state tracks (smaller file)")
    pf.set_defaults(func=cmd_perfetto)

    run = sub.add_parser("run", help="capture on a QNX target over SSH, fetch the trace and check it",
                         description="Upload the kevlens target tools, trace COMMAND on the target, "
                                     "fetch the export and check it exactly like kevlens check.")
    run.add_argument("-t", "--target", required=True, metavar="USER@HOST", help="SSH destination")
    run.add_argument("-p", "--port", type=int, help="SSH port")
    run.add_argument("-i", "--identity", metavar="KEY", help="SSH private key")
    run.add_argument("--known-hosts", metavar="FILE", help="SSH known_hosts file for the target")
    run.add_argument("-s", "--seconds", type=int, default=5, help="trace length in seconds (default 5)")
    run.add_argument("--workdir", default="/data/kevlens", help="directory on the target (default /data/kevlens)")
    run.add_argument("--upload", action="append", default=[], metavar="FILE",
                     help="also copy FILE into the work directory first (repeatable), e.g. the program under test")
    run.add_argument("--tracelogger-args", metavar="ARGS",
                     help="extra tracelogger options on the target, e.g. '-k 64 -b 256' for bigger buffers")
    run.add_argument("--tools", metavar="DIR", help="where kevlens-capture and kevlens-export were built "
                                                     "(default target/build/<arch>)")
    run.add_argument("--no-upload", action="store_true", help="the target tools are already in --workdir")
    run.add_argument("--keep-remote", action="store_true", help="leave the export on the target")
    run.add_argument("--out", default="captures", metavar="DIR", help="local directory for traces (default captures/)")
    run.add_argument("-c", "--contracts", metavar="YAML", help="contract file (default ./kevlens.yaml)")
    run.add_argument("--json", metavar="FILE", help="also write a JSON result")
    run.add_argument("--junit", metavar="FILE", help="also write JUnit XML")
    run.add_argument("--html", metavar="FILE", help="also write an HTML report")
    run.add_argument("--perfetto", metavar="FILE", help="also write a Perfetto trace")
    run.add_argument("--worst", type=int, default=5, metavar="N")
    run.add_argument("--allow-drops", action="store_true")
    run.add_argument("-q", "--quiet", action="store_true")
    run.add_argument("--no-color", action="store_true", default=argparse.SUPPRESS)
    run.add_argument("command", nargs=argparse.REMAINDER, help="-- program and arguments to run on the target")
    run.set_defaults(func=cmd_run)

    ui = sub.add_parser("ui", help="explore traces in the browser: misses, blocking chains, CPU timeline, diffs")
    ui.add_argument("traces", nargs="*", metavar="TRACE",
                    help="traces to open (default with no traces: the golden demo captures)")
    ui.add_argument("-c", "--contracts", metavar="YAML", help="contract file for the traces given")
    ui.add_argument("--demo", action="store_true", help="also open the golden captures of the scenarios")
    ui.add_argument("--port", type=int, default=8765, help="port on 127.0.0.1 (default 8765, 0 for any)")
    ui.add_argument("--no-open", action="store_true", help="do not open a browser")
    ui.set_defaults(func=cmd_ui)

    fix = sub.add_parser(
        "fix", help="ask a model for a patch for a failing trace (optional; sends the evidence and source to the provider)",
        description="Build a prompt from the failing sections' evidence and one source file, ask a model for a "
                    "diagnosis and a patch, and write them next to each other. The patch is never applied. "
                    "The evidence and the source file are sent to the model provider; use --prompt-only to see "
                    "exactly what, and to use any other model.")
    fix.add_argument("trace", help="kevlens-export output (.jsonl or .jsonl.gz)")
    fix.add_argument("-c", "--contracts", metavar="YAML", help="contract file (default: ./kevlens.yaml)")
    fix.add_argument("--source", required=True, metavar="FILE.c", help="the source file to patch")
    fix.add_argument("--section", metavar="NAME", help="only this section (default: every failing one)")
    fix.add_argument("--out", default=".", metavar="DIR", help="where to write kevlens-fix.md and kevlens-fix.patch")
    fix.add_argument("--prompt-only", action="store_true", help="print the prompt and exit; call no model")
    fix.add_argument("--provider", choices=("anthropic", "gemini"), default=None,
                     help="model provider (default: $KEVLENS_PROVIDER, else whichever has a key: "
                          "ANTHROPIC_API_KEY, then GEMINI_API_KEY)")
    fix.add_argument("--model", default=None, metavar="ID",
                     help="model id (default: $KEVLENS_MODEL, else claude-opus-5-5 or gemini-4-hydrogen)")
    fix.add_argument("--allow-drops", action="store_true")
    fix.set_defaults(func=cmd_fix)

    mcp = sub.add_parser("mcp", help="serve check, explain and diff to a coding agent over MCP (stdio)")
    mcp.set_defaults(func=cmd_mcp)

    ini = sub.add_parser("init", help="write a starter kevlens.yaml contract file")
    ini.add_argument("path", nargs="?", default="kevlens.yaml")
    ini.add_argument("--force", action="store_true", help="overwrite an existing file")
    ini.set_defaults(func=cmd_init)
    return p


def _contracts_for(args):
    from pathlib import Path

    from .contracts import load as load_contracts

    if args.contracts:
        return load_contracts(args.contracts)
    if Path("kevlens.yaml").exists():
        return load_contracts("kevlens.yaml")
    return None


def run_analysis(args):
    """Shared by every command that analyses a trace."""
    from .analysis import analyze
    from .trace import load

    contracts = _contracts_for(args)   # validate contracts before the slow trace load
    tr = load(args.trace)
    return analyze(tr, contracts, allow_drops=getattr(args, "allow_drops", False))


def write_outputs(args, rr) -> None:
    from .report_html import write_html
    from .report_machine import write_json, write_junit

    if getattr(args, "json", None):
        write_json(rr, args.json)
    if getattr(args, "junit", None):
        write_junit(rr, args.junit)
    if getattr(args, "html", None):
        write_html(rr, args.html)
    if getattr(args, "perfetto", None):
        from .perfetto import write as write_perfetto
        write_perfetto(rr.trace, args.perfetto, rr)


def cmd_check(args) -> int:
    import io

    from .report_text import render, use_color

    rr = run_analysis(args)
    write_outputs(args, rr)
    color = use_color(sys.stdout, args.no_color)
    if args.quiet:
        buf = io.StringIO()
        render(rr, buf, color=color, worst=args.worst)
        print(buf.getvalue().rstrip().splitlines()[-1])
    else:
        render(rr, sys.stdout, color=color, worst=args.worst)
    if not rr.trace_ok:
        return EXIT_TRACE
    return EXIT_PASS if rr.passed else EXIT_FAIL


def cmd_diff(args) -> int:
    import json

    from .analysis import analyze
    from .diff import compare, render, to_dict
    from .report_text import use_color
    from .trace import load

    if args.threshold < 0 or args.floor < 0:
        raise KevlensError("--threshold and --floor must not be negative")
    contracts = _contracts_for(args)
    paths = [args.base, args.new] + ([args.control] if args.control else [])
    runs = [analyze(load(t), contracts, allow_drops=args.allow_drops) for t in paths]
    for rr in runs:
        if not rr.trace_ok:
            from .report_text import render as render_check
            render_check(rr, sys.stdout, color=use_color(sys.stdout, args.no_color))
            return EXIT_TRACE
    res = compare(runs[0], runs[1], args.threshold, args.floor, runs[2] if args.control else None)
    render(res, sys.stdout, color=use_color(sys.stdout, args.no_color))
    if args.json:
        with open(args.json, "w", encoding="utf-8") as f:
            json.dump(to_dict(res), f, indent=2, ensure_ascii=False)
    return EXIT_FAIL if res.regressed else EXIT_PASS


def cmd_perfetto(args) -> int:
    from pathlib import Path

    from .perfetto import write as write_perfetto

    rr = run_analysis(args)
    out = args.output or str(Path(args.trace).name.split(".")[0] + ".perfetto.json")
    n = write_perfetto(rr.trace, out, rr, states=not args.no_states)
    print(f"wrote {out}: {n:,} trace events. Open it at https://ui.perfetto.dev (processed locally in "
          "your browser) or chrome://tracing")
    return EXIT_PASS


def cmd_run(args) -> int:
    from pathlib import Path

    from .remote import Target, run_capture

    _contracts_for(args)  # fail on a bad contract before touching the target
    command = args.command[1:] if args.command[:1] == ["--"] else args.command
    tg = Target(args.target, args.port, args.identity, args.known_hosts, args.workdir)
    args.trace = str(run_capture(tg, command, args.seconds, Path(args.out), args.upload, args.tools,
                                 not args.no_upload, args.keep_remote,
                                 tracelogger_args=args.tracelogger_args))
    return cmd_check(args)


def cmd_init(args) -> int:
    from pathlib import Path

    from .contracts import STARTER

    p = Path(args.path)
    if p.exists() and not args.force:
        raise KevlensError(f"{p} already exists", "use --force to overwrite it")
    p.write_text(STARTER, encoding="utf-8")
    print(f"wrote {p}: edit the section names and limits, then run: kevlens check -c {p} TRACE")
    return EXIT_PASS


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


def cmd_ui(args) -> int:
    from pathlib import Path

    from .ui.server import Run, demo_runs, serve

    runs = []
    contract = Path(args.contracts) if args.contracts else (Path("kevlens.yaml") if Path("kevlens.yaml").exists() else None)
    if contract is not None and not contract.exists():
        raise KevlensError(f"contract file not found: {contract}")
    for t in args.traces:
        p = Path(t)
        if not p.exists():
            raise KevlensError(f"trace not found: {t}")
        stem = p.name.split(".")[0]
        rid = stem if stem not in {r.id for r in runs} else f"{stem}-{len(runs)}"
        runs.append(Run(rid, stem, p, contract))
    if args.demo or not args.traces:
        runs += demo_runs()
    if not runs:
        raise KevlensError("no traces to open: the golden captures were not found here or in any folder above",
                           "pass a trace, or run `kevlens ui` inside a clone of the kevlens repository")
    return serve(runs, port=args.port, open_browser=not args.no_open)


def cmd_fix(args) -> int:
    import os
    from pathlib import Path

    from . import fix as fx
    from .report_machine import to_dict

    rr = run_analysis(args)
    if not rr.trace_ok:
        from .report_text import render as render_check
        render_check(rr, sys.stdout, color=False)
        return EXIT_TRACE
    evidence = fx.failing_evidence(to_dict(rr, worst=3), args.section)
    if not evidence["sections"] and not evidence["trace_checks"]:
        print("kevlens: nothing to fix: every section passed" if not args.section
              else f"kevlens: nothing to fix: no section named {args.section!r} failed")
        return EXIT_PASS
    if not args.prompt_only:
        fx.load_env_file()
    name, source = fx.read_source(args.source)
    prompt = fx.build_prompt(evidence, name, source)
    if args.prompt_only:
        print(fx.SYSTEM + "\n\n" + prompt)
        return EXIT_PASS
    if not fx.has_credentials():
        raise KevlensError("no model credentials found: kevlens fix called no model",
                           "set GEMINI_API_KEY or ANTHROPIC_API_KEY (or run `ant auth login`), or use --prompt-only")
    provider = fx.resolve_provider(args.provider)
    model = args.model or os.environ.get("KEVLENS_MODEL") or fx.default_model(provider)
    reply = fx.call_model(prompt, model, provider)
    diagnosis, patch = fx.split_reply(reply)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    (out / "kevlens-fix.md").write_text(
        f"# kevlens fix\n\nModel: {model} ({provider}). Evidence: {args.trace}. Source: {args.source}.\n"
        "The model proposes; the contract decides. Rebuild, rerun and `kevlens check` to find out.\n\n"
        + diagnosis + "\n", encoding="utf-8")
    print(diagnosis)
    if patch is None:
        print("\nkevlens: the model gave no patch (see kevlens-fix.md)")
        return EXIT_FAIL
    (out / "kevlens-fix.patch").write_text(patch, encoding="utf-8")
    print(f"\nWrote {out / 'kevlens-fix.md'} and {out / 'kevlens-fix.patch'}. Nothing was applied.")
    print(f"Try it: patch --dry-run {args.source} {out / 'kevlens-fix.patch'}")
    return EXIT_PASS


def cmd_mcp(args) -> int:
    from .mcp_server import serve

    serve()
    return EXIT_PASS


def _utf8_if_needed() -> None:
    """Windows encodes piped output with the ANSI code page, which has no
    check marks: printing a verdict would raise UnicodeEncodeError and exit 1,
    the same code as a failed contract. Write UTF-8 in that case."""
    for stream in (sys.stdout, sys.stderr):
        try:
            "\u2713\u2717\u2192\u00b5".encode(stream.encoding or "ascii")
        except (UnicodeEncodeError, LookupError):
            if hasattr(stream, "reconfigure"):
                stream.reconfigure(encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    _utf8_if_needed()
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
    except OSError as e:    # unwritable output, port in use, no ssh: not a failed contract (exit 1)
        print(f"kevlens: error: {e}", file=sys.stderr)
        return EXIT_USAGE
    except KeyboardInterrupt:
        return 130
