# Breaking dependency updates as classical planning

CISC 834 (Release Engineering) individual project, Queen's University.

When a dependency update breaks a project's CI build, developers recover in one of a few ways. This project models that recovery as a **classical planning problem**:
- the failing build is the initial state;
- a passing build is the goal;
- recovery strategies are actions (PDDL, solved with Fast Downward).

Data: [BUMP](https://github.com/chains-project/bump) (Reyes et al., SANER 2024), 571 reproducible breaking dependency updates from 153 Java projects.

| RQ | Question | Status |
|---|---|---|
| RQ1 | What failure states and recovery actions describe breaking dependency updates? | Labels and stats done; PDDL domain drafted |
| RQ2 | How often does a planner choose the same recovery as developers, and how does it compare to LLM agents? | Not started |
| RQ3 | When plans or agents fail, how do they fail? | Not started |

## RQ1 results (120 cases, 86 projects)

**Method.**
- **Sample:** a stratified sample of BUMP cases (at most 2 per project), drawn in two rounds: 99 cases with seed 834, then 21 with seed 835.
- **Failure state:** read from the BUMP reproduction log.
- **Developer's recovery:** mined from the project's git history and its GitHub PR, within **90 days (3 months)** of the breaking commit.
- **Labelling:** labels were assigned with an LLM (Claude) using `analysis/codebook.md`. A second LLM (Claude Sonnet) independently labelled every case from the raw evidence, blind to the first labels. Disagreements were adjudicated against the git history. The decisions are in `data/rq1/overrides.csv`.

**Saturation.** The last 30 cases add no new failure state, failure family or recovery strategy.

![saturation](analysis/figures/saturation.png)

**Catalogue.**
- 21 failure states in 9 families.
- 5 recovery strategies.

| Recovery strategy (3-month window) | Cases | % |
|---|---|---|
| Keep old version | 47 | 39.2 |
| No response (no human commits within 3 months) | 31 | 25.8 |
| Adopt + build changes only | 13 | 10.8 |
| Adopt + code changes | 12 | 10.0 |
| Wait for upstream patch (adopt a later release) | 10 | 8.3 |
| Remove dependency | 2 | 1.7 |
| Unclear (repository deleted) | 5 | 4.2 |

- The recovery is identified in 84 cases (70%). Of these, **70% did not adopt the breaking version**: they kept the old version, waited for a patch or removed the dependency.
- Adoption depends on the kind of failure (χ², p = .008, α = .01): test failures were almost never adopted (2 of 24), enforcer failures most often (10 of 18), compilation failures in between (12 of 36). Cases are clustered by project, so treat p as approximate.

**Agreement** (Cohen's κ, blind second labeller, measured with the 6-month rule it was given):

| Round | Cases | Recovery | Failure state | Failure family |
|---|---|---|---|---|
| 1 (codebook v1) | 99 | 0.82 | 0.79 | 0.89 |
| 2 (codebook v2) | 21 | 0.88 | 0.78 | 1.00 |

Both labellers are LLMs, so this is not human inter-rater agreement.

**Sensitivity to the recovery window:**

| Window | Keep | Wait | Remove | Adopt + build | Adopt + code | No response | Unclear | Did not adopt |
|---|---|---|---|---|---|---|---|---|
| 1 month | 31 | 6 | 1 | 12 | 10 | 55 | 5 | 63% |
| 2 months | 40 | 10 | 2 | 12 | 10 | 41 | 5 | 70% |
| **3 months** | **47** | **10** | **2** | **13** | **12** | **31** | **5** | **70%** |
| 6 months | 45 | 13 | 6 | 14 | 15 | 22 | 5 | 69% |

- The set of strategies (and so saturation) is the same under every window, and "did not adopt" is stable at about 70% from 2 months on.
- Shorter windows mainly move cases into "no response": many projects had no human activity at all in the first month after the break.
- For the 77 cases where the developer's change can be dated, the median delay is **113 days**.

**Related work on update lag.** Bot update PRs are usually handled fast:
- Alfadel et al. (MSR 2021): 65% of Dependabot security PRs in 2,904 npm projects were merged, with a median of 1 day; closed PRs took a median of 8 days.
- Rebatchi et al. (EMSE 2024): Dependabot security PRs were merged in a median of 1 day (mean 16). Developers named breaking changes as the top reason for rejecting them (56% of survey answers).
- He et al. (TSE; arXiv 2206.07230): the median response time to Dependabot PRs was 0.17 days, and 70% were merged.

These studies cover mostly non-breaking updates. Breaking updates are the ones that can't be merged as they are, and in BUMP developers respond much more slowly (median 113 days), if at all.

All numbers come from `data/rq1/results.json`.

## Repository layout

```
mining/                          evidence collection (RQ1)
  sample_cases.py                stratified sampler (--extend adds a round)
  clone_projects.sh              full single-branch clones of each project
  extract_failure_evidence.py    failure-state candidates from BUMP build logs
  classify_recovery.py           developer recovery from git history + GitHub API
  prelabel.py                    applies the codebook (+ overrides) -> labels
analysis/
  codebook.md                    failure-state and recovery codes, decision rules
  agreement.py                   blind evidence packs; Cohen's kappa
  rq1_stats.py                   counts, saturation, tests, figures -> results.json
  figures/                       saturation, strategy distribution, state x recovery
data/rq1/
  sample.csv                     the 120 cases (order, batch of 10, round)
  evidence.jsonl                 mined evidence per case (failure + recovery)
  overrides.csv                  hand-checked and adjudicated decisions, with reasons
  labels.csv                     final labels (3 months; + 1, 2 and 6-month variants)
  labels_coder2.csv              the blind second labeller's labels and rationales
  results.json                   all RQ1 statistics and agreement
planning/
  domain.pddl                    PDDL domain v3 (two-stage decision, :action-costs)
  maven_versions.py              release dates per library (Maven Central / Jenkins)
  code_use.py                    does the project import the library?
  break_size.py                  compile errors / failing tests / enforcer rules per case
  make_problems.py               one problem per case, leave-one-project-out costs
  run_planner.py                 Fast Downward + comparison with the developer
agents/                          LLM agent runs (RQ2), on a machine with Docker
  run_pilot.sh, Dockerfile.agent, prompt.txt, flag_silent.py, pilot_cases.py, docker_check.sh
analysis/rq2_planner.py          agreement, baseline, McNemar, mismatch causes
data/rq2/                        facts, problems, planner and agent results
```

## Reproducing RQ1

Requirements:
- Python 3.10+ with `pip install -r requirements.txt`;
- `git`;
- an authenticated [`gh`](https://cli.github.com/) CLI (or pass `--no-api` to `classify_recovery.py`, which gives less evidence);
- a BUMP checkout (used at commit `324d5513`).

```bash
BUMP=~/work/bump; CLONES=~/work/clones
python mining/sample_cases.py $BUMP 100 data/rq1/sample.csv                       # round 1 (99 cases)
python mining/sample_cases.py $BUMP 21 data/rq1/sample.csv \
       --extend data/rq1/sample.csv --min-per-category 0 --seed 835                # round 2 (+21)
mining/clone_projects.sh data/rq1/sample.csv $CLONES                              # several GB
python mining/extract_failure_evidence.py $BUMP data/rq1/sample.csv data/rq1/evidence.jsonl
python mining/classify_recovery.py $BUMP $CLONES data/rq1/sample.csv data/rq1/evidence.jsonl
python mining/prelabel.py data/rq1/sample.csv data/rq1/evidence.jsonl data/rq1/overrides.csv data/rq1/labels.csv
python analysis/rq1_stats.py data/rq1/labels.csv data/rq1/labels_coder2.csv analysis/figures data/rq1/results.json
```

Notes on reproducing:
- **Mining depends on GitHub's current state.** Three repositories have already been deleted (artipie/docker-adapter, artipie/http, v12technology/fluxtion), so the committed `evidence.jsonl` is the snapshot the labels are based on.
- **Blind kappa can't be recomputed from the final labels.** It is measured against the labels as they were before adjudication, so it is stored as a record in `results.json`.
- **Rerunning the second labeller** (`python analysis/agreement.py pack ...`, then an LLM labelling with `analysis/codebook.md`) gives new, slightly different labels.

## RQ2/RQ3: the planner (Dec 13)

**Model** (`planning/domain.pddl`, v3). There is one action per developer strategy, and the decision has two stages:
- **Stage 1:** `keep-old-version` (reject the update) or `accept-update`.
- **Stage 2:** after accepting, `wait-for-upstream-patch`, `remove-dependency`, `adopt-with-build-changes` or `adopt-with-code-changes`.

Preconditions use facts per case:
- **newer-version-available:** a stable release newer than the breaking one existed *on the day of the break*. This uses no hindsight; the 90-day version is kept as a sensitivity check.
- **used-directly-in-code:** the project's sources import the library's packages, checked from the jar on Maven Central or Jenkins.
- **failure family:** from the RQ1 codebook.
- **Context facts:** large break and major update.

Costs: `-100 ln p(strategy | failure family)` from the hand-checked RQ1 labels, learned **leave-one-project-out**, so a case's own project never informs its costs. The planner is Fast Downward 24.06.1, `astar(blind())`.

| Strategy agreement with developers | Planner | Always keep (baseline) | McNemar p |
|---|---|---|---|
| 120 RQ1 cases (84 with a developer strategy) | **50/84 (59.5%)** | 47/84 (56.0%) | .61 |
| 451 other BUMP cases (automatic labels) | 121/238 (50.8%) | 117/238 (49.2%) | .64 |

The planner beats "always keep" only slightly, and the difference is not significant.

**Version information.** There are two settings, one for each comparison:
- **Planner vs. developers:** a newer version counts only if it existed on the day of the break (no hindsight).
- **Planner vs. LLM agents:** a newer version counts if it exists *today* (`--newer now`, snapshot Dec 13, 2026, file `planner_rq1_now.csv`). The agents query Maven Central today, so this gives the planner the same information.

The planner picks the same strategy in all 120 cases either way (50/84). Its choices do not depend on what the agent could see.

**What we tried.** Each variant was chosen before testing, tuned on the 120 only, then checked once on the 451:

| Cost model | 120 | 451 |
|---|---|---|
| failure family (**final**) | **50** | **121** |
| + major update | 48 | 119 |
| + code footprint (files importing the library) | 45 | 102 |
| + both | 37 | 102 |
| naive Bayes: family + major + break size | 39 | 113 |
| naive Bayes, two-stage | 39 | 110 |

Even a model that memorises the most common strategy for every combination of facts reaches only 51/84 (family) to 64/84 (all facts, 38 groups for 84 cases). **The extractable facts only weakly determine what developers do**, which fits the RQ1 finding that "keep" is often inaction.

**RQ3, why the planner is wrong** (`data/rq2/planner_mismatches.csv`, 34 mismatches on the 120):
- **24 "missing fact":** the developer's strategy was allowed, but no fact favoured it over the family's majority choice. The largest group is adopt-with-code-changes predicted as keep.
- **10 "precondition too strict":** 9 of these are developers who *waited for a release that did not exist yet* on the day of the break. A classical (deterministic, fully observable) model cannot express betting on a future fix without hindsight; that needs uncertainty (probabilistic or non-deterministic planning).
- **Model bug fixed:** a BOM or parent artifact was treated as "not used by the code" (java-translate).

**LLM agent pilot** (`agents/`, `data/rq2/agent_pilot/`): Claude Code (`claude-sonnet-5-5`, Claude Code 2.1.288) on 10 cases, run on Docker Desktop on Apple Silicon.
- **Setup:** the agent works in a native Java 11 / Maven 3.9.2 copy of the BUMP project. The result is rebuilt in the original BUMP image, and a `-pre` image control build separates environmental failures.
- **Strategy agreement:** 6/10 (planner 6/10).
- **Builds:** 8 of 9 valid rebuilds pass (1 excluded: the untouched project also hangs under emulation).
- **Hidden fixes:** none.
- **Cost:** $0.78 in total.
- The full run is 84 cases, plus 2 repeats on 20.

```bash
D=data/rq2; FD=~/work/downward
python mining/sample_cases.py $BUMP 0 $D/cases.csv --extend data/rq1/sample.csv --all --seed 836
python planning/maven_versions.py $D/cases.csv $D/maven_versions.json
python planning/code_use.py $D/cases.csv $CLONES <jar_cache> $D/code_use.jsonl
python planning/break_size.py $BUMP $D/cases.csv $D/break_size.jsonl
python planning/make_problems.py data/rq1/labels.csv data/rq1/evidence.jsonl $D/maven_versions.json \
       $D/code_use.jsonl data/rq1/labels.csv $D/problems_rq1 --break-size $D/break_size.jsonl
python planning/run_planner.py $FD planning/domain.pddl $D/problems_rq1 $D/planner_rq1.csv
python analysis/rq2_planner.py $D $D/results.json
bash agents/run_pilot.sh $D/agent_cases.csv <out_dir>       # on a machine with Docker
```

## RQ2/RQ3: the agent vs. the planner (Dec 15)

Claude Code (`claude-sonnet-5-5`, Claude Code 2.1.288) ran once on each of the 84 RQ1 cases with an identified developer recovery, on Docker Desktop on Apple Silicon (`agents/run_pilot.sh`). Data is in `data/rq2/agent_full/`: `results.csv` (one row per run), `native_recheck.csv`, and `strategy_labels.csv` (the agent's strategy, coded with the RQ1 codebook from its STRATEGY line and diff). The planner uses `--newer now`, the same version information the agent had.

**Build level.** 64/84 rebuilds passed in the original (amd64, emulated) BUMP image. The other 20 timed out or were cut off under Rosetta emulation, and all 20 passed when rebuilt natively (`agents/native_recheck.sh`). Of those, 17 ran their full test suites (2 to 3,418 tests, 0 failures) and 3 have no surefire tests, the same as in the original BUMP project. So **84/84 agent fixes build**, with **0 suspected silent shortcuts**. Cost: $7.72 in total; median $0.07, 64 s and 6 turns per run.

**Strategy level** (after adjudication; `analysis/rq2_agent.py` → `data/rq2/agent_results.json`, `agent_compare.csv`):

| Same 84 cases | Matches developer | Same direction (keep vs. move) |
|---|---|---|
| Planner | 50 (59.5%) | 53 (63.1%) |
| Agent | 48 (57.1%) | 54 (64.3%) |
| Always keep | 47 (56.0%) | |

- Planner vs. agent, McNemar: 20 cases only the planner gets right, 18 only the agent, p = .87. Agent vs. always-keep: p = 1.0.
- They get different cases right: both 30, planner only 20, agent only 18, neither 16. They make the same choice in 37/84 cases.
- The agent is better on enforcer failures (15/18 vs. 9/18). The planner is better on runtime and API breaks.

**RQ3: how they miss** (`analysis/rq3_agent.py` → `data/rq2/rq3_agent.json`, `rq3_agent_cases.csv`):

| Mismatch | Planner | Agent |
|---|---|---|
| Over-adoption (moved forward; the developer kept the old version) | 6 | **21** |
| Under-adoption (kept the old version; the developer moved forward) | **25** | 8 |
| Wrong route (both moved, by a different strategy) | 3 | 7 |

- The mismatch type depends on the approach: χ² = 18.7, df = 2, p = .0001. Over-adoption vs. other mismatches, Fisher's exact test: p = .0006.
- Where the developer kept the old version (47 cases), the planner also keeps in 41 and the agent in 26. Where the developer moved forward (37 cases), the planner moves in 12 and the agent in 29.
- The agent's over-adoptions are small, working fixes: median 1 file changed, 13/21 with code changes. They are mostly API (11) and runtime (8) breaks.
- 5/7 wrong routes are cases where the developer waited for a later release, while the agent made the breaking version work immediately.
- When the agent keeps the old version, its stated reasons come from outside the build log:
  - the new version needs Java 17 (9);
  - it needs a newer Jenkins, Spring Boot or other host platform (8);
  - a javax→jakarta migration (7);
  - version alignment (5);
  - the port is too big (3).

  These are the facts the planner's model is missing (RQ3, planner: 24/34 mismatches are missing facts).
- Agent strategy match by BUMP category: p = .08, not significant at α = .01.
- **Labelling reliability:** a blind second labeller (Claude Sonnet, evidence pack from `analysis/agent_label_pack.py`, output `strategy_labels_coder2.csv`) agreed on 83/84 runs (κ = 0.98). The one disagreement (d9a0df: only a test-fixture pom changed, set back to the old version) was adjudicated to keep-old-version.
- **Repeats** (20 cases × 3 runs, seed-838 subset): the same strategy in all 3 runs for 17/20 cases, and the same keep/move direction for 18/20. The 3 that changed: ac14d8 (wait, then adopt-build ×2), 9c0f13 (keep ×2, then adopt-code), ef3f7b (adopt-code, then keep ×2). Per case, the developer's strategy was matched in 3/3 runs for 9 cases and 0/3 for 8; the match rate is 55% for run 1 and 53% over all 60 runs. Build level over all 124 runs: 98 pass emulated, and the other 26 pass when rebuilt natively (124/124), with 0 silent shortcuts; total cost $10.73. The blind second labeller also coded the 40 repeat runs: 124 runs, 123 agree, κ = 0.99.
- **Limitations:** repeats on 20 cases only; both labellers are LLMs, as in RQ1; cases are clustered by project.

```
python analysis/rq2_agent.py data/rq2/agent_cases.csv data/rq2/planner_rq1_now.csv data/rq2/agent_full data/rq2/agent_results.json data/rq2/agent_compare.csv
python analysis/rq3_agent.py data/rq2/agent_compare.csv data/rq2/agent_full/results.csv data/rq2/rq3_agent.json data/rq2/rq3_agent_cases.csv
bash agents/native_recheck.sh <run_pilot out_dir>      # on the Docker machine
```
