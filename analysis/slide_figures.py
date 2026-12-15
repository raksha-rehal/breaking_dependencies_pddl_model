"""Figures for the final presentation (vector PDF, for Beamer).

Usage: python analysis/slide_figures.py <rq1_results_json> <agent_results_json> <rq3_agent_json> <out_dir>
Colours: developer / planner / agent = aqua / blue / orange (validated categorical slots; every bar
carries its value label because orange and aqua are below 3:1 contrast on white).
"""
import json, os, sys
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

rq1, rq2, rq3, out = sys.argv[1:5]
os.makedirs(out, exist_ok=True)
rq1, rq2, rq3 = (json.load(open(p)) for p in (rq1, rq2, rq3))
DEV, PLAN, AGENT = "#00b894", "#257de0", "#f47230"
INK, INK2, GRID = "#191919", "#666666", "#e6e6e6"
plt.rcParams.update({"font.family": "sans-serif", "font.sans-serif": ["DejaVu Sans"], "font.size": 9.5,
                     "axes.edgecolor": INK2, "axes.labelcolor": INK, "xtick.color": INK2, "ytick.color": INK,
                     "axes.spines.top": False, "axes.spines.right": False, "pdf.fonttype": 42})
NAMES = {"keep-old-version": "Keep old version", "no-response": "No response", "adopt-with-build-changes":
         "Adopt + build changes", "adopt-with-code-changes": "Adopt + code changes",
         "wait-for-upstream-patch": "Wait for later release", "remove-dependency": "Remove dependency",
         "unclear": "Unclear"}


def finish(ax, fig, name):
    ax.grid(axis="x", color=GRID, linewidth=0.8); ax.set_axisbelow(True)
    ax.tick_params(length=0)
    fig.tight_layout(); fig.savefig(f"{out}/{name}.pdf"); plt.close(fig)


# 1. RQ1: developer recoveries (120 cases, 3-month window)
rec = rq1["recoveries"]
fig, ax = plt.subplots(figsize=(4.4, 2.7))
labels = [NAMES[r["code"]] for r in rec][::-1]; vals = [r["n"] for r in rec][::-1]
cols = ["#b3b3b3" if r["code"] in ("no-response", "unclear") else DEV for r in rec][::-1]
bars = ax.barh(labels, vals, color=cols, height=0.62, edgecolor="white", linewidth=2)
for b, v in zip(bars, vals):
    ax.text(v + 0.8, b.get_y() + b.get_height() / 2, f"{v}", va="center", color=INK, fontsize=9)
ax.set_xlabel("cases (of 120)", color=INK2); ax.set_xlim(0, 54)
ax.tick_params(axis="y", labelsize=8.5)
finish(ax, fig, "rq1_recoveries")

# 1b. RQ1: failure families (120 cases); violet = a different entity from developer/planner/agent
FAM = {"runtime": "Behaviour changed", "api": "Code won't compile",
       "enforcer": "Build rule broken", "toolchain": "Needs newer Java / tool",
       "werror": "Warnings became errors", "resolution": "Can't download library",
       "test": "Test setup broken", "lock": "Lock file out of date", "build": "Build plugin broken"}
fam = rq1["failure_families"]
fig, ax = plt.subplots(figsize=(4.4, 2.7))
labels = [FAM[r["code"]] for r in fam][::-1]; vals = [r["n"] for r in fam][::-1]
bars = ax.barh(labels, vals, color="#6a4ce2", height=0.62, edgecolor="white", linewidth=2)
for b_, v in zip(bars, vals):
    ax.text(v + 0.8, b_.get_y() + b_.get_height() / 2, f"{v}", va="center", color=INK, fontsize=9)
ax.set_xlabel("cases (of 120)", color=INK2); ax.set_xlim(0, 44)
ax.tick_params(axis="y", labelsize=8.5)
finish(ax, fig, "rq1_failures")

# 2. RQ2: what each chose on the same 84 cases
order = ["keep-old-version", "adopt-with-build-changes", "adopt-with-code-changes", "wait-for-upstream-patch", "remove-dependency"]
ch = rq2["choices"]
fig, ax = plt.subplots(figsize=(4.6, 3.1))
h = 0.26
for i, (who, col) in enumerate((("developer", DEV), ("planner", PLAN), ("agent", AGENT))):
    ys = [len(order) - 1 - k + (1 - i) * h for k in range(len(order))]
    vs = [ch[who].get(s, 0) for s in order]
    bs = ax.barh(ys, vs, height=h - 0.03, color=col, label=who.capitalize(), edgecolor="white", linewidth=1)
    for y, v in zip(ys, vs):
        ax.text(v + 0.8, y, f"{v}", va="center", fontsize=8, color=INK)
ax.set_yticks(range(len(order))); ax.set_yticklabels([NAMES[s] for s in order][::-1])
ax.set_xlabel("cases (of 84)", color=INK2); ax.set_xlim(0, 74)
ax.legend(frameon=False, loc="lower right", fontsize=8.5)
finish(ax, fig, "rq2_choices")

# 3. RQ3: how planner and agent miss the developer
cats = ["over-adoption", "under-adoption", "wrong-route"]
cn = {"over-adoption": "Over-adoption\n(moved; dev kept)", "under-adoption": "Under-adoption\n(kept; dev moved)",
      "wrong-route": "Wrong route\n(both moved)"}
fig, ax = plt.subplots(figsize=(4.3, 2.8))
for i, (who, col) in enumerate((("planner", PLAN), ("agent", AGENT))):
    ys = [len(cats) - 1 - k + (0.5 - i) * 0.36 for k in range(len(cats))]
    vs = [rq3["categories"][who].get(c, 0) for c in cats]
    ax.barh(ys, vs, height=0.33, color=col, label=who.capitalize(), edgecolor="white", linewidth=1)
    for y, v in zip(ys, vs):
        ax.text(v + 0.4, y, f"{v}", va="center", fontsize=10, color=INK)
ax.set_yticks(range(len(cats))); ax.set_yticklabels([cn[c] for c in cats][::-1], fontsize=10)
ax.set_xlabel("mismatched cases (of 84)", color=INK2); ax.set_xlim(0, 29)
ax.legend(frameon=False, loc="lower right", fontsize=10)
finish(ax, fig, "rq3_mismatch")
print("figures in", out)
