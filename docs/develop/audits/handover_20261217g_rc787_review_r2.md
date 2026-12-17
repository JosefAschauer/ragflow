# Handover 2026-12-17g (lab session): RC-787 plan, round 2 done (REWORK), operator decision pending

This replaces 17f. The next free register number is still **RC-799**. The 12c rules still apply:
- scripted steps;
- Sonnet for coding agents;
- Terra or Sol for round 1, Neon for round 2.

Run `python3 ~/.claude/tools/daily_budget.py` before every launch. At 17g: weekly 80 %, exit 0.

## Done this session

- Neon round 2 on plan r1 (the last round, cap 2). Record: `docs/develop/audits/rc787_kc_delete_fence_20261217/review_r2.md`
  (commit `c16d528bb6`).
  - The run: 568 s, 0 denials, 0 web searches, tree unchanged.
  - Verdict REWORK, findings N1-N8. All 8 were checked by the lead against the source and are valid.
- Before the brief, the lead enumerated the guard's reach (callers of `publishEntry`, `EnsureScheduled` and
  `EnqueueTx`).
  - `EnsureScheduled` is one autocommit `INSERT ... ON CONFLICT DO NOTHING`, not a transaction.
  - No path takes kc → knowledgebase.

## Mechanism changes required (detail in review_r2.md)

- **N1:** `RevokeWikiDirtyClaims` needs a locking read on the `dataset_id` index only (the r1 plain read is a
  regression).
- **N2:** kc-row creation guard, two-phase:
  - the knowledgebase lock is taken only on the create path, in the order `KB FOR SHARE` → `INSERT ON CONFLICT` → kc;
  - the SQLite fixtures must migrate `knowledgebase`.
- **N3:** the lease context is created before the fork guard and `cleanupCtx`, and it is threaded into both row
  transactions. Stop the keeper after one synchronous touch made just before the row transaction.
- **N4:** under kc `FOR UPDATE`, also refuse when `claim_expires_at` ≤ now.
  - The dirty check is a `dataset_id` `FOR UPDATE` read.
  - On the user route the check goes before `user_delete.go:1231`.
- **N5-N8:** the busy error maps to 409; `file_commit_item` is deleted by primary key, before the knowledgebase row;
  P-W5 and P-G4 get units.

## Next (blocked on the operator)

1. **The operator chooses one:**
   - **(a)** Fold N1-N8 into plan r2 and go straight to U1. The U2/U3 Astra diff pass is the check on the folded
     mechanism.
   - **(b)** Authorise a narrow round 3 on the r2 deltas only.
2. Then U1 runs as in 17f: a Sonnet implementer in `/home/jo/rf/ragflow_go-rc787`, after `codegraph init`.
3. Carried from 17f: register R2/R6/R8 after a duplicate check. An optional Sol review of the RC-783/796/797/798
   and RC-777/334 entry text.

## Open question for the operator (carried from 17e/17f)

- **RC-798:** fix it before go-live (A), or leave it at C? A fix plan routes to `Mythos_session`.

## Carried (unchanged)

- RC-334 (e): the lab residual.
- RC-68's deferred live checks.
- RC-748/749's prod classes.
- RC-771's lab residual.
- The U7d D3 mutant.
- RC-775's trigger items.
- RC-767's measurement (needs the operator's OK).
- The operator's `AGENTS.md` change stays unstaged.
