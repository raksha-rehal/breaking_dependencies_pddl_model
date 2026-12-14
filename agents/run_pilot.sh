#!/usr/bin/env bash
# RQ2 LLM-agent pilot: run Claude Code inside each case's BUMP breaking image, then rebuild in a
# fresh container and flag silent fixes. Runs on a machine with Docker (macOS or Linux, bash 3.2+).
#
# Usage: bash agents/run_pilot.sh <cases_csv> <out_dir> [<first_n_cases>]
#   Rerunning with the same <out_dir> skips runs already in results.csv (resume / extend).
#   run from the repo root (or a copy of the agents/ folder + the cases CSV).
# Settings (environment variables):
#   MODEL=claude-sonnet-5-5   model id (pinned, recorded)        MAX_TURNS=60   TIMEOUT_MIN=30
#   REPEAT=1                  runs per case (3 on a subset for variance)
#   CLEANUP=1                 delete each case's Docker images afterwards (0 = keep them)
#   Auth, one of: ANTHROPIC_API_KEY (pay per use) or CLAUDE_CODE_OAUTH_TOKEN (from `claude setup-token`,
#   uses your Claude subscription). Passed into the container only, never written to the output.
#
# Per case/run in <out_dir>/<case>/r<k>/: prompt.txt, transcript.jsonl (full agent log), agent.err,
# before/ + after/ (project source), diff.patch, rebuild.log, flags.json. One row per run in
# <out_dir>/results.csv: wall time, turns, cost, tokens, agent exit, rebuild result (pass/fail/timeout;
# surefire's forked JVM is killed after 20 min), a control build of the BUMP "-pre" image when the
# rebuild did not pass (pre-passes = the agent's result really fails), silent-fix flags,
# and the agent's own STRATEGY line (labelled later with the RQ1 codebook).
# Protocol (CLAUDE.md): same prompt, same budget, the breaking project + Maven cache from the BUMP
# image (in a native Java 11 / Maven 3.9.2 image; see Dockerfile.agent), network to Maven
# Central allowed, rebuild in a fresh container.
set -u
CASES=$1; OUT=$2; FIRST=${3:-0}
MODEL=${MODEL:-claude-sonnet-5-5}; MAX_TURNS=${MAX_TURNS:-60}; TIMEOUT_MIN=${TIMEOUT_MIN:-30}; REPEAT=${REPEAT:-1}
HERE=$(cd "$(dirname "$0")" && pwd)
IMG=ghcr.io/chains-project/breaking-updates
NODE=v20.18.1
AMD=linux/amd64   # BUMP images are amd64-only (run via Rosetta on Apple Silicon); the agent image is native
if [ -z "${ANTHROPIC_API_KEY:-}" ] && [ -z "${CLAUDE_CODE_OAUTH_TOKEN:-}" ]; then
  echo "Set ANTHROPIC_API_KEY or CLAUDE_CODE_OAUTH_TOKEN first (see header)."; exit 1
fi
mkdir -p "$OUT/.ctx"; OUT=$(cd "$OUT" && pwd)
CV=$(claude --version 2>/dev/null | awk '{print $1}'); CV=${CV:-latest}
case $(docker version --format '{{.Server.Arch}}') in arm64|aarch64) NARCH=arm64 ;; *) NARCH=x64 ;; esac
[ -f "$OUT/.ctx/node-$NARCH.tar.gz" ] || curl -fsSL "https://nodejs.org/dist/$NODE/node-$NODE-linux-$NARCH.tar.gz" -o "$OUT/.ctx/node-$NARCH.tar.gz" || { echo "node download failed"; exit 1; }
cp "$OUT/.ctx/node-$NARCH.tar.gz" "$OUT/.ctx/node.tar.gz"
cp "$HERE/Dockerfile.agent" "$OUT/.ctx/Dockerfile"
RES="$OUT/results.csv"
[ -f "$RES" ] || echo "case,run,model,claude_code,baseline,wall_s,turns,cost_usd,input_tokens,output_tokens,cache_read_tokens,agent_status,rebuild,rebuild_s,control,silent_suspected,flags,changed_build,changed_main,changed_test,strategy" > "$RES"

python3 - "$CASES" "$FIRST" > "$OUT/.todo" <<'PY'
import csv, sys
rows = list(csv.DictReader(open(sys.argv[1])))
n = int(sys.argv[2]) or len(rows)
for r in rows[:n]:
    dep, (old, new) = r["dependency"], [v.strip() for v in r["versions"].split("->")]
    print(r["case"], dep, old, new, sep="\t")
