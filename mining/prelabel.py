"""Apply the RQ1 codebook to the mined evidence -> labels CSV.

Usage: python mining/prelabel.py <sample_csv> <evidence_jsonl> <overrides_csv> <out_csv>

Rules (see analysis/codebook.md):
  - primary failure state: the highest-priority candidate code that fits the case's
    BUMP failure category; test failures with no matched pattern -> runtime.behaviour-change
  - recovery: the classifier's proposal, with the recovery window applied (main: 90 days;
    30, 60 and 180 days as comparisons). An upgrade/removal later than the window ->
    keep-old-version; keep-old-version with no human commits inside the window -> no-response
  - <overrides_csv> (case_prefix, field, value, lag_days, note) records manual decisions
    (hand-checked cases and adjudicated disagreements with the second labeller). lag_days is
    the day after the break when the decided response happened (blank = holds at any window):
    under a shorter window the case falls back to keep-old-version / no-response.
"""
import csv, json, os, sys

WINDOW_DAYS = 90                 # main recovery window (3 months)
COMPARE_WINDOWS = (30, 60, 180)  # reported as a sensitivity analysis
PRIORITY = {  # first match wins, per BUMP category
    "COMPILATION_FAILURE": ["toolchain.binary-version", "build.annotation-processor", "api.package-removed",
                            "api.type-hierarchy-changed", "api.signature-changed", "api.exception-changed",
                            "api.symbol-removed", "resolution.artifact-unavailable"],
    "TEST_FAILURE": ["toolchain.binary-version", "runtime.linkage-error", "runtime.class-cast", "runtime.serialization",
                     "runtime.init-error", "test.fork-crashed", "runtime.behaviour-change"],
    "ENFORCER_FAILURE": ["enforcer.platform-version", "enforcer.bytecode-version", "enforcer.java-or-maven-version",
                         "enforcer.banned-dependency", "enforcer.duplicate-classes", "enforcer.convergence",
                         "enforcer.upper-bound"],
    "DEPENDENCY_LOCK_FAILURE": ["lock.version-mismatch"],
    "WERROR_FAILURE": ["werror.deprecation", "werror.warnings-as-errors"],
    "DEPENDENCY_RESOLUTION_FAILURE": ["resolution.managed-version-missing", "resolution.artifact-unavailable"],
}
FALLBACK = {"TEST_FAILURE": "runtime.behaviour-change", "COMPILATION_FAILURE": "api.symbol-removed",
            "WERROR_FAILURE": "werror.warnings-as-errors", "ENFORCER_FAILURE": "enforcer.other-rule"}
# extractor codes that the codebook folds into another code
ALIASES = {"test.assertion-failed": "runtime.behaviour-change"}


def primary_state(cat, cands):
    for code in PRIORITY.get(cat, []):
        if code in cands:
            return code, "high" if len(cands) == 1 else "medium"
    if cat == "TEST_FAILURE" and "test.assertion-failed" not in cands:
        return FALLBACK[cat], "low"
    return (cands[0] if cands else FALLBACK.get(cat, "unknown")), "low"


def lag_of(ev, strategy):
    if strategy == "remove-dependency":
        return (ev.get("removal") or {}).get("lag_days")
    if ev.get("pr_state") == "merged":
        return ev.get("merge_lag_days", 0)
    return (ev.get("first_change_after_break") or {}).get("lag_days")


def active_humans(ev, window):
    """Human (non-bot) commits in the `window` days after the break."""
    by = ev.get("human_commits_by_days") or {}
    return by.get(str(window), ev.get("human_commits_180d"))


