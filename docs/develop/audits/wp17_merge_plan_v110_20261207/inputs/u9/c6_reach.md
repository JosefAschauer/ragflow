# C6 reach trace: canvas debug / dataflow preview in vendored fork code

Branch: spike/go-qdrant-rc1. Read-only. No repository file edited. No pytest run. Python was run only as a static AST walk (`python3 -B -I`) over the source files.

## Answer

No file in the list is reachable by call path from a canonical mode to the canvas debug or dataflow preview code. Several files are reached by import side effect only: `agent/canvas.py`, `rag/flow/pipeline.py`, `rag/svr/task_executor.py`, `rag/svr/task_executor_refactor/constants.py`, `rag/svr/task_executor_refactor/dataflow_service.py`, `api/db/services/task_service.py` and `api/apps/restful_apis/agent_api.py`. `api/apps/canvas_app.py`, `api/apps/restful_apis/bot_api.py` and `api/apps/restful_apis/task_api.py` are not in the import closure at all.

The debug and preview code itself is reached only from HTTP route handlers (`canvas_app`, `agent_api`), from the legacy executor main loop (`task_executor.handle_task`), from the refactored `TaskManager` loop, and from `DocumentService.run`. None of these is called by any canonical mode.

## Method

1. Canonical mode entries are the non-test `vision_sidecar/canonical*.py` modules plus `lab_imports.py`. `canonical.py` dispatches to `index`, `enrich`, `abstain`, `vg`, `query`, `plan`, `probe`, `admit`, `answer` and `validate`.
2. Import closure: a static `ast.walk` over every `import`, `from ... import` and literal `importlib.import_module` in those entries, following sidecar top-level modules and `vendor/` modules, including parent packages. The walk is over-approximate because it counts function-local imports as edges. Output: `/tmp/claude-1000/s/526784518032/scratchpad/c6_graph.py` and `c6_closure.json`.
3. Call level, by grep over `vendor/` non-test code and `codegraph callers`. `codegraph` callers were truncated for some names, so the grep sweep is the authority for those.
4. Mode-to-handler wiring: `canonical_bootstrap.py` loaders (`_import_executor`, `load_index_modules`, `build_recording_context`, `load_chunk_service`, `load_query_modules`, `load_plan_modules`), and the direct method calls in `canonical_index.py`, `canonical_enrich.py`, `canonical_vg.py` and `canonical_bootstrap.py`.

## Where the debug and preview code sits

- `vendor/api/db/services/task_service.py:42` — `CANVAS_DEBUG_DOC_ID = "dataflow_x"`
- `vendor/api/db/services/task_service.py:1020-1055` — `queue_dataflow`. The debug branch is at 1041 and 1043. The only callers are listed under the per-file entries.
- `vendor/rag/flow/pipeline.py:33` — `Pipeline.__init__` drops `doc_id` when it equals `CANVAS_DEBUG_DOC_ID`.
- `vendor/rag/svr/task_executor.py:2581-2610` — `run_dataflow`. The debug branch is at 2610. Callers are `do_handle_task` at 3244 and 3294.
- `vendor/rag/svr/task_executor.py:3230-3244` — `do_handle_task`. Its debug branch at 3243 calls `run_dataflow`.
- `vendor/rag/svr/task_executor.py:356-396` — `collect`. Its check against `CANVAS_DEBUG_DOC_ID` is at 396. `collect` is called at 3626 inside `handle_task` (3618).
- `vendor/rag/svr/task_executor_refactor/dataflow_service.py:95-123` — `DataflowService.run_dataflow`. The debug branch is at 123.
- `vendor/rag/svr/task_executor_refactor/task_handler.py:227-300` — `TaskHandler.handle_task` (229) calls `handle()`. `handle()` (249) reaches `_run_dataflow` at 296 and 300. `_run_dataflow` (380) constructs `DataflowService` at 382 and calls `run_dataflow` at 386.
- `vendor/api/apps/restful_apis/agent_api.py:1326` (inside `rerun_agent`, 1274) and `:1696-1708` (inside `agent_chat_completion`, 1473). Both are route handlers.
- `vendor/api/apps/canvas_app.py:224-225` (inside `run`, 194) and `:366` (inside `rerun`, 320). Both are route handlers.
- `vendor/api/apps/restful_apis/task_api.py:77` — `_cancel_task` (53). A route handler.
- `vendor/api/db/services/document_service.py:2530` — `DocumentService.run` (2508) calls `queue_dataflow`.

