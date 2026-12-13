"""Does the project's own source code use the updated library directly?

Libraries are looked up on Maven Central, then on the Jenkins repository (repo.jenkins-ci.org).

Usage: python planning/code_use.py <cases_csv> <clones_dir> <jar_cache_dir> <out_jsonl> [--progress <task> <step>]

For each case: download the library's POM and jar (the version before the update) from Maven
Central, list the Java packages in the jar, and count the project's source files (.java, .kt,
.groovy, .scala) that import one of them at the breaking commit. A Maven plugin can't be used from
code; a POM-only artifact (BOM, parent) manages other libraries, so it is left undecided. Output, one JSON object per case:
  {"case", "packaging", "n_packages", "files_using", "used_directly", "note"}
used_directly is None when it couldn't be decided (no clone, no jar, commit missing).
"""
import csv, json, os, re, subprocess, sys, urllib.request, zipfile

REPOS = ["https://repo1.maven.org/maven2", "https://repo.jenkins-ci.org/public"]  # Maven Central, then Jenkins
SRC = ["*.java", "*.kt", "*.groovy", "*.scala"]


def get(url, path):
    if os.path.exists(path):
        return path if os.path.getsize(path) else None
    os.makedirs(os.path.dirname(path), exist_ok=True)
    try:
        with urllib.request.urlopen(url, timeout=120) as r, open(path, "wb") as f:
            f.write(r.read())
        return path
    except Exception:
        open(path, "wb").close()  # remember the miss
        return None


def packages(jar):
    pk = set()
    with zipfile.ZipFile(jar) as z:
        for n in z.namelist():
            if n.endswith(".class") and "/" in n and not n.startswith(("META-INF/", "module-info")):
                pk.add(n.rsplit("/", 1)[0].replace("/", "."))
    # keep only top-most packages (a parent covers its children in an import prefix search)
    return sorted(p for p in pk if not any(p != q and p.startswith(q + ".") for q in pk))


def check(r, clones, cache):
    g, a, v = r["group_id"], r["artifact_id"], r["previous_version"]
    out = {"case": r["case"], "packaging": None, "n_packages": 0, "files_using": None, "used_directly": None, "note": ""}
    rel = f'{g.replace(".", "/")}/{a}/{v}/{a}-{v}'
    pom = base = None
    for k, repo_url in enumerate(REPOS):
        pom = get(f"{repo_url}/{rel}.pom", os.path.join(cache, g, a, v, f"{a}-{v}.{k}.pom"))
        if pom:
            base = f"{repo_url}/{rel}"
            break
    pk = re.search(r"<packaging>\s*([\w-]+)\s*</packaging>", open(pom, errors="replace").read()) if pom else None
    out["packaging"] = pk.group(1) if pk else ("jar" if pom else None)
    if out["packaging"] == "maven-plugin":
        out.update(used_directly=False, files_using=0, note="maven-plugin artifact: not usable from code")
        return out
    if out["packaging"] == "pom":
        # a BOM / parent manages other libraries that the code may well import: undecided
        out["note"] = "pom artifact (BOM/parent): manages other libraries, undecided"
        return out
    jar = get(base + ".jar", os.path.join(cache, g, a, v, f"{a}-{v}.jar")) if base else None
    if not jar:
        out["note"] = "no jar on Maven Central"
        return out
    try:
        pkgs = packages(jar)
    except zipfile.BadZipFile:
        out["note"] = "unreadable jar"
        return out
    out["n_packages"] = len(pkgs)
    if not pkgs:
        out.update(used_directly=False, files_using=0, note="jar has no classes")
        return out
    repo = os.path.join(clones, f'{r["org"]}__{r["project"]}')
    if not os.path.isdir(os.path.join(repo, ".git")):
        out["note"] = "no clone"
        return out
    if subprocess.run(["git", "-C", repo, "cat-file", "-e", r["case"] + "^{commit}"], capture_output=True).returncode:
        out["note"] = "breaking commit missing"
        return out
    rx = r"^\s*import\s+(static\s+)?(" + "|".join(re.escape(p) for p in pkgs) + r")\."
    res = subprocess.run(["git", "-C", repo, "grep", "-l", "-E", rx, r["case"], "--"] + SRC,
                         capture_output=True, text=True)
    n = len([l for l in res.stdout.splitlines() if l.strip()])
    out.update(files_using=n, used_directly=n > 0)
    return out


def main(cases_csv, clones, cache, out_jsonl, task=None, step=None):
    rows = list(csv.DictReader(open(cases_csv)))
    with open(out_jsonl, "w") as f:
        for i, r in enumerate(rows, 1):
            f.write(json.dumps(check(r, clones, cache)) + "\n")
            if task and (i % 10 == 0 or i == len(rows)):
                subprocess.run([sys.executable, os.path.join(os.path.dirname(__file__), "..", ".claude", "progress.py"),
                                task, "step", step, str(i), str(len(rows))], check=False)
    res = [json.loads(l) for l in open(out_jsonl)]
    print(f"{len(res)} cases: used directly {sum(1 for x in res if x['used_directly'])}, "
          f"not used {sum(1 for x in res if x['used_directly'] is False)}, undecided {sum(1 for x in res if x['used_directly'] is None)}")


if __name__ == "__main__":
    args = sys.argv[1:]
    task = step = None
    if "--progress" in args:
        i = args.index("--progress"); task, step = args[i + 1], args[i + 2]; del args[i:i + 3]
    if len(args) != 4:
        sys.exit(__doc__)
    main(*args, task=task, step=step)
