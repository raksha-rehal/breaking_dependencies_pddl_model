# RQ1 codebook (draft v1)

Each case gets **one primary failure state** (the first error that blocks the build), optional secondary states, and **one recovery strategy**. Candidate codes come from `mining/extract_failure_evidence.py` (build-log patterns) and `mining/classify_recovery.py` (project history). `mining/prelabel.py` applies the rules below; cases the rules can't settle are checked in the git history and recorded with a reason in `data/rq1/overrides.csv`. New codes are allowed and are added here (the batch where each code first appeared is in `data/rq1/results.json`, `saturation`).

## Failure states

| Code | Meaning | Typical log evidence |
|---|---|---|
| `api.package-removed` | A package the project imports no longer exists | `package X does not exist` |
| `api.symbol-removed` | A class, method or field the project uses was removed or renamed | `cannot find symbol` |
| `api.signature-changed` | The element exists but its type or signature changed | `cannot be applied to`, `incompatible types` |
| `api.type-hierarchy-changed` | Abstract methods or supertypes changed, so subclasses break | `does not override abstract method` |
| `api.exception-changed` | The checked exceptions thrown changed | `unreported exception` |
| `toolchain.binary-version` | The library was compiled for a newer JDK or Kotlin than the project uses | `class file has wrong version`, `UnsupportedClassVersionError` |
| `build.annotation-processor` | An annotation processor breaks with the new version | `Couldn't retrieve @Mapper annotation` |
| `runtime.linkage-error` | Compiles, but classes or methods are missing at runtime (usually transitive) | `NoSuchMethodError`, `NoClassDefFoundError` |
| `runtime.class-cast` | Type mismatch at runtime | `ClassCastException` |
| `runtime.init-error` | Framework or container fails to start | `BeanCreationException`, `ExceptionInInitializerError` |
| `runtime.serialization` | Serialization or data-format behaviour changed | `JAXBException`, `InvalidClassException` |
| `runtime.behaviour-change` | Library behaves differently, so test expectations fail (includes plain assertion failures) | `AssertionError`, `expected:<…>`, new validation errors |
| `test.fork-crashed` | The test JVM crashes | `SurefireBooterForkException` |
| `enforcer.upper-bound` | A transitive dependency is now older than the one the update requires | `RequireUpperBoundDeps` |
| `enforcer.convergence` | Two paths bring different versions of one artifact | `DependencyConvergence` |
| `enforcer.banned-dependency` | The update pulls in a banned artifact | `BannedDependencies` |
| `enforcer.bytecode-version` | A dependency's bytecode is newer than the allowed JDK | `EnforceBytecodeVersion` |
| `enforcer.java-or-maven-version` | The update needs a newer JDK or Maven | `RequireJavaVersion` |
| `enforcer.duplicate-classes` | The same class appears in two jars | `BanDuplicateClasses` |
| `enforcer.platform-version` | A plugin needs a newer host platform (Jenkins core) | `requires Jenkins X or higher` |
| `lock.version-mismatch` | The lock file pins the old version | `Dependencies differ` |
| `resolution.artifact-unavailable` | The artifact can't be downloaded (not published, or a SNAPSHOT) | `Could not find artifact` |
| `resolution.managed-version-missing` | The BOM no longer manages a version the project relied on | `'dependencies.dependency.version' … is missing` |
| `werror.deprecation` | The new version deprecates used API, and warnings are fatal | `[deprecation]` together with `-Werror` |

## Recovery strategies

| Code | Meaning | Decision rule |
|---|---|---|
| `keep-old-version` | The update is rejected and the project stays on the old version | The PR was closed or left open, and the old version (or an older one) is still in place at the end of the recovery window (90 days) |
| `wait-for-upstream-patch` | The breaking version is skipped and a later release adopted | The PR was not merged, and a version newer than the breaking one was adopted within the recovery window (90 days) |
| `adopt-with-build-changes` | The breaking version is adopted with build or config edits only | Merged PR, or a later adoption, that changes only build or config files |
| `adopt-with-code-changes` | The breaking version is adopted with source code changes | Merged PR, or a later adoption, that changes `.java`/`.kt` sources |
| `remove-dependency` | The dependency (or the module using it) is removed | The artifact was removed from the poms within the recovery window (90 days) |
| `no-response` | Nobody acted: the project was inactive after the break | The update was not adopted, and the project had **no human commits** inside the recovery window (90 days) after the break. This isn't a recovery strategy, so these cases are excluded from strategy comparisons. *New code, added in pre-labelling.* |
| `unclear` | Recovery can't be determined | e.g. the version is set in a shared parent or BOM outside the repo |

### Clarifications (v2, after the blind second-coder comparison)
- **Later version adopted:** `wait-for-upstream-patch` applies when a version **newer than the breaking one** is adopted within the window with **no source changes**. This includes a release that replaces a breaking `-SNAPSHOT`, and a merged bot PR the bot had re-targeted to a newer version before merge. If adopting the later version needed source changes, it is `adopt-with-code-changes`. `adopt-with-build-changes` is only for adopting the **breaking version itself**.
- **Code changes include follow-ups:** source commits that fix the breakage shortly after the version change (e.g. a "fix compilation" commit the next day) count. Generated `.java` sources count as code.
- **Same-line patch bump counts as keeping:** moving to a newer release on the *old* line (e.g. Spring 5.3.23 → 5.3.27 when 6.0.x broke) is `keep-old-version`.
- **Adopt-then-revert:** if the breaking version is adopted and reverted before any lasting change, the revert doesn't count as a recovery; label the first change that lasts (e.g. a later version with code changes → `adopt-with-code-changes`).
- **Adoption via a later bot PR:** a human merging a later bot PR for the breaking version inside the window counts as adoption (build or code changes, as usual).
- **Code changes include test sources:** `.java` changes under `src/test` count as code changes.
- **Removal:** `remove-dependency` means the library is no longer used. Replacing a direct version pin with a BOM that still provides the library is not removal; label it by the version the BOM provides.
- **Earliest event wins:** if a version change happens before a removal, the version change is the recovery.
- **Break date:** the date of the breaking commit, from the GitHub API if it isn't in the clone. Not the PR creation date: bots rebase their PRs, so the PR can be months older than the breaking version.
- **Merged PRs** also respect the window. A PR merged after the end of the window counts as `keep-old-version` for the window, or `no-response` if nobody was active.

**Recovery window (decision, v3, Dec 13):** what developers did within **90 days (3 months)** of the break counts as the recovery. A later upgrade or removal is ordinary maintenance, not the recovery, so such cases are labelled `keep-old-version` (or `no-response` if nobody was active inside the window). v1/v2 used 180 days; following the instructor's feedback and the literature on update lag (Dependabot PRs are usually merged within a day: Alfadel et al., MSR 2021; Rebatchi et al., EMSE 2024; He et al., TSE), 6 months was considered too long.

**Sensitivity of the window:** `analysis/rq1_stats.py` also reports the recovery distribution at 30, 60 and 180 days. Hand decisions in `data/rq1/overrides.csv` carry `lag_days` (the day the decided response happened), so they also follow the window.