## Per file

FILE: `vendor/agent/canvas.py`
VERDICT: REACHABLE by import only. The debug or preview code is NOT REACHABLE.
EVIDENCE:
- Import chain: `canonical_bootstrap.py:723` (`load_index_modules`) → `rag/svr/task_executor.py:29` (`from ...task_manager import TaskManager`) → `task_manager.py:37` (`from ...task_handler import TaskHandler`) → `task_handler.py:63` (`from ...dataflow_service import BillingHook, DataflowService`) → `dataflow_service.py:38` (`from api.db.services.canvas_service import UserCanvasService`) → `api/db/services/canvas_service.py:22` (`from agent.canvas import Canvas`).
- `agent/canvas.py` has no debug-mode code. Every `debug` hit (lines 387, 463, 468, 507, 510, 525, 600, 640, 663) is a `logging.debug` call.
- `Canvas(` is constructed only at `canvas_service.py:374, 379` (in `completion`), `agent_api.py`, `bot_api.py` and `canvas_app.py`. No canonical file mentions `canvas`, `Canvas` or `Pipeline(` (grep over `canonical*.py` and `lab_imports.py`: 0 matches for `canvas|dataflow|Pipeline\(|queue_dataflow`).
- INFERRED: `canvas_service.completion` is not called from a canonical path. This follows from the grep above, but I did not trace `completion`'s callers in full.

FILE: `vendor/api/apps/canvas_app.py`
VERDICT: NOT REACHABLE.
EVIDENCE:
- Not in the static import closure of any canonical entry (closure walk over `canonical*.py` and `lab_imports.py`).
- `api/apps/backward_compat.py:53` imports `agent_api, chat_api, chunk_api, dataset_api, document_api, file2document_api, file_api, openai_api`. It does not import `canvas_app`.
- Debug sites `canvas_app.py:224-225` (`run`) and `:366` (`rerun`) are route handlers. Their only route is Flask/Quart registration.

FILE: `vendor/api/apps/restful_apis/agent_api.py`
VERDICT: REACHABLE by import side effect only. The debug or preview code is NOT REACHABLE by call.
EVIDENCE:
- Import chain (INFERRED for the trigger, read for each link): `rag/svr/task_executor_refactor/chunk_post_processor.py:1131` lazily imports `api.apps.restful_apis.chunk_api` inside `run_document_structure_compile` (1119). Importing a `api.apps` submodule runs `api/apps/__init__.py`, and that file imports `api.apps.backward_compat` at line 386, which imports `agent_api` at `backward_compat.py:53`. The trigger is conditional on `run_document_structure_compile` running on a canonical path. It is called at `chunk_post_processor.py:1290`, inside `_maybe_run_raptor` (1262). I did not confirm that canonical index reaches `_maybe_run_raptor`, so this link is INFERRED.
- The debug sites are `rerun_agent` (1274, `queue_dataflow` at 1326) and `agent_chat_completion` (1473, `Pipeline` at 1696, `queue_dataflow` at 1704). Both are route handlers. Nothing in canonical code references `agent_api` (grep over `canonical*.py`: no match).
- Import-time effect: module-level route registration only. The debug function bodies do not run at import.

FILE: `vendor/api/apps/restful_apis/bot_api.py`
VERDICT: NOT REACHABLE.
EVIDENCE:
- Not in the static import closure. Not imported by `api/apps/__init__.py`, `backward_compat.py`, or any reached module.
- Contains no `CANVAS_DEBUG_DOC_ID`, `queue_dataflow` or `Pipeline(` reference. Its only `Canvas(` at line 287 is the bot chat path.

FILE: `vendor/api/apps/restful_apis/task_api.py`
VERDICT: NOT REACHABLE.
EVIDENCE:
- Not in the static import closure.
- `task_api.py:77` (`_cancel_task`, 53) compares `doc_id` to `CANVAS_DEBUG_DOC_ID` and `GRAPH_RAPTOR_FAKE_DOC_ID`. This is a route handler only.

