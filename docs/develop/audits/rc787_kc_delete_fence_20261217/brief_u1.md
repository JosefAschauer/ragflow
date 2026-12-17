# Implementer brief: RC-787 U1 (delete lease primitive, keeper, wiki-dirty revoke and fence, kc-row creation guard)

Worktree `/home/jo/rf/ragflow_go-rc787`, branch `rc787/u1`, base `6bcf7caf16` (codegraph-indexed).

The plan is binding: `/home/jo/rf/ragflow_go/docs/develop/audits/rc787_kc_delete_fence_20261217/plan.md` r2.1.
- Read §0, §2.1, §2.5 and §3 whole. §2.5 overrides §2.1-§2.3 where they differ.
- §2.2 and §2.3 (the routes) are U2 and U3, not this unit. Read them only to see what your API must serve.
- Where §3 says `ErrDatasetChanged`, read `ErrDatasetLeaseLost` (R3-1).

Gate: `/home/jo/rf/ragflow_go/docs/develop/audits/scripted_steps_20261212/rc787u1_gate.sh`. Read its header, `ALLOW`,
`CELLS`, `CITED` and `MUT_CELLS`.

## A. Hard facts (verified by the lead on `6bcf7caf16`)

- **Repo rules** are in `/home/jo/rf/ragflow_go/.claude/CLAUDE.md`.
  - Go tests run only through the gate (it calls `wp17run.sh`), never raw `go test` or `go build`.
  - New tests are Go tests.
  - Leave `.codegraph/` and `.serena/` alone, and never stage them.
- **Code lookup.** Use CodeGraph first, run in the worktree: `codegraph explore|callers|impact <symbol>`. Use Serena
  `find_referencing_symbols` for callbacks and method values. Grep and Read are for literals and prose.
- **Runner.**
  - The unit tier has no network and no services. The SQLite fixtures ignore `FOR UPDATE`/`FOR SHARE`, so lock
    behaviour is pinned only in the `it` tier.
  - The `it` tier uses a throwaway database in the lab MySQL, dropped on exit (`internal/dao/mysqltest`; follow
    `openOrderMySQL`, `rc649_order_mysql_integration_test.go:28`). It also uses qdrant-go on its private network.
  - Runs are serialized by `flock`. Waiting on another unit's run is normal.
- **The restore lease** (`restore_lease.go`):
  - `BeginRestoreLease` (`:91`) returns `"", nil` with a nil `dao.DB` or an empty dataset id.
  - It locks the kc row with `Find` + `Limit(1)` `FOR UPDATE`. A missing row is created, then read back.
  - It folds inflight with `foldInflightToHead` and stamps owner, token and expiry with `Save`.
  - It wraps a conflict as `fmt.Errorf("%w: %s: %v", ErrRestoreLeaseBusy, …)` (`:137`).
  - `TouchRestoreLease` (`:153`) matches the token only and answers by `RowsAffected`. Do not change it (EE contract).
  - `EndRestoreLease` (`:173`) releases by token whatever the owner; keep it as is.
  - The exported names and signatures stay (EE contract, plan §0).
- **The kc row** (`entity.KnowledgeCompileDataset`): `dataset_id` is the primary key, `claim_expires_at` is a
  second-precision `DATETIME`, and MySQL reports changed rows, not matched rows.
- **`withWriteLock` → `WithDatasetLock`** (`scheduler.go:473`): `FirstOrCreate` under `FOR UPDATE`, then
  `fn(row.ClaimToken)`. When `fn` fails, the insert rolls back with it.
- **`publishEntry`** (`scheduler.go:360`) is today one transaction: `FOR UPDATE` + `FirstOrCreate` + `appendLocked`,
  then the "published backlog entry" log and `s.notify`.