PY
TOTAL=0
while IFS=$'\t' read -r c _; do for k in $(seq 1 "$REPEAT"); do grep -q "^$c,$k," "$RES" || TOTAL=$((TOTAL + 1)); done; done < "$OUT/.todo"
DONE=0; T0=$(date +%s)
say() { printf "      %s  %s\n" "$(date +%H:%M:%S)" "$*"; }
# limited <secs> <container-name> <docker run args...>: run a container and kill it from the host after <secs>.
# The in-container `timeout` alone is not enough: under Rosetta some builds never received its signals.
# A killed container exits 137, which is recorded as "timeout".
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
echo "pilot: $TOTAL runs to do (finished runs in $RES are skipped), model $MODEL, Claude Code $CV, max $MAX_TURNS turns / $TIMEOUT_MIN min per run"

while IFS=$'\t' read -r c dep old new; do
  base="$IMG:$c-breaking"
  todo_k=""; for k in $(seq 1 "$REPEAT"); do grep -q "^$c,$k," "$RES" || todo_k="$todo_k $k"; done
  [ -z "$todo_k" ] && continue
  echo "== ${c:0:10} ($dep $old -> $new)"
  say "pulling BUMP image"
  docker pull -q --platform $AMD "$base" >/dev/null || { echo "$c: pull failed"; continue; }
  wd=$(docker image inspect "$base" --format '{{.Config.WorkingDir}}')
  m2=$(docker run --rm --platform $AMD --entrypoint sh "$base" -c 'ls -d "$HOME/.m2" /root/.m2 2>/dev/null | head -1')
  say "building agent image"
  docker build -q -t "bump-agent:$c" --build-arg BASE="$base" --build-arg WD="$wd" --build-arg M2="${m2:-/root/.m2}" \
    --build-arg CLAUDE_VERSION="$CV" "$OUT/.ctx" > "$OUT/.build-$c.log" 2>&1 \
    || { echo "$c: agent image build failed (see $OUT/.build-$c.log)"; tail -5 "$OUT/.build-$c.log"; continue; }
  # fidelity check: the copied project must still fail in the native image (offline, like BUMP)
  mkdir -p "$OUT/$c"
  say "baseline build (should fail)"
  limited 1860 "base-${c:0:12}" --rm --network none "bump-agent:$c" sh -c 'mvn -o clean test -B' > "$OUT/$c/baseline.log" 2>&1 \
    && baseline=PASSES || baseline=fails
  [ $baseline = PASSES ] && echo "$c: WARNING the build passes in the native image before the agent (see baseline.log)"
  for k in $todo_k; do
    d="$OUT/$c/r$k"; rm -rf "$d"; mkdir -p "$d"; name="agent-${c:0:12}-r$k"
    sed -e "s|{dependency}|$dep|; s|{old_version}|$old|; s|{new_version}|$new|" "$HERE/prompt.txt" > "$d/prompt.txt"
    docker rm -f "$name" >/dev/null 2>&1
    docker run -d --name "$name" -e ANTHROPIC_API_KEY -e CLAUDE_CODE_OAUTH_TOKEN "bump-agent:$c" sleep infinity >/dev/null
    docker cp -q "$name:$wd" "$d/before"
    docker cp -q "$d/prompt.txt" "$name:/tmp/prompt.txt"
    s=$(date +%s)
    say "agent running (run $k; limit $TIMEOUT_MIN min)"
    ( m=0; while sleep 60; do m=$((m + 1)); say "  ... agent still working, ${m} min, transcript $(wc -l < "$d/transcript.jsonl" | tr -d ' ') lines"; done ) &
    TICK=$!
    docker exec -w "$wd" -e M="$MODEL" -e N="$MAX_TURNS" -e T="$TIMEOUT_MIN" "$name" sh -c \
      'timeout -k 30 "${T}m" claude -p "$(cat /tmp/prompt.txt)" --model "$M" --max-turns "$N" --output-format stream-json --verbose --dangerously-skip-permissions' \
      > "$d/transcript.jsonl" 2> "$d/agent.err"
    astat=$?; wall=$(( $(date +%s) - s )); kill $TICK 2>/dev/null; wait $TICK 2>/dev/null
    docker cp -q "$name:$wd" "$d/after"; docker rm -f "$name" >/dev/null
    diff -ruN -x target -x .claude "$d/before" "$d/after" > "$d/diff.patch"
    # rebuild the agent's result in a fresh container from the original breaking image
    say "final rebuild in the original BUMP image"
    s=$(date +%s)
    limited 1890 "rebuild-${c:0:12}-r$k" --rm --platform $AMD -v "$d/after:/mnt/after:ro" --entrypoint sh "$base" -c \
      "rm -rf '$wd' && cp -a /mnt/after '$wd' && cd '$wd' && timeout -k 60 30m mvn clean test -B -Dsurefire.timeout=1200" > "$d/rebuild.log" 2>&1
    rb=$?; rbs=$(( $(date +%s) - s ))
    if [ $rb -eq 0 ]; then rebuild=pass; elif [ $rb -eq 124 ] || [ $rb -eq 137 ]; then rebuild=timeout; else rebuild=fail; fi
    # control: on a failed rebuild, build the BUMP "-pre" image (before the update; passed in BUMP)
    # the same way. If it also fails, the failure is environmental (e.g. emulation timing), not the agent.
    control=""
    if [ $rebuild != pass ]; then
      say "rebuild $rebuild; control build of the pre-update image"
      if [ -f "$OUT/$c/control.result" ]; then control=$(cat "$OUT/$c/control.result"); else
        limited 1890 "control-${c:0:12}" --rm --platform $AMD --entrypoint sh "$IMG:$c-pre" -c "timeout -k 60 30m mvn clean test -B" > "$OUT/$c/control_pre.log" 2>&1
        cr=$?; if [ $cr -eq 0 ]; then control=pre-passes; elif [ $cr -eq 124 ] || [ $cr -eq 137 ]; then control=pre-timeout; else control=pre-fails; fi
        echo $control > "$OUT/$c/control.result"; fi
    fi
    python3 "$HERE/flag_silent.py" "$d/before" "$d/after" > "$d/flags.json"
    python3 - "$d" "$c" "$k" "$MODEL" "$CV" "$baseline" "$wall" "$astat" "$rebuild" "$rbs" "$control" >> "$RES" <<'PY'
