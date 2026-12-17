# Implementer brief: RC-787 U3 (user route: delete leases, keeper, commit-time checks)

Worktree `/home/jo/rf/ragflow_go-rc787u3`, branch `rc787/u3`, base `12b7d425a4` = U1's final commit (the lead fills it in at
launch; `codegraph init` and `index` have run there). U2 runs in parallel in `/home/jo/rf/ragflow_go-rc787u2` on the
same base; the two units touch disjoint files.

The plan is binding: `/home/jo/rf/ragflow_go/docs/develop/audits/rc787_kc_delete_fence_20261217/plan.md` r2.1.
- Read §0, §2.3, §2.5 and §3 whole. §2.5 overrides §2.3 where they differ. Where the plan says `ErrDatasetChanged`
  for a lost lease, read `knowledge_compile.ErrDatasetLeaseLost` (R3-1).
- The U1 API is frozen: `brief_u1.md` §B. Read it whole; do not change `internal/ingestion/**`.
- Where this brief and the plan differ, this brief wins: §A lists every lead correction with its reason.

Gate: `/home/jo/rf/ragflow_go/docs/develop/audits/scripted_steps_20261212/rc787u23_gate.sh`, run as
`U=u3 BASE=12b7d425a4 bash $G …`. Read its header, `ALLOW`, `CELLS`, `CITED` and `ALL_MUT`.

## A. Hard facts (verified by the lead on `6bcf7caf16`; U1 does not touch these files)

- **Repo rules** are in `/home/jo/rf/ragflow_go/.claude/CLAUDE.md`. Go tests run only through the gate, never raw
  `go test`/`go build`. Leave `.codegraph/` and `.serena/` alone and never stage them.
- **U1 contracts as shipped** (`12b7d425a4`; Sol r1 `review_u1_diff_r1.md` "Checked and clean", Neon r2 SHIP):
  - `CheckDatasetLeaseTx` takes `FOR UPDATE` by primary key in the caller's transaction. A missing row, an empty or
    different token, or a NULL or elapsed expiry returns a wrapped `ErrDatasetLeaseLost`. Query errors, 1205/1213
    included, come back unwrapped: U2 maps them through `dao.IsLockConflict`, U3 through `RetryLockConflicts`.
    `token == ""` (no `dao.DB`) always refuses, so every fixture that reaches the route must set `dao.DB` to its
    test database.
  - `LockWikiDirtyForDeleteTx`: empty input returns `nil, nil`. It does a plain id read, then a primary-key
    `FOR UPDATE` in sorted batches of 1000. Rows that vanished or moved to another dataset are left out of the
    returned keys. A live running claim returns a wrapped `ErrDatasetLeaseLost`, and lock errors are returned raw.
    The locks are not always gap-free (Sol F5): a key deleted between the two reads takes a gap lock, which gives
    a bounded wait and no cycle. Do not cite "no gap lock".
  - The refusal on a live claim can also fire in the W9 window (Sol F6). There, a claim whose snapshot predates
    the lease commit is `running` under a live lease until the fence resets it. A refusal there (a 409 with rows
    kept) is intended, not a lapse, and a pin must not treat it as a defect.
- **Code lookup.** CodeGraph first, run in the worktree (`codegraph explore|callers|impact <symbol>`); Serena
  `find_referencing_symbols` for callbacks and method values; grep/read for literals and prose.
- **Runner.** Unit tier: SQLite, no services; SQLite ignores `FOR UPDATE`/`FOR SHARE`, so lock behaviour is pinned
  only in `si`. The `it` tier uses a throwaway database in the lab MySQL (`mysqltest.Open(t, db, params)`, `params`
  are extra DSN parameters starting with `&`; see `userDeleteMySQL`, `user_delete_mysql_integration_test.go:51`) and
  qdrant-go on its private network. Runs are serialized by `flock`; waiting on U2's run is normal.
- **`DeleteTx`** (`internal/service/user_delete.go:171-203`): `loadUserDeletionData`; `preStage` (on error it returns
  **before** the `defer forkGuard.Release()` at `:185`); then `dao.RetryLockConflicts(ctx, "user delete", …)` around
  `db.Transaction(deleteDatabaseRows)` (`:189-199`).
- **`preStage`** (`:227-244`): `refuseBlockedTasks`, the qdrant memory refusal, `guardForkDocuments` (`:235`),
  `preStageExternal` (`:239`; on error it releases the fork guard itself, `:240`).