- **`EnsureScheduled`** (`scheduler.go:448`) is one autocommit `INSERT … ON CONFLICT(dataset_id) DO NOTHING`.
- **`EnqueueTx`** (`:412`) never creates the row. It is not a creator and is out of scope.
- **The guard reaches three production kc-row creators** (the lead enumerated them with `codegraph callers`):
  1. `ingestion_service.go:1122` `runTask` → `EnsureScheduled`, **before** the completion transaction. Then
     `completionEnqueueHook` (`:1270`) calls `EnqueueTx` without `OnlyIfScheduled`.
     - Consequence of the guard: a late completion on a deleted dataset now fails with `COMPLETE-ENQUEUE-FAILED`
       (`errDatasetNotScheduled`) and is redelivered. Before, it completed and left an orphan kc row.
     - This is reachable only inside RC-773's window (residual R1). The lead records it as residual R13. Do not
       change `ingestion_service.go`.
  2. `document_parse.go:616` `publishDocumentCleanup` → `PublishDeleted`, outside any transaction.
  3. `knowledge_compiler_wiring.go:484` → `PublishCompleted`, after the dirty transaction commits.

  None of the three runs while its own goroutine holds an uncommitted write to the knowledgebase row on another
  connection. If you find one that does, the phase-2 `FOR SHARE` would wait on itself: STOP and report.
- **The knowledgebase row is hard-deleted** (`crud.go:802`, `tx.Where("id = ?", kb.ID).Delete(&entity.Knowledgebase{})`;
  the entity has no `DeletedAt`).
- **The wiki-dirty claim** (`wiki_dirty.go:210`) is one transaction:
  1. `SKIP LOCKED` `FOR UPDATE` `First` of one row, with a `NOT EXISTS` subquery on the kc table for a live
     `restore:` owner;
  2. then an update to `running`.
  - `processWikiDirty` (`:250`): a nil compile result deletes the row (`:263-266`); an error puts it back to
    `pending` (`:271-279`).
  - `markWikiDocumentDirty` resolves `dao.DB` (`:107`). `wiki_dirty.go` and `restore_lease.go` are whitelisted for
    `dao.DB` in `internal/ingestion/arch_test.go`, **per file**. Put every new `dao.DB` use in one of those two
    files. Then `lease_keeper.go` needs no whitelist entry; if it does need one, say why.
- **The dirty-write fence** is `replaceDirtyWikiProducts` (`knowledge_compiler_wiring.go:448`):
  1. a no-op update on the dirty row;
  2. `First(&dirty)`;
  3. a scope check;
  4. the owner check, which returns nil when the claim is not current;
  5. `replaceLockedDirtyWikiProducts`;
  6. after the commit, `PublishCompleted`.

  It also has a fork caller, `writeForkDirtyWindow` (`internal/ingestion/task/wiki_dirty_fork.go:249/263/268`).
  Trace whether a fence refusal there also ends in `processWikiDirty`'s error path (row back to `pending`), and
  report it.
- **`dao.RetryLockConflicts(ctx, what, attempt func() error)`** (`internal/dao/lock_conflict.go:48`) retries the
  whole closure up to 3 times on 1205/1213. One closure may run phase 1 and phase 2 (R3-5).
