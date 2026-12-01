# RC-267 step 4 in the lab: enumeration (2026-12-01)

This is the enumeration that comes before any design or code (handover `handover_20261130f_lab_next.md`, Next 1). It
contains no design. Every row cites the file and line it was read from, or the command that produced it. Rows marked
INFERRED were not traced end to end.

## 0. Pins and hard facts

- Prod reference: ragflow_p1 `108911185` (step-4 merge `781ac44d0`, first parent `5d94e1a25`). `git diff --stat
  108911185 052fff38f` touches only four docs (`handover_rc144_design_20261118.md`, `rc357_design_20261130.md`,
  `rc357_enumeration_20261130.md`, `vision_rag_phase1_audit.md`). The pin holds.
- Prod's RC-357 implementation is still pending (operator decisions D2, D3 and D2a of 2026-12-01; prod next:
  implementation plan). It will move the same settings code (`_vision_save_decision`, `set_vision_quantization`) and
  `VISION_DATASET_DEFAULTED_KEYS` (D5). The lab design must expect a second vendor delta on `dataset_api_service.py`
  and `vision_rag.py`.
- Golden v2 (`test/unit_test/rag/utils/rc267_vision_collection_name_golden.json`, sha256 `afdcd4ef…a6249a` at
  `108911185`) is not vendored yet.
- Lab Go has no `vision_generation` and no name helper. The lab's existing fence is
  `fork_dataset_profile.settings_generation` plus the per-collection settings record `fork_dataset_profile.vision_settings`
  (§4).

## 1. Prod step-4 files against the vendored bytes

This section was produced by a script, not by judgment: `hunkclass.py` here, run from the repository root over
`step4_files.txt` (`git diff --name-status 781ac44d0^1 781ac44d0`, 84 paths). Its output is in `hunkclass.out`. The
script reads `vision_sidecar/manifest.json` and compares each vendored file with the prod blobs at `5d94e1a25` and at
`781ac44d0`.

| Class | Files | Meaning |
|---|---|---|
| VENDORED = parent | 35 | The vendored bytes equal `5d94e1a25`, so the step-4 hunks apply byte-exactly |
| VENDORED, older base, no lab change | 13 | The base is `22bb64331` (9), `121177aa2` (3) or `488e7379c` (1). The prod drift from base to parent comes before step 4 |
| VENDORED with a `lab_change` | 5 | `dataset_api_service.py`, `task_executor.py`, `task_handler.py`, `vision_rag.py` and `test_task_executor.py`. The hunks must be re-applied on the lab bytes |
| NOT VENDORED | 31 | New scripts and tests, `knowledgebase_service.py`'s new tests, the golden and its test, docs |

Older-base production files whose step-4 hunks sit on un-vendored drift (base..parent lines added/removed):
`agent_api.py` (+5-1), `document_api.py` (+59-39), `document_api_service.py` (+68-19), `document_service.py`
(+117-30), `file_service.py` (+489-34), `knowledgebase_service.py` (+125-13), `search.py` (+63-29), `qdrant_conn.py`
(+12-0).

Clean-apply production files: `canvas_app.py`, `chunk_api.py`, `db_models.py` (+58), `memory_message_service.py`,
`storage_artifact_gc.py`, `task_service.py`, `vision_pipeline.py`, `artifact_enrichment.py`, `visual_graph.py`, and the
scripts `audit_vision_image_refs.py`, `backfill_vision_frames.py`, `backfill_vision_page_sizes.py` and
`backfill_vision_structural.py`.

Lab-change files: the drift between the base and the parent is only partly carried by the lab change. Each hunk must be
compared with the lab bytes: `dataset_api_service.py` (step 4 +221-179), `vision_rag.py` (+66-5), `task_executor.py`
(+48-4), `task_handler.py` (+23-2).

Not every vendored file runs in the lab (§3). A clean apply says nothing about whether the hunk is needed.

## 2. Go vision-collection name sites (production code)

