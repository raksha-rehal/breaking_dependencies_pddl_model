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
- **Developer's recovery:** mined from the project's git history and its GitHub PR, within **180 days** of the breaking commit.
- **Labelling:** labels were assigned with an LLM (Claude) using `analysis/codebook.md`. A second LLM (Claude Sonnet) independently labelled every case from the raw evidence, blind to the first labels. Disagreements were adjudicated against the git history. The decisions are in `data/rq1/overrides.csv`.

**Saturation.** The last 30 cases add no new failure state, failure family or recovery strategy.

![saturation](analysis/figures/saturation.png)

**Catalogue.**
- 21 failure states in 9 families.
- 5 recovery strategies.

| Recovery strategy (180-day window) | Cases | % |
|---|---|---|
| Keep old version | 45 | 37.5 |
| No response (no human commits within 180 days) | 22 | 18.3 |
| Adopt + code changes | 15 | 12.5 |
| Adopt + build changes only | 14 | 11.7 |
| Wait for upstream patch (adopt a later release) | 13 | 10.8 |
| Remove dependency | 6 | 5.0 |
| Unclear (repository deleted) | 5 | 4.2 |

- The recovery is identified in 93 cases (77.5%). Of these, **69% did not adopt the breaking version**: they kept the old version, waited for a patch or removed the dependency.
- Recovery (adopt vs. not) does not depend significantly on BUMP's failure category (χ², p = .034, α = .01).

**Agreement** (Cohen's κ, blind second labeller):

| Round | Cases | Recovery | Failure state | Failure family |
|---|---|---|---|---|
| 1 (codebook v1) | 99 | 0.82 | 0.79 | 0.89 |
| 2 (codebook v2) | 21 | 0.88 | 0.78 | 1.00 |

Both labellers are LLMs, so this is not human inter-rater agreement.

**Sensitivity to the recovery window** (an open methodological question):

| Window | Keep | Wait | Remove | Adopt + build | Adopt + code | No response | Unclear | Did not adopt |
|---|---|---|---|---|---|---|---|---|
| 90 days | 55 | 10 | 2 | 13 | 13 | 22 | 5 | 72% |
| **180 days** | **45** | **13** | **6** | **14** | **15** | **22** | **5** | **69%** |
| 365 days | 34 | 20 | 9 | 14 | 19 | 19 | 5 | 66% |
| No window | 26 | 21 | 12 | 16 | 22 | 18 | 5 | 61% |

- A short window makes projects that haven't reacted yet look like they kept the old version.
- The set of strategies (and so saturation) is the same under every window.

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
  labels.csv                     final labels (+ 90/365/no-window variants)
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
