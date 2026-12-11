# RC-641: call-path trace of the vendored `_store_get` (2026-12-11, lab lead)

Question (register RC-641, "Widened"): which callers of the vendored `_store_get` exist, and does any of them run in
the lab? The answer decides whether the silent `except Exception: return None` stays class D.

Method (`feedback_lab_reach_is_call_path`): walk `codegraph callers` upward from each `_store_get` call site to a
terminal. A terminal is (a) a canonical mode entry (`vision_sidecar/canonical*.py`), (b) a cited guard, (c) a
vendored route or process the lab does not serve or run, or (d) no caller. Test-only callers and the
`docs/.../u0_revendor_20261206` copies are dropped. Serena is blind to sidecar Python, so name uses were also swept
with `grep -rn` over `vision_sidecar` (imports, the sync wrapper, method values).

## 1. The function

`vision_sidecar/vendor/rag/advanced_rag/knowlege_compile/dataset_nav.py:183-198`: the same silent swallow as prod
(`except Exception: return None`, no log).

## 2. Call sites (all in `dataset_nav.py`)

| Line | Enclosing function |
|---|---|
| 924, 946, 992 | `upsert_dataset_nav_doc` (`:860`, nested `place_under_lock` `:920`) |
| 1081, 1090 | `_remove_dataset_nav_doc_locked` (`:1073`) |
| 1159 | `_cleanup_empty_cluster` (`:1152`; called only from `:1101`, `:1189` in this file) |
| 1280, 1293, 1322 | `_maybe_split_cluster` (`:1192`; called only from `:980`, inside the upsert) |

Edges inside the file (sol r1 F5): the upsert's replace branch calls `_remove_dataset_nav_doc_locked` (`:929`);
`remove_dataset_nav_doc` calls it under the lock (`:1138`); `remove_dataset_nav_doc_sync` wraps
`remove_dataset_nav_doc` (`:1965`).

So the reach question reduces to three entries: `upsert_dataset_nav_doc`, `_remove_dataset_nav_doc_locked`, and
`remove_dataset_nav_doc` (`:1112`) with its wrapper `remove_dataset_nav_doc_sync` (`:1955`).

## 3. Chains, each walked to a terminal

