# Handover R68: VG follow-up slice, from design v7.1 to the unit plan (written 2026-11-05)

Supersedes R67. R67's "Hard facts", "Anchors" and "Recorded gaps" still apply; this page lists what changed.

## What happened in R67's session
- Operator: §8 got its own review (r5); the flag-on test order is confirmed (throwaway dataset, then one TCM
  document).
- r5 on §8 and r6 on §9 both said NEEDS FIXES. That made three failed fix-review cycles on the purge-lock rule
  (r4-r6). The operator then chose **approach A**: §10 (v7) replaces the purge lock with the token fence plus the
  purge-open row, and adds a short detach mutex.
- r7 (gpt-6.1-sol) on §10 said NEEDS FIXES, six Low findings, all text-only. They are folded as §10.1 (v7.1), which
  is **unreviewed**. The diff review checks §10.1 against the code.
- **Reviewer rule (operator, 2026-11-05):** all reviews run on Codex **gpt-6.1-sol**; astra is suspended (monthly
  limit). Brief `codex-code-reviewer` with `TIER: regular`, even for plans and structural diffs. The project
  CLAUDE.md still names astra for complex reviews; the operator's instruction overrides it.

## Design
`artifact_enrichment/p5/vg_followup_design.md`, precedence **§10.1 > §10 > §9 (rows 7-8 only) > §8 (rows 3, 4, 5,
Notes) > §7 > §6 > §1-§3**. §10 lists what it replaces. Reviews: `review_vg_design_r1.md` to `_r7.md`.

## Worktree
`/home/jo/rf/ragflow_go-vg`, branch `feat/vg-followup`, CodeGraph-indexed, created at 6b794ad1c. Merge or rebase
it onto the design commits (up to c7b9768c8) before briefing anyone; they touch only docs.

## Next
1. **Unit plan** (one job per unit, input, output, named failure state; dependencies only where a unit reads
   another's output). Expected units after v7:
   - D27 detach primitive (filtered writes, §10.1 row 3) and the detach mutex;
   - `PurgeDocument` reorder: fenced bump + purge-open transaction first (§10.1 rows 1, 4, 6), bump-pending key;
   - due marker, build row, `ended` column and arm-time counting (§10 kept rows, §8 row 3);
   - gate (snapshot rule, §10) and sweep with the OR-branch candidates, behind the flag (off by default);
   - sidecar `fork-vg.v1` mode, the stand-in with the `CollectionLock` wait/hold split (§8 row 5);
   - gateway V9 rules plus the bump-pending refusal;
   - `source_name` (V12);
   - importer `assertNoLabWork`;
   - marker writers R2-2 and R3-2 (admin delete transaction).
   Review the plan with sol before any code.
2. Implement per unit with the `implementer` agent in the worktree; pins from §3, §6-§8 kept rows, §10 and §10.1;
   mutation-check each pin.
3. Diff review (sol), including §10.1 against the code. Deploy with the flag off; §4 acceptance; then the flag-on
   test (throwaway, then one TCM document); then P5 from A0.
