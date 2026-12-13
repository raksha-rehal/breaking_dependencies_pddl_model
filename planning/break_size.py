"""How big is each break? Counted from BUMP's reproduction log of the breaking build.

Usage: python planning/break_size.py <bump_dir> <cases_csv> <out_jsonl>

Per case:
  compile_errors       compiler [ERROR] lines that point at a source location (file.java:[l,c]),
                       counted once per distinct location (Maven prints them twice)
  compile_error_files  distinct source files with a compile error
  test_failures        failing + erroring tests (largest "Tests run: ..., Failures: F, Errors: E"
                       summary in the log; module summaries, not per-class lines)
  tests_run            tests run in that summary
  enforcer_rules       distinct enforcer rules reported as failed
  size                 small / large / unknown:
                       compilation: small if <= SMALL_FILES files with errors
                       tests:       small if <= SMALL_TESTS failing tests
                       enforcer:    small if 1 failed rule
                       other / no log: unknown
Thresholds are fixed before looking at developer choices (one file / a couple of tests is a
change a maintainer can make in minutes).
"""
import csv, json, os, re, sys

SMALL_FILES = 2
SMALL_TESTS = 2
LOC = re.compile(r"^\[ERROR\]\s+(/\S+?\.(?:java|kt|groovy|scala)):\[(\d+)(?:,(\d+))?\]", re.M)
SUMMARY = re.compile(r"Tests run:\s*(\d+),\s*Failures:\s*(\d+),\s*Errors:\s*(\d+)(?:,\s*Skipped:\s*\d+)?\s*$", re.M)
RULE = re.compile(r"Rule \d+: ([\w.]+) failed", re.M)


def measure(text, category):
    locs = {(f, l, c) for f, l, c in LOC.findall(text)}
    files = {f for f, _, _ in locs}
    sums = [(int(r), int(f) + int(e)) for r, f, e in SUMMARY.findall(text)]
    run, failing = max(sums, key=lambda x: (x[1], x[0])) if sums else (0, 0)
    rules = set(RULE.findall(text))
    out = {"compile_errors": len(locs), "compile_error_files": len(files), "test_failures": failing,
           "tests_run": run, "enforcer_rules": len(rules)}
    if not text:
        size = "unknown"
    elif category == "COMPILATION_FAILURE" and files:
        size = "small" if len(files) <= SMALL_FILES else "large"
    elif category == "TEST_FAILURE" and failing:
        size = "small" if failing <= SMALL_TESTS else "large"
    elif category == "ENFORCER_FAILURE" and rules:
        size = "small" if len(rules) == 1 else "large"
    else:
        size = "unknown"
    out["size"] = size
    return out


def main(bump, cases_csv, out):
    logs = os.path.join(bump, "reproductionLogs", "successfulReproductionLogs")
    rows = list(csv.DictReader(open(cases_csv)))
    with open(out, "w") as f:
        for r in rows:
            p = os.path.join(logs, r["case"] + ".log")
            text = open(p, errors="replace").read() if os.path.exists(p) else ""
            f.write(json.dumps({"case": r["case"], **measure(text, r["failure_category"])}) + "\n")
    res = [json.loads(l) for l in open(out)]
    from collections import Counter
    print(len(res), "cases:", dict(Counter(x["size"] for x in res)))


if __name__ == "__main__":
    if len(sys.argv) != 4:
        sys.exit(__doc__)
    main(*sys.argv[1:])
