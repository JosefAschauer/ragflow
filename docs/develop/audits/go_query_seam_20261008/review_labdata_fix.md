# Review: lab test-data importer fix round (`internal/forkquery/labdata/`, commit b6a5cb904, 2026-10-09)

Reviewer: codex gpt-6.1-sol (profile: default). `codex exec -s read-only`, exit 0, log
`/tmp/ragflow-go-codex-review-labfix-7640e619.out` (no `apply_patch` call; its one `apply_patch` match is quoted text from
`review_labdata.md`). `git status --short` after the run differs from before only in files that concurrent sessions edit
(`internal/agent/tool`, `internal/router`, `internal/handler`, `internal/forkquery/route`, `internal/forksettings/validate`,
`vision_sidecar`) and in this file. Nothing under `internal/forkquery/labdata/` changed. Claude checked every Codex claim
against the code, the pinned go-sql-driver v1.7.0 source, the builder's Go 1.27.1 `database/sql`, MySQL 8.4.5 source and
read-only production probes. Call paths were anchored with `codegraph callers`: `checkCachedRows` ← `Exporter.run`, `loadExport`; `SelectGuard` ← `ProdMySQL.Select`, `AdmitProduction` ← `CheckLedgerFile`; `OpenProdMySQL` ← `Export` only. Claude also added findings 3 and 4. Nothing was exported or imported, no `manual` test ran,
and the tool was not connected to production or the lab.

Scope: commit `b6a5cb904`, package `internal/forkquery/labdata/`, against `review_labdata.md` (7 findings, FIXED) and
`labdata_implementation_report.md` section "Fix round (review_labdata.md)". Patch `/tmp/ragflow-go-review-labfix-7640e619.patch`.
Codex log `/tmp/ragflow-go-codex-review-labfix-7640e619.out`.

## Findings

