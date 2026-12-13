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
  domain.pddl                    draft PDDL domain (:action-costs)
  example_problem.pddl           one hand-written problem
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

## Planning

`planning/domain.pddl` was tested with Fast Downward 24.06.1:

```bash
fast-downward.py planning/domain.pddl planning/example_problem.pddl --search "astar(lmcut())"
```

With placeholder action costs, the planner picks the trivial "revert" plan. The next step is to ground the costs and preconditions in the RQ1 data.
