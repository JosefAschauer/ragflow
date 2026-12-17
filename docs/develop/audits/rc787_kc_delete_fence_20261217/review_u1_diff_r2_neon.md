# RC-787 U1 Diff Review — Round 2 (`22f86d6575..12b7d425a4`)

> Run record (lead, 2026-12-17): agy `gemini-4-neon-high`, default mode, `--sandbox`, read-only allowlist
> (scratchpad `neon_settings.json`), brief `neon_brief_u1_r2.md`. Exit 0, tree unchanged. Two `search_web` queries,
> both generic Go standard-library documentation (context.AfterFunc, Timer.Stop). Lead check: the F1 reasoning
> (stopped written only in `halt`; `renew` joined before `halt` returns; no `k.mu` taker derived from `leaseCtx`)
> matches the lead's own read of `lease_keeper.go`. Verdict SHIP, no new findings. U1 closed at `12b7d425a4`.

## Resolution Table (F1–F6)

| ID | Status | Evidence |
|---|---|---|
| **F1** | **RESOLVED** | [`lease_keeper.go:107-124`](file:///home/jo/rf/ragflow_go-rc787/internal/ingestion/knowledge_compile/lease_keeper.go#L107-L124) (`expire` checks `k.stopped` under `k.mu` and cancels under `k.mu`; `armTimer` registers `k.expire`); [`rc787_lease_test.go:446-470`](file:///home/jo/rf/ragflow_go-rc787/internal/ingestion/knowledge_compile/rc787_lease_test.go#L446-L470) (K7 control + post-`Finish` check); [`ku-u1-expiry-ignores-stopped.patch`](file:///tmp/claude-1000/s/168017702026/scratchpad/ku-u1-expiry-ignores-stopped.patch) KILLED by K7 and regenerated [`ku-u1-no-expiry-timer.patch`](file:///tmp/claude-1000/s/168017702026/scratchpad/ku-u1-no-expiry-timer.patch) KILLED by K4 ([`u1_mutants_r1.tsv:15,18`](file:///tmp/claude-1000/s/168017702026/scratchpad/u1_mutants_r1.tsv#L15-L18)). |
| **F2** | **RESOLVED** | [`rc787_lease_mysql_integration_test.go:357-365,395-400`](file:///home/jo/rf/ragflow_go-rc787/internal/ingestion/knowledge_compile/rc787_lease_mysql_integration_test.go#L357-L400): rival `Exec` and `Commit` errors are sent on buffered `rivalErrs` (cap 2) and asserted `nil` on the main test goroutine after `rc787Await(t, rivalDone, ...)`. |
| **F3** | **RESOLVED** | [`rc787_dirty_fence_test.go:129,140,148,179-204`](file:///home/jo/rf/ragflow_go-rc787/internal/ingestion/task/rc787_dirty_fence_test.go#L129-L204): vacuous `publisher.calls` dropped in the worker subtest; `rc787PublishState` snapshots backlog count and scheduling row (`last_queue_position`, `state`, `claim_attempts`) after `BeginDeleteLease` and before `replaceDirtyWikiProducts`, and verifies it is unchanged after refusal. |
| **F4** | **N/A** | Not taken by the lead (`brief_u1_fix_r1.md:8`); no new case found outside the `TTL/6` (5 min) margin against `innodb_lock_wait_timeout` (~50 s) ([`restore_lease.go:176-177,203`](file:///home/jo/rf/ragflow_go-rc787/internal/ingestion/knowledge_compile/restore_lease.go#L176-L203), [`lease_keeper.go:137`](file:///home/jo/rf/ragflow_go-rc787/internal/ingestion/knowledge_compile/lease_keeper.go#L137)). |
| **F5** | **RESOLVED** | [`wiki_dirty.go:218-223`](file:///home/jo/rf/ragflow_go-rc787/internal/ingestion/knowledge_compile/wiki_dirty.go#L218-L223): "no gap lock" removed and replaced with the accurate missing-key gap-lock behavior (bounded wait, no cycle found); no other `"no gap lock"` phrasing remains in `wiki_dirty.go`. |
| **F6** | **RESOLVED** | [`wiki_dirty.go:267-274`](file:///home/jo/rf/ragflow_go-rc787/internal/ingestion/knowledge_compile/wiki_dirty.go#L267-L274): doc comment of `LockWikiDirtyForDeleteTx` updated to include a claim whose statement snapshot predates the lease and note the retryable `ErrDatasetLeaseLost` under a live lease; the error string at [`:298`](file:///home/jo/rf/ragflow_go-rc787/internal/ingestion/knowledge_compile/wiki_dirty.go#L298) remains neutral. |

---

## Detailed Verification of Review Questions

### 1. F1 — `DeleteLeaseKeeper.expire`, deadlock safety, K7, and mutants
- **Window closed (`INFERRED`):**
  - `k.stopped` is written in only one place: `halt` ([`lease_keeper.go:221-224`](file:///home/jo/rf/ragflow_go-rc787/internal/ingestion/knowledge_compile/lease_keeper.go#L221-L224)), called by `Finish` (`:242`) and `Release` (`:266`).
  - `expire` ([`:107-114`](file:///home/jo/rf/ragflow_go-rc787/internal/ingestion/knowledge_compile/lease_keeper.go#L107-L114)) acquires `k.mu`, checks `k.stopped`, and calls `k.lost(datasetID)` before releasing `k.mu`. Because `k.mu` orders `expire` against `halt`'s `k.stopped = true`: either `expire` cancels `leaseCtx` before `halt` sets `k.stopped` (so `Finish` observes `ErrDatasetLeaseLost` at [`:243`](file:///home/jo/rf/ragflow_go-rc787/internal/ingestion/knowledge_compile/lease_keeper.go#L243)), or `expire` observes `k.stopped == true` and returns without cancelling.
  - All callers of `lost` / `k.cancel`:
    1. `expire` (`:113`) — synchronized by `k.mu` + `k.stopped`.
    2. `renew` (`:204`, `case !ok`) — runs only on `k.run()`, which `halt` joins via `if started { <-k.done }` (`:225-227`) before returning; `Add` checks `k.stopped` under `k.mu` (`:134-136`) in the same lock domain as `halt`'s read of `started` + write of `stopped`, so `k.run()` cannot start after `halt` observes `started == false`.
    3. `Release` (`:284`, `k.cancel(context.Canceled)`) — intentional shutdown cancellation.
  - `Add` (`:134`) and `renew` (`:209`) also check `k.stopped` under `k.mu` before calling `armTimer`, so no new expiry timer can be armed after `halt`.
- **Deadlock check (`INFERRED` + `EXTERNAL`):**
  - Inside `lease_keeper.go`, the only contexts derived from `leaseCtx` are `k.tickCtx` (`context.WithCancel`, [`:82`](file:///home/jo/rf/ragflow_go-rc787/internal/ingestion/knowledge_compile/lease_keeper.go#L82)) and `renew`'s per-touch `context.WithTimeout(k.tickCtx, ...)` ([`:188`](file:///home/jo/rf/ragflow_go-rc787/internal/ingestion/knowledge_compile/lease_keeper.go#L188)); cancelling them only closes done channels and does not take `k.mu`.
  - Any `context.AfterFunc` registered by a caller on `leaseCtx` runs its callback in its own goroutine rather than synchronously inside `cancel` (`EXTERNAL`: https://pkg.go.dev/context#AfterFunc), and `cancelCtx`'s children map is unexported so callers cannot attach synchronous cancel hooks.
  - `halt` releases `k.mu` (`:224`) *before* joining `<-k.done` (`:226`), so `k.run()`/`renew` blocking on `k.mu` (`:160`, `:207`) while `expire` holds `k.mu` cannot cycle with `halt`.
  - `halt` holds `k.mu` while calling `l.timer.Stop()` (`:228-234`), which is safe because `Timer.Stop` on an `AfterFunc` timer does not wait for an already-started callback to finish (`EXTERNAL`: https://pkg.go.dev/time#Timer.Stop). Likewise, `armTimer` (`:123`) calling `time.AfterFunc` while holding `k.mu` cannot self-deadlock even if `wait <= 0`, because `AfterFunc` invokes the callback in a separate goroutine (`EXTERNAL`: https://pkg.go.dev/time#AfterFunc).
- **K7 and mutants:**
  - `TestRC787K7_ExpiryAfterHaltDoesNotCancelTheLeaseContext` ([`rc787_lease_test.go:446-470`](file:///home/jo/rf/ragflow_go-rc787/internal/ingestion/knowledge_compile/rc787_lease_test.go#L446-L470)) deterministically pins both halves (control `expire` before `halt` yields `ErrDatasetLeaseLost`; `expire` after `Finish` leaves `context.Cause(leaseCtx) == nil`), and kills `ku-u1-expiry-ignores-stopped`.
  - Regenerated [`ku-u1-no-expiry-timer.patch`](file:///tmp/claude-1000/s/168017702026/scratchpad/ku-u1-no-expiry-timer.patch) replaces only `l.timer = time.AfterFunc(wait, func() { k.expire(datasetID) })` with `_, _ = wait, datasetID` at line 123 — removing the exact same timer-arming step as round 0, still killed by K4.

### 2. F2 — G6 rival error checks
- **Reached on every path & no post-test `t.Error` from the new code (`INFERRED`):**
  - The rival goroutine ([`rc787_lease_mysql_integration_test.go:361-365`](file:///home/jo/rf/ragflow_go-rc787/internal/ingestion/knowledge_compile/rc787_lease_mysql_integration_test.go#L361-L365)) sends both errors (`Exec`, `Commit`) into `rivalErrs` (buffered capacity 2) and calls no `t.*` methods, so it cannot panic with a post-test `t.Error` or block on send even if the test exits early via `t.Fatal` (`:387`, `:393`, `:395`).
  - Publisher errors at [`:384`](file:///home/jo/rf/ragflow_go-rc787/internal/ingestion/knowledge_compile/rc787_lease_mysql_integration_test.go#L384) use `t.Errorf` (not `t.Fatalf`), so every non-timeout path where the hook ran reaches `rc787Await(t, rivalDone, ...)` (`:395`) and then drains both errors from `rivalErrs` (`:396-400`) on the main test goroutine. Because `defer close(rivalDone)` runs after both sends, draining two elements after `<-rivalDone` cannot block.
  - Note (pre-existing, outside the fix diff): line `:367` (`t.Error` inside `publishPhase2Hook`) runs on a publisher goroutine; on the normal path both publishers finish before line `:389`, and it could only run after test exit if the 60 s timeout at `:387` fired while `AwaitLockWait` was still active.
- **Fails if the rival is the deadlock victim (`INFERRED`):**
  - If InnoDB picks `rival` as the deadlock victim during its `UPDATE knowledgebase`, MySQL returns Error 1213 on `rival.Exec`, which is sent first on `rivalErrs` and causes `t.Errorf("the rival's Exec failed ...")` at [`:398`](file:///home/jo/rf/ragflow_go-rc787/internal/ingestion/knowledge_compile/rc787_lease_mysql_integration_test.go#L398) regardless of whether `rival.Commit()` subsequently returns `nil` or an error.

### 3. F3 — W9 worker subtest publish-state snapshot
- **Coverage of `publishEntry` writes (`INFERRED`):**
  - In `publishEntry` ([`scheduler.go:380-470`](file:///home/jo/rf/ragflow_go-rc787/internal/ingestion/knowledge_compile/scheduler.go#L380-L470)) and `appendLocked` ([`scheduler.go:282-299`](file:///home/jo/rf/ragflow_go-rc787/internal/ingestion/knowledge_compile/scheduler.go#L282-L299)), every committed publish inserts 1 row into `KnowledgeCompileBacklog`, increments `KnowledgeCompileDataset.LastQueuePosition` by 1, applies `applyEnqueueState` to `State` and `ClaimAttempts`, and (if empty) backfills `TenantID` in the same `tx.Save(row)` (`s.notify` is a no-op here because `Provision` is passed `mq = nil`).
  - `rc787PublishState` ([`rc787_dirty_fence_test.go:193-204`](file:///home/jo/rf/ragflow_go-rc787/internal/ingestion/task/rc787_dirty_fence_test.go#L193-L204)) captures `backlog`, `last_queue_position`, `state`, and `claim_attempts`. Although `row.TenantID` is not in the snapshot string, `publishEntry` cannot commit a `TenantID` write without also inserting a backlog row (`0 -> 1`) and incrementing `last_queue_position` (`0 -> 1`) in the same transaction. Thus any non-refusing fence that publishes changes `rc787PublishState`. (Query binding uses `Where("dataset_id = ?", datasetID).Take(&row)`, avoiding the GORM string-ID trap.)
- **Snapshot timing & happens-before (`INFERRED`):**
  - `before = rc787PublishState(t, db, req.DatasetID)` runs at [`rc787_dirty_fence_test.go:148`](file:///home/jo/rf/ragflow_go-rc787/internal/ingestion/task/rc787_dirty_fence_test.go#L148) — strictly after `dirtyWikiReconcileSetup`, `rc787MigrateQueues`, the dirty-row update (`:133-137`), `Provision` (`:156`, no DB writes), `claimWikiDirty` (`wiki_dirty.go:340-373`, writes only `WikiDocumentDirty`), and `BeginDeleteLease` (`:144`, which creates the `KnowledgeCompileDataset` row), and immediately before `replaceDirtyWikiProducts` (`:149`).
  - On refusal, `processWikiDirty` (`wiki_dirty.go:405-413`) updates only `WikiDocumentDirty` and the live 30 min delete lease prevents a second claim; `before` is written before `compiled <- err` (`:150`), which happens-before `<-compiled` (`:160`) and the comparison at `:185`, so there is no data race on `before`.

### 4. F5 / F6 — Comment accuracy in `wiki_dirty.go`
- **F5 (`wiki_dirty.go:218-223`):** Accurate. Under InnoDB REPEATABLE READ, primary-key equality locking reads take record locks on existing keys and gap locks on missing keys (`EXTERNAL`: MySQL InnoDB Locking — Record Locks / Gap Locks), matching the bounded-wait analysis when a row is deleted between `dirtyDocumentIDs` and `lockDirtyRows`.
- **F6 (`wiki_dirty.go:267-274`):** Accurate. `claimWikiDirty` (`wiki_dirty.go:347-355`) evaluates `NOT EXISTS` on `knowledge_compile_docs` with a plain snapshot read, so a claim whose snapshot predates the delete lease can still transition a pending dirty row to `running` after `RevokeWikiDirtyClaims`, causing `LockWikiDirtyForDeleteTx` to return a retryable `ErrDatasetLeaseLost` under a live lease.

### 5. Regressions
None found across all 5 files in `22f86d6575..12b7d425a4`.

---

## New Findings

None.

---

## Overall Verdict

**SHIP**

