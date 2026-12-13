"""RQ1 statistics and figures from the labelled sample.

Usage: python analysis/rq1_stats.py <labels_csv> <coder2_csv> <figures_dir> <results_json>

Writes <results_json> (counts, percentages, saturation, window sensitivity, agreement,
tests) and, in <figures_dir>:
  saturation.png          cumulative distinct codes vs. cases labelled (batches of 10)
  recovery_strategies.png recovery strategy distribution
  state_x_recovery.png    failure-state family x recovery heatmap

Agreement: "blind" (per round, against the labels before adjudication) is a frozen
record and is carried over from the existing <results_json>; "adjudicated" (against
the final labels) is recomputed. Report the blind kappa as reliability.
"""
import json, os, sys
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from scipy.stats import chi2_contingency, fisher_exact
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from agreement import agreement

ALPHA = 0.01
NOT_A_STRATEGY = {"unclear", "no-response"}
STRATEGY_ORDER = ["keep-old-version", "wait-for-upstream-patch", "remove-dependency",
                  "adopt-with-build-changes", "adopt-with-code-changes", "no-response", "unclear"]
STRATEGY_NAMES = {"keep-old-version": "Keep old version", "wait-for-upstream-patch": "Wait for upstream patch",
                  "remove-dependency": "Remove dependency", "adopt-with-build-changes": "Adopt + build changes",
                  "adopt-with-code-changes": "Adopt + code changes", "no-response": "No response (inactive)",
                  "unclear": "Unclear"}
FAMILY_NAMES = {"api": "API change", "toolchain": "Toolchain / bytecode", "build": "Build plugin",
                "runtime": "Runtime error", "test": "Test failure", "enforcer": "Enforcer rule",
                "lock": "Lock file", "resolution": "Resolution", "werror": "Warnings as errors"}
SHORT = {"keep-old-version": "Keep\nold", "wait-for-upstream-patch": "Wait for\npatch",
         "remove-dependency": "Remove\ndep.", "adopt-with-build-changes": "Adopt +\nbuild", "adopt-with-code-changes": "Adopt +\ncode",
         "no-response": "No\nresponse", "unclear": "Unclear"}
INK, MUTED, ACCENT, GRID = "#1f2937", "#6b7280", "#2563eb", "#e5e7eb"


def final(df, field):
    return df[f"claude_{field}"].fillna("").astype(str).str.strip()


def counts(series, n):
    vc = series.value_counts()
    return [{"code": k, "n": int(v), "pct": round(100 * v / n, 1)} for k, v in vc.items()]


def saturation(df):
    seen_s, seen_r, seen_f, rows = set(), set(), set(), []
    for b, g in df.sort_values("order").groupby("batch", sort=True):
        new_f = set(g["state"].str.split(".").str[0]) - seen_f
        seen_f |= new_f
        new_s = set(g["state"]) - seen_s
        new_r = set(g["recovery"]) - seen_r - NOT_A_STRATEGY
        seen_s |= new_s; seen_r |= new_r
        rows.append({"batch": int(b), "cases": int(g["order"].max()), "new_states": len(new_s),
                     "new_recoveries": len(new_r), "cum_states": len(seen_s), "cum_recoveries": len(seen_r),
                     "new_families": len(new_f), "cum_families": len(seen_f),
                     "new_state_codes": sorted(new_s), "new_recovery_codes": sorted(new_r)})
    return rows


def style(ax):
    for s in ("top", "right"):
        ax.spines[s].set_visible(False)
    for s in ("left", "bottom"):
        ax.spines[s].set_color(GRID)
    ax.tick_params(colors=MUTED, labelsize=10)
    ax.yaxis.label.set_color(MUTED); ax.xaxis.label.set_color(MUTED)


