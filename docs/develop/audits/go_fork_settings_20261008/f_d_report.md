# Gate F slice F-d — storage, backfill, document snapshot, projections (report, 2026-10-10)

Plan: `gate_f_plan_v2.md` §F3, amended by `gate_f_plan_v2_1.md` (F2 partial, F14, parser ids),
`gate_f_plan_v2_2.md` (Backfill, Parser ids, Responses) and `gate_f_plan_v2_3.md`. Builds on F-c's ports
(`internal/forksettings`). Not committed; not reviewed by gpt-6.1-sol yet. The backfill was not run against the
lab: its effect was computed from a read-only dump (below).

## Outcome

- A fork-profile dataset is created with the fork's full create-time config in `fork_dataset_profile.parser_config`
  (was `{}`).
- Every write of that config has one DAO entry point, which holds the profile row `FOR UPDATE` (F17).
- Every document insert path writes a full `fork_document_config` snapshot in the insert's own transaction.
- A one-time backfill completes existing profiles and adds the missing document rows; a `system_settings` marker
  makes it run once (review fix round, below).
- The document list, upload and PATCH responses project the fork row for fork datasets.
- GET dataset adds `fork_profile` and `fork_parser_config`.
- L18 is amended.
- Results: 26 mutations, 26 killed. All touched packages plus `internal/service/...`, `internal/forkquery/...`,
  `internal/ingestion/...` and `internal/admin/...` pass. gofmt and vet are clean.

## What was done

| Item | Where | Notes |
|---|---|---|
| Create-time config | `forksettings.DatasetParserConfig` (`create.go`); `dataset.forkProfileParserConfig` + `CreateDataset` (`crud.go`) | Port of `create_with_name` (`knowledgebase_service.py:499-502`): `get_parser_config(method, requested)`, then `llm_id = tenant.llm_id` when neither `llm_id` nor `tenant_llm_id` is truthy (Python truthiness: `tenant_llm_id: 0` counts as unset). Method = `entity.LegacyParserID(parserID)` (Go stores `general`, the fork computes `naive`). It is computed **before** the create transaction, so `audio` (F-SET-11) refuses by name (code 102, text names F-SET-11) and no row is written. |
| Env | `forksettings.ProductionEnv()` | No other mechanism exists: `VISION_SPARSE_*` appears nowhere in the lab config, compose files or Go code (grep). `ProductionEnv` is the F12 lab setting (`sentence_transformers` / `naver/splade-v3-distilbert`). |
| F-e hand-off | `forkProfileParserConfig(parserID, requested, tenantLLMID)` | F-e swaps `requested` for the validator's create dump. Today it gets the create body's `parser_config` (after `NormalizeParserConfigPages`). Component-scoped keys (containing `:`) are left out: they belong to `knowledgebase.parser_config`. The body's `float64` values go through marshal + `DecodeConfig`, so the ports see `json.Number`. |
| Value model of stored configs | `forksettings.DecodeConfig` | Fork rows are read as raw text and decoded with `UseNumber`, so a stored `2.0` stays `2.0` on rewrite and a snapshot copies tokens exactly. `entity.JSONMap.Scan` (float64) is not used on the F-d paths. |
| Config writer (F17) | `ForkProfileDAO.UpdateConfig(ctx, db, kbID, apply)` | One transaction (a savepoint when `db` is a tx): `SELECT … FOR UPDATE` on the profile row, decode, `apply(tx, stored)`, store the full result. A result with equal JSON writes nothing. A missing profile is `errNoForkProfile` (unexported in the fix round: only `dao` uses it). `clause.Locking` is dropped by the SQLite dialect and rendered on MySQL. The pin reads the statement clause through a query callback, so it holds on SQLite. |
| Lock order | doc comments, L18 | `knowledgebase` row before profile row. `InsertDocument` bumps `doc_num` (kb row lock) and then reads the profile `FOR UPDATE`. F-e's update already locks the kb row first (`update.go:177`), so it can call `UpdateConfig` inside its tx without inverting the order. **Superseded by the fix round:** dataset delete and admin user delete took the fork rows before the kb row (review finding 1); every writer now follows document rows → kb row → profile → inventory → document configs (L18). **Fix round 9 (review_f_d_fix finding 1):** `ConnectorDAO.RebuildConnector` still deleted the document configs first; it now follows the order, and the sweep of every other writer is in `review_f_d_fix.md`. |
| Snapshot writer | `ForkProfileDAO.SnapshotDocumentConfig(ctx, tx, docID, kbID, override)` | Reads the profile under `FOR UPDATE`, so a concurrent config write is entirely before or entirely after the snapshot, and stores `forksettings.UploadSnapshot(config, override)`. No profile means no row. |
| `InsertDocument` | `document_crud.go` | New signature `InsertDocument(ctx, doc, forkOverride) (forkConfig, error)`. The snapshot is written in the same transaction as the document row and the `doc_num` bump, so a failed snapshot rolls back all three. It returns the snapshot; `doc.ParserConfig` stays the upstream column, which `insertSyncDocument` keeps using. |
| Insert paths | `document_upload.go` (local, empty, web), `file2document.go` (`convertFiles`), `sync_document.go` (`insertSyncDocument`) | All five call `InsertDocument`. Only the local upload passes an override: the handler's allow-listed `table_column_mode` / `table_column_roles`, unchanged. Rollbacks (`rollbackAddFileFromKBError`, `rollbackSyncInsert`) already delete the fork row (`deleteDocRecordWithCounters`). |
| Backfill | `migrateForkSettingsBackfill` (`migration.go`), called from `InitDB` after AutoMigrate (`database.go`) | See "Backfill" below. |
| Projections | `DocumentService.ForkDocumentConfigs`; `handler.projectForkDocumentList`; PATCH handler; `docToRawMap(doc, forkConfig)`; `GetDataset` | See "Responses" below. |
| `turn2jsonschema` on the list | `forksettings.ProjectListedMetadata` | `document_api.py:936-937`: only a truthy `metadata` is replaced, on the fork row only. |
| Entity comments | `entity/fork_profile.go` | The marker is immutable and `parser_config` is writable through `UpdateConfig`. The document row is a full snapshot written at insert. |
| L18 | `docs/develop/go_lab_rebase_prompt.md` | Amended: writable fork config, immutable marker, full snapshot rows and their single creator, the `FOR UPDATE` rule with lock order, the backfill, parser-id boundaries, anchors and pins. One hunk; the rest of the file is untouched. |

