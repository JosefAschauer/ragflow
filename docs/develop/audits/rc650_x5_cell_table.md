# RC-650 X5 cell table (lead, 2026-12-13, session 13w): post-run compile of a bound fork document

Source: `rc650_fix_design_20261213.md` `### X5` and §2.0, §2.14; the clear-site enumeration
`rc650_x5_clear_sites_20261213.md` (Terra r1 fold and the lead's context table); the pre-reads
`rc650_x5x6_preread_20261213.md`; the writer enumeration `rc650_x5_concurrent_writers_20261213.md` (lead notes
13u-13w). This table is binding on the X5 brief and **supersedes the X5 page where the two differ** (section
"Corrections"). **Terra r1 folded (13w)**: `rc650_x5_cell_table_review_terra_r1.md`, REJECT with four targeted edits; all eight findings lead-verified. F-1 overturned K4's premise (the discard is now attempt-scoped, K4, K10); F-2 to F-8 are folded in C4, C5, C7, F4, F5, D7, D10 and P5.11. **Neon r2 folded (13x)**: `rc650_x5_cell_table_review_neon_r2.md`, REJECT (2 BLOCKER, 5 MAJOR), all seven lead-verified. The fold adds mechanism (per-delivery slot K10, stale delete at DONE K11, attempted-id record, `leaseCtx.Err()` fence, F4/F5 collapsed into C3's single F1 discard). **Round cap reached: these mechanisms are not reviewed at table level**; they are named questions Q-X5-1..5 for the X5 diff review (complex tier), listed at the end. Class: RC-650 is A. Facts are lead-read at `63bacd4942`. `internal/` is unchanged since `3041499684`,
the HEAD of the clear-site enumeration, so its line numbers hold.

## Facts

- **Insertion point.** `runForkDocument` (`ingestion/service/fork_document.go:266-303`): `replayForkMetadata` `:293-295`,
  `result := forkPipelineResult(…)` `:296`, `e.stagePendingCompileEvent(ingestionTask.ID, docTaskCtx.Tenant.ID,
  result)` `:297`, `e.docState.apply` `:298`. `forkPipelineResult` (`:309-320`) sets no `CompiledVariants`; its
  comment `:305-308` says "there are no compile variants". `stagePendingCompileEvent` (`ingestion_service.go:1647-1662`)
  deletes the entry when the result has no variants and otherwise stages `{tenantID, variants, taskTypes}`.
