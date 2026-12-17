# RC-787 U2 + U3 diff review, round 1

Reviewer: codex gpt-6-astra (profile: default), Codex app 0.178.0, read-only sandbox, exit 0 (85k tokens). Every claim below was re-checked against the code by the Claude reviewer agent; items marked [agent] are the agent's own additions.
Scope: U2 `git -C /home/jo/rf/ragflow_go-rc787u2 diff 12b7d425a4..4f0e056e2a` (10 files, +1177/-25); U3 `git -C /home/jo/rf/ragflow_go-rc787u3 diff 12b7d425a4..1597ecc188` (6 files, +1025/-54). No build or test was run; gate evidence taken as supplied (rc787u2-evidence/, rc787u3-evidence/).

## Impact checked

- U3 worktree CodeGraph index is STALE (first item): `codegraph callers leasedDatasetIDs` → "Symbol not found"; Codex hit the same. Remedy before round 2: `codegraph sync` (or `codegraph index`) in `/home/jo/rf/ragflow_go-rc787u3`; `codegraph init` does not rebuild. U3 new-symbol reach below was read from source, which is a gap, not a substitute.
- U2 worktree index fine. `codegraph callers deleteDataset` → `DeleteDatasets` (crud.go:575) + 27 test callers; `deleteByColumn` ← `deleteByIDs` (crud.go:971), `deleteDataset` (crud.go:876); `idBatches` ← `deleteByColumn`, the item-id read loop (crud.go:856). `leaseStepError`, `newDeleteLeaseKeeper`: only `deleteDataset` and tests. `deleteDatasetErrorCode` ← `DeleteDatasets` (crud.go:578).
- U3 (source read): `leasedDatasetIDs` ← `deleteDatabaseRows` (user_delete.go:1331, :1519). `DeleteTx` production caller: only `internal/admin/service.go:328`, passing `dao.DB` (grep for the literal; the other `DeleteTx` hits are DAO methods of other types). Seams: grep of non-test assignments finds only the declarations `newDeleteLeaseKeeper = knowledge_compile.NewDeleteLeaseKeeper` (crud.go:48, user_delete.go:109); `userDeleteLeasedSeam`, `userDeleteAttemptSeam`, `datasetDeleteRowsSeam` are never assigned outside tests.
- `codegraph callers CheckDatasetLeaseTx` (U2 tree): `deleteDataset` (crud.go:922) and the U1 test only; plus U3's `deleteDatabaseRows` by source. Multi-row kc readers outside tests: only the user delete's `tenant_id` pluck (user_delete.go:1014 in the base).
- U1 contract read for the routes' usage: `lease_keeper.go:99-286` (`expire` checks `stopped` under `mu`; `Finish` halts then touches on the caller ctx; `Release` detaches ctx, bounds 30 s, is idempotent and safe after `Finish`, cancels leaseCtx with `context.Canceled`), `restore_lease.go:167-231,288-305`, `wiki_dirty.go:224-302`.
- Lock-order counterparts read: `replaceDirtyWikiProducts` (knowledge_compiler_wiring.go:449-494: dirty row write, then plain kc read, lease refusal before any product write), `claimWikiDirty` (wiki_dirty.go:340-373: dirty rows `FOR UPDATE SKIP LOCKED`, kc only in a non-locking `NOT EXISTS` subquery), `mysqlScheduler.WithDatasetLock` (scheduler.go:563-579: kc `FOR UPDATE` first, then `fn(claimToken)`), `claimRow` (scheduler.go:589-602: kc first, refuses a live lease), `beginDatasetLease` (kc row only, own tx), `CheckDatasetLeaseTx` (kc PK FOR UPDATE). Fork guard ctx: `HoldGuard` derives its held ctx from the caller's (purge.go:491-492) and `Purge` uses it (:596), so the guard runs on leaseCtx on both routes; `deleteDatasetEngineData` (crud.go:1389-1402) and `preStageExternal` (user_delete.go:343-375) use only the ctx passed in, no `Background`/`WithoutCancel`.
- Indexes read: `wiki_document_dirty` PK `document_id`, index `dataset_id`; `file_commit.folder_id` index; `file_commit_item` unique `(commit_id,file_id)`; backlog/inflight composite `(dataset_id, queue_position)`, no PK.
- Serena `find_referencing_symbols` not run (package-var seams were checked by source read).
- Side effect: an untracked `.serena/` appeared in `/home/jo/rf/ragflow_go-rc787u2` during the Codex run (18:39, after the patch capture). No tracked file changed in either worktree. Leave it out of staging.

