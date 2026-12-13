"""Mine the developer's recovery for each BUMP case from project history.

Usage: python mining/classify_recovery.py <bump_dir> <clones_dir> <sample_csv> <evidence_jsonl> [--no-api]

Per case:
  1. Reads the breaking commit's diff to find which pom.xml line the bot changed
     (a version property like <jetty.version> or the <version> under the artifact).
  2. Gets the PR outcome (merged/closed, files changed) from the GitHub API via `gh`.
  3. Follows that same pom key through later commits on the default branch and
     records the first version change after the break, plus the value at HEAD.
  4. Proposes a recovery strategy from the codebook with the evidence behind it.

Proposed strategies (starting codebook; final labels are assigned by hand):
  keep-old-version, remove-dependency, adopt-with-build-changes,
  adopt-with-code-changes, wait-for-upstream-patch, unclear
Heuristic: versions set in a shared parent/BOM are flagged 'unclear' for manual review.
"""
import csv, json, os, re, subprocess, sys
from functools import lru_cache

BUILD_FILE = re.compile(r"(^|/)(pom\.xml|.*\.gradle(\.kts)?|.*\.properties|.*lock.*|\.mvn/.*)$")
CODE_FILE = re.compile(r"\.(java|kt|scala|groovy)$")


def git(repo, *args):
    r = subprocess.run(["git", "-C", repo, *args], capture_output=True, text=True, errors="replace")
    return r.stdout if r.returncode == 0 else ""


def gh_json(path):
    r = subprocess.run(["gh", "api", path], capture_output=True, text=True)
    return json.loads(r.stdout) if r.returncode == 0 else None


@lru_cache(maxsize=None)
def gh_pages(path):
    r = subprocess.run(["gh", "api", "--paginate", path], capture_output=True, text=True)
    if r.returncode != 0:
        return []
    out = []
    for chunk in re.split(r"(?<=\])\s*(?=\[)", r.stdout.strip()):
        out.extend(json.loads(chunk))
    return out


def vkey(v):
    """Rough version ordering key: all numeric parts (so 5.3.2-2 > 5.3.2-1); a SNAPSHOT sorts
    just below its release (3.1.1-SNAPSHOT < 3.1.1)."""
    nums = [int(x) for x in re.findall(r"\d+", v)][:6]
    nums += [0] * (6 - len(nums))
    return nums + [0 if "SNAPSHOT" in v.upper() else 1]


def find_pom_key(repo, commit, artifact, new_version):
    """Return (file, kind, key) describing what the bot changed."""
    diff = git(repo, "show", "--format=", "-U6", commit, "--", "*pom.xml")
    cur_file = None
    hunk = []
    for line in diff.splitlines() + ["diff --git END"]:
        if line.startswith("diff --git"):
            if cur_file and hunk:
                text = "\n".join(hunk)
                m = re.search(r"^\+\s*<([\w.\-]+)>\s*" + re.escape(new_version) + r"\s*</\1>", text, re.M)
                if m:
                    tag = m.group(1)
                    if tag != "version":
                        return cur_file, "property", tag
                    return cur_file, "artifact", artifact
            hunk = []
            m = re.search(r" b/(.+)$", line)
            cur_file = m.group(1) if m else None
        else:
            hunk.append(line)
    return None, None, None


def read_value(repo, rev, path, kind, key):
    content = git(repo, "show", f"{rev}:{path}")
    if not content:
        return None
    if kind == "property":
        m = re.search(r"<" + re.escape(key) + r">\s*([^<\s]+)\s*</" + re.escape(key) + ">", content)
        return m.group(1) if m else None
    m = re.search(r"<artifactId>\s*" + re.escape(key) + r"\s*</artifactId>\s*(?:<[^>]+>[^<]*</[^>]+>\s*)*?"
                  r"<version>\s*([^<\s]+)\s*</version>", content)
    if not m:
        return None
    v = m.group(1)
    pm = re.fullmatch(r"\$\{([\w.\-]+)\}", v)
    if pm:
        pv = re.search(r"<" + re.escape(pm.group(1)) + r">\s*([^<\s]+)\s*</", content)
        return pv.group(1) if pv else v
    return v


BOT = re.compile(r"\[bot\]|dependabot|renovate|github-actions|snyk", re.I)


# windows (days after the break) for which project activity is recorded; see prelabel.py
ACTIVITY_WINDOWS = (30, 60, 90, 180, 365)


