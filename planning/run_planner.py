"""Solve every problem with Fast Downward and compare the planner's strategy with the developer's.

Usage: python planning/run_planner.py <downward_dir> <domain_pddl> <problems_dir> <out_csv> [--jobs 16] [--progress <task> <step>]

<problems_dir> comes from planning/make_problems.py (one <case>.pddl plus facts.csv). The search is
A* with the blind heuristic (optimal; the problems are tiny). Output adds to facts.csv:
  planner          strategy of the plan's action (or "no-plan")
  plan_cost        cost of the plan
  applicable       developer's strategy is allowed by the model's preconditions (1/0)
  match            planner == developer (developer must be one of the 5 strategies)
  baseline_match   "always keep-old-version" == developer
Prints agreement for the cases with a developer strategy, and an overall summary.
"""
import argparse, csv, os, re, subprocess, sys, tempfile
from concurrent.futures import ThreadPoolExecutor

STRATEGIES = ["keep-old-version", "wait-for-upstream-patch", "remove-dependency",
              "adopt-with-build-changes", "adopt-with-code-changes"]


def solve(fd, domain, prob):
    with tempfile.TemporaryDirectory() as tmp:
        plan = os.path.join(tmp, "plan")
        res = subprocess.run([sys.executable, os.path.join(fd, "fast-downward.py"), "--plan-file", plan,
                              domain, prob, "--search", "astar(blind())"],
                             cwd=tmp, capture_output=True, text=True, timeout=300)
        if not os.path.exists(plan):
            return "no-plan", "", res.stdout[-300:]
        txt = open(plan).read()
        acts = re.findall(r"^\((\S+)", txt, re.M)
        act = next((x for x in acts if x in STRATEGIES), acts[0] if acts else "no-plan")  # skip accept-update
        cost = re.search(r"cost = (\d+)", txt).group(1)
        return act, cost, ""


def applicable(strategy, f):
    newer, used = f["newer_available"] == "1", f["used_directly"] != "0"
    return {"keep-old-version": True, "wait-for-upstream-patch": newer, "remove-dependency": not used,
            "adopt-with-build-changes": not (f["family"] == "api-broken" and used),
            "adopt-with-code-changes": used}.get(strategy, False)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    for x in ["fd", "domain", "problems", "out"]:
        ap.add_argument(x)
    ap.add_argument("--jobs", type=int, default=16)
    ap.add_argument("--progress", nargs=2)
    a = ap.parse_args()
    facts = list(csv.DictReader(open(os.path.join(a.problems, "facts.csv"))))
    prog = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".claude", "progress.py")
    done = 0

    def one(f):
        return solve(a.fd, os.path.abspath(a.domain), os.path.abspath(os.path.join(a.problems, f["case"] + ".pddl")))

    with ThreadPoolExecutor(a.jobs) as pool:
        results = []
        for f, r in zip(facts, pool.map(one, facts)):
            results.append(r)
            done += 1
            if a.progress and (done % 20 == 0 or done == len(facts)):
                subprocess.run([sys.executable, prog, a.progress[0], "step", a.progress[1], str(done), str(len(facts))])
    for f, (act, cost, err) in zip(facts, results):
        dev = f["developer"]
        f.update(planner=act, plan_cost=cost,
                 applicable=int(applicable(dev, f)) if dev in STRATEGIES else "",
                 match=int(act == dev) if dev in STRATEGIES else "",
                 baseline_match=int(dev == "keep-old-version") if dev in STRATEGIES else "")
    with open(a.out, "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(facts[0]))
        w.writeheader(); w.writerows(facts)
    ev = [f for f in facts if f["developer"] in STRATEGIES]
    n = len(ev)
    m, b, ap_ = (sum(int(f[k]) for f in ev) for k in ("match", "baseline_match", "applicable"))
    print(f"{len(facts)} problems, {sum(1 for f in facts if f['planner'] == 'no-plan')} without a plan; "
          f"{n} with a developer strategy")
    print(f"planner = developer: {m}/{n} ({100 * m / max(n, 1):.1f}%) | always-keep baseline: {b}/{n} "
          f"({100 * b / max(n, 1):.1f}%) | developer's choice allowed by the model: {ap_}/{n}")


if __name__ == "__main__":
    main()
