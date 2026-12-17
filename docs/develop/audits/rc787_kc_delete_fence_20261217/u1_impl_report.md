# RC-787 U1 implementation report

Commit: `22f86d6575` on `rc787/u1` (worktree `/home/jo/rf/ragflow_go-rc787`, base `6bcf7caf16`). 26 files, 1962 insertions, 51 deletions.
Step 10: `git status --short` shows no tracked changes (only the untracked `.codegraph/`). No STOP record.

## Gate steps (verbatim; `bash $G ...`, CHECK_NAMES default 1)

Step 5:
```
ok   step=scope+gofmt 26 files
existing test files changed (17; each needs a reason in the report): (list below)
```
Step 6:
```
ok   step=unit-ku whole package ok, cells PASS: L1 L2 L3 L4 L5 C1 C2 K2 K3 K4 K5 K6 D10b W1 G1 G2, cited PASS: 8 (log /home/jo/rf/ragflow-go-lab/build-wp17/rc787u1-evidence/unit_ku.log)
ok   step=unit-tu whole package ok, cells PASS: W2 W4 W9, cited PASS: 3 (log /home/jo/rf/ragflow-go-lab/build-wp17/rc787u1-evidence/unit_tu.log)
ok   step=unit-iu whole package ok, cells PASS: none, cited PASS: 0 (log .../unit_iu.log)
ok   step=unit-ar whole package ok, cells PASS: none, cited PASS: 0 (log .../unit_ar.log)
ok   step=unit-su whole package ok, cells PASS: none, cited PASS: 0 (log .../unit_su.log)
ok   step=unit-du whole package ok, cells PASS: none, cited PASS: 0 (log .../unit_du.log)
ok   step=unit-dsu whole package ok, cells PASS: none, cited PASS: 0 (log .../unit_dsu.log)
ok   step=unit-au whole package ok, cells PASS: none, cited PASS: 0 (log .../unit_au.log)
ok   step=unit-hu whole package ok, cells PASS: none, cited PASS: 0 (log .../unit_hu.log)
ok   step=unit-dau whole package ok, cells PASS: none, cited PASS: 0 (log .../unit_dau.log)
```
Step 7:
```
ok   step=it-ki whole package ok (tag integration, mysql runner + qdrant-go), cells PASS: L4m K1 W6 W7 G3 G5 G6, 0 SKIP (log .../it_ki.log)
ok   step=it-ti whole package ok (tag integration, mysql runner + qdrant-go), cells PASS: none, 2 SKIP (log .../it_ti.log)
ok   step=it-si whole package ok (tag integration, mysql runner + qdrant-go), cells PASS: none, 9 SKIP (log .../it_si.log)
ok   step=it-di whole package ok (tag integration, mysql runner + qdrant-go), cells PASS: none, 3 SKIP (log .../it_di.log)
```
The SKIPs are pre-existing and unrelated (OpenGauss, AnySearch, fork validator runtime, PDF fixture, vision capture).
Step 9: `ok   step=mutants 27/27 killed by every listed cell` (control: `ok step=mutants-control ku/ki/tu`).

Evidence dir: `/home/jo/rf/ragflow-go-lab/build-wp17/rc787u1-evidence/` (patches in `mutants/`).

## Mutants (`rc787u1-evidence/mutants.tsv`): 27 KILLED, 0 SURVIVED, 0 PARTIAL

