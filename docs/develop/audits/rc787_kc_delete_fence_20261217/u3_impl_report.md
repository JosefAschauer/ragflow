# RC-787 U3 implementation report (FINAL: committed 1597ecc188; earlier STOP sections below are history, all resolved by brief §F, §F2, §F3)

Worktree `/home/jo/rf/ragflow_go-rc787u3`, branch `rc787/u3`, base `12b7d425a4`. **No commit was made** (step 8 not
reached). The implementation and pins are uncommitted in the worktree. Mutant patches were not written (step 9).

## STOP record

- UNIT: `bash $G unit su` (package `internal/service`, unit tier).
- VERDICT: STOP, a pre-existing test hangs under the new route (not a pin of this unit; not a flake).
- REASON: `TestDeleteUserTxDefersExternalCleanupUntilCommit` (`internal/service/user_delete_postcommit_test.go:53-60`)
  calls `DeleteTx(ctx, tx, user)` with an **outer transaction handle** `tx` from `db.Transaction`, which has already
  written (`INSERT INTO document ... doc-tx`). The SQLite fixture pool is `SetMaxOpenConns(1)`
  (`internal/ingestion/testutil/helpers.go:68`), so the outer transaction owns the only connection. The new
  `preStage` takes the delete lease through `knowledge_compile.BeginDeleteLease`, which resolves `dao.DB` itself
  (U1 API, frozen), and waits for a connection forever. The test never returns until the 10 min test timeout.
  `DeleteTx`'s own doc comment (`user_delete.go:167-170`, "An outer transaction handle is not supported: the
  pre-stage's fork purge and lease release would run before the outer commit") and `guardForkDocuments`' comment
  ("an outer transaction ... would block on a one-connection pool, recorded residual of U2 decision 2") already name
  this shape; the plan and brief did not list this test.
- EVIDENCE: `/home/jo/rf/ragflow-go-lab/build-wp17/rc787u3-evidence/unit_su.log`: line 6719 `panic: test timed out
  after 10m0s`, `running tests: TestDeleteUserTxDefersExternalCleanupUntilCommit (9m37s)`, stack at
  `user_delete.go:322` (`BeginDeleteLease`) called from `preStage` from `DeleteTx` from
  `user_delete_postcommit_test.go:60`. Gate line: `STOP step=unit-su: package=FAIL missing=none cited_skip=none
  fail=0 rc787skip=0 first_fail=`.
- Diagnostic (not a gate step): the same package through the runner with `-skip
  TestDeleteUserTxDefersExternalCleanupUntilCommit` ends `ok ragflow/internal/service 25.608s`: that one test is the
  only hang. The other two `DeleteTx` tests of `user_delete_postcommit_test.go` use `dao.DB` and pass.
- SCOPE of a fix (lead decides; all inside the ALLOW list except the last option):
  1. Move the outer-transaction test to the integration tier on MySQL (pool > 1, the lease uses a second
     connection), keeping its assertions. Needs the lead's OK: it removes a unit pin.
  2. Rewrite the test so it passes `dao.DB` and drops the outer-transaction assertion: weakens it (the
     "read phase uses the caller's handle" assertion).
  3. Make the lease API take the caller's handle: a U1 change (frozen API), out of this unit's scope.
  I did not pick one: the brief forbids weakening an assertion and changing `internal/ingestion/**`.

## Commands run and results

| Step | Command | Result |
|---|---|---|
| 1 | `codegraph impact` DeleteTx, preStage, preStageExternal, deleteDatabaseRows; `codegraph callers DeleteTx` | see "Impact checked" |
| 2-4 | implement §B, fixtures, pins | done (uncommitted) |
| narrow | runner `test -v -run TestRC787 ./internal/service/` | 22 su cells PASS |
| narrow | runner `mysql -v -run TestRC787 ./internal/service/` | 22 su cells + U5, U5b, G4u PASS (G4u below) |
| 5 | `bash $G go` | `ok   step=scope+gofmt 4 files` / `existing test files changed (0; each needs a reason in the report): none` |
| 6 | `bash $G unit` | `ok step=unit-ku ... cells PASS: L1 L2 L3 L4 L5 C1 C2 K2 K3 K4 K5 K6 D10b W1 G1 G2, cited PASS: 2`; `ok step=unit-tu ... W2 W4 W9`; `ok step=unit-iu`; `ok step=unit-ar`; `STOP step=unit-su: package=FAIL missing=none cited_skip=none fail=0 rc787skip=0 first_fail=` |
| 6 (rest) | `unit du dsu au hu dau`, step 7 `it ...`, steps 8-10 | NOT RUN (stop at first failure) |

