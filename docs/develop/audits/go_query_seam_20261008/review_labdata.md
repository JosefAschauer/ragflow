# Review: lab test-data export/import tool `internal/forkquery/labdata/` (uncommitted, 2026-10-09)

Reviewer: codex gpt-6.1-sol (profile: default). Read-only `codex exec -s read-only`, exit 0, seven findings, log
`/tmp/ragflow-go-codex-review-labdata-85e652c2.out` (no `apply_patch`). `git status` before and after the run differs
only in `internal/agent/tool/{dataset_navigation,retrieval_nlp}_test.go`, which concurrent sessions modified; the
Codex sandbox was read-only. Claude checked every claim against the code and the pinned dependencies, ran read-only
probes (production `SELECT`, Qdrant `GET`/`count`/`scroll`, `docker inspect`; on the lab, `SELECT` and `docker inspect`),
re-rated findings 1 (Codex Critical -> High), 2 (Codex High -> Medium), 3 (Codex High -> Medium), 4 (Codex High -> Low),
5 (Codex Medium -> Low), 6 (Codex High -> Low) and 7 (Codex Medium -> Low), and added the probes listed under "Verified
clean". Claude's findings 1, 2, 3, 4, 5, 6 and 7 are Codex #1, #4, #5, #2, #3, #6 and #7. Nothing was exported or imported. Nothing else in the tree was edited.

Scope: the untracked package `internal/forkquery/labdata/` (all 23 files, captured as
`/tmp/ragflow-go-review-labdata.patch`, 6,669 lines). Checked against `labdata_implementation_report.md` (§§1-7, including the
run commands in §4), `lab_test_data_import_plan_v2.md`, `lab_test_data_import_plan_v2_1.md` (G1-G9),
`review_lab_test_data_import_plan.md` (F1-F11) and `review_lab_test_data_import_plan_v2.md` (G1-G9). Also read:
`build.sh` (`--test-manual`, `run_go_tests_tagged`), go-sql-driver v1.7.0 `connection.go` (`handleParams`), minio-go
v7.0.99 (`bucket-cache.go`, `api-get-options.go`, `api-stat.go`), `internal/forkquery/route/models.go`
(`providerInstance`, `buildConfig`), `internal/ingestion/service/fork_document.go` (purge sweep),
`internal/service/document/document_parse.go`, `internal/ingestion/forkrun/runner.go`,
`internal/service/ingestion_task_service.go` (`ensureRunIdentity`, `insertEvent`),
`internal/ingestion/task/pipeline_executor.go` (`recordPipelineLog`), `internal/dao/fork_profile.go` and the lab entities.

## Findings