- **X2 and X4 at HEAD.** X2 is `forkprofile.ReadCompileBinding(ctx, db, tenantID, kbID, docID) (CompileBinding, error)`
  (`forkprofile/compile_binding.go:38`): `TemplateIDs` (valid templates of the effective config's groups, prod order)
  and `LLMID` (the effective config's `llm_id`, stripped). The zero binding means no fork profile or fork mode off.
  `Bound()` is `len(TemplateIDs) > 0`. **No `forkCompilerParams` exists** (grep): the page's name for step 1 is X2's
  read plus the param build of C2. X4 is `loadForkSourceChunks(ctx, source engine.DocEngine, tenantID, datasetID,
  docID)` (`ingestion/task/fork_compile.go:52`), on the router handle. It returns the ordered, filtered source rows,
  each with `text`. It restarts on a changed Total and fails with "source rows changed during the read" after
  `forkSourceAttempts` (3).
- **The component's output carries the sources.** `KnowledgeCompilerComponent.Invoke`
  (`component/knowledge_compiler/component.go:105`) returns `mergeChunks(inputs, compiled)` (`:287`): the input
  `chunks` **plus** the compiled rows. It also returns `wiki_affected_slugs`, `wiki_removed_slugs` and
  `wiki_active_map_states` when they are non-empty (`:288-300`). Variants come from each template's kind (`:59`,
  `KindToVariant`): structure, wiki, tree or mindmap. A non-wiki template returns no active state.
- **`compileDirtyWikiDocument` is wiki-only** (`ingestion/task/knowledge_compiler_wiring.go:198-282`).
  `wikiCompiledRows` keeps only `wiki_page`/`wiki_section` rows (`:410-424`), and the loop fails when a template
  returns other than one active state (`:276-278`). It passes `wiki_incremental: true` (`:264`). The pipeline passes
  no `wiki_incremental` (grep: the dirty path is the only setter), so wiki runs non-incremental there (`wiki.go:258`).
- **Language.** The compiler tokenizes compiled rows with `lang` from the canvas globals or the inputs, default
  `English` (`component.go:256`). No Go ingestion path seeds the dataset language into `lang` (grep): the pipeline
  gets it only from a DSL parser input, and the dirty path passes none. The fork run hands the sidecar the dataset's
  language (`forkrun/runner.go:1113`, `in.KB.Language`).
- **Pipeline helpers to share** (`ingestion/task/pipeline_executor.go`): `loadDocumentCompiledState` `:884-934` (a
  `{doc_id}` search on `s.deps.Engine`, index `ragflow_<tenant>`, `KbIDs [kb]`, pages of 1000; it keeps rows with a
  compile kwd that are not navigation rows; it returns ids, variants and task types).
  `reconcileDocumentCompiledProducts` `:941-1002` deletes stale ids by `{id, kb_id}` in pages of 1000 and **appends
  chunk-version tombstones under `s.historyAnchor`** (`:985-987`). `markCompiledProductsHidden` `:825`,
  `stampDocumentAvailability` `:1004` (it reloads the status from the DB) and `applyDocumentAvailability` `:1018`,
  `compiledVariants` `:1028`, `compiledTaskTypes` `:1070`, `mergeTaskTypes` `:1094`, `mergeCompiledVariants` `:1118`,
  `wikiActiveStates` `:1160`. Compensation of a failed write: `compensateFailedIndexWrite` `:603-640`, `{id, kb_id}` on
  a 5 s detached context.
- **Wiki MAP state.** `putWikiActiveStates(ctx, docEngine, states)` (`knowledge_compiler_wiring.go:707`) creates the
  MAP store with `wikiMapVectorSizeResolver(tenant, kb)` (`:732-742`: the dataset's `tenant_embd_id`, else `embd_id`,
  sized by the embedder). `clearWikiActiveStates` (`:646-657`) deletes `{kb_id, type_kwd: wiki_map_active,
  available_int: 0, source_doc_ids: [D]}` on index `ragflow_<tenant>`.
- **Handles.** `engine.CompileStore(e)` (`engine/compile_store.go:19`) wraps the router in the view. Any other engine
  passes through unchanged. `CreateChunkStore(ctx, baseName, datasetID, vectorSize, parserID, language)`
  (`engine/engine.go:49`). The inventory pin `engine/compile_sites_test.go` scans `ingestion/task` and
  `ingestion/service/{fork_document,ingestion_service}.go` (`:23-31`). Every verb or helper site needs a TSV row; an
  `engine.CompileStore` site must be class `view-injection` (`:321-330`). Today's rows for the two pipeline helpers
  are `unreachable-on-fork` (TSV rows 86, 87).
- **Clear sites, discard context, start routes.** As in `rc650_x5_clear_sites_20261213.md`: A1 `:1062` (sub-branches
  A1a lease lost `:1065`, A1b shutdown `:1070`, A1c user cancel `:1069-1081`, A1d timeout `:1083-1091`, A1e plain
  `:1093-1099`), A2 `completeTask` error `:1109`, A3 non-DONE settle `:1120`, A4 `failVisionGenerationChanged` `:1139`
  (`LeaseLost` return `:1141`), A5 panic `:1337` (`markFailed` `:1341`; the lease-derived context is `taskCtx.Ctx`,
  never settleMessage's `ctx`), A6/A7 no staged entry. `LeaseLost` reads `context.Cause`, which a `WithoutCancel` copy
  hides.
- **Every start of a COMPLETED document passes the clear** (13w, lead-read). The ingest route skips a COMPLETED task
  when `delete=false` (`service/document/document_ingest.go:193-201`). `POST …/documents/parse` refuses one:
  `createAndEnqueueWithKBCache` errors "already exists" for every status but CREATED, FAILED and STOPPED
  (`service/ingestion_task_service.go:1106-1134`). The chunk parse (`chunk.go:997`) and the connector sync
  (`sync_document.go:293`) use `RerunWithDelete: true`. So a start without the clear reaches only a document whose
  task is FAILED, STOPPED, CREATED or absent. **But the task can be absent for a COMPLETED document** (Terra r1 F-1,
  lead-verified): DELETE `/datasets/ingestion/tasks` (`router.go:455`) → `RemoveMany` → `Remove` deletes a COMPLETED
  task row (`dao/ingestion_task.go:142-155`), after which both start gates let a run in without the clear
  (`document_ingest.go:193`, `createAndEnqueueWithKBCache` `:1135`). Neon r2 named this path
  (`rc650_design_review_neon_r2.md:59`). So the step-4 snapshot **can** hold published rows.
- **The run-start purge never touches compile rows.** Its engine is the router (`fork_document.go:104`), so its
  `{doc_id}` delete reaches the bounded source store on a fork dataset (13w).
- **X5 is dormant until X3.** A bound fork document is refused at admission today (X3's sites,
  `forkrun/runner.go:388-389`, `admit.go:292-293`). An unbound one returns at step 1. X3 "deploys with X5, not before"
  (design §1.2).

## Corrections to the X5 page (lead rulings)

| # | Page says | Ruling |
|---|---|---|
| K1 | step 1 `forkCompilerParams` (X2) | `ReadCompileBinding`. Params per template id: `{compilation_template_id: id}`, plus `llm_id: binding.LLMID` when non-empty (pre-read item 2: prod's first step is the document config's `llm_id`). Not bound: no variants, no engine call |
| K2 | step 5 "as `compileDirtyWikiDocument` does (`:240-256`)" | Build and `Invoke` the component per template as that loop does (`copyStringAnyMap` is not needed: the params are built fresh), with inputs `chunks`, `tenant_id`, `dataset_id`, `kb_id`, `doc_id` and `lang` (K3). **No `wiki_incremental`**: a parse compiles in full, as the pipeline does. **No `len(states) != 1` check**: a non-wiki template returns no active state. From each output keep **only rows with a compile kwd** (`asCompiledKwd(row) != ""`): the output repeats the sources. Collect `wiki_active_map_states` with `wikiActiveStates` |
| K3 | (silent) | `lang` = the dataset's `Language` when non-empty (the value the fork run gives the sidecar), else the component's default. Named difference: the dirty path passes none |
| K4 | "A re-parse has already emptied the document's compiled rows before the run (X7)" | **False** (Facts, Terra r1 F-1: a removed COMPLETED task row lets a run start without the clear). Ruling (13w, revised 13x after Neon r2 R2-2/R2-5): the discard is **attempt-scoped and nothing of the snapshot is deleted before DONE**. The attempt record (K10) holds `NewIDs` = every compiled id this attempt **attempts** to write that is not in the step-4 snapshot (added **before** `InsertChunks`, so a partial insert is covered: Qdrant `InsertChunks` flushes batches and returns `nil, err` after earlier batches persisted, `engine/qdrant/chunkstore.go:385-413`), plus every MAP key this attempt writes that had no row before (a per-key `GetWikiMapActiveState` read before each put; MAP rows are keyed `id = state.Key`, `knowledge_compile/wiki_map_store.go:84`), and `StaleIDs` = snapshot ids not in this attempt's set, **set only as C2's last act, after every MAP put succeeded** (13x lead correction: a step-8 failure swallowed as F1 must not leave a stale set for K11 to delete while the attempt's replacements are discarded). **Step 7 no longer deletes**: the reconcile is replaced by the late `StaleIDs` computation. Rewriting a row in place never changes its visibility: `markCompiledProductsHidden` (`pipeline_executor.go:825`) hides every wiki row on every write and leaves the other variants visible. The discard deletes `NewIDs`; the DONE publish deletes `StaleIDs` (K11). Prod parity (INFERRED: the write callees were not read): prod's compile upserts (`inserted`/`updated`/`duplicates_dropped`, `rag/advanced_rag/knowlege_compile/runner.py`) and never deletes old products mid-run. Rows that existed before stay until DONE, possibly overwritten in place by this attempt; residual (c). **Merge order: X3 merges after X5 and X7**; residual (d) stays named until X6 lands its fence (F-5) |
| K10 | "resolves the tenant and the fork-profile membership … by a DB read" | Replaced (13x, after Neon r2 R2-1/R2-3/R2-4/R2-5): a **per-delivery slot** `forkCompileSlot{leaseCtx context.Context; rec ForkCompileRecord}` in a new Ingestor map keyed by task id, guarded like `pendingCompileEvents`. The delivery handler creates it in the RUNNING branch **after** `claimTask` succeeds (`ingestion_service.go:727`; 13x lead correction: created at `:667`, a duplicate delivery that passed the lease step would overwrite the owner's slot and its defer delete it), with `leaseCtx` and an empty record, and deletes it in a defer registered there (defers run LIFO, so before `releaseRun`, `:677`). The claim serializes deliveries of one task, so a later attempt never sees an earlier attempt's record. `runForkDocument` looks the slot up and passes `&slot.rec` into C2, which fills it **before** each write, so a panic inside C2 (A5) still finds what was written. `ForkCompileRecord{TenantID, KbID string; NewIDs, StaleIDs []string}`. A task with no slot or an empty record discards nothing. No take/drop calls at redelivery sites: the slot ends with the delivery |
| K11 | (new) | In the `settled == entity.TaskStatusDone` branch (`:1117`), **before** the publish at `:1118` (the event's consumer reads the document's wiki rows; the pipeline also deletes stale rows before its event), call `deleteForkCompileStale(taskID)`: under the C4 fence, a detached 5 s delete of `rec.StaleIDs` `{id, kb_id}` in pages of 1000. An error logs `STALE-DELETE-FAILED`; the task stays COMPLETED and the stale rows stay (residual (e)) |
| K5 | `wiki_map_active` rows "keyed `doc_id: wiki_map_active:<doc>`, deleted with `clearWikiActiveStates`' filter" | Superseded 13x: the discard deletes new MAP rows by id (their keys are in `NewIDs`, K4), not with `clearWikiActiveStates`' document-wide filter, which would also delete MAP rows that existed before the attempt |
| K6 | the two helpers "become free functions taking the engine, tenant, dataset and document" | 13x: only `loadDocumentCompiledState` becomes free. X5 does not call the reconcile (step 7 only computes `StaleIDs`, K4), so the reconcile keeps its method form and its tombstones; its stale-set loop moves into a free `staleCompiledIDs(oldIDs, chunks)` that both use. The pipeline's behaviour is unchanged. Dataset-version history of fork compile rows stays out of scope (§2.14 #1) |
| K7 | "on the view" | `runForkDocument` passes two handles: `source = engine.Get()` (the router, X4's loader) and `compile = engine.CompileStore(engine.Get())` (one new `view-injection` row). `CompileForkDocument` never calls `engine.Get` itself |
| K8 | RC-718 C-row (pre-read) | In `overlayTemplateConfig`, after the `no_plan`/`plan` block and only when `param.Plan` is still nil: `cfg["mode"] == "topic"` → `true`, `== "entity"` → `false`; any other value or no `mode` leaves it nil (entity, Go's default). Exact strings, as prod compares them (`dataset_wiki_generator.py:1031-1033`). Not fork-scoped (`component.go:105` is the only caller). Lab templates: 5 wiki, all `entity`, so no lab compile changes |
| K9 | (13v ruling, section "Writers") | Confirmed below |

## Writers (13v ruling, confirmed)

None of the writers outside the lease (R-7 config PATCH, R-8 ingest cancel, R-9 pagerank, C-1 structure-graph delete,
C-2 batch metadata and sync) writes the staged compile event, the compile rows or the MAP rows. R-8 only triggers the
run's user cancel (A1c), which X5 covers. C-3 (RC-723) deletes source-side metadata only. A redelivered attempt's
compile rows are replaced by its own steps 4-7 and K11's stale delete at DONE, not by the run-start purge (Facts). The X4 read residual stays named: a
balanced insert and delete during the paged source read can skip a row (RemoveChunks, RC-431).

## Production changes (the only ones)

| Id | Site | Change |
|---|---|---|
| C1 | `ingestion/task/pipeline_executor.go` | `loadDocumentCompiledState` becomes a free function (`loadCompiledState(ctx, eng, tenantID, kbID, docID)`; name may differ); the method keeps its nil guards and calls it with `s.deps.Engine`, `s.taskCtx`. The reconcile's stale-set loop moves into `staleCompiledIDs(oldIDs, chunks)` (K6). Same progress messages. No other change in the file |
| C2 | new `ingestion/task/fork_compile_run.go` (lab-owned; X4's `fork_compile.go` keeps the loader) | `CompileForkDocument(ctx, in ForkCompileInput, rec *ForkCompileRecord) (ForkCompileResult, error)` with `ForkCompileInput{DB, Source, Compile engine.DocEngine; Tenant, KB *entity.…; Doc *entity.Document}` and `ForkCompileResult{Variants, TaskTypes []string; CompileErr error}`. The returned `error` is **only** F2 (propagated); a swallowed failure is `CompileErr` (F1). Steps 1-9 with K1-K3: (1) binding; not bound → zero result; (2) sources on `Source`; empty → zero result; (3) `Compile.CreateChunkStore(ctx, "ragflow_"+tenant, kb, size, "", "")` with the size from `wikiMapVectorSizeResolver`; (4) snapshot on `Compile`; (5) per template: params, `WithDatasetEmbeddingModel`, `Invoke`, keep compiled rows, collect MAP states; (6) `markCompiledProductsHidden`, the availability stamp from a DB status reload (as `stampDocumentAvailability`), **fill `rec.TenantID/KbID` and append the non-snapshot ids to `rec.NewIDs`**, then `Compile.InsertChunks` (no compensation delete inside C2: the record already names the ids); (7) no reconcile, no delete; (8) per state: `GetWikiMapActiveState` on the key; absent → append the key to `rec.NewIDs`; then the put (as `putWikiActiveStates` does, one state at a time); (8b) only now `rec.StaleIDs = staleCompiledIDs(snapshot, rows)`; (9) variants and task types as `mergeCompiledVariants(old, compiledVariants(rows))` and `mergeTaskTypes(old, compiledTaskTypes(rows))`. Cells F1-F3 decide every step's error. A free `DeleteForkCompileIDs(ctx, eng, tenantID, kbID string, ids []string) error` (`{id, kb_id}`, pages of 1000) serves the discard and the stale delete |
| C3 | `ingestion/service/fork_document.go` `runForkDocument` | between `:295` and `:296`: look up the slot (K10; none → skip C2: not a fork delivery), call C2 with `Source: engine.Get()`, `Compile: engine.CompileStore(engine.Get())` and `&slot.rec`. An `error` returns from `runForkDocument` (F2). A `CompileErr`: log `COMPILE-FAILED`, `e.discardForkCompileDetached(ctx, task.ID)` (C4: the one F1 discard), continue with no variants. Then set `result.CompiledVariants`/`CompiledTaskTypes` before `:297`. The comment `:305-308` loses "there are no compile variants" |
| C4 | `ingestion/service/fork_document.go` | `func (e *Ingestor) discardForkCompileDetached(ctx context.Context, taskID string)`: read the slot; no slot or empty `rec.NewIDs` → return. **Fence: `slot.leaseCtx.Err() != nil` → log, no delete.** `leaseCtx` is `holdSplit`'s `held` (`forkrun/vg_lease.go:157`), derived from the task root context, not from the per-task child (`ingestion_service.go:975-976`), so a user stop does not mask it (Terra r1 F-2). It is cancelled by a lost lease (`errLeaseLost`, `:176`) or by a root cancel (shutdown; renewal then stops without `errLeaseLost`, so `LeaseLost` would read false: hence `Err()`, not `LeaseLost`). Its release (`cancel(nil)`) runs after every discard site (all sit under `executeTaskWithHeartbeat`, `:777`, inside the handler's defers). Then detach `context.WithTimeout(context.WithoutCancel(ctx), 5*time.Second)`, call the package var `forkCompileDeleter` (default: `DeleteForkCompileIDs` on `engine.CompileStore(engine.Get())`; test-swappable, because the global engine can be installed only under the `integration` tag) with `rec.NewIDs`, then reset the whole record, `NewIDs` and `StaleIDs` (a second site deletes nothing, and K11 never runs after a discard). An error logs `DISCARD-FAILED` with the task, the document and the error. The check-then-act window (the lease lost during the ≤5 s delete) is a named residual. Non-fork deliveries: `leaseForkRun` returns the parent context, the slot exists, but C2 never runs, so the record stays empty |
| C5 | `ingestion/service/ingestion_service.go` | C4 calls: A1c (after the shutdown return, before `markStopped` `:1076`), A1d (before `markFailed` `:1086`), A1e (before `markFailed` `:1094`), A3 else-branch (`:1119-1120`; the status is **already** written, Terra r1 F-6), A4 (after the `LeaseLost` return `:1141-1144`, before `markFailed`), A5 (in the nested recover after the three clears, by `taskID`, before `markFailed` `:1341`; the slot is still live there). K11's stale delete in the DONE branch, before the publish `:1118`. A1a, A1b, A2 and A4's lease-lost return: no call; the slot ends with the delivery and the redelivered run's snapshot holds those rows as old ones (residual (a)). A status write that fails after a discard leaves the task for redelivery, which recompiles (safe; pinned, P5.9) |
| C6 | `component/knowledge_compiler/component.go` `overlayTemplateConfig` | K8 |
| C7 | `engine/testdata/compile_sites.tsv` | The pin enforces only `view-injection` for `engine.CompileStore` (Terra r1 F-8); the lead fixes the other classes. C1: the snapshot `Search` site moves to the free function, class `compile` (the fork path passes the view; the pipeline is unreachable on fork). C2: one row per verb site in `fork_compile_run.go` (`CreateChunkStore`, `InsertChunks`, and `DeleteChunks` in `DeleteForkCompileIDs`), class `compile`; the MAP get and put go through the `knowledge_compile` store and add no `ingestion/task` row. C3: `engine.CompileStore` `view-injection`, `engine.Get` ×2 (the `source` argument: `source`; the one inside `CompileStore`: `compile`). C4's default deleter: `engine.CompileStore` `view-injection`, `engine.Get` ×1 `compile`. No existing key shifts (TSV rows 73-74 sit in untouched functions). Rows change only as the pin's failure lists them; any other row: stop |

## Failure and context cells

| Cell | Input | Expected |
|---|---|---|
| F1 `COMPILE-FAILED` | an error in steps 1-8 (binding read, source read incl. "source rows changed", store create, Compiler, insert incl. a partial insert, MAP get or put) with `ctx.Err() == nil` and not `LeaseLost` | C2 returns it as `CompileErr` with the record as filled so far; C3 logs, calls C4 once (fenced), continues with no variants; the run settles DONE, nothing staged |
| F2 propagated | `ctx.Err() != nil` or `forkrun.LeaseLost(ctx, err)` at the failure | return `errors.Join(ctx.Err(), err)` (or `err` when `ctx.Err()` is nil and the lease is lost); the record stays in the slot; runTask's branch decides (A1c-A1e discard, A1a/A1b none). Since the run ctx derives from `leaseCtx` (`:740`), a cancelled `leaseCtx` always lands here, never in F1 |
| F3 inner deadline | a step error wrapping `context.DeadlineExceeded` with `ctx.Err() == nil` | F1 (swallowed): there is no task-wide deadline |
| F4 insert error | `InsertChunks` error, full or partial | no compensation delete in C2 (13x, Neon r2 R2-6: it double-deleted with F1); F1 or F2 by the context; the record already lists every attempted id |
| D1-D6 discard sites | A1c, A1d, A1e, A3, A4, A5 for a fork document | C4 runs; no row this attempt added (compiled or MAP) remains; snapshot rows are untouched; a following status toggle publishes nothing of this attempt |
| D7 fence | `leaseCtx` cancelled (lease lost, or root cancel) at A3, A4 or A5; A1a; A1b; A2; A4's lease-lost return; **a user stop, then the lease lost, then the discard** (F-2) | no delete issued, rows kept; the redelivered run treats them as snapshot rows (old) and its K11 stale delete removes those it does not rewrite |
| D10 published rows | a snapshot holding rows (a start without the clear after the COMPLETED task row was removed), then any discard site | every snapshot row remains (including any this attempt overwrote in place); only `NewIDs` are deleted |
| D13 F1 after a write | the same snapshot; an F1 at step 8 (MAP get or put fails) after the insert | C3's discard deletes `NewIDs` and resets the record; `StaleIDs` was never set; the run settles DONE and K11 deletes nothing; every snapshot row remains |
| D11 stale at DONE | the same snapshot, the compile succeeded (no F1) and the run settles DONE | K11 deletes exactly `StaleIDs`; rows this attempt rewrote stay; a lost lease before the delete → no delete (fence) |
| D12 panic inside C2 | a panic after step 6's record fill or between MAP puts | A5 finds the slot's record and deletes what it lists |
| D8 not fork | the same sites for a dataset without a fork profile | C4 finds an empty record and returns; no engine call |
| D9 `DISCARD-FAILED` | the discard's delete errors | logged; the task's terminal status unchanged; on F1 the task still settles DONE |

## Pins (LLM steps on the chat stub in script mode; no live model)

Page pins P5.1-P5.11 hold with these changes and additions. Tiers as the page gives them.

- P5.1 [unit]: add "bound, all templates of the group invalid" as the no-valid-template cell (X2 resolves none).
- P5.2 [integration] bound wiki template: also assert that **no source row is in the compile collection** (K2's
  filter) and that MAP rows exist for D.
- P5.3 [integration] bound non-wiki template (structure kind): rows visible, variant named, **no error for a missing
  active state** (K2).
- P5.12 [unit] K8 cells: `mode` topic / entity / absent / `"Topic"` (no match); `plan` or `no_plan` set with a
  conflicting `mode` (the boolean wins); DSL `plan` set (the DSL wins).
- P5.13 [unit] K3: `lang` reaches the component as the dataset language; an empty language leaves the default.
- P5.14 [unit] K6: `staleCompiledIDs` gives the reconcile the same stale set as before (the pipeline still deletes
  and tombstones); the fork path issues no delete before DONE.
- P5.11 [unit] clear-site inventory: classes per call `runTask#1 discard`, `runTask#2 redelivery`, `runTask#3
  discard`, `failVisionGenerationChanged#1 discard`, `settleMessage#1 discard`. The pin counts calls per function
  against an expected count: `discardForkCompileDetached(` (`runTask` 4: A1c, A1d, A1e, A3;
  `failVisionGenerationChanged` 1; `settleMessage` 1; `runForkDocument` 1: F1), `deleteForkCompileStale(` (`runTask`
  1, beside `:1118`), so removing any one fails it (Terra r1 F-4). The handler's RUNNING branch holds exactly one slot create (after `claimTask`) and one
  deferred slot delete.
- P5.9 adds D7's stop-then-lease-lost and shutdown cells, "lease lost during the insert → no delete" (Terra r1 F-3),
  D10, D11, D13, D12 (a test panic hook in C2 after step 6), the partial insert (a fake store that persists the first
  batch, then errors), and "discard, then the status write fails": redelivered, recompiled.
- Every pin gets a killed mutant before merge; the brief lists one mutant per cell.

## Named residuals and known differences (not fixed in X5)

- (a), (b): the page's lost-lease residuals, unchanged (A6/A7: STOPPED written outside `runTask`, no discard).
- (c) K4: after a start without the clear (removed COMPLETED task row), a failed attempt leaves the earlier rows,
  some possibly overwritten in place with this attempt's content (whether compiled ids are deterministic is NOT READ),
  until the next DONE (K11) or X7's next re-parse or delete pass. Rows of earlier failed attempts likewise stay
  (residuals (a), (b)). Changed by RC-737 (2026-12-14): every MAP key the attempt writes is in `NewIDs`, so the discard
  deletes an overwritten MAP row too and the next compile finds no base and runs in full.
- The discard's and the stale delete's check-then-act window (C4, K11).
- (e) K11: a stale delete that fails after DONE leaves the stale rows searchable until the next re-parse; MAP rows of
  templates the attempt no longer produces are not in the snapshot (their `doc_id` is `wiki_map_active:<doc>`) and
  are never stale-deleted.
- (d) The X6 dirty worker holds no run lease (§2.14 #11; 13v item-5 premise): a dirty compile claimed before the run
  can write rows the run's snapshot then owns. X6's brief chooses the fence. Closed by X6: the dirty worker holds the
  document's run lease for its write window (`wiki_dirty_fork.go:231`) and compares its MAP base under it.
- RC-719: a wiki mode switch re-plans only documents compiled afterwards.
- RC-723: the redelivery leg (user metadata written during the run is purged on redelivery).
- K8: prod raises on a missing or invalid `mode` and on mixed modes across templates; Go defaults each template to
  entity and runs each template with its own mode.
- K3: the dirty path tokenizes compiled rows with the default language.
- Model fallback (pre-read item 2): after the document config's `llm_id`, Go tries the template config's `llm_id` and
  then the tenant default; prod uses the task's `llm_id`.

## Open for the brief (re-read first)

- §2.14 #8: the embedder `wikiMapVectorSizeResolver` builds for a fork dataset's `embd_id`. Whether it resolves for the
  lab's fork datasets is not traced; a resolution failure is F1 (`STORE-CREATE-FAILED`).
- §2.14 #4 is closed by K2 (inputs named) except `lang` (K3, a ruling).
- Navigation rows: `IsNavigationRow` is `type_kwd` `nav_doc`/`nav_cluster` or `compile_kwd` `dataset_nav`
  (`engine/types/compilation.go:178-181`). The consumer's nav writers own them (`consumer.go:2117`, `:2142`), and the
  snapshot skips them, so neither the stale delete (K11) nor the discard deletes them. That the component's four variants never
  emit one is INFERRED (`productsToChunkDocs` over structure, wiki, tree and mindmap products); P5.2 and P5.3 assert
  that no nav row is written.

## Named questions for the X5 diff review (13x fold, unreviewed at table level)

Remaining risk after round 2 (cap): the 13x mechanisms below were lead-verified against the code but no reviewer has
seen them. They are new design, not regressions of a reviewed table. The X5 diff review (complex tier) answers each.

- Q-X5-1 (K10) Slot lifetime: created in the RUNNING branch after `claimTask` (`:727`), deleted by a defer that runs before `releaseRun`; no
  path reads a slot of another delivery; `claimTask` really serializes one task's deliveries (incl. the
  `renewDuplicateHandle` branches).
- Q-X5-2 (C4) Fence: `leaseCtx.Err() != nil` is the only no-delete condition and nothing cancels `leaseCtx` before
  `releaseRun` except a lost lease or a root cancel; a missing slot means no delete.
- Q-X5-3 (K4, C2 steps 6-8) Record completeness: every id written (compiled rows, new MAP keys) is in `NewIDs` before
  its write; `StaleIDs` never holds an id this attempt rewrote.
- Q-X5-4 (K11) Stale delete at DONE: ordered after `completeTask`'s DONE and before the publish; `StaleIDs` set only
  after a fully successful compile (D13); fenced; a failure leaves
  stale rows only (residual (e)); prod parity (prod never deletes mid-run).
- Q-X5-5 (F1-F4, C3) One F1 discard, no double delete; a cancelled `leaseCtx` always routes to F2.
