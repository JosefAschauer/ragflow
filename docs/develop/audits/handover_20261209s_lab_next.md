# Handover 2026-12-09s (lab session): U12 done; next is U14

Supersedes 09r.

## Items still open from earlier handovers
- **RC-603** is open. Settle it at U14, or at the next unit that writes `runTask`'s completion tail.
- **Web jest:** the `node_modules` symlink is missing in the wp17 worktree (see 09l).
- **`AGENTS.md`** in the main checkout is modified and is not ours. Leave it unstaged.
- **09o "Carried (binding)":** still binding: the U13 preflight queries, the RV-2 MySQL cell at U14, the F2 option
  and the U14 L29 items.
- **Operator item still unanswered (from 09r):** U10, merge with the amendment §11 gaps (F1, F3, F4), or continue?
  F4 is binding on the next unit that touches `connectionClass`.

## Status
- **Next free register number: RC-614.** No register change this session.
- **Reviewers:** Codex sol works (v0.175.0). Neon is out until about 2026-12-12 23:00Z.
- **Lab md5 at session end:**
  - main `.serena/project.yml` 26876eb1f0c84ef9a0595b7e492d5eee;
  - wp17 d6814b433ff906ebda80e2aa1a5791a7.

## Done this session
- **U12 DONE** on `wp17/merge-v110` (worktree `/home/jo/rf/ragflow_go-wp17`, not pushed):
  - `99224a4cd`:
    - QueryBuilder title boosts are ^2/^2, as at the tag.
    - The Qdrant lexical spec is `u7-lexical-2-fnv1a32` with titles 2/2.
    - The cross pin `TestQueryBuilderFieldsPassLexicalGate` lives in `package qdrant_test`, alongside `export_test.go`.
    - The stamp literal is pinned, and the L60 and DB records are updated.
  - `b3435a7e5`: the diff r1 text fixes.
- **Records:**
  - `inputs/u12/design_u12.md` (§9 dispositions);
  - `review_u12design_sol_r1.md`, `review_u12diff_sol_r1.md`;
  - the PLAN U12 row.
  - U13 and U13a now depend on U12, and the U13 row carries the reindex runbook step.
- **Evidence:**
  - Unit tier: 189 ok / 0 FAIL (implementer).
  - The lead re-ran the qdrant and nlp packages: rc 0, both before and after the r1 fix.
  - `build --go`: LLD 20.1.8; help ok.
  - Mutants m1-m5 were red.
  - **UNVERIFIED:** the live qdrant integration tests. They write `chunks_ragflow_u7it*` collections to qdrant-go, so
    the lead arranges the run (`CONFORMANCE.md` §Execution gate). Carried to U13.
- **Lab Qdrant fact (2026-12-09):** there are no `chunks_*` collections, so the reindex list is expected to be empty at
  U13.

## Next, in order
1. **U14**: records and verification. It includes:
   - the L108 D6 note check and the RC-603 settle;
   - covering U12, which has landed;
   - the `rebase-invariant-verifier` run.
2. **Gate:** U13a waits for the operator's U10 answer. A "continue" answer changes the binary. U14 may proceed
   without it.
3. Then U13a, then U13 (deploy). U13 runs, all in the PLAN U13 row:
   - the 09o preflight;
   - the U12 reindex step;
   - the U12 smoke on a throwaway upstream-kind dataset;
   - the live qdrant integration run.
4. Then U15.
