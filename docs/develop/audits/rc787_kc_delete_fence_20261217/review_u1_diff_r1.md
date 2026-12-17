# RC-787 U1 diff review, round 1

Reviewer: codex gpt-6.2-sol (profile: default), Codex app 0.178.0, read-only sandbox, exit 0. Every finding below was re-checked against the code by the Claude reviewer agent. Items marked [agent] are the agent's own additions.
Scope: `git -C /home/jo/rf/ragflow_go-rc787 diff 6bcf7caf16..22f86d6575` (26 files, +1962/-51). No build or test was run. The gate evidence was read from `/home/jo/rf/ragflow-go-lab/build-wp17/rc787u1-evidence/`.

## Impact checked

Codex ran `codegraph impact|callers|callees` in the worktree, which has its own index and initialized fine. The agent re-ran `codegraph callers` for `Publish`, `EnsureScheduled`, `PublishDeleted`, `publishDocumentCleanup`, `deleteCompiledProducts` and `WithDatasetLock`.
- `beginDatasetLease` / `BeginDeleteLease` / `BeginRestoreLease`: U2 and U3 will call them. Restore keeps its EE caller; the tests call both.
- `touchDatasetLease`: called by keeper `renew` and `Finish`. `TouchRestoreLease` is unchanged (EE).
- `EndRestoreLease`: called by keeper `Release` and by EE.
- `CheckDatasetLeaseTx`, `LockWikiDirtyForDeleteTx`, `RevokeWikiDirtyClaims`, `DeleteLeaseKeeper`: only tests call them today. U2 and U3 call them per their briefs.
- `publishEntry` is reached through `Publisher::Publish`:
  - `PublishDeleted` ← `publishDocumentCleanup` (document_parse.go:619, on a detached 15 s context, no open transaction) ← `deleteCompiledProducts` ← `clearParseResults` and `Reset`;
  - `PublishDeleted` ← `CleanupUserExternal` (user_delete.go:326, no transaction);
  - `PublishCompleted` ← `replaceDirtyWikiProducts`, after its own transaction commits;
  - `rewriteScheduler::Publish` ← `RebuildDataset` (consumer.go:546).
- SQL `EnsureScheduled` ← `runTask` (ingestion_service.go:1122). It runs before the completion transaction (comment U7a F1).
- No caller of the new knowledgebase `FOR SHARE` read runs inside an open transaction that already wrote that knowledgebase row, so the second connection cannot deadlock on itself. VERIFIED by reading each call site.
- `claimWikiDirty` ← `runWikiDirtyWorker` ← `Provision`. `LiveOperationLease` ← `replaceDirtyWikiProducts`. `liveLeaseSQL` ← `claimWikiDirty`. Both use one prefix list.
- Creators of the kc row outside tests:
  - `beginDatasetLease` (residual R12);
  - `publishEntry` phase 2 and `EnsureScheduled` (both now guarded);
  - `WithDatasetLock` `FirstOrCreate` (scheduler.go:574). It is writer-enumeration row 25, rolled back by the refused fn (pin L4/L4m). Its `WithDatasetRewriteLock` and `RebuildDataset` callers fall under plan residual line 380.
- Serena `find_referencing_symbols` was not run here. The lead is closing it on `publishEntry`, `EnsureScheduled` and `claimWikiDirty`.
- Side effect: an untracked `.serena/` directory appeared in `/home/jo/rf/ragflow_go-rc787` during the Codex run. Before the run only `.codegraph/` was untracked. No tracked file changed. Leave it out of staging.

## Findings

### F1. UNIT: U1 keeper timer and `Finish` race
- VERDICT: FIX
- REASON: `halt` sets `stopped`, joins the goroutine, and only then calls `Stop()` on the `AfterFunc` timers. A timer callback that has already started is not stopped. It can call `k.lost` (`cancel(ErrDatasetLeaseLost)`) after `Finish` has read `context.Cause(k.leaseCtx)` and returned nil. U2 then runs its folder-id read on `leaseCtx`, which is now cancelled. The outcome fails safe (a refusal), but the frozen contract "Finish decides" no longer holds. It needs the timer deadline to land inside `Finish`, which means about 20 minutes without a confirmed touch.
- EVIDENCE: lease_keeper.go:110 (the callback calls `k.lost` with no `stopped` check), :206-221 (`halt`), :230 (cause read once, before the touches). Go docs: `Timer.Stop` does not wait for an `AfterFunc` callback that has started.
- SCOPE: lease_keeper.go only. Make the callback take `k.mu`, return if `k.stopped`, and cancel while it holds `mu`. `halt` already sets `stopped` under `mu`, so either the cancel happens before `Finish` reads the cause, or the callback does nothing. Add one keeper unit cell.
- Status: VERIFIED.

