# RC-787 / RC-777 / RC-792: delete fence for knowledge compile (plan r2.1, 2026-12-17)

r2.1 folds Neon review r3 (SHIP WITH FIXES, R3-1 to R3-9) as §2.5, which binds over §2.1-§2.3. The review rounds are
closed (3 of 3: the cap of 2, plus the one extra round the operator authorized). The U2/U3 Astra diff pass and the
MySQL integration pins carry R3-3, R3-4 and R3-5. Residuals R11 and R12 are in §2.5.

r2 applies Neon review r2 (REWORK, N1-N8, `review_r2.md`). The operator chose option (b) on 2026-12-17: fold
N1-N8, then run one narrow round 3 on the r2 deltas only.
- §2.1: locking revoke (N1), a two-phase creation guard (N2), keeper lifecycle and wiring (N3).
- §2.2/§2.3: an expiry check and a locking dirty check (N4), the busy error code (N5), the `file_commit*` order and
  deletes by primary key (N6).
- §3: fixtures and touch precision (N7); §4: P-W5 and P-G4 assigned (N8); §5: R9.
- Lead and advisor additions in r2, all checked against code:
  - **An internal `touchDatasetLease`.** `TouchRestoreLease` re-arms a lapsed lease and answers a false "lost" on
    a same-second touch (changed-rows semantics).
  - **Primary-key locking for the dirty reads.** The lab EXPLAIN on an empty table proves no index choice.
  - **A lease check in the dirty-write fence.** It closes the claim-statement window.
  - **The cause fallback.**

r1 applied Sol review r1 (SHIP WITH FIXES, F1-F8, `review_r1.md` in this directory): §1 gains the dirty
MAP-cache writer (F1); §2 gains lease renewal (F3, closes F4), a KB-row guard on kc-row creation (F2, also R1),
a by-key revoke (F5), immediate token registration and fork-guard release (F6), the S5 busy outcome (F8); F7
corrects §2.3.

Status: plan, not implemented. Review route: `codex-code-reviewer`, standard tier (gpt-6.2-sol). The 17e handover
asked for TIER complex on this plan; the operator rule of 2026-11-05/11-20 (CLAUDE.md "Reviewer strength") reserves
the strong reviewer for one narrow pass on a code diff and never for prose, so the plan goes to the standard
reviewer and the U2/U3 diff gets the one Astra pass (state machine, concurrency). Two rounds at most.
- Round 1 was Sol.
- Round 2 was Neon (REWORK).
- Round 3 is authorized by the operator, narrow, on the r2 deltas only, and goes to Neon (the lab rule for re-review
  rounds). It is the last round.

## 0. Hard facts (read this session, lead-read)

- Compile scheduling truth is MySQL: `knowledge_compile_docs` (the kc row: state, claim owner/token/expiry,
  attempts), `_backlog`, `_inflight` (`internal/ingestion/knowledge_compile/scheduler.go`).
- Every worker write to engine/storage on the batch path runs inside `Consumer.withWriteLock`
  (`consumer.go:443`): `WithDatasetLock` (`scheduler.go:473`) holds the kc row `FOR UPDATE` and the worker
  compares its token inside. That includes `WriteMerged` and its wiki page commits (`consumer.go:1358` →
  `writer.go:509` → `RecordPageEdit`, the only bucket-recreating compile write). Full table:
  `writer_enumeration.md` (explorer, r2) — section 1 below summarizes it.
- `withWriteLock` on a missing kc row: `FirstOrCreate` inserts an empty row, the token compare fails, fn returns
  `errClaimSuperseded`, the transaction rolls back and the insert with it (`scheduler.go:478-488`).
- `CancelInflight` (`scheduler.go:779`) folds inflight back and leaves the row `pending` with no lease, so another
  worker re-claims within `pollInterval` (2 s). `RebuildDataset` avoids that only by `rebuildPause`, which is
  in-process. `CancelInflight` also returns early on a non-live lease and leaves `claim_token` set
  (`:794-798`), so a worker whose heartbeat lapsed keeps passing `withWriteLock`.
- `BeginRestoreLease` (`restore_lease.go:91`) already does what the delete needs: under the kc row lock it folds
  inflight unconditionally, stamps a new owner/token and a live expiry (creating the row if missing), maps
  1205/1213/duplicate to `ErrRestoreLeaseBusy`. A live lease blocks `claimRow` (`:509-512`) and
  `findClaimableID` (`:955`). It has **no production caller in this tree**; the restore that uses it, and
  `RebuildDataset` / `WithDatasetRewriteLock`, live in the downstream enterprise repository. Its exported names are
  therefore an external contract and keep their signatures.
- The wiki-dirty worker (`wiki_dirty.go:181`, started by `Provision`) is a second compile writer on its own table
  `wiki_document_dirty` (PK `document_id`, index on `dataset_id`). It skips a dataset only under a live
  `restore:` lease (`:216-222`). Its write is fenced by the dirty row (same revision, `running`, same owner;
  `internal/ingestion/task/knowledge_compiler_wiring.go:453-473`), and it ends in `PublishCompleted`
  (`:484`), which creates the kc row if missing (`publishEntry` `FirstOrCreate`, `scheduler.go:379-381`).
