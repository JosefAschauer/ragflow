# RC-644 read-only sweep: structure/compile rows on the upstream Qdrant ChunkStore (ragflow_go, spike/go-qdrant-rc1)

## Method and coverage
- codegraph callers/node/explore for symbols; `git grep` for literals under internal/ (scoped dirs listed per item). A shell `grep` call was rewritten by a hook and blocked once, so literal sweeps used `git grep` and Read; coverage is the listed dirs, not a proven-complete sweep of all of internal/.
- Row facts (structure, wiki): writer.go:700-866 (structure), writer.go:1193-1279 `mergedChunkMap` (wiki and merged rows).
- Not read: the body of `ChunkCount` production in the pipeline (pipeline_executor), the HTTP route string for the document update, the dataset update route, `chunkstore_search.go planSearch`.

## Row facts used below (read)
- Structure rows (`WriteMergedStructure`): `scope_kwd="dataset"`, `compile_kwd` always set (`ckwd` default `compileKwdStructure`), `doc_id=kb`, `available_int=1`; kg_build_meta marker `available_int=0`, `type_kwd="kg_build_meta"`. — writer.go:768-784, 824-834
- Wiki merged rows (`mergedChunkMap`): `scope_kwd="dataset"`, `compile_kwd` set (`CanonicalCompilationKind(p.Kind or variant)`), `doc_id=kb`, `available_int=1`, `type_kwd="wiki_<kind>"`. — writer.go:1196-1217
- So for every reader below, "compile_kwd non-empty" and "doc_id == kb" are true for both structure and wiki rows. `scope_kwd` and `type_kwd` differ only by value (both are `dataset` for scope; type differs).

## TASK A

Engine path: `internal/engine/fork_qdrant_router.go:257-272` (Search) routes a non-profile dataset to `r.store` (upstream ChunkStore) via `surfaceOfScope` (:221-237). `datasetFilter` (`internal/engine/qdrant/chunkstore_filter.go:23-33`) adds `kb_id` and translates the caller's Filter; `translateCondition` (:36-146) maps `must_not{exists}` to `is_empty` in `must_not`, and `exists` likewise (:86-89, :97-102). No default compile/scope exclusion exists inside the Qdrant translator.