- **Fixture reach of the creation guard.** These test files migrate the kc table or build a real scheduler, and most
  have no knowledgebase table (lead grep; `kbrefs` is the count of `Knowledgebase{}` references):
  - `knowledge_compile`: `rc649_dirty_bump`, `rc649_fence_mysql_integration`, `rc649_notify`,
    `rc649_order_mysql_integration`, `rc649_order`, `rc649_p0_integration`, `rc649_terminal_mysql_integration`,
    `rc649_terminal`, `rc649_u7a_enqueue_mysql_integration`, `rc649_u7a_enqueue`, `rc650_r714_qdrant_integration`,
    `rc653_u5_qdrant_integration`, `restore_lease`, `scheduler_integration`, `scheduler_sql` (all `kbrefs=0`);
  - `ingestion/service`: `rc649_u7b_run`;
  - `service`: `rc649_u7b_completion(_mysql_integration)`, `user_delete`;
  - `service/document`: `rc649_delete_fence_integration`, `rc649_notify`, `rc649_u7c_toggle(_mysql_integration)`,
    `rc649_u7d_delete(_mysql_integration)`, `rc649_u7e2_user_delete_race_mysql_integration`;
  - `service/dataset`: `compilation_status`;
  - `admin`: `user_delete`;
  - `handler`: `compilation_status`;
  - `dao`: `rc649_u7a_queue_counter`, `knowledge_compile_queue_migration`, `migration_integration`.

  On a fixture without the knowledgebase table, phase 2's read is a missing-table **error**, not a no-op.
  - Fix a fixture by migrating `entity.Knowledgebase` and seeding the row a test publishes to. Prefer one shared
    seed helper per package over edits test by test.
  - Never weaken an assertion to make a test pass.
  - The gate lists every existing test file you change. The report gives each one a one-line reason.
- R3-7: the task fixtures `dirtyWikiReconcileSetup` (`knowledge_compiler_wiki_reconcile_test.go:137`) and `x6Setup`
  (`rc650_x6_test.go:367`) add `entity.KnowledgeCompileDataset`. `gorm.ErrRecordNotFound` from the fence's kc read
  means no lease.
- **MySQL pause seams.** A shared pause point skips statements that errored, not-found included. Give each pin its
  own test hook (an unexported package `var … func()`, nil in production) and bound every wait (`select` with a
  timeout, then `t.Fatal`). Never wait without a bound.
- If a fact here or in the plan looks wrong against the code, STOP and report it with evidence. Don't work around
  it: the review defects of two earlier units came from the lead's brief.

## B. API (frozen: U2 and U3 are built on it in parallel)

All of it lives in `package knowledge_compile`.

```go
// restore_lease.go
var ErrDatasetLeaseBusy = errors.New("knowledge_compile: the dataset is held by another writer")
var ErrRestoreLeaseBusy = ErrDatasetLeaseBusy // alias: errors.Is keeps working for the EE caller
var ErrDatasetLeaseLost = errors.New("knowledge_compile: the dataset lease was lost")
const DeleteLeaseOwnerPrefix = "delete:"
func BeginDeleteLease(ctx context.Context, datasetID string) (token string, err error)
func CheckDatasetLeaseTx(tx *gorm.DB, datasetID, token string) error

// wiki_dirty.go
func RevokeWikiDirtyClaims(ctx context.Context, datasetID string) error
func LockWikiDirtyForDeleteTx(tx *gorm.DB, datasetIDs []string) (documentIDs []string, err error)

// lease_keeper.go
type DeleteLeaseKeeper struct{ /* unexported */ }
func NewDeleteLeaseKeeper(parent context.Context) (*DeleteLeaseKeeper, context.Context) // leaseCtx
func (k *DeleteLeaseKeeper) Add(datasetID, token string)
func (k *DeleteLeaseKeeper) Finish(ctx context.Context) error
func (k *DeleteLeaseKeeper) Release(ctx context.Context) error
```

Semantics:
- **`BeginDeleteLease`** calls the internal `beginDatasetLease(ctx, datasetID, DeleteLeaseOwnerPrefix,
  RestoreLeaseTTL)`. With a nil DB or an empty id it returns `"", nil`, as the restore lease does.
  - Busy is `fmt.Errorf("%w: %s…", ErrDatasetLeaseBusy, datasetID…)`.
  - Lock conflicts (1205/1213/duplicate) also map to busy, through `isLeaseConflict`.