def human_commits(repo, since, days=180):
    """Non-bot commits on the default branch in the `days` after `since` (project activity)."""
    from datetime import datetime, timedelta
    end = (datetime.fromisoformat(since) + timedelta(days=days)).isoformat()
    log = git(repo, "log", "--first-parent", "--format=%an|%ae|%s", f"--since={since}", f"--until={end}", "HEAD")
    return sum(1 for line in log.splitlines() if not BOT.search(line))


def merged_version(repo, merge_sha, new_version):
    """Version a merged PR actually landed. Renovate/Dependabot re-target open PRs to newer
    releases, so a merged PR may install a later version than the breaking one."""
    if not merge_sha:
        return None
    d = git(repo, "diff", f"{merge_sha}^1", merge_sha, "--", "*pom.xml")
    if not d or new_version in d:
        return new_version if d else None
    added = re.findall(r"^\+\s*<[\w.\-]+>\s*(\d[\w.\-]*)\s*</", d, re.M)
    return max(added, key=vkey) if added else None


def rev_at(repo, since, days):
    """Last default-branch commit before `since` + `days`."""
    from datetime import datetime, timedelta
    t = (datetime.fromisoformat(since) + timedelta(days=days)).isoformat()
    return git(repo, "rev-list", "-1", "--first-parent", f"--before={t}", "HEAD").strip()


def version_at(repo, rev, artifact):
    """Version declared for `artifact` in any pom at `rev` (resolves one ${property}); None if absent."""
    if not rev:
        return None
    out = git(repo, "grep", "-h", "-A3", f"<artifactId>{artifact}</artifactId>", rev, "--", "*pom.xml")
    m = re.search(r"<version>\s*([^<\s]+)\s*</version>", out)
    if not m:
        return None
    v = m.group(1)
    pm = re.fullmatch(r"\$\{([\w.\-]+)\}", v)
    if pm:
        pv = re.search(r"<" + re.escape(pm.group(1)) + r">\s*([^<\s]+)\s*</",
                       git(repo, "grep", "-h", f"<{pm.group(1)}>", rev, "--", "*pom.xml"))
        return pv.group(1) if pv else v
    return v


def changed_files(repo, sha):
    """Files changed by a commit relative to its first parent (works for merge commits)."""
    return git(repo, "diff", "--name-only", f"{sha}^1", sha).split()


def artifact_in_build_files(repo, rev, artifact):
    out = git(repo, "grep", "-l", "-F", f"<artifactId>{artifact}</artifactId>", rev, "--", "*pom.xml")
    return bool(out.strip())


def days_between(a, b):
    from datetime import datetime
    try:
        return (datetime.fromisoformat(b) - datetime.fromisoformat(a)).days
    except (TypeError, ValueError):
        return None


def removal_commit(repo, artifact, since):
    """First default-branch commit after `since` that removed the artifact from a pom (pickaxe search)."""
    out = git(repo, "log", "--first-parent", "--reverse", "--format=%H %cI", f"--since={since}",
              "-S", f"<artifactId>{artifact}</artifactId>", "HEAD", "--", "*pom.xml")
    for line in out.splitlines():
        sha, date = line.split()
        if not artifact_in_build_files(repo, sha, artifact):
            files = changed_files(repo, sha)
            return {"sha": sha, "date": date, "subject": git(repo, "show", "-s", "--format=%s", sha).strip()[:120],
                    "code_files_changed": sum(1 for f in files if CODE_FILE.search(f))}
    return None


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


def main(bump_dir, clones_dir, sample_csv, out_jsonl, use_api=True):
    rows = list(csv.DictReader(open(sample_csv)))
    recs = []
    for r in rows:
        rec = classify(r, clones_dir, use_api)
        recs.append(rec)
        print(f'{r["case"][:10]} {r["org"]}/{r["project"]:35.35s} {rec["proposed_strategy"]:26s} {rec["reason"][:70]}')
    write_evidence(out_jsonl, "recovery", recs)


