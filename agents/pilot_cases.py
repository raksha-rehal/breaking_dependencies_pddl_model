"""Pick the LLM-agent pilot cases from the RQ1 labels.

Usage: python agents/pilot_cases.py <labels_csv> <bump_dir> <n> <out_csv> [--seed 837] [--max-mb 400]

Only cases with a known developer strategy (so agent and developer can be compared) and a BUMP
image under --max-mb (project + Maven cache, from image_metadata.json, to keep the pilot fast).
Stratified by BUMP failure category (proportional, at least 1 from compilation, test and
enforcer), one case per project, random within a stratum (fixed seed).
"""
import argparse, collections, csv, json, os, random

STRATEGIES = {"keep-old-version", "wait-for-upstream-patch", "remove-dependency",
              "adopt-with-build-changes", "adopt-with-code-changes"}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("labels"); ap.add_argument("bump"); ap.add_argument("n", type=int); ap.add_argument("out")
    ap.add_argument("--seed", type=int, default=837); ap.add_argument("--max-mb", type=float, default=400)
    a = ap.parse_args()
    meta = json.load(open(os.path.join(a.bump, "image_metadata.json")))
    mb = lambda c: (int(meta[c]["postImageM2FolderSize"]) + int(meta[c]["postImageProjectFolderSize"])) / 1024
    rows = [r for r in csv.DictReader(open(a.labels))
            if r["claude_recovery"] in STRATEGIES and r["case"] in meta and mb(r["case"]) <= a.max_mb]
    rng = random.Random(a.seed)
    rng.shuffle(rows)
    by = collections.defaultdict(list)
    for r in rows:
        by[r["failure_category"]].append(r)
    alloc = {c: max(1 if c in ("COMPILATION_FAILURE", "TEST_FAILURE", "ENFORCER_FAILURE") else 0,
                    round(a.n * len(v) / len(rows))) for c, v in by.items()}
    while sum(alloc.values()) > a.n:
        alloc[max(alloc, key=alloc.get)] -= 1
    while sum(alloc.values()) < a.n:
        alloc[max(by, key=lambda c: len(by[c]) - alloc[c])] += 1
    pick, seen = [], set()
    for c, k in alloc.items():
        for r in by[c]:
            if k and r["project"] not in seen:
                pick.append(r); seen.add(r["project"]); k -= 1
    cols = ["case", "project", "failure_category", "dependency", "versions", "claude_failure_state", "claude_recovery"]
    with open(a.out, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols + ["image_mb"], extrasaction="ignore")
        w.writeheader()
        for r in pick:
            w.writerow({**r, "image_mb": round(mb(r["case"]))})
    print(f"{len(pick)} cases:", dict(collections.Counter(r['failure_category'] for r in pick)),
          dict(collections.Counter(r['claude_recovery'] for r in pick)))


if __name__ == "__main__":
    main()