- **`preStageExternal`** (`:247-283`): `forkGuard.Purge`; per dataset the legacy vision delete and, on qdrant, the
  store and compile-store drops; `survivingFileLinks`. All on the `ctx` it receives.
- **`loadUserDeletionData`** appends `data.datasetIDs` in query order, unsorted (`:358-360`).
- **`deleteDatabaseRows`** (`:961-1419`), the parts this unit touches:
  - `ownerCompileIDs`: every kc row of the owner tenant (`:1014`); not leased here (R8).
  - `file_commit_item` by `commit_id` (`:1186`) and by `file_id` (`:1189`): unchanged (R10).
  - `wiki_document_dirty` deletes by `document_id IN data.documentIDs` (`:1231`) then by `dataset_id IN
    data.datasetIDs` (`:1234`): unchanged.
  - the kc, backlog and inflight deletes, last, by primary key over `data.datasetIDs ∪ ownerCompileIDs`
    (`:1398-1418`): unchanged.
- **`dao.RetryLockConflicts`** (`internal/dao/lock_conflict.go:49`; the bound `lockConflictAttempts` at `:41`) makes up to **3** attempts on 1205/1213.
- **The lease API resolves `dao.DB` itself.** `DeleteTx`'s `db` is `dao.DB` in the CE caller (doc comment
  `:167-170`). A test must point `dao.DB` at its test database, or the lease and the row transaction split.
- **Lead corrections to plan §2.3/§3** (binding here):
  1. **R10's bound.** Plan §2.3 says "at most one lock-wait timeout". The `:1186` wait returns 1205, which
     `RetryLockConflicts` retries: up to **three** timeouts before the error surfaces. G4u characterizes it and the
     report gives the measured count; U4 registers it.
  2. **S10c.** Plan §3 creates the lapse *before* `Finish`; a lapsed lease makes `Finish` refuse (U1 K2), so the
     commit-time checks would never run. The route pins create the lapse **after `Finish`**, in the attempt seam
     (§B 6), by setting `claim_expires_at` into the past. No touch runs after `Finish` (U1 K5), so nothing re-arms.
  3. **S10d** is U1 K5 plus the order in §B: no route cell.
  4. **The cause rule** is its own cell, U10x, on a small unexported helper.
  5. **The keeper-cancel wiring** (plan S10, N3): `RestoreLeaseTTL` is 30 min and U1's seams are unexported, so the
     route reaches its keeper through one unexported package var `newDeleteLeaseKeeper =
     knowledge_compile.NewDeleteLeaseKeeper`. Cell U10k wraps it with a parent built by `context.WithCancelCause`
     and cancels that parent with `ErrDatasetLeaseLost` from `userDeleteLeasedSeam`: `context.Cause(leaseCtx)` then
     carries the parent's cause (review F3).
- If a fact here or in the plan looks wrong against the code, STOP and report it with evidence. Don't work around it.

## B. Design (plan §2.3 + §2.5, as the code must read)

1. **Keeper first (N3).** In `preStage`, after `refuseBlockedTasks` and the memory refusal:
   `keeper, leaseCtx := newDeleteLeaseKeeper(ctx)` (§A correction 5). `guardForkDocuments` and `preStageExternal`
   run on `leaseCtx`.
2. **Takes.** After `guardForkDocuments`, before `preStageExternal`, for each id of a **sorted copy** of
   `data.datasetIDs` (R3-9a): `BeginDeleteLease`, `keeper.Add` right after it (F6), then `RevokeWikiDirtyClaims`.
   Store the keeper on `userDeletionData` (`data.leases`) and the tokens by dataset id.
3. **Failure in `preStage`:** `keeper.Release` and release the fork guard itself (`DeleteTx` returns before its own
   defer). Busy returns an error wrapping `knowledge_compile.ErrDatasetLeaseBusy`; a keeper cancel returns its cause
   through the cause helper (§B 5).
4. **Test seam, after the takes:** one unexported package var `userDeleteLeasedSeam func() error`, nil in
   production, called after the last revoke and before `preStageExternal`; a non-nil error fails `preStage` like any
   step.
5. **Cause helper:** when a step fails and `errors.Is(context.Cause(leaseCtx), ErrDatasetLeaseLost)`, return that
   cause wrapped with the step; otherwise the step's error unchanged.
