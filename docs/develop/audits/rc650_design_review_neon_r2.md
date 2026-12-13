# RC-650 Fix Design Review — Round 2 (Final, X5 r1 Fold)

Reviewer: agy gemini-4-neon-high, headless read-only allowlist, 13:18-13:31Z 2026-12-13, exit 0, tree unchanged. Lead check: R2-1 (:1138 before :1140; settleMessage has taskCtx), R2-3 (RerunWithDelete skip at document_parse.go:180-184; no forkrun in the dirty worker), R2-5 (wiki_map_active key at wiki_map_store.go:85) read; the rest INFERRED as marked.

Review target: [rc650_fix_design_20261213.md](file:///home/jo/rf/ragflow_go/docs/develop/audits/rc650_fix_design_20261213.md) (fold diff: [rc650_fold_r1.diff](file:///tmp/claude-1000/s/825926742755/scratchpad/rc650_fold_r1.diff); r1 record: [rc650_design_review_terra_r1.md](file:///home/jo/rf/ragflow_go/docs/develop/audits/rc650_design_review_terra_r1.md)). Scope: named questions (1)–(4) on the X5 round-1 fold only. All runtime/behavioural claims below are reasoned from source (**INFERRED**).

---

## Findings

### R2-1: Unfenced detached-context `DiscardForkCompile` on `completeTask` error, panic settlement, and DONE-gate refusal ordering

- **UNIT**: X5
- **QUESTION**: (1), (2)
- **SEVERITY**: MAJOR
- **VERDICT**: DEFECT IN FOLD (F2/F3 lease-fence hole).
- **REASON**:
  1. **`completeTask` error (`:1108`)**: `completeTask` runs on `ctx` (`perTaskCtx`, derived from `leaseCtx` and `e.ctx`), and its non-`ErrVisionGenerationChanged` error branch (`:1106-1109`) returns `false` (Nack for redelivery) with **no** `forkrun.LeaseLost` or shutdown check. `completeOrSettle` (`:1218-1235`) also returns a permanent `InvalidTaskTransitionError` specifically when a replacement run has already reset the task to `CREATED`/`SCHEDULED` after lease loss. Calling `DiscardForkCompile` unconditionally on a detached context (`context.WithoutCancel(ctx)`) at `:1108` deletes the document's compiled rows without holding the fork run lease and can wipe a replacement run's compiled rows (**INFERRED**).
  2. **Panic settlement (`settleMessage`, `:1336`)**: `settleMessage` receives `ctx = taskRootCtx` (`:776, 995`), while the fork run lease context lives on `taskCtx.Ctx` (`:739, 759, 974-975`). The fold's table (`design:382`) skips discard only when `task == nil`, omitting a `forkrun.LeaseLost(taskCtx.Ctx, nil)` (and shutdown) check before discarding on a detached context. A panic triggered after lease loss would perform an unfenced delete against a document another worker may already own (**INFERRED**). Additionally, `*entity.IngestionTask` carries `DatasetID` and `DocumentID` but no `TenantID` (`entity/ingestion_task.go:19-40`), and `:1336` clears `pendingCompileEvents` before discard (and panics before `stagePendingCompileEvent` never populate it), so the discard helper must state how it resolves `tenantID` + fork-profile membership from DB (with a nil-DB guard inside `settleMessage`'s nested recover).
  3. **DONE-gate refusal (`failVisionGenerationChanged`, `:1138`)**: The fold table puts `DiscardForkCompile` at `:1138` (`design:381`) and its prose dropped the pre-fold `(not on a lost lease)` qualifier (`design:402-403`). Line `:1138` precedes `if forkrun.LeaseLost(ctx, err)` at `:1140`; placing discard at `:1138` instead of after `:1140` executes an unfenced delete on lease loss (**INFERRED**).
