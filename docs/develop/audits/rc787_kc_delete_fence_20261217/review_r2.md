# RC-787 plan review r2 (plan.md r1 @ 671043357a): the last round (cap 2)

Reviewer: agy Neon (`gemini-4-neon-high`): default mode, `--sandbox`, read-only allowlist, `--output-format
stream-json`. It ran for 568 s with 0 allowlist denials and 1 `read_file` tool error, made 0 `search_web` calls, and
left the tree unchanged.
Brief: lab scratchpad `656086247657/neon_brief.md`. Raw review: `656086247657/neon_r2.md`. The brief had the lead's
caller enumeration as hard facts 1-4. Fact 2 stated that `EnsureScheduled` is one autocommit
`INSERT ... ON CONFLICT DO NOTHING`, not the transaction plan §2.1 assumes.

Verdict (Neon): **REWORK**: mechanism changes in four places. The lead verified each finding against the source and
agrees: these change the mechanism, not just the text, so the plan does not go to U1 without the operator's
decision.

## F1-F8 resolution (Neon; lead concurs)

| r1 finding | Status | Why |
|---|---|---|
| F1 | RESOLVED | §1 row, W5, R7. P-W5 is not assigned to a unit in §4. |
| F2 | PARTIAL | The guard closes the interleaving, but its lock shape is wrong (N2). |
| F3 | PARTIAL | The keeper does not reach every step, and it collides with the row transaction (N3); the lapse check is incomplete (N4). |
| F4 | PARTIAL | `file_commit_item` is still deleted by a `commit_id` range before the kc row; P-G4 is not assigned. |
| F5 | PARTIAL | It avoids the `state` index, but the plain read drops the wait on an in-flight claim (N1, a regression). |
| F6 | RESOLVED | |
| F7 | RESOLVED | |
| F8 | RESOLVED | The busy error code is still open (N5). |

## Findings (UNIT | VERDICT | REASON | EVIDENCE | SCOPE). Lead check: all 8 valid

**N1 U1 | defect, REGRESSION (r0 → r1) | High.** r1 made `RevokeWikiDirtyClaims` read the running ids with a plain
read.
- The race: a `claimWikiDirty` that evaluated its `NOT EXISTS` lease subquery before the delete lease committed
  holds row D1 X-locked while still `pending`. The plain read sees `pending` and skips D1. The claim then commits
  `running`, and the worker compiles during step 3.
- If the worker finishes, it deletes its own dirty row (`wiki_dirty.go:263-266`), so the commit-time running-dirty
  check never sees it.
- Lead check: `claimWikiDirty` is at `wiki_dirty.go:210-239`: `FOR UPDATE SKIP LOCKED` plus the lease subquery. The
  r1 text itself says the claim "is caught by the commit-time check", but the finished case defeats that check.
- Scope: §2.1. Use a locking read on the `dataset_id` index only (`SELECT document_id, state ... WHERE dataset_id=?
  FOR UPDATE`), filter `running` in Go, then update by primary key. Add a MySQL pin for a claim racing the lease and
  revoke.

**N2 U1 | defect | High.** The guard as written (`KB FOR SHARE` → kc `FOR UPDATE` on every publish) has two
problems:
- It holds S on the knowledgebase row while waiting on a kc row that a compile worker can hold across `WriteMerged`
  I/O. Every knowledgebase counter writer queues behind that wait: document insert/delete counters
  (`document_crud.go:547-555`, `:824-836`), chunk stats (`chunk/chunk.go:2588-2628`) and dataset updates.
- It cannot be applied to `EnsureScheduled` as written (fact 2). A `FOR UPDATE` + `FirstOrCreate` there would bring
  the missing-row gap-lock/insert-intention 1213 between concurrent first creators. That deadlock already exists in
  `publishEntry`, so it is pre-existing there. This part is INFERRED, with MySQL docs cited as EXTERNAL.
- Lead check: no kc → knowledgebase lock edge exists in this tree (fact 4, confirmed by Neon), so the order itself
  is sound. The cost is contention, not a deadlock cycle.
- Scope: §2.1. Use a two-phase, A4-preserving shape:
  - `publishEntry`: kc `FOR UPDATE` → append when the row exists. On a miss, end the transaction, then in a new one
    take `KB FOR SHARE`, `INSERT ... ON CONFLICT DO NOTHING`, kc `FOR UPDATE`, append.
  - `EnsureScheduled`: a plain existence read; on a miss, a transaction of `KB FOR SHARE` then `INSERT ON CONFLICT DO
    NOTHING`.
  - Fixtures: `newSQLTestScheduler` and `openLeaseTestDB` must migrate and seed `knowledgebase` (N7).