### Fork insert paths (read-only, `/home/jo/rf/ragflow_p1`)

- Local upload: `document_api.py:742-753` keeps only `table_column_mode` and `table_column_roles` from the form's
  `parser_config` JSON. An empty result is `None`; malformed JSON is ignored.
- `file_service.py:591-595` merges them shallowly: `{**kb.parser_config, **override}`.
- `file_service.py:669` stores `copy.deepcopy(merged)`.
- Empty `:710`, web `:657` and file-manager link (`file2document_api.py:80`) store `kb.parser_config` unchanged.
- The connector sync calls `FileService.upload_document` without an override (`connector_service.py:571`).
- `DocumentService.insert` (`document_service.py:724-729`) does not touch `parser_config`.
- In the lab, "kb.parser_config" for a fork dataset is the profile row, so the snapshot is built from the profile and
  never from the component-scoped `merged` map that `UploadLocalDocuments` builds for the upstream column.

## Backfill (plan v2.2)

`migrateForkSettingsBackfill` runs only in the `--migrate` action: `InitDB(ctx, true)`, which `entrypoint-go.sh:158`
uses. **Fix round (review_f_d findings 2-5):** it runs once, guarded by the `system_settings` row
`fork_settings.backfill`; each dataset's transaction starts with the profile row `FOR UPDATE`; a stored text that is
not a JSON object and a profile deleted after the listing are skipped like the cases below; a server mode refuses to
start over fork profiles without the marker (**fix round 9, review_f_d_fix finding 2, operator option A:** over any
database without the marker, profiles or not; `--migrate` writes it on an empty database too). It runs **after** the AutoMigrate loop, because `RunMigrations` runs before AutoMigrate (`database.go:251-258`)
and the fork tables may not exist then. It is also a no-op when either fork table is missing (pinned).

For each profile, ordered by `kb_id`, one transaction does the following:
1. Read the dataset's `parser_id` / `tenant_id` and the tenant's `llm_id`. A missing tenant gives `""`.
2. `UpdateConfig` with `DatasetParserConfig(LegacyParserID(parser_id), stored, llm_id, ProductionEnv())`.
3. A snapshot for every document of the dataset whose id is not in `fork_document_config`.

