# RC-649 U7e2 implementer brief (lead, 2026-12-15, session 15l): P7b, user delete racing M6 and M1 on MySQL

The work builds unit **U7e2** of `audits/rc649_u7_enumeration_20261215.md` §4: pin **P7b** of
`audits/rc649_u7_design_20261214.md` (B7, `:448`; lock order A4 `:120-143`, B5 `:392-400`). **The design is the
specification. This brief adds the hard facts, the interleaving, the cells and the commands.** U7e2 changes **no
production code**: one new integration-tagged test file. It proves on MySQL what U7e1 moved (both kc deletes to the end
of `deleteDatabaseRows`): user delete and a document delete (M6), or a completion (M1), on a document or task of the
deleted user's dataset that the delete never saw, finish one after the other, with no deadlock.

The work runs under the scripted-steps workflow. Run the fixed command list in order. Each gate command prints `ok`
lines or one `STOP step=<name>: <reason>` with a log path. Go back to reasoning only after a STOP, and then open only
the log it names.

**Challenge the brief.** Say so under "Brief challenges" in two cases: a hard fact below does not match the code, or a
prescribed assertion would still let a plausible wrong implementation pass. Fix it if the fix stays inside SCOPE;
otherwise stop and report it. An empty section is a valid answer.

**Code lookup rules.**
- CodeGraph first: `codegraph explore/node/callers/impact`, run in the worktree, which is indexed.
- Serena `find_referencing_symbols` for callbacks and method values. **Implementation step 1:** run it on
  `UserDeletionService.DeleteTx` and `deleteDocumentFull`, and list every caller in the report (no production change
  follows from it; the list is the impact record).
- Grep and Read for literals.

## Hard facts (verified by the lead on `b96c53e068`)

- **Worktree.** `/home/jo/rf/ragflow_go-u7`, branch `rc649/u7`, HEAD **`b96c53e068`** (U7d, reviewed). It is `BASE` in
  the gate. CodeGraph-indexed. Not bind-mounted anywhere. U7e2 ends at **one commit** on `rc649/u7`. The lead merges.
