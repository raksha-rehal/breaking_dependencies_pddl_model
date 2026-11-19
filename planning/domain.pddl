; Breaking dependency update recovery: draft domain v0 (RQ1 output).
; Failure-state predicates = codebook families (analysis/codebook.md).
; Actions = developer recovery strategies + build-level repairs.
; Costs are placeholders; RQ2 will ground them in the RQ1 frequencies.
(define (domain dependency-break-recovery)
  (:requirements :strips :typing :negative-preconditions :action-costs)
  (:types project dependency version)

  (:predicates
    (uses ?p - project ?d - dependency)
    (current ?d - dependency ?v - version)
    (previous ?d - dependency ?v - version)          ; version before the update
    (newer-version-available ?d - dependency ?v - version)
    (used-directly-in-code ?p - project ?d - dependency)
    (removed ?p - project ?d - dependency)
    ; failure states (one per codebook family)
    (api-broken ?d - dependency)                     ; api.*
    (runtime-broken ?d - dependency)                 ; runtime.*, test.*
    (toolchain-mismatch ?d - dependency)             ; toolchain.*, enforcer.bytecode/java-version
    (version-conflict ?d - dependency)               ; enforcer.upper-bound / convergence / duplicate
    (platform-too-old ?d - dependency)               ; enforcer.platform-version
    (lock-stale ?d - dependency)                     ; lock.*
    (unresolvable ?d - dependency)                   ; resolution.*
    (warnings-fatal ?d - dependency)                 ; werror.*
    (build-passing ?p - project))

  (:functions (total-cost) - number
              (revert-cost ?d - dependency) - number   ; higher when staying behind is risky
              (wait-cost ?d - dependency) - number
              (code-change-cost ?d - dependency) - number)

  ; --- strategy: keep the old version (reject the update) ---
  (:action keep-old-version
    :parameters (?p - project ?d - dependency ?vnew ?vold - version)
    :precondition (and (uses ?p ?d) (current ?d ?vnew) (previous ?d ?vold))
    :effect (and (not (current ?d ?vnew)) (current ?d ?vold)
                 (not (api-broken ?d)) (not (runtime-broken ?d)) (not (toolchain-mismatch ?d))
                 (not (version-conflict ?d)) (not (platform-too-old ?d)) (not (lock-stale ?d))
                 (not (unresolvable ?d)) (not (warnings-fatal ?d))
                 (increase (total-cost) (revert-cost ?d))))

  ; --- strategy: skip the breaking release, adopt a later one ---
  ; Optimistic: assumes the later release fixes the break (checked by rebuild in RQ2).
  (:action wait-for-upstream-patch
    :parameters (?p - project ?d - dependency ?vnew ?vpatch - version)
    :precondition (and (uses ?p ?d) (current ?d ?vnew) (newer-version-available ?d ?vpatch))
    :effect (and (not (current ?d ?vnew)) (current ?d ?vpatch)
                 (not (api-broken ?d)) (not (runtime-broken ?d)) (not (version-conflict ?d))
                 (not (unresolvable ?d)) (not (lock-stale ?d))
                 (increase (total-cost) (wait-cost ?d))))

  ; --- strategy: remove the dependency (only if the code doesn't use it directly) ---
  (:action remove-dependency
    :parameters (?p - project ?d - dependency)
    :precondition (and (uses ?p ?d) (not (used-directly-in-code ?p ?d)))
    :effect (and (not (uses ?p ?d)) (removed ?p ?d)
                 (not (api-broken ?d)) (not (runtime-broken ?d)) (not (toolchain-mismatch ?d))
                 (not (version-conflict ?d)) (not (platform-too-old ?d)) (not (lock-stale ?d))
                 (not (unresolvable ?d)) (not (warnings-fatal ?d))
                 (increase (total-cost) 3)))

  ; --- strategy: adopt with code changes ---
  (:action adapt-code-to-api
    :parameters (?p - project ?d - dependency)
    :precondition (and (uses ?p ?d) (used-directly-in-code ?p ?d) (api-broken ?d))
    :effect (and (not (api-broken ?d)) (increase (total-cost) (code-change-cost ?d))))

  (:action fix-runtime-behaviour
    :parameters (?p - project ?d - dependency)
    :precondition (and (uses ?p ?d) (runtime-broken ?d) (not (api-broken ?d)))
    :effect (and (not (runtime-broken ?d)) (increase (total-cost) (code-change-cost ?d))))

  ; --- strategy: adopt with build changes ---
  (:action align-transitive-versions
    :parameters (?p - project ?d - dependency)
    :precondition (and (uses ?p ?d) (version-conflict ?d))
    :effect (and (not (version-conflict ?d)) (increase (total-cost) 2)))

  (:action update-lock-file
    :parameters (?p - project ?d - dependency)
    :precondition (and (uses ?p ?d) (lock-stale ?d))
    :effect (and (not (lock-stale ?d)) (increase (total-cost) 1)))

  (:action upgrade-toolchain
    :parameters (?p - project ?d - dependency)
    :precondition (and (uses ?p ?d) (toolchain-mismatch ?d))
    :effect (and (not (toolchain-mismatch ?d)) (increase (total-cost) 4)))

  (:action raise-platform-baseline
    :parameters (?p - project ?d - dependency)
    :precondition (and (uses ?p ?d) (platform-too-old ?d))
    :effect (and (not (platform-too-old ?d)) (increase (total-cost) 4)))

  (:action replace-deprecated-usages
    :parameters (?p - project ?d - dependency)
    :precondition (and (uses ?p ?d) (warnings-fatal ?d) (used-directly-in-code ?p ?d))
    :effect (and (not (warnings-fatal ?d)) (increase (total-cost) (code-change-cost ?d))))

  ; --- goal check: rebuild passes when no failure state remains ---
  (:action rebuild
    :parameters (?p - project ?d - dependency)
    :precondition (and (not (api-broken ?d)) (not (runtime-broken ?d)) (not (toolchain-mismatch ?d))
                       (not (version-conflict ?d)) (not (platform-too-old ?d)) (not (lock-stale ?d))
                       (not (unresolvable ?d)) (not (warnings-fatal ?d)))
    :effect (and (build-passing ?p) (increase (total-cost) 1)))
)