6. **`DeleteTx`:** defer `data.leases.Release` (skipped after a successful commit), **then** call
   `data.leases.Finish(ctx)` after `preStage` returns and before `RetryLockConflicts` (R3-9a). The row transaction
   keeps the caller's `ctx`. Test seam: one unexported package var `userDeleteAttemptSeam func(attempt int) error`,
   nil in production, called at the top of each attempt inside the retry closure; its error is the attempt's error.
7. **`deleteDatabaseRows`:**
   - **Dirty check** before the `:1231` delete: `knowledge_compile.LockWikiDirtyForDeleteTx(tx, leasedIDs)` with the
     sorted leased dataset ids. Its returned keys are not used for the deletes here (R3-4: the user route keeps
     `:1231`/`:1234`).
   - **kc check** before the kc deletes: `knowledge_compile.CheckDatasetLeaseTx(tx, id, token)` for each leased id
     in sorted order.
   - Both run inside the retry closure, so every attempt repeats them.
   - Rows of datasets not leased (a surviving team dataset's documents in `data.documentIDs`, `ownerCompileIDs`
     outside `data.datasetIDs`) are not checked.

## C. Pins (cells; test names are `TestRC787<cell>_<Description>`, subtests allowed)

New files `internal/service/rc787_*_test.go`; MySQL pins in `rc787_*_mysql_integration_test.go` whose first line is
`//go:build integration`. "Rows kept" means the user, knowledgebase and document rows still exist and no kc row of a
leased dataset was deleted.