```
ki-u1-phase1-locks-kb	KILLED (failing: G5 )
ki-u1-publish-kb-plain-read	KILLED (failing: G3 )
ki-u1-publish-no-retry	KILLED (failing: G6 )
ki-u1-revoke-1213-not-busy	KILLED (failing: W6 )
ki-u1-revoke-plain-read	KILLED (failing: W7 )
ki-u1-touch-rowsaffected	KILLED (failing: K1 )
ki-u1-withwritelock-keeps-row	KILLED (failing: L4m )
ku-u1-busy-not-alias	KILLED (failing: L3 )
ku-u1-cancel-on-first-error	KILLED (failing: D10b )
ku-u1-check-ignores-expiry	KILLED (failing: C1 )
ku-u1-claim-skips-restore-only	KILLED (failing: W1 )
ku-u1-delete-takes-live-lease	KILLED (failing: L5 )
ku-u1-dirty-check-ignores-running	KILLED (failing: C2 )
ku-u1-ensure-no-kb-check	KILLED (failing: G2 )
ku-u1-finish-no-stop	KILLED (failing: K5 )
ku-u1-keeper-ignores-lost	KILLED (failing: K3 )
ku-u1-no-expiry-timer	KILLED (failing: K4 )
ku-u1-publish-no-kb-check	KILLED (failing: G1 )
ku-u1-release-on-parent-ctx	KILLED (failing: K6 )
ku-u1-restore-refuses-restore	KILLED (failing: L2 )
ku-u1-restore-takes-delete	KILLED (failing: L1 )
ku-u1-touch-rearms-lapsed	KILLED (failing: K2 )
ku-u1-withwritelock-keeps-row	KILLED (failing: L4 )
tu-u1-fence-no-lease-check	KILLED (failing: W9 )
tu-u1-fence-refusal-is-nil	KILLED (failing: W9 )
tu-u1-publish-no-kb-check	KILLED (failing: W4 )
tu-u1-revoke-noop	KILLED (failing: W2 )
```
Deviation from the clause: `ku-u1-ensure-no-kb-check` forces `exists = true` after the kb read (the read still runs, its result is ignored) instead of removing the read. `tu-u1-fence-no-lease-check` likewise keeps the kc read and ignores it (`false && LiveOperationLease(...)`). Both realize "the check has no effect".

## Impact checked (step 1)

`codegraph impact` on the five symbols, run first in the worktree (output cut at 60 lines per symbol; callers re-run untruncated afterwards for `EnsureScheduled`, `PublishDeleted`, `PublishCompleted`):
- `BeginRestoreLease` (restore_lease.go:91): tests only (rc649_order_test O12 / FoldLogs, restore_lease_test x3, rc649_terminal_test T3 / T20). No production caller in this tree. Matches §A.
- `claimWikiDirty` (wiki_dirty.go:210): `runWikiDirtyWorker` (:181) <- `Provision` (service.go:158); tests rc649_dirty_bump (R8g x2), restore_lease_test. Matches §A.
- `mysqlScheduler.publishEntry` (scheduler.go:360): `Publish` (scheduler.go:343 and the interface), `Consumer.Publish` (consumer.go:102); ~25 test symbols in knowledge_compile (order, notify, terminal, scheduler_sql, u7a, p0, r714, rc653). The `FakeScheduler.publishEntry` (:1072) is a separate definition.
- `mysqlScheduler.EnsureScheduled` -> `txEnqueuer.EnsureScheduled` (event.go:176) -> package `EnsureScheduled` (event.go:216). Production caller: `ingestion_service.go` `runTask` (via codegraph). Test/fixture reach: rc649_u7a_enqueue_test, service rc649_u7b_completion(_mysql), service/document rc649_u7c_toggle(_mysql), rc649_u7d_delete_mysql, rc649_u7e2_user_delete_race_mysql.
- `replaceDirtyWikiProducts` (knowledge_compiler_wiring.go:448): `compileDirtyWikiDocument` (:209, registered by `init` :92), fork `writeForkDirtyWindow` (wiki_dirty_fork.go:230, via `compileDirtyForkWikiDocument` :171); task tests (reconcile x15, rc649_dirty_owner x3, x6 `run`, r713 qdrant, x6 qdrant, wiki_products_vectorless).
- `PublishDeleted`: production `publishDocumentCleanup` (document_parse.go:619 in the index; the brief says :616, a line drift). `PublishCompleted`: production `replaceDirtyWikiProducts` (:484, as the brief says). Only that production call showed for `PublishCompleted`.
- Differences from §A: none in production reach. Extra fixtures reached beyond the brief's list: `wiki_products_vectorless_test.go` and `rc650_x6_qdrant_integration_test.go` (task package, the dirty-write path), `rc649_p0_integration` (listed by the brief) was changed.
- UNVERIFIED: no Serena `find_referencing_symbols` pass was possible (the Serena tools are not available to this agent); callback and method-value sites (`SetWikiDirtyCompiler`, `completionEnqueueHook`, `SetScheduler`) were not checked beyond CodeGraph and grep.

