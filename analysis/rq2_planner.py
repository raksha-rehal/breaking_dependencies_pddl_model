"""RQ2/RQ3 summary of the planner runs: agreement, baseline, McNemar test, variants, mismatch causes.

Usage: python analysis/rq2_planner.py <rq2_dir> <out_json>

Reads from <rq2_dir> (data/rq2): planner_rq1.csv (main), planner_rest.csv (451, auto labels),
planner_rq1_window.csv (sensitivity: newer version within 90 days, uses hindsight),
planner_rq1_now.csv (newer version exists today: same version information as the agents) and variants/*.csv (cost-context variants). Writes <out_json>
and <rq2_dir>/planner_mismatches.csv (one row per RQ1 case where planner != developer).

Mismatch cause (automatic, on the model; see analysis/codebook.md):
  precondition-too-strict  the model forbids the developer's strategy
  missing-fact             allowed, but nothing in the case's facts favours it over the family's
                           most common strategy (the cost table picks the majority choice)
"""
import csv, glob, json, os, sys, collections
from scipy.stats import binomtest

STRATEGIES = ["keep-old-version", "wait-for-upstream-patch", "remove-dependency",
              "adopt-with-build-changes", "adopt-with-code-changes"]


def load(path):
    return [r for r in csv.DictReader(open(path)) if r["developer"] in STRATEGIES]


def summary(rows):
    n = len(rows)
    m = sum(int(r["match"]) for r in rows)
    b = sum(int(r["baseline_match"]) for r in rows)
    # McNemar (exact): cases where exactly one of planner / baseline is right
    only_p = sum(1 for r in rows if r["match"] == "1" and r["baseline_match"] == "0")
    only_b = sum(1 for r in rows if r["match"] == "0" and r["baseline_match"] == "1")
    p = binomtest(only_p, only_p + only_b).pvalue if only_p + only_b else 1.0
    return {"n": n, "planner_match": m, "planner_pct": round(100 * m / n, 1), "baseline_match": b,
            "baseline_pct": round(100 * b / n, 1), "developer_allowed": sum(int(r["applicable"]) for r in rows),
            "mcnemar": {"only_planner": only_p, "only_baseline": only_b, "p": round(p, 4)},
            "planner_choices": dict(collections.Counter(r["planner"] for r in rows))}


def main(d, out):
    res = {"main_rq1": summary(load(f"{d}/planner_rq1.csv")),
           "rest_451_auto_labels": summary(load(f"{d}/planner_rest.csv")),
           "rq1_window_newer_version_hindsight": summary(load(f"{d}/planner_rq1_window.csv")),
           "rq1_now_same_version_info_as_agents": summary(load(f"{d}/planner_rq1_now.csv")),
           "variants": {os.path.basename(f)[:-4]: summary(load(f))["planner_match"]
                        for f in sorted(glob.glob(f"{d}/variants/*.csv"))}}
    rows = load(f"{d}/planner_rq1.csv")
    per_family = collections.defaultdict(collections.Counter)
    for r in rows:
        per_family[r["family"]][r["developer"]] += 1
    res["per_family"] = {}
    for fam in sorted(per_family):
        fr = [r for r in rows if r["family"] == fam]
        res["per_family"][fam] = {"n": len(fr), "planner_match": sum(int(r["match"]) for r in fr),
                                  "baseline_match": sum(int(r["baseline_match"]) for r in fr)}
    mism = []
    for r in rows:
        if r["match"] == "1":
            continue
        cause = "precondition-too-strict" if r["applicable"] == "0" else "missing-fact"
        mism.append({"case": r["case"], "project": r["project"], "family": r["family"], "developer": r["developer"],
                     "planner": r["planner"], "cause": cause, "newer_available": r["newer_available"],
                     "used_directly": r["used_directly"]})
    with open(f"{d}/planner_mismatches.csv", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(mism[0]))
        w.writeheader(); w.writerows(mism)
    res["mismatches"] = {"n": len(mism),
                         "by_cause": dict(collections.Counter(m["cause"] for m in mism)),
                         "by_developer_vs_planner": {f"{k[0]} -> {k[1]}": v for k, v in collections.Counter(
                             (m["developer"], m["planner"]) for m in mism).most_common()}}
    json.dump(res, open(out, "w"), indent=2)
    print(json.dumps({k: res[k] for k in ("main_rq1", "rest_451_auto_labels", "mismatches")}, indent=1))


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    main(*sys.argv[1:])