| Cell | Key | Pin | Mutant (`ALL_MUT`) |
|---|---|---|---|
| U1 | su | no kc row: in `userDeleteLeasedSeam` the kc row exists with a `delete:` owner; after the commit no kc row | `su-u3-no-lease-take` |
| U2 | su | idle/completed row: `delete:` owner in the seam; rows gone after | `su-u3-no-lease-take` |
| U3 | su | pending with backlog: in the seam `TryClaim` and `Claim` do not acquire; rows gone after | `su-u3-no-lease-take` |
| U4 | su | live worker lease: inflight folded; the worker's `WithDatasetLock` with its old token sees another token | `su-u3-no-lease-take` |
| U6 | su | expired worker lease, token set: taken | `su-u3-no-lease-take` |
| U7 | su | failed row: `failed` kept in the seam; rows gone after | `su-u3-no-lease-take` |
| U8 | su | live `restore:` lease on one dataset: error wraps `ErrDatasetLeaseBusy`, rows kept, nothing external removed | `su-u3-no-lease-take` |
| U9 | su | live `delete:` lease (concurrent delete): busy, rows kept | `su-u3-no-lease-take` |
| U10 | su | token changed in `userDeleteLeasedSeam` (before `Finish`): `ErrDatasetLeaseLost`, `userDeleteAttemptSeam` **not reached**, rows kept | `su-u3-no-finish` |
| U10x | su | cause helper: cause `ErrDatasetLeaseLost` → returned (wrapped); cause `context.Canceled` or nil → step error unchanged | `su-u3-cause-dropped` |
| U10k | su | keeper cancel in `userDeleteLeasedSeam` (§A correction 5): `preStageExternal`'s first step sees the done context (a test engine or the fork purge that returns `ctx.Err()`), the error wraps `ErrDatasetLeaseLost`, nothing external removed, rows kept. If no step of `preStageExternal` observes its context in a unit fixture, STOP and report; add no production hook | `su-u3-external-on-raw-ctx` (`preStageExternal` on `ctx`) |
| U10a | su | token changed in `userDeleteAttemptSeam` (attempt 1, after `Finish`): `ErrDatasetLeaseLost`, rows kept | `su-u3-no-kc-check` |
| U10cF | su | lapse in the attempt seam, dirty claim finished (row deleted): refuses, rows kept | `su-u3-no-kc-check` |
| U10cP | su | lapse, dirty claim failed (row `pending`): refuses, rows kept | `su-u3-no-kc-check` |
| U10cR | su | lapse, dirty claim `running` with a live claim: refuses, rows kept | `su-u3-no-commit-checks` (both checks removed) |
| W8 | su | live lease, a `running` live dirty row of a leased dataset reached through `data.documentIDs`, inserted in `userDeleteAttemptSeam` (a row seeded before the delete is reset by the revoke; review F9): the dirty check refuses `ErrDatasetLeaseLost`, rows kept | `su-u3-no-dirty-check` |
| W8b | su | a `running` live dirty row of a surviving team dataset (not leased) in `data.documentIDs`: the delete succeeds | `su-u3-dirty-check-all-documents` (checks by `data.documentIDs`' datasets) |
| U11a | su | two datasets taken, then `userDeleteLeasedSeam` fails: both leases released (owners empty), a `TryClaim` acquires each | `su-u3-no-release` |
| U11b | su | same, one row failed: released, still `failed`, not claimable | `su-u3-no-release` |
| U11c | su | the second dataset's revoke fails (that fixture drops `wiki_document_dirty` after the first revoke, from a hook you add to the test only): both leases released, the fork guard released | `su-u3-add-after-revoke` (`Add` moved after the revoke) |
| U12 | su | `userDeleteAttemptSeam` returns a non-lock error on attempt 1: `DeleteTx` fails, both leases released, a `TryClaim` acquires each (review F5) | `su-u3-no-deletetx-release` (the `DeleteTx` defer removed) |
| UR | su | `userDeleteAttemptSeam` returns a MySQL 1213 on attempt 1 and changes the token on attempt 2: the delete refuses `ErrDatasetLeaseLost`, rows kept | `su-u3-checks-outside-retry` (checks run once, before `RetryLockConflicts`) |
| U5 | si | a worker inside `WithDatasetLock` (fn blocked on a channel) when the delete starts: the take waits (`mysqltest.AwaitLockWait`), then proceeds; the delete succeeds | `si-u3-no-lease-take` |
| U5b | si | the worker holds past the lock-wait timeout (DSN `&innodb_lock_wait_timeout=1`): busy, rows kept | `si-u3-no-lease-take` |
| G4u | si | characterization of R10: a lost lease (token changed in the attempt seam) plus an open transaction holding an uncommitted `file_commit_item` insert for one of the user's commits, DSN lock-wait timeout 1 s: the delete ends in an error, rows kept, within 3 × timeout + 10 s; the test logs the attempts it saw | none (residual) |

Cited (must still PASS): `TestRunCreationRacingUserDeleteDoesNotDeadlockOnMySQL`,
`TestConcurrentUserDeletesRetryAGapDeadlockOnMySQL` (si).

If "the fork guard released" in U11c is not observable from the test, say so in the report (UNVERIFIED) rather than
adding a production hook. If a mutant survives because another layer already refuses, STOP and report it with the
run log; don't loosen the pin and don't change the mutant.

## D. Fixed command list (stop on the first failure; reason only on a STOP)

Set `G=/home/jo/rf/ragflow_go/docs/develop/audits/scripted_steps_20261212/rc787u23_gate.sh`, export `U=u3
BASE=12b7d425a4`, and run every command from `/home/jo/rf/ragflow_go-rc787u3`.

1. **Impact first.** `codegraph impact` on `DeleteTx`, `preStage`, `preStageExternal` and `deleteDatabaseRows`;
   `codegraph callers DeleteTx`. Record every production caller and test reached in "Impact checked", and how each
   caller maps a busy or lost-lease error to its response.
2. Implement §B.
3. Fix the fixtures (tables the route now reads; one shared helper per package, never test by test; never weaken
   an assertion).
4. Write the pins in §C.
5. `bash $G go`.
6. `bash $G unit su`, then `ku`, `tu`, `dsu`, `du`, `hu`, `au`, `iu`, `ar`, `dau` (one call each, or `bash $G unit`).
7. `bash $G it si`, then `ki`, `ti`, `di`, `dsi`.
8. **Commit** with explicit paths, never `git add -A` or `.`: `git add <files> && git commit -m "feat(user): RC-787
   U3 user delete under delete leases, commit-time checks"`. Keep the configured author; add the trailer
   `Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>`.
   Before step 9, `git status --short -- internal` must be empty, untracked files included: the mutant restore runs
   `git clean` on `internal/`.
9. **Mutants.** Write every `-u3-` mutant of `ALL_MUT` as a `git diff` patch against the commit, to
   `/home/jo/rf/ragflow-go-lab/build-wp17/rc787u3-evidence/mutants/<id>.patch`; then `bash $G mutants`. Every mutant
   must be KILLED; on SURVIVED or PARTIAL fix the pin, re-run steps 5-7, amend, re-run `mutants`.
10. `git status --short` must show no tracked changes. Then report.

Never edit the gate or a file under test while a gate run is in flight.

## E. Report

Write it to `/home/jo/rf/ragflow_go/docs/develop/audits/rc787_kc_delete_fence_20261217/u3_impl_report.md`, then
return a short summary. It contains: the commit SHA; every gate step's `ok` or `STOP` line, verbatim; the mutants
table (`rc787u3-evidence/mutants.tsv`) and, for every KILLED row, the failing assertion quoted from its log
(review F10); "Impact checked" with the callers' error mapping; every existing test file
changed, each with a one-line reason; G4u's measured attempts and wall time; any fact you challenged; anything
UNVERIFIED; failures in the fixed shape UNIT, VERDICT, REASON, EVIDENCE (file:line or command output), SCOPE.

## F. Lead decision after the step-6 STOP (2026-12-17, session 17l)

- **STOP:** `unit-su` hung in `TestDeleteUserTxDefersExternalCleanupUntilCommit`
  (`user_delete_postcommit_test.go:47`). The test calls `DeleteTx` with an outer SQLite transaction on a
  one-connection pool, and `preStage`'s `BeginDeleteLease` waits on `dao.DB`.
- **Decision:** rewrite that test on `dao.DB` (call it
  `TestDeleteUserTxLeavesExternalCleanupToTheCaller`).
  - Keep the assertions that are still valid:
    - `DeleteTx` alone removes no storage object and no bucket;
    - the snapshot carries the document IDs and a non-empty location;
    - the rows are gone after `DeleteTx` returns.
  - Drop the outer-transaction assertions: visibility of the caller's uncommitted row, and rollback.
- **Reason:** `DeleteTx`'s contract says "an outer transaction handle is not supported" (`user_delete.go:167-170`,
  since `b69712df5b`). The CE caller passes `dao.DB`. Under AGENTS.md, a test that only protects obsolete
  behaviour is dropped, and this does not count as weakening a live pin.
  `TestDeleteUserTxThenCleanupUserExternal` already pins the cleanup after commit.
