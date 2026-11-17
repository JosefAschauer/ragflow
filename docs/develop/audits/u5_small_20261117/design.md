# Handover unit 5: two small lab fixes (2026-11-17)

Source: `audits/handover_20261116_lab_next.md` item 5. Worktree `/home/jo/rf/ragflow_go-u5small`, branch `lab/u5-small`
from `spike/go-qdrant-rc1` at `6e85fada2`.

## Impact checked

CodeGraph CLI (`codegraph callers` / `impact`, index built for this worktree). Serena was not used (its tools were not
loaded into the implementing agent); method-value references were checked by grep (`\.Symbol[^(]`): none.

| Symbol | Callers | Change |
|---|---|---|
| `DocumentService.copyDocumentToDataset` | `linkDatasetFile` ← `convertFiles` ← `LinkToDatasets` (impact: 3 symbols) | rewritten (one transaction) |
| `DocumentService.InsertDocument` | `copyDocumentToDataset`, `insertSyncDocument`, `UploadLocalDocuments`, `UploadEmptyDocument`, `UploadWebDocument`, `convertFiles`; tests | body moved to `insertDocumentTx`; behaviour unchanged for every caller |
| `DocumentService.addFileFromKB` | `copyDocumentToDataset`, `insertSyncDocument`, `UploadLocalDocuments`, `UploadEmptyDocument`, `UploadWebDocument`, `updateSyncDocumentFile`; test | row construction moved to `kbFileRows`; behaviour unchanged; `copyDocumentToDataset` no longer calls it |
| `deleteDocRecordWithCounters` | 6 non-test callers | untouched; `copyDocumentToDataset` no longer calls it |
| `runRepairLinkedFiles` | `main` | report goes to `--report` |
| `repairLinkedFilesArgs` | `parseArgsFrom` | requires `--report` |
| `printHelpTo` | `printHelp`; tests | repair usage names `--report` |
| `newRepairReportWriter` | `runRepairLinkedFiles`; test | unchanged |

## Fix 1: the repair report gets its own stream

What shares stdout today: the zap logger (`common.InitLogger` always adds `os.Stdout`, `logger.go:202`), GORM's
default logger (`gorm.io/gorm@v1.25.7/logger/logger.go:75`, `log.New(os.Stdout, ...)`, used by `dao.InitDB`,
`database.go:354`), and the `fmt.Printf` failure lines in `main`. Moving the logs to stderr would touch the shared
logger (27 callers, every mode) and GORM's logger, and any later stdout writer would break the report again.

Fix: `--repair-linked-files` requires `--report <path>`. The report (one JSON line per entry, then the totals line) goes
to that file only. The file is created exclusively (`O_CREATE|O_EXCL`, an existing file is refused, so a previous run's
report is never overwritten) before the repair starts, so a bad path fails before any `--apply` write. A write, sync or
close failure exits 1. Same shape as `--fork-abstain`, which writes its result to a file. `--report` without the mode
is refused. The mode's `--help` names the flag.

Lab invocation: the api service of `docker/compose.go-app.yml` has a read-only root and only tmpfs `/tmp` and
`/ragflow-go/logs`, both lost with `run --rm`. The one-off run therefore binds a host directory writable by uid 0 or
gid 1000 (the service runs as `0:1000` with all capabilities dropped), e.g. `-v <hostdir>:/report` and
`--report /report/<name>.jsonl`. The ledger's "filter on lines starting with `{`" step is no longer needed.

Pins (cmd): parse accepts `--report` and rejects it missing, empty or without the mode; the report writer fills the
file and nothing reaches stdout; an existing path is refused and left unchanged; the help text names `--report`.

## Fix 2: a dataset-file link copy is one transaction

**Adopted reading.** The handover line "Lab U1 linking is not atomic" has no longer note (searched: the ledger, the
register, the RC-146/147 audit folder, `git log -S"not atomic"`, MemPalace). The reading the RC-146 design supports is
per copy: `copyDocumentToDataset` (`document_upload.go:140-192`) writes the Document (`InsertDocument`, transaction 1:
document, `doc_num`, fork snapshot) and then its File row and mapping (`addFileFromKB`, transaction 2), and compensates
a failed transaction 2 with a third (`deleteDocRecordWithCounters`).