- **`beginDatasetLease`** holds the body of `BeginRestoreLease`, plus the takeover matrix of plan §2.1, decided under
  the kc row lock on the row's **live** lease. Live means `claim_owner != ""` and `claim_expires_at > now`.
  - Delete asks: busy over a live `restore:` or `delete:` owner; it takes over none, expired or a compile worker.
  - Restore asks: busy over a live `delete:` owner; it takes over the rest, including `restore:`, unchanged.
  - Busy returns before any write: no fold, no stamp. The transaction rolls back, which also undoes a row it just
    created.
  - `BeginRestoreLease` keeps its signature and calls it with `RestoreLeaseOwnerPrefix`.
- **`touchDatasetLease(ctx, datasetID, token, ttl) (expires time.Time, ok bool, err error)`** is internal, in
  `restore_lease.go` (§2.1).
  - It is one transaction: it reads the kc row `FOR UPDATE` by primary key. When the token matches **and**
    `claim_expires_at > now`, it writes `now+ttl` and returns `ok`.
  - It never reads `RowsAffected` and never re-arms a lapsed lease.
- **`CheckDatasetLeaseTx`** is the commit-time kc check of both routes. It is a lead factoring of §2.2 step 5 "last"
  and §2.3 "kc check" into one implementation; the semantics are unchanged.
  - It locks the kc row `FOR UPDATE` by primary key.
  - It returns `fmt.Errorf("%w: %s", ErrDatasetLeaseLost, …)` when the row is missing, its `claim_token` differs, or
    `claim_expires_at` is NULL or ≤ now. Otherwise it returns nil.
  - The caller locks several datasets in sorted order.
- **`RevokeWikiDirtyClaims`** follows plan §2.1: a plain read of the `document_id`s by `dataset_id`, then `FOR
  UPDATE` by primary key in sorted order, a Go filter, and a reset by primary key.
  - The DB is resolved as `markWikiDocumentDirty` resolves it (`dao.DB`). A nil DB returns nil.
  - 1205/1213 are wrapped as `ErrDatasetLeaseBusy`.
  - It works in batches of 1000 ids.
- **`LockWikiDirtyForDeleteTx`** is the commit-time dirty check of both routes (§2.2 step 5 "dirty check" and §2.3;
  the same lead factoring).
  1. A plain read of the `document_id`s with `dataset_id IN ?`.
  2. `SELECT document_id, dataset_id, state, claim_expires_at … WHERE document_id IN ? ORDER BY document_id FOR
     UPDATE`, in batches of 1000.
  3. Refuse with a wrapped `ErrDatasetLeaseLost` when a locked row still has its `dataset_id` in the set, is
     `running` and has `claim_expires_at > now`.
  4. Return the sorted primary keys locked whose `dataset_id` is still in the set. The dataset route deletes by
     them (R3-4).
  - An empty set returns `nil, nil`.
- **The lease predicate** is one Go helper, used by `claimWikiDirty`'s subquery and by the fence: the owner starts
  with `restore:` or `delete:`, and `claim_expires_at > now`.
- **`DeleteLeaseKeeper`** (§2.1 "Lease keeper" plus R3-3):
  - `NewDeleteLeaseKeeper` builds `leaseCtx` with `context.WithCancelCause(parent)`.
  - `Add` ignores an empty token. It registers the pair with a last-confirmed expiry of `now + RestoreLeaseTTL`.
    The first `Add` starts the tick goroutine on `tickCtx := context.WithCancel(leaseCtx)`.
  - Ticks come every `RestoreLeaseTTL/3`. Each `touchDatasetLease` is bounded by a 30 s timeout.
    - A lost lease cancels `leaseCtx` with cause `ErrDatasetLeaseLost`.
    - A DB error is retried with a short backoff and does not cancel.
  - An **independent timer** per lease fires at `lastConfirmedExpiry - RestoreLeaseTTL/6` and cancels `leaseCtx`
    with `ErrDatasetLeaseLost`. It is reset on every confirmed touch.
  - `Finish(ctx)`:
    1. `stopTicks`, join the goroutine, stop the timers;
    2. return the cause if `leaseCtx` already carries `ErrDatasetLeaseLost`;
    3. otherwise one synchronous touch of every lease, under the 30 s bound. A lost lease returns a wrapped
       `ErrDatasetLeaseLost`; a DB error is returned as is.
    - After `Finish` no touch ever runs again.
  - `Release(ctx)` stops the keeper if it is still running. It calls `EndRestoreLease` for every registered lease on
    `context.WithTimeout(context.WithoutCancel(ctx), 30*time.Second)`.
    - It joins the errors and also logs them; callers ignore them.
    - It is idempotent and safe after `Finish`.
  - Test seams (clock, touch function, TTL, interval) are unexported fields or package vars. They are nil or the
    real ones in production.
  - Keeper tests use a touch interval ≥ 1 s or the touch seam, never a sub-second TTL against the DB (plan §3 test
    notes).