Command: `git grep -n '_vision"' -- 'internal/*.go' 'cmd/*.go' ':!*_test.go'`, which returns 26 lines (re-run
2026-12-01; `wc -l`). Callers come from `codegraph callers`. Every builder hardcodes the generation-0 form or the legacy form.
Nothing recovers a `kb_id` from a name.

### 2a. Builders

| Site | Role | Lab fence on this path | With `_g{N}_vision` |
|---|---|---|---|
| `forkrun/runner.go:837` (`visionAttempt`) | BUILD the index attempt's vision name; sent to the forkindex gateway | tenant index lock + settings-generation re-check (`forkrun/sidecar.go:294-299`) | always gen 0 |
| `forkrun/enrich.go:198` (`PrepareEnrich`) | BUILD the enrichment attempt's name | `CollectionExists` (`enrich.go:297`) and `documentPointIDs` (`:312`) read it BEFORE the tenant lock (`:319`); then `enrich.go:327` generation check | always gen 0; a gN-only dataset's enrichment silently drops its vision part |
| `forkindex/visiongateway.go:57` (`initVision`) | MATCH exact gate: the name must be `Collection+"_"+KBID+"_vision"` | – | refuses (fail closed) |
| `forkindex/enrichment.go:170` | BUILD the read name (`visionReadName`), compared exactly | as enrich | refuses a gN read |
| `forkindex/visualgraph.go:187` (`initVisualGraph`) | BUILD the read set {per-dataset, legacy} | visual-graph lease + `visualgraph.go:190` check | refuses a gN read |
| `forkquery/registry.go:243,247` | BUILD the query scope keys (legacy, per-dataset) | none (read path) | gN unknown, so `RefusalCollection` (`forkquery/gateway.go:159`) |
| `forkquery/labdata/selection.go:27` | BUILD for lab-data export/import | operator tool | reads gen 0 (INFERRED) |
| `engine/qdrant/vision.go:232` (`DropVisionCollection`) | BUILD + DROP | settings route: tenant lock; also reached via `Client.DropDatasetVision` (`vision_lifecycle.go:196`) from dataset delete (`crud.go:602`) and user delete (`admin/user_delete.go:455,471`) | drops gen 0 only |
| `engine/qdrant/vision_lifecycle.go:14` (`VisionCollectionNames`), `:21` (`legacyCollectionName`) | BUILD per-dataset + legacy | depends on caller | gen 0 only |

### 2b. Consumers of the 2a helpers

- `service/dataset/fork_vision_settings.go:369` (`planForkVisionSteps`): `CollectionExists` on the gen-0 name
  (`:374`), `VisionCollectionState` (`:396`) and the legacy exists check (`:442`). These decide drop, quantize and wipe
  under the tenant lock.
- Consumers of the attempt's vision name (gen 0 from `runner.go:837`): `forkrun/sidecar.go:550` (`visionSettingsGate`:
  if the gen-0 collection is absent, the run's snapshot is recorded), `sidecar.go:596` (early settings check, absent
  means pass; it runs before the tenant hold, `:274-288`), `forkindex/gateway.go:340` (`initVision` trigger), `:899`
  (admission match), `:1343-1347` (VisionUpserted journal). `sidecar.go:425` (`collectionReady`, vision
  check `:444`; its result picks a shared or exclusive hold in `holdTenant`, `:407,412`).
- `engine/qdrant/vision_lifecycle.go:94-119` (`DeleteLegacyDocumentPoints`, `DeleteLegacyDatasetPoints`): legacy name
  only.
- Lab-data import and export: `forkquery/labdata/importer.go:1339` (rollback `DeleteCollection`). Cited by the reviewer,
  not re-read: `importer.go:971,993` (manifest-driven create and upsert) and `export.go:864` (absent-collection error, re-read).
