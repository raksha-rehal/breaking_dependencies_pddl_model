"""Inter-rater agreement for RQ1: blind evidence packs and Cohen's kappa.

Usage:
  python analysis/agreement.py pack <labels_csv> <evidence_jsonl> <out_jsonl> [--round N]
  python analysis/agreement.py compare <labels_csv> <coder2_csv> [--round N] [--disagreements <out_csv>]

pack     writes the raw evidence for a blind second labeller: log error lines, japicmp
         patterns, PR outcome, dates, versions, history facts. Every label, candidate
         code, confidence and reasoning text is dropped, so the labeller can't anchor.
compare  prints kappa for the exact failure state, the failure-state family and the
         recovery strategy. <coder2_csv> has columns case,round,failure_state,recovery,
         confidence,rationale.

Blind kappa must be computed against the labels *as they were* when the second labeller
ran (before adjudication), so it is recorded once per round in results.json (see
analysis/rq1_stats.py). Comparing against the final labels gives the adjudicated kappa,
which is not independent.
"""
import json, sys
import pandas as pd
from sklearn.metrics import cohen_kappa_score


def build_pack(labels_csv, evidence_jsonl, out_jsonl, rnd=None):
    ev = {d["case"]: d for d in map(json.loads, open(evidence_jsonl))}
    labels = pd.read_csv(labels_csv, dtype=str).fillna("")
    if rnd:
        labels = labels[labels["round"] == str(rnd)]
    with open(out_jsonl, "w") as out:
        for _, r in labels.iterrows():
            f, reco = ev[r["case"]]["failure"], ev[r["case"]]["recovery"]
            e = reco["evidence"]
            out.write(json.dumps({
                "case": r["case"], "order": int(r["order"]), "batch": int(r["batch"]),
                "project": r["project"], "pr_url": r["pr_url"], "bump_failure_category": r["failure_category"],
                "dependency": r["dependency"], "versions": r["versions"], "update_type": r["update_type"],
                "log_error_lines": f["error_lines"], "failing_plugin": f.get("failing_plugin"),
                "japicmp_patterns": f.get("japicmp_patterns", []),
                "clone_available": reco["reason"] != "no clone",
                "break_date": e.get("break_date"), "pr_state": e.get("pr_state"), "pr_closed_at": e.get("pr_closed_at"),
                "pr_merge_sha": e.get("pr_merge_sha"), "pr_n_files": e.get("pr_n_files"),
                "pr_code_files": e.get("pr_code_files"), "pr_build_files": e.get("pr_build_files"),
                "pr_human_commits": e.get("pr_human_commits"),
                "pom_key_changed_by_bot": e.get("pom_key"), "version_at_head": e.get("head_value"),
                "artifact_in_poms_at_head": e.get("artifact_at_head"),
                "first_version_change_after_break": e.get("first_change_after_break"),
                "removal_commit": e.get("removal"),
                "human_commits_after_break_by_days": e.get("human_commits_by_days")
                or {"180": e.get("human_commits_180d")},
            }) + "\n")
    print(f"{len(labels)} cases -> {out_jsonl}")


def _block(a, b):
    return {"n": int(len(a)), "kappa": round(float(cohen_kappa_score(a, b)), 3),
            "raw_agreement_pct": round(100 * float((a == b).mean()), 1)}


def agreement(labels, coder2, rnd=None):
    """Kappa between the labels (claude_* columns) and the second labeller. Returns (summary, merged rows)."""
    c2 = coder2.drop_duplicates("case", keep="last")[["case", "failure_state", "recovery", "confidence", "rationale"]]
    labels = labels.drop(columns=["failure_state", "recovery", "state"], errors="ignore")
    m = labels.merge(c2, on="case", how="inner")
    if rnd:
        m = m[m["round"] == str(rnd)]
    m = m[(m["failure_state"] != "") & (m["recovery"] != "")]
    fam = lambda s: s.str.split(".").str[0]
    return {
        "n_cases": int(len(m)),
        "failure_state": _block(m["claude_failure_state"], m["failure_state"]),
        "failure_family": _block(fam(m["claude_failure_state"]), fam(m["failure_state"])),
        "recovery": _block(m["claude_recovery"], m["recovery"]),
        "coder2_codes_not_in_labels": sorted(set(m["recovery"]) - set(labels["claude_recovery"]) |
                                             set(m["failure_state"]) - set(labels["claude_failure_state"])),
    }, m


def compare(labels_csv, coder2_csv, rnd=None, dis_csv=None):
    labels = pd.read_csv(labels_csv, dtype=str).fillna("")
    out, m = agreement(labels, pd.read_csv(coder2_csv, dtype=str).fillna(""), rnd)
    print(json.dumps(out, indent=1))
    dis = m[(m["claude_recovery"] != m["recovery"]) | (m["claude_failure_state"] != m["failure_state"])]
    print(f"{len(dis)} disagreements")
    if dis_csv:
        dis = dis[["order", "case", "project", "dependency", "versions", "claude_failure_state", "failure_state",
                   "claude_recovery", "recovery", "recovery_confidence", "confidence", "recovery_evidence", "rationale"]]
        dis.rename(columns={"failure_state": "coder2_failure_state", "recovery": "coder2_recovery",
                            "confidence": "coder2_confidence", "rationale": "coder2_rationale"}) \
           .sort_values("order").to_csv(dis_csv, index=False)
        print(f"-> {dis_csv}")


def _opt(args, name):
    if name in args:
        i = args.index(name); v = args[i + 1]; del args[i:i + 2]; return v
    return None


if __name__ == "__main__":
    args = sys.argv[1:]
    rnd, dis = _opt(args, "--round"), _opt(args, "--disagreements")
    if args[:1] == ["pack"] and len(args) == 4:
        build_pack(*args[1:], rnd=rnd)
    elif args[:1] == ["compare"] and len(args) == 3:
        compare(*args[1:], rnd=rnd, dis_csv=dis)
    else:
        sys.exit(__doc__)