The runner's trailing "native unit tests" block (`internal/deepdoc/native`) prints FAIL lines in the `mysql` mode
narrow run; the gate judges only the package block, as in the base dry run. Not investigated.

## Implementation (uncommitted; `internal/service/user_delete.go`)

- `preStage`: after `refuseBlockedTasks` and the memory refusal, `keeper, leaseCtx := newDeleteLeaseKeeper(ctx)`;
  `guardForkDocuments` and `preStageExternal` run on `leaseCtx`; then for each id of a sorted copy of
  `data.datasetIDs`: `BeginDeleteLease`, `keeper.Add`, store the token in `data.leaseTokens`,
  `RevokeWikiDirtyClaims`; then `userDeleteLeasedSeam`. Every failure goes through `fail`, which maps the error
  through `leaseStepError` (the cause helper), releases the fork guard and the keeper.
- `DeleteTx`: defers `data.leases.Release` (skipped after the commit), calls `data.leases.Finish(ctx)` after
  `preStage`, runs `userDeleteAttemptSeam(attempt)` at the top of each retry attempt.
- `deleteDatabaseRows`: `LockWikiDirtyForDeleteTx(tx, leasedIDs)` before the `document_id` dirty delete;
  `CheckDatasetLeaseTx` per leased id, sorted, before the kc deletes. Both run inside the retry closure. A call of
  `deleteDatabaseRows` with no leases (the existing direct-call tests) runs neither check.
- Package vars: `newDeleteLeaseKeeper`, `userDeleteLeasedSeam`, `userDeleteAttemptSeam`.

New files: `internal/service/rc787_user_fixture_test.go`, `rc787_user_delete_test.go` (22 su cells),
`rc787_user_delete_mysql_integration_test.go` (U5, U5b, G4u).

## Shape table (input rows x code paths)

| kc row when the delete starts / event | take | Finish | attempt checks | release | pins |
|---|---|---|---|---|---|
| no row / idle / completed | yes | - | - | - | U1, U2 |
| pending + backlog | yes (TryClaim, Claim refused) | - | - | U11a, U12 | U3 |
| live worker lease | takeover, inflight folded | - | - | - | U4 |
| expired worker lease, token set | takeover | - | - | - | U6 |
| failed | takeover, state kept | - | - | U11b | U7 |
| live restore / delete lease | busy | - | - | kb-1 released | U8, U9 |
| token changed before Finish | - | refuses, no attempt | - | yes | U10 |
| keeper cancel (cause lost) | - | - | - | yes | U10k, U10x |
| token changed after Finish | - | - | kc check | yes | U10a, UR |
| lapse after Finish (finished / failed / running dirty claim) | - | - | kc check (U10cF, U10cP), both (U10cR) | yes | U10cF/P/R |
| running live dirty row, leased dataset | - | - | dirty check | yes | W8 |
| running live dirty row, unleased dataset | - | - | not checked | - | W8b |
| second revoke fails | yes | - | - | both | U11c |
| non-lock error attempt 1 / 1213 then lost | - | - | - | yes | U12, UR |
| worker inside WithDatasetLock | take waits / busy | - | - | - | U5, U5b (si) |
| open commit item + lost lease | - | - | 1205 retries | - | G4u (si) |

## G4u (measured, narrow runner run, MySQL tier)

3 attempts, wall time 3.24 s with `innodb_lock_wait_timeout=1`; error `failed to delete user data: lock removed
commit items: Error 1205 (HY000): Lock wait timeout exceeded`. So the R10 wait is retried to the full 3 attempts
before it surfaces (correction 1 of the brief confirmed), and it ends before the kc check refuses.

