# Handover 2026-12-08 (lab session): WP17 step 2 RV rows closed; next is U0

## State
- **The RV rows are closed.** The rulings are in plan §8 "RV review r1" (`docs/develop/audits/wp17_merge_plan_v110_20261207/PLAN.md`).
  The plan's §1 D8, the new §1 L34 row and §7 U4 carry them.
  - **RV-2 FLIP:** the fork token identity becomes `api_token.user_id`.
  - **RV-1** (two Neon rounds, cap reached): the readable-set check runs inside `Shell.serve`, with rules (a) to (e).
  - **RV-3:** M3 at two sites, gated to the dataset and document kinds.
  - **RV-4:** the tag's `registry.IsValid` (§1 L34).
- Records: `review_rv_neon_r1.md` and `review_rv1_neon_r2.md` beside the plan. Ledger checkpoint dated 2026-12-08.
- The **trial merge is still in progress** in `/home/jo/rf/ragflow_go-wp17`, uncommitted. No RV row needs it any more.
- The Neon reference memory has this run appended (`reference_agy_neon_headless_review.md`).

## Next, in order
1. **U0**, the pre-merge pins on HEAD (plan §7, §2). Start it with `git merge --abort` in `/home/jo/rf/ragflow_go-wp17`.
   - P-M2b needs the integration tier; if that tier is unavailable, stop.
   - Nothing lands before U0. Code on `spike/go-qdrant-rc1` stays frozen until U15.
2. **U2/U3**, as in the plan. U3 carries the U1 items listed in the previous handover
   (`handover_20261207zzzzzzzzz_lab_next.md`, "Next" 3), plus the RV-4 L34 hunk.
3. **U4**: its first step is the M3 tag test run (throwaway worktree). Then the RV-1 to RV-3 work per §8 and §7 U4.

## Binding carried forward
- Everything in the previous handover's "Binding carried forward" and "Operator items" sections.
- RV-1's L29 edges. Each gets a pin and an L29 line in U4's commit.
  - The zero-hit scroll and the 10000 cap. Trigger: a caller who cannot read some document of the dataset, disabled
    ones included. Callers who can read everything keep the nil path, using the status-blind test in §8 RV-1 (a)2.
  - Pre-existing: a disabled document's visual-neighbour chunks can reach a caller who may read that document.
- The RV pins are part of §2's deploy gate (the pointer at the end of §2).

## Process notes
- Use `/usr/bin/git` and `/usr/bin/grep` for evidence. `AGENTS.md` in the working tree is not ours: stage named
  paths only.
- Neon setup that worked:
  - an allowlist file in the session scratchpad with `read_file` prefixes for both trees and the scratchpad;
  - `--add-dir` for the worktree and the scratchpad;
  - tag files pre-extracted with `git show` into the scratchpad.