**What can be left half-done today:**

| Window | Leaves |
|---|---|
| crash or kill between transaction 1 and 2 | a counted Document with no File row and no mapping (invisible in the document list, which inner-joins `file2document` and `file`), its fork config row, and its object |
| transaction 2 fails and the compensation fails (`rollback-failed`, pinned by P6) | the same |
| crash after transaction 2 fails and before the compensation | the same |

**Fix.** `copyDocumentToDataset` writes the rows in one transaction:

1. `dao.LockParentFolder` on the target's dataset folder (L48);
2. `insertDocumentTx`: document, `doc_num`, owner grant, fork snapshot (L18 order unchanged);
3. the File row and the mapping (`kbFileRows`, the rows `addFileFromKB` writes).

A failed step rolls all three back and removes the copied object. The states are `copy-failed`, `insert-failed` (step
2) and `file-row-failed` (steps 1 and 3, and an error from the commit); `rollback-failed` is gone. A crash anywhere
before the commit leaves no row. Residual: a `COMMIT` that returns an error but did land (connection lost after the
server committed) leaves the rows, and `removeCopy` then removes the object they name (a listed document without its
object). The old code had the same exposure on transaction 1's commit; it is not made worse in kind.
`ensureKBFolder` stays before the copy in its own transaction (an empty dataset folder may remain, as today).

**Lock order.** Transactions that lock (FOR UPDATE, or a plain UPDATE/DELETE) both a `file` row and a `document` or
`knowledgebase` row:

| Writer | Order |
|---|---|
| `deleteDataset` row transaction (`crud.go:596-660`) | `file2document`, `file` rows, the dataset folder row (DELETE by name), `document`, `knowledgebase` |
| user delete `deleteDatabaseRows` (`internal/admin/user_delete.go:830-1180`) | `document` rows, ingestion tasks, `file` rows (folders included, `:1092`), then `knowledgebase` (`:1145`, `:1170`); retried on 1213/1205 (`:160-230`) |
| `ConnectorDAO.RebuildConnector` (`dao/connector.go:294`) | `file2document`, non-folder `file` rows by id, `document`, `knowledgebase` |
| `UpdateDataset` rename (`update.go:257`, `renameDatasetFolder`) | `knowledgebase` FOR UPDATE, then UPDATE of the folder row |
| `ensureKBFolder` (`document_upload.go:244`) | `knowledgebase` FOR UPDATE, then plain reads, inserts only when a folder is missing |
| `FileDAO.InitDatasetDocs` (`dao/file.go:520-570`) | plain `knowledgebase` reads; `addFileFromKB` per document (folder, `file`, `file2document`) |
| file-manager writers under a folder (L47-L50) | `file` rows only, no `knowledgebase` |
| this link transaction | folder row FOR UPDATE, then `document` (a new row), `knowledgebase`, profile, fork config, then the new `file` and `file2document` rows |

Dataset delete, user delete and connector rebuild take `file` rows before `knowledgebase`; rename takes them the other
way round, so one order inverts one side. The link takes the folder first, the direction of the three deletes. Reason: dataset delete removes objects, the bucket, engine and vision data before its
row transaction (`crud.go:546-594`); an aborted delete leaves rows naming missing objects until it is retried, so the
delete is the expensive deadlock victim. Rename has done nothing irreversible when it locks. With the folder first, a
link that meets a dataset delete waits holding nothing and then finds the folder gone (`file-row-failed`, nothing
left). Residual (not testable on SQLite, open risk for the concurrency review): (a) link against rename of the target
dataset can deadlock; InnoDB aborts one, both roll back cleanly; (b) if dataset delete's folder DELETE, or its
`file2document` delete by document id, has locked a gap of an index into which the link's new File row or mapping
falls, the link waits on the delete while the delete waits on the folder lock; InnoDB aborts one. Before this change
the link could deadlock with none of the writers above, because it never held a `knowledgebase` lock while it locked
the folder.