- **Two-phase creation guard** (§2.1 plus R3-5):
  - `publishEntry` runs phase 1 and phase 2 inside one `dao.RetryLockConflicts` closure.
    - Phase 1 is kc `FOR UPDATE` `First`, with no `FirstOrCreate` and no knowledgebase lock.
    - Phase 2 runs on a miss: knowledgebase `FOR SHARE`; on a missing row, an Info log and return nil; then
      `INSERT … ON CONFLICT(dataset_id) DO NOTHING` with the tenant set, kc `FOR UPDATE`, and `appendLocked`.
    - A no-op skips the "published backlog entry" log and the notify.
  - `EnsureScheduled`: a plain existence read; if present, nil. Otherwise one transaction: knowledgebase `FOR SHARE`
    (missing: an Info log and nil), then the existing insert.
  - `FakeScheduler`: keep its behaviour unless a test needs the mirror (plan §2.1). Report which you chose.
- **`claimWikiDirty`** skips under the shared lease predicate; this replaces the `restore:`-only subquery.
- **The fence** (§2.1, "Dirty-write fence gains a lease check"):
  - In `replaceDirtyWikiProducts`, after the owner check and before `replaceLockedDirtyWikiProducts`, a **plain**
    read of the kc row runs. `gorm.ErrRecordNotFound` means no lease.
  - Under a live `restore:`/`delete:` lease it returns `fmt.Errorf("%w: …", knowledge_compile.ErrDatasetLeaseBusy,
    …)`: no products, no publish.
  - The owner-check `return nil` stays above it.

## C. Pins (cells; test names are `TestRC787<cell>_<Description>`, subtests allowed)

Files: new `rc787_*_test.go` in `internal/ingestion/knowledge_compile` and `internal/ingestion/task`. MySQL pins
go in `rc787_*_mysql_integration_test.go`, whose first line is `//go:build integration`.

