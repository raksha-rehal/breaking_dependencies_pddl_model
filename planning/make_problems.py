"""Build one PDDL problem per case, with costs learned leave-one-project-out from RQ1 labels.

Usage: python planning/make_problems.py <labels_csv> <evidence_jsonl> <maven_versions_json>
           <code_use_jsonl> <train_labels_csv> <out_dir> [--newer window|day0] [--window-days 90]

<labels_csv>/<evidence_jsonl>: the cases to plan for (e.g. data/rq1/labels.csv, data/rq1/evidence.jsonl
  or data/rq2/labels_auto.csv, data/rq2/evidence.jsonl).
<train_labels_csv>: hand-checked RQ1 labels the costs are learned from (data/rq1/labels.csv).
  A case's own project is always left out of its cost table (leave-one-project-out).
--context: what the costs are learned per. family (v1) = failure family; +size adds major vs
  not-major update; +foot adds the code footprint (none / small = 1-2 importing files / large /
  unknown). Each finer level backs off to the coarser one when it has few cases.
--costs family (v1) | nb | nb2: see nb_costs(). --break-size: planning/break_size.py output.
--newer day0 (main since v3; no hindsight): (newer-version-available d) holds if a stable release
  newer than the breaking version already existed on the day of the break; window: if one came out
  within the recovery window after the break (uses information from after the decision); now: if
  one exists in the maven_versions.json snapshot (Dec 13, 2026) - the same version information the
  LLM agents see through Maven Central, used for the planner-vs-agent comparison.

Writes <out_dir>/<case>.pddl and <out_dir>/facts.csv (one row of facts per case).

Costs: for failure family f, p(s|f) = (n(s,f) + A * p(s)) / (n(f) + A), smoothed towards the
overall strategy distribution p(s) (Laplace +1), A = 3; cost = round(100 * -ln p). Only the 5
strategies count (no-response and unclear are not strategies). Fast Downward needs integer costs.
"""
import argparse, collections, csv, json, math, os, re, sys
from datetime import datetime, timedelta

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "mining"))
from classify_recovery import vkey  # noqa: E402

STRATEGIES = ["keep-old-version", "wait-for-upstream-patch", "remove-dependency",
              "adopt-with-build-changes", "adopt-with-code-changes"]
COST_FN = dict(zip(STRATEGIES, ["cost-keep", "cost-wait", "cost-remove", "cost-adopt-build", "cost-adopt-code"]))
# codebook family -> domain predicate
FAMILY_PRED = {"api": "api-broken", "runtime": "runtime-broken", "test": "runtime-broken",
               "toolchain": "toolchain-mismatch", "enforcer": "rule-violated", "lock": "lock-stale",
               "resolution": "unresolvable", "werror": "warnings-fatal", "build": "build-tool-broken",
               "plugin": "build-tool-broken"}
PRERELEASE = re.compile(r"(alpha|beta|rc|cr|milestone|snapshot|preview|ea|incubat|dev)|[-.]m\d|[-.]b\d", re.I)
A = 3.0
SMALL_FOOTPRINT = 2  # files importing the library; chosen on the RQ1 cases


def family(state):
    return FAMILY_PRED.get(state.split(".")[0], "runtime-broken")


def project_of(row):
    return row["project"]


def major(update_type):
    return "major" if update_type == "major" else "not-major"


def footprint(files_using):
    """How much of the project's code imports the library: none / small (1-2 files) / large."""
    if files_using in (None, ""):
        return "unknown"
    n = int(files_using)
    return "none" if n == 0 else ("small" if n <= SMALL_FOOTPRINT else "large")


def context_keys(fam, size, foot, context):
    """Increasingly specific cost contexts, e.g. ['api-broken', 'api-broken|major', 'api-broken|major|small']."""
    keys, cur = [fam], fam
    for part, val in (("size", size), ("foot", foot)):
        if part in context:
            cur = f"{cur}|{val}"
            keys.append(cur)
    return keys


def cost_tables(train, context=("family",), a_fine=A):
    """table(project)(keys) -> {strategy: cost}, learned without `project` (leave-one-project-out).
    Each level of `keys` is smoothed towards the level above it (A pseudo-counts), the top level
    towards the overall strategy distribution (finer levels use a_fine pseudo-counts)."""
    rows = [r for r in train if r["claude_recovery"] in STRATEGIES]
    cache = {}

    def table(project):
        if project not in cache:
            use = [r for r in rows if project_of(r) != project]
            tot = collections.Counter(r["claude_recovery"] for r in use)
            prior = {s: (tot[s] + 1) / (len(use) + len(STRATEGIES)) for s in STRATEGIES}
            by = collections.defaultdict(collections.Counter)
            for r in use:
                for k in context_keys(family(r["claude_failure_state"]), major(r["update_type"]),
                                      footprint(r.get("files_using")), context):
                    by[k][r["claude_recovery"]] += 1

            def costs(keys):
                p = prior
                for i, k in enumerate(keys):
                    c, n, w = by[k], sum(by[k].values()), A if i == 0 else a_fine
                    p = {s: (c[s] + w * p[s]) / (n + w) for s in STRATEGIES}
                return {s: max(1, round(-100 * math.log(p[s]))) for s in STRATEGIES}
            cache[project] = costs
        return cache[project]
    return table


