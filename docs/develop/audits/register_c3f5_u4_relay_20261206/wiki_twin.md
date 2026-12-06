# Wiki twin and reach check: prod D2 and D3 (register C3-F5 U4 relay, 2026-12-06)

Read-only. Prod source read from `git show c3f5/guarded-deletes:rag/svr/task_executor_refactor/dataset_wiki_generator.py`
(copy at scratchpad `prod_dwg.py`). Line numbers marked `prod:` are from that branch; `vendor:` are from the lab vendored copy.
The vendored copy is NOT identical to prod (`diff` differs; vendor is 1257 lines, prod 1285). Prod defect lines are cited from prod.

## Summary
- D2 (F54 history swallow): reach NONE. Go has no page-history delete at all, so the prod swallow cannot occur in Go's delete path. Class: UNSETTLED (operator call, see below).
- D3 (reset marker orphans): reach NONE. Go has no reset-all-wiki-state path and no `wiki_mode_meta` marker. Class: D.

## Reach (applies to both)
1. `_wiki_delete_deleted_doc_state` and `_wiki_reset_all_wiki_state` are called only from `run_wiki_incremental`
   (codegraph callers; prod:982, prod:1061; vendor:1033). Their only other callers are tests.
2. `run_wiki_incremental` is called only from `TaskHandler.handle` (vendor `task_handler.py:328`, branch `task_type == "wiki"` at vendor `task_handler.py:304-328`).
3. `TaskHandler.handle` is called from `TaskHandler.handle_task` (vendor `task_handler.py:216`), which is called by the
   `task_manager` worker loop in `vendor/rag/svr/task_executor.py:3548` (codegraph, INFERRED: the loop is the worker, not a canonical mode).
4. Canonical modes touch `TaskHandler` only through named methods, never `handle`/`handle_task`:
   - `vision_sidecar/canonical_index.py:923` (`TaskHandler(ctx)`, then `_build_toc`), `canonical_enrich.py:992` (`_run_artifact_enrichment`), `canonical_vg.py:455` (`_run_visual_graph`).
   - `vision_sidecar/canonical_bootstrap.py:675-676` states "no TaskHandler" for its own construction, "Same construction as TaskManager.run_refactored_task".
   - `canonical_bootstrap.py:427` imports `task_handler` as a module only.
5. Grep of `vision_sidecar/` (excluding vendor tests) for `wiki`, `dataset_wiki_generator`, `run_wiki_incremental` in `canonical*.py`: zero hits.
   The only non-vendor hit is `vision_sidecar/manifest.json:13` (`dynamic_import_files`) and its entry at manifest:3721.
   `vendor_tool.py` (~line 170-190) puts a file in `dynamic_import_files` when it contains an `import_module`/`__import__` call;
   the wiki module's only such call is `vendor:629` `__import__("time")`. So the manifest entry is not evidence of a runtime entry point.
6. Go spawns: the only `exec.CommandContext` in `internal/` and `cmd/` aimed at the sidecar is `internal/visioncanonical/caller.go:86`.
   It runs the canonical modes (`visioncanonical/*.go` name `canonical_*.py`). INFERRED: no Go path spawns `task_handler`, `task_manager` or `dataset_wiki_generator`.
   Lab wiki compile is the Go port (`internal/ingestion/knowledge_compile/`, `internal/ingestion/component/knowledge_compiler/wiki/`).

## D2: `_wiki_delete_deleted_doc_state` history swallow
- Vendored reach: none (reach facts above). Prod shape: loop at prod:512-516, `FileCommitService.delete_page_history` in a try whose except only logs (prod ~517-523).
- Go twin of "delete a deleted doc's wiki pages":
  - `internal/ingestion/knowledge_compile/consumer.go:714-730`: retraction runs `DeleteDocLevelForDocs` then `StripMergedSources` under `withWriteLock`, and `return err` on failure. Errors propagate; no swallow.
  - `internal/ingestion/knowledge_compile/writer.go:158-171` (`DeleteMergedWikiPages`): deletes engine rows only (`type_kwd` wiki_page, `scope_kwd` dataset). No file-commit call.
  - `internal/service/file/file_commit.go`: `FileCommitService` has no delete method for page history (Create/Record/List/Get/Diff only; a grep for `Delete|Remove|Purge|Clear` returns none).
  - `internal/ingestion/knowledge_compile/wiki_contribution.go:384-400` (`commitWikiContributions`): returns wrapped errors.
- Go twin of "page history / file commits":
  - Go does record page history: `writer.go:398-425` (`recordWikiPageCommits`, "Python's generated-page history is page-level only") calls `RecordPageEdit` at writer.go:~416 and on error only `common.Warn` (writer.go ~420-424). It returns nothing; called at writer.go:307-308.
  - This is the add-path (new revision) analogue of a swallowed commit error. It is NOT the prod delete path. Consequence: a missed revision, not an orphan.
- Does Go have the D2 defect? Go has no page-history delete, so there is no swallowed delete. Removed pages' history is retained unconditionally in Go (INFERRED from the absence of any delete call, not from a test).
  That is a parity gap against prod's intent, not a swallow-before-commit.
- Class: UNSETTLED. Reason: reach is none, and Go has no swallowed history delete, but Go never deletes wiki page history, so the outcome "history survives a removed page" holds in Go by construction. Whether that is intended (then D) or a missing feature to add with error propagation (then C) is an operator decision.

## D3: `_wiki_reset_all_wiki_state` marker orphans
- Vendored reach: none (reach facts above). Prod shape: data kwds deleted first, then marker kwds (`wiki_map_state`, `wiki_map_state_meta`, `wiki_mode_meta`) in one bulk call, prod:694-708; `raise` on failure (prod:709-711).
  The vendored copy is older: one bulk delete over all kwds, `index_exist` (not `index_exist_strict`), no marker split (vendor:646-676).
- Go twin of "reset all wiki state and its markers": none found.
  - `grep -rn "wiki_mode_meta" internal` (non-test): no hit. Go never writes a mode meta marker.
  - No reset-all function: `grep -rni "reset" internal` for wiki returns only preset loaders (`internal/service/compilation_template_service.go:139`).
  - Go's closest job is `internal/ingestion/task/knowledge_compiler_wiring.go:340-404` (full-replace path): stale rows deleted at :372-376 (`return err`), then `clearWikiActiveStates` at :378-381 (single `DeleteChunks` on `type_kwd` `wiki_map_active`, `available_int` 0, `source_doc_ids` [doc], wrapped error at :395-402), then `putWikiActiveStates` at :384. Each step returns on error, so the new state is not written after a failed clear.
  - Go has one state row kind per document (`internal/ingestion/knowledge_compile/wiki_map_store.go:35,85`), with no separate meta row that could survive without its pages.
- Does Go have the D3 defect? The specific mechanism (meta row dropped, page-state rows surviving, retry skips the reset) needs a meta marker that Go does not have. Engine-internal partial bulk deletes are a general risk, but Go's single-call delete returns an error and the retry recomputes from the surviving per-document rows (INFERRED).
- Class: D. Reason: no reach from any canonical mode or Go process, and no Go twin defect (Go has no marker pair and no reset-all path). Parity note: Go also has no mode-toggle reset at all, which is a scope question, not a defect of this type.

## Caveats
- Vendored copy differs from prod c3f5/guarded-deletes; defect lines above are from prod, reach lines from vendor. The reach conclusion does not depend on the difference.
- Go side was checked by CodeGraph callers and grep, not by running tests. No test was run; this is a read-only audit.
- Nothing was edited except this report.
