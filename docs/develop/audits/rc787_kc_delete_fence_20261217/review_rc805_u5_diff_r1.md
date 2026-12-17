# RC-805 u1/u2/u3 + u5 diff review, round 1 (2026-12-17)

Reviewer: codex gpt-6.1-terra, reasoning effort high (profile: default). The invoker named the model under the operator rule of 2026-12-11 (Terra for routine reviews). That overrides the agent file's regular-tier default of gpt-6.2-sol.
Codex: `0.178.0` app binary, `-s read-only`, exit 0. Its raw output is in the scratchpad (`codex_rc805u5_r1_1513451.out`, session 01a285e8-4a8c-7b90-a448-ac7cd043667a). After the run, `git status --short` in the main tree showed only the pre-existing `M AGENTS.md`, `?? .codegraph/` and `?? .serena/`.
The lead reviewer (Claude) checked every Codex claim and every named question against the branch-tip source. No tests, builds or docker commands were run.

Ranges reviewed:
- u1 `12b7d425a4..fdc92b990e`
- u2 `7359ea5398..db1987420a`
- u3 `c2d47af52d..fce80dcfdf`
- u5 `ae78b11c49..ed93a068ba`

## Impact checked

| Symbol | Tool | Callers / readers found |
|---|---|---|
| `BeginDeleteLease`, `beginDatasetLease`, `takeLockedLease` (new) | codegraph (main-tree index). It did **not** find these symbols because the index is stale against the branch tips, so a branch-tip grep was used. This is an index gap. | `BeginDeleteLease`: `deleteDataset` (`crud.go:658`, u2) and `preStage` (`user_delete.go:322`, u3). `beginDatasetLease`: both public takes. `takeLockedLease`: both phases of `beginDatasetLease`. |
| `BeginRestoreLease` | codegraph callers | Test callers only: restore_lease_test, L1-L6 and the X5 fixture. It has no production caller (this matches design §1). |
| `knowledgebaseExistsShared` (reused) | read `scheduler.go:371-378` | publish phase 2, `EnsureScheduled`, and now take phase 2. |
| `deleteDataset` / `DeleteDatasets` | codegraph impact | The dataset handler, then `DeleteDatasets`, then `deleteDataset`. Also the cross-route (X1-X5), batch and lock-order tests. |
| `preStage` / `DeleteTx` | codegraph impact | The admin handler `DeleteUser`, then `Service.DeleteUser`, then `DeleteTx`, then `preStage`. The u5 X-cells call `DeleteTx` directly. |
| `userDeleteLeasedSeam` (test seam) | grep | Invoked only at `user_delete.go:338`, after the take loop and the revokes, before `preStageExternal`. Set by `rc787_user_delete_test.go`, `rc787_user_delete_mysql_integration_test.go` and `user_delete_mysql_integration_test.go:95-97`. Reset in `rc787_user_fixture_test.go:78`. |

## Findings

| # | Unit | Verdict | Severity | File:Line | Issue | Status |
|---|---|---|---|---|---|---|
| 1 | u3 (pre-existing) | risk | Low | `user_delete.go:222`, `:301-311`, `:332-345` | A panic in `preStage` after `keeper.Add` (in the revoke, the seam or `preStageExternal`) bypasses the `fail` closure, and `DeleteTx` installs its `leases.Release` defer only after `preStage` returns. The keeper then keeps renewing a delete lease until the process ends. This was present at the u3 base; RC-805 did not change it. | VERIFIED (control flow only; no panic source shown). Register candidate, not a fix-loop item. |
| 2 | u2 test | nit | Low | `crud_delete_batch_test.go:62-64` | The existence-read filter matches the SQLite rendering, `SELECT \`id\` FROM \`knowledgebase\` WHERE id = … LIMIT 1`, with no `FOR SHARE` (the SQLite dialect drops locking clauses). So this test cannot see the shared lock being lost. That is covered elsewhere: the lock-order test records the read through `Clauses["FOR"]` (`locktest.go:96`), and on MySQL by u1's `kc-u1-take-kb-read-not-locking` mutant (L6m). | VERIFIED. No action needed. |
| 3 | u3 test (pre-existing shape) | nit | Low | `user_delete_mysql_integration_test.go:138-141` | On the `t.Fatal("never reached a ranked statement")` path, the delete goroutine is not joined before `t.Cleanup` restores `userDeleteLeasedSeam`. That is a data race on the package var, and only on a path that already fails. | VERIFIED. No action needed. |

No defect found in the production diffs.

## Named questions

**1. u2 unmutated assertions bite (not vacuous).**
- The batch test checks `existence != len(ids)` (`:69`) with `ids` = 5 datasets and no kc rows, so every take goes to phase 2. Removing the take gives 0 reads, and one read per batch gives fewer than 5: both fail. The old bound is subtracted only by exactly the matched count, and that count is pinned to `len(ids)`, so the batching bound is otherwise unchanged.
- A reorder inside phase 2 (kc insert before the kb read) does not change the count. The lock-order test catches it. `AssertSequences` uses `reflect.DeepEqual` over the per-transaction sequences (`locktest.go:167-185`), and the FOR SHARE read is recorded (`locktest.go:94-98`). Removing the take drops `[kcd]` and `[knowledgebase kcd]`; reordering gives `[kcd knowledgebase …]`. Both fail.
- Limit: the lock-order fixture has one dataset, so the per-dataset multiplicity is pinned only by the batch count. Neither test pins which dataset each read belongs to.

