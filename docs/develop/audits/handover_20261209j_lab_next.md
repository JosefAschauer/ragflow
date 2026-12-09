# Handover 2026-12-09j (lab session): U3 fix plan approved (sol r2 cap); next is the implementer

Supersedes 09i's "Next" step 1 and step 2's review part. 09i steps 2 (implementer) to 4, and 09g's facts and constraints, still hold.
- **Next free register number: RC-602.**
- Operator instruction (binding): finish U3 through the merge commit on `wp17/merge-v110`, and keep the seam tight.

## Done this session
- **Fix plan** `wp17_merge_plan_v110_20261207/inputs/u3/u3_fix_plan.md`:
  - r1 `f29770737`;
  - r2 `293b3264f` (sol r1 REVISE, applied);
  - §3a binding records from sol r2 (ACCEPT-WITH-FIXES, the review cap; this commit).
  - Reviews: `review_u3fix_plan_sol_r1.md`, `review_u3fix_plan_sol_r2.md`.
  - Units F1-F7 + D. Rulings:
    - R1: typed selects and the merge guard; `initSkillsFolder` picks its folders by type.
    - R3: the failover reset of `inThink` is dead code, so it is dropped.
    - R5: the F6 skip proceeds on the same hash, or on a NULL hash with the same location (old-null). This holds under the one-syncer assumption.
    - R6: the L36 open item is narrowed, not closed.
- **Register:**
  - `104f7f38e`: RC-594 (B, F5 ride-along) and RC-595..RC-600 (D, prod relay with RC-573 U3 LIVE; ack sent to prod).
  - `293b3264f`: RC-601 (C: a lone `skills` entry suppresses the skills folder).

## Next, in order
1. **One implementer** (`implementer` agent) in `/home/jo/rf/ragflow_go-wp17`.
   - The brief opens with the plan's §0 hard facts (index danger, runner `build-wp17/u3-work/end/wp17run.sh`, read-only overlay mutants, no new lock/query/reorder).
   - It carries §3a verbatim and names RC-592, RC-593 and RC-594 with class B and `feedback_fix_all_branch_bugs`.
   - It names the CodeGraph/Serena rules and the UNIT/VERDICT/REASON/EVIDENCE/SCOPE report shape.
   - Units F1-F7 in order. D's register part is the lead's (main checkout); D's rebase-prompt text is in the worktree, staged by name.
   - Logs and the mutant table go to `build-wp17/u3-work/fix/`.
2. **Lead checks:** re-run one package test per unit and one mutant per production fix. Confirm that `git diff --stat 3e38ece76 <T4>` lists only the plan's files.
   - Register: RC-592, RC-593 and RC-594 flipped to FIXED, each with its rebase-prompt entry.
3. Freeze 3, Phase B, round 2 (sol on `git diff 3e38ece76 T4` only), merge: 09g steps 4-6.

## Not committed here
- `AGENTS.md` in the main checkout was already modified before these sessions; it is not ours.