| reader | entry file:line | exclusion predicate file:line | structure rows excluded? | wiki rows excluded by the same predicate? |
|---|---|---|---|---|
| 1a. `/api/v1/retrieval` (dataset search, upstream path) | `internal/handler/dataset.go:1267` → `internal/service/dataset/search.go:429` (`retrievalReq.Filter = knowledgeCompilationFilter(req.IncludeCompiledChunks, req.KnowledgeCompilationScope)`) → `nlp.Retrieval` | `search.go:553-566` `knowledgeCompilationFilter`: default (include nil, scope ""/"dataset") = `or[ {must_not exists compile_kwd}, {scope_kwd:"dataset"} ]`; include=false = `must_not exists compile_kwd`; scope "all" = no filter. `nlp/retrieval.go:866-868` adds `available_int=1` when absent. | **Not excluded by default.** Default `or` branch admits `scope_kwd=dataset` rows (structure and wiki). Excluded only when `IncludeCompiledChunks=false` (then both excluded) or scope "document" (then dataset-scope rows excluded). | Same as structure: default **included** (scope_kwd=dataset matches); excluded only under include=false. |
| 1b. chat retrieval | `internal/service/chat_pipeline.go:957-991` (`nlp.RetrievalRequest`, no `Filter` set) → `nlp.NewRetrievalService(...).Retrieval` | no compile predicate on this path; only the `available_int=1` default (`nlp/retrieval.go:866-868`). Post-hoc `PruneDeletedChunks` (`nlp/retrieval.go:1436-1499`) **keeps** dataset compile chunks (`isDatasetCompilationChunk` :1537-1542, `scope_kwd=="dataset" && compile_kwd!="" && doc_id==kb_id`). | **Included** (read: Filter absent in the request literal). | **Included** (same keep rule, both match). |
| 1c. agent retrieval tool (`excludeCompiled`) | `internal/agent/tool/retrieval_nlp.go:499-507` (ExcludeCompiled, set by `internal/agent/tool/agentic_search.go:126`) | `retrieval_nlp.go:504-506` `must_not:{exists:compile_kwd}` | Excluded | Excluded (same predicate) |
| 1d. agent OnlyOriginalText | `internal/agent/tool/retrieval_nlp.go:536-541` (callers `internal/agentic_rag/compiled_evidence.go:260`, `internal/agentic_rag/locate_search.go:174`) | `available_int=1` + `must_not exists compile_kwd` (:537-540) | Excluded | Excluded (same predicate) |
| 1e. retrieval test endpoint (dataset retrieval test) | `internal/service/chunk/chunk.go:504` (`retrievalReq` with no Filter) | none on this path | **Included** | **Included** |
| 2. document chunk list | `internal/service/chunk/chunk.go:1021` `ChunkService.List`; Filter `chunk.go:1119-1122` (`doc_id`, `must_not exists compile_kwd`), `available_int` only if requested (:1133-1136) | `chunk.go:1121` `must_not:{exists:"compile_kwd"}` (plus `doc_id` match, :1120) | Excluded (both predicates) | Excluded (same `compile_kwd` predicate; wiki rows also have doc_id=kb so the doc_id clause also excludes them) |
| 2b. chunk get (single chunk) | `internal/service/chunk/chunk.go:773-789` (GetChunk, compile_kwd check) | `chunk.go:787-789` `!IsEmpty(chunk["compile_kwd"])` → not found | Excluded | Excluded (same predicate) |
| 3. chunk counts / chunk_num recount | `internal/service/document/document_crud.go:161` `ApplyDocCounts` (delta on chunk_num, :170-192), called from `internal/ingestion/service/doc_state.go:107` with `r.ChunkCount`; `internal/service/chunk/chunk.go:2512-2570` `incrementChunkStats` (delta arithmetic; called from AddChunk at chunk.go:2272 only). Neither issues an engine count query in these paths. | none: counts are carried values or deltas | Not counted (no engine count read). Source of `r.ChunkCount` not read. | Not counted (same). |
| 3b. `nextSourceChunkOrder` (new-chunk order lookup, not a count) | `internal/service/chunk/chunk.go:1896-1927`, Filter :1908-1912 | `must_not exists compile_kwd` (:1911) and `exists doc_type_kwd` (:1910) | Excluded | Excluded |
| 4. document delete cleanup | `internal/service/document/document_crud.go:615` `deleteDocEngineData`, delete at :621 and retry :626, condition `{"doc_id": docID}` | **none** (condition is doc_id only; datasetFilter adds kb_id, `chunkstore_filter.go:28`) | **Not touched**: structure rows have `doc_id=kb` (writer.go:773-774), so `doc_id=<document id>` never matches them. | **Not touched** (wiki rows also `doc_id=kb`, writer.go mergedChunkMap :1200). |
| 4b. image cleanup on document delete | `internal/service/document/document_parse.go:999-1030` `deleteDocumentChunkImages` (Filter doc_id only :1019; `compile_kwd` non-empty rows skipped :1028-1029) | `document_parse.go:1028` | Skipped for image removal | Skipped |
| 4c. re-parse drop | `internal/ingestion/service/doc_state.go:150-154` `{id:dropped, kb_id, doc_id}` | includes doc_id = document | Not matched | Not matched |
| 4d. dataset delete (for completeness) | `internal/service/dataset/crud.go:1262` `{doc_id: docIDs}`; `internal/service/user_delete.go:563` `{kb_id}` | none / kb_id | `user_delete.go:563` removes all rows of the kb, structure and wiki included | same as structure |

