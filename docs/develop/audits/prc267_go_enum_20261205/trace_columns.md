# P-RC267 Go enumeration: `vision_generation` columns trace (read-only)

Lab HEAD `377b42f6f` (branch `spike/go-qdrant-rc1`); prod read at `55f918263` with `git show`/`git grep` only.
Tracer: read-only enumeration, no design. Rows cite file:line at these commits or the command that produced them.
INFERRED marks anything not traced end to end.

## Report

Brief premises that turned out different:
- The four RC-338/339 sites (`kb.go:491/505`, `document_ingest.go:128`, `document_crud.go:128`) are line numbers in the prod fork's own Go tree (`ragflow_p1/internal`), not the lab's (Q4c).
- `migrateForkSettingsGeneration` is in `internal/dao/migration.go:1464`, not database.go.
- The oracle harness reads are now `vision_sidecar/harness/oracle_run.py:373/376` (plus `TaskService.get_task` at 267), not 364/367.
- The vendored tree (`22bb64331`) predates RC-267 step 4; nothing in the lab names `vision_generation` today.

| Q | VERDICT | One line |
|---|---|---|
| Q1 | ANSWERED | prod db_models.py:1322 (Knowledgebase), :1480 (Task) `IntegerField(default=0, constraints=[SQL("DEFAULT 0")])`; DDL helpers 1993-2023 (ADD COLUMN `INTEGER NOT NULL DEFAULT 0`; MySQL repair `MODIFY COLUMN .. INT NOT NULL DEFAULT 0`); tuple 2026; `migrate_db` loop 2713-2718 logs critical and continues on failure. No index on either column. |
| Q2 | ANSWERED (reach rows marked INFERRED where noted) | 127 non-test prod lines; the only KB writer is the CAS bump `write_locked_dataset` (knowledgebase_service.py:446-456); task stamp writers T1 `_queue_tasks` 856, T2 `queue_dataflow` 1041, raptor 2514/2568, enrichment 2200, memory literal 0 (memory_message_service.py:394). Vendored tree (`22bb64331`) predates RC-267: no vendored/lab file names the column. Reached by lab modes once re-vendored: plan (`_queue_tasks`, adapter would `deny` `get_vision_state`), index (`run_vision_sidecar`, `_encode_vision_units`), enrich (`_run_artifact_enrichment` + its two callees), vg (`_load_vision_points`), query/probe/answer (`Dealer._vision_collection_names`, `annotate_group_displays`). Not reached: api/apps/*, queue_dataflow, TaskService get_task/task_view, document_service gates/purge/raptor, storage_artifact_gc, memory, scripts. `vision_quantization_converge.py` is not vendored. |
| Q3 | ANSWERED | 6 production task INSERT sites (G1 parse ledger store.go:54, G2 enrichment row enrichment.go:254, G3 VG due markers visual_graph_ledger.go:153, G4 purge-open row :194, G5 VG build row :314, G6 memory task memory_task.go:56), all whole-struct `Create`; `TaskDAO.Create/CreateMany` have no production caller; no raw-SQL task insert. Lab comment fork_routes.go:348-349: GORM omits a zero value of a column with a DB default from the INSERT. |
| Q4 | ANSWERED | No live whole-row writer of `knowledgebase` or `task`: `KnowledgebaseDAO.Update` (kb.go:139 `Save`) and `DocumentDAO.Update` (document.go:82 `Save`) have no callers; every Task/KB update is a column map; no `UpdateAll`. The four RC-338/339 line numbers are prod-tree Go (`ragflow_p1/internal`); in the lab, `UpdateParserConfig`/`DeleteFieldMap` do not exist, document_ingest.go/document_crud.go write no `run`. |
| Q5 | ANSWERED | No lab process runs vendored `migrate_db`/`init_database_tables`; only callers are `api/db/init_data.py:303` and `api/ragflow_server.py:117`, never imported by a canonical mode; lab containers run the Go binary only. Go `--migrate` (`cmd/ragflow_server.go:674-679` → `dao.InitDB` → `migrateSchema` database.go:443) is the only applier. `harness/oracle_run.py:313-314` runs it on the throwaway oracle DB only. |
| Q6 | PARTIAL (answer mode's transitive imports not walked; SQL recordings are from vendor `d0cfeec`) | Every non-answer mode runs with Peewee `connect`/`execute_sql` denied and KB/Task reads adapted; answer mode runs a live, narrowed ORM: a vendored column missing from the lab is masked (`MaskedColumn`), so an explicit read raises `SideEffectDenied`, not an SQL error. Recorded answer runs touch `knowledgebase` only via `document JOIN knowledgebase` naming `id`/`tenant_id`, never `task`. Harness oracle reads moved to oracle_run.py:267, 373, 376. |

Impact checked (commands run, all at the commits above):
- prod: `git show 55f918263:api/db/db_models.py | grep -n -i -E "vision_generation|ensure_int_column...|RC267"`; `git show 55f918263:scripts/rc267_add_vision_generation_columns.py`; `git grep -n vision_generation 55f918263 -- '*.py' ':!test/' ...` (+ `'*.sql' '*.yml' '*.yaml' '*.sh'`); `git merge-base --is-ancestor 6a21c9db9 22bb64331` (false); `git show {674a95a49,55f918263}:internal/dao/kb.go`, `.../document_ingest.go`, `.../document_crud.go`.
- lab Python: `manifest.json` `source_head`/`files` membership (python3 -B); `git grep -n vision_generation -- vision_sidecar internal cmd` (empty); greps of `canonical*.py` for loaders, ORM guards, adapters, mode function names; vendored-tree greps for `migrate_db|init_database_tables|init_web_db`, site-function callers, KB/Task service calls.
- lab Go: `codegraph callers` for `TaskDAO.Create`, `TaskDAO.CreateMany`, `SQLStore.CreateLedger`, `EnrichmentRows.Create`, `upsertMarkers`, `BumpPurgeToken`, `MarkVisualGraphDue`, `ArmBuild`, `MemoryTaskDAO.CreateWithTask`, `createEnrichmentRow`, `BumpPurgeTokenUnderFence`, `updateForkDatasetPass`, `IngestionTaskDAO.Delete`, `deleteDatabaseRows`, `insertMemoryTask`, `runForkDocument`, `PurgeDocument`, `deleteDataset`, `queueSaveToMemoryTask`, `UpdateForkDataset`, `updateForkDatasetVision`, `IngestionTaskService.Remove`, `deleteUserData`, `defaultRunDocumentTask`, `DeleteDatasets`, `MemoryService.AddMessage`, `KnowledgebaseDAO.Update`, `DocumentDAO.Update`; `rtk proxy git grep` for `.Create(` (175 non-test), `.Save(` (20), `CreateInBatches|FirstOrCreate`, `.Updates(` non-map, `UpdateAll|Select("*")|Omit(`, raw `INSERT INTO task` (none), `entity.Task` typed files (22 files, each checked), `entity.Knowledgebase{}`/`"knowledgebase"` 5-line window scan (82 refs, 20 writes); `git grep` of Go-launched `canonical*.py` scripts; docker compose/Dockerfile/entrypoint greps.
- Not run: codegraph `impact` (callers were walked instead); Serena `find_referencing_symbols` (interface call `r.Store.CreateLedger` was found by `git grep` at runner.go:437).

## Q1. Prod DDL and model diff at `55f918263`

Command: `git -C /home/jo/rf/ragflow_p1 show 55f918263:api/db/db_models.py | grep -n -i -E "vision_generation|ensure_int_column_not_null_default_zero|int_column_not_null_default_zero_statements|RC267"`

| What | prod `api/db/db_models.py` line | Text |
|---|---|---|
| Knowledgebase field | 1322 | `vision_generation = IntegerField(default=0, constraints=[SQL("DEFAULT 0")])` (comment 1318-1321: bumped under the row lock by a non-in-place vision schema change; never decreases; INT NOT NULL DEFAULT 0 in the DB too, "N-B: old code inserts omit it") |
| Task field | 1480 | `vision_generation = IntegerField(default=0, constraints=[SQL("DEFAULT 0")])` (comment 1478-1479: the dataset's vision_generation when the row was created or re-queued; the executor names its vision collection from this stamp) |
| `ensure_int_column_not_null_default_zero(table_name, column_name, dry_run=False)` | 1993-2006 | reads `DB.get_columns(table)`, computes statements, executes each with `DB.execute_sql` unless dry_run; errors propagate |
| `int_column_not_null_default_zero_statements(table, column, column_meta, mysql)` | 2009-2023 | missing column: `ALTER TABLE {t} ADD COLUMN {c} INTEGER NOT NULL DEFAULT 0`; nullable: `UPDATE {t} SET {c} = 0 WHERE {c} IS NULL` then on MySQL `ALTER TABLE {t} MODIFY COLUMN {c} INT NOT NULL DEFAULT 0` (else `ALTER COLUMN .. SET NOT NULL`); default not 0: `ALTER TABLE {t} ALTER COLUMN {c} SET DEFAULT 0` |
| `RC267_VISION_GENERATION_COLUMNS` | 2026 | `(("knowledgebase", "vision_generation"), ("task", "vision_generation"))` |
| `migrate_db()` loop | 2713-2718 | comment "RC-267 (N-B): explicit INT NOT NULL DEFAULT 0, never alter_db_add_column (it drops the database DEFAULT)"; `for _table, _column in RC267_VISION_GENERATION_COLUMNS: try: ensure_int_column_not_null_default_zero(_table, _column) except Exception as ex: logging.critical(...)` (failure is logged, not raised) |
| Standalone script | `scripts/rc267_add_vision_generation_columns.py` (docstring lines 16-23) | dry run by default; `--apply` runs the same `ensure` and re-reads both columns and their `SHOW CREATE TABLE` lines; exit 0 only when both exist NOT NULL DEFAULT 0 |

Index on `vision_generation` in prod: NONE found.
- Both field declarations (1322, 1480) carry no `index=True`, no `unique=True`.
- `git grep -n -i vision_generation 55f918263 -- '*.py' ':!test/'` lists no `Index(` / `ModelIndex` / `add_index` naming it (full list in Q2); the DDL helpers emit only ADD COLUMN / MODIFY / SET DEFAULT / UPDATE (2012-2023), no CREATE INDEX.
- `git grep -n -i vision_generation 55f918263 -- '*.sql' '*.yml' '*.yaml' '*.sh'` hits only `scripts/verify_vision_rebase.sh` grep gates (1480, 3274-3290), no DDL.

## Q2. Prod readers and writers at `55f918263`, and their lab reach

Command: `git -C /home/jo/rf/ragflow_p1 grep -n vision_generation 55f918263 -- '*.py' ':!test/' ':!*/test/*' ':!*tests/*'` (127 lines), enclosing function computed by an indentation walk over `git show 55f918263:<file>` (an ad-hoc Python walk: for each hit, the nearest preceding `def`/`class` lines with smaller indentation; not kept). Two rows (task_handler.py 883/920) corrected by hand: they are keyword arguments inside `_run_artifact_enrichment`, not inside `cancel_check`.

R = reads the column, W = writes it, N = names/forwards a value already read (no SQL on the column), C = comment/docstring only.

### Q2a. Rows (non-script code)

| prod file:line | R/W | function |
|---|---|---|
| api/db/db_models.py:1322 | decl | `Knowledgebase` field |
| api/db/db_models.py:1480 | decl | `Task` field |
| api/db/db_models.py:2026 / 2714-2716 | DDL | `RC267_VISION_GENERATION_COLUMNS`, `migrate_db()` loop |
| api/db/services/knowledgebase_service.py:419-424 | R | `KnowledgebaseService.get_vision_generation` (strict `select(vision_generation).where(id==kb_id).first()`) |
| api/db/services/knowledgebase_service.py:429-433 | R | `KnowledgebaseService.get_vision_state` (`select(parser_config, vision_generation)`) |
| api/db/services/knowledgebase_service.py:439 | R | `KnowledgebaseService.lock_dataset_for_update` (selects id, name, tenant_id, parser_config, vision_generation; row lock) |
| api/db/services/knowledgebase_service.py:446-456 | W | `KnowledgebaseService.write_locked_dataset`: `data[vision_generation] = vision_generation + 1` with `WHERE id = kb_id AND vision_generation = bump_from` (compare-and-set bump; the only KB writer found) |
| api/db/services/knowledgebase_service.py:489 | N | `KnowledgebaseService.current_vision_collections` (via `get_vision_generations`) |
| api/db/services/knowledgebase_service.py:495-500 | R | `KnowledgebaseService.get_vision_generations` (`select(id, vision_generation).where(id.in_(ids))`) |
| api/db/services/task_service.py:251-252 | R | `TaskService._structure_task_kb_rows` (Task.vision_generation + Knowledgebase.vision_generation alias `kb_vision_generation`) |
| api/db/services/task_service.py:283, 292 | R | `TaskService.receive_generation_state` (task stamp + kb current) |
| api/db/services/task_service.py:335-336 | R | `TaskService._task_view_rows` (task stamp + kb current) |
| api/db/services/task_service.py:804-810 | R | `_queue_tasks` (T1): `KnowledgebaseService.get_vision_state(doc["kb_id"])`, LookupError when gone |
| api/db/services/task_service.py:856 | W | `_queue_tasks.new_task`: `task["vision_generation"] = vision_generation` (stamp on insert) |
| api/db/services/task_service.py:1035-1041 | R+W | `queue_dataflow` (T2): `get_vision_generation(kb_id)`, refuse on None, `task["vision_generation"] = ...` |
| api/db/services/document_service.py:2511-2514 | R+W | `queue_raptor_o_graphrag_tasks`: read then stamp `task["vision_generation"]` |
| api/db/services/document_service.py:2565-2568 | R+W | `queue_per_doc_raptor_task`: read then stamp |
| api/db/joint_services/memory_message_service.py:394 | W | `queue_save_to_memory_task.new_task`: literal `"vision_generation": 0` in the task dict |
| api/db/services/document_service.py:2000 | R | `DocumentService._gate_share_dataset` (`select(id, vision_generation) ... FOR SHARE`) |
| api/db/services/document_service.py:2005 | R | `DocumentService._gate_task_rows` (`Task.select(id, task_type, progress, vision_generation)`) |
| api/db/services/document_service.py:2028-2029 | N | `DocumentService._settle_done_gate` (compares kb generation to task stamps) |
| api/db/services/document_service.py:2200 | N→W | `DocumentService._maybe_queue_artifact_enrichment`: `"vision_generation": int(kb.vision_generation)` in the enrichment task dict (written on insert) |
| api/db/services/document_service.py:356 | R | `DocumentService.sync_vision_points_to_chunk` (via `get_vision_generation`) |
| api/db/services/document_service.py:1710-1730 | R | `DocumentService._purge_document_chunks` (via `get_vision_generation`) |
| api/db/services/storage_artifact_gc.py:48 | R | `_vision_collection_names` (via `get_vision_generation`) |
| api/db/services/vision_quantization_converge.py:58-70 | R | `_read_row` (`select(tenant_id, vision_generation, parser_config)`) |
| api/apps/services/dataset_api_service.py:1054, 1059 | R (row from `lock_dataset_for_update`) | `prepare` (dataset save; decides refusal/bump) |
| api/apps/services/dataset_api_service.py:581 | C | `_drop_dataset_vision_collections` docstring |
| api/apps/services/document_api_service.py:237-256 | R | `reset_document_for_reparse` |
| api/apps/services/document_api_service.py:307 | R | `apply_document_availability_to_stores` |
| api/apps/canvas_app.py:351 | R | `rerun` |
| api/apps/restful_apis/agent_api.py:1310 | R | `rerun_agent` |
| api/apps/restful_apis/chunk_api.py:272 | R | `_delete_document_indexes_for_reparse` |
| api/apps/restful_apis/chunk_api.py:1351, 1390 | R | `rm_chunk` |
| api/apps/restful_apis/chunk_api.py:1497 | R | `update_chunk` |
| api/apps/restful_apis/chunk_api.py:1546 | R | `_switch_sync` |
| api/apps/restful_apis/document_api.py:101 | R | `_delete_document_indexes_for_reparse` |
| rag/nlp/search.py:289-294 | R | `Dealer._vision_collection_names` (via `get_vision_generations`) |
| rag/nlp/search.py:1314-1334 | R | `Dealer.annotate_group_displays` (reads `kb.vision_generation` off a selected KB row) |
| rag/utils/vision_rag.py:150-156 | N | `task_vision_generation(task)`: reads `task["vision_generation"]`, raises when absent |
| rag/utils/vision_rag.py:114 | C | module comment |
| rag/svr/task_executor.py:552-584 | N | `cleanup_partial_document_index(..., vision_generation)` |
| rag/svr/task_executor.py:1702 | N | `_encode_vision_units` (task stamp) |
| rag/svr/task_executor.py:1798, 1828, 1838 | N | `run_vision_sidecar` (task stamp) |
| rag/svr/task_executor.py:3528 | N | `do_handle_task._maybe_insert_chunks` (task stamp) |
| rag/svr/task_executor_refactor/artifact_enrichment.py:1550 | R | `restitch_group_displays` (via `get_vision_generation`) |
| rag/svr/task_executor_refactor/artifact_enrichment.py:1778 | N | `build_and_index_vision_groups` (task stamp) |
| rag/svr/task_executor_refactor/artifact_enrichment.py:1868-1900 | N | `gc_stale_group_points(vision_generation=...)` |
| rag/svr/task_executor_refactor/task_handler.py:766-769, 861, 883, 910, 920 | R+N | `TaskHandler._run_artifact_enrichment` (task stamp + nested `vision_generation_check` reading `get_vision_generation`) |
| rag/visual_graph.py:1924 | R | `_load_vision_points` (via `get_vision_generation`) |

Scripts (operator tools, all R unless noted): `scripts/audit_conversation_vision_references.py:175-177`, `scripts/audit_vision_image_refs.py:86,141,149`, `scripts/backfill_figure_caption_crops.py:90`, `scripts/backfill_navigation_kind.py:101,128`, `scripts/backfill_vision_structural.py:228(W into a task dict),264,505,514`, `scripts/migrate_vision_legacy_collection.py:161,353`, `scripts/rc267_add_vision_generation_columns.py` (DDL), `scripts/rebuild_vision_page_order.py:282`, `scripts/sweep_vision_generations.py:129-131`, `scripts/vidore_ladder.py:156,209`.

Task writers that do not name the column (prod): any `Task` insert through the Peewee model omits nothing (Peewee `default=0` fills it), and raw-SQL/old-code inserts rely on the DB `DEFAULT 0` (model comment 1321). Not enumerated per site (INFERRED from the field declaration).

### Q2b. Vendored in the lab?

Vendored tree head: `vision_sidecar/manifest.json` `source_head` = `22bb643314478d4399b6a19b410c611ae38dfbf5`.
`git -C /home/jo/rf/ragflow_p1 merge-base --is-ancestor 6a21c9db9 22bb64331` → false (RC-267 step 4 is NOT in the vendored tree; 22bb64331 is an ancestor of 6a21c9db9).
`git grep -n vision_generation -- vision_sidecar internal cmd` at lab HEAD → no output: no vendored file, lab Python or Go file names the column today.

Manifest membership (`manifest.json` `files` keys) of the prod files above:

| prod file | in manifest |
|---|---|
| api/apps/canvas_app.py, api/apps/restful_apis/{agent_api,chunk_api,document_api}.py, api/apps/services/{dataset_api_service,document_api_service}.py | yes |
| api/db/db_models.py, api/db/joint_services/memory_message_service.py | yes |
| api/db/services/{document_service,knowledgebase_service,storage_artifact_gc,task_service}.py | yes |
| api/db/services/vision_quantization_converge.py | NO (not vendored) |
| rag/nlp/search.py, rag/svr/task_executor.py, rag/svr/task_executor_refactor/{artifact_enrichment,task_handler}.py, rag/utils/vision_rag.py, rag/visual_graph.py | yes |
| scripts/*: of those above only `scripts/audit_vision_image_refs.py` and `scripts/backfill_vision_structural.py` are in the manifest | partial |

### Q2c. Reach from lab canonical entry points (by call path, on the vendored functions that hold the prod sites)

Lab Python processes are launched by Go only with these scripts (`git grep -n -E '"canonical[a-z_]*\.py"|canonical_[a-z]+\.py"\)' -- internal cmd ':!*_test.go'`):
`canonical.py` (internal/ingestion/service/fork_document.go:111, internal/forkeval/abstain/wire.go:124; modes index/plan/enrich/vg/abstain/parse dispatched in `canonical.py` main 661-722),
`canonical_admit.py` (internal/server/api/fork_admission.go:76), `canonical_validate.py` (:143), `canonical_answer.py` (internal/server/api/fork_answer.go:73), `canonical_query.py` (internal/server/api/fork_retrieval.go:182), `canonical_probe.py` (:307).

| prod site function | lab mode and call path (vendored copy) | reached? |
|---|---|---|
| task_service `_queue_tasks` (804-856, T1) | plan: `canonical_plan.py:504` `fork["task_service"].queue_tasks(...)` → vendored `queue_tasks`/`_queue_tasks`; adapters `canonical_plan.py:231-262` replace `ts.KnowledgebaseService` with `Knowledgebases(Closed)` defining only `get_by_id = get_kb` (248-249; `get_kb` 192-195), `ts.TaskService` with `Tasks(Closed)` defining only `get_tasks`, and `ts.bulk_insert_into_db` | YES. A re-vendored `_queue_tasks` would call `KnowledgebaseService.get_vision_state`; on the adapter that resolves through `Closed.__getattr__` to `deny` (`canonical.py:56-58`, `deny` at 52). INFERRED (not run): plan mode would be denied until an adapter supplies the state |
| admit mode | `canonical_admit.py:9` docstring "`queue_tasks` is not called"; loads `load_plan_modules` (134-135) | NO (module loaded only) |
| task_service `queue_dataflow` (T2) | no canonical file names it (`grep -w queue_dataflow canonical*.py` empty) | NO |
| TaskService `_structure_task_kb_rows`, `receive_generation_state`, `_task_view_rows` (get_task/task_view) | no canonical file names `get_task`/`task_view`; Go hands the task to the sidecar in the request | NO |
| task_executor `run_vision_sidecar` (1798-1838) | index: `canonical_index.py:954` `executor.run_vision_sidecar(...)`; vendored `build_vision_points` (task_executor.py:1362, called at 1779 inside `run_vision_sidecar` 1738) → `_encode_vision_units` (call at 1372, def 1541) | YES (both `run_vision_sidecar` and `_encode_vision_units`) |
| task_executor `cleanup_partial_document_index` (552-584) | index: replaced, `canonical_index.py:533` `executor.cleanup_partial_document_index = keep_partial_index` | NO (adapter) |
| task_executor `do_handle_task._maybe_insert_chunks` (3528) | index mode inserts through `ChunkService.insert_chunks` (`canonical_index.py:933`), not `do_handle_task` (`grep do_handle_task canonical*.py` empty) | NO (INFERRED: no other path into `do_handle_task` found) |
| task_handler `_run_artifact_enrichment` (766-920) | enrich: `canonical_enrich.py:992` `TaskHandler(ctx)._run_artifact_enrichment()`; `build_and_index_vision_groups`/`gc_stale_group_points` wrapped-and-called at `canonical_enrich.py:859-862` | YES |
| artifact_enrichment `restitch_group_displays` (1550) | vendored def 1532, no vendored caller in task_executor/task_handler/search/visual_graph (grep), no canonical reference | NO (INFERRED) |
| visual_graph `_load_vision_points` (1924) | vg: `canonical_vg.py:455` `TaskHandler(ctx)._run_visual_graph(...)` → task_handler.py:678 `run_visual_graph_for_kb` → visual_graph.py:2001 `_load_vision_points` | YES |
| search `Dealer._vision_collection_names` (289-294) | query/probe: `canonical_query.py:682` `settings.retriever.retrieval(...)`; answer: retrieval core via `QUERY_MODULES`; vendored callers search.py:628 (`_vision_branch_candidates`), 688, 782, 960 (`_ground_page_candidates`), vision_pipeline.py:3038, 5748 | YES (query, probe, answer) |
| search `Dealer.annotate_group_displays` (1314-1334) | vendored callers search.py:2947 (in `retrieval`, def 2646) and 3150 (`retrieval_by_toc`) | YES (query, probe, answer; INFERRED that the 2947 branch is taken for vision KBs) |
| vision_rag `task_vision_generation` | new in prod; called from the reached executor/enrichment sites above | YES once re-vendored (INFERRED) |
| document_service `_purge_document_chunks`, `sync_vision_points_to_chunk`, `_gate_*`, `_settle_done_gate`, `_maybe_queue_artifact_enrichment`, `queue_raptor_o_graphrag_tasks`, `queue_per_doc_raptor_task` | no canonical reference; index/canonical modes set `executor.DocumentService = Closed()` (`canonical_bootstrap.py:607-608`) | NO |
| storage_artifact_gc `_vision_collection_names` | no canonical reference | NO |
| memory_message_service `queue_save_to_memory_task` | not in any MODULES list; no canonical reference | NO |
| knowledgebase_service `write_locked_dataset` (the bump) | only caller is `dataset_api_service.prepare` path (api.apps); answer mode refuses any `api.apps` import (`canonical_answer.py` load_answer_modules, `BoundaryError("api_apps_imported")`); validate mode execs only `EXTRACTED` helpers | NO |
| api/apps/* sites (canvas_app, agent_api, chunk_api, document_api, dataset_api_service, document_api_service) | not imported by any mode (answer refuses `api.apps`; answer loads only `_generation_params.py` by file path, no site there) | NO |
| scripts/* | never launched by Go (launch list above) | NO |

What each reached site would meet once re-vendored (INFERRED from the prod lines in Q2a and the adapters above, not run):
- plan: `_queue_tasks` → `KnowledgebaseService.get_vision_state` → `Closed` → `deny`.
- index: `run_vision_sidecar` / `_encode_vision_units` call `task_vision_generation(task)`, which raises when the task dict carries no `vision_generation` (prod vision_rag.py:154-156); the task dict is the Go-sent request `task` (internal/visioncanonical/index.go:94 `Task json.RawMessage`), so it needs the stamp from Go.
- enrich: `_run_artifact_enrichment` reads `task_vision_generation(ctx.raw_task)` (prod task_handler.py:766) and `vision_generation_check` → `KnowledgebaseService.get_vision_generation` (769): not adapted in enrich mode, ORM denied → `deny`.
- vg: `_load_vision_points` → `KnowledgebaseService.get_vision_generation` (prod visual_graph.py:1924): canonical_vg.py:382 adapts only `get_by_id` → `deny`.
- query/probe/answer: `Dealer._vision_collection_names` → `KnowledgebaseService.get_vision_generations` (prod search.py:294): not adapted; query/probe ORM denied → `deny`; answer: live narrowed ORM, see Q6. `annotate_group_displays` reads `kb.vision_generation` off rows from `KnowledgebaseService.get_by_ids` (prod search.py:1314), which in all three modes are the adapter-served Go rows (canonical_query.py:529-552), so the attribute must be in the rows Go sends.

## Q3. Lab Go: every INSERT into `task`

Commands: `git grep -n -E "\.Create\(" -- internal cmd ':!*_test.go'` filtered to Task rows; `git grep -n -i -E "insert( ignore)? into \`?task\`?[ (]|replace into \`?task\`?" -- internal cmd ':!*_test.go'` (no output: no raw-SQL task insert); `git grep -n -E "CreateInBatches|FirstOrCreate|\.Save\(" -- internal cmd ':!*_test.go'` (none on entity.Task); `codegraph callers <sym>` for chains.

Whole-struct note (mechanism INFERRED, GORM source not read, not run): every G1-G6 site is `Create` of a struct with no `Select`/`Omit`, and none of them sets a vision field today. For a future `VisionGeneration` int left at its Go zero value, with the database column `NOT NULL DEFAULT 0`:
- field WITH a `default:` tag: GORM leaves the zero value out of the INSERT (lab comment internal/service/dataset/fork_routes.go:348-349: "GORM leaves a zero value of a column with a database default out of the INSERT"), the database DEFAULT stores 0;
- field WITHOUT a `default:` tag: GORM writes the zero value, 0 is stored.
Either way the stored value is 0 unless the site sets the field. `OnConflict{DoUpdates: AssignmentColumns(cols)}` (G3, G4) limits only the conflict UPDATE to `cols`, so an existing row's column is not touched there.

| # | file:line | function | writes | caller chain (codegraph callers) | whole struct? |
|---|---|---|---|---|---|
| G1 | internal/ingestion/forkrun/store.go:54 | `SQLStore.CreateLedger` (51) | one `tx.Create(row)` per `*entity.Task` range row (built at internal/ingestion/forkrun/runner.go:431-435: ID, DocID, FromPage, ToPage, Digest) | runner.go:437 `r.Store.CreateLedger` in `Runner.run` (333) ← `Runner.Run` (286) ← `Ingestor.runForkDocument` (internal/ingestion/service/fork_document.go:264) ← `Ingestor.defaultRunDocumentTask` (internal/ingestion/service/ingestion_service.go:1296) ← `runTask` → `--ingestor` mode. Prod analogue: `_queue_tasks` (T1) | yes, plain Create |
| G2 | internal/ingestion/forkrun/enrichment.go:254 | `EnrichmentRows.Create` (215) | `tx.Create(&entity.Task{ID, DocID, FromPage, ToPage, TaskType: EnrichmentTaskType, Digest, ProgressMsg, ChunkIDs: verdict, BeginAt})` | `Ingestor.createEnrichmentRow` (internal/ingestion/service/fork_enrichment.go:35) ← `Ingestor.runForkDocument` (fork_document.go:283) ← `defaultRunDocumentTask` → `--ingestor`. Prod analogue: `_maybe_queue_artifact_enrichment` | yes, plain Create |
| G3 | internal/dao/visual_graph_ledger.go:153 | `upsertMarkers` (127) | `Create(&rows)` `[]entity.Task` (visual_graph_due marker rows: ID, DocID=kbID, TaskType, ProgressMsg, ChunkIDs, Digest when token, timestamps) with `OnConflict(id) DoUpdates(chunk_ids, update_time, update_date, progress_msg[, digest])` | `MarkVisualGraphDue` (173) ← `DatasetService.updateForkDatasetPass` (internal/service/dataset/fork_routes.go:571) ← `UpdateForkDataset`/`updateForkDatasetVision` ← handler `UpdateDataset` (internal/handler/dataset.go:595) → `--api`; ← `IngestionTaskDAO.Delete` (internal/dao/ingestion_task.go:167) ← `IngestionTaskService.Remove`/`rollbackCreatedTask` → `--api`; ← `userDeletionData.deleteDatabaseRows` (internal/admin/user_delete.go:1221) ← `deleteUserData` ← `Service.DeleteUser` (internal/admin/service.go:339) → `--admin`. Also `BumpPurgeToken` (183), see G4 | insert: yes; conflict update: listed columns only |
| G4 | internal/dao/visual_graph_ledger.go:194 | `BumpPurgeToken` (182) | `Create(&row)` purge-open `entity.Task{ID, DocID, TaskType: VisualGraphPurgingTaskType, timestamps}` with `OnConflict(id) DoUpdates(update_time, update_date)`; also calls `upsertMarkers` (183) | `BumpPurgeTokenUnderFence` (internal/ingestion/forkrun/purge.go:197) ← `EnginePurger.PurgeDocument` (purge.go:115) ← `Purger.PurgeDocument` (runner.go:150) / `Purge` (purge.go:493) / `Ingestor.purgeForkDocument` (fork_document.go:450) → `--ingestor`; ← `DatasetService.deleteDataset` (internal/service/dataset/crud.go:560) ← `DeleteDatasets` (crud.go:510) ← handler `DeleteDatasets` (internal/handler/dataset.go:942, route internal/router/router.go:408) → `--api` | insert: yes; conflict update: timestamps only |
| G5 | internal/dao/visual_graph_ledger.go:314 | `ArmBuild` (297) | `Create(&create)` visual_graph build row `entity.Task{ID, DocID=kbID, TaskType: VisualGraphTaskType, ChunkIDs: verdict}` with `OnConflict DoNothing` | `visualGraphSweep.snapshot` (internal/ingestion/service/fork_visual_graph.go:362, call 397) → ingestor VG sweep → `--ingestor` (INFERRED top: sweep start not walked) | yes (insert only) |
| G6 | internal/dao/memory_task.go:56 | `MemoryTaskDAO.CreateWithTask` (44) | `tx.Create(task)` `*entity.Task` + `tx.Create(memoryTask)` in one transaction | `MemoryMessageService.insertMemoryTask` (internal/service/memory_message_service.go:416) ← `queueSaveToMemoryTask` (162) ← `MemoryService.AddMessage` (internal/service/memory.go:1065) ← handler `AddMessage` (internal/handler/memory.go:514) → `--api`; ← `saveAgentMessage` (memory.go:1097) (agent path). Prod analogue: `queue_save_to_memory_task` (memory_message_service.py:394, stamps literal 0) | yes, plain Create |
| G7 | internal/dao/task.go:38 / :46 | `TaskDAO.Create` / `TaskDAO.CreateMany` | `Create(task)` / `Create(&tasks)` | `codegraph callers TaskDAO.Create` → tests only (internal/dao/task_test.go:73,125); `TaskDAO.CreateMany` → none; `git grep '[tT]askDAO\.Create('` non-test → none | yes; NO production caller |
| G8 | internal/ingestion/testutil/helpers.go:220 | test helper (non-`_test.go` file) | `db.Create(&entity.Task{...})` | test support only (package `testutil`) | yes; test-only |

Not task inserts (checked): internal/forkquery/labdata/importer.go:709 `tx.Create(record.Task)` is `*entity.IngestionTask` (internal/forkquery/labdata/columns.go:499); importer.go:1390 only names `task` in a pre-import absence check; internal/ingestion/forkrun/enrichment_run.go:315 and enrichment_hold.go:91 / enrichment_run.go:355 write `entity.ForkResourceHold`; internal/ingestion/forkindex/sql.go:113 writes `entity.ForkEnrichmentDecision`; internal/ingestion/knowledge_compile/* write their own tables.

No lab analogue found for prod T2 `queue_dataflow`, `queue_raptor_o_graphrag_tasks`, `queue_per_doc_raptor_task` writing `task` rows (no Task insert besides G1-G8). INFERRED: upstream Go pipelines/RAPTOR/GraphRAG use `ingestion_task` (not traced).

Upper caller hops walked after the table was written (`codegraph callers`): `Ingestor.runTask` (ingestion_service.go:913) ← `executeTaskWithHeartbeat` (863) ← `handleAndExecute` (653) / `executeTask` (825) [ingestor consumer loop above that INFERRED]; `IngestionTaskService.Remove` ← `RemoveMany` (ingestion_task_service.go:277) ← `DocumentService.RemoveIngestionTasks` (document_ingest.go:37) ← handler `RemoveIngestionTasks` (internal/handler/document.go:87) [route registration INFERRED]; `rollbackCreatedTask` (954) ← `createAndEnqueueWithKBCache` (929) ← `CreateAndEnqueue` (866) / `CreateForDocuments` (235) [handler INFERRED]; `Ingestor.purgeForkDocument` ← `sweepForkPurges` (fork_document.go:422) ← `startForkPurgeSweep` (361, 370) → ingestor; handler `DatasetsHandler.UpdateDataset` (internal/handler/dataset.go:541) is route `PUT /datasets/:dataset_id` (internal/router/router.go:368); `MemoryService.saveAgentMessage` ← `Save` (internal/service/memory_saver_adapter.go:96) [agent component caller INFERRED, internal/agent/component/message.go:343 `saver.Save`]; `visualGraphSweep.snapshot` ← `build` (fork_visual_graph.go:342) ← `dataset` (276) [sweep start INFERRED].

## Q4. Lab Go: whole-row writers of `knowledgebase` and `task`

Commands: `rtk proxy git grep -n -E "\.Save\(|CreateInBatches|FirstOrCreate" -- internal cmd ':!*_test.go'`; `rtk proxy git grep -n -E "\.Updates\(" -- internal cmd ':!*_test.go'` minus map arguments; `rtk proxy git grep -n -E "UpdateAll|Select\(\"\*\"\)|Omit\("`; a 5-line window scan of every `entity.Knowledgebase{}`/`"knowledgebase"` reference (82 refs) for Update/Save/Delete/Exec/Create (for each hit of `rtk proxy git grep -n -E 'entity\.Knowledgebase\{\}|"knowledgebase"' -- 'internal/*.go' 'cmd/*.go' ':!*_test.go'`, lines n..n+5 joined and matched against `\.\s*(Updates?|UpdateColumns?|Save|Delete|Exec|Create)\(`; 20 hits, all listed in Q4a/Q4b); `codegraph callers KnowledgebaseDAO.Update`, `codegraph callers DocumentDAO.Update`.
Note: an earlier pass through the RTK-filtered `git grep` missed multi-line chains; all Q4 counts come from `rtk proxy` (raw) output.

### Q4a. Whole-row writers

| table | file:line | function | what it writes | callers | verdict |
|---|---|---|---|---|---|
| knowledgebase | internal/dao/kb.go:139 | `KnowledgebaseDAO.Update` (138) | `db.Save(kb)`: every column of the struct (UPDATE all fields, or INSERT when no PK) | `codegraph callers KnowledgebaseDAO.Update` → 0; `git grep -E "(kb\|KB\|dataset\|knowledgebase)DAO\.(Update\|Create)\("` non-test → only `.Create` (crud.go:278, fork_routes.go:343); receiver-agnostic `rtk proxy git grep -E "\.Update\(ctx, *[a-zA-Z.()]+, *[a-zA-Z&]+\)"` non-test → only `userDAO`/`canvasDAO`; method-value grep `(kb\|KB\|document\|doc\|Knowledgebase\|Document)DAO(\(\))?\.Update\b` (incl. tests) → none | whole-row, NO caller (dead) |
| knowledgebase | internal/service/dataset/crud.go:278 | dataset create (`kbDAO.Create` → kb.go:134 `Create(kb)`) | new row, whole struct | `--api` dataset create | insert of a new row, not an overwrite |
| knowledgebase | internal/service/dataset/fork_routes.go:343 (+352 `Updates(extColumns)` map) | fork dataset create | new row + column map | `--api` fork dataset create | insert of a new row |
| knowledgebase | internal/forkquery/labdata/importer.go:654 | lab-data import phase 1 | `tx.Create(kb)` new row | lab importer (operator tool) | insert of a new row |
| task | — | — | no `Save`, no struct `Updates`, no `UpdateAll`, no `Select("*")` on `entity.Task`. Same 5-line window scan over the 57 `entity.Task{}`/`"task"` refs (`rtk proxy git grep`): every write is a single column or a literal map: internal/dao/memory_task.go:206, 243, 285; internal/dao/task.go:61, 70, 76; internal/dao/visual_graph_ledger.go:262 (Count), 276 (`set := map[string]any{"progress": ...}` 373); internal/ingestion/forkindex/sql.go:72; internal/ingestion/forkrun/enrichment.go:322, 371 (`updates := map[string]any{...}` 367), 421; enrichment_hold.go:95; enrichment_marker.go:193; enrichment_migration.go:61; enrichment_run.go:142, 162, 231 (`updates := map[string]any{...}` 227); store.go:63 | — | none found |
| other | internal/dao/chat.go:114 | `Select("*").Create(chat)` | `chat` table only | — | not KB/Task |
| other | internal/dao/document.go:82 | `DocumentDAO.Update` = `Save(document)` | `document` whole row | `codegraph callers DocumentDAO.Update` → 0; `git grep documentDAO\.Update\(` non-test → none | whole-row, NO caller |

No `clause.OnConflict{UpdateAll: true}` anywhere in non-test Go (grep `UpdateAll` → none). The task upserts (Q3 G3/G4) update named columns only.

### Q4b. Column-scoped writers of `knowledgebase` (not whole-row; listed so the set is complete)

From the window scan (the 20 hits minus internal/dao/file.go:602, a `file` row with `SourceType: "knowledgebase"`, and importer.go:654, in Q4a): internal/admin/user_delete.go:1166 (doc_num/chunk_num/token_num CASE exprs), internal/dao/connector.go:369 (counters), internal/dao/kb.go:144 `UpdateByID(map)`, kb.go:452 `AtomicIncreaseDocNumByID`, kb.go:462 `DecreaseDocumentNum`, internal/dao/migration.go:747 `Update("parser_config", ...)` (migration), internal/service/chunk/chunk.go:1874, 1909 (counters), internal/service/dataset/crud.go:710 (`Delete`), internal/service/dataset/fork_routes.go:352 (`extColumns` from `forkExtColumns(req)`), fork_routes.go:700 (`updates := map[string]interface{}{}` 584), internal/service/dataset/update.go:470 (`updates := make(map...)` 215, read under `lockAccessibleDatasetForUpdate` 187), internal/service/dataset/metadata.go:175 `kbDAO.UpdateByID(..., {"parser_config": parserConfig})` (whole `parser_config` value, unlocked read-modify-write per register line 5922-5925), internal/service/document/document_crud.go:188, 426, 556, internal/service/document/document_parse.go:596, 615, internal/service/ingestion_task_service.go:352 (counters).
None of these maps is built from a full struct; a future `vision_generation` column is written only if a map names it (INFERRED from the map literals read; `kbDAO.UpdateByID` callers' maps beyond metadata.go:175 not enumerated).

### Q4c. The four RC-338/339 analogue sites

The line numbers in the register (docs/develop/production_bug_register.md:5790-5791: `internal/dao/kb.go:491`, `:505`, `document_ingest.go:128`, `document_crud.go:128`) are the PROD fork's own Go tree, not the lab's:

| cited site | what it is in prod (`git -C /home/jo/rf/ragflow_p1 show 55f918263:<file>`, same at 674a95a49) | lab HEAD counterpart | whole-row writer of run / parser_config in the lab? |
|---|---|---|---|
| internal/dao/kb.go:491 | `KnowledgebaseDAO.UpdateParserConfig`: `First(&kb)` unlocked, `mergeConfig`, `Update("parser_config", merged)` | absent: `rtk proxy git grep -n "UpdateParserConfig"` in lab internal → none; lab kb.go:483 is `GetFieldMap` (reader), :506 `GetByNameInUserTenants` (reader) (confirms register line 5922-5923) | NO site. Whole-value `parser_config` writers in the lab are `UpdateDataset` (update.go:470, locked read at 187) and `UpdateMetadataConfig` (metadata.go:175, unlocked) — column-scoped, not whole-row |
| internal/dao/kb.go:505 | `KnowledgebaseDAO.DeleteFieldMap`: same unlocked read-modify-write of `parser_config` | absent (`grep DeleteFieldMap` → none) | NO site |
| internal/service/document/document_ingest.go:128 | delete-only branch: `documentDAO.UpdateByID(doc.ID, {"run": run, "progress": 0})` (column map passing a `run` read earlier) | lab document_ingest.go:115-140 is the skip/toggle loop; `rtk proxy grep -n -E '"run"\|Run:' document_ingest.go document_crud.go` → no hit | NO `run` write in that file |
| internal/service/document/document_crud.go:128 | `UpdateDocument`: `document.Run = req.Run` … `s.documentDAO.Update(ctx, dao.DB, document)` (= `Save`, whole row) | lab `UpdateDocument` (document_crud.go:111-148): reads the row (117), `validateImmutableDocumentFields` (124-133), returns at 135-136 unless `req.Name`, then `updateDocumentNameOnly` (145); no `document.Run =` (`git grep 'document\.Run = '` → none); `DocumentDAO.Update` has no caller | NO whole-row writer (dead `DocumentDAO.Update`) |

## Q5. Does vendored `migrate_db()` / `init_database_tables()` run in a lab process?

VERDICT: NO lab process runs them; Go `--migrate` is the only schema applier for the lab database.

Evidence:
1. Vendored definitions and callers (`grep -rn -E "migrate_db\(|init_database_tables|init_web_db" vision_sidecar/vendor --include=*.py`): `api/db/db_models.py:1061-1062` (`init_database_tables`, calls `migrate_db()` at 1084), `migrate_db` def 2586; callers only `api/db/init_data.py:303` (`__main__`, 302) and `api/ragflow_server.py:117`. Neither module is imported by any canonical file (`grep -n -E "init_data|ragflow_server|migrate_db|init_database_tables" vision_sidecar/canonical*.py` → only a comment at canonical_validate.py:43). No module-level call in db_models.py.
2. Lab Python entry points are only the Go-launched scripts listed in Q2c. Their loaders:
   - `canonical.py` modes index/enrich/vg/abstain/parse: `load_index_modules` / `load_chunk_service` set `peewee.Database.connect = deny` and `peewee.Database.execute_sql = deny` before any fork import (`canonical_bootstrap.py:588-589, 714-715`) and point `RAGFLOW_CONFIG` at an inert conf (`write_inert_config`, 378-383: mysql port 1, user `denied`).
   - plan/admit: `load_plan_modules` same guard (`canonical_bootstrap.py:804-805`).
   - query/probe: `load_query_modules` same guard (`canonical_bootstrap.py:769-770`); `ProbeWorker` subclasses `cq.Worker` (canonical_probe.py:172-174 → canonical_query.py:646-650).
   - validate: `load_validate_modules` imports only `api.utils.validation_utils` and execs extracted helpers (canonical_validate.py:230-252).
   - answer: `load_answer_modules` imports `api.db.db_models` against the real lab database (canonical_answer.py:258-300) but never `init_settings()`/`init_database_tables`; it reads `information_schema.columns` (`lab_schema`, 202-208) and masks fork columns absent from the lab (`narrow_models`, 171-199); refuses any `api.apps` import (`BoundaryError("api_apps_imported")`).
3. Lab containers: `docker/Dockerfile.go-lab-app` `ENTRYPOINT ["/ragflow-go/bin/ragflow_server"]`; `docker/compose.go-app.yml:82` `--api`, `:150` `--ingestor`, `:182` `--admin --init-superuser` (no entrypoint override, no Python command). `docker/compose.go-stack.yml` commands are mysql/minio/nats/kvrocks only (28, 53, 75, 93-94). `docker/compose.go-lab.yml` is Qdrant only. (`docker/entrypoint.sh` runs `bin/ragflow_server --migrate` at 117 and Go modes; not referenced by compose.go-app.yml.)
   All lab compose files (`rtk proxy grep -n -E "command:|entrypoint:" docker/compose.*.yml`): the only Python entrypoints are `compose.chat-stub.yml:33` (`/stub/chat_stub.py serve`), `compose.go-egress.yml:410` (`/q1e/q1e_model_server.py`), `:448` (`/q1e/q1e_qdrant_proxy.py`), `compose.gate-v-oracle.yml:112` (oracle, item 5), `compose.w2a-step0.yml:62-63` and `compose.w2a-paid.yml:65-66` (`/sidecar/harness/w2a_step0.py`). `grep -n -E "init_database_tables|migrate_db|init_data|db_models"` over chat_stub.py, q1e_model_server.py, q1e_qdrant_proxy.py, w2a_step0.py → no hit; w2a_step0 runs `canonical_answer.AnswerWorker` (w2a_step0.py:933) on the lab database as SELECT-only user `golab_answer` (56), i.e. the answer loader of item 2, which never calls them.
4. Go applier: `cmd/ragflow_server.go:674-679` `migrate := serverType == common.ServerTypeMigrate` → `dao.InitDB(ctx, migrate)`; `internal/dao/database.go:443` `migrateSchema` (RunMigrations, AutoMigrate of `autoMigrateModels()`, then data migrations). Hand-ALTER precedent for a NOT NULL DEFAULT 0 int: `internal/dao/migration.go:1464-1478` `migrateForkSettingsGeneration` (`ALTER TABLE fork_dataset_profile ADD COLUMN settings_generation bigint NOT NULL DEFAULT 0`) — note it lives in migration.go, not database.go.
5. Exception outside lab processes: `vision_sidecar/harness/oracle_run.py:313-314` calls the vendored `init_database_tables()`, but against the throwaway oracle stack (`harness/oracle_common.py:57` mysql `oracle_rag` on host `oracle-mysql`; `harness/oracle.sh:17` compose project `ragflow-go-oracle`, `docker/compose.gate-v-oracle.yml`), not the lab database.

## Q6. Vendored Peewee SELECTs of `knowledgebase` / `task` in lab modes

VERDICT: no lab mode issues a Peewee SELECT on `knowledgebase` or `task` against the lab database today; the reads are adapted or denied. Today the vendored models carry no `vision_generation` (Q2b), so there is no column mismatch now; rows below describe what a re-vendored model meets.

| mode | KB/Task read in the vendored path | how the lab serves it | evidence |
|---|---|---|---|
| index, enrich, abstain, parse (`canonical.py`) | `TaskService.get_by_id` (append path), `KnowledgebaseService.*`, `DocumentService.*` | ORM denied (`connect`/`execute_sql = deny`); index adapters `TaskService.get_by_id`/`update_chunk_ids` → gateway (canonical_index.py:582-597); parse mode sets `executor.TaskService/KnowledgebaseService/DocumentService = Closed()` (canonical_bootstrap.py:607-608) | any un-adapted SELECT raises `deny`, it never reaches MySQL |
| vg | `task_handler.KnowledgebaseService.get_by_id` (task_handler.py:639-641 per canonical_vg.py:21) | adapter `dataset_lookup(self.request)` (canonical_vg.py:265, 382); ORM denied (`load_index_modules`) | — |
| plan | `_queue_tasks`: `KnowledgebaseService.get_by_id`, `TaskService.get_tasks`, `bulk_insert_into_db(Task, ...)` | `Knowledgebases(Closed)`/`Tasks(Closed)` adapters and a recording `bulk_insert` (canonical_plan.py:231-262); ORM denied | a re-vendored `get_vision_state` call resolves to `deny` (Q2c) |
| admit | none (`queue_tasks` not called, canonical_admit.py:9) | ORM denied | — |
| query, probe | `KnowledgebaseService.get_by_ids`/`get_by_id` (search.py:502, 903, 1273) | `install_kb_adapters` serves Go-sent rows (canonical_query.py:529-552, 555); `DocumentService.get_by_ids` adapted (558-563); ORM denied | a re-vendored `KnowledgebaseService.get_vision_generations` (prod search.py:294) is a new method, not adapted → `deny` (INFERRED, not run) |
| answer | `KnowledgebaseService.get_by_ids` (dialog_service.py:621, 5104, 5271; search.py), `get_field_map` (dialog_service.py:1387 → knowledgebase_service.py:456 `cls.get_by_ids`), `get_by_id` (vision_pipeline.py:159); no `TaskService` call in the answer-path modules (`grep -o -h -E "DocumentService\.\w+\|TaskService\.\w+\|KnowledgebaseService\.\w+"` over search/dialog_service/vision_pipeline/conversation_service/user_service/citation_attribution/reference_payload/_generation_params → only `DocumentService.get_by_ids`, `KnowledgebaseService.get_by_id/get_by_ids/get_field_map`) | `cq.install_kb_adapters` (canonical_answer.py:342); the ORM is LIVE on the lab DB here, narrowed: a fork column absent from `information_schema.columns` is removed from the model and replaced by `MaskedColumn` (canonical_answer.py:171-199), so a whole-model select names only present columns and an explicit access of the masked column raises `SideEffectDenied`; a fork table absent from the lab fails start-up (`schema_unclassified`, 184-185) | a re-vendored `Knowledgebase.vision_generation` without the lab column: masked, not an SQL error; any explicit read (e.g. prod search.py:294 `get_vision_generations` selecting `cls.model.vision_generation`) → `SideEffectDenied` (INFERRED from the masking code, not run). Transitive imports beyond the listed modules not walked (PARTIAL) |
| validate | none (only `validation_utils` + extracted helpers) | no ORM | — |

Recorded answer-mode SQL (retained step-0 `sql_observer` recordings, vendored fork commit `d0cfeec3800d` per their `provenance` line, i.e. an OLDER vendor than today's `22bb64331`):
- `docs/develop/audits/vision_critical_path_20261018/w2a/step0_run1/step0_sql.txt` (148 lines): worker `FROM` tables = conversation, dialog, document, llm, tenant_langfuse, tenant_llm, tenant_model, tenant_model_instance, tenant_model_provider; 54 statements `JOIN knowledgebase`; 0 mention `task`.
- `.../w2a/paid/step23c/paid_sql.txt`: same tables; 115 statements `SELECT t1.<document columns>, t2.tenant_id FROM document AS t1 INNER JOIN knowledgebase AS t2 ON (t2.id = t1.kb_id) WHERE (t1.id = %s) LIMIT %s` (shape of vendored doc_metadata_service.py:433/601/891 `Document.select(Document, Knowledgebase.tenant_id).join(Knowledgebase, ...)`); knowledgebase columns used: `id`, `tenant_id` only; 0 mention `task`.
- The KB SELECT in those summaries (`step0_summary.txt:7`, `paid_summary.txt:8`) is the harness's Go-role statement, not the worker's.
So in the recorded runs answer mode touches `knowledgebase` only through a join naming `id`/`tenant_id`, and never `task`. Whether today's vendor or a re-vendored one adds statements is not recorded (PARTIAL).

Harness (not a lab process): `vision_sidecar/harness/oracle_run.py:267` `TaskService.get_task(task_id)`, `:373` `Task.select().where(Task.id == ...)`, `:376` `Knowledgebase.select().where(Knowledgebase.id == ...)` (the earlier-noted 364/367 have moved to 373/376). They run against the oracle database whose schema the same vendored `init_database_tables()` builds (oracle_run.py:313-314), so model and schema come from one source there.