Datasets that cannot be completed are skipped by name with a warning, and nothing is written for them:
- the profile has no knowledgebase row;
- the method has no fork defaults (`audio`) or is unknown;
- the stored config is not an object.

The rows are idempotent:
- defaults go under the stored values, so a full config is unchanged and is not rewritten (equal JSON);
- existing document rows are never touched.

Idempotence is not a fixed point for every config (review finding 2: `raptor: {}` stored as sent becomes
`use_raptor: true`, `llm_id: ""` is refilled), so the fix round makes the backfill run once instead.

`llm_id` reads the tenant's **current** default, as v2.2 records.

### Dry run against the lab (read-only)

Method:
1. `SELECT`s in `START TRANSACTION READ ONLY` with `SET SESSION TRANSACTION READ ONLY` against
   `ragflow-go-stack-mysql-go-1` (credentials read from `service_conf.go-lab.yaml`, never printed) dumped every
   profile, every fork document row and every fork-dataset document without a row as base64 (`scratchpad/fd/labdump.tsv`).
2. A scratch Go test (`scratchpad/fd/zz_dryrun_test.go`, run in the builder over a copied `internal/forksettings`)
   applied `DatasetParserConfig` and diffed key paths. Log: `scratchpad/fd/dryrun.log`.

The migration itself was not run, and nothing was written to the lab.

| Profiles | Tenant | Stored keys → after | What changes |
|---|---|---|---|
| Psychology `119fa2d4…` (imported) | `18ae692a` | 55 → 55 | **nothing** |
| music `fb3d6b9e…` (imported) | `18ae692a` | 56 → 56 | **one nested key added: `raptor.clustering_ratio = 0.5`** |
| 10 lab test datasets with `{}` (o1/o2/s1/s4/s7b/s8/diag/fork-profile-efcba80b) | `b6d5c4fe` | 0 → 27 | naive defaults + `llm_id = lab-chat-stub@chat-stub@OpenAI-API-Compatible` |
| 8 `gv-toc-*` datasets | `b6d5c4fe` | 6 → 30 | naive defaults under their 6 keys, incl. vision defaults (vision off) and `llm_id` |
| 6 `gv-o2-*` / `gv-jung` / `gv-smoke170` / `gv-toc-c` datasets | `b6d5c4fe` | 29 → 42 | non-vision naive defaults (raptor/graphrag sub-keys, chunking, `parent_child`, `children_delimiter ""`), `llm_id` |

- Every row was idempotent: a second application changed nothing.
- No key was removed or changed on any profile; every change is an addition.
- Document rows: the 36 imported documents (music 19, Psychology 17) and every other lab document already have rows.
  The backfill writes **3** new rows, all in the lab test dataset `fork-profile-efcba80b` (`59a5111b…`): two unparsed
  (progress −1 and 0) and one already parsed (chunk_num 3, progress 1). That parsed document gets a snapshot of the
  post-backfill config, which is lab test data.

**Verdict on the imported production rows: no change to a run's behaviour, so the backfill proceeds.** Only the
profile row (the run's `kb_parser_config`) changes; imported document rows are untouched. The one added key is
inert:
- `canonical_plan.py:387-391`: RAPTOR at parse time is gated only on the document config's `raptor.do_raptor`.
- `canonical_plan.py:156`: the chunking-config hash drops `raptor`.
- The sidecar's KB lookup stub (`canonical_plan.py:182-186`) serves `task_service.py:701`, which reads only the
  vision gate (`is_vision_enabled_for_doc`).
- The fork's own readers default a missing `clustering_ratio` to 0.5 (`rag/flow/compiler/compiler.py:440`,
  `task_handler.py:444`).
- No Go code digests `profile.ParserConfig` (grep of `internal/ingestion/forkrun`). The range digest comes from the
  sidecar's chunking config.
- For the lab test datasets with vision off, the added `vision_*` defaults reach `effective_vision_config` through
  the KB config, but every document there carries `enable_vision_rag: false`, the explicit opt-out that wins
  (`canonical_plan.py:306-319`).