## Impact checked

- `DeleteTx` (`UserDeletionService`): production caller `internal/admin/service.go:328` (`Service.DeleteUser`, passes
  `dao.DB`); handler `internal/admin/handler.go:346` maps ANY error to `common.CodeServerError` with `err.Error()`
  (no 409; the handler is outside the U3 allowlist: a busy or lost-lease refusal is a 500 with the wrapped message,
  U4 to register or fix). Test callers: `user_delete_test.go:165,236,341,366,395,426`,
  `user_delete_postcommit_test.go:60,127,154`, `internal/service/document/rc649_u7e2_user_delete_race_mysql_integration_test.go:198`.
- `preStage`: only `DeleteTx`. `preStageExternal`: only `preStage`. `deleteDatabaseRows`: `DeleteTx` and direct
  callers `rc649_u7e1_user_delete_test.go:u7e1Run`, `user_delete_refusal_test.go:deleteRowsInTx`, lock-order tests.
  These call it with no leases, so the new checks do not run there.
- Serena was not needed: the three new vars are package-level and referenced only by the pins.

## Challenged facts

1. The brief and plan assume every test reaching the route has `dao.DB` equal to its database and a pool that can
   serve a second connection. `TestDeleteUserTxDefersExternalCleanupUntilCommit` passes an outer transaction handle on
   a one-connection SQLite pool (see STOP).
2. Brief §C U11c says the fixture "drops `wiki_document_dirty`". I fail the second dirty-table query with a
   `gorm` `AddError` callback instead (dropping a table inside an open SQLite transaction is not safe); the effect is
   the same failed revoke.
3. Brief §C U10k mentions a "fork purge that returns `ctx.Err()`": `Guard.Purge` takes no context, so the pin uses a
   qdrant-typed test engine whose `DropChunkStore` returns `ctx.Err()`.

## UNVERIFIED

- Fork guard released in U11c: the fixture holds no fork run lease (SQLite, no fork targets), so it is not observable
  without a production hook. Not added.
- Mutants: none written or run. All 22 su pins and U5, U5b, G4u pass on the narrow runs only; no mutation proof yet.
- Gate steps after `unit su` (du dsu au hu dau, it ki ti si di dsi) not run, so the cited tests and the existing
  integration tests under the new route (`di`'s `u7e2Race` uses `pushServiceDB`; whether it sets `dao.DB` is unchecked)
  are unverified.
- Existing test files changed: none so far; the STOP test would be the first.


## Update after brief §F (lead decision d7406444ef)

- `internal/service/user_delete_postcommit_test.go`: `TestDeleteUserTxDefersExternalCleanupUntilCommit` rewritten on
  `dao.DB` as `TestDeleteUserTxLeavesExternalCleanupToTheCaller` (reason: brief §F; `DeleteTx` does not support an
  outer transaction handle). Kept: no storage object or bucket removed by `DeleteTx` alone, snapshot document IDs and
  non-empty location, rows gone after return. Dropped: outer-transaction visibility and rollback. The now unused
  `errForceUserDeleteRollback` var and `errors` import were removed. This is the only existing test file changed.
- Gate after the rewrite (steps 5-7, still no commit):
  - `ok   step=scope+gofmt 5 files`; `existing test files changed (1; ...): internal/service/user_delete_postcommit_test.go`
  - `ok step=unit-ku`, `unit-tu`, `unit-iu`, `unit-ar` as above; `ok   step=unit-su whole package ok, cells PASS: U1 U2 U3
    U4 U6 U7 U8 U9 U10 U10x U10k U10a U10cF U10cP U10cR W8 W8b U11a U11b U11c U12 UR, cited PASS: 0`;
    `ok step=unit-du`, `unit-dsu`, `unit-au`, `unit-hu`, `unit-dau`.
  - `ok   step=it-ki ... cells PASS: L4m K1 W6 W7 G3 G5 G6, 0 SKIP`; `ok   step=it-ti ... 2 SKIP`;
    `ok   step=it-si ... cells PASS: U5 U5b G4u, 9 SKIP` (the two cited tests PASS by name; the gate checks them).
  - `STOP step=it-di: package=FAIL missing=none cited_skip=none fail=1 rc787skip=0 first_fail=TestRC649U7e2P7bc_UserDeleteRacingACompletionOnMySQL; log /home/jo/rf/ragflow-go-lab/build-wp17/rc787u3-evidence/it_di.log`
  - `it dsi`, commit, mutants: NOT RUN.

### STOP 2

- UNIT: `it di`, `internal/service/document/rc649_u7e2_user_delete_race_mysql_integration_test.go`,
  `TestRC649U7e2P7bc_UserDeleteRacingACompletionOnMySQL`.
- VERDICT: STOP. An existing race pin moves its pause point under the new route. Its file is outside the U3 allowlist
  (`go` would stop with `scope`), so a fix is a design change.
- REASON: the pin pauses the user delete "at P-A" after the first statement the delete runs inside any transaction
  whose context carries `u7e2Marker` (`inMarkedTx`, test lines 142-146, 152). `DeleteTx` now takes the delete lease
  first, in its own transaction on the same marked context, so P-A fires inside `BeginDeleteLease`
  (log line: `delete paused at P-A after "SELECT * FROM knowledge_compile_docs WHERE dataset_id = ? LIMIT ? FOR UPDATE"`).
  The late RUNNING ingestion task is then inserted before the delete's pre-stage reads tasks, and the delete refuses
  with `user user-1@test.com has 1 ingestion task(s) that cannot be removed yet: task task-late ... RUNNING` (test
  line 356 "the user delete ended"), instead of racing the completion in its row transaction. The other
  `u7e2Race` pins (P7bd etc.) passed; fail=1.
- EVIDENCE: `it_di.log` lines 8662-8665.
- SCOPE (lead decides): a fixture fix in that file so P-A skips the lease transaction (for example: pause only on a
  statement of a ranked table, or on a transaction that is not the `knowledge_compile_docs` lease take), keeping
  every assertion; needs the file added to U3's ALLOW (it is not in U2's list either: U2's dataset route does not
  reach it). I made no change there.