- `engine/qdrant/vision_lifecycle.go:125,156,210` (`DeleteVisionDocumentPoints`, `VisionDocumentImageIDs`,
  `SetVisionDocAvailability`). Each skips when the collection is absent, so a gN-only dataset would be skipped
  silently.
- Callers (`git grep`, re-run 2026-12-01): `DeleteVisionDocumentPoints` and `VisionDocumentImageIDs` only from
  `EnginePurger.PurgeDocument` (`forkrun/purge.go:78`, uses `:104,129`). That is reached from the run's purge
  (`forkrun/runner.go:381`), the fork document service (`ingestion/service/fork_document.go:137,433`), the hold guard
  (`purge.go:493`) and user delete (`admin/user_delete.go:578`). `SetVisionDocAvailability` (`purge.go:286`) is called
  from `service/document/document_dataset_update.go:146,217` and `document_parse.go:1019`. `DeleteSparseVectorsByDataset`
  is called only from the settings route (`fork_vision_settings.go:497`).
- `forkrun/purge.go:27-29,278-301` wrappers; `DropDatasetVision` (`purge.go:293`) is called by
  `service/dataset/crud.go:602` (dataset delete, under `forkrun.GuardForkDocuments`, the documents' run leases,
  `crud.go:539-542`, not the tenant index lock; whether an empty document list acquires anything is not re-read) and `admin/user_delete.go:455,471`.
- `forkindex/state.go:260` and `forkindex/enrichment.go:311`: compensation deletes over `Collection` and
  `VisionCollection` (gen 0).

### 2c. Suffix-only predicates (any `_vision` counts as vision)

`engine/qdrant/connector.go:308,384,406,471,635,686`; `storage.go:206,391,510`; `query_advanced.go:22,47`;
`vision.go:69,193`; `forkquery/labdata/importer.go:1264`; `docengine.go:107` (`TextCollection` excludes `_vision`, so
gN is not text). They accept gN unchanged. `connector.go:26` admits `_` in names. The suffix tests cannot tell an owner
apart. Prod's parser requires a 32-character lowercase-hex id (golden v2 decision 1); Go has no parser.

### 2d. Tests

The Go `_test.go` fixtures use only gen-0 names (`engine/qdrant/*_test.go`, `forkquery/gateway_test.go`,
`forkindex/visiongateway_test.go`, `service/dataset/fork_vision_settings*_test.go`, `admin/user_delete_test.go`,
`forkrun/enrich_test.go`). `_g7` and `_g0` in `visiongateway_test.go` and `sidecar_test.go` are recorded-case keys, not
collection names. Not listed row by row: `labdata/importer.go` and `export.go` tests, and `forkquery/testdata/*.json`
(about 165 fixture hits).

## 3. Sidecar sites and the Go↔sidecar boundary

- The index, visual-graph and enrichment entry points receive only the text collection (`request["collection"] ==
  f"ragflow_{tenant}"`, `canonical_index.py:216`; `canonical_vg.py:96-97`; `canonical_enrich.py:300-301`).
  `canonical_answer` receives tenant and dataset ids, and its vendored turn derives the vision names itself (below). Vendored code DERIVES the vision
  name from the task's `tenant_id`/`kb_id` (`vision_rag.py:114-122`). Go derives the same name independently and its
  gateway compares them exactly (`visiongateway.go:57`, `forkindex/gateway.go:898-899`). A generation therefore has to
  reach both sides: the Go attempt and the vendored task dict (prod reads it with `task_vision_generation(task)`, U5).
- Vendored sites reachable from a canonical entry point (INFERRED from imports): `task_executor.py:1717` (create, prod
  N15), `:1822` (insert, N16) via `canonical_index.py:816`; `visual_graph.py:1921-1922` (N14) via
  `canonical_vg.py:455`; `artifact_enrichment.py:1767` (N18), `:1884` (N19) via canonical_enrich;
  `search.py:288,291` (N12), `:1291` (N13) via canonical_query; `vision_pipeline.py:3038` (N21,
  `_hydrate_group_members`) and `:5748` (N22, `_fetch_page_frames`) through `search.py`'s `_vision_collection_names`,
  called from vendored `dialog_service.py:2065,2399`, which `canonical_answer.py` imports and runs (`ANSWER_MODULES`
  `:46-50`, `run_turn` `:559`). The reviewer names `search.py:628,688,782,960` as further readers of the same builder
  (not re-read).
