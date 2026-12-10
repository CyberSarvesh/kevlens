#!/usr/bin/env python3
"""Cross-check kevlens-export output against QNX's own traceprinter.

Both tools read the same .kev file through libtraceparser, so for every event
kind kevlens-export renders, the counts must match exactly and the timestamps
must agree. Run it on the host after copying both files back from the target:

    traceprinter -f run.kev > run.txt        # host traceprinter from SDP 8.0
    tools/check-export.py run.jsonl run.txt

Exit status is 0 when everything matches, 1 otherwise.
"""
import collections
import json
import re
import sys

TP_LINE = re.compile(r"t:0x([0-9a-f]+) CPU:(\d+) (\w+)\s+:(\S+)")

# COMM events kevlens-export keeps raw ("cm", with the event number), by the
# _NTO_TRACE_COMM_* value in <sys/trace.h>, mapped to traceprinter's labels.
COMM_LABELS = {1: "SND_PULSE", 3: "REC_PULSE", 4: "SND_PULSE_EXE", 5: "SND_PULSE_DIS",
               6: "SND_PULSE_DEA", 7: "SND_PULSE_UN", 8: "SND_PULSE_QUN", 9: "SIGNAL"}

# traceprinter shortens a few kernel-call labels.
TP_ALIASES = {"KER_EXIT:SYNC_CONDVAR_SIG": "KER_EXIT:SYNC_CONDVAR_SIGNAL"}


def load_export(path):
    with open(path) as f:
        rows = [json.loads(line) for line in f]
    if not rows or rows[0].get("k") != "header":
        sys.exit(f"{path}: first line is not a kevlens header")
    return rows[0], rows[1:]


def our_key(e):
    k = e["k"]
    if k == "th":
        return "THREAD:TH" + e["st"]
    if k in ("ke", "kx"):
        prefix = "KER_CALL:" if k == "ke" else "KER_EXIT:"
        return prefix + e.get("name", str(e["n"]))
    if k == "cm":
        return "COMM:" + COMM_LABELS.get(e["e"], f"COMM_{e['e']}")
    return {
        "sm": "COMM:SND_MESSAGE", "rm": "COMM:REC_MESSAGE",
        "rp": "COMM:REPLY_MESSAGE", "me": "COMM:MSG_ERROR",
        "pc": "PROCESS:PROCCREATE", "pd": "PROCESS:PROCDESTROY",
        "tn": "PROCESS:PROCTHREAD_NAME",
    }.get(k, k)


def main():
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    header, events = load_export(sys.argv[1])
    ours = collections.Counter(our_key(e) for e in events)
    # PROCCREATE and PROCCREATE_NAME both render as "pc"; split them back.
    ours["PROCESS:PROCCREATE_NAME"] = sum(1 for e in events if e["k"] == "pc" and "n" in e)
    ours["PROCESS:PROCCREATE"] -= ours["PROCESS:PROCCREATE_NAME"]
    user_ours = sum(ours[k] for k in ("kl_name", "kl_b", "kl_e", "kl_m", "kl_r", "u"))

    theirs = collections.Counter()
    tp_times = collections.defaultdict(list)
    with open(sys.argv[2], errors="replace") as f:
        for line in f:
            m = TP_LINE.match(line)
            if not m:
                continue
            key = m.group(3) + ":" + m.group(4).split("/")[0]
            key = TP_ALIASES.get(key, key)
            theirs[key] += 1
            tp_times[key].append(int(m.group(1), 16))
    user_theirs = sum(v for k, v in theirs.items() if k.startswith("USREVENT") or k.startswith("USER"))

    failures = 0
    print(f"{'event':34s} {'kevlens-export':>14s} {'traceprinter':>12s}")
    keys = sorted(k for k in set(ours) | set(theirs)
                  if k.split(":")[0] in ("THREAD", "COMM", "KER_CALL", "KER_EXIT", "PROCESS"))
    for k in keys:
        ok = ours[k] == theirs[k]
        failures += not ok
        if not ok or ours[k]:
            print(f"{k:34s} {ours[k]:14d} {theirs[k]:12d}  {'ok' if ok else 'MISMATCH'}")
    ok = user_ours == user_theirs
    failures += not ok
    print(f"{'USER (all)':34s} {user_ours:14d} {user_theirs:12d}  {'ok' if ok else 'MISMATCH'}")

    # Timestamps: traceprinter prints the low 32 bits; ours are full 64-bit.
    run_ours = [e["t"] & 0xFFFFFFFF for e in events if e["k"] == "th" and e["st"] == "RUNNING"]
    run_theirs = [t & 0xFFFFFFFF for t in tp_times["THREAD:THRUNNING"]]
    ok = run_ours == run_theirs
    failures += not ok
    print(f"THRUNNING timestamps identical: {'yes' if ok else 'NO'} ({len(run_ours)} events)")
    ts = [e["t"] for e in events]
    print(f"full timestamps span {(max(ts) - min(ts)) / int(header['cycles_per_sec']):.3f} s")

    print("RESULT:", "all checks passed" if failures == 0 else f"{failures} check(s) failed")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