| # | Chain (upward) | Terminal |
|---|---|---|
| C1 | upsert ← `run_tree_templates` (`chunk_post_processor.py:1099`) ← `run_document_structure_compile` (`:1171`) ← `run_document_post_chunking_if_last` (`:1290`) ← `TaskHandler._run_document_post_chunking_if_last` (`task_handler.py:1183`) ← `TaskHandler._run_standard_chunking_impl` (`:1054`, `:1168`) ← `_run_standard_chunking` (`:1010`) ← `TaskHandler.handle` (`:370`) ← `handle_task` ← `TaskManager.run_refactored_task` / `dry_run_task` ← `task_executor.handle_task` / `task_manager` ← `main` (sol r1 F3) | (b)/(c): no canonical mode calls `TaskHandler.handle` or `_run_standard_chunking`. Modes that build a `TaskHandler` call only named methods: index `_build_toc` / `_process_toc_thread` (`canonical_index.py:926`), vg `_run_visual_graph` (`canonical_vg.py:470`), enrich `_run_artifact_enrichment` (`task_handler.py:707-1003`, whose body calls no nav, structure or post-chunking function). Bootstrap parse calls `ChunkService.build_chunks` with "no TaskHandler" (`canonical_bootstrap.py:676`) and `docStoreConn = Closed()` (`:603`). Plan mode refuses any configured compilation-template group as `structure_compile` (`canonical_plan.py:419-423`). One non-canonical lab caller exists (sol r1 F6): the Gate V oracle harness `vision_sidecar/harness/oracle_run.py:275` runs `TaskManager.run_refactored_task` against throwaway stores (`docker/compose.gate-v-oracle.yml`); it is a test harness, not a served mode. |
| C2 | upsert ← `_upsert_dataset_nav_from_page_index` (`runner.py:264`) ← `run_structure_compile_over_batches` (`runner.py:562`) ← C1's `run_document_structure_compile` (`chunk_post_processor.py:1192`) or C3's `_run_templates` (`compiler.py:679`) | As C1 / C3 |
| C3 | upsert ← `Compiler._compile_tree_templates` (`rag/flow/compiler/compiler.py:507`) ← `Compiler._invoke` (`:645`) ← `rag/flow/base.py:46` ← `Pipeline.run` (`pipeline.py:133`, `:154`) ← `task_executor.run_dataflow` (`task_executor.py:2609`) and `DataflowService.run_dataflow` (`dataflow_service.py:113`, `:121`) ← `TaskHandler._run_dataflow` (`task_handler.py:386`) ← `handle`; `Pipeline` is also built at `canvas_app.py:224` and `agent_api.py:1696` (sol r1 F2) | (c): bootstrap loads `rag.flow` transitively (task_executor → task_manager → dataflow_service), so the terminal is the call path, not the import: every top is C1's `handle` / executor `main` or a vendored REST route, and no canonical mode calls any of them. Go runs its own components (`internal/ingestion/component/`; "rag.flow" there appears only in port comments, `parser.go:18`, `tokenizer.go:18`) |
| C4 | upsert ← `generate_nav` (`dataset_api_service.py:4836`) ← `generate_dataset_nav` (`restful_apis/dataset_api.py:1258-1261`, `POST /datasets/<id>/navigation`, call `:1277`) | (c): a vendored REST route. The Go router registers only the navigation GETs (`internal/router/router.go:407-409`) |
| C5 | `_remove_dataset_nav_doc_locked` ← `delete_under_lock` (`dataset_api_service.py:4569`, call `:4605`) ← `delete_nav_node` (`dataset_api_service.py:4509`, call `:4624`) ← `DELETE /datasets/<id>/navigation/<path:name>` (`restful_apis/dataset_api.py:1229`, call `:1239`; RC-641's original finding) | (c): as C4, no Go navigation DELETE |
| C6 | `remove_dataset_nav_doc_sync` ← `rerun_agent` (`restful_apis/agent_api.py:1271-1274`, `POST /agents/rerun`, `:1302`) | (c): a vendored REST route |
| C7 | `remove_dataset_nav_doc_sync` ← `DocumentService.detach_document_qdrant_ownership` (`document_service.py:1033`) ← `_purge_document_chunks` (`:1732`) ← `remove_document` (`:828`), `_fail_stale_generation` (`:2135`) and `_sync_progress` (`:1918`) | (c): `remove_document` callers are vendored REST and file services (`file2document_api.py:74`, `dataset_api_service.py:652`, `file_api_service.py:440`, `file_service.py:1271`). `_fail_stale_generation` ← `_settle_into_done` ← `_sync_progress` ← `update_progress` / `update_progress_immediately`, whose callers are the vendored `api/ragflow_server.py:66` and `PipelineOperationLogService.create` (`pipeline_operation_log_service.py:191`, a SQL write). Walked further (sol r1 F4): `create` ← `task_executor.run_dataflow`, `handle_task` (`task_executor.py:3704`) and `DataflowService._record_pipeline_log`; `file_service.delete_docs` ← `connector_service.py:238`, `:276` and `document_api.py:1348`. Every top is C1's executor, a vendored REST route or the connector service, none called by a canonical mode. The real `DocumentService` is live in abstain (`canonical_abstain.py:312`, `:341`), enrich (`canonical_enrich.py:983`), index (`canonical_index.py:561`) and query (`canonical_query.py:571`), but none of them calls `remove_document`, `_sync_progress`, `update_progress`, `update_progress_immediately` or `_fail_stale_generation`; bootstrap's `Closed()` (`canonical_bootstrap.py:607-608`) covers only the executor module's own bindings |

Process boundary (`docker ps`, 2026-12-11): the lab runs the Go binary in api, ingestor and admin, plus the chat
stub, egress proxies and web. No container runs the vendored `api/ragflow_server.py` or `rag/svr/task_executor.py`
as a server or worker, and the lab app compose files (`compose.go-app.yml`, `compose.go-lab.yml`,
`compose.go-stack.yml`) name neither. The one exception is `docker/compose.gate-v-oracle.yml`: its own project
(`ragflow-go-oracle`) with anonymous volumes runs `harness/oracle_run.py`, which calls
`TaskManager.run_refactored_task` against throwaway MySQL, Redis, Qdrant and MinIO (header `oracle_run.py:1-17`).
It is an acceptance oracle, not a deployed path, so a swallow there affects only the oracle's own run ("not run",
class D). A sweep of non-vendor Python (`vision_sidecar`, `tools`) for the chain tops (`run_refactored_task`,
`dry_run_task`, `handle_task`, `Pipeline(`, `remove_document`, `.update_progress`, `_run_standard_chunking`,
`TaskHandler(`) finds only this harness, the named-method `TaskHandler` constructions in index, vg and enrich, and
comments (`canonical_bootstrap.py:675`, `canonical_index.py:4`).