### F2. UNIT: U1 G6 integration test
- VERDICT: FIX (test only)
- REASON: the rival goroutine ignores the errors of its `UPDATE` and its `Commit`. A run where InnoDB picks the rival as the deadlock victim passes without any publisher retrying. So a green G6 does not by itself show that the retry absorbed a deadlock. The mutant run does show the deadlock reaches the publishers (both publishers returned 1213, 0 rows).
- EVIDENCE: rc787_lease_mysql_integration_test.go:362-363. `mutant_ki-u1-publish-no-retry.log` shows two `Publish = ... Error 1213` lines.
- SCOPE: G6 only. Capture the rival's `UPDATE`/`Commit` errors and assert they are nil, so the publisher was the victim.
- Status: VERIFIED.

### F3. UNIT: U1 W9 worker-path subtest
- VERDICT: FIX (test only)
- REASON: `Provision` installs the real SQL scheduler (service.go:158-159), replacing the fixture publisher. So `publisher.calls != 0` at the end of the worker subtest can never fail. The implementer disclosed this. The first subtest covers no-publish on the direct path, but the worker path's "no publish" claim is untested.
- EVIDENCE: rc787_dirty_fence_test.go:151 (`Provision`), :174 (the vacuous check).
- SCOPE: W9 worker subtest. Assert that the real backlog or kc row count for the dataset is 0, in place of `publisher.calls`, or in addition to it.
- Status: VERIFIED.

### F4. UNIT: U1 lease take and keeper registration timing
- VERDICT: NIT
- REASON: `beginDatasetLease` samples `now` before its transaction and waits for `FOR UPDATE`. So:
  - a conflicting lease that lapses during the wait is still judged live, and the caller gets a retryable busy;
  - the stored expiry is `now_before_wait + TTL`.
  `Add` then confirms `k.now()+ttl`, which is later than the stored expiry by the take's lock wait plus the registration delay. The first timer therefore fires that much late. The gap is bounded by `innodb_lock_wait_timeout` (about 50 s), against a `TTL/6` margin of 5 minutes, so the lease cannot lapse uncancelled.
- EVIDENCE: restore_lease.go:176-177, :203; lease_keeper.go:124.
- SCOPE: optional. Sample `leaseNow()` after the `FOR UPDATE` read. No frozen API change is needed.
- Status: VERIFIED. Downgraded from Codex's FIX: the margin covers the gap.

### F5. UNIT: U1 dirty-row lock helper comment
- VERDICT: NIT
- REASON: `lockDirtyRows` locks by primary key after a plain id read. A dirty row the worker deletes between the two reads becomes a primary-key equality lookup on a missing key under REPEATABLE READ, and that takes a gap lock. The comment "record locks on existing keys, no gap lock" is therefore not always true. The result is a bounded wait for another document's dirty insert into that gap until the delete commits. No cycle was found: the dirty inserter takes no kc lock.
- EVIDENCE: wiki_dirty.go:187-212 (helpers), :219 (revoke comment).
- SCOPE: comment wording in wiki_dirty.go, plus the plan or brief sentence if U2/U3 cite "no gap lock".
- Status: VERIFIED as a lock footprint. Downgraded from Codex's FIX: the plan already accepts bounded next-key waits of this kind (§2.2 step 4).

### F6. UNIT: U1 `LockWikiDirtyForDeleteTx` contract comment [agent]
- VERDICT: NIT
- REASON: the doc comment says "after the revoke only a claim taken after a lapse can be [running with a live claim]". Plan §2.1 (the W9 window) says otherwise. A `claimWikiDirty` statement whose `NOT EXISTS` snapshot predates the lease commit can still claim a pending row after the revoke. That row is `running` with a live claim under a live delete lease until the fence returns it to `pending`. If the delete reaches its row transaction inside that window, the check refuses with `ErrDatasetLeaseLost` (→ `CodeConflict`). The outcome is safe: rows are kept, and a retry's revoke resets the row. But it is a spurious 409 that is not a lapse, and the comment misleads U2/U3.
- EVIDENCE: wiki_dirty.go:270 (comment) and :296 (refusal); plan.md:151-153; knowledge_compiler_wiring.go:475-488.
- SCOPE: comment only. Optionally a sentence in brief_u2/brief_u3 that DC/D10cR can also fire in the W9 window. No code change.
- Status: VERIFIED.

