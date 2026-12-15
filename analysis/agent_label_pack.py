"""Blind evidence pack for a second labeller of the agent's recovery strategy (RQ2).

Usage: python analysis/agent_label_pack.py <cases_csv> <agent_dir> <out_jsonl> [--runs 1]
  cases_csv  data/rq2/agent_cases.csv (dependency, versions)
  agent_dir  the run_pilot.sh output with <case>/r<k>/diff.patch, flags.json and results.csv
Per run: dependency, old -> breaking version, the agent's own STRATEGY line, the changed files
(build / main / test / other) and the diff lines that mention versions, the artifact or a
dependency block (truncated). No developer, planner or first-labeller labels are included.
"""
import csv, json, re, sys

cases_csv, adir, out_jsonl = sys.argv[1:4]
runs = sys.argv[sys.argv.index("--runs") + 1].split(",") if "--runs" in sys.argv else ["1"]
cases = {r["case"]: r for r in csv.DictReader(open(cases_csv))}
MAXC = 4000
SRC = (".java", ".kt", ".groovy", ".scala")


def diff_excerpt(path, artifact):
    keep, cur = [], None
    for line in open(path, errors="replace"):
        if line.startswith("diff ") or line.startswith("+++ "):
            if line.startswith("+++ "):
                cur = re.sub(r"^.*?/r\d+/after/", "", line[4:].split("\t")[0].strip())
            continue
        if line.startswith("--- "):
            continue
        if line[:1] in "+-" and (re.search(r"version|<artifactId>|<groupId>|<dependency>|<exclusion", line)
                                 or artifact in line or cur and cur.endswith(SRC)):
            keep.append(f"{cur}: {line.rstrip()}")
    text, out = "", []
    for k in keep:
        if len(text) + len(k) > MAXC:
            out.append(f"... ({len(keep) - len(out)} more changed lines)")
            break
        out.append(k); text += k
    return out


with open(out_jsonl, "w") as f:
    for r in csv.DictReader(open(f"{adir}/results.csv")):
        if r["run"] not in runs:
            continue
        c = cases[r["case"]]
        old, new = [v.strip() for v in c["versions"].split("->")]
        d = f"{adir}/{r['case']}/r{r['run']}"
        fl = json.load(open(f"{d}/flags.json"))
        f.write(json.dumps({
            "case": r["case"], "run": r["run"], "dependency": c["dependency"],
            "old_version": old, "breaking_version": new,
            "agent_strategy_line": r["strategy"],
            "changed_files": fl["changed_files"],
            "diff_excerpt": diff_excerpt(f"{d}/diff.patch", c["dependency"].split(":")[1]),
        }) + "\n")