- Vendored but not live in the lab: N17 cleanup is a no-op under canonical_index (`canonical_index.py:493-509`,
  `keep_partial_index`); N20 `restitch_group_displays` (`artifact_enrichment.py:1546`) has only a test caller in the lab
  (a script in prod).
- Vendored sites not reached in the lab, because Go owns the route (INFERRED): `dataset_api_service.py:436,497,667,674`
  (N1-N3), `storage_artifact_gc.py:44` (N11), `document_service.py:67-276,808` (N4-N10; `canonical_abstain.py:312,341`
  imports `DocumentService`, reach unconfirmed), `scripts/*`. Among the scripts, `backfill_vision_structural.py:492`
  asserts the gen-0 name.
- `qdrant_conn.py:146` `_is_vision_index` is `endswith("_vision")`, the same class as §2c. The vendored `qdrant_conn`
  methods that take an explicit collection name (`:1150-1476`, including `_vision_schema_matches` `:1150-1175`, which
  ignores quantization) receive the name from the callers above.
- Further vendored sites: `rag/utils/text_lexical_migration.py:153-155`; `scripts/audit_vision_image_refs.py:84-88`
  (probes the gen-0 and legacy names; prod changed it in step 4). Further non-vendor sites: `probe_harness.py:125`,
  `oracle_export.py:85` (reviewer, sampled).
- Non-vendor literals: `test_canonical_enrich.py:1209`, `test_canonical_index.py:114`, `test_prodbug_qdrant_write.py:24`,
  `test_q1e3*.py`, `test_q1e_prod.py`, `test_q1e_servers.py:133`, `test_canonical_query.py:220,238,1106,1317`,
  `test_canonical_vg.py:704`, `test_canonical_index_vision.py:1542`; harness `q1_fake_gateway.py:194-252,428-430`
  (`endswith("_vision")` means legacy), `q1e_driver.py:1393,2158,2348` (path regex), `:3276,3576,3768`,
  `q1e_data_gates.py:295`, `q1e_prodbug.py:41`, `q1e3_mutation_check.py:137`, `f_h_acceptance.py:212`,
  `gen_retrieval_goldens.py:304-354,495`; `testdata/{enrich_resource_wire,probe_retrieve_goldens,fork_settings_golden}.json`
  (contents not inspected).

## 4. Shared schema and admission snapshots

- Prod `db_models.py` (+58): `vision_generation = IntegerField(default=0, constraints=[SQL("DEFAULT 0")])` on
  `Knowledgebase` and `Task`; DDL helpers `_column_default_is_zero`, `ensure_int_column_not_null_default_zero`, the pure
  `int_column_not_null_default_zero_statements`; `RC267_VISION_GENERATION_COLUMNS`; a loop in `migrate_db()` that logs
  critical on failure. Script `scripts/rc267_add_vision_generation_columns.py`.
- Lab Go: `entity/dataset.go:150-202` (Knowledgebase) and `entity/task.go:22-37` (Task) have no vision or generation
  column. `entity/fork_profile.go:16-37` (`ForkDatasetProfile`) has `parser_config` `:19`, `vision_settings` `:27` (the
  per-collection settings record) and `settings_generation` `:33` (bigint NOT NULL DEFAULT 0).
- Migration: AutoMigrate lists Task (`dao/database.go:259`) and Knowledgebase (`:263`); `migrateSchema` `:440` calls
  `migrateForkSettingsGeneration` `:520`; `--migrate` mode is in `cmd/ragflow_server.go:163,398,409`; the hand-ALTER
  precedent is `dao/migration.go:1435-1474`. Starting the server does not migrate (memory: rc3 start does not migrate).
