# RC-650 X5 cell table (lead, 2026-12-13, session 13w): post-run compile of a bound fork document

Source: `rc650_fix_design_20261213.md` `### X5` and §2.0, §2.14; the clear-site enumeration
`rc650_x5_clear_sites_20261213.md` (Terra r1 fold and the lead's context table); the pre-reads
`rc650_x5x6_preread_20261213.md`; the writer enumeration `rc650_x5_concurrent_writers_20261213.md` (lead notes
13u-13w). This table is binding on the X5 brief and **supersedes the X5 page where the two differ** (section
"Corrections"). Class: RC-650 is A. Facts are lead-read at `63bacd4942`. `internal/` is unchanged since `3041499684`,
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
  (`component/knowledge_compiler/component.go:105`) returns `mergeChunks(inputs, compiled)` (`:290`): the input
  `chunks` **plus** the compiled rows. It also returns `wiki_affected_slugs`, `wiki_removed_slugs` and
  `wiki_active_map_states` when they are non-empty (`:291-303`). Variants come from each template's kind (`:59`,
  `KindToVariant`): structure, wiki, tree or mindmap. A non-wiki template returns no active state.
- **`compileDirtyWikiDocument` is wiki-only** (`ingestion/task/knowledge_compiler_wiring.go:198-282`).
  `wikiCompiledRows` keeps only `wiki_page`/`wiki_section` rows (`:410-424`), and the loop fails when a template
  returns other than one active state (`:276-278`). It passes `wiki_incremental: true` (`:264`). The pipeline passes
  no `wiki_incremental` (grep: the dirty path is the only setter), so wiki runs non-incremental there (`wiki.go:258`).
- **Language.** The compiler tokenizes compiled rows with `lang` from the canvas globals or the inputs, default
  `English` (`component.go:267`). No Go ingestion path seeds the dataset language into `lang` (grep): the pipeline
  gets it only from a DSL parser input, and the dirty path passes none. The fork run hands the sidecar the dataset's
  language (`forkrun/runner.go:1113`, `in.KB.Language`).
