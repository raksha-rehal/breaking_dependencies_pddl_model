; Hand-written test problem (jadler, BUMP case 1fc5281e06): jetty-server 8.1.11 -> 11.0.11,
; compilation failure (package removed / symbol removed), jetty used directly in code,
; a newer 11.x release exists but is not known to fix the break.
(define (problem jadler-jetty-break)
  (:domain dependency-break-recovery)
  (:objects jadler - project jetty-server - dependency v8-1-11 v11-0-11 v11-0-15 - version)
  (:init (uses jadler jetty-server)
         (current jetty-server v11-0-11) (previous jetty-server v8-1-11)
         (newer-version-available jetty-server v11-0-15)
         (used-directly-in-code jadler jetty-server)
         (api-broken jetty-server)
         (= (total-cost) 0)
         (= (revert-cost jetty-server) 5)
         (= (wait-cost jetty-server) 6)
         (= (code-change-cost jetty-server) 8))
  (:goal (build-passing jadler))
  (:metric minimize (total-cost)))