| Cell | Key | Pin | Mutant id (`MUT_CELLS`) → kill clause |
|---|---|---|---|
| L1 | ku | restore over a live `delete:` lease → busy; the delete's token and expiry are unchanged | `ku-u1-restore-takes-delete`: restore takes over delete |
| L2 | ku | restore over a live `restore:` → takes it, as today | `ku-u1-restore-refuses-restore`: restore refuses restore |
| L3 | ku | `errors.Is(err, ErrRestoreLeaseBusy)` on a busy result, and `ErrRestoreLeaseBusy == ErrDatasetLeaseBusy` | `ku-u1-busy-not-alias`: a separate `errors.New` |
| L4 | ku | `withWriteLock`/`WithDatasetLock` on a missing row with a refusing fn leaves no row | `ku-u1-withwritelock-keeps-row`: fn's error swallowed |
| L5 | ku | delete matrix: none/expired/worker → taken (worker inflight folded); live `restore:` and live `delete:` → busy with nothing changed | `ku-u1-delete-takes-live-lease`: delete ignores live lease owners |
| C1 | ku | `CheckDatasetLeaseTx`: match+live → nil; token differs / NULL / expired / missing → `ErrDatasetLeaseLost` | `ku-u1-check-ignores-expiry`: expiry not compared |
| C2 | ku | `LockWikiDirtyForDeleteTx`: running+live of the set → lost; pending and running+expired → returned keys; another dataset's rows not returned | `ku-u1-dirty-check-ignores-running`: no running refusal |
| K2 | ku | a lease lapsed through the real path (short ttl via the internal begin + clock seam, never a column edit), then `Finish` → `ErrDatasetLeaseLost`, expiry not re-armed | `ku-u1-touch-rearms-lapsed`: touch matches token only |
| K3 | ku | the tick goroutine sees a lapsed/lost lease → `context.Cause(leaseCtx)` is `ErrDatasetLeaseLost`; not re-armed | `ku-u1-keeper-ignores-lost`: lost result ignored |
| K4 | ku | a touch that hangs (seam) → the independent timer cancels with `ErrDatasetLeaseLost` before the expiry | `ku-u1-no-expiry-timer`: timer never armed |
| K5 | ku | after `Finish` no touch runs (seam fails the test if called) and the goroutine has exited | `ku-u1-finish-no-stop`: `Finish` does not stop ticks |
| K6 | ku | `Release` with a cancelled parent still ends every registered lease (rows released) | `ku-u1-release-on-parent-ctx`: `Release` uses the parent ctx |
| D10b | ku | touch DB errors (seam) are retried; one error does not cancel; cancel only past last-confirmed expiry − TTL/6 | `ku-u1-cancel-on-first-error`: cancel on the first error |
| W1 | ku | `claimWikiDirty` skips a pending row of a dataset under a live `delete:` lease (and still under `restore:`) | `ku-u1-claim-skips-restore-only`: predicate `restore:` only |
| G1 | ku | `publishEntry` without a knowledgebase row: no kc row, no backlog, no notify (recording mq), nil error | `ku-u1-publish-no-kb-check`: phase 2 skips the kb read |
| G2 | ku | `EnsureScheduled` without a knowledgebase row: no kc row, nil error | `ku-u1-ensure-no-kb-check`: kb read skipped |
| W2 | tu | a running claim at revoke: `RevokeWikiDirtyClaims` resets it; the in-flight `replaceDirtyWikiProducts` writes no products and publishes nothing | `tu-u1-revoke-noop`: revoke resets nothing |
| W4 | tu | a dirty write whose publish runs after the knowledgebase row is gone creates no kc row | `tu-u1-publish-no-kb-check`: phase 2 skips the kb read |
| W9 | tu | under a live `delete:` lease, the fence returns an error wrapping `ErrDatasetLeaseBusy`: no products, no publish; through `processWikiDirty`'s error path the row is `pending`, not deleted | `tu-u1-fence-no-lease-check`: no kc read; `tu-u1-fence-refusal-is-nil`: refusal returns nil |
| L4m | ki | L4 on MySQL | `ki-u1-withwritelock-keeps-row` |
| K1 | ki | take, then `Finish`, in the same wall-clock second → no false lost | `ki-u1-touch-rowsaffected`: touch decides by `RowsAffected` |
| W6 | ki | revoke against a transaction holding the dataset's dirty rows in the opposite order → 1213 (or 1205 with `SET SESSION innodb_lock_wait_timeout=1` on the revoke's connection) → `ErrDatasetLeaseBusy`, bounded, no hang | `ki-u1-revoke-1213-not-busy`: conflict not mapped |
| W7 | ki | the claim holds a pending row `FOR UPDATE` (own hook inside the claim transaction) when the revoke starts: the revoke waits, then resets the `running` row; the worker neither writes nor publishes | `ki-u1-revoke-plain-read`: revoke reads without `FOR UPDATE` |
| G3 | ki | a transaction holds the knowledgebase delete uncommitted; a publish to a dataset without a kc row waits (seen in `performance_schema.data_lock_waits` or the process list), then after the commit creates nothing | `ki-u1-publish-kb-plain-read`: phase 2 reads without `FOR SHARE` |
| G5 | ki | a phase-1 publish to an existing kc row, waiting on a held kc row, takes no knowledgebase lock: a concurrent `UPDATE knowledgebase` counter commits while the publish waits | `ki-u1-phase1-locks-kb`: phase 1 takes kb `FOR SHARE` first |
| G6 | ki | two concurrent first publishes for one dataset → one kc row, two backlog entries, nil errors; force the interleaving with an own hook between the phase-2 steps | `ki-u1-publish-no-retry`: no `RetryLockConflicts` |

