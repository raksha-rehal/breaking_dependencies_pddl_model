#!/usr/bin/env bash
# Re-check agent runs whose rebuild did not pass, in a native (host-CPU) copy of the BUMP image.
# Under Rosetta (amd64 emulation on Apple Silicon) many test suites ran past the 30-min limit, so
# "timeout" says nothing about the agent's fix. Here the same agent result (after/) is rebuilt
# natively, with the same command as run_pilot.sh. If that does not pass, the BUMP "-pre" project
# (before the update) is built natively as a control: pre-passes => the agent's fix really fails.
#
# Usage: bash agents/native_recheck.sh <out_dir> [<limit_min>=30] [<parallel>=2]
#   <out_dir>: the run_pilot.sh output (needs results.csv and <case>/r<k>/after/)
# Output: <out_dir>/native_recheck.csv
#   case,run,native_rebuild,native_rebuild_s,native_control,native_control_s
#   (pass / fail / timeout; control pre-passes / pre-fails / pre-timeout, empty if the rebuild passed)
# Logs: <case>/r<k>/native_rebuild.log, <case>/native_control.log
# Environment: CLEANUP=1 deletes the case's images afterwards (0 keeps them).
set -u
OUT=$(cd "$1" && pwd); LIMIT=${2:-30}; P=${3:-2}; CLEANUP=${CLEANUP:-1}
HERE=$(cd "$(dirname "$0")" && pwd)
IMG=ghcr.io/chains-project/breaking-updates
AMD=linux/amd64
SECS=$(( LIMIT * 60 + 60 ))
CTX="$OUT/.ctx-native"; mkdir -p "$CTX"; cp "$HERE/Dockerfile.native" "$CTX/Dockerfile"
say() { printf "%s  %-10s %s\n" "$(date +%H:%M:%S)" "$1" "$2"; }

# limited <secs> <container-name> <docker run args...>: kill the container from the host after <secs>
limited() {
  local secs=$1 cname=$2; shift 2
  docker rm -f "$cname" >/dev/null 2>&1
  docker run --name "$cname" "$@" & local pid=$!
  ( sleep "$secs"; docker kill "$cname" >/dev/null 2>&1 ) & local wd=$!
  wait $pid; local rc=$?
  kill $wd 2>/dev/null; pkill -P $wd sleep 2>/dev/null
  docker rm -f "$cname" >/dev/null 2>&1
  return $rc
}
verdict() { if [ "$1" -eq 0 ]; then echo pass; elif [ "$1" -eq 137 ] || [ "$1" -eq 124 ] || [ "$2" -ge $(( LIMIT * 60 )) ]; then echo timeout; else echo fail; fi; }

native_image() {  # native_image <bump image> <tag>  -> builds tag, prints workdir
  local src=$1 tag=$2 wd m2
  docker pull -q --platform $AMD "$src" >/dev/null || return 1
  wd=$(docker image inspect "$src" --format '{{.Config.WorkingDir}}')
  m2=$(docker run --rm --platform $AMD --entrypoint sh "$src" -c 'ls -d "$HOME/.m2" /root/.m2 2>/dev/null | head -1')
  docker build -q -t "$tag" --build-arg BASE="$src" --build-arg WD="$wd" --build-arg M2="${m2:-/root/.m2}" "$CTX" >/dev/null || return 1
  echo "$wd"
}

check() {  # check <case> <run>
  local c=$1 k=$2 d="$OUT/$1/r$2" s rc rb rbs ctl="" cts=""
  local tag="bump-native:${c:0:12}" ptag="bump-native:${c:0:12}-pre"
  [ -d "$d/after" ] || { say "${c:0:10}" "no after/ folder, skipped"; echo "$c,$k,missing,,," > "$d/native.result"; return; }
  say "${c:0:10}" "building native image"
  local wd; wd=$(native_image "$IMG:$c-breaking" "$tag") || { say "${c:0:10}" "image build failed"; echo "$c,$k,image-error,,," > "$d/native.result"; return; }
  say "${c:0:10}" "native rebuild of the agent's result (limit $LIMIT min)"
  s=$(date +%s)
  limited $SECS "native-${c:0:12}-r$k" --rm -v "$d/after:/mnt/after:ro" "$tag" sh -c \
    "rm -rf '$wd' && cp -a /mnt/after '$wd' && cd '$wd' && mvn clean test -B -Dsurefire.timeout=1200" > "$d/native_rebuild.log" 2>&1
  rc=$?; rbs=$(( $(date +%s) - s )); rb=$(verdict $rc $rbs)
  say "${c:0:10}" "rebuild $rb (${rbs}s)"
  if [ "$rb" != pass ]; then
    say "${c:0:10}" "native control build of the pre-update project"
    native_image "$IMG:$c-pre" "$ptag" >/dev/null || { ctl=image-error; }
    if [ -z "$ctl" ]; then
      s=$(date +%s)
      limited $SECS "nativepre-${c:0:12}" --rm "$ptag" sh -c "mvn clean test -B -Dsurefire.timeout=1200" > "$OUT/$c/native_control.log" 2>&1
      rc=$?; cts=$(( $(date +%s) - s )); ctl=pre-$(verdict $rc $cts | sed 's/pass/passes/; s/fail$/fails/')
    fi
    say "${c:0:10}" "control $ctl"
  fi
  echo "$c,$k,$rb,$rbs,$ctl,$cts" > "$d/native.result"
  if [ "$CLEANUP" = 1 ]; then
    docker rmi -f "$tag" "$ptag" "$IMG:$c-breaking" "$IMG:$c-pre" >/dev/null 2>&1
  fi
}

TODO=$(python3 - "$OUT/results.csv" <<'PY'
import csv, sys
for r in csv.DictReader(open(sys.argv[1])):
    if r["rebuild"] != "pass":
        print(r["case"], r["run"])
PY
)
N=$(printf "%s\n" "$TODO" | grep -c .)
echo "native re-check: $N runs, $P at a time, limit $LIMIT min per build (finished ones are skipped)"
T0=$(date +%s)
while read -r c k; do
  [ -z "$c" ] && continue
  [ -f "$OUT/$c/r$k/native.result" ] && continue
  while [ "$(jobs -rp | wc -l | tr -d ' ')" -ge "$P" ]; do sleep 5; done
  check "$c" "$k" < /dev/null &
done <<EOF
$TODO
EOF
wait
echo "case,run,native_rebuild,native_rebuild_s,native_control,native_control_s" > "$OUT/native_recheck.csv"
cat "$OUT"/*/r*/native.result >> "$OUT/native_recheck.csv" 2>/dev/null
echo "DONE in $(( ($(date +%s) - T0) / 60 )) min: $(cut -d, -f3 "$OUT/native_recheck.csv" | tail -n +2 | sort | uniq -c | tr '\n' ' ')"
echo "results: $OUT/native_recheck.csv"