NB_FEATURES = ("family", "major", "break")


def features(fam, update_type, brk):
    return {"family": fam, "major": major(update_type), "break": brk}


def nb_tables(train, brk_of):
    """table(project)(x, allowed) -> ({strategy: cost}, accept_cost, keep_cost) from a naive-Bayes
    model learned without `project`: log p(s) + sum_f log p(x_f | s), Laplace-smoothed. Each fact
    adds its own term, so far fewer numbers are learned than with --context (no cross-product)."""
    rows = [r for r in train if r["claude_recovery"] in STRATEGIES]
    cache = {}

    def table(project):
        if project not in cache:
            use = [r for r in rows if project_of(r) != project]
            ns = collections.Counter(r["claude_recovery"] for r in use)
            nv = {f: collections.defaultdict(collections.Counter) for f in NB_FEATURES}
            vals = {f: set() for f in NB_FEATURES}
            for r in use:
                x = features(family(r["claude_failure_state"]), r["update_type"], brk_of(r["case"]))
                for f in NB_FEATURES:
                    nv[f][r["claude_recovery"]][x[f]] += 1; vals[f].add(x[f])

            def post(x, allowed):
                lp = {}
                for s in allowed:
                    lp[s] = math.log((ns[s] + 1) / (len(use) + len(STRATEGIES)))
                    for f in NB_FEATURES:
                        lp[s] += math.log((nv[f][s][x[f]] + 1) / (ns[s] + len(vals[f]) + 1))
                m = max(lp.values())
                z = sum(math.exp(v - m) for v in lp.values())
                return {s: math.exp(lp[s] - m) / z for s in lp}
            cache[project] = post
        return cache[project]
    return table


def nb_costs(post, scheme):
    """Turn posteriors over the allowed strategies into integer action costs.
    nb (flat): cost = -100 ln p(s|x); accept-update costs 0.
    nb2 (two-stage): stage 1 compares p(keep|x) with p(move forward|x) = sum over the allowed forward
    strategies (x1000, dominates); stage 2 ranks the forward strategies by p(s|x, forward) (1..9)."""
    big = 10 ** 6
    c = {s: big for s in STRATEGIES}
    if scheme == "nb":
        for s, p in post.items():
            c[s] = max(1, round(-100 * math.log(p)))
        return c, 0
    keep = post.get("keep-old-version", 0.0)
    fwd = 1 - keep
    c["keep-old-version"] = max(1, round(-1000 * math.log(max(keep, 1e-9))))
    accept = max(1, round(-1000 * math.log(max(fwd, 1e-9))))
    for s, p in post.items():
        if s != "keep-old-version":
            c[s] = min(9, max(1, round(-2 * math.log(p / fwd))))
    return c, accept


def newer_available(versions, breaking, break_date, mode, window_days):
    """Is a stable release newer than `breaking` available (window: within N days after the break;
    day0: on the break day)? Returns (bool, first such version or '')."""
    if not versions or not break_date:
        return None, ""
    t0 = break_date.timestamp() * 1000
    t1 = {"window": (break_date + timedelta(days=window_days)).timestamp() * 1000,
          "day0": t0, "now": float("inf")}[mode]
    allow_pre = bool(PRERELEASE.search(breaking))
    hits = [(ts, v) for v, ts in versions
            if (ts is not None and ts <= t1 or mode == "now") and vkey(v) > vkey(breaking) and (allow_pre or not PRERELEASE.search(v))]
    hits.sort(key=lambda x: (x[0] is None, x[0] or 0))
    return (True, hits[0][1]) if hits else (False, "")