Not in U1:
- P-K1's end-to-end delete on an empty dataset goes to U2.
- G3 and W4 simulate the delete with a raw knowledgebase delete.
- The S-cells and P-W3/W5/W8 belong to U2 and U3.

Each mutant is the smallest edit that realizes its clause. If you cannot make a pin red with its mutant, for
example G6 with no deadlock in a run, STOP and report it with the run log (plan §4 U1 failure state). Don't
loosen the pin.

## D. Fixed command list (stop on the first failure; reason only on a STOP)

Set `G=/home/jo/rf/ragflow_go/docs/develop/audits/scripted_steps_20261212/rc787u1_gate.sh` and run every command from
`/home/jo/rf/ragflow_go-rc787`.

1. **Impact first.** Run `codegraph impact` on `BeginRestoreLease`, `claimWikiDirty`, `publishEntry`,
   `mysqlScheduler.EnsureScheduled` and `replaceDirtyWikiProducts`. Record each production caller and test fixture
   reached in the report's "Impact checked" section. Compare them with §A and report any difference.
2. Implement §B.
3. Fix the fixtures (§A fixture reach, R3-7).
4. Write the pins in §C.
5. `bash $G go`.
6. `bash $G unit ku`, then `tu`, `iu`, `ar`, `su`, `du`, `dsu`, `au`, `hu`, `dau` (one call each, or `bash $G unit`).
7. `bash $G it ki`, then `ti`, `si`, `di`.
8. **Commit** with explicit paths, never `git add -A` or `.`: `git add <files> && git commit -m "feat(kc): RC-787 U1
   delete lease, keeper, wiki-dirty revoke and fence, kc-row creation guard"`.
   - Keep the author as configured in the worktree.
   - Add the trailer `Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>`.
   - `.codegraph/` and `.serena/` must not be staged.
9. **Mutants.** Write every mutant in `MUT_CELLS` as a `git diff` patch against the commit, to
   `/home/jo/rf/ragflow-go-lab/build-wp17/rc787u1-evidence/mutants/<id>.patch`. Then `bash $G mutants`.
   - Every mutant must be KILLED.
   - On a SURVIVED or PARTIAL mutant: fix the pin, re-run steps 5-7, amend the commit, re-run `mutants`.
10. `git -C /home/jo/rf/ragflow_go-rc787 status --short` must show no tracked changes. Then report.

Never edit the gate or a file under test while a gate run is in flight: bash reads the script as it runs.

## E. Report

Write it to `/home/jo/rf/ragflow_go/docs/develop/audits/rc787_kc_delete_fence_20261217/u1_impl_report.md`, then
return a short summary. It contains:
- the commit SHA;
- every gate step's `ok` or `STOP` line, verbatim;
- the mutants table (`rc787u1-evidence/mutants.tsv`);
- the "Impact checked" section;
- every existing test file changed, each with a one-line reason;
- the `FakeScheduler` choice;
- the trace of the fork caller `writeForkDirtyWindow` under a fence refusal;
- any fact you challenged;
- anything UNVERIFIED;
- failures in the fixed shape: UNIT, VERDICT, REASON, EVIDENCE (file:line or command output), SCOPE.
