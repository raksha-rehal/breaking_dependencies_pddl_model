"""RQ2/RQ3: Claude Code vs. planner vs. developer on the same cases (strategy level + build level).

Usage: python analysis/rq2_agent.py <agent_cases_csv> <planner_csv> <agent_dir> <out_json> <out_compare_csv>
  agent_cases_csv  data/rq2/agent_cases.csv (the 84 cases; developer strategy = RQ1 label)
  planner_csv      data/rq2/planner_rq1_now.csv (planner with the same version information as the agent)
  agent_dir        data/rq2/agent_full/ with results.csv, native_recheck.csv, strategy_labels.csv
Run 1 of each case is the main result; later runs (repeats) are summarised for consistency only.
"""
import csv, json, sys
from collections import Counter, defaultdict
from scipy.stats import binomtest

cases_csv, planner_csv, adir, out_json, out_cmp = sys.argv[1:6]
KEEP = "keep-old-version"
FORWARD = {"adopt-with-build-changes", "adopt-with-code-changes", "wait-for-upstream-patch"}


def direction(s):
    return "keep" if s == KEEP else "forward" if s in FORWARD else s


def mcnemar(a, b):
    """exact McNemar on paired booleans a, b"""
    only_a = sum(x and not y for x, y in zip(a, b))
    only_b = sum(y and not x for x, y in zip(a, b))
    n = only_a + only_b
    return {"only_first": only_a, "only_second": only_b,
            "p": round(binomtest(only_a, n, 0.5).pvalue, 4) if n else 1.0}


cases = {r["case"]: r for r in csv.DictReader(open(cases_csv))}
planner = {r["case"]: r for r in csv.DictReader(open(planner_csv))}
res = defaultdict(dict)
for r in csv.DictReader(open(f"{adir}/results.csv")):
    res[r["case"]][r["run"]] = r
native = {(r["case"], r["run"]): r for r in csv.DictReader(open(f"{adir}/native_recheck.csv"))}
labels = defaultdict(dict)
for r in csv.DictReader(open(f"{adir}/strategy_labels.csv")):
    labels[r["case"]][r["run"]] = r["agent_strategy"]

rows = []
for c, cr in cases.items():
    r1 = res[c]["1"]
    nat = native.get((c, "1"), {})
    emu = r1["rebuild"]
    final = "pass" if emu == "pass" else nat.get("native_rebuild", emu)
    dev, pl, ag = cr["claude_recovery"], planner[c]["planner"], labels[c]["1"]
    assert planner[c]["developer"] == dev, (c, planner[c]["developer"], dev)
    rows.append({
        "case": c, "project": cr["project"], "bump_category": cr["failure_category"],
        "family": planner[c]["family"], "developer": dev, "planner": pl, "agent": ag,
        "planner_match": int(pl == dev), "agent_match": int(ag == dev),
        "baseline_match": int(dev == KEEP),
        "planner_dir_match": int(direction(pl) == direction(dev)),
        "agent_dir_match": int(direction(ag) == direction(dev)),
        "rebuild_emulated": emu, "control_emulated": r1["control"],
        "rebuild_native": nat.get("native_rebuild", ""), "build_final": final,
        "silent_suspected": r1["silent_suspected"],
        "cost_usd": float(r1["cost_usd"]), "agent_s": int(r1["wall_s"]), "turns": int(r1["turns"]),
        "repeat_strategies": ";".join(labels[c][k] for k in sorted(labels[c]) if k != "1"),
    })

n = len(rows)
pct = lambda k: round(100 * k / n, 1)
col = lambda k: [bool(r[k]) for r in rows]
out = {"n": n}
for who in ("planner", "agent"):
    m = sum(r[f"{who}_match"] for r in rows)
    out[f"{who}_match"] = {"n": m, "pct": pct(m)}
    d = sum(r[f"{who}_dir_match"] for r in rows)
    out[f"{who}_direction_match"] = {"n": d, "pct": pct(d)}
b = sum(r["baseline_match"] for r in rows)
out["always_keep_baseline"] = {"n": b, "pct": pct(b)}
out["mcnemar_planner_vs_agent"] = mcnemar(col("planner_match"), col("agent_match"))
out["mcnemar_agent_vs_baseline"] = mcnemar(col("agent_match"), col("baseline_match"))
out["mcnemar_direction_planner_vs_agent"] = mcnemar(col("planner_dir_match"), col("agent_dir_match"))
out["choices"] = {w: dict(Counter(r[w] for r in rows).most_common()) for w in ("developer", "planner", "agent")}
conf = defaultdict(Counter)
for r in rows:
    conf[r["developer"]][r["agent"]] += 1
out["developer_x_agent"] = {k: dict(v) for k, v in conf.items()}
both = Counter((r["planner_match"], r["agent_match"]) for r in rows)
out["agreement_pattern"] = {"both": both[(1, 1)], "planner_only": both[(1, 0)],
                            "agent_only": both[(0, 1)], "neither": both[(0, 0)]}
out["planner_agent_same_choice"] = sum(r["planner"] == r["agent"] for r in rows)
fam = defaultdict(lambda: Counter())
for r in rows:
    f = fam[r["family"]]
    f["n"] += 1; f["planner"] += r["planner_match"]; f["agent"] += r["agent_match"]; f["keep"] += r["baseline_match"]