| # | Severity | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|
| 1 | High | `internal/forkquery/labdata/guard.go:32-41` (`SelectGuard` keyword split); the ledger re-check uses the same function (`ledger.go:107-108`) | The INTO/OUTFILE/DUMPFILE check splits words only on space, `\n`, `\t`, `\r`, `(`, `)` and `,`. A keyword joined to a quote, a backtick, `\v` or `\f` is not a separate word, so `SELECT 'x'INTO OUTFILE'/var/lib/mysql-files/f'` passes the guard. It contains no `;`, `--`, `/*` or `#`, and the check splits it into `SELECT`, `'X'INTO`, `OUTFILE'/VAR/…'`. MySQL's lexer does split a literal from a keyword joined to it (lab probe: `SELECT 'x'AS y` returns `x`, `… WHERE 'a'IN('a')` returns `1`). Production runs MySQL 8.4.5 with `secure_file_priv = /var/lib/mysql-files/`, and the export connects as `root`, which has FILE, so such a statement writes a file on the production server. A read-only transaction does not stop file output. The ledger check at the end of the export and again at import calls `SelectGuard` and admits the same statement. **This is not a live path today.** Every statement is a fixed template. Each interpolated value goes through `sqlString` (quotes and backslashes doubled; production `sql_mode` has no `NO_BACKSLASH_ESCAPES`) or `sqlIDList`, which requires 32-hex ids, so neither production data nor configuration can produce the statement. Still, the guard is the declared barrier against a template mistake, and `TestSelectGuardAdmitsOnlyPlainSelects` (`guard_test.go:16-18`, `:31`) pins only space-separated `INTO` forms. | Refuse any statement whose upper-cased text contains `INTO`, `OUTFILE` or `DUMPFILE` as a substring. None of the exporter's statements contains any of them (checked: table and column names, `information_schema` is not queried). Alternatively, split words on every non-identifier byte (`[^A-Z0-9_$]`). Add pins `SELECT 'x'INTO OUTFILE'/f'`, ``SELECT 1 INTO`x` ``, `"SELECT 1 INTO\vOUTFILE '/f'"` and a `DUMPFILE` variant to `TestSelectGuardAdmitsOnlyPlainSelects` and `TestCheckLedgerFileAdmitsOnlyProductionReads`, then mutation-test them. | FIXED (`TestSelectGuardAdmitsOnlyPlainSelects`, `TestCheckLedgerFileAdmitsOnlyProductionReads`; substring refusal, report "Fix round"). Was VERIFIED (code; lexer behaviour by lab probe; `secure_file_priv` by production `SELECT`). Codex: Critical; Claude rates High because no template or production value reaches it |
| 2 | Medium | `internal/forkquery/labdata/export.go:168-178` (`run`: `selectScope` before the first `snapshot`), `:216` and `:234` (cached rows), `:321-324` and `:626-631` (the cache is what is exported) | The `knowledgebase` and `document` rows that are exported (`SELECT *`) are read in `selectScope`, before the "before" snapshot. Nothing compares them with the snapshot. Scenario: a selected document is reset or re-parsed after `selectScope` reads it (`run = '3'`, progress 1) and before `snapshot` reads `document`. Both snapshots then hold the new state and agree, and the counts are taken after the change on both sides. The export ships the stale row (run 3, progress 1) with the new store contents (for a reset, zero text points). The importer accepts it: `mapDocument` asserts run 3 and progress 1 on the stale row, then writes a COMPLETED record with `chunk_num` 0. The window is short (the two reads are consecutive statements, under a second), but nothing reports it. | After the before snapshot, check that each cached document row's `run`, `progress`, `chunk_num` and `update_time` and each cached knowledgebase row's `update_time` equal `before`. Or re-read the rows in `exportTables`, compare them with `before`, and abort on a difference. Pin with a `compareSnapshots`-style test fed a stale cached row. | FIXED (`TestCheckCachedRows`, `TestLoadExportRefusesWithoutProof`; checked at export and at import; the `Exporter.run` call site has no unit pin). Was VERIFIED (code path; interleaving not run). Codex: High; Claude rates Medium (very short window; the result is a wrong lab copy, not lab or production damage) |
| 3 | Medium | `internal/forkquery/labdata/importer.go:139-159` (`readJournal`), with `:170-185` (`write`) and `:97-123` (`openJournal`) | One undecodable line fails the whole journal, and resume and rollback both need the journal to parse. A torn last line therefore blocks every recovery mode until the journal is fixed by hand. A torn line is realistic for one entry. The phase-2 `sql begin` line lists every inventory row, which is several MB to tens of MB for TCM (report §7.7). On Linux, a fatal signal such as the container's OOM kill (`--memory 12g`) or `docker kill` can end a large `write(2)` part-way, and so can ENOSPC on the state directory. Removing the torn line is always safe: a `begin` is synced before its write starts, so a torn `begin` means the write never started, and a torn `done` only repeats a step. But neither the code nor report §4.4 says so. | In `readJournal`, ignore an undecodable final line that has no trailing `\n` (log it). In `openJournal`, truncate it before appending. Pin both with a journal whose last line is cut in half (`resume` continues, `rollback` undoes the earlier begins). Or document the hand repair in report §4.4. | FIXED (`TestImportRecoversFromATornJournalLine`). Was VERIFIED (code). Codex: High; Claude rates Medium (recoverable by deleting one line; no data is lost) |
| 4 | Low | `internal/forkquery/labdata/guard.go:42-44`; `guard.go:15-17` doc comment | The locking-read check matches only the exact strings `FOR UPDATE`, `FOR SHARE` and `LOCK IN SHARE MODE`. `FOR\nUPDATE` and `FOR  UPDATE` pass. Functions with side effects outside the tables also pass: `GET_LOCK` holds a named lock for the life of the one production connection, and `SLEEP` stalls the exporter. None of these writes data, and no template emits them. | Collapse whitespace before the locking check (or match `FOR\s+(UPDATE\|SHARE)` and `LOCK\s+IN\s+SHARE\s+MODE`). Refuse `GET_LOCK`, `RELEASE_LOCK`, `SLEEP`, `BENCHMARK` and `LOAD_FILE` as substrings. Add them to `TestSelectGuardAdmitsOnlyPlainSelects`. | FIXED (`TestSelectGuardAdmitsOnlyPlainSelects`, `TestCheckLedgerFileAdmitsOnlyProductionReads`; also `RELEASE_ALL_LOCKS`, `IS_FREE_LOCK`, `IS_USED_LOCK`). Was VERIFIED (code). Codex: High; Claude rates Low (no write, no reachable template) |
| 5 | Low | `internal/forkquery/labdata/prodmysql.go:39`; claim at `guard.go:11-13` and `doc.go:7-10` | `cfg.Params = {"charset": "utf8mb4"}` makes go-sql-driver v1.7.0 send `SET NAMES utf8mb4` on connect (`connection.go:49-66`, `handleParams`). That happens before the ledgered `SET SESSION TRANSACTION READ ONLY`. It changes session state only, not stored data. However, the ledger does not record it, which contradicts "the only non-SELECT statement the production MySQL connection ever runs" and G9's "only these appear". | Drop the param: MySQL 8.4's default `character_set_client` is `utf8mb4`, and the driver negotiates the collation in the handshake. Or record a `session` ledger entry for it and admit exactly that text in `AdmitProduction`. | FIXED (`TestProdMySQLConfigSendsNoStatement`; param removed, handshake collation per driver v1.7.0 source, utf8mb4 checked on the session by the ledgered `sessionCheck` SELECT). Was VERIFIED (pinned driver source). Codex: Medium; Claude rates Low (session statement) |
| 6 | Low | `internal/forkquery/labdata/importer.go:339` (resume skips `assertAbsent`), `:802-821` (`writeObjects`) | On resume, an object group that was never begun is uploaded without checking whether its keys already exist. If something else had written one of those keys, resume would overwrite it and a later rollback would delete it. The collection path refuses this case (`:845-847`). Codex's scenario cannot occur here. The keys sit under production dataset ids (`<kb_id>/…` in `ragflow-go`), and no lab row names those datasets until phase 1. Phase 1 is written after every object group (`write`, `:749-784`), so nothing in the lab can write those keys between import and resume. | Optional: in `writeObjects`, when `!began`, `Stat` each key of the group and refuse an existing one, as `writeCollection` does. | FIXED (`TestImportResumeChecksObjectGroupsItNeverBegan`; resume only, the first import keeps `assertAbsent`). Was VERIFIED (code; the overwrite needs a writer that does not exist in the lab). Codex: High |
| 7 | Low | `internal/forkquery/labdata/importer.go:629-644` (phase-2 `Where` by `document_id`), `:1108-1113` (rollback deletes by the journaled `Where`) | Rollback deletes `ingestion_task` and `pipeline_operation_log` rows by `document_id`, and `ingestion_task_log` rows only by the import's own task id. After a lab re-parse of an imported document, rollback also deletes the newer task and log rows, leaves that task's event rows orphaned, and would delete a RUNNING task under the ingestor. Report §7.1 and the import report's G8 note give rollback and re-import as the recovery after such a re-parse, so this path is the documented one. The orphaned rows reference a deleted task. They do not block a re-import, whose absence check covers only the import's own task id. | Keep `document_id` for the absence check, because `ingestion_task` is unique per document. For rollback, journal and delete by the fixed ids (`runID("ingestion_task", doc)`, `runID("pipeline_operation_log", doc)`), and delete `ingestion_task_log` rows by `pipeline_log_id` of the document's logs. Or refuse rollback while a non-import task exists for an imported document. | FIXED (`TestImportRollbackLeavesANewerRunAlone`; rows by own ids, `document_id` kept for the absence check only; refusing rollback under a newer task left to the main session). Was VERIFIED (code). Codex: Medium |

