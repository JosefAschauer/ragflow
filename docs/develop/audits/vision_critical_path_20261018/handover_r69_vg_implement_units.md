# Handover R69: implement the VG slice unit by unit (written 2026-11-05)

Supersedes R68. R67's "Hard facts", "Anchors" and "Recorded gaps" still apply. The unit plan's own "Hard facts" block
replaces R67's anchors where the two differ.

## What happened in R68's session
- **Worktree.** `/home/jo/rf/ragflow_go-vg` (`feat/vg-followup`) was fast-forwarded to c7303d015 and CodeGraph
  re-synced. Fast-forward it again to the plan commits (up to 034f908b8; docs only) before the first brief.
- **Unit plan.** `artifact_enrichment/p5/vg_unit_plan.md`: units U1-U15, waves W1-W5, plan decisions D-a to D-f. Each
  unit has its job, input, output, failure state, pins and touched files.
- **Reviews.** Both on sol, at the two-round cap:
  - r1 said NEEDS FIXES, plan text only, with D-a accepted. It is folded.
  - r2, the final round: the reviewer said ACCEPT WITH RECORDED GAPS and Codex said NEEDS FIXES, all Low. The four
    items are folded but **unreviewed**. They bind the implementers, and the diff review checks them.
  - Files: `review_vg_unit_plan_r1.md`, `_r2.md`.
- **Reviewer rule (operator, 2026-11-05, now global):**
  - sol for every review;
  - a strong reviewer only for one narrow diff pass on concurrency, state machines or wire contracts, never for prose;
  - at most two rounds, with narrow briefs.

## Operator decision needed first
Under the cap, the operator chooses between:
- (a) implementing now with the r2 fold binding;
- (b) a further plan round.

**Decided (operator, 2026-11-06): (a)**, implement now; the r2 fold binds.

## Next (after the decision)
1. **Implement in wave order** with the `implementer` agent in the worktree.
   - Go units run one at a time, and so do sidecar units. One sidecar unit may run beside one Go unit.
   - Each brief opens with the plan's hard-facts block and follows the plan's "Implementer brief".
   - Commit each unit before the next one starts. A failed unit goes back alone.
2. **Diff review** on sol, including design §10.1 and the r2 fold against the code. Optionally, one narrow strong pass
   on the U4/U8/U10/U11 concurrency diff.
3. **Deploy and test.** Deploy with the flag off (no `--migrate` under D-a). Run the §4 acceptance, then the flag-on
   test (the throwaway dataset first, then one TCM document), then P5 from A0.