**2. u3 arming still tests the deadlock it was built for.**
- `lockOrderRanked` (`user_delete_mysql_integration_test.go:30-31`) does not contain `knowledge_compile_docs` or `wiki_document_dirty`. Before RC-805, the take and the revoke therefore never fired the pause, and the first ranked locking statement was the same one the armed pause hits now.
- RC-805's phase-2 `knowledgebase` FOR SHARE would have fired the pause inside the lease take's own transaction, not the row transaction under test. Arming after the takes (seam at `user_delete.go:338`) restores the original pause point.
- The test cannot pass vacuously:
  - If a take fails, the seam is never called, the pause never arms, and the test fails at `:140` ("never reached a ranked statement").
  - A lock wait must be observed in `performance_schema.data_lock_waits` for this schema (`:153-170`), or the test fails.
  - Both errors are checked for 1213, `deleteErr == nil` is required, and `runErr` must be `ErrRecordNotFound`.
- `t.Cleanup` restores the seam on every exit, `t.Fatal` included. Finding 3 is the only race.

**3. X5 bite confirmed.**
- `assertNoCompileRows(D)` (kc, backlog and inflight by `dataset_id`) runs right after `DeleteTx` returns busy and before either publish.
- Without RC-805, the user route's take on the gone D inserts and leases a kc row in a committed transaction. Then E's busy answer reaches `fail` and `keeper.Release` (`lease_keeper.go:265-286`), which ends the claim but does not delete the row. So the assertion sees the orphan, which is the bite the gate's mutant killed.
- The fixture makes the publish meaningful:
  - `SetScheduler(nil)` followed by `InitializePublisher(x.db, nil)` always installs a scheduler on this test's DB: `InitializePublisher` is a no-op only when a publisher is already set (`service.go:125-129`).
  - The F control (no kc row before, exactly 1 after) proves the publisher writes to this DB.
  - `t.Cleanup` restores the previous publisher.
- As the brief says, the later "Publish(D) creates none" check is not an RC-805 bite: `knowledgebaseExistsShared` refuses it on any base.

**4. Production diffs match `rc805_design.md`.**
- Take semantics:
  - Phase 1 is unchanged on a found row (`takeLockedLease`).
  - On a miss, phase 1 commits with nothing written. Phase 2 then runs kb FOR SHARE: gone returns `ErrDatasetGone`, the transaction rolls back and nothing is written. Otherwise it does the OnConflict-DoNothing insert, the read-back FOR UPDATE, and the takeover check repeated on the row as read (L7m).
  - `ErrDatasetGone` returns before the `isLeaseConflict` mapping, with an empty token.
  - The closure's `err` shadowing in phase 2 is local and correct, and `folded` is the outer variable.
- Lock order: phase 2 takes kb S and then kc X, the same order as publish phase 2, `EnsureScheduled` and both delete row transactions (kb X first, kc last).
- Gone branch:
  - Dataset route (`crud.go:658-664`): `return nil, nil` before `keeper.Add`, so it counts as a success. The deferred `keeper.Release` (installed at `:635-639`, nothing registered) and `forkGuard.Release` both run.
  - User route (`user_delete.go:324-327`): `continue`, with no `keeper.Add`, no token and no revoke. `leasedDatasetIDs` omits the id, as design §3 requires.
- Error codes are unchanged: busy maps to `CodeConflict` (X2, A1) and a gone retry to `CodeForbidden` (X2). `ErrDatasetGone` never reaches either mapper.
- Lease release on every non-panic path: the dataset route uses a defer, and the user route uses `fail` plus the `DeleteTx` defer. The panic gap is finding 1, which is pre-existing.

**5. No vacuous X1-X4 or A1 assertion found.**
- X1 and X2 await a pause that must fire before the route ends (`x787AwaitPause` fails on route-end or timeout). They require that a live `delete:` lease exists before the loser runs, the loser's busy error, and that the winner's token is unchanged.
- X3 and X4 `t.Fatal` if the inline pause never fired.
  - Their outcome assertions also pin the timing. A nested route that ran after the outer take would get busy or Forbidden, and `x787SuccessCount` or the `nestedErr` check fails.
  - The predicates require `!x787Locking`. `x787InTx` matches the intended transaction state.
- A1 requires `CodeConflict`, the "under a live delete lease" message (which only `takeLockedLease` produces), the user row intact and the other lease unchanged.

## Verified clean
- `restore_lease.go`: the phase split, the `takeLockedLease` extraction, the sentinel mapping, and `beginLeasePhase2Hook` (nil in production, test-only setter, reset in `t.Cleanup` in L7m).
- `crud.go` gone branch, `user_delete.go` gone skip.
- u1 fixture seeds (K1, W7, `ds-1`): seeded rows only, no assertion changed (design §5 rule).

## Tests touched
- u1: L6 (unit), L6m and L7m (MySQL), plus seeds in K1, W7 and `openLeaseTestDB`.
- u2: the batch and lock-order assertion changes. These were not mutated but are judged to bite (Q1).
- u3: arming of the deadlock pin through the seam (Q2).
- u5: X1-X5 (MySQL integration) and A1 (unit).

## Verdict
SHIP. There are no defects in scope. Finding 1 is a pre-existing Low risk for the bug register. Findings 2 and 3 are nits and need no action.