### Brief §F note for U4

The admin handler (`internal/admin/handler.go:346`) maps every `DeleteUser` error, busy (`ErrDatasetLeaseBusy`) and
lost-lease (`ErrDatasetLeaseLost`) included, to `CodeServerError` (500) with the message. For U4: register or map to a
409. The handler is outside the U3 allowlist.

## Update after brief §F2 (STOP 3, `it di` again)

Applied the §F2 fixture change in `internal/service/document/rc649_u7e2_user_delete_race_mysql_integration_test.go`
(`pauseA` skips `tx.Statement.Table` with prefix `knowledge_compile_docs`). Gate: `ok step=scope+gofmt 6 files`; unit
all keys ok (same cells); `it-ki`, `it-ti`, `it-si` ok; then
`STOP step=it-di: package=FAIL missing=none cited_skip=none fail=1 rc787skip=0 first_fail=TestRC649U7e2P7bc_UserDeleteRacingACompletionOnMySQL`.

- Logged P-A statement for both P7bc and P7bd (it_di.log lines 8663, 8669):
  `delete paused at P-A after "SELECT `document_id` FROM `wiki_document_dirty` WHERE dataset_id IN (?) ORDER BY document_id"`.
  That is NOT the row transaction's first query: it is `RevokeWikiDirtyClaims`' plain read, in its own transaction
  on the marked context, run in `preStage` before the row transaction. So the §F2 condition ("if it is not, STOP")
  holds: STOP.