Enumeration completeness: the reader list came from `git grep` for `compile_kwd`/`scope_kwd` in nlp, agent, chunk, dataset, document, handler, and the qdrant engine (internal/engine/qdrant/*: no compile/scope exclusion in the qdrant translator; only `type_kwd`/`knowledge_graph_kwd` at chunkstore_filter.go:105 and `available_int` at :70-75). A reader that filters by `available_int` alone (no compile predicate) would surface structure and wiki rows; the `available_int=1` default at nlp/retrieval.go:866-868 is exactly that case.

## TASK B

### B1. Entry points that set `compilation_template_id` / `compilation_template_group_id`
| entry | file:line | writes which field | engine-type check today? |
|---|---|---|---|
| Apply dataset parser config to documents: `POST /api/v1/datasets/:dataset_id/documents/apply-parser-config` | route `internal/router/router.go:392` → `internal/handler/document_apply_parser_config.go:13` → `internal/service/document/document_apply_parser_config.go:53` → `fork_apply_parser_config.go:40` (`applyForkDatasetParserConfig`) → `internal/forksettings/apply_dataset.go:46` `DatasetConfigForDocument` (uses `templateGroupIDsChanged` :64) | document parser_config (group id via forksettings) | No `GetType`/engine call in these files (read by grep of the set; not all bodies read). |
| Document update (fork): `handler/document.go:1825` `UpdateForkDocument` → `internal/service/document/fork_document_update.go:83`, :143 → `internal/forksettings/document.go:424` `PlanDocumentPatch` → :548 `normalizeTemplateGroupIDs` (`forksettings/normalise.go:84-99`) | document parser_config `compilation_template_group_id` (top-level and ext) | Not read for an engine check. The route string for this handler was not read. |
| Dataset parser_config write (dataset PUT) | not read. `forksettings/normalise.go:36, 64-100` normalises the key only; it has no caller that persists a dataset row (callers: planDocumentPatch and tests). | dataset parser_config (per the brief) | not read |
| Canvas Compiler component | params parsed `internal/ingestion/component/knowledge_compiler/common/types.go:160-175` (one of the two ids required); resolved `component/knowledge_compiler/component.go:326-352`; canvas presence check `internal/agent/component/dynamic_params.go:132`; palette/template `internal/agent/templates/compiler.json:8, 320` | canvas component params | No engine check: `git grep "GetType\|GetEngineType\|engine.Get"` over `internal/ingestion/component/knowledge_compiler` and `internal/agent/component/*.go` returned nothing. |
| Task wiring | `internal/ingestion/task/knowledge_compiler_wiring.go:243-245` (sets `params["compilation_template_id"]`), :301-330 (reads/validates) | task params | not read further |
| Wiki detection reader (reads, not sets) | `internal/service/datasetartifact/service.go:1585-1604` | — | — |

Summary: no write path checks the doc engine type. The engine gate sits downstream: writes at `internal/ingestion/knowledge_compile/writer.go:364-377` (`datasetStructureSupported`: only infinity, elasticsearch, opensearch, "" = supported; qdrant is not) and reads at `internal/service/datasetartifact/structure_graph.go:687-698` / `:958`.

### B2. Palette / listing of structure kinds
| surface | file:line | note |
|---|---|---|
| Web kind enum (knowledge_graph, timeline, mind_map) | `web/src/constants/compilation.ts:19-24` | enum values |
| Web processing type (mindmap, timeline) | `web/src/pages/dataset/compilation/constants.ts:24-25, 81-82` | |
| Web ee-stub palette (the StructureKinds list is EMPTY) | `web/src/ee-stub/pages/dataset/compilation/constants.ts:2` (`StructureKinds = [] as const`) | Which constants module the build resolves is INFERRED (not verified in the bundler config). |
| Web knowledge kinds | `web/src/constants/knowledge.ts:153, 168-169, 191-192, 225-240` | |
| Canvas palette | `internal/agent/templates/compiler.json` (Compiler component template) | |
| Go structure kind names | `internal/engine/types/compilation.go` (`CanonicalCompilationKind`, `isCompilationKind`) | referenced; not read in full |

### B3. Where a compile task is enqueued for a dataset
| enqueue | file:line | engine check |
|---|---|---|
| `PublishCompleted` (doc_completed) | `internal/ingestion/service/ingestion_service.go:1675` (`publishPendingCompileEvent`); `internal/ingestion/task/knowledge_compiler_wiring.go:452` (`replaceDirtyWikiProducts`) | none seen at the call sites (publish helper `internal/ingestion/knowledge_compile/event.go:114-119` nil-checks the publisher only) |
| `PublishEnabled` / `PublishDisabled` | `internal/service/document/knowledge_compile_status.go:49-51` | none seen |
| `PublishDeleted` | `internal/service/document/document_crud.go:655` (`deleteDocEngineData`), `document_parse.go:529` (`clearParseResults`), `internal/service/user_delete.go:301` | none seen |
| Dataset rebuild | `internal/ingestion/knowledge_compile/consumer.go:382` `RebuildDataset`, publish at :456 | not read beyond the call |
| Backlog append (the scheduler) | `internal/ingestion/knowledge_compile/scheduler.go:100` (Publisher), :231-252 (`mysqlScheduler.Publish`, `publishEntry`) | none |
| Scheduling table | `internal/ingestion/knowledge_compile/scheduler.go` (knowledge_compile_docs; entity `internal/entity/knowledge_compile_doc.go`) | |

### B4. `processBatch` failure behaviour (`internal/ingestion/knowledge_compile/consumer.go`)
| step | lines | behaviour on error |
|---|---|---|
| Deletes and strips (only if `len(deleted)>0 \|\| len(disabled)>0`) | :743-792 | `DeleteDocLevelForDocs` :751-760 returns err; `StripMergedSources` :765-773 returns err; `DeleteStructureForDocs(delIDs)` :776-784 returns err (no retry inside); `removeNavLocked` :785-791 returns err. `delIDs = retractedDocIDs` (deleted + disabled, :700-705). |
| Nav upsert | :863-877 | returns err |
| **Structure merge** `mergeStructureDataset` under write lock | :884-892 (call), :1682-1791; `return c.writer.WriteMergedStructure` at :1789 (only when buckets non-empty, :1780-1782) | returns err at :891 |
| Wiki dedup/merge, deleter, dedup | :905-949 | each returns err |
| **Wiki write** `WriteMerged` under write lock | :1167-1187 (call at :1168; err return :1186) | returns err. Structure merge (:884) runs earlier in the same batch, so when the structure step fails, the WriteMerged call is never reached. |
| Wiki graph projection | :1198-1206 | returns err |
| Wiki contributions commit | :1207-1209 | returns err |
| Tombstone clears commit | :1214-1218 (after all writes) | only on full success |
| Ack / retry decision (caller `processClaim`) | `consumer.go:287-311` | On `batchErr != nil`: no `Ack`; `scheduler.SetError` :302 (writes `error_msg` only); compile log FAILED :306; return. Batch stays inflight. |
| Ack on success | :312 | |
| Retry mechanism | `internal/ingestion/knowledge_compile/scheduler.go:632-672` `TryClaim` → `reclaimOne` :691+ → `requeueInflight` :204-225 moves inflight rows back to backlog once `claim_expires_at` has passed | Retry happens on the next claim after the lease TTL expires; no per-batch attempt counter found. |
| Retry cap / terminal state | none found. `internal/entity/knowledge_compile_doc.go:49` documents `ErrorMsg` as the latest failure/retry diagnostic; grep of knowledge_compile and entity/dao for attempt/retry/max-attempt returned no counter. | INFERRED from absence: no cap, no terminal FAILED state for the dataset row; the batch is retried indefinitely at each lease expiry. |

What this means on the lab's qdrant engine (read-path reasoning):
- `GetType()` of the bounded DocEngine is "qdrant" (`internal/engine/qdrant/docengine.go:75`), and the router forwards it (`internal/engine/fork_qdrant_router.go:366-368`).
- `WriteMergedStructure` returns `errDatasetStructureUnsupported` on qdrant (`writer.go:704-706`), and `DeleteStructureForDocs` does the same for any non-empty list (`writer.go:1036-1043`: the empty check is first, then the engine guard).
- So on qdrant: (a) any batch that contains a structure or mindmap product fails at consumer.go:884-892 before the wiki WriteMerged at :1168, and it is retried, so the wiki products of that batch are not written; (b) any batch with a deleted or disabled doc fails at :776-784 before the structure merge and wiki write, and it is retried the same way.
- Caveat: (a) and (b) are read from code paths; no runtime run was done. Whether a lab dataset actually has structure products in its batches was not checked.

## Impact checked (for a reader of this sweep)
- `WriteMergedStructure` callers: `consumer.go:1789` (via mergeStructureDataset), tests (codegraph callers).
- `processBatch` callers: `processClaim` `consumer.go:267`.
- `PruneDeletedChunks` callers: `nlp/retrieval.go` (plus tests only).
- `knowledgeCompilationFilter` callers: `dataset/search.go:429` and tests.

## Summary for RC-644 (answer first)
- Structure rows and wiki merged rows are excluded by the same predicates everywhere except /api/v1/retrieval default and chat retrieval (no exclusion; both kinds included), and the dataset retrieval test. Chunk list, chunk get, and the chunk order lookup exclude both; document delete never touches either (both have doc_id = kb).
- On the upstream Qdrant store, default `/api/v1/retrieval` returns dataset-scope compiled rows (structure, wiki, and nav dataset rows) because the default `or` branch admits `scope_kwd=dataset`. Chat retrieval does the same with no filter at all.
- On the lab's qdrant engine, the compile consumer fails any batch that has a structure product or any deleted/disabled doc, before the wiki write; no retry cap or terminal state exists (retried each lease expiry). Reasoning is from code, not run.
