"""Release history (version + release date) of each updated dependency.

Usage: python planning/maven_versions.py <cases_csv> <out_json> [--progress <task> <step>]

For every dependency in <cases_csv>, the version list comes from maven-metadata.xml on Maven
Central (repo1.maven.org), or on the Jenkins repository (repo.jenkins-ci.org) for Jenkins
artifacts. Release dates are fetched only for versions newer than the oldest "previous
version" among the cases: on Central, the Last-Modified date of the version's POM; on Jenkins,
the "created" date from its storage API (its Last-Modified header is the cache time).
(The search.maven.org API also gives dates, but answered in ~90 s per request on Dec 13, 2026.)

Writes {"<groupId>:<artifactId>": {"repo": "central"|"jenkins", "versions": [[version, epoch_ms|null], ...]}}
sorted by release date. Existing entries are kept (a cache). Maven repositories change, so the
saved file is the snapshot the planning facts are built from.
"""
import csv, json, os, re, subprocess, sys, urllib.request
from concurrent.futures import ThreadPoolExecutor
from email.utils import parsedate_to_datetime
from datetime import datetime

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "mining"))
from classify_recovery import vkey  # noqa: E402

CENTRAL = "https://repo1.maven.org/maven2"
JENKINS = "https://repo.jenkins-ci.org"


def http(url, method="GET"):
    for _ in range(3):
        try:
            req = urllib.request.Request(url, method=method)
            with urllib.request.urlopen(req, timeout=60) as r:
                return r.headers, r.read() if method == "GET" else b""
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return None, None
        except Exception:
            pass
    return None, None


def versions_of(group, artifact):
    path = f'{group.replace(".", "/")}/{artifact}'
    for repo, base in (("central", f"{CENTRAL}/{path}"), ("jenkins", f"{JENKINS}/releases/{path}")):
        _, body = http(f"{base}/maven-metadata.xml")
        if body:
            return repo, path, re.findall(r"<version>\s*([^<\s]+)\s*</version>", body.decode("utf-8", "replace"))
    return None, path, []


def release_ms(repo, path, artifact, v):
    if repo == "central":
        h, _ = http(f"{CENTRAL}/{path}/{v}/{artifact}-{v}.pom", "HEAD")
        lm = h and h.get("Last-Modified")
        return int(parsedate_to_datetime(lm).timestamp() * 1000) if lm else None
    _, body = http(f"{JENKINS}/api/storage/releases/{path}/{v}/{artifact}-{v}.pom")
    try:
        created = json.loads(body)["created"]
        return int(datetime.fromisoformat(created.replace("Z", "+00:00")).timestamp() * 1000)
    except Exception:
        return None


def main(cases_csv, out_json, task=None, step=None):
    oldest = {}
    for r in csv.DictReader(open(cases_csv)):
        dep = f'{r["group_id"]}:{r["artifact_id"]}'
        if dep not in oldest or vkey(r["previous_version"]) < vkey(oldest[dep]):
            oldest[dep] = r["previous_version"]
    cache = json.load(open(out_json)) if os.path.exists(out_json) else {}
    todo = sorted(d for d in oldest if d not in cache)
    with ThreadPoolExecutor(16) as pool:
        for i, dep in enumerate(todo, 1):
            g, a = dep.split(":", 1)
            repo, path, vs = versions_of(g, a)
            need = [v for v in vs if vkey(v) >= vkey(oldest[dep])]
            dates = dict(zip(need, pool.map(lambda v: release_ms(repo, path, a, v), need)))
            cache[dep] = {"repo": repo, "versions": sorted(([v, dates.get(v)] for v in vs),
                                                           key=lambda x: (x[1] is None, x[1] or 0))}
            if i % 5 == 0 or i == len(todo):
                json.dump(cache, open(out_json, "w"), indent=0, sort_keys=True)
                if task:
                    subprocess.run([sys.executable, os.path.join(os.path.dirname(__file__), "..", ".claude", "progress.py"),
                                    task, "step", step, str(i), str(len(todo))], check=False)
    json.dump(cache, open(out_json, "w"), indent=0, sort_keys=True)
    missing = [d for d in oldest if not cache[d]["versions"]]
    print(f"{len(oldest)} dependencies; jenkins: {sum(1 for d in oldest if cache[d]['repo'] == 'jenkins')}; "
          f"not found: {len(missing)} {missing[:8]}")


if __name__ == "__main__":
    args = sys.argv[1:]
    task = step = None
    if "--progress" in args:
        i = args.index("--progress"); task, step = args[i + 1], args[i + 2]; del args[i:i + 3]
    if len(args) != 2:
        sys.exit(__doc__)
    main(*args, task=task, step=step)