### Lab-data rollback after the backfill (`internal/forkquery/labdata/importer.go`)

**Rollback still works and does not refuse:**
- `assertNoLabWork` (`importer.go:1237-1288`) refuses only on lab work in `ingestion_task`,
  `pipeline_operation_log`, `document` and `knowledgebase`. It does not compare the contents of `fork_dataset_profile`
  or `fork_document_config`.
- `rollback` (`:1188-1229`) deletes each journaled row by its journaled key (`deleteRows`: `kb_id` / `doc_id`),
  whatever the row holds.
- The backfill's change to music's profile row is therefore deleted with the row.
- The backfill creates no row for an imported document, so nothing is left that rollback does not know.
- `verify` (`:1175-1183`) counts rows and does not compare contents.

Consequence: a rollback followed by a re-import loses the backfill's completion of music's profile. **After the fix
round the next `--migrate` does not redo it** (the backfill has run once): the re-imported profile stays as production
stores it (without `raptor.clustering_ratio`, which the fork's readers default to 0.5), as F-SET-13 stores values as
sent.

## Responses (F14, F15, G-N2)

- **Document list** (`handler.ListDocuments` → `projectForkDocumentList`): one `ForkDocumentConfigs` lookup per page.
  - For a fork dataset, `parser_config` is the fork row, with `metadata` projected through `turn2jsonschema` when
    truthy.
  - `chunk_method` is `LegacyParserID(parser_id)` (`naive`); `parser_id` stays Go's (`general`). Choice: `parser_id`
    is not a fork response key.
  - The Go frontend reads `chunk_method`: `parsing-status-cell.tsx:90` already renders `naive` as `general`, and the
    Go `DocumentPipelineDialog` gets `naive` as its `parserId` (`change-parser-dialog.tsx:30`). Recorded as a
    frontend-gate item.
  - A lookup failure answers a server error (the list writes nothing). The PATCH, whose update has committed, logs
    a failed lookup and answers the unprojected document (fix round, finding 6).
  - The MCP retrieval's use of `mapDocumentListItem` (`mcp_retrieval.go:147`) is not projected.
- **Upload** (local, web, empty): `docToRawMap(doc, forkConfig)` answers the snapshot that `InsertDocument` returned,
  also with `return_raw_files`.
- **PATCH** (the shared response): `toUpdateDatasetDocumentResponse` lives in `document_dataset_update.go`, which
  another agent is editing (coordination note), so the projection is in the PATCH handler right after the service
  returns. The effect is the same for the route. Before F-e, PATCH still writes the upstream `document.parser_config`,
  so the projected fork row does not reflect a PATCH yet; F-e's write path changes that.
- **GET dataset**: `fork_profile` and `fork_parser_config` (decoded with `json.Number`) are added only when a profile
  exists. `parser_config` and `parser_id` are unchanged, so the Go settings page keeps working (F15).
- A fork-dataset document without a row is projected as `{}`. After the backfill none exists, and `InsertDocument`
  writes the row with the document. Pinned.

## Parser ids at the F-d boundaries

Every builtin id Go's registry accepts (`general`, `qa`, `manual`, `table`, `paper`, `book`, `laws`, `presentation`,
`picture`, `one`, `audio`, `email`, plus `knowledge_graph`, `builtin_registry.go:24-36`, `helpers.go:70-83`) maps
through `LegacyParserID` into the fork's `get_parser_config` table, except `audio` (named refusal, F-SET-11). A
qdrant create therefore refuses no other builtin id.