- The dataset delete (`internal/service/dataset/crud.go:580`) names none of `knowledge_compile_docs`, `_backlog`,
  `_inflight`, `wiki_document_dirty`, `file_commit`, `file_commit_item`. The user delete
  (`internal/service/user_delete.go`) deletes all of them in its row transaction (`:1081-1086`, `:1186-1192`,
  `:1231-1234`, `:1398-1418`), kc rows last.
- Lock order rule (RC-649 U7e1, design A4): the kc row is the last lock of every transaction that takes it with
  other rows (`user_delete.go:1398-1405`).
- Process reach: every mode installs the publisher in `runServer` before the mode dispatch
  (`cmd/ragflow_server.go:616`, `:672`); the ingestor replaces it (`Provision`). The lease below uses `dao.DB`
  directly, like the restore lease (whitelisted in `internal/ingestion/arch_test.go:71`), so it does not depend
  on `defaultClaimer`.
- `file_commit.folder_id` has a plain non-unique index (`entity/file_commit.go:24`). The only non-compile
  `RecordPageEdit` caller is the page-edit handler (`internal/handler/dataset_artifact.go:300`).
- Lab runs qdrant. Unit tier needs no services; MySQL lock behaviour needs the `integration` tier.

## 1. Writer enumeration (deliverable U0; review before the design)

From `writer_enumeration.md` (explorer r2, read-only; lead spot-checked `pool.go:94-128`):

| Writer on the batch path | Verdict | Effect after the delete revokes the token |
|---|---|---|
| Engine merged/structure/nav/graph/contribution writes, wiki page commits | FENCED (`withWriteLock`) | next fenced call returns `errClaimSuperseded`; the batch stops |
| `UpdateProgress`, `SetError`, `TouchClaim`, `Ack`, `ReleaseClaim` | TOKEN | no-op / mismatch |
| `FirstOrCreate` inside `WithDatasetLock` | rolled back with the refused fn | none (pin it) |
| Dataset compile log (`pipeline_operation_log` + `ingestion_task_log`, `dataset_log.go`) | UNFENCED | progress/terminal log rows keep being written until the batch stops; see residual R2 |
| Deferred version flush (`wiki_page_version_batch.go`) | UNFENCED, inert in this tree (recorders nil in `!ee`) | EE-only; residual R4 |
| Model and embedding calls | no persistent write | spend until the next fence |
| Queued engine jobs after a worker-context cancel (`pool.go:112-121` returns on `ctx` while jobs run on) | FENCED call, but can outlive the lock | only on shutdown during a write; pre-existing, residual R3 |

| Wiki-dirty compile: MAP cache writes during the compile, before the dirty-row fence (`knowledge_compiler_wiring.go:201-206`, `:899-907` → `wiki_map_store.go:118`, `:220`; may create the store) | UNFENCED (review F1) | on qdrant the post-commit compile-store drop removes it and `AdmitCreate` refuses a recreate once the KB row is gone (`crud.go:876-891`; user route `dropDatasetStoresAfterDelete`); other engines: residual R7 |

Conclusion: for the compile worker, revoking the token under the kc row lock is enough for every engine/storage
write. The wiki-dirty worker needs its own revoke (§2.1), and its MAP-cache writes before its fence are covered on
qdrant only by the post-commit drop. The delete need not wait for either worker. What remains unfenced is log rows
(R2), a shutdown-only path (R3) and non-qdrant MAP-cache rows (R7).

Recreators of the kc row after the delete commits:

| Recreator | Closed by |
|---|---|
| fenced worker's `WithDatasetLock` `FirstOrCreate` | rollback (above) |
| wiki-dirty worker's `PublishCompleted`, including one whose write committed before the revoke and publishes after the row commit (review F2) | U1 skip + revoke, U2 dirty-row delete, and the KB-row guard on kc-row creation (§2.1) |
| ingestion completion `PublishCompleted` / `EnsureScheduled` | the delete stops/refuses ingestion first; a late one (RC-773's window) is refused by the KB-row guard (§2.1); R1 shrinks to the engine rows of such a document |
| `BeginRestoreLease`, `RebuildDataset` | EE only; residual R4 |

## 2. Design

One mechanism for both routes: **the delete takes the dataset's compile lease before its first destructive step,
and the row transaction checks it and deletes the scheduling rows.**

### 2.1 Lease primitive (U1, `knowledge_compile/restore_lease.go`)

- An internal `beginDatasetLease(ctx, datasetID, ownerPrefix, ttl)` holds the body of `BeginRestoreLease`.
  `BeginRestoreLease` keeps its signature and calls it with `restore:`. New exported `BeginDeleteLease(ctx,
  datasetID) (token, error)` calls it with `DeleteLeaseOwnerPrefix = "delete:"` and `RestoreLeaseTTL` (30 min).
  `EndRestoreLease` already releases by token whatever the owner; it is reused for the delete
  (renamed to `EndDatasetLease` only if the reviewer finds the name misleading; the enterprise call sites then
  change in the downstream repo — default: keep the name, add a doc line).
- Takeover matrix, decided under the kc row lock:

  | live lease held by | restore asks | delete asks |
  |---|---|---|
  | none / expired | take | take |
  | compile worker | take (fold) | take (fold) |
  | `restore:` | take (unchanged behaviour) | **busy** |
  | `delete:` | **busy** (new) | **busy** |

  Busy is `ErrDatasetLeaseBusy`; `ErrRestoreLeaseBusy` becomes an alias of it so the enterprise caller's
  `errors.Is` keeps working.
- "Expired lease with a stale token" is taken over like none: the new token is what makes the lapsed worker's
  next `withWriteLock` fail (the gap `CancelInflight` leaves open).
- The wiki-dirty claim (`claimWikiDirty`) skips a dataset under a live `restore:` **or** `delete:` lease (one
  predicate, both prefixes).
- New `RevokeWikiDirtyClaims(ctx, datasetID)`: one transaction, run after the lease has committed.
  - **Locks by primary key only** (r2, N1, plus the locking-read design checks). Step 1 is a plain read of the
    dataset's `document_id`s by `dataset_id`. Step 2 is `SELECT document_id, dataset_id, state FROM
    wiki_document_dirty WHERE document_id IN ? ORDER BY document_id FOR UPDATE`: record locks on existing primary
    keys, and no dependence on the planner's index choice. (U1 review r1 F5: a key deleted between the two reads
    leaves a gap lock on that key; the wait is bounded and no cycle was found.)
    - Lab EXPLAIN (2026-12-17, empty table): `dataset_id = ?` → `ref` on `idx_wiki_document_dirty_dataset_id`.
      On a populated table a full scan is possible, and a `FOR UPDATE` full scan would lock every dataset's rows.
      Hence the primary-key lock (F5).
  - Rows that still belong to the dataset and are `running` are filtered in Go. Then `UPDATE ... SET
    state=pending, claim_owner='', claim_expires_at=NULL WHERE document_id IN ? AND state=running` by primary key.
  - A row inserted after the plain read is a new `pending` row (`MarkWikiDocumentDirty`), and a new claim skips
    it under the lease.
  - 1205/1213 map to busy.
  - The primary-key lock waits for both kinds of transaction that hold a dirty row of the dataset:
    - an in-flight `claimWikiDirty`. Its `NOT EXISTS` lease subquery is a non-locking read, so it may have missed
      the lease. The r1 plain read did not wait for it and let the claim commit `running` after the revoke.
    - an in-progress dirty write, which holds its row from its no-op update to commit.
  - Afterwards the revoke sees the committed `running` row and resets it. The worker then fails its owner check,
    and neither writes nor publishes.
  - A claim **statement** that started before the lease committed can still reach a row after the revoke. Its
    `NOT EXISTS` subquery reads a snapshot taken at statement start, while its `SKIP LOCKED` scan reads the latest
    rows. The dirty-write fence closes that window:
  - **Dirty-write fence gains a lease check (r2).** `replaceDirtyWikiProducts` (`knowledge_compiler_wiring.go:
    451-473`) holds its dirty row from its no-op update. After that update, inside the same transaction, it reads
    the kc row of the dataset with a **plain** read. It refuses (no products, no publish, row back to pending) when
    the row carries a live `delete:` or `restore:` lease.
    - It refuses by returning a sentinel error, not nil. `processWikiDirty` then puts the row back to `pending`
      through its error path (`wiki_dirty.go:271-279`), so the mark survives a delete that later fails. A nil
      return would make the worker delete its dirty row (`:263-266`).
    - The plain read's snapshot is taken after the dirty-row lock: the fence's existing `First(&dirty)` at
      `:458` is the transaction's first consistent read, and it comes after the no-op update.
    - A lease that committed before that point is seen.
    - A lease that commits later is followed by a revoke. That revoke waits on this dirty row and resets it, and
      this write precedes the delete's step 3, which removes its products.
    - No new lock edge (no kc lock in the dirty write).
    - Pin P-W9.
  - Lossless if the delete later fails: the rows are pending again.
- **Lease keeper (review F3; r2 lifecycle, N3).** A new `deleteLeaseKeeper` in `knowledge_compile` owns a set of
  (dataset, token) pairs and the context `leaseCtx, cancel := context.WithCancelCause(parent)`.
  - **Creation.** The route creates the context **before** its fork guard and before any context derived for
    external work, so the fork guard's held context (`forkrun.HoldGuard`, `purge.go:492`, used by `Purge`
    `:596`) and `cleanupCtx` both derive from `leaseCtx`.
  - **Renewal.** `Add(dataset, token)` registers a lease as soon as it is taken. A goroutine renews every
    registered lease every `RestoreLeaseTTL/3` with a new internal `touchDatasetLease`, not
    `TouchRestoreLease`:
    - It is one transaction. It reads the kc row `FOR UPDATE` by primary key and compares in Go: the token matches
      **and** `claim_expires_at > now`. Only then does it write `now + RestoreLeaseTTL`.
    - **It does not re-arm a lapsed lease.** `TouchRestoreLease` matches the token only (`restore_lease.go:161-163`).
      A lapse followed by a wiki-dirty claim leaves the token unchanged, so it would re-arm the lease and the
      commit-time expiry check would pass.
    - **It does not rely on `RowsAffected`.** MySQL reports changed rows (`restore_lease.go:214`) and the column is
      second-precision. A take and a touch within the same second would answer 0, a false "lost": a spurious 409
      on a small, fast delete.
    - The exported `TouchRestoreLease` stays unchanged (EE contract).
  - **Touch outcomes:**
    - Token gone or lease expired: cancel with cause `ErrDatasetChanged`.
    - A DB error is retried with a short backoff. The keeper cancels with cause `ErrDatasetChanged` only once
      the last confirmed expiry minus a margin (`RestoreLeaseTTL/6`) has passed. One transient DB error does not
      abort the delete; a lapse is still impossible without a cancel first.
  - **`Finish(ctx)`.** It stops and joins the goroutine, then performs one synchronous `touchDatasetLease` of every
    lease. It returns `ErrDatasetChanged` if any lease has a different token or is already expired: a lapse is
    refused here, never re-armed. The route calls it after its last external step, **before**
    the row transaction. The keeper never runs while the row transaction deletes the kc row: a touch that waited on
    that X lock would see 0 rows after the commit and cancel a committed delete.
    - After `Finish`, the leases have a fresh `RestoreLeaseTTL` (30 min). The row transaction with
      `RetryLockConflicts` is bounded by 3 tries × the lock-wait timeout (`dao/lock_conflict.go:41`, about 2.5
      min).
    - The commit-time checks below are the backstop for anything later.
  - **`Release(ctx)`** stops the keeper and calls `EndRestoreLease` for every registered lease, on a detached
    context bounded at 30 s. It is used on every failure exit before the commit.
  - **Row transactions keep their current contexts.** The dataset route has none; the user route has the caller's
    `ctx`. Their correctness rests on the commit-time checks, not on cancellation.
- **kc-row creation guard (review F2, closes R1 for the kc row; r2 two-phase shape, N2).** The knowledgebase row is
  locked **only on the create path**, and always before the kc row (A4):
  - `publishEntry`, phase 1: transaction, kc row `FOR UPDATE` (plain `First`, no `FirstOrCreate`). When the row
    exists, append and commit; no knowledgebase lock is taken. Any existing publish against a dataset whose row
    exists therefore never holds the knowledgebase row while waiting on a compile worker's `WithDatasetLock`
    (counter writers stay unblocked).
  - `publishEntry`, phase 2, on a miss (phase 1 committed with nothing written, releasing its gap lock): a new
    transaction:
    1. `SELECT id FROM knowledgebase WHERE id = ? FOR SHARE`. If it is missing: a logged no-op, return nil.
    2. `INSERT ... ON CONFLICT(dataset_id) DO NOTHING` of the kc row.
    3. kc row `FOR UPDATE`, then append.

    Phase 2 runs under `dao.RetryLockConflicts`: concurrent first creators can still meet the duplicate-key
    S-lock deadlock, which InnoDB detects (1213).
  - `EnsureScheduled`: a plain existence read of the kc row; if it is present, return. Else a transaction:
    `knowledgebase FOR SHARE` (missing: a logged no-op), then the existing `INSERT ... ON CONFLICT DO NOTHING`.
    Today it is one autocommit insert (`scheduler.go:448`); this adds the transaction.
  - **Delete interleavings:**
    - A create racing the delete's row transaction waits on the knowledgebase X lock. After the commit, its locking
      read sees the row gone and does nothing.
    - A phase-1 publish that waited on the delete's kc lock finds no row after the commit, goes to phase 2 and does
      nothing.
    - A publish that commits before the delete locks the kc row has its backlog row removed by that delete.
  - `FakeScheduler` mirrors the no-op on a missing dataset only where a test seeds datasets; otherwise it keeps its
    behaviour. The implementer reports which.

### 2.2 Dataset route (U2, `internal/service/dataset/crud.go` `deleteDataset`)

Order (new steps in bold; current row-transaction order from `crud.go:722-838`):
1. stop ingestion (non-fork), read documents;
   - **create the keeper context** (§2.1) and derive `cleanupCtx` from it (today `crud.go:611` derives it from
     `ctx`);
   - `GuardForkDocuments(leaseCtx, …)` (refusals; nothing removed yet). r2 change: the guard and its `Purge` run on
     `leaseCtx`.
2. **`BeginDeleteLease(kb.ID)`, then `keeper.Add`, then `RevokeWikiDirtyClaims(kb.ID)`**.
   - From the take on, a deferred **`keeper.Release`** runs on any error before the commit and is skipped after a
     successful one.
   - **Error codes (N5):** `deleteDatasetErrorCode` (`crud.go:47-52`) gains `errors.Is(err,
     knowledge_compile.ErrDatasetLeaseBusy)` → `CodeConflict`. `BeginRestoreLease` wraps the MySQL error with `%v`
     (`restore_lease.go:137`), so `dao.IsLockConflict` does not see it. A keeper cancel surfaces as
     `context.Cause(leaseCtx)` = `ErrDatasetChanged` → `CodeConflict`.
     - When a step fails and `context.Cause(leaseCtx)` is non-nil, the route returns that cause (wrapped with the
       step), not `context.Canceled`.
     - Otherwise, for example on `cleanupCtx`'s own 5-minute timeout, the cause is nil and the step's error is
       returned unchanged, as today.
3. `forkGuard.Purge`, object removals, bucket removal, engine data, vision, compile store drop (unchanged, all on
   `cleanupCtx` or `leaseCtx`);
4. **`keeper.Finish`** (one synchronous touch; false → `ErrDatasetChanged`);
5. row transaction. Unchanged up to and including the ingestion-task and folder deletes (`crud.go:722-797`). Then,
   **before the knowledgebase delete** (`:802`), in this order (N6, matching `user_delete.go:1186-1245`):
   - **`file_commit` ids** by `folder_id = kb.ID` and **`file_commit_item` ids** by `commit_id IN ?`, both plain
     reads. Then `DELETE file_commit_item WHERE id IN ?` and `DELETE file_commit WHERE id IN ?`, **by primary key
     only**: record locks, no next-key range on `idx_commit_file`, so no F4 cycle with a worker's `RecordPageEdit`
     insert on another connection.
     - An item inserted after the plain read needs a worker past the fence. That worker's token check fails once
       the lease is held; after a lapse, the commit-time check refuses.
   - **dirty check (N4):**
     1. a plain read of the dataset's dirty `document_id`s by `dataset_id`. It is the first consistent read of the
        transaction, so its snapshot is current.
     2. `SELECT document_id, dataset_id, state, claim_expires_at ... WHERE document_id IN ? ORDER BY document_id
        FOR UPDATE`, by primary key as in the revoke. No dependence on the index choice (gap lock only on a key
        deleted between the reads, F5).
     3. Refuse `ErrDatasetChanged` if a row of the dataset is `running` with `claim_expires_at > now`. After the
        revoke, such a row is a claim taken after a lapse, or (U1 review r1 F6) a claim statement whose snapshot
        predates the lease: then the refusal is a retryable `ErrDatasetLeaseLost` under a live lease (U2 cell DC).
     4. `DELETE FROM wiki_document_dirty WHERE dataset_id = ?`, as the user route does today (`:1234`). This also
        removes a pending row inserted after step 1. Its next-key locks on that dataset's range of the
        `dataset_id` index can make a neighbouring dataset's dirty insert wait until this transaction commits:
        bounded, no cycle, since the dirty inserter takes no kc lock.
     - MySQL `DELETE` has no `RETURNING`, so the check is the locking read, not the delete.
   - the knowledgebase delete and the rest of the current transaction, unchanged;
   - **last: the kc row `FOR UPDATE` by primary key.** Refuse `ErrDatasetChanged` when:
     - its `claim_token` is not this delete's token (the lease was lost, or an EE rebuild's `CancelInflight`
       cleared it), **or**
     - `claim_expires_at` is NULL or ≤ now (N4). This closes every lapse case, including a dirty worker that
       claimed after the lapse and finished (its row deleted, `wiki_dirty.go:263-266`) or failed (its row back to
       `pending`, `:271-279`) before this transaction.

     Then delete kc, backlog and inflight by `dataset_id`.
6. post-commit drops (unchanged). No lease release: the row is gone.

### 2.3 User route (U3, `internal/service/user_delete.go`)

- `preStage` (`user_delete.go:227`):
  - **Keeper context (N3).** `preStage` creates the keeper context first, after `refuseBlockedTasks` and the
    memory refusal. It runs `guardForkDocuments` and `preStageExternal` on `leaseCtx`, so the fork guard's
    `Purge` and the engine/vision drops stop on a cancel.
  - **Order.** After `guardForkDocuments`, before `preStageExternal`, for each deleted dataset in id order:
    `BeginDeleteLease`, `keeper.Add` (review F6: registered as soon as it is taken), then
    `RevokeWikiDirtyClaims`.
  - **Handle.** The keeper is stored on `userDeletionData` (`data.leases`), so `DeleteTx` holds it.
  - **Failure.** On any failure, `preStage` calls `keeper.Release` **and releases the fork guard itself**.
    `DeleteTx` returns before its `forkGuard.Release` defer when `preStage` fails (`user_delete.go:181-185`).
  - **Errors.** Busy maps to the existing retryable refusal. A keeper cancel returns its cause
    (`ErrDatasetChanged`).
- `DeleteTx` (`user_delete.go:181-197`):
  - calls `data.leases.Finish` after `preStage` returns and before `dao.RetryLockConflicts`;
  - defers `data.leases.Release` for any error before the commit;
  - keeps the caller's `ctx` for the row transaction (§2.1).
- `deleteDatabaseRows`:
  - **Dirty check (N4), before the first dirty delete.** It runs before `:1231`, which deletes by `document_id`
    ahead of `:1234` (by `dataset_id`). Same shape as the dataset route:
    - a plain read of the dirty `document_id`s with `dataset_id IN` the leased dataset ids;
    - then `FOR UPDATE` by primary key, in sorted order.
    - Refuse `ErrDatasetChanged` if any row is `running` with a live claim.
    - Rows of datasets the user delete does not lease (a surviving team dataset's documents in
      `data.documentIDs`) are not checked: they are not this delete's to fence.
  - **kc check.** Before the existing kc deletes (still last), lock the kc rows of the leased datasets `FOR UPDATE`
    by primary key in sorted order. Refuse when a token differs or `claim_expires_at` is NULL or ≤ now.
  - **Retries.** Every `RetryLockConflicts` retry repeats both checks. The lease was refreshed by `Finish`, and the
    retries stay well under the TTL.
  - The user route's existing `file_commit_item` delete by `commit_id` (`:1189`) is unchanged. After `Finish` a
    worker holding the kc row fails its token compare before `RecordPageEdit`, so the F4 cycle needs a lost lease;
    the kc check then refuses, after a lock-wait of at most one timeout. Residual R10.
- `ownerCompileIDs` is every kc row of the owner tenant (`user_delete.go:1014`), not only rows of datasets already
  gone (review F7). Rows outside `data.datasetIDs` are not leased; the claim race this leaves is pre-existing and
  is a register candidate (R8), not this unit.

### 2.5 Round-3 amendments (binding; they override §2.1-§2.3 where they differ)

Neon review r3 (`review_r3.md`, SHIP WITH FIXES). The lead checked every item against the code.

- **R3-1 One sentinel.** `ErrDatasetChanged` is in `package dataset`, which imports `service`, so U1 and U3 cannot
  name it.
  - U1 defines `knowledge_compile.ErrDatasetLeaseLost`. The keeper's cancel cause, `Finish` and the
    `touchDatasetLease` refusals use it.
  - The commit-time kc and dirty checks of both routes return it too, wrapped with the dataset id.
  - `deleteDatasetErrorCode` matches `ErrDatasetChanged`, `ErrDatasetLeaseBusy` and `ErrDatasetLeaseLost` →
    `CodeConflict`.
  - The cause test is `errors.Is(context.Cause(leaseCtx), ErrDatasetLeaseLost)`, not `!= nil`: a cancel of the
    parent leaves the cause `context.Canceled` (R3-9c).
- **R3-2 Every external step on the lease context.** In the dataset route, step 3 also moves to
  `cleanupCtx`/`leaseCtx`:
  - `forkrun.BumpPurgeTokenUnderFence` (`crud.go:631`);
  - `deleteDatasetEngineData` (`:666`);
  - the folder-id query (`:699`).

  No step after the take runs on the raw `ctx`.
- **R3-3 Keeper bounds.**
  - Ticks run on `tickCtx, stopTicks := context.WithCancel(leaseCtx)`, and each `touchDatasetLease` is bounded by
    a 30 s timeout.
  - An **independent timer** fires at `lastConfirmedExpiry - RestoreLeaseTTL/6`, is reset on every confirmed
    touch, and cancels `leaseCtx` with `ErrDatasetLeaseLost`. A hung touch cannot let the lease lapse uncancelled.
  - The touch waits on the kc row lock. A compile worker's `WithDatasetLock`, or an EE `DatasetRewriteLockOnly`,
    can hold it.
  - `Finish` calls `stopTicks`, joins, stops the timer, then makes its synchronous touch under the same 30 s bound.
- **R3-4 Dirty delete by the locked keys.** The dataset route deletes `wiki_document_dirty` by the primary keys
  locked in its dirty check, not by `dataset_id`. A by-`dataset_id` delete could take a full scan on a populated
  table and lock other datasets' rows.
  - A `pending` row inserted after the plain read is left behind. Once claimed after the commit, its document is
    gone: `compileDirtyWikiDocument` returns nil on a missing document (`knowledge_compiler_wiring.go:223-227`), and
    the worker deletes the row. Residual R11, self-cleaning.
  - The user route keeps its existing deletes (`user_delete.go:1231`, `:1234`): pre-existing shape, residual R10.
- **R3-5 Retry the whole publish.** `dao.RetryLockConflicts` wraps phase 1 and phase 2 together, so a retry after
  another publisher created the row goes through phase 1 (no knowledgebase lock, no insert).
- **R3-6 Correction.** In §2.2 the dirty check's plain read is **not** the transaction's first consistent read:
  `crud.go:732` and `:741` and the `file_commit*` reads come earlier, so its snapshot is the transaction's. Rows
  inserted after that snapshot are covered by the dirty-write fence's lease check and the kc expiry check, not by
  this read.
- **R3-7 Task fixtures.** The new kc read in `replaceDirtyWikiProducts` needs the kc table in the
  `internal/ingestion/task` SQLite fixtures:
  - `dirtyWikiReconcileSetup` (`knowledge_compiler_wiki_reconcile_test.go:137`) and `x6Setup`
    (`rc650_x6_test.go:367`) add `entity.KnowledgeCompileDataset`;
  - `gorm.ErrRecordNotFound` means no lease;
  - U1's test command adds `./internal/ingestion/task/...`.
- **R3-8 Residual R12.** `BeginDeleteLease` creates a missing kc row without checking the knowledgebase row. A
  second delete that takes the lease after the first one committed, then fails before its row transaction, leaves
  an idle orphan kc row (`EndRestoreLease` keeps it). Accepted: it is idle, and nothing claims it.
- **R3-9 Wiring.**
  - (a) `DeleteTx` defers `data.leases.Release` before calling `Finish`. Leases are taken in sorted dataset-id
    order: `loadUserDeletionData` does not sort (`user_delete.go:358-360`).
  - (b) The `file_commit*` primary-key deletes in `crud.go` are sorted, batched at 1000, and skipped when empty.
  - (d) The F4 line reference for the user route is `user_delete.go:1186`.
  - The dataset route's row transaction has no `RetryLockConflicts`; a 1205/1213 there returns `CodeConflict`
    through `dao.IsLockConflict`, as today.

### 2.4 Alternatives dismissed

- CancelInflight + WithDatasetLock (the rebuild pairing): re-claim gap; the pause is in-process only.
- Holding the kc row lock through the whole delete: object-store and engine I/O inside a transaction others wait on,
  and it breaks A4.
- Refusing while a worker lease is live: deletes would fail for the length of a batch on a busy dataset, and the
  barrier is still needed for the claim after the check.
- Waiting for the worker to exit: unbounded (model calls), and §1 shows the fence makes it unnecessary.

## 3. State table and pins

kc row state when the delete starts × route. One pin per cell; MySQL cells in the `integration` tier
(`knowledge_compile` and `service` packages), the rest unit tier.

| # | kc state at lease time | expected | dataset route pin | user route pin |
|---|---|---|---|---|
| S1 | no row | lease creates the row; delete removes it; no row after commit | P-D1 | P-U1 |
| S2 | idle / completed, empty queues | taken; rows removed | P-D2 | P-U2 |
| S3 | pending, backlog, no lease | taken; no claim during the delete (TryClaim and Claim return not acquired); rows removed | P-D3 | P-U3 |
| S4 | live worker lease, worker between fences | lease taken; inflight folded; the worker's next `withWriteLock` returns `errClaimSuperseded`; no engine/page-commit write after the take | P-D4 | P-U4 |
| S5 | live worker lease, worker **inside** a fenced write | lease take blocks until the write's transaction ends (MySQL); past the lock-wait timeout it returns busy (1205) and nothing is removed (review F8) | P-D5, P-D5b | P-U5, P-U5b |
| S6 | expired worker lease, token still set | taken; the lapsed worker's next fence fails | P-D6 | P-U6 |
| S7 | failed | taken; state kept; rows removed | P-D7 | P-U7 |
| S8 | live `restore:` lease | delete refuses busy, nothing removed | P-D8 | P-U8 |
| S9 | live `delete:` lease (concurrent delete) | second delete refuses busy | P-D9 | P-U9 |
| S10 | lease lost before commit (token changed) | the keeper cancels `leaseCtx` with cause `ErrDatasetChanged`; the fork purge and cleanup steps stop; the route returns 409 (dataset) / the refusal (user); rows kept; repeatable | P-D10 | P-U10 |
| S10a | token changed after `Finish`, before the row transaction | the kc token check refuses; rows kept | P-D10a | P-U10a |
| S10b | keeper touch errors (DB down) | retried; one transient error does not cancel; cancel only past the last confirmed expiry minus the margin | P-D10b (unit, fake clock + touch seam) | shared |
| S10c | lapse followed by a wiki-dirty claim (kc token unchanged), claim still running / finished (row deleted) / failed (row pending) | the kc expiry check refuses in all three; the running case also trips the dirty check | P-D10c ×3 | P-U10c ×3 |
| S10d | keeper vs row transaction | the keeper is stopped by `Finish` before the row transaction: no touch runs during it (pin: a touch seam that fails the test if called after `Finish`) | P-D10d | P-U10d |
| S10e | busy lease (S5b, S8, S9) on the dataset route | `CodeConflict`, not `CodeServerError` (N5) | P-D10e | — |
| S11a | delete fails after the lease, row not failed | lease released; a worker can claim again | P-D11a | P-U11a (k of N released) |
| S11b | delete fails after the lease, row failed | lease released; row stays failed, not claimable | P-D11b | P-U11b |
| S11c | revoke fails after a successful take | that lease released too; fork guard released (user route) | P-D11c | P-U11c |

Wiki-dirty cells:

| # | dirty row state | expected | pin |
|---|---|---|---|
| W1 | pending, dataset under a `delete:` lease | `claimWikiDirty` skips it | P-W1 |
| W2 | running claim at revoke | revoke resets it; the in-flight write finds the owner changed: no engine write, no publish | P-W2 |
| W3 | dirty rows of a deleted dataset (dataset route) | deleted in the row transaction | P-W3 |
| W4 | dirty write committed before the revoke, publish after the row commit | publish finds no knowledgebase row: no kc row recreated (F2) | P-W4 |
| W5 | dirty compile resumes after revoke and the first store drop, writes MAP cache | no compile collection after the commit (qdrant; F1) | P-W5 |
| W6 | revoke racing a member delete of the same dirty row | 1213 → busy, no hang (F5) | P-W6 |
| W7 | `claimWikiDirty` holding a pending row `FOR UPDATE` (lease not yet visible to it) when the revoke starts | the revoke waits, then resets the now-`running` row; the worker neither writes nor publishes (N1; MySQL, pause seam inside the claim transaction) | P-W7 |
| W8 | user route: a dirty row of a leased dataset, `running` with a live claim, reached through `data.documentIDs` | the dirty check before `:1231` refuses (N4c) | P-W8 |
| W9 | a claim whose lease subquery predates the lease reaches its row after the revoke; its write transaction runs under the live `delete:` lease | the dirty-write fence refuses: no products, no publish, the row back to `pending` (not deleted) | P-W9 |

Keeper touch cells (U1):
- **P-K1:** a take, then `Finish`, in the same wall-clock second gives no false "lost". MySQL; also run the delete
  end to end on an empty dataset.
- **P-K2:** a lease lapsed through the real path (TTL elapsed under a test clock or a short-TTL seam, before
  `Finish`), then `Finish`, returns `ErrDatasetChanged`; the expiry is not re-armed.
- **P-K3:** the keeper goroutine sees a lapsed lease and cancels; it does not re-arm it.
- The S10c pins create the lapse **before** `Finish` through the same path. Editing the expiry after `Finish` would
  pass without covering the re-arm.

Guard and lock cells:
- **P-G1/P-G2:** kc-row creation is refused without a knowledgebase row, for `publishEntry` (P-G1) and
  `EnsureScheduled` (P-G2).
- **P-G3 (MySQL):** a publish racing the delete's knowledgebase delete waits, then skips.
- **P-G4 (F4/N6):** the `file_commit_item` delete with a fenced worker after a lease loss ends in refusal, not a
  50 s wait.
  - Dataset route: deletes by primary key, so there is no wait at all.
  - User route: at most one lock-wait timeout, then refusal (R10).
- **P-G5 (MySQL, N2):** a phase-1 publish to an existing kc row takes no lock on the knowledgebase row. Pin: a
  concurrent `UPDATE knowledgebase` counter proceeds while the publish waits on a held kc row.
- **P-G6 (MySQL, N2):** two concurrent first-time publishes for one dataset produce one kc row and two backlog
  entries. A 1213 is retried, not surfaced.

Test notes (N7):
- **Fixtures.** `newSQLTestScheduler` (`scheduler_sql_test.go:15-31`) and `openLeaseTestDB`
  (`restore_lease_test.go:58-72`) migrate the three kc tables only. U1 adds `entity.Knowledgebase` to both and
  seeds a knowledgebase row wherever a test publishes. The existing tests must stay green with only that fixture
  change.
- **Touch precision.** `TouchRestoreLease` counts changed rows on a second-precision `DATETIME`. Keeper tests use a
  touch interval of at least 1 s, or a touch seam, never a sub-second TTL.

Lease matrix cells (U1, unit + one MySQL): restore-over-delete busy (P-L1), restore-over-restore unchanged (P-L2),
`ErrRestoreLeaseBusy` alias `errors.Is` (P-L3), withWriteLock on a missing row leaves no row (P-L4).

RC-792 rows: `file_commit` / `file_commit_item` of the dataset removed (P-D12), with a page commit inserted
before the delete.

Every pin gets one mutant (remove the step it guards) that must turn it red.

## 4. Units

| Unit | Job | Input | Output | Depends on | Failure state |
|---|---|---|---|---|---|
| U0 | writer + recreator enumeration | this plan §1 | reviewed table | — | a reviewer finds an unfenced engine/storage write → design adds a fence there before U1 |
| U1 | lease primitive, keeper (`Add`/`Finish`/`Release`, `touchDatasetLease`, touch policy), dirty skip + primary-key revoke, dirty-write fence lease check (`internal/ingestion/task/knowledge_compiler_wiring.go`), two-phase kc-row creation guard, test fixtures | §2.1 | API + P-L*, P-K1-K3, P-W1, P-W2, P-W4, P-W6, P-W7, P-W9, P-G1-G3, P-G5, P-G6, P-D10b | U0 reviewed | a pin cannot be made red by its mutant → stop, report |
| U2 | dataset route | U1 API, §2.2 | `crud.go` change + P-D*, P-W3, P-W5, P-G4 (dataset) | U1 | integration pins red → back to U2 alone |
| U3 | user route | U1 API, §2.3 | `user_delete.go` change + P-U*, P-W8, P-G4 (user) | U1 (parallel with U2: disjoint files) | same |
| U4 | register + ledger | merged U1-U3 | RC-787/777/792 → DONE lab-side with evidence; residuals registered | U2, U3 | — |

Verification per unit: `bash build.sh --test ./internal/ingestion/knowledge_compile/...`,
`./internal/service/dataset/...`, `./internal/service/...`; then `--test-integration` for the MySQL pins;
`bash build.sh --go`, the binary's help for `--api` and `--admin`, and the `ld.lld` check. A lab deploy plus one
dataset delete on a throwaway dataset with a live compile claim is the runtime check; it is listed, not
authorized by this plan.

Implementer: Sonnet, in `/home/jo/rf/ragflow_go-rc787` (no `isolation: worktree`), `codegraph init` first.

## 5. Residuals (not fixed here; register candidates)

- R1: a document inserted after the delete's read (RC-773's window) can still write engine rows; its kc-row
  recreate is closed by the creation guard.
- R7: wiki-dirty MAP-cache rows written before the dirty fence on a non-qdrant engine (no `AdmitCreate`
  equivalent, `engine/compile_store.go:19-27`). Lab runs qdrant.
- R9: concurrent first-time publishers on a missing kc row can meet an InnoDB-detected 1213 (gap or duplicate-key
  locks). This is pre-existing in `publishEntry`'s `FOR UPDATE` + `FirstOrCreate`; r2's phase 2 retries it
  (P-G6).
- R10: the user route still deletes `file_commit_item` by a `commit_id` range (`user_delete.go:1189`). After a
  lost lease, a fenced worker's `RecordPageEdit` on another connection can make that delete wait one lock-wait
  timeout before the kc check refuses. It is bounded and needs a lost lease, and it is pre-existing in shape.
- R8: the user delete deletes every kc row of the owner tenant (`user_delete.go:1014`) without leasing those
  outside `data.datasetIDs`; a claim on one of them is not fenced. Pre-existing, register candidate.
- R2: dataset compile-log rows are unfenced, and the dataset delete never removes `pipeline_operation_log` rows by
  `kb_id` (the user delete does, `user_delete.go:1240`): orphan log rows on every dataset delete with compile
  history. RC-792 twin.
- R3: `runCompilerJobs` returns on worker-context cancel while queued engine jobs run on after the lock is
  released (`pool.go:112-121`); a shutdown during a fenced write can land after a concurrent delete's drop.
  Pre-existing; affects the EE rebuild fence too.
- R4: EE-only paths (restore lease callers, `RebuildDataset`, version recorders) are not in this tree; the matrix
  in §2.1 changes restore-over-delete to busy, which the enterprise repo must accept.
- R5: the page-edit handler (`dataset_artifact.go:300`) can record a commit for a dataset being deleted; not on the
  compile path.
- R6: `user_delete.go:326` calls `PublishDeleted(..., nil, nil)`, which `event.go:132` drops: the user delete's
  document-deletion events are never enqueued. Check against the register.