- Sidecar: the vendored Peewee `Knowledgebase` (`db_models.py:1265`) and `Task` (`:1445`) have no such field.
  `canonical_*.py` do not import the models. Only the harness reads them (`oracle_run.py:364,367`, read-only).
- Admission snapshots (the lab analogue of `task.vision_generation`): the run snapshot of `settings_generation`
  (`forkrun/runner.go:250-253,411,453`), re-read at `:805-806`; the fence `forkrun/sidecar.go:124-129`
  (`ErrSettingsChanged`), `:274,283,297,454`; the enrichment verdict `forkrun/enrichment.go:69`, captured at `:953`,
  stored in `task.chunk_ids`/`task.digest` (`:215-255`), re-queued at `enrichment_run.go:210`, fence
  `forkrun/enrich.go:327`.
  No lab column stamps a collection generation onto a task row.
- Collection settings record: a run whose snapshot settings (`vision_quantization`, sparse mode, sparse model, model
  ref) differ from the record of an existing collection is refused (`forkrun/sidecar.go:548-584`,
  `VisionSettingsMismatch`). A missing collection is created and recorded with the run's snapshot (`:554-555`).

## 5. Prod writer and reader IDs mapped to the lab

Prod IDs come from `rc267_step2_enumeration_20261128.md` (S2), `rc267_step4_plan_20261129.md` and the step-4 ledger.

| Prod ID | Prod site (S2 row) | Lab counterpart |
|---|---|---|
| N1, N2 (settings store steps, sparse wipe) | `dataset_api_service.py:436,497` (S2:50-51) | Go `planForkVisionSteps`/`runForkVisionSteps` (`fork_vision_settings.go:369-500`), under the tenant lock |
| N3 (dataset delete drop) | `:669,676` (S2:52) | Go `crud.go:602`, `admin/user_delete.go:455,471` → `vision.go:232` |
| N4-N8, N10 (document point carriers) | `document_service.py` (S2:53-59) | Go `vision_lifecycle.go:125,156,210`, `forkrun/purge.go` |
| N7, N8, N9 (region delete and availability by chunk id; chunk sync write-back) | `document_service.py:189-306` (S2:56-58) | no Go counterpart: `git grep -i vision -- internal/service/chunk/` has no hit, so chunk edits do not touch vision points in the lab. Whether that is a parity gap is open item E1 |
| N11 (storage GC) | `storage_artifact_gc.py:44` | no Go builder outside §2a. Whether a Go storage GC touches vision collections is open item E2 |
| N12, N13, N21, N22 (search map, group display, pipeline reads) | `search.py`, `vision_pipeline.py` | Go `forkquery/registry.go:243,247` (scope); vendored `search.py:288,291,1291` via canonical_query; N21/N22 via canonical_answer (§3) |
| N14 (visual graph load) | `visual_graph.py:1921` | vendored, reached via canonical_vg; Go read set `visualgraph.go:187` |
| N15, N16, N17 (create, insert, cleanup) | `task_executor.py` | N15/N16 vendored, reached via canonical_index; N17 a no-op there; Go `runner.go:837` + gateway `:57` |
| N18, N19, N20 (enrichment group write, GC, restitch) | `artifact_enrichment.py` | N18/N19 vendored, reached via canonical_enrich; N20 test-only in the lab; Go `enrich.go:198`, `forkindex/enrichment.go:170,311` |
| N23 (navigation backfill) | `scripts/backfill_navigation_kind.py` | not vendored |
| T1-T6 (task creators, stamp) | `task_service.py`, `document_service.py`, `memory_message_service.py` | Go task creation; the stamp has no lab column (§4). Go task creators not enumerated. Open item E3 |
| R1 (settle gate) | `document_service.py:1908` | Go run completion, not enumerated. Open item E3 |
| R2-R5 (run writers) | `document_api.py`, `canvas_app.py`, `agent_api.py`, `file_service.py` | not enumerated in Go (R2 V1 `run` refusal; R3/R4 canvas/agent rerun; R5 upload refresh). Open item E3 |
| P1, P2 (settings and rename full writes) | `update_dataset`, `update_dataset_and_rename_folders` | Go fork route `handler/dataset.go:595` → `service/dataset/fork_routes.go:461` (`UpdateForkDataset`) + `fork_vision_settings.go`: one route, no deadlock retry; a folder lock conflict answers `CodeConflict` (`fork_routes.go:602-604`). The upstream `update.go` is the non-fork route |
| Scripts (sweep, migration, backfills) | `scripts/*` | not vendored. Lab counterparts not enumerated (E4) |