## Verified clean

- **Production MySQL route.** `ProdMySQL` pins one `sql.Conn` (`prodmysql.go:45-52`). A dropped connection returns an
  error and is never replaced by a fresh session that is not read-only. `@@session.transaction_read_only = 1` is checked
  through the guard (`:61-69`). Every statement is a template. Each interpolated value is `sqlString` or a hex-checked
  `sqlIDList`. Production `sql_mode` (probe:
  `ONLY_FULL_GROUP_BY,STRICT_TRANS_TABLES,NO_ZERO_IN_DATE,NO_ZERO_DATE,ERROR_FOR_DIVISION_BY_ZERO,NO_ENGINE_SUBSTITUTION`) has no
  `NO_BACKSLASH_ESCAPES`, so doubling backslashes and quotes is correct. No table the export reads with `SELECT *`
  holds a credential column (production `information_schema` probe of `tenant`, `tenant_model_provider`, `tenant_model`,
  `system_settings`, `user_tenant`, `file`, `file2document`, `document`, `knowledgebase`). The export never selects
  `tenant_model_instance.api_key`, `user.password` or `user.access_token`, and the column maps refuse them if present.
- **Qdrant transport.** `qdrantRoute` admits only `[A-Za-z0-9_-]` collection names, so `%`, `.`, `/` and `..` are refused.
  The method comparison is exact. Query strings are refused. A redirect hop goes back through `guardedTransport`. The
  production client cannot send `PUT`, `DELETE` or `/index`, so it cannot create an index, write points or take a
  snapshot. Production Qdrant answers unauthenticated reads (probe).