- **Pipeline helpers to share** (`ingestion/task/pipeline_executor.go`): `loadDocumentCompiledState` `:884-934` (a
  `{doc_id}` search on `s.deps.Engine`, index `ragflow_<tenant>`, `KbIDs [kb]`, pages of 1000; it keeps rows with a
  compile kwd that are not navigation rows; it returns ids, variants and task types).
  `reconcileDocumentCompiledProducts` `:941-1002` deletes stale ids by `{id, kb_id}` in pages of 1000 and **appends
  chunk-version tombstones under `s.historyAnchor`** (`:995-997`). `markCompiledProductsHidden` `:825`,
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
  task is FAILED, STOPPED, CREATED or absent.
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
| K4 | "A re-parse has already emptied the document's compiled rows before the run (X7)" | Holds only once **X7** has merged, and only because every start of a COMPLETED document passes the clear (Facts). **Merge order: X3 merges after X5 and X7.** Until then no fork document compiles, so no published fork compile row exists. The discard keeps the page's rule (the step-4 snapshot ids plus the MAP rows). An attempt-scoped discard was rejected: under this premise the snapshot holds only rows of earlier attempts that never published (residuals (a) and (b), a `DISCARD-FAILED`), and keeping them would leave exactly the rows the discard exists to remove. Residual (c) below names the dependency |
| K5 | `wiki_map_active` rows "keyed `doc_id: wiki_map_active:<doc>`, deleted with `clearWikiActiveStates`' filter" | The filter is `{kb_id, type_kwd: wiki_map_active, available_int: 0, source_doc_ids: [D]}` (`:646-657`). The discard calls `clearWikiActiveStates` with a `WikiDirtyRequest{TenantID, DatasetID, DocumentID}` on the view; no new filter |
| K6 | the two helpers "become free functions taking the engine, tenant, dataset and document" | Plus the history anchor: the free reconcile takes `version int64` and appends tombstones only when `version > 0`. The pipeline methods pass `s.historyAnchor.Version()`; X5 passes 0 (dataset-version history of fork compile rows is out of scope, §2.14 #1). The pipeline's behaviour is unchanged |
| K7 | "on the view" | `runForkDocument` passes two handles: `source = engine.Get()` (the router, X4's loader) and `compile = engine.CompileStore(engine.Get())` (one new `view-injection` row). `CompileForkDocument` never calls `engine.Get` itself |
| K8 | RC-718 C-row (pre-read) | In `overlayTemplateConfig`, after the `no_plan`/`plan` block and only when `param.Plan` is still nil: `cfg["mode"] == "topic"` → `true`, `== "entity"` → `false`; any other value or no `mode` leaves it nil (entity, Go's default). Exact strings, as prod compares them (`dataset_wiki_generator.py:1031-1033`). Not fork-scoped (`component.go:105` is the only caller). Lab templates: 5 wiki, all `entity`, so no lab compile changes |
| K9 | (13v ruling, section "Writers") | Confirmed below |

## Writers (13v ruling, confirmed)

None of the writers outside the lease (R-7 config PATCH, R-8 ingest cancel, R-9 pagerank, C-1 structure-graph delete,
C-2 batch metadata and sync) writes the staged compile event, the compile rows or the MAP rows. R-8 only triggers the
run's user cancel (A1c), which X5 covers. C-3 (RC-723) deletes source-side metadata only. A redelivered attempt's
compile rows are replaced by steps 4 and 7, not by the run-start purge (Facts). The X4 read residual stays named: a
balanced insert and delete during the paged source read can skip a row (RemoveChunks, RC-431).

## Production changes (the only ones)

| Id | Site | Change |
|---|---|---|
| C1 | `ingestion/task/pipeline_executor.go` | `loadDocumentCompiledState` and `reconcileDocumentCompiledProducts` become free functions (`loadCompiledState(ctx, eng, tenantID, kbID, docID)`, `reconcileCompiledProducts(ctx, db, eng, tenantID, kbID, docID, version, oldIDs, chunks)`; names may differ). The two methods keep their nil guards and call them with `s.deps.Engine`, `s.taskCtx`, `s.historyAnchor.Version()` (K6). Same progress messages. No other change in the file |
| C2 | new `ingestion/task/fork_compile_run.go` (lab-owned; X4's `fork_compile.go` keeps the loader) | `CompileForkDocument(ctx, in ForkCompileInput) (variants, taskTypes []string, err error)` with `ForkCompileInput{DB, Source, Compile engine.DocEngine; Tenant, KB *entity.…; Doc *entity.Document}`. Steps 1-9 of the page with K1-K3 and K6: (1) binding; not bound → nil; (2) sources on `Source`; empty → nil; (3) `Compile.CreateChunkStore(ctx, "ragflow_"+tenant, kb, size, "", "")` with the size from `wikiMapVectorSizeResolver`; (4) snapshot on `Compile`; (5) per template: params, `WithDatasetEmbeddingModel`, `Invoke`, keep compiled rows, collect MAP states; (6) `markCompiledProductsHidden`, the availability stamp from a DB status reload (as `stampDocumentAvailability`), `Compile.InsertChunks`; on an insert error delete the attempt's ids `{id, kb_id}` on a 5 s detached context; (7) reconcile with version 0; (8) `putWikiActiveStates(ctx, Compile, states)`; (9) return `mergeCompiledVariants(old, compiledVariants(rows))` and `mergeTaskTypes(old, compiledTaskTypes(rows))`. The failure rule (cells F1-F4) applies to every step. `DiscardForkCompile(ctx, db, compile, tenantID, kbID, docID) error`: snapshot ids `{id, kb_id}` deletes plus `clearWikiActiveStates` |
| C3 | `ingestion/service/fork_document.go` `runForkDocument` | between `:295` and `:296`: call C2 with `Source: engine.Get()`, `Compile: engine.CompileStore(engine.Get())`. An error returns from `runForkDocument` (it is a propagated stop, timeout, shutdown or lease cause, F2). Then set `result.CompiledVariants`/`CompiledTaskTypes` from C2 before `:297`. The comment `:305-308` loses "there are no compile variants" |
| C4 | `ingestion/service/fork_document.go` | `func (e *Ingestor) discardForkCompileDetached(leaseCtx context.Context, task *entity.IngestionTask)`: nil task or `e.deps.DB` nil → return; `forkrun.LeaseLost(leaseCtx, nil)` → log, return; detach `context.WithTimeout(context.WithoutCancel(leaseCtx), 5*time.Second)`; read the dataset's fork profile (`forkprofile.Of`) and the tenant (knowledgebase row); no profile → return; else `DiscardForkCompile` on `engine.CompileStore(engine.Get())`; an error logs `DISCARD-FAILED` with task, document and error |
| C5 | `ingestion/service/ingestion_service.go` | C4 calls, each after the site's existing clears and before its terminal status write: A1c (after the shutdown return, before `markStopped` `:1076`), A1d (before `markFailed` `:1086`), A1e (before `markFailed` `:1094`), A3 else-branch (`:1119-1120`), A4 (after the `LeaseLost` return `:1141-1144`, before `markFailed`), A5 (in the nested recover after the three clears, with `taskCtx.Ctx` when `taskCtx != nil`, before `markFailed` `:1341`). **None at** A1a, A1b, A2 (redelivery) |
| C6 | `component/knowledge_compiler/component.go` `overlayTemplateConfig` | K8 |
| C7 | `engine/testdata/compile_sites.tsv` | rows for C1 (the two helper sites move to the free functions; class `compile`: the fork path passes the view, the pipeline is unreachable on fork), C2 (`CreateChunkStore`, `InsertChunks`, `DeleteChunks` ×n, `Search`: `compile`), C3 (`engine.CompileStore` `view-injection`; `engine.Get` ×2: one `source`, one inside `CompileStore`'s argument; classes exactly as the pin's message asks), C4 (same as C3). Rows change only as the pin's failure lists them; any other row: stop |

## Failure and context cells

| Cell | Input | Expected |
|---|---|---|
| F1 `COMPILE-FAILED` | an error in steps 1-8 (binding read, source read incl. "source rows changed", store create, Compiler, insert, reconcile, MAP put) with a live run context | log `COMPILE-FAILED`; `DiscardForkCompile` on a 5 s detached context (the run context is live, the lease held); return no variants and **nil**; the run settles DONE, nothing staged |
| F2 propagated | `ctx.Err() != nil` or `forkrun.LeaseLost(ctx, err)` at the failure | return `errors.Join(ctx.Err(), err)` (or `err` when `ctx.Err()` is nil and the lease is lost); no discard inside C2; runTask's branch decides (A1a-A1e) |
| F3 inner deadline | a step error wrapping `context.DeadlineExceeded` with `ctx.Err() == nil` | F1 (swallowed): there is no task-wide deadline |
| F4 insert compensation | `InsertChunks` error | delete the attempt's ids, then F1 (which also discards) |
| D1-D6 discard sites | A1c, A1d, A1e, A3, A4, A5 for a fork document | C4 runs; no compiled or MAP row of the document remains; a following status toggle publishes nothing |
| D7 fence | lease lost at A3, A4 or A5; A1a; A1b; A2 | no delete issued, rows kept; the redelivered run's steps 4 and 7 replace them |
| D8 not fork | the same sites for a dataset without a fork profile | C4 returns after the profile read; no engine call |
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
- P5.14 [unit] K6: the pipeline reconcile with a version still appends tombstones; the fork path (version 0) appends
  none.
- P5.11 [unit] clear-site inventory: classes per call `runTask#1 discard`, `runTask#2 redelivery`, `runTask#3
  discard`, `failVisionGenerationChanged#1 discard`, `settleMessage#1 discard`. A `discard` function must also contain
  a `discardForkCompileDetached(` call, so a removed call fails the pin.
- Every pin gets a killed mutant before merge; the brief lists one mutant per cell.

## Named residuals and known differences (not fixed in X5)

- (a), (b): the page's lost-lease residuals, unchanged (A6/A7: STOPPED written outside `runTask`, no discard).
- (c) K4's dependency: if a start of a COMPLETED fork document without the clear is ever added, a discard could delete
  published rows without a `doc_deleted`. Today none exists (Facts), and X7 owns the clear.
- (d) The X6 dirty worker holds no run lease (§2.14 #11; 13v item-5 premise): a dirty compile claimed before the run
  can write rows the run's snapshot then owns. X6's brief chooses the fence.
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
  snapshot skips them, so neither the reconcile nor the discard deletes them. That the component's four variants never
  emit one is INFERRED (`productsToChunkDocs` over structure, wiki, tree and mindmap products); P5.2 and P5.3 assert
  that no nav row is written.