Pairing (a) exists only on the upstream update route: the fork-profile engine's `UpdateForkDataset` (the lab's route)
renames the knowledgebase row without touching the folder (finding F-R below). A rename victim of (a) now answers
`CodeConflict` ("the dataset is being changed by another request; try again"), not a server error: `UpdateDataset`
maps a lock conflict (1213/1205) from `renameDatasetFolder` (unit pin `TestDatasetRenameAnswersConflictOnALockConflict`).

MySQL pins (integration tag, `link_race_mysql_integration_test.go`, run by `docker/go-lab-mysql-it.sh`):
- I1 `TestLinkRacingDatasetDeleteWaitsForTheFolderOnMySQL`: the delete holds the target's folder (deleted, not
  committed) before its knowledgebase row; the link waits at its folder lock holding nothing; no victim, the delete
  done, the link `file-row-failed` on `ErrParentFolderGone`, nothing of the link left. The link-first order against a
  delete has no deterministic outcome (it depends on index choice and gap locks, residual (b)) and has no pin.
- I2 `TestLinkRacingDatasetRenameHasOneVictimOnMySQL`: the link holds the folder, the rename holds the knowledgebase
  row and waits for the folder; exactly one victim; a link victim answers `insert-failed` with a lock conflict and
  leaves no row and no object; a rename victim answers `CodeConflict` and leaves both names.

`TestUploadRacingDatasetDeleteDoesNotDeadlockOnMySQL` (integration) covers `InsertDocument`, which is unchanged.

**Left as is (findings, not changed here):**
- The object copy precedes the transaction. A crash after the copy and before the commit leaks the object at a fresh
  key of the target bucket (no row names it). Leak, not loss.
- Upload, empty-document upload, web upload and connector sync use the same two-transaction shape with compensation.
- A multi-target link is one transaction per target, as before.

**Shape table and pins.** Rows: the source shape. Columns: the step that fails. One pin per cell, table-driven in
`TestLinkDatasetFileWritesNothingWhenAStepFails` (`file2document_copy_test.go`). Each cell asserts: no document in the
target, target `doc_num` 0, no File row and no mapping added, no fork config row, no object left in the target, and the
logged state.

| Source \ failing step | folder gone at the lock | document insert | fork snapshot | File row | mapping | File row, and a document delete would fail |
|---|---|---|---|---|---|---|
| object (`location` set) | A1 | A2 | A3 | A4 | A5 | A6 |
| virtual (`location` empty) | V1 | V2 | V3 | V4 | V5 | V6 |

Column 6 is P6's fixture. It separates the old shape from the new one: the old code leaves the document there.
The target is a fork dataset in every cell, so the snapshot step runs. A missing knowledgebase at the insert takes
the same return as column 2.

Further pins: `TestLinkDatasetFileLocksTheFolderBeforeTheDocument` (statement order inside the transaction: the folder
`FOR UPDATE` before the document insert, both in one transaction, the File row after the document);
`TestLinkDatasetFileWritesItsOwnRows` (P2) and the other existing U1 pins as the success control. P6
(`TestLinkDatasetFileKeepsTheObjectWhenTheRollbackFails`) pinned the half-done state and is replaced by A6.

Mutants (each must fail a named pin): two transactions again (`InsertDocument` then `addFileFromKB` with the old
compensation); two transactions without compensation; the folder lock after the document insert; no `removeCopy` on a
failed transaction; the File row written outside the transaction (`dao.DB`).

## Fix 3: the LOCAL link branch is one transaction (coordinator item 2)

The LOCAL branch of `convertFiles` (a non-dataset File: LOCAL or a skill-space row) inserted the Document
(`InsertDocument`) and then the mapping as a separate statement with no compensation: a failed mapping insert left a
counted Document no list shows. `insertLinkedDocument` now writes both in one transaction: the linked File's row
`FOR UPDATE` first (file rows before document and knowledgebase rows, as the dataset-file link and the deletes),
then `insertDocumentTx`, then the mapping. A file gone by the lock refuses the link (`file-gone`); states
`file-lock-failed`, `file-gone`, `insert-failed`, `mapping-failed`, logged as "convertFiles: file not linked".