def recovery(rec, window=WINDOW_DAYS):
    s, ev, reason = rec["proposed_strategy"], rec["evidence"], rec["reason"]
    lag = lag_of(ev, s)
    conf = "high"
    if s == "unclear":
        return s, lag, "low", reason
    if s != "keep-old-version" and lag is not None and lag > window:
        if active_humans(ev, window) == 0:
            return "no-response", lag, "high", f"no human commits in the {window} days after the break ({reason})"
        return "keep-old-version", lag, "medium", f"outside {window}-day window ({reason})"
    if s == "remove-dependency" and lag is None:
        conf = "low"  # gone at HEAD but removal commit not found
    if s == "adopt-with-build-changes" and "only the version bump" in reason:
        conf = "medium"
    if s == "keep-old-version" and active_humans(ev, window) == 0:
        return "no-response", lag, "high", f"no human commits in the {window} days after the break ({reason})"
    if s == "keep-old-version" and ev.get("pr_state") == "open":
        conf = "medium"
    return s, lag, conf, reason


def main(sample_csv, evidence_jsonl, overrides_csv, out_csv):
    sample = list(csv.DictReader(open(sample_csv)))
    ev = {d["case"]: d for d in map(json.loads, open(evidence_jsonl))}
    overrides = list(csv.DictReader(open(overrides_csv))) if os.path.exists(overrides_csv) else []

    rows = []
    for s in sample:
        c = s["case"]; f = ev[c]["failure"]; r = ev[c]["recovery"]
        cands = [ALIASES.get(x, x) for x in f["candidate_states"]]
        cands = list(dict.fromkeys(cands))
        state, sconf = primary_state(s["failure_category"], cands)
        strat, lag, rconf, reason = recovery(r)
        row = {
            "order": s["order"], "batch": s["batch"], "round": s["round"], "case": c, "project": f'{s["org"]}/{s["project"]}',
            "pr_url": s["pr_url"], "failure_category": s["failure_category"],
            "dependency": f'{s["group_id"]}:{s["artifact_id"]}',
            "versions": f'{s["previous_version"]} -> {s["new_version"]}', "update_type": s["update_type"],
            "claude_failure_state": state,
            "claude_secondary_states": ";".join(x for x in cands if x != state),
            "failure_confidence": sconf,
            "failure_evidence": " || ".join(f["error_lines"][:3])[:500],
            "claude_recovery": strat, "recovery_lag_days": "" if lag is None else lag,
            "recovery_confidence": rconf, "recovery_evidence": reason[:300],
            "pr_state": r["evidence"].get("pr_state", ""),
            f"human_commits_{WINDOW_DAYS}d": active_humans(r["evidence"], WINDOW_DAYS),
            **{f"recovery_w{w}": recovery(r, w)[0] for w in COMPARE_WINDOWS},
        }
        for o in overrides:
            if c.startswith(o["case_prefix"]):
                row[o["field"]] = o["value"]
                if o["field"] == "claude_recovery":
                    lag_o = int(o["lag_days"]) if (o.get("lag_days") or "").strip() else None
                    for w, col in [(WINDOW_DAYS, "claude_recovery")] + [(w, f"recovery_w{w}") for w in COMPARE_WINDOWS]:
                        v = o["value"] if lag_o is None or lag_o <= w else "keep-old-version"
                        if v == "keep-old-version" and active_humans(r["evidence"], w) == 0:
                            v = "no-response"
                        row[col] = v
                    if lag_o is not None:
                        row["recovery_lag_days"] = lag_o
                conf_col = "recovery_confidence" if "recovery" in o["field"] else "failure_confidence"
                row[conf_col] = "manual"
                row["recovery_evidence" if "recovery" in o["field"] else "failure_evidence"] = \
                    f'[manual] {o["note"]} || ' + row["recovery_evidence" if "recovery" in o["field"] else "failure_evidence"]
        rows.append(row)

    with open(out_csv, "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0]))
        w.writeheader(); w.writerows(rows)
    from collections import Counter
    print(f"{len(rows)} rows -> {out_csv}")
    print("recovery:", Counter(r["claude_recovery"] for r in rows).most_common())
    print("recovery confidence:", Counter(r["recovery_confidence"] for r in rows).most_common())
    print("failure confidence:", Counter(r["failure_confidence"] for r in rows).most_common())


if __name__ == "__main__":
    if len(sys.argv) != 5:
        sys.exit(__doc__)
    main(*sys.argv[1:])
