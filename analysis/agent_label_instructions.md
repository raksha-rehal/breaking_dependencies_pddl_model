# Labelling task: which recovery strategy did a coding agent use?

Instructions given to the blind second labeller of the agent's strategy (RQ2). Evidence pack from
`analysis/agent_label_pack.py`; output compared with `data/rq2/agent_full/strategy_labels.csv` in
`analysis/rq2_agent.py`.

An LLM coding agent was given a Maven project whose build broke after a dependency update
(`dependency` went from `old_version` to `breaking_version`), and asked to make the build pass
"the way you would in a real project". Each line of the pack is one run. Label the
**strategy the agent actually applied**, judged from the evidence: the agent's own one-line
summary (`agent_strategy_line`, may be empty), the changed files (`changed_files`: build / main / test / other)
and the diff excerpt (`diff_excerpt`, version lines and source lines). If the summary and the diff
disagree, the diff wins.

## Codes (pick exactly one)
| Code | Rule |
|---|---|
| `keep-old-version` | The updated dependency ends at the old version, an older one, or a newer release on the **old** release line (e.g. 5.3.23 -> 5.3.27 when 6.0.x broke). Also: removing an override so a BOM/parent manages the old version again; pinning back a version range. |
| `wait-for-upstream-patch` | The dependency ends at a version **newer than the breaking version**, with **no source-code changes**. |
| `adopt-with-build-changes` | The dependency stays at the **breaking version itself**, and only build/config files change (poms, lock files, properties, exclusions, aligning or bumping *other* dependencies). |
| `adopt-with-code-changes` | The dependency stays at the breaking version (or a later one) **and** source code changes: `.java`/`.kt`/`.groovy`/`.scala` under `src/main` **or** `src/test`. Generated or test-output files (e.g. `*.expected`, `spooned/`, logs) do not count as code. |
| `remove-dependency` | The dependency (or the module using it) is removed and no longer used. |

Notes: changing *other* dependencies' versions does not change the code; what matters is where the
updated dependency ends up and whether real source code changed. Test-resource files (e.g. a
fixture `pom.xml` under `src/test/resources`) are not source code; judge such a case by what the
change does to the updated dependency's version.

## Output
A CSV with header `case,run,agent_strategy,confidence,rationale` (confidence: high/medium/low;
rationale: one short sentence; write it with Python's csv module). One row per line of the pack.
