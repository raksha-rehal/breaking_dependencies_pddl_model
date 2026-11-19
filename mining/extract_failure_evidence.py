"""Extract failure-state evidence from BUMP reproduction logs.

Usage: python mining/extract_failure_evidence.py <bump_dir> <sample_csv> <evidence_jsonl>

For each case: matches the breaking build log against a list of failure-state
patterns (candidate codes, finer than BUMP's failureCategory), keeps up to 12
distinctive [ERROR] lines as evidence, and adds japicmp element patterns when
BUMP has them. Output is evidence for labelling, not final labels.
"""
import csv, json, os, re, sys
from collections import Counter

# (code, regex). Codes are candidate failure states; a case can match several.
PATTERNS = [
    # compilation: API change in the library
    ("api.package-removed", r"package [\w.]+ does not exist"),
    ("api.symbol-removed", r"cannot find symbol|cannot access [\w.]+|class file for [\w.]+ not found"),
    ("api.signature-changed", r"cannot be applied to|no suitable (method|constructor)|incompatible types|"
                              r"has private access|is not public in|might not have been initialized|"
                              r"cannot be converted to|is already defined|reference to \w+ is ambiguous"),
    ("api.type-hierarchy-changed", r"is not abstract and does not override|does not override or implement|"
                                   r"cannot inherit from final|overridden method|incompatible with|"
                                   r"name clash|is not an enclosing class"),
    ("api.exception-changed", r"unreported exception|exception [\w.]+ is never thrown"),
    # Java / bytecode level
    ("toolchain.binary-version", r"class file has wrong version|has been compiled by a more recent version|"
                                 r"UnsupportedClassVersionError|major version \d+|release version \d+ not supported|"
                                 r"invalid target release|compiled with an incompatible version of Kotlin"),
    ("build.annotation-processor", r"Couldn't retrieve @\w+ annotation|annotation processor|"
                                   r"Annotation processing|No implementation was created for"),
    # runtime linkage problems surfacing in tests
    ("runtime.linkage-error", r"NoSuchMethodError|NoClassDefFoundError|ClassNotFoundException|NoSuchFieldError|"
                              r"AbstractMethodError|IncompatibleClassChangeError|LinkageError"),
    ("runtime.class-cast", r"ClassCastException"),
    ("runtime.init-error", r"ExceptionInInitializerError|BeanInstantiationException|BeanCreationException|"
                           r"BeanDefinitionStoreException|UnsatisfiedDependencyException|ApplicationContextException"),
    ("runtime.serialization", r"InvalidClassException|JAXBException|JsonMappingException|"
                              r"MismatchedInputException|XmlPullParserException|SerializationException"),
    ("test.assertion-failed", r"AssertionError|AssertionFailedError|ComparisonFailure|expected:<|"
                              r"Expected: |but was:"),
    ("test.fork-crashed", r"SurefireBooterForkException|The forked VM terminated|ExecutionException The forked"),
    # enforcer rules
    ("enforcer.upper-bound", r"RequireUpperBoundDeps|Require upper bound dependencies error"),
    ("enforcer.convergence", r"DependencyConvergence|Dependency convergence error"),
    ("enforcer.banned-dependency", r"BannedDependencies|Found Banned Dependency"),
    ("enforcer.bytecode-version", r"EnforceBytecodeVersion|Restricted to JDK|bytecode version"),
    ("enforcer.java-or-maven-version", r"RequireJavaVersion|RequireMavenVersion|Detected JDK Version"),
    ("enforcer.duplicate-classes", r"BanDuplicateClasses|Duplicate classes found"),
    ("enforcer.platform-version", r"requires Jenkins [\d.]+ or higher|validate-hpi"),
    ("enforcer.other-rule", r"Rule \d+: [\w.]+ failed"),
    # lock / resolution / werror
    ("lock.version-mismatch", r"The following dependencies differ|Dependencies differ|lock file"),
    ("resolution.artifact-unavailable", r"Could not resolve dependencies|could not be resolved|Could not find artifact|"
                                        r"Non-resolvable (import|parent) POM|Could not transfer artifact"),
    ("resolution.managed-version-missing", r"'dependencies\.dependency\.version' for [\w.:-]+ is missing"),
    ("werror.deprecation", r"\[(deprecation|removal)\]|has been deprecated|deprecated and marked for removal"),
    ("werror.warnings-as-errors", r"warnings found and -Werror specified"),
    # static analysis / other plugins
    ("plugin.static-analysis", r"(spotbugs|findbugs|checkstyle|pmd|errorprone|error-prone|revapi|japicmp|"
                               r"animal-sniffer)[\w-]*-plugin[^\n]*(failed|violation|error)"),
    ("plugin.goal-failed-other", r"Failed to execute goal (?!org\.apache\.maven\.plugins:maven-(compiler|surefire|failsafe|enforcer))"),
]
COMPILED = [(c, re.compile(p, re.I if c.startswith("plugin") else 0)) for c, p in PATTERNS]
NOISE = re.compile(r"re-run Maven|Help 1|For more information|After correcting|mvn <args>|^\[ERROR\]\s*$|"
                   r"-> \[Help|full stack trace|debug logging")


