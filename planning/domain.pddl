; Breaking dependency update recovery: domain v3 (RQ2).
; v3 (Dec 13): two stages. A maintainer first decides to reject (keep-old-version) or accept the
; update (accept-update), then how to move forward (wait / remove / adopt). With the v1 cost scheme
; accept-update costs 0, which reproduces v1 exactly. Context facts: major-update, large-break.
; One action per developer recovery strategy from the RQ1 codebook (analysis/codebook.md).
; Preconditions use facts of the case (planning/make_problems.py):
;   - (newer-version-available ?d): a release newer than the breaking one appeared on Maven
;     Central within the recovery window (or already existed at the break, for the day-0 check)
;   - (used-directly-in-code ?p ?d): the project's own sources import the library
;   - one failure-family predicate per codebook family, from the build log
; Costs are set per problem from how often developers chose each strategy for this failure
; family in OTHER projects (leave-one-project-out), so the cheapest applicable action is the
; strategy developers most often use in this situation. Applicability, not cost, is where the
; case's facts change the decision. The v0 draft with finer repair actions is in git history.
(define (domain dependency-break-recovery)
  (:requirements :strips :typing :negative-preconditions :disjunctive-preconditions :action-costs)
  (:types project dependency)

  (:predicates
    (uses ?p - project ?d - dependency)
    (newer-version-available ?d - dependency)
    (used-directly-in-code ?p - project ?d - dependency)
    ; failure state of the build (codebook families)
    (api-broken ?d - dependency)            ; api.*        : code no longer compiles against the library
    (runtime-broken ?d - dependency)        ; runtime.*, test.* : tests fail at run time
    (toolchain-mismatch ?d - dependency)    ; toolchain.*  : needs a newer Java / Kotlin
    (rule-violated ?d - dependency)         ; enforcer.*   : a build rule (versions, Java level) fails
    (lock-stale ?d - dependency)            ; lock.*       : dependency lock file out of date
    (unresolvable ?d - dependency)          ; resolution.* : artifact can't be downloaded
    (warnings-fatal ?d - dependency)        ; werror.*     : new warnings treated as errors
    (build-tool-broken ?d - dependency)     ; build.*      : a build plugin step fails
    ; context facts (v2): they don't gate actions, they select which cost table applies
    (major-update ?d - dependency)          ; the update crosses a major version
    (small-code-footprint ?d - dependency)  ; only 1-2 project files import the library
    (large-break ?d - dependency)           ; >2 files with compile errors / >2 failing tests / >1 enforcer rule
    (accepted ?p - project ?d - dependency) ; the maintainer decided to move forward with the update
    (broken ?p - project)
    (build-passing ?p - project))

  (:functions (total-cost) - number
              (cost-keep ?d - dependency) - number
              (cost-accept ?d - dependency) - number
              (cost-wait ?d - dependency) - number
              (cost-remove ?d - dependency) - number
              (cost-adopt-build ?d - dependency) - number
              (cost-adopt-code ?d - dependency) - number)

  ; reject the update: go back to the version before it
  (:action keep-old-version
    :parameters (?p - project ?d - dependency)
    :precondition (and (uses ?p ?d) (broken ?p) (not (accepted ?p ?d)))
    :effect (and (not (broken ?p)) (build-passing ?p) (increase (total-cost) (cost-keep ?d))))

  ; decide to move forward with the update (stage 1); how is chosen by the actions below (stage 2)
  (:action accept-update
    :parameters (?p - project ?d - dependency)
    :precondition (and (uses ?p ?d) (broken ?p) (not (accepted ?p ?d)))
    :effect (and (accepted ?p ?d) (increase (total-cost) (cost-accept ?d))))

  ; skip the breaking release and move to a later one
  (:action wait-for-upstream-patch
    :parameters (?p - project ?d - dependency)
    :precondition (and (accepted ?p ?d) (broken ?p) (newer-version-available ?d))
    :effect (and (not (broken ?p)) (build-passing ?p) (increase (total-cost) (cost-wait ?d))))

  ; drop the dependency: only possible if the project's own code doesn't use it
  (:action remove-dependency
    :parameters (?p - project ?d - dependency)
    :precondition (and (accepted ?p ?d) (broken ?p) (not (used-directly-in-code ?p ?d)))
    :effect (and (not (broken ?p)) (not (uses ?p ?d)) (build-passing ?p)
                 (increase (total-cost) (cost-remove ?d))))

  ; take the breaking version, changing only build files: impossible when code that uses
  ; the library no longer compiles
  (:action adopt-with-build-changes
    :parameters (?p - project ?d - dependency)
    :precondition (and (accepted ?p ?d) (broken ?p)
                       (or (not (api-broken ?d)) (not (used-directly-in-code ?p ?d))))
    :effect (and (not (broken ?p)) (build-passing ?p) (increase (total-cost) (cost-adopt-build ?d))))

  ; take the breaking version and change the project's code: needs code that uses the library
  (:action adopt-with-code-changes
    :parameters (?p - project ?d - dependency)
    :precondition (and (accepted ?p ?d) (broken ?p) (used-directly-in-code ?p ?d))
    :effect (and (not (broken ?p)) (build-passing ?p) (increase (total-cost) (cost-adopt-code ?d))))
)
