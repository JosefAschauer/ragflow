# Handover 2026-12-07 (lab session): WP17 step 2 plan done; next is U1

## State
- **The merge plan is final:** `docs/develop/audits/wp17_merge_plan_v110_20261207/PLAN.md`.
  - Reviews: Neon r1 REVISE (19 findings), one astra pass on §5 (SHIP WITH FIXES), Neon r2 APPROVE WITH CHANGES
    (N1-N5 applied), then the advisor's close pass (applied). The review cap is reached. No third plan round.
  - Review files sit next to the plan. Briefs, settings and the extractor are in `inputs/`.
- **The trial merge is still in progress** in `/home/jo/rf/ragflow_go-wp17` (branch `wp17/merge-v110`, uncommitted).
  **Do not abort it before U1:** U1 reads the merged files. U0 aborts it, and U2 re-runs the merge.
- **Registered this session:** RC-560, RC-561 and RC-562, all class C, pre-existing at HEAD (plan §5).
- **Ledger:** checkpoint "WP17 step 2" at the top of `docs/develop/go_migration_execution.md`.

## Next, in order
1. **U1** (plan §7, §8 "Unverified" and "Binding on U1 and U0"). It is read-only, so it can be delegated as
   bounded fact checks:
   - R4 EXPLAIN on lab MySQL;
   - the Go `818960c75` guard;
   - Q4, `ListReadableDocumentIDs`, the L34 vocabulary and `AccessScope`;
   - the derive keys and the fork detail fields;
   - the RC-68 second read;
   - the API-token user on fork `/retrieval` once `AccessibleE` is gone;
   - the count of upstream tests the M3 hunk breaks;
   - the 35 `dropped_lines.tsv` rows (18 conflict, 13 clean, 4 file-gone), each mapped to a C-row or explained;
   - whether the tag's CE admin still serves the heartbeat route and its store.

   An answer that flips a ruling sends only that row back to review.
2. **Branch coordination before U0.** Run `git branch --no-merged` (for example `p-parsers/rc408`) and decide, for
   each branch, whether it lands before U0 or rebases after U3. Freeze code on `spike/go-qdrant-rc1` until the
   merge-back.
3. **U0, pre-merge pins on HEAD.** Pins go in lab-only test files, and the must-keep pins get mutation checks.
   P-M2b needs the integration tier; if it is unavailable, stop.
4. **U2 and U3, the merge commit.** Implementer briefs carry the plan's hard facts, and the repo rules (CodeGraph,
   Serena, `build.sh` only).
   - Every unit diff gets a Neon review.
   - The lock files in the merge commit get one astra pass.
   - Reviewers see only the hand-resolved delta (`git show --remerge-diff`).

## Binding carried forward
- The prod pendings RC-535, RC-534 (rename half), RC-543 and RC-545.
- RC-410: move its A line to DONE in the triage section.
- The seven U6 rows (plan §8) are post-merge checks in U14.
- The L-amendments listed in U14 land in the commit that changes the code.

## Operator items, batched; none blocks the merge commit
- D5: report the document-graph delete CE gap upstream.
- D7: an optional exclusion of pipeline preview (about 93 files; the default is keep).
- U12: the Qdrant reindex for ^2 title boosts.
- §6.5: the lab `--migrate` apply (a lab-data apply).
- **The eight REPORT decisions were ruled by the advisor as assumptions** (plan §1, with flip conditions). The
  operator may overturn any of them.

## Neon quality, run 1 of 3 since 2026-12-07 (for the operator)
- **r1:** 793 s, 19 findings, 0 denials, worktree unchanged.
  - Lead-verified at the code: F1, F2, F3 (DingTalk), F12.6 and F17. All valid.
  - The others were applied as reviewer claims; U2/U3 confirm them at the code.
  - Its unique catches: capabilities that were clean-deleted, compile-order infeasibility, the C30 self-deadlock,
    stale pin names.
- **r2:** 432 s, 5 new findings, 0 denials. N1, N2 and N4 are plan-logic checks that the plan text confirms. N3 and
  N5 were not code-verified; N3's Cell C part was demoted to a recorded limit.

## Process notes
- Use `/usr/bin/git` and `/usr/bin/grep` for evidence, because RTK summarises output.
- `AGENTS.md` in the working tree is not ours: stage named paths only.
- Scratchpad files (`/tmp/claude-1000/s/451195747235/scratchpad`) may be gone. Everything needed is committed under
  the plan's `inputs/`.
- Memory: nothing new to write. The Neon run stats above go into the operator report, not into memory.
