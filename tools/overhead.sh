#!/bin/sh
# Measure the cost of the kevlens.h calls on a QNX target over SSH, in three
# conditions: compiled out (KEVLENS_DISABLE), instrumented with no trace being
# recorded, and instrumented while tracelogger records. Then check that the
# recorded trace really holds every event (no drops), so the third number is
# the cost of recording and not of losing events.
#
#   make -C target                      # builds overhead and overhead-off
#   tools/overhead.sh user@host [ssh options...]   (ARCH=aarch64le for a Pi)
set -e
[ $# -ge 1 ] || { sed -n '2,10s/^# \{0,1\}//p' "$0" >&2; exit 64; }
target=$1; shift
here=$(cd "$(dirname "$0")/.." && pwd)
build=$here/target/build/${ARCH:-x86_64}
dir=/data/kevlens
n=1000 r=30

remote() { ssh "$@" "$target" "$cmd"; }
cmd="mkdir -p $dir"; remote "$@"
for f in overhead overhead-off kevlens-export; do
    cmd="cat > $dir/$f && chmod +x $dir/$f"; remote "$@" < "$build/$f"
done

for label in compiled-out:overhead-off "no-tracing:overhead"; do
    echo "== ${label%%:*}"
    cmd="$dir/${label#*:} -n $n -r $r"; remote "$@"
done

echo "== tracing"
# The trace goes to RAM (D-012); 60 batches x 2,000 events plus pauses fit well
# inside 4 s, and 500 cold samples add about 1.5 s. tracelogger runs for the whole benchmark.
cmd="cd /dev/shmem && rm -f ovh.kev && (tracelogger -w -s 7 -f ovh.kev >/dev/null 2>&1 &) && sleep 1 && \
$dir/overhead -n $n -r $r && sleep 6 && $dir/kevlens-export -o ovh.jsonl ovh.kev 2>ovh.log; cat ovh.log; \
echo begin=\$(grep -c '\"k\":\"kl_b\"' ovh.jsonl) end=\$(grep -c '\"k\":\"kl_e\"' ovh.jsonl) release=\$(grep -c '\"k\":\"kl_r\"' ovh.jsonl); \
rm -f ovh.kev ovh.jsonl ovh.log"
remote "$@"
echo "expected begin=$((n * r + 500)) end=$((n * r + 500)) release=$((n * r))"