FILE: `vendor/api/db/services/task_service.py`
VERDICT: REACHABLE by import. The `queue_dataflow` debug branch is NOT REACHABLE by call.
EVIDENCE:
- Imported by canonical code: `canonical_index.py:562` (inside a function, `from api.db.services.task_service import TaskService`); and `canonical_bootstrap.py:787-788` (`PLAN_MODULES` entry `("task_service", ...)`, loaded by `load_plan_modules`).
- Plan mode calls `queue_tasks` (`canonical_plan.py:509`, `fork["task_service"].queue_tasks(...)`). `queue_tasks` does not call `queue_dataflow`. The only `queue_dataflow(` call sites in vendor non-test code are:
  - `agent_api.py:1326` (`rerun_agent`, route)
  - `agent_api.py:1704` (`agent_chat_completion`, route)
  - `canvas_app.py:225` (passed as a value to `thread_pool_exec`, route) and `canvas_app.py:366` (`rerun`, route)
  - `document_service.py:2530` (`DocumentService.run`, 2508)
- `DocumentService.run` has one non-test caller: `scripts/audit_vision_image_refs.py:157`. That is a script, not a canonical mode. Searched with `grep` for `DocumentService\.run\(` over `vendor/` non-test code.

FILE: `vendor/rag/flow/pipeline.py`
VERDICT: REACHABLE by import. The `Pipeline.__init__` debug branch (line 33) is NOT REACHABLE by call.
EVIDENCE:
- Import chain: `dataflow_service.py:36` (`from rag.flow.pipeline import Pipeline`), which is module-level and reached as in file 7 above.
- `Pipeline(` is constructed in exactly four non-test places: `rag/svr/task_executor.py:2600` (`run_dataflow`), `rag/svr/task_executor_refactor/dataflow_service.py:113` (`DataflowService.run_dataflow`), `api/apps/restful_apis/agent_api.py:1696` (route), `api/apps/canvas_app.py:224` (route). Plus `rag/flow/tests/client.py:51`.
- `run_dataflow` (task_executor 2581) is called only from `do_handle_task` (3244, 3294). `do_handle_task` is called only from `handle_task` (3648, 3660). `handle_task` (3618) is called from `task_manager()` (3904, 3908), which is the executor's main loop started under `__main__` (4038).
- `DataflowService.run_dataflow` is called only from `task_handler.py:386`. `_run_dataflow` is called only from `handle()` (296, 300). `handle()` is called only from `TaskHandler.handle_task` (`task_handler.py:229`). `handle_task` is called only from `TaskManager.run_refactored_task` (`task_manager.py:106`) and `TaskManager.dry_run_task` (`task_manager.py:163`). These are reached from `task_executor.handle_task` (3651, 3656) and from `harness/oracle_run.py:259-275` (`run_task`). The harness is not a canonical mode.
- Grep over `vendor/` non-test code for `handle_task\(`, `\.handle\(\)`, `_run_dataflow\(`, `run_dataflow\(`, `do_handle_task\(`, `run_refactored_task\(`, `dry_run_task\(` shows no call from canonical code. Also grep for string dispatch (`"handle"`, `"run_dataflow"`, etc.): no match.
- The canonical modes call these `TaskHandler` methods directly, and none of them is a dataflow entry: `_build_toc` (`canonical_index.py:926-970`), `_run_artifact_enrichment` (`canonical_enrich.py:1011`), `_run_visual_graph` (`canonical_vg.py:470`). `ChunkService.build_chunks` is called from `canonical_bootstrap.py:687`.

FILE: `vendor/rag/svr/task_executor.py`
VERDICT: REACHABLE by import (executor module imported by index, chunk and build-recording loaders). The debug or preview functions `run_dataflow` (2581), `do_handle_task` (3230) and `collect` (356) are NOT REACHABLE by call.
EVIDENCE:
- Import: `canonical_bootstrap.py:393` (`_import_executor`) is called from `load_chunk_service` (610-ish) and `load_index_modules` (723). `build_recording_context` (590-599) imports the `task_executor_refactor` package. The module's top-level `if __name__ == "__main__":` (4038) is not run on import.
- Canonical use of the executor module is limited to attribute access: `canonical_index.py:465-466` (`executor._effective_vision_parser_config`, `executor.vision_sidecar_required`), `canonical_index.py:957` (`executor.run_vision_sidecar`), `canonical_enrich.py:340` (`executor._effective_vision_parser_config`), and attribute setting in `canonical_bootstrap.py:599-620`. No canonical code calls `run_dataflow`, `do_handle_task`, `handle_task` or `collect`.
- The task-type branches (`task_executor.py:3243`, `3294`) and the debug check in `collect` (396) are reached only from `handle_task` (3618), from the main loop (3908).