- This is the only existing test file U3 changes for a reason other than fixtures. List it in the report with
  this reason.
- **Next:** go back to §D at step 5 (`go`), then run the remaining steps in order.

### F2. Lead decision after the step-7 STOP (`it di`, `TestRC649U7e2P7bc_UserDeleteRacingACompletionOnMySQL`)

- **Cause.** `u7e2Race`'s P-A pauses after the first query of any transaction on the marked context
  (`rc649_u7e2_user_delete_race_mysql_integration_test.go:161-164`). Its design says that query is in the row
  transaction (`:29-37`). `DeleteTx` now runs the delete-lease transactions (`BeginDeleteLease`, then `Finish`)
  on that context first. P-A therefore fires in the lease take, before the pre-stage, and the late RUNNING task
  lands before the pre-stage's task read.
- **Decision.** Make a fixture-only change in that file.
  - `pauseA` skips statements whose `tx.Statement.Table` starts with `knowledge_compile_docs` (the lease
    transactions), so P-A again fires on the row transaction's first query.
  - P-B and every assertion stay unchanged.
  - Show in the report that the logged `delete paused at P-A after …` statement is the row transaction's first
    query, for P7bc and for P7bd.
- The gate's U3 `ALLOW` now includes this file. List it in the report with this reason.
- Do not register this as a defect. The race the pin covers did not change, because the pre-stage read comes
  before the row transaction as it did on the base.
- **Next:** go back to §D step 5, then run the remaining steps in order.

### F3. Correction of F2 after the third STOP (the same cell)

- **What the evidence shows.** With F2, P-A fired on `RevokeWikiDirtyClaims`' read
  (`SELECT document_id FROM wiki_document_dirty …`), which runs in its own pre-stage transaction. On base, the
  dry run (`build-wp17/rc787u23-basedry/it_di.log:8663,8669`) paused P-A after
  ``SELECT `id` FROM `dialog` WHERE tenant_id = ?``, the row transaction's first query.
- **Decision.** Replace the F2 prefix skip. `pauseA` fires only when `tx.Statement.Table == "dialog"` (still
  inside a marked transaction). The comment says that this is the row transaction's first query, as the base dry
  run shows, and that the delete-lease and revoke transactions run before it on the same context. P-B and every
  assertion stay unchanged.
- **Proof.** The report quotes the P-A line for P7bc and P7bd. It must equal the base statement above. If it does
  not, or if P7bc still fails, STOP and report: this cell has no fourth round.
- **Next:** go back to §D step 5, then run the remaining steps in order.