| # | Severity | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|
| 1 | High | `internal/forkquery/labdata/guard.go:20-45` (`SelectGuard`), `:53-54` (`refusedFragments`); ledger re-check `ledger.go:107-108` (same function) | The guard is still a deny-list, and production registers loadable functions that write or change server state when called from a plain `SELECT`. None of them is refused. A read-only session does not stop them. Production probe (`performance_schema.user_defined_functions`, read-only) lists `asynchronous_connection_failover_add_source/delete_source/add_managed/delete_managed/reset`, `innodb_set_open_files_limit`, `innodb_redo_log_archive_start/stop/flush`, `innodb_redo_log_sharp_checkpoint` and `innodb_redo_log_consumer_register/advance/unregister`. Scenario: `SELECT asynchronous_connection_failover_add_source('ch','127.0.0.1',3310,'',80)` passes `SelectGuard` and `AdmitProduction`, and on production (root has SUPER) inserts a row into `mysql.replication_asynchronous_connection_failover`. MySQL 8.4.5 source confirms the bypass: `Rpl_sys_table_access::open` creates a new `THD`, calls `set_skip_readonly_check()`, opens with `MYSQL_LOCK_IGNORE_GLOBAL_READ_ONLY` and commits (`sql/rpl_sys_table_access.cc:112-121,146,185-186`). The UDF checks only SUPER/REPLICATION_SLAVE_ADMIN (`rpl_async_conn_failover_add_source_udf.cc:162-166`). Also admitted: `innodb_redo_log_archive_start` (server file output; needs `innodb_redo_log_archive_dirs`), `WAIT_FOR_EXECUTED_GTID_SET`/`SOURCE_POS_WAIT` (stall, like the refused `SLEEP`), `@x := …` and `LAST_INSERT_ID(expr)` (session state only), and the 22 `sys` stored functions. **Not live today:** the 15 export templates and `sessionCheck` call no function except `COUNT(` (`IN (` and `AND (` are keywords), and the interpolated values are `sqlString` or 32-hex ids (checked: no template contains a refused fragment or a function other than `COUNT`). This is the same class as `review_labdata.md` #1: the guard is the declared barrier, and it admits a production write. | Replace the function deny-list with an allow-list on what precedes each `(`. For every `(` in the upper-cased text, the preceding non-whitespace token must be `COUNT`, `IN`, `AND`, `OR` or another `(`. Anything else refuses: an identifier, a backtick, a dot, a quote or `)`. This also covers backticked, schema-qualified and `$` names. These four are the only tokens before `(` in the templates: `COUNT(*)` is the only function call, and `IN (…)` from `sqlIDList` and `AND (` are keywords before `(`, not calls. Also refuse `:=`. Keep the INTO/OUTFILE/DUMPFILE substring and locking-read checks. A literal such as a dataset name `Notes (2024)` then fails closed, as `Sleep` already does. Pin `asynchronous_connection_failover_add_source(`, `innodb_redo_log_archive_start(`, ``` `sys`.`fn`( ```, `sys.format_bytes (`, `WAIT_FOR_EXECUTED_GTID_SET(` and `@x:=1` in `TestSelectGuardAdmitsOnlyPlainSelects` and `TestCheckLedgerFileAdmitsOnlyProductionReads`. Add a test that every export template, rendered with the production values, passes the guard. Mutation-test both. (Codex alternative: admit only the exact template shapes. Either works; the allow-list is the smaller change.) | FIXED (`TestSelectGuardAdmitsOnlyExportTemplates`, `TestSelectGuardAdmitsEveryRenderedTemplate`, `TestSelectTemplatesAreTheOnlyStatements`, `TestSelectTemplateRenderRefusesValuesOutsideTheirClass`, `TestCheckLedgerFileAdmitsOnlyProductionReads`, `TestProdMySQLRefusesBeforeSending`): template allow-list, not the suggested token rule; see report "Fix round 2". Was: VERIFIED (guard code; production function list by read-only probe; MySQL 8.4.5 source fetched from GitHub tag `mysql-8.4.5`). Codex #1 (High), confirmed |
| 2 | Medium | `internal/forkquery/labdata/importer.go:1137-1171` (`rollback`), `:666-667` (`absent`), `selection.go:25,29` (tenant-wide collections) | Rollback deletes everything it journaled without checking whether the lab has changed since the import. It deletes the document and dataset rows, the copied objects, and the whole tenant-wide collections `ragflow_<tenant>` and `ragflow_doc_meta_<tenant>`, even when lab work now depends on them. Scenario A: the documented G8 recovery (`writeReport` note: "recover by rollback and re-import"). A TCM document is re-parsed with delete. `clearDocumentParseResults` (`document_parse.go:130-185`) deletes the imported task and `IngestDocuments` creates a new one with a new id. Rollback (by own ids, fix #7) keeps that task, log and events but deletes their document and dataset, so the run is orphaned. If the task is RUNNING, its worker writes into collections and a bucket that rollback has just deleted. The re-import is then refused on `ingestion_task[document_id=…]` (`absent`), so the documented recovery is a dead end that needs hand cleanup. Scenario B: the operator logs in as the imported user (the report's own identity note) and creates a dataset. Its points go to `ragflow_<tenant>`, which rollback deletes, and its document rows stay. | **Recommendation: refuse rollback, do not keep the current behaviour.** Keeping the newer task cannot preserve its run, because its document, dataset, points and objects are deleted anyway, and re-import is blocked. Before any delete in `rollback`, run read-only precondition queries and refuse if any of them finds a row. `plan()` already runs before `open()` in every mode (`importer.go:348-349`), so `runID` and the doc set are available. (a) `ingestion_task WHERE document_id IN (<imported>) AND id NOT IN (<runID("ingestion_task", doc)>)`. (b) The same for `pipeline_operation_log` with `runID("pipeline_operation_log", doc)`. (c) `document WHERE kb_id IN (<imported kbs>) AND id NOT IN (<imported docs>)`. (d) `knowledgebase WHERE tenant_id = <tenant> AND id NOT IN (<imported kbs>)`. Note that `countRows` over `absent` is not enough, because those rows also match the import's own task. The error should tell the operator to delete or stop the lab work first. Change `TestImportRollbackLeavesANewerRunAlone` to expect a refusal with nothing deleted, and mutation-test it. | FIXED (`TestImportRollbackRefusesOverANewerRun`, `TestImportRollbackRefusesOverLabWork`). Was: VERIFIED (code: `rollback`, `plan`, `selection.go`, `document_parse.go` re-parse path, `ingestion_task_service.go:597-657`). Codex #2 (High), confirmed; Claude rates Medium (lab only, needs post-import lab activity, does not affect the export) |
| 3 | Low | `internal/forkquery/labdata/importer.go:97-150` (`openJournal`) | The journal has no exclusive lock. A second importer started on the same `StateDir` while the first is still running (for example a `resume` launched in a second container) truncates the file to the last newline. If the first process is mid-append at that moment, its O_APPEND bytes land after the cut, and the two processes then interleave entries. Both processes also write the lab concurrently. This is an operator error, not a code path, but the fix-round truncation makes a torn line from a live writer indistinguishable from a crash. | `syscall.Flock(fd, LOCK_EX\|LOCK_NB)` on the journal (or a `StateDir/.lock` file) in `openJournal` before reading, held until `close`. Refuse if it is held. | FIXED (`TestJournalLockExcludesASecondImporter`). Was: SUSPECTED (operational; no test) |
| 4 | Low | `internal/forkquery/labdata/ledger.go:42-61` (`Record` comment "flushes it to disk"); report "Final results" ("Its ledger syncs every entry") | `Record` calls `bufio.Writer.Flush`, which issues `write(2)` and no `fsync`. The ledger therefore survives a process kill but not a host crash, and the comment and the report overstate it. No safety impact: an export without `manifest.json` is unusable, and the import re-checks every ledger line. | Correct the comment to "writes it to the file", or add `l.file.Sync()` if a durable audit trail across host crashes is wanted. Correct the report's 16.6 s explanation. | FIXED (no unit pin: an `fsync` is not observable in a unit test; `ledger.go` `Record`, checked by reading). Was: VERIFIED (code) |

## Codex claims checked

| Codex claim | Result |
|---|---|
| #1 the guard admits side-effecting SELECTs; `asynchronous_connection_failover_add_source` writes despite READ ONLY | VERIFIED. Guard code, production function list (probe) and MySQL 8.4.5 `rpl_sys_table_access.cc` / `rpl_async_conn_failover_add_source_udf.cc` (fetched). Codex said production was not probed; Claude probed it, and the functions are registered. → finding 1 |
| #1 `WAIT_FOR_EXECUTED_GTID_SET` can block | VERIFIED as a stall (production `gtid_mode = OFF`, so the call errors or returns at once). Low, inside finding 1 |
| #2 rollback keeps the newer task and deletes its parents and backing data; refuse rollback | VERIFIED → finding 2 (Medium). Claude adds scenario B (tenant-wide collections) and the re-import dead end |
| Q2 connection pinned, no reconnect, no driver statement, charset holds | VERIFIED (see below) |
| Q3 `checkCachedRows` correct; `Row.Val` collapses NULL to "" | VERIFIED correct. The NULL remark is REJECTED as a defect: both the snapshot and the row go through `Val`, and NULL ↔ "" cannot occur for the compared columns (`run` varchar, `progress` float, `chunk_num` int, `update_time` bigint) |
| Q4-Q6 correct | VERIFIED (see below). Codex left Q6 cost unmeasured; Claude measured it (below) |

## Verified clean

- **Q1 guard details.** `AdmitProduction` → `SelectGuard` is the same function for `select` entries (`ledger.go:107-108`), and `session` admits
  only the exact `readOnlySession`. The INTO/OUTFILE/DUMPFILE substring check closes every token-joining form, because MySQL keywords
  are ASCII and Go's `ToUpper` can only add matches. `strings.Fields` collapse catches `FOR\tUPDATE`, `FOR\nUPDATE`, `FOR  SHARE` and
  `LOCK\vIN SHARE MODE`. `NOWAIT`, `SKIP LOCKED` and `OF t` follow `FOR UPDATE|SHARE`, so they are covered. `/*!` executable comments
  and `/*+` hints (including `SET_VAR`) are refused by `/*`; `--` and `#` by substring. String escapes cannot form a keyword, because
  the checks run on the raw text and SELECT has no dynamic SQL. The driver sets `CLIENT_MULTI_STATEMENTS` only when
  `cfg.MultiStatements` is true (`packets.go:299-301`), and it is unset, so the server would refuse a second statement even past the `;` check. No production stored routine
  exists outside `sys`/`mysql` (probe: 0 rows), `mysql.func` is empty, and no component is installed. The only remaining gap is
  finding 1.
- **Q2 driver and connection** (go-sql-driver v1.7.0 in the builder `GOMODCACHE`).
  - `NewConnector` clones and normalizes; `normalize` sends nothing.
  - `Connect` (`connector.go:23-137`) sends only the handshake and auth packets. A caching_sha2 public-key request is a protocol packet.
  - `MaxAllowedPacket = 4 MiB` (`const.go:13`, `dsn.go:73`) skips `getSystemVar`.
  - `handleParams` with nil `Params` sends nothing (`connection.go:49-89`).
  - `ResetSession` only sets `mc.reset` (`connection.go:638-644`), whose sole consumer is the non-sending liveness probe (`packets.go:106-107`).
  - Builder Go 1.27.1 `database/sql`: `Conn.QueryContext` → `grabConn` → `queryDC` has no bad-connection retry (`sql.go:2037-2043`; only `DB.*` uses `db.retry`), and `closemuRUnlockCondReleaseConn` closes the `Conn` on `ErrBadConn` (`sql.go:2125-2130`). A mid-export drop therefore fails the export with that error or `ErrConnDone`. It never opens a fresh, non-read-only session. Nothing else uses `p.db`.
  - Context cancellation calls `mc.cancel` → `cleanup` (`connection.go:434-437`): the socket is closed and no `KILL` is sent.
  - `Export` refuses a non-empty directory, so a rerun starts a new ledger.
- **Q2 charset** (production probe, read-only). MySQL 8.4.5, global `character_set_client/connection/results/server = utf8mb4`,
  `collation_server = utf8mb4_general_ci`, empty `init_connect`, and no `--skip-character-set-client-handshake` in the container args.
  The driver sends collation id 45 (utf8mb4_general_ci) in the handshake, and the handshake path and the global-default path both
  give utf8mb4 for all three session variables, so `sessionCheck` holds. It has not run live; if it fails, the export is refused.
- **Q3 `checkCachedRows`** (`export.go:317-355`).
  - It compares `run`, `progress`, `chunk_num` and `update_time` per document and `update_time` per dataset. It flags duplicates, missing rows and missing snapshot entries in both directions. Map iteration makes ordering irrelevant, and the diffs are sorted.
  - Fork `BaseModel.update` stamps `update_time` on every Peewee update (`ragflow_p1/api/db/db_models.py:332`), so a change to any other exported column also changes a compared field.
  - The export calls it on the only path that produces a manifest (`Export` → `run` → `checkCachedRows` at `:179`, before `exportTables`, `finish`). `e.tables["document"/"knowledgebase"]` are written only in `selectScope` (`:219`, `:237`), and the `one()` helper (`:443`) writes other tables only.
  - Import re-checks in `loadExport` (`importer.go:429`) after the manifest hash and file hashes.
- **Q4 torn journal.** `write` emits `data+'\n'` in one `Write` and then `Sync` (`importer.go:193-209`). `json.Marshal` escapes control
  characters, so no valid entry contains a raw `\n`. `readJournal` fails on any malformed terminated line and drops only bytes after
  the last `\n`. `openJournal` truncates to exactly that offset, so a committed (synced, terminated) record can never be cut. Every
  `j.write` error returns at once, so no later entry is appended after a fragment. A torn `begin` means its write never started, a
  torn `done` repeats a checked step, and a torn `rollback done` repeats an idempotent rollback (`DeleteCollection` treats 404 as
  success, `RemoveObject` of a missing key is a no-op under S3 semantics (not checked in minio-go), and `DELETE` of missing rows is a no-op). Import mode over `rollback done` plus a
  fragment renames the file, fragment included, and never reads it again. The one exception is finding 3 (concurrent processes).
- **Q5 ids after resume.**
  - `runID` is derived from the manifest sum and the document, so a resumed `plan()` names the same rows.
  - `writeSQL` journals `Rows` in the `begin` entry before the transaction (`importer.go:1022`), and a resume over a begun phase reuses that entry. Resume re-writes `objects` begins (not `collection` or `sql`), and the duplicates are idempotent in rollback.
  - The phase-2 rows are deleted by own id, and `ingestion_task_log` by the import's own `task_id`. `finishedParse` always emits 5 events, so the `ingestion_task_log[task_id]` row is always present after commit, and resume's all-or-nothing check is sound.
- **Q6 resume Stat check** (`importer.go:849-861`). Only groups the journal never began are checked, before their `begin`. `NoSuchKey`
  or 404 counts as absent, and other errors abort. The size is bounded by production counts (read-only Qdrant `count`): TCM has 58,523
  vision points and 40,078 text points with `img_id` (upper bounds on distinct objects), Psychology 2,968 + 15,923, and music
  3,626 + 2,415. That is at most about 120k in-lab HEADs on a full resume, a few minutes. It is less than `verify`, which GETs every
  object in full, and the same per-object cost the done-group check already pays. Acceptable.
- **Q7 nothing the fix round broke.** The tests pass on the committed tree. No template contains a refused fragment
  (grep of the 15 + 1 templates). `readJournal` holds the journal in memory (the largest entry is the phase-2 `sql begin`, about
  1e5 inventory rows at most, tens of MB). `assertAbsent` still blocks a re-import on any task or log of a document, and the
  `absent` rows are never journaled or deleted.

## Tests touched

None modified. The working tree does not build at the moment (`internal/agent/tool/retrieval_nlp.go:489: undefined: errors`), an
uncommitted edit by a concurrent session. The package was therefore tested on the committed tree: `git archive b6a5cb904` into the
session scratchpad, then the same pinned builder command (`--network none`, source mounted read-only) with only the source path
changed. `go test ./internal/forkquery/labdata/ -count=1 -v`: 43 tests PASS, `ok ragflow/internal/forkquery/labdata 0.456s`.
Findings 1 and 2 each need new pins, listed in their Fix column, and the `TestImportRollbackLeavesANewerRunAlone` expectation
changes under finding 2.

## Verdict

**SHIP WITH FIXES.**

- **Export: not yet.** No current code path writes to production. The pinned read-only session cannot be silently replaced, the
  driver sends no statement of its own, and every template is a fixed `SELECT` with safe interpolation. But the guard, the declared
  barrier, still admits a `SELECT` that writes a production system table through a function that skips the read-only check (finding 1).
  By the standard `review_labdata.md` set for its finding 1, close it first. It is a small allow-list change plus pins. After that
  lands and its pins fail under mutation, the export may run.
- **Import: fix finding 2 (refuse rollback over lab activity) before the first import.** Otherwise the documented G8 recovery
  orphans runs and dead-ends the re-import. Findings 3 and 4 are Low: a lock is advisable, and the comment and report wording
  should be corrected.