- **MinIO transport.** `Region` is set, so `getBucketLocation` returns before any request (minio-go
  `bucket-cache.go:48-50`). `GetObject` and `StatObject` with empty options add no query (`api-get-options.go:185-203`).
  `PutObject`, `RemoveObject` and listing are refused by method or route. The guard sees the escaped path, so `%3F` in
  a key is not read as a query string.
- **Run commands (report §4).**
  - `build.sh --test-manual -run … ./internal/forkquery/labdata/` forwards the `-run` filter and the single package to
    `go test` (`build.sh:1157-1163`, `:956-973`). No other manual test runs.
  - The transitive imports' `init()` functions only register components. No package-level initializer opens a network
    client (grep of `internal/`).
  - `docker exec … printenv VAR > file` writes only on the host. The env names exist (names only: `MYSQL_ROOT_PASSWORD`;
    `MINIO_ROOT_USER`, `MINIO_ROOT_PASSWORD`). `$P` is created under `umask 077` and mounted read-only.
  - `prod()` fails closed: an empty IP fails `net.ParseIP` in `Verify`.
  - Lab measurements match report §4.3: MySQL `172.20.0.3`/`2b54f3d780c3`/`mysql-go`, Qdrant `172.20.0.2`, MinIO
    `172.20.0.6`/`minio-go`, API `172.20.0.7` with alias `ragflow-api`. The network `ragflow-go-lab_qdrant-go-private`
    is `internal=true`. The lab config uses bucket `ragflow-go`, no prefix, MySQL user `golab`, and Qdrant without an
    API key.
- **Credentials.** Secrets are read from files and live only in the driver configs. No error path formats a DSN or
  a secret, and `t.Logf` lines carry no secret.
- **Positive lab proof.**
  - All three lab clients dial through `peerDial`: Qdrant and MinIO through `LabTransport`, a fresh `http.Transport`
    with no `Proxy`, passed to minio-go as `Options.Transport`; MySQL through the `labpeer` driver network, which every
    pooled gorm connection uses.
  - The lab is proven before any write and in every mode: `ProveMySQL` (database + `@@hostname`), Qdrant `GET`, and
    TCP proofs for MinIO and the API.
  - `LAB_IMPORT_CONFIRM` is checked in `loadExport` before `connect`.
- **Ordering and journal.** The absence check runs before the journal opens. Writes run in the order objects,
  collections, points, phase 1, verify, phase 2 (COMPLETED records and inventory last). Phase ids are derived from the
  manifest and the document. Resume and rollback after a crash between a write and its `done` were traced for every
  step kind; only the torn-line case (finding 3) is missing. The ingestor's purge sweep (`fork_document.go`,
  `forkPurgeCandidates`) joins on `task` rows, which the copy has none of, so it never purges imported documents.