- **Package.** The pin lives in `internal/service/document` (package `document`), file
  `internal/service/document/rc649_u7e2_user_delete_race_mysql_integration_test.go`, first line `//go:build integration`.
  `internal/service/document` imports `internal/service`, so a test in package `service` cannot reach the document
  delete (import cycle). From package `document` all three actors are reachable:
  - **user delete**: `service.UserDeletionService{}.DeleteTx(ctx, db, &user)` (`user_delete.go:171`). The zero value is
    what admin uses in production (`internal/admin/service.go:327`); `backends()` (`:208`) falls back to `engine.Get()`
    and the storage factory, and every engine use in the pre-stage is nil-guarded. The dataset has no fork profile, so
    the pre-stage takes no run lease and needs no engine (the same argument as
    `user_delete_mysql_integration_test.go`'s `TestRunCreationRacingUserDeleteDoesNotDeadlockOnMySQL` doc comment).
    `DeleteTx` runs `loadUserDeletionData` (`:337`, plain reads on `db`), the pre-stage, then the row transaction
    `deleteDatabaseRows` (`:961`) under `dao.RetryLockConflicts` (`:189`; a 1213 or 1205 is retried silently).
  - **M6**: `svc.deleteDocumentFull(ctx, docID)` (`document_crud.go:365`) on `testDocumentService(t)`, as U7d's D10m
    does (`rc649_u7d_delete_mysql_integration_test.go:22`). Lock order (design B5): file2document → document → kb (X)
    → fork config (fork mode only) → kc.
  - **M1**: `service.NewIngestionTaskService().MarkCompletedIfGeneration(ctx, taskID, stamp, hook)`
    (`ingestion_task_service.go:815`): the task row `FOR UPDATE` (`:823`), then the knowledgebase row `FOR SHARE`
    (`VisionGenerationForShare`, `:838`), then the hook. The hook is the production one's body
    (`completionEnqueueHook`, `internal/ingestion/service/ingestion_service.go:1270`): `knowledge_compile.EnqueueTx`
    with one `doc_completed` entry, as U7b's P7 does. When the kb row is gone, the gate returns
    `ErrVisionGenerationChanged` (`:796`) and the task stays RUNNING.
- **Owner.** `loadUserDeletionData` sets `ownedTenantID` from the user's `user_tenant` row with role `owner`
  (`:340`). `insertTestKB(t, kb, tenant, …)` (`document_test.go:725`) calls `ensureTestTenantOwner("user-1", tenant)`
  (`:746`), which creates `user-1` and that owner row. So `user-1` owns `tenant-1`, `ownedTenantID = "tenant-1"`, and
  the owner's kc read (`user_delete.go:1014`) runs. The pin proves it by effect: a kc row of an earlier dataset of the
  owner (`aaa-old-kb`, tenant `tenant-1`, no knowledgebase row) is gone after the delete.
- **The kc deletes on HEAD.** One union delete by primary key at the very end (`:1406-1418`), after `users`
  (`:1393`): kc, then backlog, then inflight. The knowledgebase rows go at `:1245`. On the U7e1 base the dataset's kc
  delete sat before `wiki document records` (today `:1231`), before the knowledgebase delete: that is the mutant.
- **Out of the snapshot.** `deleteDatabaseRows` deletes documents by the id list loaded before the transaction
  (`data.documentIDs`), and ingestion tasks by ids plucked with a plain read inside the transaction. A document or task
  committed after the row transaction's first consistent read is in neither, so the delete never locks its row. That
  is the design's "outside `DeleteTx`'s snapshot".
- **Tables.** `DeleteTx` touches every table of `userDeletionTables()` (`internal/service/user_delete_test.go:121`,
  package `service`, not importable). The pin AutoMigrates its own copy of that list (the CE `fileCommitTestModels()`
  is empty). A missing table is a `DeleteTx` error, not a skip.
- **In-transaction task reads (lead-checked).** The row transaction reads ingestion tasks only through the plain
  pluck `data.ingestionTasks(tx…)` (`:1049`), then `lockDeletedTasks` (`:914-950`, called at `:1166`) locks `id IN` that pluck's ids
  `FOR UPDATE`; the range-ledger read `FOR SHARE` (`:1303`) reads `task` rows of the plucked candidates. None of them
  names `task-late`, so the delete neither refuses on it nor locks it. The pre-stage's `refuseBlockedTasks` (`:879`)
  runs before P-A and sees no `task-late` either.
- **Pre-stage transactions (lead-checked).** `user_delete.go` opens one transaction, the row transaction (`:194`).
  Without a fork profile the pre-stage takes no lease and runs no transaction, so the first marked statement inside a
  transaction is the row transaction's. The `t.Logf` at P-A shows it.
- **Backends.** `engine.Get()` is the package global set only by `engine.InitDocEngine` (`internal/engine/global.go:40`),
  which no test of `internal/service/document` calls: it is nil in the `di` run, and the pre-stage skips every engine
  step. The storage factory is shared: the pin sets `storage.GetStorageFactory().SetStorage(storage.NewMemoryStorage())`
  and restores the previous one in `t.Cleanup` (`lock_order_mysql_integration_test.go:71-72`'s shape).
- **Probes.** `mysqltest.AwaitLockWait(t, db, done)` (`mysqltest.go:97`) polls up to 20 s for any lock wait in the test
  database. `mysqltest.DumpLockState` logs the lock views. `dao.IsLockConflict` (`lock_conflict.go:35`) classifies 1213
  and 1205. The pause precedent is `user_delete_mysql_integration_test.go:92` (a context-keyed `After` callback that
  closes `held` once and blocks on `release`, bounded at 60 s).
- **Runner.** The gate's `it` runs the whole `internal/service/document` package with tag `integration` on the
  wp17run `mysql` runner (a throwaway lab MySQL database, one database per run) plus the lab qdrant-go env (private
  address only, never `localhost:6333`). It is the U7d gate's `it di`, unchanged.

## The interleaving (both cells)

Seed (before `DeleteTx`), on the MySQL test db pointed at by `pushServiceDB`:
- `insertTestKB(t, "kb-1", "tenant-1", …)` (no fork profile); the knowledge-compile publisher installed and
  `knowledge_compile.EnsureScheduled(ctx, "tenant-1", "kb-1")`, as D10m does;
- a kc row for `aaa-old-kb` (tenant `tenant-1`; no knowledgebase row) and one for `team-kb` (tenant `team`).

Two pauses, one callback set registered on the test db (`After` on create, update, delete and query), active only for
statements whose `Statement.Context` carries the test's marker key (the `DeleteTx` context) **and** that run inside a
transaction (`Statement.ConnPool` implements `gorm.TxCommitter`):
- **P-A**: after the first query of the row transaction (with an owner, `selectIDs(&entity.Chat{}, …)`, `:1005`, unless
  `deleteEvaluationsEE` queries first). Its read view is now fixed (REPEATABLE READ). `t.Logf` the SQL of the statement
  that hit P-A and P-B (the precedent's shape); the report quotes both lines. The test then
  commits, on another connection (no marker), the out-of-snapshot rows: for P7bd the document `doc-late` of `kb-1`
  (`insertTestDoc`); for P7bc a RUNNING `ingestion_task` `task-late` of `kb-1` whose `DatasetID` is `kb-1` and whose stamp
  equals `kb-1`'s vision generation. Then it releases P-A.
- **P-B**: after the row transaction's first **DELETE** on `knowledge_compile_docs` (the `After("gorm:delete")`
  callback only). The owner's kc read (`user_delete.go:1014`) is a plain query on the same table early in the
  transaction and must not trigger P-B. On HEAD the first kc DELETE is the end block (`:1412`), so the transaction
  already holds the knowledgebase row X. While `DeleteTx` is paused here, the test starts M6 (P7bd) or M1
  (P7bc) in a goroutine and requires `mysqltest.AwaitLockWait` to see it wait. Then it releases P-B.

A deadlock recorder, registered on the same db for every statement (no marker filter; `After` on create, update,
delete, query, row and raw), records the MySQL error number (`errors.As` to `*mysqldriver.MySQLError`) of each statement
error for which `dao.IsLockConflict` is true, so a 1213 (deadlock) and a 1205 (lock wait timeout) are told apart
(Terra r1 F3). `DeleteTx`'s silent retry cannot hide a deadlock from it. Every recorded entry is `t.Logf`-ed as
`recorder: mysql error <number>: <SQL>` (the gate's mutant verdict greps `recorder: mysql error 1213`).

The wait check (Terra r1 F2). `AwaitLockWait` accepts any wait in the database. After it returns true, the cell also
queries `performance_schema.data_lock_waits` joined to `data_locks` (D10m's query shape,
`rc649_u7d_delete_mysql_integration_test.go:68-80`) and requires: the waiting lock is on `knowledgebase` (P7bd mode `X`,
P7bc mode `S`), and the waiting transaction holds a granted record `X` lock on `document` (P7bd) or `ingestion_task`
(P7bc). On a miss it calls `mysqltest.DumpLockState` before failing.

Every wait is bounded: pauses 60 s, results 60 s, and a `t.Cleanup` that waits for every goroutine (D10m's shape). A
missed pause (the marker never reached P-A or P-B) fails the cell by name.

## Cells (one pin per cell; test names `TestRC649U7e2<cell>_<Words>`)

| Cell | Input | Expected | Label |
|---|---|---|---|
| P7bd | the interleaving with M6 (`deleteDocumentFull("doc-late")`) | (i) both pauses were hit; (ii) M6 was seen waiting, by the wait check, on the knowledgebase row (X) while holding the `document` row X, with `DeleteTx` paused at P-B; (iii) `DeleteTx` returns nil; (iv) M6 returns within 60 s of the release with a non-nil error that is not a lock conflict (`!dao.IsLockConflict`) and whose text contains `knowledgebase kb-1 not found` (lead-checked, Terra r1 F1: the counter UPDATE matches 0 rows once `DeleteTx` committed, `document_crud.go:834-836`, and M6's row transaction rolls back); (v) the recorder holds no 1213 and no 1205; (vi) after both: no knowledgebase row `kb-1`, no kc row `kb-1` or `aaa-old-kb`, kc row `team-kb` remains; the `document` row `doc-late` **remains** (M6 rolled back; see "Residual"); no backlog row for `kb-1` | NEW (RED with the mutant) |
| P7bc | the interleaving with M1 (`MarkCompletedIfGeneration("task-late", stamp, hook)`) | (i), (iii) and (v) as P7bd; (ii) M1 was seen waiting, by the wait check, on the knowledgebase row (S) while holding the `ingestion_task` row X; (iv) M1 returns within 60 s of the release with `errors.Is(err, service.ErrVisionGenerationChanged)` (the kb row is gone when its share lock is granted); (vi) `task-late` is still RUNNING; no backlog row for `kb-1`; the kc rows as P7bd | NEW (RED with the mutant) |

Why the mutant goes red (design A4; the reason the pin exists): with the dataset's kc delete before the knowledgebase
delete, `DeleteTx` holds the kc row at P-B but not yet the knowledgebase row. M6 takes the document, then the
knowledgebase row X, then waits for the kc row; M1 takes the task, then the knowledgebase row S, then waits for the kc
row. Released, `DeleteTx` deletes the knowledgebase row and waits for M6 or M1: a cycle, and InnoDB raises 1213 on one
side. The recorder sees it either way.

**Residual (Terra r1 F1, lead).** On HEAD a document committed after the user delete's snapshot, in a dataset the
delete removes, outlives it: the delete never saw it, and a racing document delete rolls back on the missing
knowledgebase row. P7b pins that row's survival as today's behaviour; it is not a lock-order question and U7 does not
change it. Recorded for the register.

## Fixed command list

`S=/home/jo/rf/ragflow_go/docs/develop/audits/scripted_steps_20261212`, `WT=/home/jo/rf/ragflow_go-u7`,
`EV=/home/jo/rf/ragflow-go-lab/build-wp17/u7e2-evidence`, `G="bash $S/u7e2_gate.sh"`, `B=b96c53e068`.

| # | Command / action | Guard (stop when) |
|---|---|---|
| 1 | `bash $S/wt_setup.sh $WT $B $S/u7e2_anchors.txt`; then Serena `find_referencing_symbols` on `DeleteTx` and `deleteDocumentFull` (report the list) | no `DONE` line |
| 2 | Write the pin file (both cells). `$G go`, then `$G it` | any STOP: fix, rerun 2 (three cycles at most) |
| 3 | Write the mutant `di-u7e2-kc-delete-early` (table below) and observe it by hand once: apply it, run `$G it` (expect `STOP step=it-di` with both cells FAILING by name and a recorder line with error number 1213 in each cell's output), then `git -C $WT checkout -- .` | either cell passes with the mutant: the interleaving does not reach the cycle; stop and report the log (the P-B wait and the recorder output) |
| 4 | Commit, staged by name: "test(document): RC-649 U7e2 P7b user delete racing a document delete and a completion on MySQL". The body names the two cells, the two pauses and the recorder. Trailers below | the worktree is not clean after the commit |
| 5 | `git -C $WT diff` of the mutant `> $EV/mutants/di-u7e2-kc-delete-early.patch` (re-apply, save, checkout); `$G mutants` | SURVIVED or PARTIAL: strengthen the pin, amend, rerun 2-5 |
| 6 | Report | none |

Every commit ends with these trailers:

```
Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>
Claude-Session: https://claude.ai/code/session_018hJjBY6qbskfo5SUtJFEh3
```

**Stop rule.**
- At most three fix-and-rerun cycles on one step. Then stop and report in the fixed shape: UNIT, VERDICT, REASON,
  EVIDENCE (log lines), SCOPE.
- A 1213 or 1205 on HEAD (the recorder fires without the mutant) is **a lock-order defect, not a flake**: stop at once, no
  retry, and report the log with `DumpLockState` output.
- Never edit the gate script. Never merge or push.
- Never touch the main checkout, the production containers, the lab app containers or `localhost:6333`.
- `$G mutants` needs a clean HEAD; amending the U7e2 commit is allowed. It runs `git clean -fq -- internal` after each
  patch, so the pin file must be committed first.

## Mutants (ids are the gate's `MUT_CELLS`; each must make every listed cell fail)

| id | Mutation | Cells |
|---|---|---|
| `di-u7e2-kc-delete-early` | in `deleteDatabaseRows`, the end block (the `compileIDs` union and its three `removeIDs`, `:1406-1418`) moves to just before the `wiki document records` delete (`:1231`), with `return nil` replaced so the rest of the transaction runs; the `users` delete is then the last statement again. This is the U7e1 base's kc position | P7bd, P7bc |

## Scope

The gate's `ALLOW` list (`u7e2_gate.sh`): `internal/service/document/rc649_u7e2_*_integration_test.go` only. No
production file, no fixture file, no docs file changes in the commit (the mutant patch lives under `$EV`). A needed
change elsewhere — a shared helper, a production fix — is a STOP to report.

## Report

- Fixed shape per failure.
- Otherwise:
  - the commit id;
  - the Serena list of step 1;
  - step 3's mutant observation: which side got the 1213 per cell, and the P-B wait line;
  - the value M6 returns on HEAD (P7bd (iv));
  - the gate's `ok` lines of steps 2 and 5, verbatim;
  - "Brief challenges";
  - trial numbers: tool calls, wall time, pins and cells, mutants, STOPs.

## Dry run

Lead, session 15l: the anchors match `b96c53e068` (all 29 lines). `CHECK_NAMES=0 $G go` and `CHECK_NAMES=0 $G it` on
`b96c53e068` (evidence `build-wp17/u7e2-dryrun/`):
- `go`: `ok step=touched none (dry run)`.
- `it di`: `ok  ragflow/internal/service/document 48.487s`, runner exit 1. In the package block: 0 FAIL, 556 PASS, 3 SKIP,
  and the three cited tests `--- PASS` (D10m 0.44 s, X7 P73 0.32 s, F1c 2.60 s). The runner also runs
  `internal/deepdoc/native` (13 FAILs, model files absent from the runner); the gate reads only the document package
  block, and a runner exit of 1 is a test result, not an environment failure (`runner_ok`). The gate's own stdout line
  was lost by the background-task capture; the log is the evidence.
A red cited test at step 2 that is not a `TestRC649U7e2` test is a STOP to report, not a fix.

## Review record

Terra r1 (`audits/rc649_u7e2_brief_review_terra_r1.md`), REWORK (brief text only); Codex gpt-6.1-terra high through the
`codex-code-reviewer` agent. Q1 (no wait cycle on HEAD, a cycle with the mutant) and Q2 (P-A rows invisible, no block)
verified clean. The lead checked F1 against `document_crud.go:815-836` before folding:
- F1: M6's HEAD result is the plain `knowledgebase kb-1 not found` error, and doc-late survives. Pinned, and recorded
  as a residual.
- F2: the wait check names the knowledgebase wait and the held document / ingestion_task X lock.
- F3: the recorder keeps the MySQL number; cells forbid 1213 and 1205; the gate scores a mutant KILLED only with a
  recorded 1213 (`u7e2_gate.sh`, lead edit).