### Checked and clean (OK)
- Revoked worker does not drop the mark: the success-path delete keys on `claim_owner = owner` (wiki_dirty.go:396), and the revoke clears the owner. `holdDirtyRunLease` is a fork run lease on another table and cannot re-arm the dirty row. OK.
- Deviation 4 against the fork guard: `Guard.Release` → `holdSplit` release runs on `context.WithoutCancel(holdCtx)` (vg_lease.go:158, 182-187). A `leaseCtx` cancelled first by `keeper.Release` cannot stop the fork run leases from being released. OK.
- `publishEntry`:
  - phase 1 commits nothing on a miss;
  - `appended` is reset on every attempt;
  - the retry repeats only rolled-back work, and `notify` runs after a committed append;
  - lock order is kb S then kc X, the same as the delete route (kb X … kc X last).
  OK.
- Fence snapshot: the first consistent read of the `replaceDirtyWikiProducts` transaction is `First(&dirty)` (:459), after the no-op locking update (:454). The kc plain read at :481 therefore sees any lease committed before the dirty-row lock was granted. OK.
- `CheckDatasetLeaseTx` contract for U2/U3:
  - `FOR UPDATE` by primary key in the caller's transaction;
  - a missing row, an empty or different token, or a NULL or elapsed expiry → wrapped `ErrDatasetLeaseLost`;
  - query errors, including 1205/1213, are returned unwrapped, so U2 maps them through `dao.IsLockConflict` and U3 through `RetryLockConflicts`;
  - `token == ""` (no `dao.DB`) refuses, which fails closed. U2/U3 fixtures must set `dao.DB`.
- `LockWikiDirtyForDeleteTx` contract:
  - empty input → `nil, nil`;
  - plain id read, then a primary-key `FOR UPDATE` in sorted batches of 1000;
  - rows that vanished or moved to another dataset are omitted from the returned keys;
  - a live running claim → wrapped `ErrDatasetLeaseLost`;
  - lock errors are returned raw (only the revoke maps 1205/1213 to busy).
  OK. See F5 and F6 for the wording.
- Q4, the 17 changed existing tests: the diff is fixture-only (`seedKnowledgebases`, `AutoMigrate` of the kc or kb table, one kb row in rc649_notify_test). No assertion was removed or weakened.
- Unchanged real-scheduler fixtures were spot-checked:
  - rc649_u7c_toggle_test T3 (a negative "no rows" assertion) seeds kb-1 through `insertTestKB` (document_vision_status_test.go:80), so it is not vacuous;
  - Codex traced the rest and found none where a missing kb row hides a check.
- Q5, repo rules:
  - new and changed queries bind ids (`"dataset_id = ?"`, `"id = ?"`), with no string-id `Take`/`First`;
  - the `ErrRestoreLeaseBusy` alias is required by the EE contract (plan.md:126), so it is not a shim;
  - no dead production path and no compatibility wording.

## Implementer deviations

| # | Deviation | Decision | Reason |
|---|---|---|---|
| 1 | `LiveOperationLease` exported | Accept | It has a real caller across packages (the task fence), and it keeps the Go and SQL predicates on one prefix list. Record it in the §B API inventory. |
| 2 | Seams `leaseNow`, `publishPhase2Hook`, `wikiDirtyClaimHook` | Accept | The clock defaults to `time.Now`, and the hooks are nil in production. They let pins pause the real transactions, so no mocks are needed. |
| 3 | G6 forces the deadlock with a third transaction | Accept, with F2 | The mutant log shows publisher 1213s. Assert the rival's success so that a green run proves a retry. |
| 4 | `Release` also cancels `leaseCtx` | Accept | The first cause wins, so a Lost or parent cause is preserved. The fork-guard release runs on a detached context and is not affected. |
| 5 | Two extra task fixtures migrate the kc table | Accept | Both reach the real fence, whose new kc read needs the table. No assertion changed. |
| 6 | Two mutants ignore a read's result | Accept | They prove the decision is pinned. The lock strength of the kb read is pinned separately by `ki-u1-publish-kb-plain-read` (G3) through the shared `knowledgebaseExistsShared` helper, which `EnsureScheduled` also uses. No MySQL cell races `EnsureScheduled` itself against a kb X lock, so that relies on the shared helper. |

## Verdict

SHIP WITH FIXES. There are no blockers. Fix before U2/U3 build on it: F1 (keeper timer vs `Finish`, keeper-local) and the test-only F2 and F3. F4, F5 and F6 are NITs: wording, or an optional `leaseNow` move.