Sol's v1 gaps: chunk sync (N9) and structural backfill. The lab's chunk sync owner is E1. The structural backfill is a
prod script that is not vendored.

## 6. Runtime evidence (read-only, 2026-12-01)

- `qdrant-go` (172.20.0.2, not `localhost:6333`): 14 collections, 9 of them vision. All 9 are generation-0 per-dataset
  names (`ragflow_{t}_{kb}_vision`, 3 tenant `18ae692a…`, 6 tenant `b6d5c4fe…`). There is no legacy tenant-wide vision
  collection and no gN name.
- Lab MySQL `ragflow_go`: all 9 `kb_id`s have a `knowledgebase` row, status 1, so there are no orphans. Six of the
  `b6d5c4fe…` datasets have `chunk_num` 0 and `doc_num` 1.

## 7. RC-357 (W1-W9) and RC-358: lab reach

The lab settings route runs its store steps (drop, then in-place quantization, then sparse wipes) under the exclusive
tenant index lock, before the second pass commits the row (`fork_vision_settings.go:263-307`, `:481-503`).
`SetVisionQuantization` (`engine/qdrant/vision.go:168-185`) is strict: a read error or a missing collection returns an
error, and an equal mode is a no-op. It makes no read after its PATCH.

| Window | Lab reach |
|---|---|
| W1, W2 (rename deadlock retry re-runs `prepare`) | No: the fork route has no automatic retry. A folder lock conflict rolls back and answers `CodeConflict` (`fork_routes.go:602-604`). The client's own retry re-runs the idempotent steps |
| W3 (error after the store step, row not committed) | Reaches, reported: the second pass's refusal names the steps already run and tells the user to retry (`fork_vision_settings.go:302-306`). Collection new, row and record old. The same suffix is also appended to errors raised after the commit (`fork_routes.go:745-753`, e.g. the PageRank write), when row and record were in fact saved, so that message overstates |
| W4 (abandoned call applies late) | Reaches in a narrower form: there is no separate pool or 10 s deadline, and the PATCH runs on the request context. A cancelled context can leave a PATCH that Qdrant applied. The tenant lock is released afterwards (INFERRED, not verified) |
| W5 (call fails after Qdrant applied it) | Reaches: an HTTP error after the apply is refused as "not applied" (`fork_vision_settings.go:490-494`) while the collection changed. A repeat converges (idempotent) |
| W6 (process death between store step and commit) | Reaches, silently: the record and the row commit in the same transaction (`applyInTx`, `fork_vision_settings.go:514-537`), so both stay old while the collection is new. After a crash in the quantize or wipe step, a next run whose plan snapshot (`runner.go:360,668,840`) matches the old record is admitted (`forkrun/sidecar.go:548-566,592-607`). A run whose document value wins (W9) and differs is refused instead (`:573-575,604-605`). After a crash in the drop step, the next run recreates the collection and records it consistently (`:554-555`). The vendored existence check `_vision_schema_matches` (`qdrant_conn.py:1150-1175`) ignores quantization. The run then writes into a collection whose quantization or sparse state differs from the record. Only the user repeating the change converges it |
| W7 (`index_exist` swallow; result ignored) | No: the existence and read errors are returned (`vision.go:173-178`; `planForkVisionSteps` `exists` is strict) |
| W8 (no store call while vision is off or being enabled) | Reaches, narrowly: turning vision on or off is refused while `chunk_num != 0` (`forksettings/dataset.go:322-327`), so W8 needs `chunk_num` 0 over a collection that still holds points, which the plan allows (`fork_vision_settings.go:404-415`). `PlanVisionStoreSteps` returns an empty plan whenever the stored config has vision off (`forksettings/dataset.go:366-369`), an enable request included, and quantize is planned only for a present collection (`fork_vision_settings.go:450-452`). A populated collection kept through vision-off keeps its old mode, while an enable records the requested mode without a PATCH: record and collection disagree silently |
| W9 (ingest creates with the document snapshot's mode) | Reaches, as in prod: `vision_quantization` is not in the lab's `VISION_DATASET_DEFAULTED_KEYS` (`vendor/rag/utils/vision_rag.py:330`), so a dataset without the key lets the document's value win (`canonical_plan.py:327-333`), and a missing collection is created and recorded with that snapshot (`forkrun/sidecar.go:554-555`). Prod D5 is the change |
| RC-358 (PageRank store write result ignored) | Partly. The fork route returns the store error (`fork_routes.go:745-748`), but `updateDatasetPagerankChunks` swallows `ErrIndexNotFound` (`update.go:603-607`), which the Qdrant doc engine returns when the text collection is absent (`engine/qdrant/docengine.go:615-616`). Prod's R2-1 follow-up also reaches the lab: the row's PageRank is committed before the store write, so a retry with the same value skips the store (`fork_routes.go:691`, `n != kb.Pagerank`). The lab Qdrant doc engine supports PageRank (`docengine.go:74`) |

## 8. Open items for the design step (not decided here)

- E1: prod N7-N9 have no Go counterpart, so a chunk edit or delete leaves the vision points unchanged. This needs a
  parity check against the fork chunk API, separate from step 4.
- E2: confirm that no Go storage GC drops or reads vision collections (no builder outside §2a was found).
- E3: Go task creators and run writers (prod T1-T6, R1-R5). The stamp site depends on the design: a task column as in
  prod, or the run snapshot as for `settings_generation` (§4). Enumerate them once the design picks the carrier.
- E4: lab counterparts or decisions for the prod scripts (sweep, legacy migration, backfills).
- The generation has to travel on both sides of the boundary (§3). Whether it lives in `knowledgebase` (shared schema,
  as prod) or in `fork_dataset_profile` next to `settings_generation` is a design decision.
- The existing lab fence (`settings_generation` + the record + the tenant lock) against prod's per-name generation:
  which RC-267 windows the lab fence already closes was recorded on 2026-11-26 (register RC-267, lab reach). Step 4's
  reason in the lab is mainly prod parity of names and of the shared schema, plus RC-357/358 follow-ups.
- Registered 2026-12-01: RC-376 (W5, W6, W8, W9 in the lab settings route) and RC-377 (PageRank `ErrIndexNotFound`
  swallow, retry cannot repair, overstated W3 suffix). RC-375 lab reach added.

## 9. Review record

- sol r1 (`rc267_enum_review_r1.md`): REVISE, F1-F12 (8 Medium). All applied after each was checked against the code.
  Rejected: a §2c `QueryHybrid` misclassification claim (`query_advanced.go:22` refuses every `_vision` name).
- sol r2 (`rc267_enum_review_r2.md`, cap reached): APPROVE WITH CHANGES, R2-1..R2-5 (Low, doc only). All applied.
- Remaining risk: lines the reviewer cited but neither side re-read are marked as such (§2b importer `:971,993`; §3
  `search.py:628,688,782,960`; the empty-list behaviour of `GuardForkDocuments`). W4 is INFERRED. Not a regression of
  any code: this is a document.
