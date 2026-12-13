#!/usr/bin/env bash
# Full single-branch clones of every project in a sample CSV.
# Usage: mining/clone_projects.sh <sample_csv> <clones_dir>
# Clones go to <clones_dir>/<org>__<project>. Never blobless: `git log -S` on a
# partial clone fetches blobs one by one and is extremely slow.
# Breaking commits missing from the default branch are fetched from pull/<N>/head.
set -u
sample=$1; dest=$2; mkdir -p "$dest"
list=$(mktemp); trap 'rm -f "$list"' EXIT   # private list, so parallel runs don't collide
python3 - "$sample" <<'PY' | sort -u > "$list"
import csv, sys
for r in csv.DictReader(open(sys.argv[1])):
    print(r["org"], r["project"])
PY
while read -r org proj; do
  d="$dest/${org}__${proj}"
  if [ -d "$d/.git" ]; then echo "skip $org/$proj"; continue; fi
  echo "clone $org/$proj"
  GIT_TERMINAL_PROMPT=0 git clone -q --single-branch "https://github.com/$org/$proj.git" "$d" \
    || { echo "FAILED $org/$proj"; rm -rf "$d"; }
done < "$list"
# make sure each breaking commit is present
python3 - "$sample" <<'PY' | while read -r org proj commit pr; do
import csv, sys
for r in csv.DictReader(open(sys.argv[1])):
    print(r["org"], r["project"], r["case"], r["pr_url"].rstrip("/").split("/")[-1])
PY
  d="$dest/${org}__${proj}"; [ -d "$d/.git" ] || continue
  git -C "$d" cat-file -e "$commit^{commit}" 2>/dev/null && continue
  GIT_TERMINAL_PROMPT=0 git -C "$d" fetch -q origin "pull/$pr/head:pr$pr" 2>/dev/null \
    && echo "fetched pr$pr for $org/$proj" || echo "MISSING $commit ($org/$proj pr$pr)"
done