def plot_saturation(sat, path):
    x = [0] + [r["cases"] for r in sat]
    fig, ax = plt.subplots(figsize=(6.4, 4.0), dpi=200)
    for key, label, color in (("cum_states", "Failure states", ACCENT), ("cum_families", "State families", "#93c5fd"),
                              ("cum_recoveries", "Recovery actions", "#d97706")):
        y = [0] + [r[key] for r in sat]
        ax.step(x, y, where="post", color=color, lw=2.2)
        ax.annotate(f"{label}: {y[-1]}", (x[-1], y[-1]), xytext=(6, 0), textcoords="offset points",
                    va="center", color=color, fontsize=10, fontweight="bold")
    ax.set_xlabel("Cases labelled (batches of 10)"); ax.set_ylabel("Distinct codes")
    ax.set_xlim(0, x[-1] * 1.32); ax.grid(axis="y", color=GRID, lw=0.8); ax.set_axisbelow(True)
    style(ax); fig.tight_layout(); fig.savefig(path); plt.close(fig)


def plot_strategies(df, path):
    vc = df["recovery"].value_counts().reindex(STRATEGY_ORDER).dropna()
    n = len(df)
    fig, ax = plt.subplots(figsize=(6.4, 3.4), dpi=200)
    y = np.arange(len(vc))[::-1]
    colors = [MUTED if k in NOT_A_STRATEGY else ACCENT for k in vc.index]
    ax.barh(y, vc.values, color=colors, height=0.62)
    for yi, v in zip(y, vc.values):
        ax.text(v + 0.6, yi, f"{int(v)} ({100 * v / n:.0f}%)", va="center", color=INK, fontsize=10)
    ax.set_yticks(y, [STRATEGY_NAMES[k] for k in vc.index]); ax.set_xticks([])
    ax.spines["bottom"].set_visible(False); style(ax)
    ax.set_xlim(0, vc.max() * 1.25); fig.tight_layout(); fig.savefig(path); plt.close(fig)


def plot_heatmap(df, path):
    fam = df["state"].str.split(".").str[0].map(FAMILY_NAMES)
    ct = pd.crosstab(fam, df["recovery"]).reindex(columns=[s for s in STRATEGY_ORDER if s in set(df["recovery"])])
    ct = ct.loc[ct.sum(axis=1).sort_values(ascending=False).index]
    fig, ax = plt.subplots(figsize=(7.2, 0.42 * len(ct) + 1.6), dpi=200)
    ax.imshow(ct.values, cmap="Blues", aspect="auto", vmin=0)
    vmax = ct.values.max()
    for i in range(ct.shape[0]):
        for j in range(ct.shape[1]):
            v = ct.values[i, j]
            if v:
                ax.text(j, i, int(v), ha="center", va="center", fontsize=10,
                        color="white" if v > vmax * 0.55 else INK)
    ax.set_xticks(range(ct.shape[1]), [SHORT[c] for c in ct.columns], fontsize=9)
    ax.xaxis.tick_top()
    ax.set_yticks(range(ct.shape[0]), [f"{i} (n={int(s)})" for i, s in zip(ct.index, ct.sum(axis=1))], fontsize=9)
    ax.tick_params(length=0, colors=INK)
    for s in ax.spines.values():
        s.set_visible(False)
    fig.tight_layout(); fig.savefig(path); plt.close(fig)
    return ct