def problem(case, fam_pred, newer, used, costs, extra=(), accept_cost=0):
    p, d = "proj", "dep"
    init = [f"(uses {p} {d})", f"(broken {p})", f"({fam_pred} {d})", "(= (total-cost) 0)"]
    if newer:
        init.append(f"(newer-version-available {d})")
    if used:
        init.append(f"(used-directly-in-code {p} {d})")
    init += [f"({x} {d})" for x in extra]
    init += [f"(= ({COST_FN[s]} {d}) {costs[s]})" for s in STRATEGIES]
    init.append(f"(= (cost-accept {d}) {accept_cost})")
    body = "\n    ".join(init)
    return (f"; case {case}\n(define (problem case-{case[:10]})\n  (:domain dependency-break-recovery)\n"
            f"  (:objects {p} - project {d} - dependency)\n  (:init\n    {body})\n"
            f"  (:goal (build-passing {p}))\n  (:metric minimize (total-cost)))\n")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    for a in ["labels", "evidence", "versions", "code_use", "train", "out_dir"]:
        ap.add_argument(a)
    ap.add_argument("--newer", choices=["window", "day0", "now"], default="day0")
    ap.add_argument("--window-days", type=int, default=90)
    ap.add_argument("--context", default="family",
                    help="cost context, '+'-separated: family[+size][+foot] (v1 = family)")
    ap.add_argument("--costs", choices=["family", "nb", "nb2"], default="family",
                    help="family: v1 cost tables (--context); nb: naive-Bayes over failure family, major "
                         "update, break size; nb2: nb with the two-stage reject/accept decision")
    ap.add_argument("--break-size", default=None, help="planning/break_size.py output (for the large-break fact and nb costs)")
    ap.add_argument("--smooth", type=float, default=A, help="pseudo-counts pulling the finer contexts towards the coarser one")
    a = ap.parse_args()
    labels = list(csv.DictReader(open(a.labels)))
    ev = {d["case"]: d for d in map(json.loads, open(a.evidence))}
    vers = json.load(open(a.versions))
    use = {d["case"]: d for d in map(json.loads, open(a.code_use))}
    context = tuple(a.context.split("+"))
    train = list(csv.DictReader(open(a.train)))
    for r in train:  # attach the code-footprint fact to the training rows
        r["files_using"] = (use.get(r["case"]) or {}).get("files_using")
    table = cost_tables(train, context, a.smooth)
    brk = {d["case"]: d["size"] for d in map(json.loads, open(a.break_size))} if a.break_size else {}
    brk_of = lambda c: brk.get(c, "unknown")
    nbt = nb_tables(train, brk_of) if a.costs != "family" else None
    os.makedirs(a.out_dir, exist_ok=True)
    facts = []
    for r in labels:
        c = r["case"]
        rec = ev[c]["recovery"]
        e = rec["evidence"]
        bd = e.get("break_date")
        bd = datetime.fromisoformat(bd.replace("Z", "+00:00")) if bd else None
        dep = r["dependency"]
        newer, first = newer_available((vers.get(dep) or {}).get("versions"), rec["new_version"], bd, a.newer, a.window_days)
        u = use.get(c, {}).get("used_directly")
        fam = family(r["claude_failure_state"])
        size, foot = major(r["update_type"]), footprint(use.get(c, {}).get("files_using"))
        used = u is not False
        allowed = [s for s in STRATEGIES if {"keep-old-version": True, "wait-for-upstream-patch": bool(newer),
                   "remove-dependency": not used, "adopt-with-build-changes": not (fam == "api-broken" and used),
                   "adopt-with-code-changes": used}[s]]
        accept = 0
        if a.costs == "family":
            costs = table(project_of(r))(context_keys(fam, size, foot, context))
        else:
            costs, accept = nb_costs(nbt(project_of(r))(features(fam, r["update_type"], brk_of(c)), allowed), a.costs)
        extra = (["major-update"] if size == "major" else []) + (["small-code-footprint"] if foot == "small" else []) \
            + (["large-break"] if brk_of(c) == "large" else [])
        # unknown facts: assume a newer version is NOT available and the library IS used
        # (the conservative choice: neither unlocks an extra action)
        open(os.path.join(a.out_dir, c + ".pddl"), "w").write(problem(c, fam, bool(newer), used, costs, extra, accept))
        facts.append({"case": c, "project": r["project"], "family": fam, "developer": r["claude_recovery"],
                      "newer_available": "" if newer is None else int(newer), "first_newer": first,
                      "used_directly": "" if u is None else int(u), "update_size": size, "footprint": foot, "break_size": brk_of(c), "cost_accept": accept,
                      **{f"cost_{s}": costs[s] for s in STRATEGIES}})
    with open(os.path.join(a.out_dir, "facts.csv"), "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(facts[0]))
        w.writeheader(); w.writerows(facts)
    n = len(facts)
    print(f"{n} problems -> {a.out_dir} | newer-version-available: {sum(1 for x in facts if x['newer_available'] == 1)} "
          f"(unknown {sum(1 for x in facts if x['newer_available'] == '')}) | used directly: "
          f"{sum(1 for x in facts if x['used_directly'] == 1)} (unknown {sum(1 for x in facts if x['used_directly'] == '')})")


if __name__ == "__main__":
    main()