out["by_family"] = {k: dict(v) for k, v in sorted(fam.items(), key=lambda x: -x[1]["n"])}
cat = defaultdict(lambda: Counter())
for r in rows:
    f = cat[r["bump_category"]]
    f["n"] += 1; f["planner"] += r["planner_match"]; f["agent"] += r["agent_match"]
out["by_bump_category"] = {k: dict(v) for k, v in cat.items()}
out["build"] = {
    "pass_emulated": sum(r["rebuild_emulated"] == "pass" for r in rows),
    "not_pass_emulated": dict(Counter(r["rebuild_emulated"] for r in rows if r["rebuild_emulated"] != "pass")),
    "native_recheck_pass": sum(r["rebuild_native"] == "pass" for r in rows),
    "pass_final": sum(r["build_final"] == "pass" for r in rows),
    "silent_suspected": sum(r["silent_suspected"] not in ("0", "") for r in rows),
    "match_and_pass": sum(r["agent_match"] and r["build_final"] == "pass" for r in rows),
}
costs = sorted(r["cost_usd"] for r in rows); secs = sorted(r["agent_s"] for r in rows)
med = lambda xs: xs[len(xs) // 2] if len(xs) % 2 else (xs[len(xs) // 2 - 1] + xs[len(xs) // 2]) / 2
out["cost"] = {"total_usd": round(sum(costs), 2), "median_usd": round(med(costs), 3), "max_usd": round(costs[-1], 2),
               "median_agent_s": med(secs), "max_agent_s": secs[-1],
               "median_turns": med(sorted(r["turns"] for r in rows))}
# repeats: does the agent pick the same strategy again? (20 cases x 3 runs)
rep = [r for r in rows if r["repeat_strategies"]]
if rep:
    strat = {r["case"]: [r["agent"]] + r["repeat_strategies"].split(";") for r in rep}
    same = {c: len(set(v)) == 1 for c, v in strat.items()}
    same_dir = {c: len({direction(x) for x in v}) == 1 for c, v in strat.items()}
    dev = {r["case"]: r["developer"] for r in rep}
    match_counts = Counter(sum(x == dev[c] for x in v) for c, v in strat.items())
    out["repeats"] = {"cases": len(rep), "runs": sum(len(v) for v in strat.values()),
                      "same_strategy_all_runs": sum(same.values()), "same_direction_all_runs": sum(same_dir.values()),
                      "runs_matching_developer_per_case": {str(k): match_counts.get(k, 0) for k in range(4)},
                      "run1_match_rate_on_these_cases": round(sum(strat[c][0] == dev[c] for c in strat) / len(strat), 3),
                      "all_runs_match_rate": round(sum(x == dev[c] for c, v in strat.items() for x in v) / sum(len(v) for v in strat.values()), 3),
                      "changed_cases": {c[:10]: strat[c] for c in strat if not same[c]}}
# build level over all runs (repeats included): emulated rebuild, native re-check for the rest
allb = Counter()
for c, runs_ in res.items():
    for k, r in runs_.items():
        nat = native.get((c, k), {})
        allb["runs"] += 1
        allb["pass_emulated"] += r["rebuild"] == "pass"
        allb["pass_final"] += r["rebuild"] == "pass" or nat.get("native_rebuild") == "pass"
        allb["silent_suspected"] += r["silent_suspected"] not in ("0", "")
        allb["cost_usd"] += float(r["cost_usd"])
allb["cost_usd"] = round(allb["cost_usd"], 2)
out["build_all_runs"] = dict(allb)
# labelling reliability: blind second labeller (strategy_labels_coder2.csv), kappa vs. the first labeller's
# codes *before* adjudication (first_code column records the pre-adjudication code where it changed)
import os
c2p = f"{adir}/strategy_labels_coder2.csv"
if os.path.exists(c2p):
    from sklearn.metrics import cohen_kappa_score
    c2 = {(r["case"], r["run"]): r["agent_strategy"] for r in csv.DictReader(open(c2p))}
    first = {(r["case"], r["run"]): (r.get("first_code") or r["agent_strategy"]) for r in csv.DictReader(open(f"{adir}/strategy_labels.csv"))}
    ks = sorted(c2); x = [first[k] for k in ks]; y = [c2[k] for k in ks]
    out["labelling_agreement"] = {"n_runs": len(ks), "raw_agreement": sum(a == b for a, b in zip(x, y)),
                                  "kappa_blind": round(cohen_kappa_score(x, y), 3),
                                  "kappa_direction_blind": round(cohen_kappa_score([direction(a) for a in x], [direction(b) for b in y]), 3),
                                  "note": "first labeller Claude Opus; blind second labeller Claude Sonnet on analysis/agent_label_pack.py evidence; disagreements adjudicated"}
json.dump(out, open(out_json, "w"), indent=1)
with open(out_cmp, "w", newline="") as f:
    w = csv.DictWriter(f, fieldnames=list(rows[0])); w.writeheader(); w.writerows(rows)
print(json.dumps({k: out[k] for k in out if k not in ("by_family", "by_bump_category", "developer_x_agent")}, indent=1))
