# RC-787 u5: M0 cross-route cells (X1-X4, A1) and RC-805's X5

## Hard facts (verified by the lead, 2026-12-17)

- Worktree `/home/jo/rf/ragflow_go-rc787u5`, branch `rc787/u5`, HEAD **`ae78b11c49`**. The lead already re-merged
  `rc787/u3` (`fce80dcfdf`, merge `b6f24602cd`) and `rc787/u2` (`db1987420a`, merge `ae78b11c49`); both merges
  were clean. U1 with RC-805 (`fdc92b990e`) is an ancestor. Untracked `.codegraph/` and `.serena/` exist: never
  stage them. Run `codegraph sync` in the worktree before the first impact query.
- **This unit adds tests and mutant patches only. No production file changes.** The tree under test already holds:
  - U1's two-phase take (`restore_lease.go:164-260`): a missing kc row is created only while the knowledgebase row
    exists (read `FOR SHARE` in phase 2); otherwise the take returns `knowledge_compile.ErrDatasetGone` and writes
    nothing. Test hook `beginLeasePhase2Hook` (`:171`) is in the kc package and not visible here.
  - The dataset route's consumer (`internal/service/dataset/crud.go:658-663`): `ErrDatasetGone` → `return nil,
    nil`, which `DeleteDatasets` counts as a success (`successCount`, `crud.go:572-588`).
  - The user route's consumer (`internal/service/user_delete.go:324-328`): `ErrDatasetGone` → info log, `continue`
    (no keeper entry, no `leaseTokens` entry, no revoke; the commit-time checks skip the id).
  - The admin 409 mapping (`internal/admin/handler.go:349`, `deleteUserErrorCode`).
- **Designs (both reviewed and closed; read them, do not re-derive them):**
  - `m0_shape_table.md` (this directory) §1-§5 and §7: cells X1-X4 and A1, the pause rules, the two M0 mutants.
    Its line numbers predate the two re-merges by a few lines; the statement log of step 4 is the authority.
  - `rc805_design.md` §4: cell X5 and the RC-805 mutants. **Where the two documents differ, the RC-805 design
    wins on mechanism:** in X3 and X4 the late take now answers `ErrDatasetGone` and creates **no** kc row
    (`m0_shape_table.md` §3.1, "17q"). The outcomes in the X3/X4 rows are unchanged.
- Gate: `/home/jo/rf/ragflow_go/docs/develop/audits/scripted_steps_20261212/rc787u23_gate.sh`, run with
  `U=u5 BASE=fdc92b990e`. The lead already added the u5 branch: allowlist = u2 ∪ u3 ∪
  `internal/service/document/rc787_cross_route_mysql_integration_test.go`; cells = u2's and u3's plus
  `CELLS[di]="X1 X2 X3 X4 X5"` and `CELLS[au]="A1"`; `CITED[au]="TestDeleteUserErrorCode"`; the five u5 mutants
  below; `KNOWN_FAIL` from the base dry run on `ae78b11c49`. **Do not edit the gate.** Every run goes through the
  gate (it calls `wp17run.sh`, which serializes on a shared lock: waits are normal). Never raw `go test`/`go
  build`. Never edit a file under test while a gate run is in flight. The gate stops a subcommand at its first
  failing key; after a fix rerun that key, then the keys after it.
- Precedents in `internal/service/document/` (package `document`, which already imports `ragflow/internal/service`
  and drives the dataset route):
  - one-shot GORM pause with a CAS, table and locking-clause match: `dataset_delete_late_insert_mysql_integration_test.go:95-118`;
  - statement recorder and user-delete race harness: `rc649_u7e2_user_delete_race_mysql_integration_test.go`
    (`u7e2Recorder`, `u7e2Race`);
  - dataset route on MySQL with pause points: `link_race_mysql_integration_test.go` (`linkRaceMySQL`,
    `registerLinkRacePauses`);
  - publishing from a MySQL test in this package: `rc649_delete_fence_integration_test.go:72-80` saves
    `knowledge_compile.DefaultPublisher()`, calls `knowledge_compile.InitializePublisher(db, nil)` and restores it
    on cleanup, then publishes with `knowledge_compile.PublishCompleted` (`:203`). **Without `InitializePublisher`
    the default publisher is nil and `PublishCompleted` returns nil without writing (`event.go:119`)**, so X5's
    publish assertion would pass vacuously.
- Admin package: `delete_user_error_code_test.go` is the existing unit pin of the mapping. `Handler.service` is a
  concrete `*Service` (`handler.go:43-46`); A1 drives the real `Service.DeleteUser` → `DeleteTx`. The admin
  package has **no** unit DB fixture of its own. A1 uses the shared helpers the service package's unit fixture
  uses: `testutil.SetupTestDB(t, tables...)` and `t.Cleanup(testutil.ReplaceDBForTest(t, db))`
  (`internal/ingestion/testutil/helpers.go:55,106`; pattern `setupUserDeletionDB`,
  `internal/service/user_delete_test.go:141-146`). The lease API resolves `dao.DB` itself (`restore_lease.go:186`),
  so the DB must be `dao.DB`. The table list is the one `userDeletionTables()` (`user_delete_test.go:121`) holds,
  restated in the admin test (it is not visible there). This is the existing harness, not a new one.
- Repo rules: `/home/jo/rf/ragflow_go/.claude/CLAUDE.md` (AGENTS.md digest). A brief's facts can be wrong: if one
  does not match the code, stop and say so; do not work around it.

## Files you may change

- **New:** `internal/service/document/rc787_cross_route_mysql_integration_test.go` (`//go:build integration`,
  cells `TestRC787X1_…` to `TestRC787X5_…`).