Writers the new lock reaches (it can fail only this link): file delete (`deleteFileRow` locks the File row), move
(L47) and commit (L45) lock the same row and hold no `document` or `knowledgebase` lock before it, so they form no
cycle with the link. User delete can (code review r1 F2): it deletes `file2document` rows by `document_id` and
`file_id` (secondary indexes, next-key locks) and the user's documents before it deletes File rows
(`user_delete.go:1045-1092`); a link holding File X (or, for a dataset-file link, the folder) whose document or
mapping insert falls into a gap the delete locked waits on the delete, while the delete waits on File X. InnoDB aborts
one: the user delete retries its row transaction (`dao.RetryLockConflicts`), and the link retries its own (fix 6); a
link into a user who is being deleted is moot either way. Residual (pre-existing, narrowed): a file delete reads the
mappings before its row transaction, so a link committed in between leaves a mapping to the deleted File (register).

| Shape \ failing step | file gone at the lock | document insert | fork snapshot | mapping |
|---|---|---|---|---|
| LOCAL file | L1 | L2 | L3 | L4 |
| skill-space row | L1 | L2 | L3 | L4 |

Pins: `TestLinkLocalFileWritesNothingWhenAStepFails` (8 cells: no document, `doc_num` 0, no mapping, no fork row, the
logged state), `TestLinkLocalFileLocksTheFileBeforeTheDocument` (lock, document, mapping in one transaction).

## Fix 4: RC-169, the fork dataset create runs upstream's create checks

Upstream's create (`handler/dataset.go` `CreateDataset`, `crud.go` `CreateDataset`): the application quota
(handler, before the service), then in the service the tenant lookup, `CheckTenant(tenant, member)`,
`CheckFeature("dataset", write)`, and `GrantResourceOwner` inside the transaction that inserts the knowledgebase. The
fork route (`CreateForkDataset`) ran none of them.

- Quota: the handler's block is `datasetAppQuotaRefused`, asked by both routes after the body is read and before the
  service. The fork route checks the user's own tenant, which is where it writes. Deviation: upstream validates the
  body before the quota; the fork's validation runs inside the service, after it.
- `CheckTenant` and `CheckFeature` run right after the fork's tenant lookup, before any write, answered through
  `permissionresponse.Normalize` as fork refusals.
- `GrantResourceOwner` runs inside the fork's transaction right after the knowledgebase insert; a failure rolls back
  the knowledgebase and its profile ("Failed to save dataset").
- `forkCreateChecker` is a package variable so tests observe the calls: the community policy checks no feature beyond
  the identity and grants nothing.