## Existing test files changed (17), one reason each

- `knowledge_compile/rc649_fence_mysql_integration_test.go`: seeds the kb rows of kb-k4m, kb-k5a and the `claimWaitsForCommit` dataset (creation guard).
- `knowledge_compile/rc649_order_mysql_integration_test.go`: `openOrderMySQL` seeds `orderKB`; O10 seeds kb-a and kb-b.
- `knowledge_compile/rc649_p0_integration_test.go`: the scheduling DB of `rc649Setup` seeds the dataset's kb row.
- `knowledge_compile/rc649_terminal_mysql_integration_test.go`: T10 seeds kb-b.
- `knowledge_compile/rc649_terminal_test.go`: T10 (sqlite) seeds kb-b.
- `knowledge_compile/rc649_u7a_enqueue_mysql_integration_test.go`: P7c seeds `u7aKB`; P7d seeds its four datasets.
- `knowledge_compile/rc649_u7a_enqueue_test.go`: A4 seeds the fresh dataset; A8 seeds `u7aKB`.
- `knowledge_compile/rc650_r714_qdrant_integration_test.go`: seeds the dataset's kb row in the scheduler DB.
- `knowledge_compile/rc653_u5_qdrant_integration_test.go`: same.
- `knowledge_compile/restore_lease_test.go`: `openLeaseTestDB` migrates the kb table and seeds `orderKB` (plan §3 N7).
- `knowledge_compile/scheduler_integration_test.go`: seeds kb "kb".
- `knowledge_compile/scheduler_sql_test.go`: `newSQLTestScheduler` migrates and seeds "kb" (N7); one test seeds "other-kb".
- `task/knowledge_compiler_wiki_reconcile_test.go`: `dirtyWikiReconcileSetup` migrates the kc table (R3-7).
- `task/rc650_x6_test.go`: `x6Setup` migrates the kc table (R3-7).
- `task/rc650_x6_qdrant_integration_test.go`: its SQLite fixture migrates the kc table (the fence's kc read; beyond R3-7's two named fixtures).
- `task/wiki_products_vectorless_test.go`: same, beyond R3-7's two named fixtures.
- `service/document/rc649_notify_test.go`: the scheduling DB gets the kb table and the kb-1 row (N1b publishes through the real scheduler).

No assertion was weakened. Files with no change that the brief listed (`ingestion/service`, `service`, `service/dataset`, `admin`, `handler`, `dao`, document toggle/delete) passed unchanged. Where they publish through the real scheduler, `rc649_u7b_completion_test.go` asserts the kc row exists (so its kb row exists); for the rest, whether a publish became a silent no-op is UNVERIFIED (they pass).

## FakeScheduler choice

Unchanged (it has no kb table; no test needed the mirror).

## Fork caller trace: `writeForkDirtyWindow` under a fence refusal (by reading, not pinned)

`writeForkDirtyWindow` (wiki_dirty_fork.go:249/263/268) returns `replaceDirtyWikiProducts`' error unchanged; `compileDirtyForkWikiDocument` (:215-217 / :190) returns it; `compileDirtyWikiDocument` (:209) returns it; it is the compiler installed by `init` (knowledge_compiler_wiring.go:92), so `processWikiDirty` (wiki_dirty.go) takes its error path: the row goes back to `pending` (owner cleared, `error_msg` set), not deleted. `holdDirtyRunLease`'s release/cancel defers run on the way out.

## Deviations and additions beyond the frozen §B (listed, not hidden)

