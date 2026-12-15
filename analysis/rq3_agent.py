"""RQ3: how do the agent (and the planner) miss the developer's strategy? Same 84 cases as rq2_agent.py.

Usage: python analysis/rq3_agent.py <agent_compare_csv> <agent_results_csv> <out_json> <out_csv>
  agent_compare_csv  data/rq2/agent_compare.csv (from analysis/rq2_agent.py)
  agent_results_csv  data/rq2/agent_full/results.csv (the agent's STRATEGY lines, changed-file counts)
Mismatch categories (strategy level; "move" = any strategy other than keep-old-version):
  over-adoption   approach moved (adopted/waited), the developer kept the old version
  under-adoption  approach kept the old version, the developer moved
  wrong-route     both moved, by a different strategy (e.g. adopt now vs. wait for a later release)
Build-level failures (fix does not build / silent shortcut) are counted separately.
Tests (alpha = .01): Fisher/chi-square of mismatch category by approach; agent match by BUMP category.
"""
import csv, json, re, sys
from collections import Counter
from scipy.stats import chi2_contingency, fisher_exact

cmp_csv, res_csv, out_json, out_csv = sys.argv[1:5]
KEEP = "keep-old-version"
rows = list(csv.DictReader(open(cmp_csv)))
agent_txt = {r["case"]: r for r in csv.DictReader(open(res_csv)) if r["run"] == "1"}


def category(approach, dev):
    if approach == dev:
        return "match"
    if dev == KEEP:
        return "over-adoption"
    if approach == KEEP:
        return "under-adoption"
    return "wrong-route"


# reasons the agent gives for keeping the old version (from its STRATEGY line; first match wins)
REASONS = [
    ("needs newer Java", r"java 17|jdk 17|java17|requires java|needs java"),
    ("namespace migration (javax -> jakarta)", r"jakarta|javax"),
    ("needs newer platform (Jenkins/Spring Boot/Dropwizard/Tika)", r"jenkins|baseline|spring boot|boot 3|dropwizard|tika|camunda|hibernate"),
    ("version alignment / conflict", r"match|align|convergence|conflict|upper-bound|snapshot|unresolvable|range"),
    ("API removed, port too big", r"removed api|too big|rewrite|api|incompatible|deprecat"),
]


def keep_reason(text):
    t = text.lower()
    for name, pat in REASONS:
        if re.search(pat, t):
            return name
    return "other"


out_rows, cats = [], {"planner": Counter(), "agent": Counter()}
for r in rows:
    dev = r["developer"]
    pc, ac = category(r["planner"], dev), category(r["agent"], dev)
    cats["planner"][pc] += 1; cats["agent"][ac] += 1
    a = agent_txt[r["case"]]
    out_rows.append({
        "case": r["case"], "project": r["project"], "bump_category": r["bump_category"], "family": r["family"],
        "developer": dev, "planner": r["planner"], "agent": r["agent"],
        "planner_category": pc, "agent_category": ac,
        "agent_keep_reason": keep_reason(a["strategy"]) if r["agent"] == KEEP else "",
        "agent_files_changed": sum(int(a[k] or 0) for k in ("changed_build", "changed_main", "changed_test")),
        "agent_changed_code": int(int(a["changed_main"] or 0) + int(a["changed_test"] or 0) > 0),
        "build_final": r["build_final"], "silent_suspected": r["silent_suspected"],
        "agent_strategy_text": a["strategy"],
    })

out = {"n": len(rows), "categories": {k: dict(v) for k, v in cats.items()}}
MIS = ["over-adoption", "under-adoption", "wrong-route"]
table = [[cats[w][c] for c in MIS] for w in ("planner", "agent")]
chi2, p, dof, _ = chi2_contingency(table)
out["mismatch_category_by_approach"] = {"rows": ["planner", "agent"], "cols": MIS, "table": table,
                                        "chi2": round(chi2, 2), "dof": dof, "p": round(p, 4),
                                        "significant_at_.01": bool(p < .01)}
# 2x2 version that is valid with small cells: over-adoption vs. any other mismatch
t2 = [[cats[w]["over-adoption"], cats[w]["under-adoption"] + cats[w]["wrong-route"]] for w in ("planner", "agent")]
odds, p2 = fisher_exact(t2)
out["over_adoption_vs_other_by_approach_fisher"] = {"table": t2, "p": round(p2, 4), "significant_at_.01": bool(p2 < .01)}

# where the developer kept the old version: how often does each approach keep too?
kept = [r for r in out_rows if r["developer"] == KEEP]
moved = [r for r in out_rows if r["developer"] != KEEP]
out["developer_kept"] = {"n": len(kept), "planner_kept": sum(r["planner"] == KEEP for r in kept),
                         "agent_kept": sum(r["agent"] == KEEP for r in kept)}
out["developer_moved"] = {"n": len(moved), "planner_moved": sum(r["planner"] != KEEP for r in moved),
                          "agent_moved": sum(r["agent"] != KEEP for r in moved)}
over = [r for r in out_rows if r["agent_category"] == "over-adoption"]
out["agent_over_adoption"] = {"n": len(over), "with_code_changes": sum(r["agent_changed_code"] for r in over),
                              "median_files_changed": sorted(r["agent_files_changed"] for r in over)[len(over) // 2],
                              "by_family": dict(Counter(r["family"] for r in over).most_common())}
wr = [r for r in out_rows if r["agent_category"] == "wrong-route"]
out["agent_wrong_route"] = dict(Counter(f'{r["developer"]} -> {r["agent"]}' for r in wr).most_common())
un = [r for r in out_rows if r["agent_category"] == "under-adoption"]
out["agent_under_adoption"] = dict(Counter(r["developer"] for r in un).most_common())
out["agent_keep_reasons"] = dict(Counter(r["agent_keep_reason"] for r in out_rows if r["agent"] == KEEP).most_common())
out["build_level"] = {"does_not_build": sum(r["build_final"] != "pass" for r in out_rows),
                      "silent_shortcut": sum(r["silent_suspected"] not in ("0", "") for r in out_rows)}

# agent match by BUMP category (compilation / test / enforcer / other)
grp = lambda c: c.replace("_FAILURE", "").lower() if c in ("COMPILATION_FAILURE", "TEST_FAILURE", "ENFORCER_FAILURE") else "other"
by = Counter((grp(r["bump_category"]), r["agent_category"] == "match") for r in out_rows)
groups = ["compilation", "test", "enforcer", "other"]
t3 = [[by[(g, True)], by[(g, False)]] for g in groups]
chi2, p3, dof, _ = chi2_contingency(t3)
out["agent_match_by_bump_category"] = {"groups": groups, "table_match_mismatch": t3, "chi2": round(chi2, 2),
                                       "dof": dof, "p": round(p3, 4), "significant_at_.01": bool(p3 < .01),
                                       "caveat": "cases clustered by project; small 'other' group"}
json.dump(out, open(out_json, "w"), indent=1)
with open(out_csv, "w", newline="") as f:
    w = csv.DictWriter(f, fieldnames=list(out_rows[0])); w.writeheader(); w.writerows(out_rows)
print(json.dumps(out, indent=1))