Pins (`fork_create_checks_test.go`): C1 a non-member is refused (403, "Permission denied") and nothing is written;
C2 a refused feature check writes nothing; C3 the calls run in upstream's order, the grant in the transaction; C4 a
failed grant writes nothing. Not pinnable in the OSS build: the quota (`billing.Get()` is nil without `ee`), and the
`ee` policies; `RAGFLOW_GO_TAGS=ee` does not compile in this tree (the `ee` sources live downstream: "build
constraints exclude all Go files in internal/service/billing" and `internal/engine/clickhouse`).

## Fix 5: F-R, the fork update renames the dataset folder (coordinator round 2)

`UpdateForkDataset` (the fork-profile engine's `PUT /datasets/<id>`) renamed the knowledgebase row but not its
dataset folder; `ensureKBFolder` finds the folder by the dataset's current name, so the next upload or link created a
second folder while the old one kept the dataset's File rows. `updateForkDatasetPass` now calls
`renameDatasetFolder` in its transaction when the name changes (case included), after the knowledgebase row lock
(`lockAccessibleDatasetForUpdate`) and the profile row, as upstream's rename does. A lock conflict answers
`CodeConflict` (`datasetChangedMessage`, shared with `UpdateDataset`); the folder's own refusal keeps its code and
message; another failure answers "Database operation failed". Any refusal rolls the whole update back.

With this change the dataset-file link's pairing (a) of "Lock order" also exists on the lab's route: the fork rename
holds the knowledgebase row and updates the folder; a link holds the folder and then needs the knowledgebase row.

| Cell | Setup | Expected |
|---|---|---|
| R1 | folder present | dataset and folder renamed, same folder row |
| R2 | case-only change | folder renamed |
| R3 | no dataset folder | dataset renamed, no folder created |
| R4 | same name | folder untouched |
| R5 | another .knowledgebase entry has the new name | the folder's refusal, all rolled back |
| R6 | lock conflict (1213) on the folder update | `CodeConflict`, all rolled back |
| R7 | other folder update failure | "Database operation failed", all rolled back |
| R8 | statement order | knowledgebase lock first, one folder update after it, one transaction |

Pins: `TestUpdateForkDatasetRenamesTheDatasetFolder` (R1-R4), `TestUpdateForkDatasetRenameRollsBackWhenTheFolderRefuses`
(R5-R7), `TestUpdateForkDatasetRenamesTheFolderAfterTheDatasetLock` (R8).

## Fix 6: the link transactions retry a lock conflict (code review r1 F1)

Both link transactions run in the `LinkToDatasets` goroutine after the handler answered success
(`file2document.go:168-178`, `handler/file.go:668-676`), so a link chosen as a deadlock victim (pairing (a) with a
rename, or the user-delete cell of fix 3) was dropped with a warning. `copyDocumentToDataset` and
`insertLinkedDocument` now run their transaction through `dao.RetryLockConflicts`: up to three attempts with a short
jittered pause, only on 1213/1205; the copied object stays valid between attempts and every row the transaction writes
is new (the Document id is fixed, the File and mapping ids are drawn per attempt).

The retry has one owner: `isLockConflict`/`retryLockConflicts` and their constant moved from `internal/admin/user_delete.go`
to `internal/dao/lock_conflict.go` beside `dao.IsLockConflict`; user delete calls `dao.RetryLockConflicts` with the same
three attempts.

Retries exhausted: the link writes nothing, removes the copied object and gets state `lock-conflict`.
`logLinkFailure` logs it at error level (every other state stays a warning) and audits it as a failed
`link_file_to_dataset` operation with code `CodeConflict` and the file and dataset ids. Where it can be seen: the
server log at error level (operators); the audit log in the enterprise build (`common.Audit`; the OSS sink is a
no-op); for the user, only the file manager's dataset list for the file, which does not show the target. This tree has
no user-facing surface for a failure after the request was answered; adding one is a product decision outside U5.

Pins: `TestLinkRetriesALockConflict` (dataset file and LOCAL file, each with a 1213 on the first attempt: retried and
complete; and on every attempt: three attempts, nothing written, object removed, one error-level `lock-conflict` log);
`internal/dao` `TestRetryLockConflicts` (success, 1213 and 1205 then success, conflict on every attempt, another error,
a cancelled context); `internal/admin` `TestDeleteUserRetriesTheTransactionOnALockConflict` (unchanged) on the moved
helper. I2 now requires the link's copy whole in both outcomes: a link victim completes on its second attempt.

## Findings for the coordinator

- Residual of fix 3 (register only, per the coordinator): a file delete reads the File's mappings before its row
  transaction, so a LOCAL link committed in between leaves a mapping to the deleted File.
- `internal/visioncanonical/enrich_test.go` is not gofmt-clean on this branch's base (not touched here).

## I1 fixture correction (coordinator round 2)

The first MySQL run failed I1 before the race: `DeleteDatasets` validates dataset ids as UUIDs ("Invalid UUID
format"), and the fixture used `kb-a`/`kb-b`. The fixture now uses 32-hex ids. A second defect would have followed:
dataset delete's row transaction runs on `dao.DB.Transaction` without the request context, so a context-keyed pause
never fires there; the delete's pause is now armed for every statement of the test database (`arm`). I2 is unchanged
apart from the ids.

## Results (2026-11-17)

Mutants, each overlaid read-only on the worktree in the lab builder (`docker/go-lab-test.sh`, `BUILDER_EXTRA`); every
one fails at least one named pin with an assertion (no build failure counted):

| Mutant | Killed by |
|---|---|
| r1 report to stdout | `TestRepairLinkedFilesWritesTheReportToItsFile` |
| r2 no `O_EXCL` | `TestRepairLinkedFilesRefusesAnExistingReport` |
| r3 `--report` not required | `TestParseArgsRepairLinkedFiles` |
| r4 `--report` accepted without the mode | `TestParseArgsRepairLinkedFiles` |
| r5 help without `--report` | `TestParseArgsRepairLinkedFiles` |
| d1 two transactions with the old compensation | A6, V6, `...LocksTheFolderBeforeTheDocument` |
| d2 two transactions without compensation | A1, A4-A6, V1, V4-V6, `...LocksTheFolderBeforeTheDocument`, P5 |
| d3 folder lock after the document insert | `...LocksTheFolderBeforeTheDocument`, A1, V1 (state label) |
| d4 no `removeCopy` on a failed transaction | A1-A6, P4, P5 |
| d5 File row written on `dao.DB` | `...LocksTheFolderBeforeTheDocument` and every success pin |
| d6 no folder lock | `...LocksTheFolderBeforeTheDocument`, A1, V1 |
| l1 LOCAL link in two transactions | L1, L4 (both shapes), `...LocksTheFileBeforeTheDocument` |
| l2 LOCAL link without the file lock | L1 (both shapes), `...LocksTheFileBeforeTheDocument` |
| l3 LOCAL file lock after the insert | `...LocksTheFileBeforeTheDocument` |
| l4 LOCAL mapping on `dao.DB` | `...LocksTheFileBeforeTheDocument`, `TestLinkNonDatasetFileKeepsTheSharedLink` |
| c1 fork create without `CheckTenant` | C1, C3 |
| c2 fork create without `CheckFeature` | C2, C3 |
| c3 fork create without the grant | C3, C4 |
| c4 grant outside the transaction | C3, C4 |
| c5 feature check before the tenant check | C3 |
| u1 rename lock conflict not mapped | `TestDatasetRenameAnswersConflictOnALockConflict` (both cells) |
| i1, i2 folder lock after the insert (integration) | I1, I2: staged, run by the coordinator |
| i2b rename lock conflict not mapped (integration) | I2 only when the rename is the victim |

Impact checked for fixes 3 and 4 (CodeGraph CLI): `convertFiles` <- `LinkToDatasets`, tests; `CreateForkDataset`
<- `DatasetsHandler.CreateDataset` (route `POST /datasets`), the handler fake, 11 tests; `DatasetsHandler.CreateDataset`
<- router; `DatasetService.UpdateDataset` <- `DatasetsHandler.UpdateDataset` (route `PUT /datasets/:dataset_id`), tests.
| f1 fork update without the folder rename | R1, R2, R5-R7, R8 |
| f2 folder rename skipped on a case-only change | R2 |
| f3 fork rename lock conflict not mapped | R6 |
| f4 folder rename on `dao.DB` | R8 |
| i1r folder lock after the insert (integration, restaged) | I1: staged, run by the coordinator |
| fi fork update without the folder rename (integration file unaffected; unit cells above) | staged only |
| r1 dataset-file link without the retry | `TestLinkRetriesALockConflict` dataset cells |
| r2 LOCAL link without the retry | `TestLinkRetriesALockConflict` LOCAL cells |
| r3 exhausted retries keep the step state | dataset "every attempt" cell |
| r4 one attempt (`lockConflictAttempts = 1`) | `TestRetryLockConflicts`, `TestLinkRetriesALockConflict`, `TestDeleteUserRetriesTheTransactionOnALockConflict` |
| r5 retry any error | `TestRetryLockConflicts` "other error", user delete "another MySQL error" |
| r6 lock-conflict logged as a warning | both "every attempt" cells |
| i3 dataset-file link without the retry (integration) | I2 only when InnoDB picks the link as the victim; staged |