- `LiveOperationLease(owner, expiresAt, now)` is exported (the fence in package `task` needs it); the predicate is a Go form plus an SQL form (`liveLeaseSQL`) over one prefix list `leaseOwnerPrefixes`.
- `Release` also cancels `leaseCtx` (cause `context.Canceled`, unless a cause is already set).
- Unexported seams, nil/real in production: `leaseNow` (restore_lease.go), `publishPhase2Hook` (scheduler.go), `wikiDirtyClaimHook` (wiki_dirty.go); keeper fields `touch`, `end`, `now`, `ttl`, `interval`, `backoff`.
- G6 forces the deadlock with a third (rival) transaction between the phase-2 steps of the first publisher to get there, not between the two publishers: the rival keeps the gap of the missing kc row, waits for the kb row the publisher holds shared, and the publisher's insert waits for the gap. The publisher is the deadlock victim (the rival is made heavier with 300 scratch inserts); the retry absorbs it. The mutant without `RetryLockConflicts` fails G6, so the deadlock did fire.
- W6 has two subtests: a forced 1213 (holder heavier, revoke is the victim) and a 1205 (`&innodb_lock_wait_timeout=1`). The 1213 subtest passed on the first run (the holder was not the victim).
- K1 freezes the lease clock on a whole second through `leaseNow`, so the touch writes the value the take wrote (premise asserted in the test).
- The busy error text of `BeginRestoreLease` changed from "restore" wording to the shared `ErrDatasetLeaseBusy`; the fold log message keeps the old text for the restore (`restore lease folded ...`) and reads `delete lease folded ...` for the delete.
- `RevokeWikiDirtyClaims` and `LockWikiDirtyForDeleteTx` share two helpers (`dirtyDocumentIDs`, `lockDirtyRows`); `dirtyBatch = 1000`.
- `lease_keeper.go` uses no `dao.DB`: the `arch_test.go` whitelist is unchanged (the `ar` key passes). `scheduler.go` imports `dao` for `RetryLockConflicts` only (no `dao.DB` use).
- Task fixtures: `x6Setup`-style fixtures needed the kc table for the fence's plain read; `gorm.ErrRecordNotFound` is treated as no lease (R3-7).

## Facts challenged

None contradicted by the code. Observations: `document_parse.go` `PublishDeleted` is at :619 in the index (brief: :616); the creators of the kc row run outside any open knowledgebase write: taken from the brief, not independently traced by this agent (the tests pass with the phase-2 `FOR SHARE`).

## UNVERIFIED / not run

- No `bash build.sh --go` build, binary `--api`/`--admin` help, or `ld.lld` check was run: gate `go` is scope and gofmt only; plan §4 lists them, brief §D does not.
- No Serena pass (tools unavailable).
- Silent no-op risk in unchanged fixtures (see above).
- Timing pins: K3 (real DB, 1 s tick, 10 s bound), K4 and D10b (1.2 s TTL seam, margins around 200 ms) could flake on a heavily loaded runner. They passed in every run here (final run plus the control and mutant runs).
- W9's worker-path subtest: `Provision` installs a real scheduler, so its `publisher.calls != 0` check is vacuous there; the first subtest covers no-publish.
- The residuals R13 (late completion fails with `COMPLETE-ENQUEUE-FAILED`) is the lead's; `ingestion_service.go` untouched.

## Failures

None (no STOP). Three intermediate fixture failures were fixed in place (missing kb/kc tables in existing fixtures, a log message text); none needed more than one fix-verify cycle.

## Fix round 1

New commit: `12b7d425a4` (on `22f86d6575`, branch `rc787/u1`, worktree `/home/jo/rf/ragflow_go-rc787`). Round-0 evidence kept in `/home/jo/rf/ragflow-go-lab/build-wp17/rc787u1-evidence-r0`.

Impact (codegraph, in the worktree): `armTimer` callers `renew`, `run`, `Add` (+K2-K6, D10b, K1 tests); `lost` callers `renew`, `run`, `armTimer`, `Add`; `halt` callers `Finish`, `Release`. No other package reaches them.

Changes: F1 `expire(datasetID)` method (takes `k.mu`, returns if `stopped`, else `lost`), used by `armTimer`; new K7 `TestRC787K7_ExpiryAfterHaltDoesNotCancelTheLeaseContext` (control: `expire` before halt cancels with ErrDatasetLeaseLost; after `Finish`, `expire` leaves `context.Cause(leaseCtx)` nil). F2 G6 rival `Exec` and `Commit` errors captured through a channel, `t.Error` after `rivalDone`. F3 W9 worker subtest: new `rc787PublishState` (backlog count, scheduling row last_queue_position/state/claim_attempts) snapshotted inside the compiler right after `BeginDeleteLease`, compared after the refusal; vacuous `publisher.calls` dropped from that subtest only (the first subtest keeps it). F5/F6 comments reworded in `wiki_dirty.go`.