## Findings

No finding of severity Low or above survived verification. Notes below are recorded so the next round does not re-derive them.

### N1. UNIT: U2 + U3, success path does not cancel leaseCtx [agent + codex]
- VERDICT: NO FIX (informational)
- REASON: on commit neither route calls `Release`, so `leaseCtx` (a `WithCancelCause` child of the request ctx) is never cancelled explicitly. `Finish` already stopped the tick goroutine (joined) and every timer, and `expire` is a no-op once `stopped`, so nothing runs on it; the child is reclaimed when the request ctx ends. U2 creates one per dataset in a batch delete; still bounded by the request.
- EVIDENCE: crud.go:634-640,934; user_delete.go:229-234,261,301; lease_keeper.go:107-114,219-235,284.
- SCOPE: none required. If wanted: a `defer` of a keeper-owned cancel on the success path.
- Status: VERIFIED.

### N2. UNIT: U3 kc lock acquisition across leased and unleased owner rows [agent]
- VERDICT: NO FIX
- REASON: the leased kc rows are locked in sorted order (`CheckDatasetLeaseTx`, user_delete.go:1519-1523), then `removeIDs` locks the sorted union with `ownerCompileIDs` (:1511-1524), so the overall kc acquisition is not one sorted pass. A cycle needs a second transaction that locks two of these kc rows; the unleased ones are the owner tenant's kc rows with no dataset in `data.datasets`, which no other multi-row locker takes. Lock conflicts are retried by `RetryLockConflicts` anyway.
- EVIDENCE: user_delete.go:1503-1530.
- SCOPE: none.
- Status: VERIFIED (no second multi-row kc locker found by source read; SUSPECTED-level only for EE code not in this tree).

### N3. UNIT: U2 backlog/inflight deletes by `dataset_id` [agent]
- VERDICT: NO FIX (record; optional EXPLAIN)
- REASON: the tables have no primary key; the delete uses the `(dataset_id, queue_position)` index (leading column), so no full scan, but it takes next-key locks on the dataset's range and the gap up to the next key. A publisher of a dataset whose id sorts into that gap, holding its own kc row, waits on its backlog insert until the delete commits. The delete holds no lock that publisher needs and these are its last statements: bounded wait, no cycle. The shape is prescribed by plan §2.2 step 5 ("delete kc, backlog and inflight by `dataset_id`"); R3-4 narrowed only the dirty table. Not measured on a populated table.
- EVIDENCE: crud.go:925-929; knowledge_compile_doc.go (KnowledgeCompileEntry index tags); plan.md §2.2 step 5.
- SCOPE: none in U2. If the lead wants proof: `EXPLAIN DELETE FROM knowledge_compile_docs_backlog WHERE dataset_id = ?` on a populated lab table.
- Status: VERIFIED (index use); SUSPECTED-free of real impact (unmeasured).

## Answers to the narrow questions

