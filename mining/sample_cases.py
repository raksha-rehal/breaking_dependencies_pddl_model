"""Stratified sample of BUMP cases for RQ1 labelling.

Usage: python mining/sample_cases.py <bump_dir> <n> <out_csv> [--seed 834] [--max-per-project 2] [--min-per-category 3]
       [--extend <existing_sample_csv>]

--extend draws <n> NEW cases (not in the existing sample), counts the existing cases
towards the per-project cap, continues the labelling order/batches after the existing
ones, and writes existing + new cases to <out_csv> (column `round` = existing max + 1).
--all (with --extend) takes EVERY remaining BUMP case instead (no stratification or project
cap; <n> is ignored), e.g. the RQ2 test set: `<bump_dir> 0 data/rq2/cases.csv --extend
data/rq1/sample.csv --all --seed 836`.
Use --min-per-category 0 with it.

The RQ1 sample: `<bump_dir> 100 data/rq1/sample.csv` (round 1, 99 cases), then
`<bump_dir> 21 data/rq1/sample.csv --extend data/rq1/sample.csv --min-per-category 0 --seed 835` (round 2).

Stratifies by failureCategory (proportional allocation, with a floor for rare
categories), caps cases per project to limit clustering, then shuffles the
sample and assigns batches of 10 (labelling order for the saturation curve).
"""
import argparse, csv, glob, json, os, random
from collections import Counter, defaultdict


def load_cases(bump_dir):
    cases = []
    for f in sorted(glob.glob(os.path.join(bump_dir, "data", "benchmark", "*.json"))):
        d = json.load(open(f))
        u = d["updatedDependency"]
        cases.append({
            "case": d["breakingCommit"],
            "org": d["projectOrganisation"],
            "project": d["project"],
            "pr_url": d["url"],
            "failure_category": d["failureCategory"],
            "group_id": u["dependencyGroupID"],
            "artifact_id": u["dependencyArtifactID"],
            "previous_version": u["previousVersion"],
            "new_version": u["newVersion"],
            "update_type": u.get("versionUpdateType", ""),
            "scope": u.get("dependencyScope", ""),
            "pr_author": d.get("prAuthor", ""),
        })
    return cases


def allocate(counts, n, floor):
    total = sum(counts.values())
    alloc = {c: min(k, max(floor, round(n * k / total))) for c, k in counts.items()}
    # fix rounding drift by adjusting the largest categories
    order = sorted(counts, key=counts.get, reverse=True)
    i = 0
    while sum(alloc.values()) != n:
        c = order[i % len(order)]
        step = 1 if sum(alloc.values()) < n else -1
        if floor <= alloc[c] + step <= counts[c]:
            alloc[c] += step
        i += 1
    return alloc


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("bump_dir"); ap.add_argument("n", type=int); ap.add_argument("out_csv")
    ap.add_argument("--seed", type=int, default=834)
    ap.add_argument("--max-per-project", type=int, default=2)
    ap.add_argument("--min-per-category", type=int, default=3)
    ap.add_argument("--extend", default=None)
    ap.add_argument("--all", action="store_true")
    a = ap.parse_args()
    rng = random.Random(a.seed)

    cases = load_cases(a.bump_dir)
    existing = list(csv.DictReader(open(a.extend))) if a.extend else []
    used = {c["case"] for c in existing}
    cases = [c for c in cases if c["case"] not in used]
    by_cat = defaultdict(list)
    for c in cases:
        by_cat[c["failure_category"]].append(c)
    if a.all:
        a.n, a.max_per_project, a.min_per_category = len(cases), 10**6, 0
    alloc = allocate(Counter({k: len(v) for k, v in by_cat.items()}), a.n, a.min_per_category)

    per_project = Counter((c["org"], c["project"]) for c in existing)
    sample = []
    shortfall = 0
    # rare categories first so the project cap doesn't starve them
    for cat in sorted(alloc, key=lambda k: len(by_cat[k])):
        pool = by_cat[cat][:]
        rng.shuffle(pool)
        taken = 0
        for c in pool:
            if taken == alloc[cat]:
                break
            key = (c["org"], c["project"])
            if per_project[key] >= a.max_per_project:
                continue
            per_project[key] += 1
            sample.append(c); taken += 1
        if taken < alloc[cat]:
            print(f"warning: only {taken}/{alloc[cat]} for {cat} under project cap")
            shortfall += alloc[cat] - taken
    # hand unfillable slots to the largest categories (same shuffled pools, same cap)
    # (extend mode only, so the original 99-case draw stays reproducible)
    for cat in sorted(alloc, key=lambda k: len(by_cat[k]), reverse=True) if a.extend else []:
        if shortfall == 0:
            break
        chosen = {c["case"] for c in sample}
        pool = [c for c in by_cat[cat] if c["case"] not in chosen]
        rng.shuffle(pool)
        for c in pool:
            if shortfall == 0:
                break
            key = (c["org"], c["project"])
            if per_project[key] < a.max_per_project:
                per_project[key] += 1; sample.append(c); shortfall -= 1
                print(f"  reassigned 1 slot to {cat}")

    rng.shuffle(sample)
    start = max((int(c["order"]) for c in existing), default=0)
    rnd = max((int(c.get("round") or 1) for c in existing), default=0) + 1
    for c in existing:
        c.setdefault("round", "1")
    for i, c in enumerate(sample):
        c["round"] = rnd
        c["order"] = start + i + 1
        c["batch"] = (start + i) // 10 + 1
    sample = existing + sample
    os.makedirs(os.path.dirname(os.path.abspath(a.out_csv)), exist_ok=True)
    with open(a.out_csv, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["order", "batch", "round"] + [k for k in sample[0] if k not in ("order", "batch", "round")])
        w.writeheader(); w.writerows(sample)

    new = sample[len(existing):]
    print(f"{len(sample)} cases ({len(new)} new, {len({(c['org'], c['project']) for c in new} - {(c['org'], c['project']) for c in existing})} new projects) "
          f"from {len({(c['org'], c['project']) for c in sample})} projects (seed {a.seed})")
    for cat, k in Counter(c["failure_category"] for c in new).most_common():
        print(f"  {cat:32s} {k:3d}  (population {len(by_cat[cat])})")


if __name__ == "__main__":
    main()