**N3 U1/U2/U3 | defect | High.** The keeper's cancellation does not reach the steps it must stop:
- The fork guard captures the caller's `ctx` in `HoldGuard` (`forkrun/purge.go:492`), and `Purge` uses it (`:596`).
  `GuardForkDocuments` and `guardForkDocuments` run before the lease, at `crud.go:617` and `user_delete.go:235`.
- `cleanupCtx` is derived at `crud.go:611`, before the lease.
- The row transaction at `crud.go:722` has no `WithContext`.
- `preStage` hands no context or keeper handle back to `DeleteTx` (`user_delete.go:189-197`).

The keeper running "until the row transaction returns" also collides with that transaction's own kc delete:
- the touch waits on the X lock, then sees 0 rows, then cancels, possibly while the commit is in flight (INFERRED).
- Scope: §2.1-2.3.
  - Create the lease context before the fork guard and `cleanupCtx`, and thread it into both row transactions.
  - Stop and join the keeper after one synchronous touch just before the row transaction. That leaves ~2.5 min of
    `RetryLockConflicts`, well under the 30 min TTL.
  - Treat touch `(false, nil)` as lease lost and touch `(false, err)` as a retry until a margin before expiry.

**N4 U2/U3 | defect | High.** The commit-time check does not close S10c:
- (a) A post-lapse dirty worker that finished (row deleted) or failed (row back to `pending`, `wiki_dirty.go:271-279`)
  before step 4 passes both the token check and the running-dirty check.
- (b) "Observed inside the delete statement" cannot be implemented: MySQL `DELETE` has no `RETURNING`. A filtered
  delete risks the `state` or `claim_expires_at` index (F5 again).
- (c) On the user route, `user_delete.go:1231` deletes dirty rows by `document_id` before `:1234` (`dataset_id`), so
  a check placed at `:1234` misses the user's own datasets.
- Scope: §2.2/§2.3.
  - Under kc `FOR UPDATE`, also refuse when `claim_expires_at` is NULL or ≤ now. This closes every lapse case.
  - The dirty check is a `dataset_id`-only `FOR UPDATE` read, with a Go-side filter, before the primary-key delete.
  - The user route checks before `:1231`, scoped to `dataset_id ∈ datasetIDs`.

**N5 U2 | defect | Medium.** `deleteDatasetErrorCode` (`crud.go:47-52`) maps only `ErrDatasetChanged` and
`dao.IsLockConflict` to 409. `BeginRestoreLease` wraps the MySQL error with `%v` (`restore_lease.go:137`), so busy
would return 500.
- Scope: add `errors.Is(err, ErrDatasetLeaseBusy)` there, and map the keeper's cancel cause to `ErrDatasetChanged`.

**N6 U2 | defect | Medium.** F4 and P-G4 are not closed:
- `file_commit_item` is deleted by a `commit_id` range (next-key locks) before the kc row.
- The §2.2 step-4 order is inconsistent with `crud.go:799-838`: its "unchanged prefix" already deletes the
  knowledgebase row.
- Scope: delete items by primary key, after a plain id read, and place the `file_commit*` deletes before the
  knowledgebase row (as `user_delete.go:1186-1245` does), plus the pre-transaction touch from N3.

**N7 U1 | pin gap | Medium.**
- The SQLite fixtures (`scheduler_sql_test.go:15-31` with 21 callers, `restore_lease_test.go:58-72`) do not migrate
  `knowledgebase`, so the guard would break the existing tests.
- `TouchRestoreLease` counts changed rows on a second-precision `DATETIME`, so a test TTL/3 under 1 s gives a false
  "lost" (INFERRED).
- Scope: §4 U1 notes, §3 test notes.

**N8 plan | pin gap | Low.** P-W5 and P-G4 are assigned to no unit in §4.

## Remaining risk (for the operator)

- **Regressions in r1 (not shipped; plan text only):** N1 (plain-read revoke), N2 (knowledgebase S lock held across a
  kc wait), N3 (keeper wiring and the commit collision), N5 (busy returns 500).
- **Open in the r1 mechanism:** S10c (N4) and F4/P-G4 (N6).
- **Pre-existing:**
  - residuals R1-R8 (plan §5);
  - `publishEntry`'s missing-row gap-lock 1213 between concurrent first publishers (N2);
  - a narrow `claimWikiDirty` read-view window, closed at commit once N4's expiry check is in.
- **Unproven:** every MySQL lock behaviour above is unproven until the integration tier runs.

## Lead assessment

All four mechanism changes are local to the plan's own units and keep its core: the `delete:` lease, a fence by the
kc token, and kc last. None reopens §2.4's alternatives. Folding them is a plan r2 whose new text has had no
review, because the two-round cap is reached. The operator decides:
- **(a)** fold N1-N8 into plan r2, then implement U1 with the U2/U3 Astra diff pass as the check on the folded
  mechanism; or
- **(b)** authorise a third, narrow plan round on the r2 deltas only.