- P7bd still passes (its late document row is inserted at P-A and the pin's assertions hold at the earlier point);
  P7bc fails as before: `the user delete ended (failed to delete user data: ... task task-late ... status RUNNING ...)`
  (test line 359), because the late RUNNING task is inserted before the pre-stage reads tasks... (the revoke runs
  after `refuseBlockedTasks`, so the failure is later than before: the refusal now comes from the row transaction's
  own lock check, not a race with the completion).
- SCOPE (lead decides): extend the skip to `wiki_document_dirty` (the revoke's statements), or key P-A on the row
  transaction positively (the first statement on a table the row transaction deletes). My edit of §F2 is in the worktree,
  uncommitted. No commit, no `it dsi`, no mutants.

## FINAL (after brief §F3)

- Commit: `1597ecc1884e56ea3c01a74585487a5a0781b8a7` on `rc787/u3` (base `12b7d425a4`), message `feat(user): RC-787 U3 user
  delete under delete leases, commit-time checks`, trailer Co-Authored-By. `git status --short` shows no tracked changes.
- Files: `internal/service/user_delete.go`; new `rc787_user_fixture_test.go`, `rc787_user_delete_test.go`,
  `rc787_user_delete_mysql_integration_test.go`.
- Existing test files changed (2):
  - `internal/service/user_delete_postcommit_test.go`: outer-transaction test rewritten on `dao.DB`
    (`TestDeleteUserTxLeavesExternalCleanupToTheCaller`; reason brief §F, outer handle unsupported).
  - `internal/service/document/rc649_u7e2_user_delete_race_mysql_integration_test.go`: `pauseA` fires only on
    `tx.Statement.Table == "dialog"` in a marked transaction (brief §F3), with a comment that the lease and revoke
    transactions run before the row transaction on the same context. Fixture only; P-B and all assertions unchanged.
- P-A line (it_di.log 8654 for P7bd, 8660 for P7bc), equal to the base dry run's statement:
  `delete paused at P-A after "SELECT `id` FROM `dialog` WHERE tenant_id = ?"`. P7bc passes.
- Pin fix during the mutant step: `si-u3-no-lease-take` was PARTIAL (U5 survived: without the take, the delete waits on
  the same row lock at its kc delete). U5 now also asserts that `userDeleteLeasedSeam` has not run while the worker holds
  the row (the delete waits in its take). Steps 5-7 re-run green, commit amended (so the SHA above is the amended one).
  The first `su-u3-cause-dropped` patch did not compile (unused import); the patch now uses `false && errors.Is(...)`.
  The `su-u3-checks-outside-retry` patch moves both checks into one transaction before `RetryLockConflicts`.
- Final gate (all after the amend): `ok step=scope+gofmt 6 files`; unit ku tu iu ar su (22 cells) du dsu au hu dau ok;
  `it-ki` (L4m K1 W6 W7 G3 G5 G6), `it-ti`, `it-si` (U5 U5b G4u; cited TestRunCreationRacingUserDeleteDoesNotDeadlockOnMySQL
  and TestConcurrentUserDeletesRetryAGapDeadlockOnMySQL PASS by name), `it-di`, `it-dsi` all ok.
- Mutants: `ok   step=mutants 13/13 killed by every listed cell`. Table (`rc787u3-evidence/mutants.tsv`), with the
  failing assertion per KILLED row (logs `mutant_<id>.log`):

| mutant | verdict | failing assertion (first per cell) |
|---|---|---|
| si-u3-no-lease-take | KILLED (U5 U5b) | U5: `the takes finished while the worker still held the scheduling row: the delete waited somewhere else than in its take`; U5b: `DeleteTx = ... delete knowledge compile records: Error 1205 ... want an error wrapping ErrDatasetLeaseBusy` |
| su-u3-add-after-revoke | KILLED (U11c) | `kb-2 still holds a lease: owner "delete:knowledgecompile-..."` |
| su-u3-cause-dropped | KILLED (U10x) | `lost cause: got engine: context canceled, want ErrDatasetLeaseLost wrapped with the step` |
| su-u3-checks-outside-retry | KILLED (UR) | `DeleteTx = <nil>, want an error wrapping ErrDatasetLeaseLost` |
| su-u3-dirty-check-all-documents | KILLED (W8b) | `DeleteTx: ... check the wiki document records of the leased datasets: ... the wiki dirty row of document joined-doc in team-kb ...` |
| su-u3-external-on-raw-ctx | KILLED (U10k) | `external drops after the lease context was cancelled: [ragflow_team/kb-1]` |
| su-u3-no-commit-checks | KILLED (U10cR) | `DeleteTx = <nil>, want an error wrapping ErrDatasetLeaseLost` |
| su-u3-no-deletetx-release | KILLED (U12) | `kb-1 still holds a lease: owner "delete:..."` |
| su-u3-no-dirty-check | KILLED (W8) | `DeleteTx = <nil>, want an error wrapping ErrDatasetLeaseLost` |
| su-u3-no-finish | KILLED (U10) | `the row transaction started although Finish found the lease lost` |
| su-u3-no-kc-check | KILLED (U10a U10cF U10cP) | each: `DeleteTx = <nil>, want an error wrapping ErrDatasetLeaseLost` |
| su-u3-no-lease-take | KILLED (U1 U2 U3 U4 U6 U7 U8 U9) | U1 `load the scheduling row of kb-1: record not found`; U2 `kb-2 owner in the seam = "", want a delete lease`; U3 `a worker acquired the dataset under the delete lease: TryClaim true, Claim false`; others in the log |
| su-u3-no-release | KILLED (U11a U11b) | `kb-1 still holds a lease: owner "delete:..."` |

- For U4 (brief §F): the admin handler `internal/admin/handler.go:346` maps busy and lost-lease errors to a 500.
- Still UNVERIFIED: fork guard release in U11c (no fork lease in the fixture); the two accepted deviations (U11c
  `AddError` hook, U10k qdrant-typed engine) pending review. The runner's trailing `internal/deepdoc/native` block
  prints FAIL lines in `mysql` mode (not judged by the gate; same on the base).

## RC-805 (stage u3)

- Merge `c2d47af52d` (rc787/u1 `fdc92b990e`, clean; lacks the Claude-Session trailer, left as the lead decided). Harness fix `3df6576ff9`. Route fix `fce80dcfdf`. No seed commit (no case 1).
- Impact: `preStage` is reached by `DeleteTx` and the user-delete tests; `BeginDeleteLease` callers are the L5/L6m/K1 cells plus the user route and the dataset route. `leasedDatasetIDs` ranges the keys of `leaseTokens`, so a skipped id is absent from `CheckDatasetLeaseTx` and `LockWikiDirtyForDeleteTx`.
- Fallout (step 3): only `TestRunCreationRacingUserDeleteDoesNotDeadlockOnMySQL` (it-si). Case 4 (harness pause point), approved by the lead. Evidence, `it_si.log:6759-6762`: `delete paused after "SELECT id FROM knowledge base WHERE id = ? LIMIT ? FOR SHARE"`; `innodb_trx: [map[trx_query:<nil> trx_state:RUNNING]]`; `the run request never waited on the delete's locks (delete = <nil>, run = <nil>)`. Fix: the pause is armed through `userDeleteLeasedSeam` after the takes (`armed atomic.Bool`, seam restored in `t.Cleanup`); no assertion changed. Reruns `it si`, `it di`, `it dsi`: ok.
- Step 6 gate lines: `ok step=scope+gofmt 9 files`; unit-ku (L1-L6 C1 C2 K2-K7 D10b W1 G1 G2), unit-tu (W2 W4 W9), unit-iu/ar/du/dsu/au/hu/dau ok, unit-su (U1-U4 U6-U12 UR W8 W8b ...) ok; it-ki (L4m L6m L7m K1 W6 W7 G3 G5 G6) ok, it-ti ok, it-si (U5 U5b G4u) ok, it-di ok, it-dsi ok. Full text in `$EV/*.log`.
- Existing test files changed: `rc649_u7e2_user_delete_race_mysql_integration_test.go` and `user_delete_postcommit_test.go` are the earlier u3 commits' (reasons in the earlier u3 report above); `user_delete_mysql_integration_test.go` is the harness fix above.
- Mutants: `git apply --check` failed for `su-u3-no-lease-take` and `si-u3-no-lease-take` (comment context moved); regenerated with the same semantics (`ids = nil` after `sort.Strings(ids)` in `preStage`). `su-u3-add-after-revoke` still applied. `step=mutants 13/13 killed by every listed cell` (no-lease-take: su U1 U2 U3 U4 U6 U7 U8 U9, si U5 U5b).
- UNVERIFIED: the gone branch itself has no u3 pin; it is pinned on u5 (X3, `di-u5-user-gone-not-skipped`). No case-2 test existed, so green gates say nothing about it here.
