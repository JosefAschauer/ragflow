# Handover 2026-12-08b (lab session): WP17 step 2 U0 done; next is U2

## State
- **U0 is done**, committed as `4cb5c984b` + `72032afa8` (L13 note) on `wp17/merge-v110` (worktree
  `/home/jo/rf/ragflow_go-wp17`). Neon diff r1 returned SHIP WITH CHANGES, applied; r2 returned SHIP. The review cap is
  reached, and the Low gaps are listed in §8.
  - The trial merge is aborted. The branch is the code base `5df5bd9ce` plus U0. Spike's later commits are docs
    only.
  - The plan record is in §8 "U0 done" (`docs/develop/audits/wp17_merge_plan_v110_20261207/PLAN.md`).
  - Evidence: `inputs/u0/` (brief, report with the cell × mutant tables, stale-name mapping) and
    `review_u0_diff_neon_r1.md`.
  - The ledger checkpoint is at the top of `docs/develop/go_migration_execution.md`.
- **Pins:** seven lab-only test files.
  - Every pin is green on HEAD, and the MySQL pins pass 3/3.
  - 32 mutants are red.
  - The existing-pin row is green.
- **`go_lab_rebase_prompt.md`:** changed on `wp17/merge-v110` only. Until U15, edit it there, not on spike.

## Next, in order
1. **U2** (plan §7): `git merge --no-commit --no-ff v1.1.0` on top of `72032afa8` in the worktree.
   - Rerun `inputs/hunks.py` and compare with `inputs/hunks.tsv`. U0's files must add no conflicts.
   - Resolve bottom-up by layer per §3, `res_G*.md` and §1.
   - Refresh the worktree's CodeGraph index after the merge (`codegraph init`).
2. **U3:** as in the plan, plus:
   - the U1 items (previous handover `handover_20261207zzzzzzzzz_lab_next.md`, "Next" 3);
   - the RV-4 L34 hunk;
   - the U0 compile breaks (§8 "U0 done": the P-M2b `ownerUserID` signature, P-M6c's re-target to
     `runServer --migrate`).
   The MySQL tier must run, because the unit tier does not compile these integration-tagged pins.
3. **U4:** as in the previous handover.

## Binding carried forward
- Everything in the previous two handovers' "Binding carried forward" and "Operator items" sections.
- The U14 items from U0:
  - the L5 body rewrite, and the L13 adapter paragraph rewrite (whether the adapter stays);
  - the F-T-2 re-check;
  - the L21 and L28 coverage gaps (test gaps, not production defects; no register entry).

## Process notes
- Use `/usr/bin/git` and `/usr/bin/grep` for evidence. `AGENTS.md` in the main tree is not ours: stage named paths
  only.
- Mutants: read-only `BUILDER_EXTRA` overlays work for both `go-lab-test.sh` and `go-lab-mysql-it.sh`. The overlay
  copies are in this session's scratchpad, which is not durable. The tables are in `inputs/u0/u0_report.md`.
- The Neon diff-review setup that worked (0 denials, tree unchanged): the diff as a scratchpad file, `--add-dir` for
  the worktree and the scratchpad, `read_file` prefix rules, and the tool-limit line. Brief:
  `inputs/u0/neon_brief_u0.md`.