| Boundary | Id |
|---|---|
| Create → `DatasetParserConfig` | `LegacyParserID` (fork) |
| Backfill → `DatasetParserConfig` | `LegacyParserID` (fork) |
| Knowledgebase / document storage | unchanged (Go's canonical id, `BuiltinParserAliases`) |
| Document list `chunk_method` (fork datasets) | `LegacyParserID` |
| Document list / PATCH / upload `parser_id`, GET dataset `parser_id` | Go's id (unchanged) |
| Document PATCH write (`parser_id` under `parse_type`, `chunk_method`) on a fork document | Go's id (`BuiltinParserAliases`, fix round finding 8); the change check compares Go's ids |

## Deviations and choices

1. **Component-scoped create keys** are not stored in the fork config. The fork has no such keys; the lab's Go
   settings page sends them, and F-e refuses them on update.
2. **Request numbers at create** arrive as `float64` from gin, so a body `2.0` is stored as `2`. F-e's validator dump
   (`json.Number`) replaces this input.
3. **Audio at create** refuses with `ErrAudioDefaults` (code 102) before any write (v2.3 V22-4). Only the create path
   is in F-d.
4. **PATCH projection in the handler**, not in `toUpdateDatasetDocumentResponse` (file owned by concurrent work).
5. **Missing document row → `{}`** in responses (not the dataset config), so a missing row stays visible.
6. **Backfill skips** (orphan profile, `audio` / unknown method, non-object config) log and leave the dataset as it
   is. None exist in the lab today.
7. **The upload override's values** keep the handler's `json.Unmarshal` types (`float64`). The two admitted keys
   carry strings and objects in the fork UI.
8. **Edit method**: some edits were applied with Python string replacement from Bash (the `InsertDocument` rewrite
   and its callers, the handler projection and fake, the `crud.go` wiring, the migration, the L18 amendment), not
   with Edit/Write. Each was an exact, asserted single-occurrence replacement. The L18 change is one hunk (checked
   with `git diff`). gofmt, vet and the tests ran on the result.

## Tests (new pins)

- `internal/forksettings/create_test.go`:
  - `TestDatasetParserConfigFillsLLMIDOnlyWhenUnset`
  - `TestDatasetParserConfigIsIdempotent`
  - `TestUploadSnapshotShallowMergesOverride`
  - `TestDecodeConfigKeepsFloatTokens`
  - `TestProjectListedMetadata`
- `internal/dao/fork_settings_test.go`:
  - `TestUpdateConfigLocksTheProfileAndWritesTheFullConfig`
  - `TestSnapshotDocumentConfigWritesTheFullDatasetConfig`
  - `TestForkSettingsBackfill`: run twice, raw texts and `update_time` unchanged on the second run; covers `{}`,
    partial with `llm_id`, `tenant_llm_id`, `audio` and orphan profiles, a kept row and a non-fork document.
  - `TestForkSettingsBackfillWithoutForkTables`
  - `TestForkDocumentConfigHasOneCreator`: an AST scan of `internal/`. Only `dao/fork_profile.go` and
    `forkquery/labdata/importer.go` build a `ForkDocumentConfig` with fields, and no SQL string inserts into the table.
    Fix round 9 (review_f_d_fix finding 4): slices, arrays and maps of the entity or its pointer (literals with elided
    element types, `make`, `new`, `var` and `:=` variables) count as creators too.
- `internal/service/document/fork_snapshot_test.go`:
  - `TestUploadsWriteTheForkSnapshot`
  - `TestInsertDocumentWritesNoDocumentWithoutItsSnapshot`
  - `TestForkDocumentConfigsForResponses`
- `internal/service/dataset/fork_settings_test.go`:
  - `TestCreateDatasetStoresTheForksFullConfig`
  - `TestForkProfileParserConfigLeavesUpstreamKeysOut`
  - `TestCreateDatasetRefusesAudioBeforeWriting`
  - `TestGetDatasetAddsTheForkConfig`
- `internal/handler/document_test.go`:
  - `TestListDocumentsProjectsForkDocumentConfigs`
  - `TestUpdateDatasetDocumentProjectsTheForkRow`

```
scratchpad/builder-test.sh ./internal/dao/... ./internal/forksettings/... ./internal/handler/... ./internal/service/... ./internal/entity/... -count=1
  → ok dao 4.073s; ok forksettings 0.871s; ok forksettings/validate; ok handler 1.671s; ok service 8.578s;
    ok service/chunk|dataset 4.910s|document 16.833s|file|graph|nav|nlp|wikisearch; ok entity; ok entity/models (fd/run4.log)
scratchpad/builder-test.sh ./internal/forkquery/... ./internal/ingestion/... ./internal/admin/... -count=1
  → ok forkquery, forkquery/labdata, forkquery/route, forkquery/worker; ok every ingestion package
    (incl. forkrun, forkindex, service, task, testutil); ok admin (fd/run5.log)
scratchpad/fd/builder-fmtvet-fd.sh (gofmt -l + go vet on forksettings, dao, service/document, service/dataset, handler, entity)
  → gofmt-exit=0 (no file listed), vet-exit=0 (fd/vet1.log)
scratchpad/fd/builder-vetall.sh (go vet ./cmd/... ./internal/..., compiles every package and its tests)
  → no compile error; two vet findings in files this slice does not touch (internal/parser/parser/paddleocr.go:453
    discarded cancel; internal/service/nlp/synonym_test.go:261 lock copy) (fd/vetall.log)
scratchpad/builder-test.sh ./internal/syncer/... ./internal/router/... ./internal/server/... -count=1
  → ok syncer, syncer/connector, router, server, server/config (fd/run6.log)
scratchpad/builder-test.sh ./internal/handler/... -count=1 (after renaming the fake's field to patchResp)
  → ok handler 1.226s (fd/run7.log)
```

The runs read the working tree, which also holds another agent's concurrent edits (`document_dataset_update.go`,
`service/chat*.go`, `ingestion/testutil`, new `*_r7_test.go` / `chat_duplicate_ids_test.go`). All of them passed in
these runs.