- **New or extended:** one `internal/admin/*_test.go` file for `TestRC787A1_…` (unit tier, no tag).
- Mutant patches under `$EV/mutants/`.
- Anything else, including any production file and any existing test, is a STOP.

## Cells

Every cell uses plain datasets (no fork profile), owner O, one document per dataset, no active ingestion task. Every
wait is bounded at 30 s and fails with `t.Fatal`. Every pause callback is one-shot (CAS-disarm before it blocks or
runs a nested route) and matches table **and** predicate, never the table alone.

| Cell | Source | Expected |
|---|---|---|
| X1 | table §3 | as in the table |
| X2 | table §3 | as in the table, including `CodeForbidden` on the retry and the "under a live delete lease" text |
| X3 | table §3 + RC-805 | Both routes succeed. The user route's late take for D answers gone and is skipped (assert outcomes, not the log line). No kc, backlog or inflight row for D. O is gone. |
| X4 | table §3 + RC-805 | `DeleteTx` succeeds; the dataset route answers `CodeSuccess` with `success_count` 1 for the gone D. No kc, backlog or inflight row for D. |
| X5 | `rc805_design.md` §4 | O owns D and E, D < E by id (leases are taken in sorted order). E's kc row carries a live restore lease taken with `knowledge_compile.BeginRestoreLease` (E's kb row exists). This seeds through the real API instead of the design's raw row, a deliberate choice: say so in the test comment. D goes stale through X3's pause (the callback runs the dataset route on D to completion). The test calls `InitializePublisher(db, nil)` as the precedent does. Then: `DeleteTx` fails with `errors.Is(err, knowledge_compile.ErrDatasetLeaseBusy)`; O's user row and E's kb row are intact; no kc row exists for D; a following `PublishCompleted` for D creates none; E's kc row still carries the same restore token and expiry. **Control in the same cell:** a `PublishCompleted` for a dataset F owned by another user (outside the delete), which has a kb row and no kc row **does** create F's kc row (proves the publisher is live). |
| A1 | table §5 | Handler answers `CodeConflict` for a lease-busy service error, through the gin test context, real `Service.DeleteUser`, on the `testutil` fixture named in the hard facts. If reaching the lease loop needs a dependency other than the database (doc engine, storage, Redis, NATS), STOP and report. |

## Mutants (`$EV/mutants/<id>.patch`, each against HEAD after step 7)