### Q1 lease state machine — CLEAN, except that leaseCtx is not cancelled on commit (N1, harmless)
- U2 (crud.go:600-950): before the keeper (fork profile read, stop wait, document read) nothing to release. Guard failure (:647): no lease yet; deferred `Release` is a no-op with no leases and cancels leaseCtx. Take failure (:656): no token, nothing registered (an ack lost after a committed take is U1's lingering-until-TTL case). `Add` follows the take with no fallible step between (:660). Revoke/purge/bump/object/bucket/engine/vision/store failures: deferred `forkGuard.Release`, `cancel`, then `keeper.Release(ctx)` (LIFO, :636,:642,:651). `Finish` failure (:740): returns before any row read; deferred Release ends the lease. Folder read and row-tx failure (any, incl. `ErrDatasetChanged`, 1205/1213): `committed` false → Release. Commit: `committed=true` (:934), no Release (kc row deleted in the tx). After `Finish` nothing renews; a loss after `Finish` is caught by `CheckDatasetLeaseTx` in the tx (:922), the last lock.
- U3 (user_delete.go:212-341): refusals before the keeper (:290-296) return before `DeleteTx` registers its defers, with `data.leases` unset and nothing taken. Guard failure (:302-306): Release. Any take/revoke/seam/external failure: `fail` releases the fork guard and every registered lease (k of N, :308-313); leases are taken one per own transaction in sorted id order (:319-331), so no lock is held across takes and the order is consistent with other single-dataset lockers. `Finish` failure (:237): deferred Release (:230-234) and the deferred guard release (:226). Retry exhaustion: same defers. Commit: `committed=true` (:261). `data.datasetIDs` comes from a PK `Find` (:447-458): no duplicates, so no self-refusal on a second take of one id.
- U11c test (rc787_user_delete_test.go:398-430): the fixture seeds no dirty rows, so `lockDirtyRows` issues no query and the two `wiki_document_dirty` queries are kb-1's and kb-2's revoke reads; the test asserts exactly 2 queries (so kb-2 was taken) and both leases released. SOUND, but it relies on the fixture having no dirty rows.
- U10k test (:226-252): the wrapper cancels the keeper's parent with cause `ErrDatasetLeaseLost`; `context.Cause(leaseCtx)` inherits it, and the test asserts `errors.Is(err, ErrDatasetLeaseLost)`, no engine drop, rows kept, lease released. SOUND.
- U11c fork guard: by code reading it IS released on the revoke-failure path: `fail` → `forkGuard.Release()` (:310) before `keeper.Release` (:311). Not dynamically proven (no fork lease in the SQLite fixture).

### Q2 R3-3 usage — CLEAN
- U2: every step after the keeper runs on `leaseCtx` or `cleanupCtx` (derived from it, :641): guard (:647), take (:656), revoke (:661), purge (guard ctx), bump (:673), objects/bucket (:682-703), engine data (:708), legacy vision (:715), VG wipe (:721), store drop (:733), folder read after `Finish` (:747). Exceptions: `keeper.Finish(ctx)` (:740) and `keeper.Release(ctx)` (detached inside, lease_keeper.go:274), as documented; the row transaction keeps its pre-existing context-less `dao.DB.Transaction` (:770), which plan §2.5 R3-2 does not list. `Finish` is before the row transaction and its error gates it.
- U3: guard, takes, revokes, external pre-stage on `leaseCtx` (:302-337); row transaction on the caller `ctx` (:255) per plan §2.3; `Finish` (:237) before `RetryLockConflicts` (:244) and gates it.
- `leaseStepError` (crud.go:55-60, user_delete.go:120-125): returns the cause wrapped with `%w` only when `errors.Is(cause, ErrDatasetLeaseLost)`; a parent cancel (`context.Canceled`) or cleanupCtx timeout returns the step error unchanged. `deleteDatasetErrorCode` maps Busy/Lost/Changed/lock conflict to `CodeConflict`.

### Q3 R3-4 / R3-5 locking — CLEAN (static; populated-table plans not measured)
- U2 dirty: `LockWikiDirtyForDeleteTx` plain-reads ids by the `dataset_id` index, locks by PK in sorted order, returns only keys still in the set; `deleteByColumn(..., "document_id", ...)` deletes by PK (crud.go:872-878). No full scan, no other dataset's row locked (F5 gap-on-deleted-key qualification still applies).
- U2 page history: `file_commit` ids by indexed `folder_id`, items by `commit_id IN` (leading column of `idx_commit_file`), both non-locking reads; deletes by PK, sorted, batched 1000, skipped when empty (crud.go:851-869, 952-984). Record locks only, so no insert-intention conflict with a worker's `RecordPageEdit` (G4d pins it on MySQL). An item committed after the snapshot is orphaned only past a lost fence (plan §2.2, accepted).
- U2 scheduling rows: kc by PK; backlog/inflight by `dataset_id` on the `(dataset_id, queue_position)` index: next-key locks on this dataset's range plus the gap to the next key, which can make a backlog insert of a dataset whose id sorts in that gap wait until commit. The deleting tx needs no lock that inserter holds, and the statements run right before commit: bounded wait, no cycle. Same shape plan §2.2 accepted for the dirty table.
- Lock order vs the dirty worker: worker = dirty row X-lock, then plain kc read (knowledge_compiler_wiring.go:453-486); delete = dirty rows, then kc row last. Consistent. Vs `WithDatasetLock` / publisher phase 1: kc row first, then refusal under the live delete lease; a cycle needs a lapsed lease plus a worker past the fence, which `CheckDatasetLeaseTx` refuses and a 1213 maps to `CodeConflict`.
- U3: the whole `RetryLockConflicts` closure re-runs `deleteDatabaseRows`, so both `LockWikiDirtyForDeleteTx` (:1331-1335) and the per-id `CheckDatasetLeaseTx` loop (:1519-1523) repeat on every attempt. Order: dirty check before the dirty deletes, kc checks after every other table, followed only by the kc/backlog/inflight deletes: the "kc row last" rule holds. The user route's dirty deletes by `document_id`/`dataset_id` are residual R10 (not re-raised).

## Other verdicts

- K1e (ALTER `claim_expires_at` to `DATETIME` on a throwaway DB): SOUND as a pin. The test reads the stored expiry after the take and after `Finish` and fails unless at least one try stored equal values, so the same-value touch is proven exercised, not assumed; the column change is confined to `rc787_k1e`. It does not say how often the case occurs on the real `datetime(3)` column (rare, same millisecond), which is not what the pin claims.
- U11c `AddError` callback instead of dropping the table: SOUND; it fails the second revoke after the first lease is registered, which is the exit under test.
- U10k qdrant-typed engine whose `DropChunkStore` returns `ctx.Err()`: SOUND for what it pins (the route passes a lease-derived ctx to the store drop); it is not a test of real Qdrant cancellation.
- §F `user_delete_postcommit_test.go`: NOT WEAKENED for any supported contract. Dropped: visibility of the caller's uncommitted row and rollback through an outer tx, which `DeleteTx`'s comment (user_delete.go:208-211) declares unsupported; the only production caller passes `dao.DB` (admin/service.go:328). Kept: no storage/bucket removal inside `DeleteTx`, snapshot carries document ids and locations; added: rows actually gone. Residual: a mutant switching `loadUserDeletionData` from `db` to `dao.DB` would now survive, but with `db == dao.DB` it is not observable.
- §F3 P-A anchor `tx.Statement.Table == "dialog"`: NOT WEAKENED. `deleteEvaluationsEE` is a CE no-op, so the first statement of `deleteDatabaseRows` with an owner tenant is the `Chat` id select (user_delete.go:1089-1102); the anchor skips the lease take, revoke and `Finish` transactions that now precede it on the same marked ctx. If the anchor never matched, the test would stall at P-A rather than pass.
- U2 `crud_delete_lockorder_test.go`: STRENGTHENED. The old row-tx sequence is kept unchanged and extended with the final `knowledge_compile_docs` lock; the take and `Finish` transactions are asserted as their own sequences around the purge-token bump.
- Known for U4, not re-raised: `internal/admin/handler.go:346` maps every user-delete error to 500.

## Verified clean

- Error mapping: `deleteDatasetErrorCode` (crud.go:66-72) maps Busy, Lost, Changed and lock conflicts to `CodeConflict`; `leaseStepError` keeps `%w`.
- U2 dirty delete removes only keys returned by `LockWikiDirtyForDeleteTx`, which drops rows whose dataset left the set (wiki_dirty.go:285-300).
- `idBatches` copies before sorting (no mutation of the caller's slice); empty input → no statement.
- U3 `data.datasetIDs` are distinct (PK `Find`, user_delete.go:447-458).
- Concurrent user deletes that share a dataset: the second take refuses busy (`leaseRefused` for `delete:`), so no two row transactions lock overlapping kc sets under live leases.

## Tests touched

- U2: new `rc787_delete_lease_test.go`, `rc787_delete_lease_mysql_integration_test.go` (K1e, G4d, D5/D5b), `rc787_fixture_test.go`, `rc787_w5_qdrant_integration_test.go`; edited `crud_delete_lockorder_test.go` (strengthened), `setup_test.go`, and three `internal/service/document/*_mysql_integration_test.go` fixtures (AutoMigrate lists only).
- U3: new `rc787_user_delete_test.go`, `rc787_user_fixture_test.go`, `rc787_user_delete_mysql_integration_test.go`; rewritten `user_delete_postcommit_test.go` (§F) and `rc649_u7e2_user_delete_race_mysql_integration_test.go` (§F3, P-A anchor). Neither rewrite weakens a supported contract (see above).
- None run by this review.

## Verdict

- Q1: CLEAN on both routes; literal caveat: leaseCtx is not cancelled on commit (N1), harmless because Finish joined the goroutine and stopped the timers.
- Q2: CLEAN; only the documented `Finish`/`Release` (and the unchanged row-tx context) are off leaseCtx.
- Q3: CLEAN statically; bounded cross-dataset gap waits on backlog/inflight, no cycle; populated-table plans not measured.
- Overall: SHIP (codex: SHIP; agent concurs). Not a runtime or populated-MySQL lock-plan certification; U3 CodeGraph index was stale.