def main(labels_csv, coder2_csv, out_dir, results_json):
    os.makedirs(out_dir, exist_ok=True)
    df = pd.read_csv(labels_csv, dtype=str).fillna("")
    df["order"] = df["order"].astype(int); df["batch"] = df["batch"].astype(int)
    df["state"] = final(df, "failure_state"); df["recovery"] = final(df, "recovery")
    n = len(df)

    sat = saturation(df)
    plot_saturation(sat, os.path.join(out_dir, "saturation.png"))
    plot_strategies(df, os.path.join(out_dir, "recovery_strategies.png"))
    ct = plot_heatmap(df, os.path.join(out_dir, "state_x_recovery.png"))

    known = df[~df["recovery"].isin(NOT_A_STRATEGY)]
    summary = {
        "n_cases": n, "n_projects": int(df["project"].nunique()),
        "n_by_round": {str(k): int(v) for k, v in df["round"].value_counts().sort_index().items()},
        "recovery_identified": {"n": len(known), "pct": round(100 * len(known) / n, 1),
                                "note": "excludes unclear and no-response"},
        "failure_states": counts(df["state"], n), "n_failure_states": int(df["state"].nunique()),
        "failure_families": counts(df["state"].str.split(".").str[0], n),
        "recoveries": counts(df["recovery"], n), "n_recovery_actions": int(known["recovery"].nunique()),
        "non_adopt_share_of_identified": round(100 * known["recovery"].isin(
            ["keep-old-version", "remove-dependency", "wait-for-upstream-patch"]).mean(), 1) if len(known) else None,
        "n_no_response": int((df["recovery"] == "no-response").sum()),
        "n_unclear": int((df["recovery"] == "unclear").sum()),
        "recovery_window_days": 90,
        "window_sensitivity": {w: counts(df[col], n) for w, col in (("30d", "recovery_w30"), ("60d", "recovery_w60"),
                                                                     ("90d", "recovery"), ("180d", "recovery_w180"))
                               if col in df},
        "saturation": sat,
        "state_family_x_recovery": ct.to_dict(),
    }

    # agreement with the blind second labeller
    old = json.load(open(results_json)) if os.path.exists(results_json) else {}
    # the second labeller applied the 180-day rule (codebook v1/v2), so compare like with like
    adj, _ = agreement(df.assign(claude_recovery=df.get("recovery_w180", df["claude_recovery"])),
                       pd.read_csv(coder2_csv, dtype=str).fillna(""))
    adj["window_days"] = 180
    summary["agreement"] = {
        "note": "second labeller = a different LLM (Claude Sonnet), same codebook, blind to these labels; not human agreement",
        "blind": old.get("agreement", {}).get("blind", {}),
        "adjudicated": adj,
    }

    # does recovery depend on BUMP failure category? (identified cases; adopt vs. not-adopt keeps cells usable)
    k = known.assign(adopt=known["recovery"].str.startswith("adopt"),
                     cat=known["failure_category"].where(known["failure_category"].isin(
                         ["COMPILATION_FAILURE", "TEST_FAILURE", "ENFORCER_FAILURE"]), "OTHER"))
    tab = pd.crosstab(k["cat"], k["adopt"])
    if tab.shape == (2, 2):
        stat, p = fisher_exact(tab.values); test = "Fisher's exact"
    elif min(tab.shape) >= 2:
        stat, p, _, _ = chi2_contingency(tab.values); test = "chi-square"
    else:
        stat, p, test = None, None, "not enough variation"
    summary["recovery_by_bump_category"] = {
        "test": test, "table": {str(i): {str(c): int(v) for c, v in row.items()} for i, row in tab.iterrows()},
        "statistic": None if stat is None else round(float(stat), 3), "p": None if p is None else float(p),
        "alpha": ALPHA, "significant": None if p is None else bool(p < ALPHA),
        "caveat": "cases are clustered by project (max 2 per project); treat p as approximate",
    }
    with open(results_json, "w") as f:
        json.dump(summary, f, indent=2)
    print(json.dumps({k: summary[k] for k in ("n_cases", "n_projects", "n_by_round", "recovery_identified",
                                               "n_failure_states", "n_recovery_actions", "non_adopt_share_of_identified")}, indent=1))
    print("recoveries:", [(r["code"], r["n"]) for r in summary["recoveries"]])
    print("saturation new (states, families, recoveries) per batch:",
          [(r["new_states"], r["new_families"], r["new_recoveries"]) for r in sat])
    print("test:", summary["recovery_by_bump_category"]["test"], summary["recovery_by_bump_category"]["p"])


if __name__ == "__main__":
    if len(sys.argv) != 5:
        sys.exit(__doc__)
    main(*sys.argv[1:])