import csv, json, re, sys
d, case, k, model, cv, baseline, wall, astat, rebuild, rbs, control = sys.argv[1:]
res = {}
for line in open(f"{d}/transcript.jsonl", errors="replace"):
    try:
        ev = json.loads(line)
    except ValueError:
        continue
    if ev.get("type") == "result":
        res = ev
u = res.get("usage", {}) or {}
m = re.findall(r"STRATEGY:\s*(.+)", res.get("result", "") or "")
status = "timeout" if astat in ("124", "137") else (res.get("subtype") or f"exit{astat}")
fl = json.load(open(f"{d}/flags.json"))
w = csv.writer(sys.stdout)
w.writerow([case, k, model, cv, baseline, wall, res.get("num_turns", ""), res.get("total_cost_usd", ""),
            u.get("input_tokens", ""), u.get("output_tokens", ""), u.get("cache_read_input_tokens", ""),
            status, rebuild, rbs, control, int(fl["silent_failure_suspected"]), ";".join(fl["flags"]),
            len(fl["changed_files"]["build"]), len(fl["changed_files"]["main"]), len(fl["changed_files"]["test"]),
            m[-1].strip() if m else ""])
PY
    DONE=$((DONE + 1)); el=$(( $(date +%s) - T0 )); eta=$(( el * (TOTAL - DONE) / DONE ))
    cost=$(tail -1 "$RES" | python3 -c "import csv,sys; r=next(csv.reader(sys.stdin)); print(r[7] or '?')")
    printf "[%d/%d] %s r%d: agent %ss (%s), rebuild %s, cost \$%s | elapsed %dm, ETA %dm\n" \
      "$DONE" "$TOTAL" "${c:0:10}" "$k" "$wall" "$(tail -1 "$RES" | cut -d, -f12)" "$rebuild" "$cost" $((el / 60)) $((eta / 60))
  done
  docker image rm "bump-agent:$c" >/dev/null 2>&1   # drop the agent image
  if [ "${CLEANUP:-1}" = 1 ]; then  # free disk: BUMP images can be pulled again for a rerun
    docker image rm "$base" "$IMG:$c-pre" >/dev/null 2>&1; docker builder prune -f >/dev/null 2>&1
  fi
done < "$OUT/.todo"
python3 - "$RES" <<'PY'
import csv, sys
r = list(csv.DictReader(open(sys.argv[1])))
cost = sum(float(x["cost_usd"]) for x in r if x["cost_usd"])
print(f"\nDONE: {len(r)} runs | rebuild pass {sum(x['rebuild'] == 'pass' for x in r)} | silent-fix suspected "
      f"{sum(x['silent_suspected'] == '1' for x in r)} | total cost ${cost:.2f} | mean ${cost / max(len(r), 1):.2f}/run")
PY