F1 deadlock check: `leaseCtx` has no `context.AfterFunc` or callback that takes `k.mu` (only `tickCtx.Done()` selects in `run`/`renew`, which do not take `k.mu` on cancel); `lost`/`cancel` takes no `k.mu`. Cancelling under `k.mu` cannot deadlock.

Gate lines:
- `ok   step=scope+gofmt 26 files` (also lists the 17 existing test files changed vs base, unchanged set from round 0)
- `ok   step=unit-ku whole package ok, cells PASS: L1 L2 L3 L4 L5 C1 C2 K2 K3 K4 K5 K6 K7 D10b W1 G1 G2, cited PASS: 8`
- `ok   step=unit-tu whole package ok, cells PASS: W2 W4 W9, cited PASS: 3`
- `ok   step=it-ki whole package ok (tag integration, mysql runner + qdrant-go), cells PASS: L4m K1 W6 W7 G3 G5 G6, 0 SKIP`
- `ok   step=it-ti whole package ok (tag integration, mysql runner + qdrant-go), cells PASS: none, 2 SKIP` (2 SKIP also in round 0 log)
- `ok   step=mutants 28/28 killed by every listed cell`

One failed cycle (cycle 1, test-file compile error `declared and not used: publisher` at `rc787_dirty_fence_test.go:129`, STOP on unit-tu and it-ti); fixed by `eng, _, request`, rerun green. Not a third cycle.

Mutants: all 28 KILLED; table in `rc787u1-evidence/mutants.tsv`. New: `ku-u1-expiry-ignores-stopped` -> K7 KILLED. Regenerated: `ku-u1-no-expiry-timer.patch` (no longer applied at the moved line; same semantics: the timer is not created, `_, _ = wait, datasetID`). All other patches passed `git apply --check`.

F3 subtest under `tu-u1-fence-no-lease-check` (mutant_tu-u1-fence-no-lease-check.log:30-32):
`--- FAIL: TestRC787W9_FenceRefusesUnderALiveDeleteLease/through_the_worker's_error_path (1.01s)` (and `/the_fence`).

UNVERIFIED: F2 (G6 error capture) has no dedicated mutant; it is only observed green (G6 PASS in it-ki). `git status --short` shows no tracked change (only untracked `.codegraph/`, `.serena/`).

## RC-805 (stage u1)

**New SHA:** `fdc92b990e` on `rc787/u1` (parent `12b7d425a4`; unit base stays `6bcf7caf16`). Files: `restore_lease.go`, `restore_lease_test.go`, `rc787_lease_test.go`, `rc787_lease_mysql_integration_test.go`. `crud.go` and `user_delete.go` untouched. Evidence of fix round 1 kept in `rc787u1-evidence-pre-rc805`.

### Change
`ErrDatasetGone`; `beginLeasePhase2Hook` (nil in production); `beginDatasetLease` phase 1 (kc `FOR UPDATE`; found row goes through the shared helper `takeLockedLease` = check, fold, save; a miss commits with nothing written), then the hook, then phase 2 (new transaction: `knowledgebaseExistsShared`, gone -> `ErrDatasetGone`; `Create` `OnConflict DoNothing`; read-back `FOR UPDATE`; `takeLockedLease`). `ErrDatasetGone` is returned unwrapped next to the busy path. Doc comments of the three functions updated; the "row it just created" sentence removed.

### Impact (codegraph, inside the worktree)
- `beginDatasetLease`: 22 symbols: `BeginRestoreLease`, `BeginDeleteLease` and 20 test functions. No non-test caller on this branch.
- `BeginDeleteLease`: 10 (tests only: L1/L3/L5/C1/K6/W1, K1, W7, task W9).
- `BeginRestoreLease`: 13 (tests only: L1-L3/L5/W1, O12, FoldLogs, T3, T20, the three `restore_lease_test.go` tests).

