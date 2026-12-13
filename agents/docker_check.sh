#!/usr/bin/env bash
# Readiness check for RQ2 agent runs and rebuild checks, to run on the lab server (where Docker is).
# Usage: bash agents/docker_check.sh [<out_log>] [<case_sha> ...]
#
# Pulls the BUMP "-breaking" image for each case from ghcr.io (no 250 GB Zenodo download),
# reads how the image runs, rebuilds the project inside it (expected: FAIL, it's the breaking
# commit), checks Maven Central is reachable from a container, and checks the tools needed to
# run agents. Changes nothing except pulling the images and starting throwaway containers
# (--rm). Prints a summary at the end; send that (or the log file) back to Claude.
# Works on Linux and macOS (Docker Desktop; Apple Silicon via Rosetta).
# Defaults: two small pilot cases, one compilation failure and one test failure.
set -u
OUT=${1:-docker_check_$(date +%Y%m%d_%H%M%S).log}; shift || true
CASES=("$@")
[ ${#CASES[@]} -eq 0 ] && CASES=(5fcd0c3ad7727850c47602b17530dc355e5bd097 f61b113c1493d02611bc5cdc9a80e8af0abf2035)
IMG=ghcr.io/chains-project/breaking-updates
# BUMP images are linux/amd64 only; on Apple Silicon run them through Rosetta emulation
export DOCKER_DEFAULT_PLATFORM=${DOCKER_DEFAULT_PLATFORM:-linux/amd64}
exec > >(tee "$OUT") 2>&1
summary=()
note() { summary+=("$1"); echo ">>> $1"; }

echo "== host"; date; uname -a; (nproc || sysctl -n hw.ncpu) 2>/dev/null; df -h / 2>/dev/null
echo "== docker"
if ! docker version --format '{{.Server.Version}}' >/dev/null 2>&1; then
  note "DOCKER: not usable by this user ($(docker version 2>&1 | tail -1))"
else
  note "DOCKER: server $(docker version --format '{{.Server.Version}}')"
  docker info 2>/dev/null | grep -E "Docker Root Dir|Storage Driver|CPUs|Total Memory|Operating System"
  note "EMULATION: amd64 container reports $(docker run --rm alpine:3.20 uname -m 2>/dev/null || echo FAILED) (want x86_64)"
  docker system df 2>/dev/null
fi

echo "== network from a container (Maven Central)"
if docker run --rm curlimages/curl:8.10.1 -s -o /dev/null -w "%{http_code}" https://repo1.maven.org/maven2/ 2>/dev/null | grep -q 200; then
  note "NETWORK: containers reach Maven Central"
else
  note "NETWORK: containers can NOT reach Maven Central (or curl image not pullable)"
fi

for c in "${CASES[@]}"; do
  echo "== case $c"
  t0=$(date +%s)
  if ! docker pull -q "$IMG:$c-breaking"; then note "$c: pull FAILED"; continue; fi
  t1=$(date +%s)
  size=$(docker image inspect "$IMG:$c-breaking" --format '{{.Size}}' | awk '{printf "%.0f MB", $1/1e6}')
  docker image inspect "$IMG:$c-breaking" --format 'workdir={{.Config.WorkingDir}} entrypoint={{.Config.Entrypoint}} cmd={{.Config.Cmd}} user={{.Config.User}}'
  docker run --rm --entrypoint sh "$IMG:$c-breaking" -c 'echo "pwd=$(pwd)"; ls | head -20; java -version 2>&1 | head -1; mvn -v 2>&1 | head -1; ls ~/.m2 2>/dev/null | head -3; which git node npm python3 curl 2>/dev/null'
  # rebuild offline exactly as BUMP did (mvn clean test -B); expected to FAIL
  t2=$(date +%s)
  docker run --rm --network none --entrypoint sh "$IMG:$c-breaking" -c 'mvn -o clean test -B -q 2>&1 | tail -25' > "$OUT.$c.build" 2>&1
  t3=$(date +%s)
  tail -25 "$OUT.$c.build"
  if grep -q "BUILD FAILURE\|ERROR" "$OUT.$c.build"; then res="build FAILS as expected"; else res="build did NOT fail (check $OUT.$c.build)"; fi
  note "$c: image $size, pull $((t1 - t0)) s, offline rebuild $((t3 - t2)) s, $res"
done

echo "== agent tooling on the host"
for t in node npm claude gh copilot git python3; do printf "%-8s %s\n" "$t" "$(command -v $t || echo MISSING)"; done
node -v 2>/dev/null; claude --version 2>/dev/null
[ -n "${ANTHROPIC_API_KEY:-}" ] && note "ANTHROPIC_API_KEY: set" || note "ANTHROPIC_API_KEY: not set in this shell"

echo; echo "================ SUMMARY (send this back) ================"
printf '%s\n' "${summary[@]}"
echo "full log: $OUT"