def failing_plugin(text):
    m = re.search(r"Failed to execute goal ([\w.-]+:[\w.-]+):[\w.-]+:([\w-]+)", text)
    return f"{m.group(1)}:{m.group(2)}" if m else ""


def evidence_lines(lines, k=12):
    out, seen = [], set()
    for l in lines:
        if "[ERROR]" not in l or NOISE.search(l):
            continue
        key = re.sub(r"\[\d+,\d+\]|\d+", "#", l.split("]", 1)[-1]).strip()[:120]
        if key in seen:
            continue
        seen.add(key); out.append(l.strip()[:300])
        if len(out) == k:
            break
    return out


def write_evidence(path, section, recs):
    """Store recs (dicts with "case") under <section> in the shared evidence JSONL, keeping other sections."""
    old = {}
    if os.path.exists(path):
        old = {d["case"]: d for d in map(json.loads, open(path))}
    with open(path, "w") as out:
        for rec in recs:
            row = old.get(rec["case"], {"case": rec["case"]})
            row[section] = {k: v for k, v in rec.items() if k != "case"}
            out.write(json.dumps(row) + "\n")


def main(bump_dir, sample_csv, out_jsonl):
    japi = json.load(open(os.path.join(bump_dir, "RQData", "japicmp-results.json")))
    logs = os.path.join(bump_dir, "reproductionLogs", "successfulReproductionLogs")
    rows = list(csv.DictReader(open(sample_csv)))
    stats = Counter()
    recs = []
    for r in rows:
        path = os.path.join(logs, r["case"] + ".log")
        text = open(path, errors="replace").read() if os.path.exists(path) else ""
        codes = [c for c, rx in COMPILED if rx.search(text)]
        # the generic goal-failed code only matters if nothing more specific matched
        specific = [c for c in codes if c != "plugin.goal-failed-other"]
        codes = specific or codes
        # deprecation warnings are only a failure state when warnings are fatal
        if "werror.warnings-as-errors" not in codes and "werror.deprecation" in codes:
            codes.remove("werror.deprecation")
        # 'other-rule' is redundant once a named enforcer rule matched
        if "enforcer.other-rule" in codes and any(c.startswith("enforcer.") and c != "enforcer.other-rule" for c in codes):
            codes.remove("enforcer.other-rule")
        stats.update(codes or ["(none)"])
        j = japi.get(r["case"], {})
        rec = {
            "case": r["case"], "failure_category": r["failure_category"],
            "dependency": f'{r["group_id"]}:{r["artifact_id"]}',
            "versions": f'{r["previous_version"]} -> {r["new_version"]}', "update_type": r["update_type"],
            "log_found": bool(text), "failing_plugin": failing_plugin(text),
            "candidate_states": codes,
            "japicmp_patterns": sorted(set(j.get("elementPatterns", {}).values()))[:8],
            "error_lines": evidence_lines(text.splitlines()),
        }
        recs.append(rec)
    write_evidence(out_jsonl, "failure", recs)
    print(f"{len(rows)} cases written to {out_jsonl}")
    for c, k in stats.most_common():
        print(f"  {c:36s} {k}")


if __name__ == "__main__":
    if len(sys.argv) != 4:
        sys.exit(__doc__)
    main(*sys.argv[1:])