FILE: `vendor/rag/svr/task_executor_refactor/constants.py`
VERDICT: REACHABLE by import. It defines a constant only; it contains no debug or preview behaviour.
EVIDENCE:
- `constants.py:23` — `CANVAS_DEBUG_DOC_ID = "dataflow_x"`. This is the only content of the file that matters here.
- Imported at module level by `chunk_service.py:45` (`GRAPH_RAPTOR_FAKE_DOC_ID`), which is reached from `canonical_bootstrap.py:734` (`load_index_modules`) and `load_chunk_service`. Also imported by `task_handler.py:57` and `dataflow_service.py:48`.

FILE: `vendor/rag/svr/task_executor_refactor/dataflow_service.py`
VERDICT: REACHABLE by import (via `task_manager.py:28` and `task_handler.py:63`). The `run_dataflow` debug branch (line 123) is NOT REACHABLE by call.
EVIDENCE:
- Import chain: `canonical_bootstrap.py:723` (`load_index_modules`) → `task_executor.py:29` → `task_manager.py:28` and `:37` → `task_handler.py:63` → `dataflow_service.py`.
- `DataflowService.run_dataflow` (95) has one non-test caller, `task_handler.py:386` (`_run_dataflow`). That method is reached only from `handle()` (296, 300), and `handle()` only from `handle_task` (229). The chain to the canonical modes is absent for the reasons given under `rag/flow/pipeline.py` above.

## Impact checked

- CodeGraph `callers` ran for `queue_dataflow`, `run_dataflow`, `_run_dataflow`, `do_handle_task`, `handle_task`, `run_refactored_task`, `dry_run_task`, `Pipeline`, `Canvas`, `handle`, `_build_toc`, `_run_artifact_enrichment`, `_run_visual_graph`.
- CodeGraph `callers` truncated at 10 to 25 lines for several names. The authoritative enumeration is the grep sweep over `vendor/` non-test code (`grep -rn`), which is listed under each file.
- Serena: not used. Serena does not index sidecar Python.

## Not verified and what would change the verdict

- The import closure is over-approximate. It counts function-local imports. It cannot prove that a given lazy import runs on a canonical path. The verdicts above therefore rely on the call-level sweep, not the closure.
- A missed call site would look like a `getattr` lookup, a callback passed as a value, or a reflective `importlib` call with a computed name. I searched for string dispatch of the relevant names and found none in non-test vendor code. A computed-name dispatch I did not search for.
- `_maybe_run_raptor` (`chunk_post_processor.py:1262`) reaching `run_document_structure_compile` on the canonical index path is INFERRED. It only affects the agent_api import-side-effect verdict, not the debug-call verdict.
- `canvas_service.completion` callers were not traced in full. INFERRED that no canonical path calls it.

## Keys in the question

- `CANVAS_DEBUG_DOC_ID`: defined at `api/db/services/task_service.py:42` and `rag/svr/task_executor_refactor/constants.py:23`. Used in the NOT-REACHABLE sites above.
- `debug_chunk_cap`: no match in any `vision_sidecar/**/*.py` or `*.md` (`grep -rn`). No match in vendored code. `git grep` over tracked files finds it only in `internal/ingestion/component/chunker/image_upload_test.go`, which is a Go test unrelated to canvas debug.
- `queue_dataflow`: see `task_service.py` above.
- Dataflow debug or pipeline log: `PipelineOperationLogService` is used inside `run_dataflow` (task_executor 2596-2731) and `DataflowService`. Both are off the canonical path.

## Summary of the chain that would make a debug path reachable

The only chains that reach `run_dataflow`, `DataflowService.run_dataflow`, `Pipeline(...)` or `queue_dataflow` are:
1. `harness/oracle_run.py:259` → `TaskManager.run_refactored_task` → `TaskHandler.handle_task` → `handle` → `_run_dataflow` → `DataflowService.run_dataflow`. This is in the harness, not a canonical mode.
2. The executor main loop `task_manager()` (task_executor 3904) → `handle_task` (3618) → `do_handle_task` (3230) → `run_dataflow` (2581).
3. HTTP routes in `canvas_app.py` and `agent_api.py`.
4. `DocumentService.run` (document_service 2508), called from `scripts/audit_vision_image_refs.py:157`.

None of the four is called from `canonical*.py` or `lab_imports.py`.
