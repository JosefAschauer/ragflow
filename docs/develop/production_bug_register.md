# Production bug register

Bugs found in production code (`/home/jo/rf/ragflow_p1`, vendored under `vision_sidecar/vendor/`) while porting
it to the lab. Operator rule, 2026-10-12: every such bug is fixed in the lab and recorded here, so production can be
fixed later from this list. Production itself stays read-only until the operator decides to fix it there.

Per entry:
- **Where:** the production path and line, and the vendored path when the code is vendored.
- **Bug:** the defect and a concrete failure scenario.
- **Evidence:** a test, log or measured run that shows it.
- **Lab fix:** the commit, the pinning test and its mutant, and the vendored-file record (manifest digest, L1 in
  `go_lab_rebase_prompt.md`) when vendored code changed.
- **Comparison:** the asserted deviation it creates in the Q1-e lab-versus-production comparison, if any. A lab fix
  makes the lab differ from production on purpose, so it is asserted there instead of being reported as a mismatch.
- **Production status:** open, or fixed with the production commit.

## Entries

None yet.