- **EVIDENCE**:
  - [rc650_fix_design_20261213.md](file:///home/jo/rf/ragflow_go/docs/develop/audits/rc650_fix_design_20261213.md#L378-L386), [L399-L404](file:///home/jo/rf/ragflow_go/docs/develop/audits/rc650_fix_design_20261213.md#L399-L404)
  - [ingestion_service.go](file:///home/jo/rf/ragflow_go/internal/ingestion/service/ingestion_service.go#L739-L776), [L974-L997](file:///home/jo/rf/ragflow_go/internal/ingestion/service/ingestion_service.go#L974-L997), [L1101-L1110](file:///home/jo/rf/ragflow_go/internal/ingestion/service/ingestion_service.go#L1101-L1110), [L1137-L1143](file:///home/jo/rf/ragflow_go/internal/ingestion/service/ingestion_service.go#L1137-L1143), [L1217-L1235](file:///home/jo/rf/ragflow_go/internal/ingestion/service/ingestion_service.go#L1217-L1235), [L1305-L1344](file:///home/jo/rf/ragflow_go/internal/ingestion/service/ingestion_service.go#L1305-L1344)
  - [ingestion_task.go](file:///home/jo/rf/ragflow_go/internal/entity/ingestion_task.go#L19-L40)
- **SCOPE**: X5 "Who removes rows" table, "Discard context" paragraph, call-site list, and P5.9: gate `:1108` (or classify `:1108` as redelivery when `LeaseLost`/shutdown/`InvalidTaskTransitionError{From: CREATED|SCHEDULED}`), place `:1138`'s discard after `:1140`, gate `:1336`'s discard on `!forkrun.LeaseLost(taskCtx.Ctx, nil)` (when `taskCtx != nil`), and state `tenantID`/fork-profile resolution + nil-DB guard for the detached helper.

---

### R2-2: Swallow rule's propagation branch (`ctx.Err() != nil`) can misclassify ingestor shutdown and user cancel as terminal FAILED

- **UNIT**: X5
- **QUESTION**: (1), (2)
- **SEVERITY**: MAJOR
- **VERDICT**: DEFECT IN FOLD (error-classification mismatch with `runTask`).
- **REASON**:
  The fold's swallow rule (`design:418-419`) states: *"if `ctx.Err() != nil` or `forkrun.LeaseLost(ctx, err)`, the error propagates (stop, timeout, shutdown and redelivery keep today's branches)."* In `runTask` (`ingestion_service.go:1060-1098`), lease loss is safe because `forkrun.LeaseLost(ctx, err)` inspects `context.Cause(ctx)` (`forkrun/lease.go:61`). However, the cancel/shutdown branch at `:1068` checks **`errors.Is(err, context.Canceled)`** — it does **not** check `ctx.Err()`. If `ctx` is cancelled by ingestor shutdown (`e.ctx` / `e.dispatchCtx`) or user stop (`perTaskCancel`), and the failing step in `CompileForkDocument` returns an `err` that does not wrap `context.Canceled` (e.g., an LLM/HTTP/Qdrant error formatted with `%v`, an ordinary error racing with cancel, or an inner `context.DeadlineExceeded` racing with cancel), propagating raw `err` misses `:1068` and falls into `:1082` ("timed out" -> FAILED) or `:1092-1098` (`markFailed` -> terminal FAILED) (**INFERRED**). On ingestor shutdown, that turns a redelivery path into terminal FAILED (acked on redelivery, `:698-702`) and exposes the document to `forkPurgeCandidates` (`fork_document.go:424-437`), deleting its indexed source output; on user cancel, it records FAILED instead of STOPPED (**INFERRED**).
  (All other Q2 checks on `runForkDocument` `:260-302` are consistent: on a swallowed error, `stagePendingCompileEvent` `:1652-1655` clears any stale entry when `CompiledVariants` is empty; `docState.apply` `:298` runs normally to apply counts and parse version; `setPendingVisionStamp` `:301` still arms the DONE gate; and a `docState.apply` error propagates to `:1060` and discards compiled rows. Note one pre-existing race in `runForkDocument` widened by a slow compile: if `CompileForkDocument` returns `nil` right after `ctx` cancels, `recordParseVersion` uses `context.WithoutCancel(ctx)` at `doc_state.go:204` and returns `nil`, shifting cancellation handling to `completeTask` `:1101-1109`.)
- **EVIDENCE**:
  - [rc650_fix_design_20261213.md](file:///home/jo/rf/ragflow_go/docs/develop/audits/rc650_fix_design_20261213.md#L418-L424)
  - [ingestion_service.go](file:///home/jo/rf/ragflow_go/internal/ingestion/service/ingestion_service.go#L1060-L1099)
  - [lease.go](file:///home/jo/rf/ragflow_go/internal/ingestion/forkrun/lease.go#L60-L62)
  - [fork_document.go](file:///home/jo/rf/ragflow_go/internal/ingestion/service/fork_document.go#L266-L303), [L424-L437](file:///home/jo/rf/ragflow_go/internal/ingestion/service/fork_document.go#L424-L437)
  - [doc_state.go](file:///home/jo/rf/ragflow_go/internal/ingestion/service/doc_state.go#L83-L120), [L200-L205](file:///home/jo/rf/ragflow_go/internal/ingestion/service/doc_state.go#L200-L205)
- **SCOPE**: X5 "Failure states" swallow rule and P5.6: when propagating because `ctx.Err() != nil` (and not `LeaseLost`), return `ctx.Err()` (or wrap `ctx.Err()`) rather than a raw error that may not satisfy `errors.Is(err, context.Canceled)`, and add a P5.6 cell for a non-`context.Canceled` error racing with a cancelled run context (shutdown and user cancel).

---

### R2-3: Step-1 empty reconcile is unsafe — snapshot can hold published rows from a non-cleared run or a concurrent X6 dirty recompile

- **UNIT**: X5
- **QUESTION**: (3)
- **SEVERITY**: MAJOR
- **VERDICT**: UNSAFE AS DESIGNED.
- **REASON**:
  The fold's "Early-return residual" paragraph (`design:388-391`) justifies deleting snapshot ids at step 1 (unbound / no active template) on the premise that *"a re-parse has emptied the document's compiled rows before the run, X7; the run holds the document's run lease, `ingestion_service.go:666-676`."* Both halves of that premise can be violated in HEAD:
  1. **Runs not preceded by `clearParseResults` (X7)**:
     - `POST /:dataset_id/documents/parse` (`DocumentHandler.StartIngestionTask`, `handler/document.go:1547-1592`) calls `DocumentService.IngestDocuments` (`document_ingest.go:37-72`) -> `IngestionTaskService.CreateForDocuments` (`ingestion_task_service.go:323-369`) -> `createAndEnqueueWithKBCache` (`:1097-1134`) **without** calling `clearParseResults`.
     - `POST /api/v1/documents/ingest` with `delete: false` (`DocumentService.Ingest`, `document_ingest.go:195-255`) calls `StartParseDocuments` with `RerunWithDelete: false`, which skips `clearParseResults` (`document_parse.go:180-184`).
     - Either entry starts a run on a document that already has published compiled rows whenever no `COMPLETED` `ingestion_task` row exists — for instance after `DELETE /ingestion/tasks` (`DocumentHandler.RemoveIngestionTasks`, `handler/document.go:1625-1649` -> `IngestionTaskService.Remove`, `ingestion_task_service.go:872-933`, which deletes a `COMPLETED` task row without touching the compile store) or on a `FAILED`/`STOPPED` task retry (`:1118-1131`) with leftover rows. Inside the run, `forkrun.Runner.run` (`forkrun/runner.go:427-441`) purges only the fork store, never the compile store. If the document's binding was removed (e.g. via dataset update `forksettings/dataset.go:258-294`, which does not reset documents, or template deactivation), step 1's snapshot holds **published rows from an earlier DONE parse** (**INFERRED**).
  2. **Concurrent X6 dirty recompile (`compileDirtyWikiDocument`)**:
     - `claimWikiDirty` (`wiki_dirty.go:210-239`) and `compileDirtyWikiDocument` (`knowledge_compiler_wiring.go:190-274`) do **not** take the fork run lease (`forkrun.HoldRunLease`) and do **not** check `ingestion_task.status`.
     - `clearParseResults` bumps `WikiDocumentDirty.Revision` (`document_parse.go:488, 546`), which leaves any `pending` row (e.g. within the 20s `wikiDirtyDebounce`) or expired-lease `running` row in the table (`wiki_dirty.go:169-179`); additionally, `ChunkService.SwitchChunks` (`chunk.go:1322-1428`) and `ChunkService.RemoveChunks` (`:1784-1879`) do not check for a `RUNNING` task or run lease and call `MarkWikiDocumentDirty` (`:1427, :1875`).
     - After `runner.Run` indexes new source chunks (`fork_document.go:280`), a dirty worker claiming the row at the post-Bump-2 revision reads the new source chunks (X4), writes wiki rows into the compile store (`replaceLockedDirtyWikiProducts`, `knowledge_compiler_wiring.go:534`), and publishes `doc_completed ["wiki"]` (`:456`) while the parse run still holds the run lease (**INFERRED**). If the binding is removed or deactivated before step 1 runs, step 1's snapshot holds **published X6 rows** (**INFERRED**).
  3. **Consequence**: Deleting those snapshot ids at step 1 **without publishing `doc_deleted`** removes the document's compiled rows while stranding its merged contributions in dataset-level products; because the document now has 0 compiled rows, a later X7 re-parse/delete finds 0 variants (`documentKnowledgeCompileTypes`, `knowledge_compile_status.go:67-118`) and never retracts them either (**INFERRED**).
  (Step 2's `SOURCES-EMPTY` residual is safe against silent deletion because it keeps X4's no-delete rule, and its residual is accurately named.)
- **EVIDENCE**:
  - [rc650_fix_design_20261213.md](file:///home/jo/rf/ragflow_go/docs/develop/audits/rc650_fix_design_20261213.md#L388-L393), [L441-L442](file:///home/jo/rf/ragflow_go/docs/develop/audits/rc650_fix_design_20261213.md#L441-L442)
  - [document.go](file:///home/jo/rf/ragflow_go/internal/handler/document.go#L1547-L1592), [L1625-L1649](file:///home/jo/rf/ragflow_go/internal/handler/document.go#L1625-L1649)
  - [document_ingest.go](file:///home/jo/rf/ragflow_go/internal/service/document/document_ingest.go#L37-L72), [L195-L255](file:///home/jo/rf/ragflow_go/internal/service/document/document_ingest.go#L195-L255)
  - [document_parse.go](file:///home/jo/rf/ragflow_go/internal/service/document/document_parse.go#L180-L184), [L488-L549](file:///home/jo/rf/ragflow_go/internal/service/document/document_parse.go#L488-L549)
  - [ingestion_task_service.go](file:///home/jo/rf/ragflow_go/internal/service/ingestion_task_service.go#L323-L369), [L872-L933](file:///home/jo/rf/ragflow_go/internal/service/ingestion_task_service.go#L872-L933), [L1097-L1134](file:///home/jo/rf/ragflow_go/internal/service/ingestion_task_service.go#L1097-L1134)
  - [runner.go](file:///home/jo/rf/ragflow_go/internal/ingestion/forkrun/runner.go#L427-L441)
  - [wiki_dirty.go](file:///home/jo/rf/ragflow_go/internal/ingestion/knowledge_compile/wiki_dirty.go#L169-L179), [L210-L239](file:///home/jo/rf/ragflow_go/internal/ingestion/knowledge_compile/wiki_dirty.go#L210-L239)
  - [knowledge_compiler_wiring.go](file:///home/jo/rf/ragflow_go/internal/ingestion/task/knowledge_compiler_wiring.go#L190-L274), [L456](file:///home/jo/rf/ragflow_go/internal/ingestion/task/knowledge_compiler_wiring.go#L456), [L534](file:///home/jo/rf/ragflow_go/internal/ingestion/task/knowledge_compiler_wiring.go#L534)
  - [chunk.go](file:///home/jo/rf/ragflow_go/internal/service/chunk/chunk.go#L1322-L1428), [L1784-L1879](file:///home/jo/rf/ragflow_go/internal/service/chunk/chunk.go#L1784-L1879)
  - [dataset.go](file:///home/jo/rf/ragflow_go/internal/forksettings/dataset.go#L258-L294)
  - [knowledge_compile_status.go](file:///home/jo/rf/ragflow_go/internal/service/document/knowledge_compile_status.go#L67-L118)
- **SCOPE**: X5 "Early-return residual", step 1, P5.1, P5.9 (and optionally X6): either (a) if step 1 deletes snapshot rows, return `oldCompiledVariants`/`oldCompiledTaskTypes` (like step 9's `mergeCompiledVariants(old, nil)`) so `doc_completed` retracts any previously published dataset-level products when DONE settles (and clear `wiki_map_active`), or (b) do not delete at step 1 and name step 1's lost-lease-then-unbound case as a residual alongside step 2's `SOURCES-EMPTY` residual; also note whether X6's dirty worker is fenced against a running fork parse or shares the residual.

---

### R2-4: Cross-page (and intra-X5) contradictions left by the r1 fold

- **UNIT**: X2, X4, X5, X10 (with X7 interaction)
- **QUESTION**: (4)
- **SEVERITY**: MAJOR
- **VERDICT**: CONTRADICTIONS FOUND.
- **REASON**:
  1. **X2 `BINDING-READ-FAILED` (`design:239-240`) vs X5 (`design:410-411, 423`)**: X2 still states `BINDING-READ-FAILED` *"fails the caller's step (**the run**, the dirty claim, the alteration request); no product is written or deleted."* X5 now classifies `BINDING-READ-FAILED` (step 1) as a swallowed `COMPILE-FAILED` cell that does not fail the run and runs `DiscardForkCompile`.
  2. **X4 `SOURCE-READ-FAILED` (`design:322`) vs X5 (`design:410-411, 423`, P5.6 `:433-434`)**: X4 still states `SOURCE-READ-FAILED` *"fails the caller (**run** or dirty claim)."* X5 (`:410`) swallows errors of steps 1–8 (which includes step 2 `loadForkSourceChunks`), yet `:423` names only `STORE-CREATE-FAILED` and `BINDING-READ-FAILED` (omitting `SOURCE-READ-FAILED`), and P5.6 omits a source-read error cell. (X4's `SOURCES-EMPTY` rule at `:322-323` is **not** contradicted; X5 `:391-393` preserves it.)
  3. **X10 Trigger statement (`design:647-649`) vs X5 (`design:410-412, 434-435`)**: X10 still states *"Every DONE parse of a bound fork document publishes one `doc_completed` with the run's variants (X5)"* and that a re-parse backlog pair `[doc_deleted, doc_completed]` *"needs both stored variants and a DONE settle."* Under the F1 fold, a bound document whose compile hits `COMPILE-FAILED` settles DONE with **no** `doc_completed` (and a re-parse publishes `[doc_deleted]` only). (X10 pins P10.1–P10.5 themselves assume a successful compile and do not directly contradict the fold, though P10.3's re-parse case now has a `COMPILE-FAILED` branch.)
  4. **Intra-X5 contradiction on step 1 (`design:349`, P5.1 `:427` vs `:388-391`, P5.9 `:441-442`)**: X5 step 1 (`:349`) still reads *"Not bound: return no variants; nothing else runs"* and P5.1 (`:427`) still asserts *"unbound; bound with no valid template; sources empty: no engine write, no variants"*, contradicting the fold's step-1 empty reconcile (`:388-391`, `:441-442`).
  5. **X7 (`design:510-513`, `:540-541`)**: X7's own table has no direct textual contradiction, except that X5's step-1 silent delete (R2-3) violates X7's invariant that compiled rows are not removed without a `doc_deleted`, and X7's `Out of scope` (`:540-541`) leaves `wiki_map_active:<doc>` cleanup to consumer retraction (see R2-5).
- **EVIDENCE**:
  - [rc650_fix_design_20261213.md](file:///home/jo/rf/ragflow_go/docs/develop/audits/rc650_fix_design_20261213.md#L239-L241), [L322-L323](file:///home/jo/rf/ragflow_go/docs/develop/audits/rc650_fix_design_20261213.md#L322-L323), [L349](file:///home/jo/rf/ragflow_go/docs/develop/audits/rc650_fix_design_20261213.md#L349), [L388-L393](file:///home/jo/rf/ragflow_go/docs/develop/audits/rc650_fix_design_20261213.md#L388-L393), [L410-L412](file:///home/jo/rf/ragflow_go/docs/develop/audits/rc650_fix_design_20261213.md#L410-L412), [L423](file:///home/jo/rf/ragflow_go/docs/develop/audits/rc650_fix_design_20261213.md#L423), [L427](file:///home/jo/rf/ragflow_go/docs/develop/audits/rc650_fix_design_20261213.md#L427), [L433-L435](file:///home/jo/rf/ragflow_go/docs/develop/audits/rc650_fix_design_20261213.md#L433-L435), [L441-L442](file:///home/jo/rf/ragflow_go/docs/develop/audits/rc650_fix_design_20261213.md#L441-L442), [L540-L541](file:///home/jo/rf/ragflow_go/docs/develop/audits/rc650_fix_design_20261213.md#L540-L541), [L647-L649](file:///home/jo/rf/ragflow_go/docs/develop/audits/rc650_fix_design_20261213.md#L647-L649)
- **SCOPE**: One-line alignment edits in X2 (`:239`), X4 (`:322`), X5 (`:349`, `:423`, P5.1, P5.6), and X10 (`:647-649`).

---

### R2-5: `DiscardForkCompile` omits step 8's `wiki_map_active:<doc>` rows, and redelivery-skipped rows leak if stopped before the next compile

- **UNIT**: X5
- **QUESTION**: (1), (2)
- **SEVERITY**: MINOR
- **VERDICT**: RESIDUAL GAPS UNNAMED IN FOLD.
- **REASON**:
  1. **`wiki_map_active:<doc>` rows after step 8**: `DiscardForkCompile` (`design:399-400`) deletes only rows matched by step 4's snapshot (`loadDocumentCompiledState`, `pipeline_executor.go:902`, `Filter: {"doc_id": [docID]}`). Step 8 (`putWikiActiveStates` -> `PutWikiMapActiveState`, `wiki_map_store.go:83-94`) writes rows keyed by `doc_id: "wiki_map_active:" + docID`, `type_kwd: "wiki_map_active"`, `source_doc_ids: [docID]`, `available_int: 0`. If step 8 fails partway (e.g. template 2 fails after template 1 writes) and is swallowed, or if a post-step-8 discard runs (`docState.apply` error, cancel, DONE-gate refusal, panic), those `wiki_map_active` rows remain without any consumer retraction (no event is published), leaving a stale active plan that a later incremental compile (`GetWikiMapActiveState`, `wiki_map_store.go:48-70`) can read (**INFERRED**). `clearWikiActiveStates` (`knowledge_compiler_wiring.go:638-649`) already implements the exact delete filter needed.
  2. **Shutdown / lost lease followed by user stop**: Because the fold skips discard on shutdown (`:1069-1071`) and lost lease (`:1064, :1140`), relying on the redelivered run to reconcile, if a user stop moves the task to `STOPPING` before the redelivered run reaches `CompileForkDocument`, any of three paths settles the task to terminal `STOPPED` without calling `clearPendingCompileEvent` or `DiscardForkCompile`: `finalizeStoppingTask` (`ingestion_service.go:1802-1815`, from `sweepForkStoppingTasks` `fork_document.go:395-417` or `recoverStoppingTasks` `ingestion_service.go:1778-1793`), `TransitionTaskToRunning` (`ingestion_task_service.go:418-427` -> `handleAndExecute:699-702`), or `runTask`'s pre-pipeline cancel branch (`ingestion_service.go:1040-1056`) (**INFERRED**). P5.11 only inventories `clearPendingCompileEvent(` callers, so it does not cover these terminal-`STOPPED` sites.
- **EVIDENCE**:
  - [rc650_fix_design_20261213.md](file:///home/jo/rf/ragflow_go/docs/develop/audits/rc650_fix_design_20261213.md#L377-L380), [L399-L406](file:///home/jo/rf/ragflow_go/docs/develop/audits/rc650_fix_design_20261213.md#L399-L406), [L445-L447](file:///home/jo/rf/ragflow_go/docs/develop/audits/rc650_fix_design_20261213.md#L445-L447)
  - [pipeline_executor.go](file:///home/jo/rf/ragflow_go/internal/ingestion/task/pipeline_executor.go#L884-L934)
  - [wiki_map_store.go](file:///home/jo/rf/ragflow_go/internal/ingestion/knowledge_compile/wiki_map_store.go#L48-L96)
  - [knowledge_compiler_wiring.go](file:///home/jo/rf/ragflow_go/internal/ingestion/task/knowledge_compiler_wiring.go#L638-L649)
  - [ingestion_service.go](file:///home/jo/rf/ragflow_go/internal/ingestion/service/ingestion_service.go#L698-L702), [L1040-L1056](file:///home/jo/rf/ragflow_go/internal/ingestion/service/ingestion_service.go#L1040-L1056), [L1778-L1816](file:///home/jo/rf/ragflow_go/internal/ingestion/service/ingestion_service.go#L1778-L1816)
  - [ingestion_task_service.go](file:///home/jo/rf/ragflow_go/internal/service/ingestion_task_service.go#L418-L427)
  - [fork_document.go](file:///home/jo/rf/ragflow_go/internal/ingestion/service/fork_document.go#L395-L417)
- **SCOPE**: X5 `DiscardForkCompile` definition (also call `clearWikiActiveStates` for the document) and X5 residual notes (either discard on `finalizeStoppingTask`/pre-pipeline cancel or explicitly name the shutdown/lost-lease-then-STOPPED residual).

---

## F1–F3 Resolution Table (Question 1)

| Finding | Status | Evidence |
|---|---|---|
| **F1** (`COMPILE-FAILED` fails parse / purge sweep deletes indexed output) | **PARTIAL** | Core X5 change matches the closed lead decision ([design:150-152](file:///home/jo/rf/ragflow_go/docs/develop/audits/rc650_fix_design_20261213.md#L150-L152), [L409-L424](file:///home/jo/rf/ragflow_go/docs/develop/audits/rc650_fix_design_20261213.md#L409-L424), P5.6/P5.10, §2.14 item 6). Incomplete because: (1) raw-error propagation on `ctx.Err() != nil` can still misclassify shutdown/cancel as FAILED in `runTask` (`ingestion_service.go:1068-1098`, R2-2); (2) `DiscardForkCompile` omits step 8's `wiki_map_active:<doc>` rows (`wiki_map_store.go:85`, R2-5); (3) X2 (`:239`), X4 (`:322`), X5 (`:423`), and X10 (`:647-649`) still contradict the swallow rule (R2-4). |
| **F2** (Discard on cancelled/expired context; shutdown case) | **PARTIAL** | Detached, bounded context helper, shutdown exclusion (`ingestion_service.go:1069-1071`), and P5.9 controls are folded ([design:375-386](file:///home/jo/rf/ragflow_go/docs/develop/audits/rc650_fix_design_20261213.md#L375-L386), [L438-L442](file:///home/jo/rf/ragflow_go/docs/develop/audits/rc650_fix_design_20261213.md#L438-L442)). Incomplete because: (1) `completeTask` error (`:1108`) discards on a detached context without a `LeaseLost`/shutdown/`InvalidTaskTransitionError` guard and DONE-gate refusal places discard at `:1138` before `:1140`'s `LeaseLost` guard (R2-1); (2) skipping discard on shutdown/lost-lease leaves an unnamed residual if a subsequent stop settles `STOPPED` before `CompileForkDocument` re-runs (R2-5). |
| **F3** (Missing panic settlement clear site `:1336`) | **PARTIAL** | Fifth clear site (`settleMessage`, `ingestion_service.go:1336`), nested-recover guard, nil-`task` skip, P5.9 panic cell, and P5.11 inventory pin are folded ([design:382](file:///home/jo/rf/ragflow_go/docs/develop/audits/rc650_fix_design_20261213.md#L382), [L438-L447](file:///home/jo/rf/ragflow_go/docs/develop/audits/rc650_fix_design_20261213.md#L438-L447)). Incomplete because `settleMessage` receives `taskRootCtx` rather than `taskCtx.Ctx` (`:776, 995`) and the fold omits both a `forkrun.LeaseLost(taskCtx.Ctx, nil)` fence check and how the detached helper resolves `tenantID`/fork-profile defensively inside the recover block (R2-1). |

---

## Impact checked

CodeGraph MCP (`codegraph_explore`, `projectPath=/home/jo/rf/ragflow_go`) queries run:
1. `runForkDocument handleAndExecute clearPendingCompileEvent settleMessage LeaseLost`
2. `forkrun LeaseLost HoldRunLease docState apply`
3. `clearParseResults ParseDocuments RunDocument Parse ForkDocumentUpdate Reset`
4. `StartParseDocuments RerunWithDelete parseDocuments EnqueueDocuments`
5. `WikiDocumentDirty ClaimNextDirtyWikiDocument wiki_dirty compileDirtyWikiDocument`
6. `RerunWithDelete ParseDocuments RunDocuments StartParseOptions`
7. `bumpDocumentWikiDirty MarkDirtyWikiDocument MarkWikiDocumentDirty`
8. `IngestDocuments CreateForDocuments StartParseDocuments chunk.go`
9. `markDocumentWikiDirty MarkWikiDocumentDirty MarkWikiDocumentDirtyNow`
10. `createEnrichmentRow replayForkMetadata runStamp MarkCompletedIfGeneration`
11. `clearPendingCompileEvent publishPendingCompileEvent stagePendingCompileEvent`
12. `putWikiActiveStates clearWikiActiveStates wiki_map_store.go`
13. `forkrun Runner.Run PurgeDocument PrepareForkReparse`
14. `StartParseDocuments Parse chunk.go handler document.go IngestDocuments`
15. `BatchUpdateDocumentStatus documentKnowledgeCompileTypes PublishStatus`
16. `StartIngestionTask router.go`
17. `TransitionTaskToRunning FinalizeStoppingTask`
18. `compensateFailedIndexWrite pipeline_executor.go`
19. `RemoveMany ingestion_task_service.go RemoveIngestionTasks`

---

## Overall Verdict

**APPROVE WITH CHANGES.** The X5 r1 fold adopts the lead's F1 decision and adds the detached context and panic site, but four MAJOR design defects remain before the X5 implementation brief is written: unfenced detached discards at `:1108`, `:1138` (pre-`:1140`), and `:1336` (R2-1); raw-error propagation on `ctx.Err() != nil` misclassifying shutdown/cancel as terminal FAILED (R2-2); step-1 empty reconcile unsafely deleting published rows without `doc_deleted` on non-cleared runs and concurrent X6 dirty runs (R2-3); and unaligned contradictions in X2, X4, X5, and X10 (R2-4), plus the minor `wiki_map_active` / redelivery-then-stop residuals (R2-5).