## Mutation table

Each mutant was a scratch copy of one file, mounted read-only over `/src/<file>` in the builder
(`scratchpad/fd/builder-test-mut.sh`, `MUT_MOUNT`). The live tree was never changed. Runner:
`scratchpad/fd/fd_mutate.py`; logs: `scratchpad/fd-mut/D*.log`; results: `fd-mut/results.jsonl`.

| # | File | Mutation | Result (killing tests) |
|---|---|---|---|
| D01 | forksettings/create.go | `llm_id` filled despite a truthy `tenant_llm_id` | KILLED (`TestDatasetParserConfigFillsLLMIDOnlyWhenUnset`) |
| D02 | forksettings/create.go | upload override deep-merged instead of `{**kb, **o}` | KILLED (`TestUploadSnapshotShallowMergesOverride`) |
| D03 | forksettings/create.go | stored config decoded without `UseNumber` | KILLED (`TestDecodeConfigKeepsFloatTokens`) |
| D04 | dao/fork_profile.go | profile read without `FOR UPDATE` | KILLED (`TestUpdateConfig…`, `TestSnapshotDocumentConfig…`) |
| D05 | dao/fork_profile.go | an unchanged config is rewritten | KILLED (`TestUpdateConfig…`, `TestForkSettingsBackfill`); first variant did not compile, rewritten |
| D06 | dao/fork_profile.go | snapshot ignores the upload override | KILLED (`TestSnapshotDocumentConfig…`) |
| D07 | service/document/document_crud.go | snapshot failure does not roll the insert back | KILLED (`TestInsertDocumentWritesNoDocumentWithoutItsSnapshot`); first variant did not compile, rewritten |
| D08 | service/document/document_upload.go | local upload passes no override | KILLED (`TestUploadsWriteTheForkSnapshot`) |
| D09 | service/document/document_upload.go | upload response not projected | KILLED (`TestUploadsWriteTheForkSnapshot`) |
| D10 | dao/migration.go | backfill writes no missing document rows | KILLED (`TestForkSettingsBackfill`) |
| D11 | dao/migration.go | backfill targets documents that already have rows | KILLED (`TestForkSettingsBackfill`) |
| D12 | dao/migration.go | backfill passes Go's `general` to the port | KILLED (`TestForkSettingsBackfill`) |
| D13 | dao/migration.go | an uncompletable dataset fails the migration | KILLED (`TestForkSettingsBackfill`) |
| D14 | dao/migration.go | tenant's `llm_id` not used | KILLED (`TestForkSettingsBackfill`) |
| D15 | service/dataset/crud.go | component-scoped keys reach the fork config | KILLED (`TestForkProfileParserConfigLeavesUpstreamKeysOut`) |
| D16 | service/dataset/crud.go | create stores `{}` (the pre-F-d behaviour) | KILLED (`TestCreateDatasetStoresTheForksFullConfig`); first variant did not compile, rewritten |
| D17 | service/dataset/crud.go | create does not translate the parser id | KILLED (`TestCreateDatasetStoresTheForksFullConfig`, `TestCreateDataset_QdrantEngineWritesForkProfile`) |
| D18 | service/dataset/crud.go | `audio` refusal swallowed (empty config stored) | KILLED (`TestCreateDatasetRefusesAudioBeforeWriting`) |
| D19 | service/dataset/crud.go | GET dataset without `fork_parser_config` | KILLED (`TestGetDatasetAddsTheForkConfig`) |
| D20 | handler/document.go | list `metadata` not projected | KILLED (`TestListDocumentsProjectsForkDocumentConfigs`) |
| D21 | handler/document.go | list `chunk_method` not translated | KILLED (same) |
| D22 | handler/document.go | list projection error ignored | KILLED (same) |
| D23 | handler/document.go | PATCH response not projected | KILLED (`TestUpdateDatasetDocumentProjectsTheForkRow`) |
| D24 | service/document/document_crud.go | a document without a row is absent, not `{}` | KILLED (`TestForkDocumentConfigsForResponses`) |
| D25 | forksettings/metadata.go | falsy `metadata` projected | KILLED (`TestProjectListedMetadata`) |
| D26 | service/document/document_crud.go | a second creator of partial rows added | KILLED (`TestForkDocumentConfigHasOneCreator`) |