def classify(r, clones_dir, use_api):
    repo = os.path.join(clones_dir, f'{r["org"]}__{r["project"]}')
    pr = r["pr_url"].rstrip("/").split("/")[-1]
    rec = {"case": r["case"], "project": f'{r["org"]}/{r["project"]}', "dependency": r["artifact_id"],
           "previous_version": r["previous_version"], "new_version": r["new_version"], "pr": pr,
           "proposed_strategy": "unclear", "reason": "", "evidence": {}}
    ev = rec["evidence"]

    if use_api:
        p = gh_json(f'repos/{r["org"]}/{r["project"]}/pulls/{pr}')
        if p:
            ev["pr_state"] = "merged" if p.get("merged_at") else p.get("state")
            ev["pr_closed_at"] = p.get("closed_at")
            ev["pr_created_at"] = p.get("created_at")
            ev["pr_merged_at"] = p.get("merged_at")
            ev["pr_merge_sha"] = p.get("merge_commit_sha") if p.get("merged_at") else None
            files = [f["filename"] for f in gh_pages(f'repos/{r["org"]}/{r["project"]}/pulls/{pr}/files')]
            ev["pr_code_files"] = [f for f in files if CODE_FILE.search(f)][:15]
            ev["pr_build_files"] = [f for f in files if BUILD_FILE.search(f)][:15]
            ev["pr_n_files"] = len(files)
            commits = gh_pages(f'repos/{r["org"]}/{r["project"]}/pulls/{pr}/commits')
            ev["pr_n_commits"] = len(commits)
            ev["pr_human_commits"] = sum(1 for c in commits if not re.search(
                r"\[bot\]|dependabot|renovate", (c.get("author") or {}).get("login", "") + c["commit"]["author"]["name"], re.I))

    if not os.path.isdir(os.path.join(repo, ".git")):
        rec["reason"] = "no clone"
        return rec
    if not git(repo, "cat-file", "-t", r["case"]).strip():
        landed = merged_version(repo, ev.get("pr_merge_sha"), r["new_version"]) if ev.get("pr_state") == "merged" else None
        if landed and vkey(landed) > vkey(r["new_version"]):
            rec["proposed_strategy"] = "wait-for-upstream-patch"
            rec["reason"] = f"PR merged, but the bot had re-targeted it to {landed} (breaking {r['new_version']} never landed)"
        elif ev.get("pr_state") == "merged":  # squash-merged PR: classify from the PR's files
            code = ev.get("pr_code_files")
            rec["proposed_strategy"] = "adopt-with-code-changes" if code else "adopt-with-build-changes"
            rec["reason"] = f"PR merged (breaking commit not in clone); {ev.get('pr_n_files')} files, {len(code or [])} source"
        else:
            rec["reason"] = "breaking commit not available"
        # break date: the breaking commit's date from the GitHub API (bots rebase their PRs, so PR
        # creation can be months earlier than the breaking version); PR creation as last resort
        cm = gh_json(f'repos/{r["org"]}/{r["project"]}/commits/{r["case"]}') if use_api else None
        bd, src = ((cm or {}).get("commit", {}).get("committer", {}).get("date") or ""), "breaking_commit_api"
        if not bd:
            bd, src = ev.get("pr_created_at") or "", "pr_created_at"
        bd = bd.replace("Z", "+00:00")
        if bd:
            ev["break_date"], ev["break_date_source"] = bd, src
            ev["human_commits_180d"] = human_commits(repo, bd)
            ev["human_commits_by_days"] = {str(d): human_commits(repo, bd, d) for d in ACTIVITY_WINDOWS}
            if ev.get("pr_state") == "merged":
                ev["merge_lag_days"] = days_between(bd, (ev.get("pr_merged_at") or "").replace("Z", "+00:00"))
            else:
                v180 = version_at(repo, rev_at(repo, bd, 180), r["artifact_id"])
                ev["version_at_day180"] = v180
                if v180 == r["previous_version"]:
                    rec["proposed_strategy"] = "keep-old-version"
                    rec["reason"] = f"PR {ev.get('pr_state')}; still {v180} 180 days after the break (break date: {src})"
        return rec

    head = git(repo, "rev-parse", "HEAD").strip()
    ev["head_date"] = git(repo, "show", "-s", "--format=%cI", head).strip()
    break_date = git(repo, "show", "-s", "--format=%cI", r["case"]).strip()
    ev["break_date"] = break_date
    ev["break_date_source"] = "breaking_commit"
    if ev.get("pr_state") == "merged":
        ev["merge_lag_days"] = days_between(break_date, (ev.get("pr_merged_at") or "").replace("Z", "+00:00"))
    ev["human_commits_180d"] = human_commits(repo, break_date)
    ev["human_commits_by_days"] = {str(d): human_commits(repo, break_date, d) for d in ACTIVITY_WINDOWS}
    path, kind, key = find_pom_key(repo, r["case"], r["artifact_id"], r["new_version"])
    ev["pom_key"] = f"{path}:{kind}:{key}" if path else None
    ev["artifact_at_head"] = artifact_in_build_files(repo, "HEAD", r["artifact_id"])

    if not path:
        rec["reason"] = "could not find the changed pom line (BOM/parent-managed or unusual layout)"
        return rec

    # version history of that key on the default branch, after the break
    since_ref = ev.get("pr_merge_sha") if ev.get("pr_state") == "merged" else None
    log = git(repo, "log", "--first-parent", "--reverse", "--format=%H %cI", f"--since={break_date}", "HEAD", "--", path)
    first_change = None
    prev_val = read_value(repo, f"{r['case']}^", path, kind, key) or r["previous_version"]
    for line in log.splitlines():
        sha, date = line.split()
        val = read_value(repo, sha, path, kind, key)
        if val and val != prev_val and val != r["previous_version"]:
            first_change = {"sha": sha, "date": date, "value": val,
                            "files": [f for f in changed_files(repo, sha) if BUILD_FILE.search(f) or CODE_FILE.search(f)][:30],
                            "n_code_files": sum(1 for f in changed_files(repo, sha) if CODE_FILE.search(f))}
            break
    head_val = read_value(repo, "HEAD", path, kind, key)
    ev["head_value"] = head_val
    if first_change:
        first_change["lag_days"] = days_between(break_date, first_change["date"])
    ev["first_change_after_break"] = first_change
    if not ev["artifact_at_head"]:
        rm = removal_commit(repo, r["artifact_id"], break_date)
        if rm:
            rm["lag_days"] = days_between(break_date, rm["date"])
        ev["removal"] = rm

    merged = ev.get("pr_state") == "merged"
    newv, oldv = r["new_version"], r["previous_version"]
    landed = merged_version(repo, ev.get("pr_merge_sha"), newv) if merged else None
    if merged and landed and vkey(landed) > vkey(newv):
        rec["proposed_strategy"] = "wait-for-upstream-patch"
        rec["reason"] = f"PR merged, but the bot had re-targeted it to {landed} (breaking {newv} never landed)"
    elif (not merged and not ev["artifact_at_head"] and head_val is None and
          (not first_change or (ev.get("removal") and ev["removal"]["date"] < first_change["date"]))):
        rm = ev.get("removal") or {}
        rec["proposed_strategy"] = "remove-dependency"
        rec["reason"] = f'artifact gone at HEAD; removed {rm.get("date", "?")[:10]} (lag {rm.get("lag_days")} d): {rm.get("subject", "")}'
    elif merged:
        code = ev.get("pr_code_files")
        if code:
            rec["proposed_strategy"] = "adopt-with-code-changes"
            rec["reason"] = f"PR merged with {len(code)} source file(s) changed"
        elif ev.get("pr_n_files", 0) > 1 or ev.get("pr_human_commits", 0) > 0:
            rec["proposed_strategy"] = "adopt-with-build-changes"
            rec["reason"] = f'PR merged, {ev.get("pr_n_files")} build/config files, {ev.get("pr_human_commits")} human commits'
        else:
            rec["proposed_strategy"] = "adopt-with-build-changes"
            rec["reason"] = "PR merged with only the version bump (check for follow-up fix commits)"
    elif first_change and vkey(first_change["value"]) > vkey(newv) and first_change["n_code_files"]:
        rec["proposed_strategy"] = "adopt-with-code-changes"
        rec["reason"] = (f'PR not merged; later adopted {first_change["value"]} with {first_change["n_code_files"]} '
                         f'source files changed (lag {first_change["lag_days"]} d)')
    elif first_change and vkey(first_change["value"]) > vkey(newv):
        rec["proposed_strategy"] = "wait-for-upstream-patch"
        rec["reason"] = f'PR not merged; later adopted {first_change["value"]} on {first_change["date"][:10]} (lag {first_change["lag_days"]} d)'
    elif first_change and vkey(first_change["value"]) < vkey(newv):
        rec["proposed_strategy"] = "keep-old-version"
        rec["reason"] = (f'PR {ev.get("pr_state")}; stayed on the old line, moved to {first_change["value"]} '
                         f'(lag {first_change["lag_days"]} d)')
    elif first_change and first_change["value"] == newv:
        rec["proposed_strategy"] = "adopt-with-code-changes" if first_change["n_code_files"] else "adopt-with-build-changes"
        rec["reason"] = f"breaking version adopted in a separate commit {first_change['sha'][:8]}"
    elif head_val and vkey(head_val) <= vkey(oldv) or (head_val and not first_change):
        rec["proposed_strategy"] = "keep-old-version"
        rec["reason"] = f"PR {ev.get('pr_state')}; value at HEAD {head_val}"
    elif head_val is None and path:
        rec["reason"] = "pom key disappeared (moved to parent/BOM?)"
    else:
        rec["reason"] = f"first change {first_change}; head {head_val}"
    return rec


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    if len(args) != 4:
        sys.exit(__doc__)
    main(*args, use_api="--no-api" not in sys.argv)
