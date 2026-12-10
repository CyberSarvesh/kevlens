#!/bin/sh
# Scenario 7: catch a timing regression between two builds.
#
#   scenarios/07-regression/regress.sh USER@HOST [ssh options for kevlens run...]
#
# Captures the healthy loop twice on the target with kevlens run, once as
# the baseline (BASE_UNITS of work per period, default 4000, ~300 us on our
# QEMU target) and once as the candidate (CANDIDATE_UNITS, default 6000: a
# "slower build"), then the baseline again as a control run, and compares
# them with kevlens diff --control. Exit status is kevlens diff's: 0 no
# regression, 1 regression, 2/3 usage or trace errors.
#
# Order matters: base, candidate, base again. Slow drift of the target
# (another workload starting on the QEMU host, thermal throttling) then
# shows up between the two base runs and is not blamed on the candidate.
#
# The work is a fixed number of units (-u), not calibrated per run (-w):
# calibration differs by several percent between runs of the same binary,
# which is a real change in work that diff would rightly report.
#
# Set CANDIDATE_UNITS=4000 to see the same build compared with itself.
# SPDX-License-Identifier: MIT
set -eu

[ $# -ge 1 ] || { echo "usage: $0 USER@HOST [kevlens run options...]" >&2; exit 64; }
target=$1
shift
here=$(cd "$(dirname "$0")" && pwd)
root=$(cd "$here/../.." && pwd)
bin=$root/target/build/x86_64
out=${OUT:-$root/captures/regression}
base_units=${BASE_UNITS:-4000}
cand_units=${CANDIDATE_UNITS:-6000}
contract=$here/kevlens.yaml

[ -x "$bin/healthy_loop" ] || { echo "build the target first: make -C target" >&2; exit 2; }
rm -rf "$out/base" "$out/candidate" "$out/control"

capture() {
    # $1: output directory, rest: healthy_loop arguments
    dir=$1
    shift
    rc=0
    kevlens run -t "$target" "$@" -s 6 --upload "$bin/healthy_loop" --out "$dir" -c "$contract" -q \
        -- ./healthy_loop -n 2000 $LOOP_ARGS || rc=$?
    # 1 (contract failed) is still a usable trace; 2 and 3 are not.
    if [ "$rc" -gt 1 ]; then
        echo "regress.sh: capture into $dir is unusable (kevlens run exit $rc); nothing compared" >&2
        exit "$rc"
    fi
}

LOOP_ARGS="-u $base_units"
capture "$out/base" "$@"
LOOP_ARGS="-u $cand_units"
capture "$out/candidate" "$@"
LOOP_ARGS="-u $base_units"
capture "$out/control" "$@"

base=$(ls "$out"/base/*.jsonl)
cand=$(ls "$out"/candidate/*.jsonl)
ctrl=$(ls "$out"/control/*.jsonl)
exec kevlens diff "$base" "$cand" --control "$ctrl" -c "$contract" --json "$out/diff.json"