## 4. Go twin

Corrected after sol r1 F1 (r0 wrongly said Go has no twin). The Go twin is `NavService` in
`internal/service/nlp/datasetnav.go`, built at `internal/server/bootstrap/agent.go:87` and reached from the
knowledge-compile consumer (`internal/ingestion/knowledge_compile/consumer.go:1916` → `UpsertDoc`). Its placement and
removal read back rows through `navSearch` / `de.Search`, where `_store_get` sits in Python:
- `UpsertDoc` (`:921`): the existing-row read (`:959-968`) and every later read return the error (`:933`, `:942`,
  `:966`, `:1016`, `:1030`, `:1131`);
- `cleanupEmptyCluster` (`:1219`), `findBestCluster` (`:1272`), `maybeSplitCluster` (`:1340`): reads return the
  error (`:1224`-`:1259`, `:1294`, `:1342`-`:1385`, `:1475`);
- `RemoveDoc` (`:1850`), `findClusterContainingDoc` (`:1881`), `removeDocFromCluster` (`:1917`), `deleteNavDoc`
  (`:1812`): reads return the error (`:1814`-`:1925`).

The only fallbacks are the tokenizer (`:951`, `:955`, `:1106`, `:1110`, `:1500`, `:1504`: empty or failed
tokenization falls back to the raw text) and the LLM description merge, which keeps the stored text with a warning
(`:1662`). Neither is a store read. The helpers pass errors up too: `navSearch` (`:186-227`) returns `docEngine()`
and `de.Search` errors (a nil result is empty rows, not an error), and `navScan` (`:758`) returns `navSearch`'s
error. The other ignored-error forms in `:921-1950` are a stored-payload JSON parse (about `:983`, `:1617`) and the
merge's tokenize/embed fallbacks (about `:1634-1641`), none a store read. The Go twin does not carry the silent
swallow. Not read: whether an engine's `Search` turns a missing collection or index into empty rows (engine level,
outside this entry). §4 is a lead read after sol r1; no reviewer has checked it.
`internal/service/nav/` is read-only routing (`ChunkAggRouter.Route`, `NavServiceRouter.Route`).

## 5. Verdict

RC-641's widened part stays **D**. Every caller chain of the vendored `_store_get` ends at a vendored route, process
or pipeline the lab does not serve or run (C3-C7), or at a canonical-mode guard (C1, C2: no `TaskHandler` in
bootstrap, `Closed()` doc store, plan refusal `structure_compile`). No canonical mode reaches it; the only
non-canonical lab caller is the Gate V oracle harness on throwaway stores (C1, §3 process boundary). The Go twin (§4) returns every store
read error. No prod relay change: the prod fix stays with the RC-634 fix unit.

Review: sol r1 (`codex-code-reviewer`, `rc641_review_sol_r1.md`) REVISE, conclusion held; F1-F7 folded in
this revision (F1 §4 rewritten and the twin read; F2-F4 chains walked to their tops; F5-F7 edges and cites).

Not done: the vision-rag callees of enrich mode were not walked downward. The upward walk from every `_store_get`
entry found no caller under `rag/vision_rag` or `rag/advanced_rag/artifact_enrichment`, so that walk is redundant
for this question.