### Section 5 list (step 3, measured)
Gate `go` ok; `unit tu` ok; `it ti` ok (task W9 needed no seed). Failures:
| Test | Message | Seed that fixed it |
|---|---|---|
| `TestRestoreLeaseOccupiesTheDatasetAndReleasesIt` (restore_lease_test.go:90) | `the dataset has no knowledgebase row` | `openLeaseTestDB` seeds `"ds-1"` besides `orderKB` |
| `TestExpiredRestoreLeaseLetsTheSchedulerClaimAgain` (:192) | same | same |
| `TestClaimWikiDirtySkipsADatasetUnderRestoreLease` (:235) | same | same |
| `TestRC787K1_TakeThenFinishInOneSecondIsNotLost` (mysql it :90) | `Error 1146: Table '...knowledgebase' doesn't exist` | `seedKnowledgebases(t, db, "kb-k1")` (migrates the table) |
| `TestRC787W7_RevokeWaitsForTheClaimAndResetsTheRow` (:216) | same | `seedKnowledgebases(t, db, dataset)` |
No assertion changed. `rc787OpenMySQL` is unchanged: seeding in the two tests migrates the table. RC-649 O12/T3/T20/fold and L1-L5 passed unseeded (their `orderKB` is seeded).

### Gate lines (final run, step 6, after the fixes)
```
ok   step=scope+gofmt 26 files
ok   step=unit-ku whole package ok, cells PASS: L1 L2 L3 L4 L5 L6 C1 C2 K2 K3 K4 K5 K6 K7 D10b W1 G1 G2, cited PASS: 8
ok   step=unit-tu whole package ok, cells PASS: W2 W4 W9, cited PASS: 3
ok   step=unit-iu / ar / su / du / dsu / au / hu / dau whole package ok, cells PASS: none, cited PASS: 0 (each)
ok   step=it-ki whole package ok (tag integration, mysql runner + qdrant-go), cells PASS: L4m L6m L7m K1 W6 W7 G3 G5 G6, 0 SKIP
ok   step=it-ti whole package ok (tag integration, mysql runner + qdrant-go), cells PASS: none, 2 SKIP
ok   step=mutants-control ku: C1 C2 D10b G1 G2 K2 K3 K4 K5 K6 K7 L1 L2 L3 L4 L5 L6 W1
ok   step=mutants-control ki: G3 G5 G6 K1 L4m L6m L7m W6 W7
ok   step=mutants-control tu: W2 W4 W9
ok   step=mutants 32/32 killed by every listed cell
```
(Log paths trimmed; they are under `.../rc787u1-evidence/`.) Earlier in the session: step-3 `unit ku` STOP (3 failures above), `it ki` STOP (K1, W7 + missing L6m/L7m); a first step-6 `go` STOP for gofmt and a first `it ki` STOP with a compile error, both caused by my own stray edit (a mis-replaced line in K1, fixed before the commit). The gate's "existing test files changed (17)" note is the U1 diff against its base, not this stage.

### Mutants
All 28 earlier patches `git apply --check` clean against the new HEAD; none regenerated. Four new:
| Patch | Cell | Verdict |
|---|---|---|
| `ku-u1-take-creates-without-kb` (phase 2: `exists = true` after the check) | L6 | KILLED (failing: L6) |
| `ki-u1-take-creates-without-kb` (same diff) | L6m | KILLED (failing: L6m) |
| `ki-u1-phase2-no-takeover-check` (`row.ClaimExpiresAt = nil` after phase 2's read-back, so `takeLockedLease`'s live check passes; phase 1's check stays) | L7m | KILLED (failing: L7m) |
| `ki-u1-take-kb-read-not-locking` (inline plain `Pluck`, no `FOR SHARE`) | L6m | KILLED (failing: L6m) |

The not-locking mutant died on L6m, so no statement-log escalation.

### UNVERIFIED
- The no-takeover mutant nils the expiry instead of deleting the call, because the check lives in the shared helper; same effect (check skipped for phase 2 only).
- Deadlock between two first takes (design G6 shape for takes) is not pinned; design adds no pin for it.
- `git status --short` after the mutants run: no tracked change (only untracked `.codegraph/`, `.serena/`).

### Failures
None open.
