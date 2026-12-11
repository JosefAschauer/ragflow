# Handover 2026-12-11m (lab session): U1 fold built and re-reviewed (r2 SHIP WITH FIXES); operator decision pending

Supersedes 11l. 11k's budget rules, state and "Next" items 3-5 still hold. Next free register number: **RC-673**.

## Budget

- Fable credits may be used up to 03:00 on 2026-12-12, for work worth doing only. The LIMIT RULE binds. Implementation
  on Opus. **Reviews (operator, 12-11 ~18:15Z, both sessions): Codex Terra `gpt-6.1-terra` (high/max) by default**;
  Sol/Astra/Neon only after the credits reset and only for complex or high-stakes work (memory
  `feedback_terra_default_reviewer.md`; the OpenAI subscription is burning ~50 % too fast). Weekly was ~86 % at the end of this session.

## State

- Main checkout `spike/go-qdrant-rc1`; `.serena/project.yml` md5 `26876eb1f0c84ef9a0595b7e492d5eee`; `AGENTS.md` is the
  operator's (unstaged).
- `rc649/build` (worktree `/home/jo/rf/ragflow_go-rc649`), tip `4c4c9ee052`. Nothing is pushed or merged, and the lab
  binary is unchanged.
  - U1 fold: `d88d3c6215..2efe4b781e` (implementer report `/home/jo/rf/rc649_u1_fold_report.md`), plus the lead's
    R2-4 wording fix `4c4c9ee052` (RC649 docsvc unit pins rerun: 20 PASS, 0 FAIL, `ok`).
  - Design addendum "Fold of the U1 diff review r1": the design, before §0.
- U1 review r2 (sol): `audits/rc649_u1_diff_review_r2.md`, **SHIP WITH FIXES**.
  - R2-4 is fixed.
  - R2-1, R2-2 and R2-3 are pre-existing, registered as RC-670, RC-671 and RC-672.
  - R2-5 and R2-6 are optional test hardening, not done.
- Register: RC-649 build state; RC-662 closed for in-flight writers; RC-668 to RC-672 new (all C); RC-645 prod fix and
  lab twin recorded, with the reply sent to prod.

## Next

1. **Operator decision (round 2 was the last):** merge U1 with the recorded gaps (RC-670 to RC-672, R2-5/R2-6), or
   authorize the RC-670/671 closing option (resolve variants again after B1 and B2, publish on the union; two more
   scans per delete). Lead recommendation: merge with the gaps. RC-670 and RC-671 are pre-existing, and the fold already
   narrows them to the [S, B2] window.
2. Then 11k "Next" items 3-5: U3 and U4 (both carry the lock/retry question; RC-672 is in the consumer U3/U4 touch),
   U6, U5 (OQ16 (a), premise read first); U7 blocked (OQ11); design §4's queue check and `--migrate` before any lab
   deploy; RC-650 shape X design.