| Id | Patch | Must fail |
|---|---|---|
| `di-u5-delete-ignores-live-delete` | `leaseRefused` (`restore_lease.go:129-134`) returns false for a `delete:` asker over a live `delete:` owner. | X1, X2 |
| `au-u5-handler-server-error` | `handler.go:349`: `deleteUserErrorCode(err)` → `common.CodeServerError`. | A1 |
| `di-u5-take-creates-without-kb` | Byte copy of `/home/jo/rf/ragflow-go-lab/build-wp17/rc787u1-evidence/mutants/ki-u1-take-creates-without-kb.patch` (it applies on `ae78b11c49`). | X5 |
| `di-u5-user-gone-not-skipped` | `user_delete.go`: the `ErrDatasetGone` branch is removed, so the error reaches `fail(…)`. | X3 |
| `di-u5-dataset-gone-not-consumed` | `crud.go`: the `ErrDatasetGone` branch is removed, so the error reaches `leaseStepError`. | X4 |

## Expected fallout (lesson of u2/u3, amendment rules apply)

This unit changes no existing file, so existing pins are not expected to move; the base dry run is the reference.
The fallout risk is in the new cells' own pause predicates: the take's phase-2 `SELECT … FROM knowledgebase … FOR
SHARE` and the kc `SELECT … FOR UPDATE` run on the paths your pauses sit on. A pause that fires on one of them is a
harness error, not a finding: narrow the predicate (table §3 names the intended statement of each cell). In X2 never
pause on a kc statement (table §3, r1 F1).

## Failure rules

1. A cell contradicts its expected column (for example X1's loser clears the winner's lease, X3/X4 leave a kc row
   or fail, X5 finds a kc row for D): **STOP**. It is a cross-route defect for the lead to register; do not fix
   production code.
2. A pause point cannot be reached by a GORM callback without holding a row lock (table §7): STOP, with the
   statement log. No new exported seam.
3. A mutant survives or is partial: STOP, with its log. Do not weaken or reshape the mutant to make it die.
4. Anything needing an existing test or a production file: STOP.

## Fixed command list (stop on the first failure the rules above do not cover)

Run from `/home/jo/rf/ragflow_go-rc787u5`. `G=/home/jo/rf/ragflow_go/docs/develop/audits/scripted_steps_20261212/rc787u23_gate.sh`,
`EV=/home/jo/rf/ragflow-go-lab/build-wp17/rc787u5-evidence`, `export U=u5 BASE=fdc92b990e`.

1. `git log -1 --format=%h` prints `ae78b11c49` and `git status --short` shows no tracked change; `$EV` must not
   exist yet (if it does, stop).
2. `codegraph sync`. Impact: `codegraph callers BeginDeleteLease`, `codegraph node preStage`,
   `codegraph node deleteDatasetLeased` (or the function holding `crud.go:658`), `codegraph callers DeleteTx`.
   Summarize them in the report.
3. Read the precedents above and `m0_shape_table.md` §3-§5.
4. Statement log first: write the X1-X4 fixtures with a recorder (no pauses yet), run
   `CHECK_NAMES=0 bash $G it di` (cell names are not checked in this pass; any other STOP is real), and read the
   recorded statements of both routes. Pick each pause statement from the log and note it in the report
   (statement text and why it holds no row lock).
5. Write X1-X5 and A1. `bash $G go`, then `bash $G it di`, then `bash $G unit au`.
6. Full gate: `bash $G unit; bash $G it`. Every key `ok`.
7. Commit with explicit paths (never `git add -A`):
   `test(rc787): M0 cross-route cells X1-X4, A1 and RC-805's X5`, trailer
   `Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>`.
8. Write the five patches, `git apply --check` each on HEAD, then `bash $G mutants`: 5/5 KILLED.
9. `git status --short` shows no tracked change.

## Report

Write `u5_impl_report.md` in this directory:

- the commit SHA and the impact summary;
- the pause statement of each cell from the step-4 log, with why it holds no row lock;
- every gate `ok`/`STOP` line of steps 5, 6 and 8, verbatim;
- the mutants table;
- anything UNVERIFIED;
- every failure in the fixed shape: UNIT, VERDICT, REASON, EVIDENCE (file:line or command output), SCOPE.

Return a short summary.