- **Selection (production probes, read-only).**
  - Text points carrying `doc_id` and TCM visual-graph rows do not overlap: `count` of `visual_graph_kwd` non-empty
    plus `doc_id` non-empty is 0.
  - Every TCM visual-graph row carries `source_id`: rows with an empty `source_id` = 0 of 345,404.
  - Vision payloads carry `img_id = <kb_id>-<key>`.
  - Thumbnails are bare keys (`thumbnail_<doc_id>.png`), so `ThumbnailRef` uses the fork's address.
  - The parsed counts are 17/56/19, with progress 1 for all.
- **Column maps.** Every production column of `document` and `knowledgebase` is mapped or dropped (probe).
  `system_settings` `qdrant.text_lexical_migration.ragflow_18ae692a…` exists (`one()` will find it). The lab
  `document` has no `run` column. For the copied datasets, GORM `default:` tags change nothing: the zero-valued
  fields equal the defaults (similarity 0.2/0.3, pagerank 0). The finished-parse records match the lab's own completed
  fork runs (lab probe: events 1/1/0/0/2, `pipeline_title` `general`, `run_count` 1, `pipeline_id` NULL,
  `progress_msg` NULL).
- **Model rows.** `vision_retrieval_id = jinaai/jina-embeddings-v4@default@HuggingFace` resolves through
  `providerInstance` (`route/models.go:275-357`) to row `2c388462` (copied), and `tenant_embd_id` resolves through
  `byID` to the same row. The `___HuggingFace` row `2c388408` is reached only through the legacy `tenant_llm` path, so
  it is not needed. Psychology's `embd_id` is a hex id; it is copied verbatim, as the fork resolves it.
- **G4 digest and Cosine re-normalization (report §7.2).** Evidence from a read-only scroll (20 text `dense` 2048-d
  vectors; 562 `vision_late`/`vision_dense` 128-d rows from music), measuring how far |v|² is from 1 in float32:
  - Sequential summation: vision max 6.0e-7 (none over Qdrant's 1e-6); text max 1.6e-6 (4 of 20 over).
  - An 8-lane × 4-accumulator FMA simulation of Qdrant's AVX path: vision max 2.4e-7, text max 1.2e-7 (none over).
  - Which path Qdrant takes depends on its SIMD dispatch, which was not checked. SUSPECTED low risk. A mismatch fails
    loudly in `verify` before phase 2, and rollback is available.

## Report open questions checked

- §7.1 (G8): confirmed. `StartParseDocuments` purges first (`document_parse.go:91-95` → `clearDocumentParseResults` →
  `forkGuard.Purge`, `:151-156`). The sidecar's refusal comes later (`canonical_plan.py:393-394`, `runner.go:241-246`).
  The plan's G8 claim is false. Closing it needs a lab code change outside this package. The recovery the report
  gives runs into finding 7.
- §7.2: see "Verified clean", G4.
- §§7.3-7.6 and 7.8 are decisions for the main session, not defects.

## Tests touched

None modified. `builder-test.sh ./internal/forkquery/labdata/ -count=1`: `ok ragflow/internal/forkquery/labdata
0.340s` (pinned builder, `--network none`). Not covered by unit tests: the real minio-go client through
`guardedTransport` (`NewProdObjectStore`; checked against the minio-go source above), and `connect()` (report §6).
Findings 1-4 each need a pin that fails under mutation.

## Verdict

**SHIP WITH FIXES.** No path in the current code sends a write to production. The guard bypass in finding 1 cannot
be reached from the templates or from data, but it must be closed and pinned before the export runs, because the
guard and the ledger re-check are the stated barrier. Fix finding 2 before the export. An export made before that fix
can still be checked: the manifest carries `snapshot_before` and `sql/document.json` carries the cached rows, so
`loadExport` can compare them and refuse, and no re-export is needed when they agree. Fix finding 3 before the import
(otherwise a torn journal blocks recovery), or record the hand repair.
Findings 4-7 are Low. The lab proof, absence check, ordering, selection and column maps hold, verified against the
code and against read-only probes of production and the lab.