26 mutants, 26 killed. D05, D07 and D16 were killed after rewriting a first variant that did not compile. After the
run, the handler fake's field `updateDatasetDocumentResp` was renamed `patchResp`. The rename does not change
behaviour, and the handler tests were re-run.

## Files

- New:
  - `internal/forksettings/create.go`
  - `internal/forksettings/create_test.go`
  - `internal/dao/fork_settings_test.go`
  - `internal/service/document/fork_snapshot_test.go`
  - `internal/service/dataset/fork_settings_test.go`
  - this report
- Changed:
  - `internal/forksettings/metadata.go`
  - `internal/dao/fork_profile.go`
  - `internal/dao/migration.go`
  - `internal/dao/database.go`
  - `internal/entity/fork_profile.go`
  - `internal/service/dataset/crud.go`
  - `internal/service/document/document_crud.go`
  - `internal/service/document/document_upload.go`
  - `internal/service/document/file2document.go`
  - `internal/service/document/sync_document.go`
  - `internal/handler/document.go`
  - `internal/handler/document_test.go` (fake + two tests)
  - `docs/develop/go_lab_rebase_prompt.md` (L18 only)

## Not verified / open

- **MySQL**: the `FOR UPDATE` rendering, the `NOT IN (subquery)` backfill query and `UpdateConfig`'s savepoint
  nesting ran on SQLite only. (Fix round: the upload-vs-dataset-delete lock order has an integration-tier MySQL pin on
  a throwaway server, whose rendezvous counts only its own database's knowledgebase lock waits since fix round 9;
  the backfill queries and the savepoint still have none.) The lock pin reads the statement clause, not MySQL's lock. An integration-tier test
  against the lab MySQL is open (no lab writes were allowed in this slice).
- **The backfill has not run on the lab.** `docker/entrypoint-go.sh:146-199` runs `--migrate` before any Go server
  mode boots, but the lab launcher `docker/compose.go-app.yml` does not use it: its image's entrypoint is the
  server binary and its three services run `--api`, `--ingestor` and `--admin` directly (corrected in fix round 9,
  after review_f_d_fix's note). Every lab server mode therefore refuses to start until a one-off `--migrate` of this
  build runs, with the effect computed above. Back up the lab MySQL first, per the ledger.
- **F-e**:
  - feed the validator's create dump into `forkProfileParserConfig`;
  - route writes through `UpdateConfig` (kb row locked first);
  - the PATCH write into the fork row, which merges only into an existing row;
  - the "echo `naive` against stored `general` is no change" pin.
- **F-f**: `vision_settings` reconciliation and propagation inside `UpdateConfig`'s transaction.
- **Frontend gate**: the Go document dialog receives `chunk_method: naive` and the fork `parser_config` for fork
  datasets.
- **Upload paths not covered by a unit pin**: `convertFiles` and `insertSyncDocument` reach the snapshot through
  the same `InsertDocument` call; the compiler enforces the signature, but neither path has its own pin. (Fix round:
  both pinned by `TestLinkAndSyncInsertsWriteTheForkSnapshot`; the web upload still has none, its fetch goes through
  the SSRF-safe client.)
- **Review**: no gpt-6.1-sol review of this slice yet (route: `codex-code-reviewer`).
