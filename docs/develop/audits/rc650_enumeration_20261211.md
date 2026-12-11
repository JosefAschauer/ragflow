# RC-650 enumeration (2026-12-11, lab session): knowledge compile for fork-profile datasets

Status: **enumeration only, for review. No code, no design decision taken.** RC-650 is an A-candidate (operator
2026-12-11: wiki compilation on Qdrant is a go-live requirement, fork-profile datasets included). Every cell is
**lead-read** (file:line read by the author of this file in this run) unless it says *explorer* (a haiku sweep, not
re-read) or **SUSPECTED**.

Headline: a bound fork-profile document is **refused at its next parse**, not silently ignored (H13); prod compiles
on the plain parse path, and its wiki is an operator-started dataset task (§1.2); the recommended shape is a
compile store beside the fork store (§3.4), which depends on two operator calls.

## 0. Hard facts (re-verified)

Line numbers are the tree's at `619894b37d` (`spike/go-qdrant-rc1`). Three brief cites have moved and are corrected
here.

| # | Fact | Evidence | Status |
|---|---|---|---|
| H1 | The lab engine is `forkQdrantRouter`. It picks a surface **per dataset**, never per row type: a dataset with a fork profile goes to the bounded `qdrant.DocEngine`, any other to the `qdrant.ChunkStore`. A multi-dataset read that mixes kinds is refused. | `internal/engine/fork_qdrant_router.go:35-47`, `:97-122` (`surfaceOf`, `surfaceOfDataset`), `:164-195`, `:222-240` (`surfaceOfScope`), `:257-272` | lead-read |
| H2 | The bounded engine refuses `CreateChunkStore` and `InsertChunks` outright. | `internal/engine/qdrant/docengine.go:84-89` | lead-read |
| H3 | The bounded `Search` serves one shape: no match expression, rank feature or order; exactly one index and one dataset; a filter of `{doc_id}` or `{doc_id, kb_id = that dataset}`; no `*` or `_vec` projection. It applies **no availability filter**. **Brief cite corrected:** the function is at `:385-452` and `searchFilter` at `:353-382` (the brief said `:347-390`). | `docengine.go:353-382`, `:385-452`; `parseChunkCondition` `:179-259` (a `shapeSearch` condition refuses `kb_id`, `id` and `available_int`, `:189`, `:211`, `:221`) | lead-read |
| H4 | Bounded `DeleteChunks` accepts only `kb_id` (equal to the dataset), `doc_id`, `id` (a list) and `available_int` (with `doc_id`); every other key is refused. | `docengine.go:186-246`, `:315-346` | lead-read |
| H5 | A fork-profile document runs `runForkDocument` → `forkrun.Runner.Run`. Its result is built by `forkPipelineResult`, which sets no `CompiledVariants`, so `stagePendingCompileEvent` deletes the pending entry and nothing is published. | `internal/ingestion/service/fork_document.go:266-303`, `:309-320`; `ingestion_service.go:1641-1656`, `:1664-1678` | lead-read |
| H6 | The fork run refuses a document that selects a custom pipeline. So a fork-profile document can never carry a canvas Compiler component; a binding can only arrive in `parser_config`. | `internal/ingestion/forkrun/admit.go:144-152`; called at `runner.go:311`, `admit.go:257` | lead-read |
| H7 | **The sidecar's index mode does not reach the fork's compile step** (by call path, not by grep). `canonical_index.py` runs `embed_chunks`, `create_idx`, `insert_chunks`, the vision step and the TOC insert, then returns (`:920-993`). In the fork's own handler the compile is the step after those: `_run_document_post_chunking_if_last` at `task_handler.py:1168`, which the sidecar never calls. The compile **code** is vendored (`vision_sidecar/vendor/rag/flow/compiler/compiler.py`, `vendor/rag/svr/task_executor_refactor/dataset_wiki_generator.py`, `dataset_structure_merger.py`, `vendor/rag/advanced_rag/knowlege_compile/`), but no canonical mode calls it. | `vision_sidecar/canonical_index.py:920-993`; `ragflow_p1/rag/svr/task_executor_refactor/task_handler.py:1152-1175` | lead-read. Other modes: a grep for the entry names (`post_chunking`, `run_document_structure_compile`, `run_wiki_incremental`, `run_structure_merge`, `dataset_wiki_generator`, `dataset_structure_merger`, `rag.flow.compiler`, `knowlege_compile`) over `canonical*.py`, `lab_imports.py` and `fork_*.py` has one hit, the refusal in H13. Reach through a module that `canonical_bootstrap.load_index_modules` loads and another mode calls indirectly: **SUSPECTED** none (not traced). The vendored tree is at manifest `source_head de13f98db0`; `ragflow_p1` HEAD is `1a4f1a6d00`, so p1 line numbers can differ from the vendored copy |
| H13 | **A bound fork-profile document is refused, not silently parsed.** The sidecar's plan mode appends the refusal `structure_compile` whenever the document's `parser_config` yields any template group id (the fork's own `_parser_config_compilation_template_group_ids`). Go turns a non-empty `refused` list into `ErrNotAdmitted` for the run, and into a per-document refusal at re-parse admission. The contract documents it and two sidecar suites pin it. **This corrects the brief and the RC-650 register line** ("can be bound and never compiles. No error is shown"): the binding is stored without complaint (§4), and the **next parse fails** with a named reason. | `vision_sidecar/canonical_plan.py:419-423`; `vision_sidecar/CANONICAL.md:353-363`; `internal/ingestion/forkrun/runner.go:388-389`, `admit.go:292-293`; `vision_sidecar/test_canonical_plan.py:655,851,872`, `test_canonical_admit.py:190` (grep lines) | lead-read; **not probed at runtime** (0 lab bindings, H11) |
| H8 | Upstream documents compile inside the pipeline: the Compiler component's rows are ordinary pipeline output chunks. `processOutput` hides the wiki ones (`available_int = 0`), writes them with the source chunks through the index writer, reconciles the previous generation, and returns the variants. | `internal/ingestion/task/pipeline_executor.go:476-506`, `:537-538`, `:574-575`, `:825-835`, `:884-934` | lead-read |
| H9 | Retraction variants are read from the document's own compile rows with `VisitChunkGroups` and the filter `{doc_id: [doc]}`. On Qdrant that helper falls back to `Search` with `{doc_id, kb_id: [dataset]}`, **which the bounded engine serves** (H3). So this read works on a fork-profile dataset today and answers "no variants" only because no row exists. | `internal/service/document/knowledge_compile_status.go:37-57`, `:59-110`; `internal/engine/group.go:42-64` | lead-read |
| H10 | The fork binding key is **`compilation_template_group_id`** only (top level, or the legacy `ext` form). `forksettings` does not name `compilation_template_id` or `compilation_template_group_ids`. **Brief cites corrected:** `apply_dataset.go:46` is the function head, the key comparison is at `:64`; `document.go:424` is `PlanDocumentPatch`, the key handling is at `:548-556`; plus `parser_config.go:403`. | `internal/forksettings/normalise.go:36-106`, `apply_dataset.go:46-65`, `document.go:548-556`, `parser_config.go:397-403` | lead-read |
| H11 | Lab census, re-queried 2026-12-11 (lab MySQL `ragflow_go`, SELECT only): `%compilation_template%` in `knowledgebase.parser_config` **0**, `document.parser_config` **0**, `fork_dataset_profile.parser_config` **0**, `user_canvas.dsl` **0**. 27 datasets, 27 fork profiles. `knowledge_compile_docs` 3 rows. `compilation_template`: 3 rows, all `wiki`. | this run's query | lead-read (runtime) |
| H12 | Prod census: wiki and every structure kind on 0 prod datasets (counted as non-empty KB task-id columns). | `docs/develop/audits/readiness_20261107/prod_usage_census.md:38,148,166` | lead-read (the census file, not prod) |
| H14 | Go cannot write a fork text point: the connector refuses a text point without all three named vectors ("text lexical vector required; no automatic tokenizer"), and the lab's own rule is that fork rows reach Qdrant only through the index sidecar (rebase invariants L4, L17). | `internal/engine/qdrant/connector.go:485-486`; `internal/service/document/document_dataset_update.go:968-975` | lead-read |
| H15 | The upstream and the fork wiki rows are **different schemas**. Go: `type_kwd = wiki_page`, `scope_kwd = dataset`, `compile_kwd = wiki`, bookkeeping rows with synthetic `doc_id` (`wiki_map_active:<doc>`). Fork: `compile_kwd = "wiki_page"`, `type_kwd = "wiki_" + page_type` on entity rows, no `scope_kwd` in the wiki generator files. | `internal/ingestion/knowledge_compile/writer.go:183-185`, `:1560`; `wiki_map_store.go:83-93`; `ragflow_p1/rag/svr/task_executor_refactor/dataset_wiki_generator.py:109,806,850` and a `scope_kwd` grep with 0 hits over that file, `wiki.py` and `wiki_incremental.py` | lead-read (grep lines) |

## 1. Prod reference

Source: `ragflow_p1` (read-only). The lab's `vision_sidecar/vendor` copy was used as a cross-check for
`qdrant_conn.py` only; its line numbers are the vendored file's and are marked *(vendor)*.

### 1.1 Cells

| # | Cell | Finding | Evidence | Status |
|---|---|---|---|---|
| R1 | Binding | A dataset or document is bound through `parser_config["compilation_template_group_id"]` (a group, resolved to templates). There is no separate dataset-level binding table. A dataflow Pipeline can also carry a Compiler component with its own params. | `rag/svr/task_executor_refactor/chunk_post_processor.py:1136` (`_parser_config_compilation_template_ids(ctx.parser_config, ...)`); `:470-491` and `rag/flow/compiler/compiler.py:44-70,567` | `:1136` lead-read; the rest *explorer* |
| R2 | Per-document compile, **plain parse path** | **Not pipeline-only.** `TaskHandler.handle` routes any task type that is not a KB-level one to `_run_standard_chunking` (`task_handler.py:369-370`). After the insert, the vision step and the TOC, it calls `_run_document_post_chunking_if_last` (`:1168`). That runs `run_document_structure_compile` next to RAPTOR, on the last chunking task of the document only (`chunk_post_processor.py:1209-1293`). | `task_handler.py:300-370`, `:1152-1175`; `chunk_post_processor.py:1209-1260`, `:1285-1293` | lead-read |
| R3 | Per-document compile, gates | Returns at once when the config holds no template ids (`:1136-1138`) or no active template (`:1140-1141`). No `parser_id` test on this path. Tree templates and the others split at `:1162-1178`. The chat model is the ingestion chat model (`:1144-1150`); a model that cannot be resolved **returns silently** with a log line. | `chunk_post_processor.py:1131-1181` | lead-read |
| R4 | Per-document compile, which kinds | `load_active_templates` drops templates of kind `wiki`, so the per-document pass covers structure, tree and the other non-wiki kinds. | `rag/advanced_rag/knowlege_compile/runner.py:120-143` | lead-read. The pass's docstring (`chunk_post_processor.py:1126-1129`) says a template with `synthesis.enabled` can still produce wiki-style synthesis pages in this pass; that branch was **not read** (SUSPECTED) |
| R5 | Per-document compile, dataflow path | A dataflow task runs `_run_dataflow` and returns before the routing above (`task_handler.py:300-301`); its Compiler component compiles in the pipeline. | `task_handler.py:300-301`; `rag/flow/compiler/compiler.py:531` | `:300-301` lead-read; `compiler.py` *explorer* |
| R6 | **Wiki is dataset-level and operator-started** | Task type `wiki` calls `run_wiki_incremental(task_context, embedding_model, self._load_chunks_for_doc, mode=...)` (`task_handler.py:316-346`). The mode comes from the bound template's config. The task is queued by the dataset run action: `run_index` → `queue_raptor_o_graphrag_tasks` with a fake document id and the dataset's enabled documents. **A parse does not start it.** | `task_handler.py:316-346`; `api/apps/services/dataset_api_service.py:1359-1419`; `api/db/services/document_service.py:3243-3293` | lead-read. `wiki` is a valid index type and maps to task type `wiki` (`dataset_api_service.py:67,106-114`). `queue_raptor_o_graphrag_tasks` has two callers: `run_index` (`:1414`) and the visual-graph auto-queue (`document_service.py:2836`, `ty="visual_graph"`). So nothing but the run action queues a wiki task |
| R7 | Dataset-level structure merge | A structure-merge task type calls `run_structure_merge` (`task_handler.py:357-362`). It is queued on the `common` queue with the dataset id in the message (`document_service.py:3282-3290`). | as cited; `dataset_structure_merger.py:664` *explorer* | lead-read except the merger line |
| R8 | Store and collection | One Qdrant collection **per tenant**, `ragflow_<tenant>`; `kb_id` is a payload field stamped at the write, not part of the name. Compile rows and source chunks share it. | `qdrant_conn.py:969`, `:1100-1144` *(vendor)*; `rag/nlp/search.py:108-109` *explorer* | lead-read (vendor copy) + *explorer* |
| R9 | Point shape | Named dense vector plus two sparse vectors (`sparse`, `text_lexical`); the text-lexical vector is built **at insert** from the payload (`build_text_lexical_vector`), and the collection must be migration-ready or the insert is refused. `available_int` defaults to 1. | `qdrant_conn.py:965-1023`, `:1822-1868` *(vendor)* | lead-read (vendor copy) |
| R10 | Vector-less rows | A row with no dense vector is refused (`missing_dense_vector`) unless it is a bookkeeping row (`is_vectorless_bookkeeping_row`: graph checkpoints, build markers, wiki map state), which gets a zero vector of the collection's size. | `qdrant_conn.py:998-1015` *(vendor)*; `rag/utils/vectorless_rows.py:26-33` *explorer* | lead-read (vendor copy) |
| R11 | Per-document row shape | `compile_kwd`, `knowledge_graph_kwd`, `scope_kwd`, `doc_id`, `source_chunk_ids`, `q_<n>_vec`, `compilation_template_ids`; written with `docStoreConn.insert`. | `rag/advanced_rag/knowlege_compile/structure.py:963-1054`, `:1897-1906`, `:2651` | *explorer* |
| R12 | Retraction on delete | `detach_document_qdrant_ownership`: for owner fields `source_doc_ids`, `source_id`, `doc_ids_kwd`, a row whose only owner is the document is deleted, otherwise the document is removed from the list. `DocumentService.remove_wiki_products` has no caller. | `api/db/services/document_service.py:1138-1188`, `:2347`, `:1015` | *explorer* |
| R13 | Retraction on disable | Disabled documents are left out of the wiki eligibility set and of the run action's document list. | `dataset_api_service.py:1404-1407` lead-read; `dataset_wiki_generator.py:323-328` *explorer* | mixed |
| R14 | Retraction on re-parse | No strip found; the row id is stable, so a re-compile overwrites. | `structure.py:2642,2653-2669` | *explorer*, **SUSPECTED** (inferred, not traced) |
| R15 | Retrieval inclusion | The retrieval request carries `include_knowledge_compilation`, default **true**; false adds `must_not exists compile_kwd`. Structure entity and relation rows are kept out separately. | `vendor/api/apps/services/dataset_api_service.py:2503`, `vendor/api/utils/validation_utils.py:1227,1261` *(vendor, grep line)*; `rag/nlp/search.py:1235-1247` *explorer* | grep-read + *explorer* |

### 1.2 Answers

- **Only inside a dataflow Pipeline?** No. Prod compiles on the plain (naive / fork) parse path too (R2, R3). The
  register line for RC-650 ("Prod: wiki compiles run inside a dataflow `Pipeline`") is too narrow and should be
  corrected.
- **Two different triggers.** Structure, tree and the other non-wiki kinds compile **per document at the end of the
  parse** (R2-R4). **Wiki is a dataset-level task the operator starts** (R6). The lab's upstream Go mechanism has one
  trigger for everything: a compile event at task completion (H5, H8), and the old run routes are retired
  (`internal/router/router.go:393-395`, lead-read).
- **Which prod dataset kind is the lab's fork profile?** The plain one. A prod dataset parsed by `parser_id` (not a
  dataflow) is what the lab models as a fork-profile dataset: the same tenant collection, the same point shape, the
  same sidecar-run fork code (H7). Prod's dataflow datasets have **no** lab equivalent on the fork side, because the
  fork run refuses a custom pipeline (H6); in the lab a pipeline dataset is an upstream-kind dataset.
- **Consequence for parity.** "Like prod" for a fork-profile dataset means: bound by
  `parser_config.compilation_template_group_id`; rows in `ragflow_<tenant>` in the fork's point shape; included in
  fork retrieval by default (R15); owner-list retraction on delete (R12).

## 2. Lab gap cells

"Bounded" is `internal/engine/qdrant/docengine.go`. A refusal cite `:401` is the `searchFilter` refusal
(`:399-402`), `:389` the match/order refusal, `:415` the `_vec` projection refusal, `:88` `InsertChunks`, `:85`
`CreateChunkStore`, `:231` an unknown condition key, `:641` the update-value refusal (*explorer* only; the bounded
`UpdateChunks` was not lead-read). Cells marked *explorer* come from a haiku sweep that read each
call site (its table, 215 lines, was in the session scratchpad and is condensed in §2.6; the lead re-read only the
sites that say lead-read).

### 2.1 (a) Producing per-document compile rows

| # | Cell | State today | Evidence | Status |
|---|---|---|---|---|
| A1 | Admission | A bound document is refused at plan and at re-parse admission (`structure_compile`). Any fix must replace this refusal with the work, in the sidecar contract (`canonical_plan.py`, `CANONICAL.md`, the plan and admit suites and their Go goldens). | H13 | lead-read |
| A2 | Who can run the Compiler | Not the sidecar: no mode reaches the fork's compile (H7). Not the pipeline: a fork document has no canvas (H6). The Go Compiler component can run outside a pipeline: `compileDirtyWikiDocument` builds the component from params and calls `Invoke` with chunks it loaded itself. The component's own package has no engine call, but **`Invoke` reaches the engine through its injected deps**: `WikiPages` (`kcWikiPageStore`: similar pages, page by slug, pages by source chunk) and `WikiMapVersions` (MAP state reads and writes, store creation), both built on `kcWiringDeps.Engine`. So the whole `Invoke` is compile-surface work, not only the write after it. | `internal/ingestion/task/knowledge_compiler_wiring.go:190-274`, `:866-881`; store sites `:1202,1248,1272` and `wiki_map_store.go:52,94,123,152,187,259` (§2.6); component engine grep (0 hits) *explorer* | lead-read + *explorer* |
| A3 | Binding lookup for a Go compile | `loadWikiCompilerParams` → `findCompilerParams` walks `doc.ParserConfig` for the three keys and returns **the whole map that holds the key** as the Compiler's params. For a fork document that is the entire fork `parser_config` (the key is top level), `llm_id` included (`forksettings/create.go:22-24`). Whether the component accepts that map as params unchanged: **SUSPECTED** (`component.go:779-846` not read). The legacy `ext` form is found too (the walk recurses). | `knowledge_compiler_wiring.go:276-323`; `forksettings/normalise.go:84-100` | lead-read; param acceptance SUSPECTED |
| A4 | Source chunks | The fork run returns counts, not chunks (`forkPipelineResult` reads `out.ChunkCount`, `out.TokenCount`). The chunks are in `ragflow_<tenant>`. The existing loader's filter `{doc_id, available_int: 1}` is **refused** on the bounded engine; a plain `{doc_id}` read is served, and the availability and `compile_kwd` tests would move into Go. Which fork rows count as compile input (artifact-group rows, TOC row, vision-context rows): **SUSPECTED**, prod's `_load_chunks_for_doc` filter was not read. | `fork_document.go:309-320`; `knowledge_compiler_wiring.go:361-400`; bounded `:219-222`, `:399-401` | lead-read |
| A5 | Models | The component resolves a chat and an embedding model through `common.ResolveDeps(ctx, tenant, llm_id, embedding_model)`; the embedding defaults to the dataset's. Whether that resolves a fork dataset's embedding model and the lab's stub chat model: **SUSPECTED** yes (the fork run resolves the same `embd_id` through the Go factory, `fork_document.go:229-242`; `ResolveDeps` not read). | `internal/ingestion/component/knowledge_compiler/component.go:173-191` | lead-read (call site) |
| A6 | Writing the rows, reconciling the previous generation, returning variants | In the pipeline this is `processOutput`: hide wiki rows, write, reconcile, record wiki staging versions, persist the active MAP state, return `CompiledVariants`. A fork run has none of it. The `{doc_id}` read of the old generation (`:896`) and the id-list delete (`:967`) are served by the bounded engine, but the write is not (`:88`). | `internal/ingestion/task/pipeline_executor.go:476-538`, `:884-934`, `:941-970` | lead-read |
| A7 | Event staging | `stagePendingCompileEvent` works for any result that carries variants; `publishPendingCompileEvent` fires at task completion. Nothing fork-specific blocks it once A6 supplies variants. | `ingestion_service.go:1641-1678` | lead-read |
| A8 | Trigger semantics | Prod: non-wiki kinds per document at the end of the parse; wiki only when the operator runs it (§1.2). Lab upstream: every kind on the completion event. A Go compile on fork datasets inherits the upstream trigger, so a wiki would build **without** a run action. | R2, R6; `router.go:393-395` | lead-read |

### 2.2 (b) The store

| # | Cell | State today | Evidence | Status |
|---|---|---|---|---|
| S1 | Where fork text chunks live | The tenant collection `ragflow_<tenant>`, `kb_id` in the payload. The bounded engine addresses it by `baseName` and scopes every call by dataset. | `docengine.go:108-124`, `:140-156`; R8 | lead-read |
| S2 | Who writes them | The sidecar's index mode, with the vendored `qdrant_conn` (`create_idx`, `insert_chunks`), through a per-attempt Go gateway on loopback (`forkindex.Gateway`) that admits the range's rows. Go itself never builds a text point (H14). | `vision_sidecar/canonical_index.py:932-937`; `internal/ingestion/forkrun/sidecar.go:229-237`, `:301-310`, `:507-538` (grep lines for `sidecar.go`) | lead-read (`canonical_index.py`), grep-read (`sidecar.go`) |
| S3 | What a row there must be | A named dense vector of the collection's size, a `sparse` and a `text_lexical` sparse vector built by the fork's tokenizer, or a member of the fork's closed vector-less set. Any other vector-less row raises. | R9, R10 | lead-read (vendor copy) |
| S4 | Go compile rows against S3 | Upstream rows do not fit: vector-less bookkeeping rows outside the fork's set (contribution baseline, MAP versions), synthetic `doc_id`s, a different wiki schema (H15), and no fork tokens. | `wiki_map_store.go:83-93`; `wiki_contribution.go:123-129`; H14, H15 | lead-read |
| S5 | The upstream store for the same dataset id | `qdrant.ChunkStore` names one collection per dataset (`datasetCollectionPrefix + ragflow_<tenant> + "_" + dataset`). For a fork-profile dataset that collection does not exist and nothing routes to it (H1). The router admits creating it for any id with a knowledgebase row (`admitCreate`). | `internal/engine/qdrant/chunkstore.go:56-67`; `fork_qdrant_router.go:124-140` | lead-read |
| S6 | Existing readers of the tenant collection that would see compile rows there | The enrichment scan already skips `compile_kwd` rows; the gateway's availability stamp already distinguishes them; fork retrieval already carries the `compile_kwd` exclusion switch; the fork purge deletes by `{doc_id}` and would take a document's per-document compile rows with it on every re-parse. | `forkrun/enrich.go:403-415`; `forkindex/gateway.go:82-84`, `:1262-1273`, `:1386`; `forkquery/shapes.go:245-266`; `forkrun/purge.go:191` | lead-read (`gateway.go`, `shapes.go`), grep-read (`enrich.go`, `purge.go`) |

### 2.3 (c) The dataset-level consumer

| # | Cell | State today on a fork-profile dataset | Evidence | Status |
|---|---|---|---|---|
| C1 | First engine call of a wiki `doc_completed` batch | `processBatch` → `prepareWikiContributionDiff` → `LoadDocProductsByDocs` → `loadDocProductsBatch`: filter `{doc_id: [...], exists: compile_kwd}`. **Refused** at `:401`; the batch returns the error and nothing later runs. | `consumer.go:593-707`; `reader.go:337-345` (filter lead-read); call chain `wiki_contribution.go:366`, `reader.go:282-302` *explorer* | lead-read + *explorer* |
| C2 | Reads | Every merged-product, by-slug, similarity, contribution and MAP-state read is refused (`:401`, `:389`, or `:415` for the `q_*_vec` projection at `reader.go:148-153,194`). Served: the two `GetChunk` reads by id, and the `VisitChunkGroups` type read (`reader.go:249`). | §2.6 | *explorer*; `reader.go:148-153`, `wiki_contribution.go:97-109`, `wiki_map_store.go:52-62` lead-read |
| C3 | Writes | Every insert is refused (`:88`): merged wiki and structure, wiki graph, contribution, MAP state and versions. `CreateChunkStore` for the vector-less MAP row is refused (`:85`). | §2.6; `wiki_map_store.go:118-156`, `wiki_contribution.go:123-149` lead-read | *explorer* + lead-read |
| C4 | Updates and deletes | Id-list deletes with `kb_id` and the `{doc_id}` delete are served. Every delete or update that names `scope_kwd`, `type_kwd`, `compile_kwd`, `source_doc_ids`, `or`, or a payload update other than availability is refused (`:231`, `:641`). | §2.6; `writer.go:183-185` lead-read | *explorer* + lead-read |
| C5 | A refused read that is swallowed | `datasetArtifactRows` drops the `WalkRows` error and returns no rows, so a removal history would be silently empty. | `writer.go:1750-1761` | *explorer* |
| C6 | Counts | `knowledge_compile`: 9 served, 38 refused. Compile sites of `task/`: 3 served, 8 refused. | §2.6 | *explorer* |
| C7 | Batch failure | A failing batch retries without a cap and clears its message on each claim (RC-649). Any partial fix that leaves one refused call on the path loops. | `rc644_enumeration_20261211.md` §5 | lead-read there, not re-read |

### 2.4 (d) Retraction

| # | Cell | State today | Evidence | Status |
|---|---|---|---|---|
| T1 | Variant read on disable, enable and delete | Served by the bounded engine (H9). It answers "none" only because no compile row carries the document's `doc_id` **in the tenant collection**. If the rows live in another collection, this read looks in the wrong place and still answers "none". | `knowledge_compile_status.go:59-110`; `engine/group.go:42-64` | lead-read |
| T2 | Publishers | Status change: `document_dataset_update.go:177`, `document_parse.go:1106`. Delete: `document_crud.go:402-406`, `:454-481` → `deleteDocEngineData`, which deletes `{doc_id}` in the engine and publishes only when variants were found. Whether a fork-profile document's delete takes these two paths or a fork branch (the purger) first: **SUSPECTED** the same paths (not traced). | `document_crud.go:615-661` lead-read; caller lines grep-read | mixed |
| T3 | Consumer retraction | `DeleteDocLevelForDocs` (`{doc_id: [...]}`) is served. `StripMergedSources` (`{available_int, source_doc_ids}` scan, `source_doc_ids` update) and the structure ghost scan are refused. | `consumer.go:743-791` lead-read; §2.6 | lead-read + *explorer* |
| T4 | Re-parse | The fork purge deletes `{doc_id}` from the tenant collection only (`purge.go:191`). Upstream keeps the old compile generation until the new one is written (`pipeline_executor.go:936-940`). Per-document compile rows outside the tenant collection survive the purge and need the reconcile of A6. | as cited | lead-read (`pipeline_executor.go`), grep-read (`purge.go`) |
| T5 | Dataset delete | Whether a fork dataset's delete calls `DropChunkStore`, and what the bounded engine does with it: **SUSPECTED** it never drops a per-dataset store (the router sends a fork dataset to the bounded engine, `fork_qdrant_router.go:197-206`; the bounded method was not read). | router lead-read | SUSPECTED |

### 2.5 (e) Read routes

| # | Cell | State today on a fork-profile dataset | Evidence | Status |
|---|---|---|---|---|
| E1 | `GET/HEAD/PUT /datasets/:id/artifacts*`, `/navigation*`, `/skills*`, document structure routes | No handler or service has a fork-profile check. Every read pins `kb_id` and adds at least one more key, so each answers the bounded refusal (`:401` or `:389`) with the fork-retrieval route hint, not an empty page. | `router.go:398-416` lead-read; handler and service lines §2.6 | lead-read (routes) + *explorer* |
| E2 | `GET /datasets/:id/compilation/status` | DB only; answers for any dataset. | `router.go:393-395`; `compilation_status.go:41` | *explorer* |
| E3 | Retrieval, upstream route | `knowledgeCompilationFilter` builds `or[ordinary, scope_kwd]` for the upstream store. A fork dataset does not reach it: fork retrieval is served by the sidecar. | `internal/service/dataset/search.go:553-567` lead-read; reach *explorer* (retrieval internals not read) | mixed |
| E4 | Retrieval, fork route | The fork query carries `include_knowledge_compilation` (default true) end to end: route, adapter, sidecar. False adds `must_not exists compile_kwd` on the **tenant collection**. So fork retrieval includes compile rows only if they are in `ragflow_<tenant>` in the fork's shape. It also excludes structure entity and relation rows by `knowledge_graph_kwd`. | `forkquery/route/route.go:601-603`, `forkquery/retrieval/adapter.go:190`, `canonical_query.py:708` (grep lines); `forkquery/shapes.go:238-254` lead-read | grep-read + lead-read |
| E5 | Compiled-product serving (agentic) | `compiled_serve.go:163` filters by `source_chunk_ids` with `exists compile_kwd`: refused (`:401`). Whether a fork-profile chat reaches it: **SUSPECTED** not traced. | §2.6 | *explorer* |
| E6 | RC-644 P14 | RC-644 pins the bounded refusal on `artifacts/structure` for a fork-profile dataset. Any RC-650 fix that serves that route flips P14. | `rc644_fix_design_20261211.md` §3 | lead-read |

### 2.6 Engine call sites, condensed (*explorer*; verdicts on the bounded engine)

| Group | Sites | Verdict |
|---|---|---|
| Inserts | `writer.go:503` (WriteMerged), `:848` (structure), `:2283` (wiki graph); `wiki_contribution.go:128,146`; `wiki_map_store.go:94,259`; `knowledge_compiler_wiring.go:530`; `datasetartifact/service.go:963` | all REFUSED `:88` |
| Store creation | `wiki_map_store.go:123` `ChunkStoreExists` SERVED; `:152` `CreateChunkStore` REFUSED `:85` | mixed |
| Per-document product reads | `reader.go:342` `{doc_id, exists}` REFUSED `:401`; `reader.go:194` `{doc_id}` with `q_*_vec` REFUSED `:415`; `reader.go:249` (types) SERVED; `pipeline_executor.go:896` SERVED | mixed |
| Merged and wiki reads | `reader.go:404,428,471`; `writer.go:223,563,1824,2031`; `wiring:469,1248,1272` | all REFUSED `:401` |
| Similarity reads | `reader.go:712`; `wiring:1202` | REFUSED `:389` |
| State reads | `wiki_contribution.go:99`; `wiki_map_store.go:52,187` (`{id, type_kwd, available_int}`) | REFUSED `:401` |
| Source-chunk read | `wiring:368` `{doc_id, available_int}` | REFUSED `:401` |
| Structure reads | `writer.go:882,1062,1124` | REFUSED `:401` |
| By-id reads | `writer.go:595,1434`; `service.go:493` (`GetChunk`) | SERVED |
| Deletes, id list or `doc_id` | `writer.go:856,1114,1294,1412`; `wiki_contribution.go:188`; `wiring:610`; `pipeline_executor.go:967`; `service.go:784` | SERVED |
| Deletes, other keys | `writer.go:183,1150,1911,1922,1941,1959-1979,2006`; `wiki_contribution.go:196`; `wiring:635` | REFUSED `:231` |
| Updates | `writer.go:271,1381`; `service.go:556,946` | REFUSED `:641` |
| `WalkRows` | `writer.go:1750` (and `:1683` through it) | REFUSED `:401`, error swallowed |
| `datasetartifact` reads | `service.go:194,204,215,255,323,444,516,665,736,1005,1064,1139,1194,1291,1344,1396,1451,1684,1751,1783,1807,1845,1968`; `structure_graph.go:104,508,602,750,969,984,1295,1318,1382,1430,1467` | all REFUSED (`:401`, `:389`) |
| Agentic | `compiled_serve.go:163` | REFUSED `:401` |

Index name at every site: `ragflow_<tenant>`. The sweep did not use CodeGraph or Serena; a call through a method
value or another interface name would be missed (one was seen and traced: `consumer.go:540`).

## 3. Fix shapes and recommendation

### 3.1 What the evidence excludes

**Go writing compile rows into `ragflow_<tenant>` is not a shape.** Go has no fork tokenizer and its connector
refuses a text point without the fork's lexical vector (H14); the fork's insert refuses vector-less rows outside its
own closed set (R10, S3); the upstream rows use another schema and synthetic `doc_id`s (H15, S4); and the bounded
engine would have to grow general filters, updates and similarity search over a collection whose writes are fenced
and locked per tenant. "Extend the bounded engine" therefore survives only as "Go compiles and the sidecar inserts"
(shape Z below).

### 3.2 Shapes

| | X: compile store beside the fork store | Y: the sidecar compiles, as prod | Z: Go compiles, the sidecar inserts |
|---|---|---|---|
| Idea | The upstream Go Compiler and consumer run for fork-profile datasets. Their rows go to the dataset's own upstream `ChunkStore` collection (S5), which holds compile rows only. The fork's text and vision data stay where they are. | New canonical modes run the vendored fork code: the per-document compile after the index mode, and dataset-level wiki and structure-merge tasks. Rows land in `ragflow_<tenant>` in the fork's shape. | The Go Compiler and consumer run; every row is handed to a new sidecar mode that tokenizes, builds the fork's vectors and inserts into `ragflow_<tenant>`. |
| A1 admission | Lift `structure_compile` in plan and admit; contract, suites and goldens change. | The same. | The same. |
| A2-A7 per-document compile | A post-run step in `runForkDocument`: read source chunks with the served `{doc_id}` read, run the component as `compileDirtyWikiDocument` does, write, reconcile, return variants. New Go code in a lab-owned file; the component is reused unchanged. | New mode around `run_document_post_chunking_if_last`; the gateway must admit rows it cannot predict (LLM output), a new admission class. | As X, plus the insert mode. |
| S the store | One selector cell (below). Creation works through `admitCreate`; the vector-less first write needs the store created first (`ErrStoreMissing`, `chunkstore.go:376-383`), which `ensureInfinityChunkStore` already does on Qdrant once it is routed to the store. | None in Go. The fence, the tenant lock and the gateway apply to the new modes. | The bounded engine needs every read, update and delete shape of §2.6 (about 60 sites), on fork-shaped rows the upstream code does not expect (H15). |
| C consumer | Unchanged upstream code on the surface it is tested on. RC-644's fix and pins apply as they are. | Not used. Prod's own merge and wiki generator run instead; a Go scheduler or run route must queue them (the lab retired the run routes, `router.go:393-395`). | Unchanged code, new surface: each refused site of §2.6 must be made to work. |
| T retraction | T1 must read the compile store; delete must also remove the document's rows there; dataset delete must drop the store (T5). Re-parse needs A6's reconcile. | The fork's owner-list detach (R12) and the wiki generator's strip, through new modes or Go ports. | As X for events; strips run through the bounded engine. |
| E read routes | Served by the upstream code once the selector covers `datasetartifact`. RC-644 P14 flips. | A **second read implementation**: the Go routes read the upstream schema, the fork rows have another (H15). | Depends on which schema the sidecar writes; either the routes or fork retrieval see a foreign shape. |
| E4 retrieval inclusion | **Not delivered.** Fork retrieval reads `ragflow_<tenant>` only; `include_knowledge_compilation` stays a no-op on fork datasets. A named deviation from prod's default (R15). | Delivered, as prod. | Delivered only if rows are fork-shaped. |
| A8 trigger | Upstream's: every kind on the completion event. Wiki builds without a run action (differs from prod, R6). | Prod's, if a run route is rebuilt. | Upstream's. |
| Rules | Follows the upstream mechanism; no new Python beyond the plan-refusal change. | Adds Python glue and a second compile implementation beside the Go one (AGENTS.md:21-22: no new Python, no dual path; this file reads the `vision_sidecar` exception at `:19` as covering vision semantics, not compilation; that reading is the operator's to confirm). | New Python mode; breaks nothing in L4/L17 but doubles the write path. |
| Rebase and upstream impact | Lab-owned files: the router, `fork_document.go`, the sidecar plan. Upstream files: one selector hook per entry scope (consumer claim, dirty-wiki compile, `datasetartifact` service, document status and delete, agentic serving). Nothing to offer upstream. | Vendored code tracks the fork; new canonical modes are lab-only. The Go compile path stays upstream-only. No upstream file changes, but two implementations to keep in step at every merge. | Largest: bounded engine growth plus a mode plus schema mapping. |
| Size | Medium. | Large. | Largest. |

### 3.3 The selector cell (shape X)

The router chooses a surface per dataset (H1), and the compile code reaches the engine through the global
`engine.Get()` with the tenant's base name (`datasetartifact/service.go:125,461,772,1676,1837`,
`structure_graph.go:65,104`, `compiled_serve.go:158`, lead-read as grep lines). A compile read `{doc_id}` and a
source read `{doc_id}` look the same. So the router cannot infer the surface from the request, and it must not try
(a filter-sniffing rule would send a lifecycle read to the wrong store without an error).

Requirement, not design: the caller states the surface. Entry scopes that must state "compile store" for a
fork-profile dataset: the consumer's claim processing, the post-run compile step (the component's whole `Invoke`,
whose injected page and MAP stores read and write the engine, A2, and the write and reconcile after it), the
dirty-wiki compile, the `datasetartifact` service, `documentKnowledgeCompileTypes`, the delete's compile-row
removal, and agentic compiled serving. Source-chunk reads inside those scopes
(`knowledge_compiler_wiring.go:368`) must stay on the fork store. On a dataset that never compiled, the upstream
store answers a missing collection as empty for `Search` (`chunkstore_search.go:219-222`, lead-read) and returns
without work for deletes and updates (`chunkstore_update.go:35,204`, grep lines), so read routes need no store. A call that states the compile store for an upstream-kind dataset is a no-op (it is already there).
The fix-unit design picks the mechanism (a context value read by the router, or an engine view handed to those
scopes) and lists every site against it; a missed site fails closed with the bounded refusal, which is the safe
direction.

### 3.4 Recommendation

**Shape X**, sequenced after RC-644 (it reuses RC-644's guard change and pins, and replaces P14) and with RC-649
(an uncapped retry makes every missed site a loop, C7).

It is the only shape that reuses the upstream Go compile unchanged on a surface where it already runs, adds no
second compile implementation, and keeps Go out of the fork's collection. Its cost is the selector, a post-run
compile step, the lifecycle cells T1-T5 and the admission change A1.

**The recommendation depends on two operator calls. Neither is decided here:**

1. **Retrieval inclusion (E4).** Under X, a fork dataset's wiki pages are compiled, browsable and retracted, but
   they do not rank in fork retrieval, where prod's default includes them. If "wiki compilation on Qdrant" must
   include that, X is not enough and Y is the only shape that delivers it as prod does; a hybrid (X plus a second
   retrieval read fused in Go) was not costed and would need its own enumeration.
2. **Trigger (A8).** X builds the wiki on every completed parse; prod builds it when the operator runs it. If the
   prod trigger is required, X needs a run route and a gate on the event, which this file does not cost.

Kinds: X serves every template kind the upstream consumer serves (wiki; structure kinds once RC-644 lands). The
go-live requirement names wiki only.

## 4. Interim (binding entries to refuse or warn)

**Premise corrected (H13).** A fork-profile binding of `compilation_template_group_id` is not silently ignored: the
document's **next parse is refused** with `structure_compile`. The dataset-level entries (B3, B4) store the key
without complaint. The document-level entry B1 resets the document, and its plan runs the reset's admission
against the config as it will be after the PATCH **before any write** (`DocumentPlan.Precheck` →
`DocumentEffects.CheckReset(reset, p.Config)`, `document.go:325-370`, lead-read). If that admission is the sidecar's
admit mode, B1 already refuses at the door with `structure_compile`: **SUSPECTED**, the `CheckReset` implementation
was not read. The same question is open for B2. So the interim may already hold for B1/B2 and be missing only for
B3/B4, where the key spreads to every later upload (B5) and each of those documents fails its first parse. The two
upstream-only keys (`compilation_template_id`, `compilation_template_group_ids`) are different:
the fork predicate does not read them, so on a fork dataset they are stored and ignored, as prod ignores them.
Lab bindings today: 0 (H11), so an entry refusal breaks no stored state.

| # | Entry | What it does with the key today | Evidence | Status |
|---|---|---|---|---|
| B1 | Document PATCH with `parser_config` on a fork-profile document (`PlanDocumentPatch` → `planDocumentPatch`) | Normalises the key (top level and `ext`), stores it, sets `TemplateGroupChanged`, and that makes `configReset` true: the document is reset and re-parsed. | `internal/forksettings/document.go:424`, `:538-556`; `normalise.go:84-106` | lead-read |
| B2 | `POST /datasets/:dataset_id/documents/apply-parser-config` on a fork dataset (`DatasetConfigForDocument`) | Copies the dataset config onto each document; `configReset` is true when the group ids differ, a removal included. | `internal/router/router.go:392`; `internal/forksettings/apply_dataset.go:46-65` | lead-read |
| B3 | Dataset update with `parser_config` (`DatasetParserConfigBlock`) | `mergeParserConfig(stored, incoming)` deep-merges incoming over stored and never removes a key, so any of the three keys is stored. No normalisation of the group key here. | `internal/forksettings/dataset.go:258-294`; `parser_config.go:161-180`, `:310-321` | lead-read |
| B4 | Dataset create (`DatasetParserConfig` → `GetParserConfig(method, requested, env)`) | The requested config is deep-merged over the base and method defaults, so a requested key is stored. | `internal/forksettings/create.go:17-26`; `parser_config.go:122-156` | lead-read |
| B5 | Upload and dataset-file link (`UploadSnapshot`) | Every new document receives a copy of the dataset config, the key included. Not an entry of its own: it spreads B3/B4. A refusal at B3/B4 covers it. | `internal/forksettings/create.go:38-47` | lead-read |
| B6 | `configDelta.merge` (the locked re-derivation of B1's write) | Normalises the key again at the write. Covered by B1. | `internal/forksettings/parser_config.go:397-403` | lead-read (the cited lines) |
| B7 | The canvas Compiler component on a fork-profile document | Not reachable: a fork document with a pipeline id is refused before the run (H6). No refusal needed here. | `internal/ingestion/forkrun/admit.go:144-152` | lead-read |
| B8 | Web UI: the template-group selector on a fork dataset's settings page | Which page offers it for a fork dataset, and whether the ee-stub palette hides it: **SUSPECTED**, not read (`rc644_enumeration_20261211.md` §5 left the same point open). | none | SUSPECTED |

Other keys: `findCompilerParams` (`internal/ingestion/task/knowledge_compiler_wiring.go:296-323`, lead-read) reads
three keys on the upstream side: `compilation_template_id`, `compilation_template_group_id` and
`compilation_template_group_ids`. `forksettings` knows only the second (H10). B3 and B4 store all three (deep merge).

Shape of the interim, if ordered: first settle B1/B2 (read the `CheckReset` implementation and the
apply-parser-config admission). Then refuse a non-empty group id with one named error ("knowledge compilation is not
served on fork-profile datasets yet") at every entry that does not already refuse before its write: B3 and B4 for
certain, B1/B2 if their admission does not cover it. One pin per entry. A removal must stay admitted, or a bound
dataset can never be unbound. The plan refusal (H13) stays as the backstop.

## 5. Pins for the recommended shape (X)

One row per cell, one assertion and one mutant each. This is the input-shape table, not the final pin list: the
fix-unit design reviews it with the selector mechanism.

Tiers and fixtures:

- **integration**: real `qdrant-go` and the lab MySQL (the surface is chosen by the fork-profile predicate, a DB
  read, so a Qdrant-only fixture cannot build the case). The engine is the `forkQdrantRouter` the engine package
  builds, not a hand-made store; RC-644's design already asks for the narrowest test seam for that
  (`rc644_fix_design_20261211.md` §3), and these pins reuse it.
- **sidecar**: the sidecar suites named in `vision_sidecar/README.md`, with named test files only, plus the Go
  golden that reads the same fixture.
- No mock of the code under test. No live LLM: the Compiler's chat calls go to the chat stub in script mode. Rows
  carry fixed vectors where the cell does not test embedding; X6 is the one cell that needs an embedder.
- Fork text chunks for the fixtures are written by the fork's own index path (or imported fork points), never by a
  Go insert (H14).

| Pin | Cell | Tier | Input | Expected | Mutant |
|---|---|---|---|---|---|
| X0 (red first) | C1 | integration | a fork-profile dataset, one `doc_completed` wiki event for a document with staged wiki rows in the compile store, `processBatch` | the batch completes, nil error (today: refused at `:401`) | the selector removed from the consumer scope |
| X1 | A1 | sidecar + Go golden | plan and admit requests with `compilation_template_group_id: ["g1"]` | no `structure_compile` in `refused`; the result says a Go compile follows (the exact field is the design's) | the refusal restored |
| X2 | A4 source read | integration | a fork document with available chunks, one `available_int = 0` chunk and one `compile_kwd` row in the tenant collection | the compile input holds the available ordinary chunks only | the Go-side availability test dropped |
| X3 | A4 surface | integration | X2's read issued inside a compile scope | it is served by the fork store (rows come back), not the compile store (empty) | the source read routed by the scope's selector |
| X4 | A6 write | integration | a post-run compile with scripted chat output for one wiki template | per-document wiki rows exist in the dataset's compile collection with `available_int = 0`; the tenant collection gained no point | the write sent to the bounded engine (expects `:88`) |
| X4b | A2 reads during `Invoke` | integration | a second document compiled into a dataset that already has a merged page on the same subject (scripted chat) | the component finds the existing page (by slug or by source chunk) in the compile store and the run completes | the component's page store left on the bounded surface (refused `:401`/`:389`) |
| X5 | A6 store creation | integration | a first compile whose first write is a vector-less MAP row | the store is created at the dataset's vector size and the row is stored | `ensureInfinityChunkStore` left on the bounded surface (`ErrStoreMissing` or `:85`) |
| X6 | A5 models | integration | X4 with the dataset's real embedding model and the stub chat | the rows carry one `q_<dim>_vec` of the model's size; no error | the dataset embedding context dropped |
| X7 | A6 reconcile | integration | a second compile of the same document that drops one page | the dropped page's row is gone, the kept ones remain | the reconcile skipped |
| X8 | A7 event | integration | a completed fork task whose run compiled wiki rows | one `doc_completed` entry with variant `wiki` in the backlog | `CompiledVariants` left empty in the fork result |
| X9 | A7 no binding | integration | a completed fork task with no template group | no backlog entry, no compile collection created | the compile step run unconditionally |
| X10 | C2-C4 merge | integration | X0's batch to the end | a merged `wiki_page` row with `scope_kwd = dataset`, `available_int = 1`, `source_doc_ids = [d1]` in the compile collection | the merged write routed to the bounded engine |
| X11 | T1 variant read | integration | `documentKnowledgeCompileTypes` for a fork document with per-document wiki rows in the compile store | `["wiki"]` | the read left on the fork store (answers none) |
| X12 | T2/T3 delete | integration | delete that document | its per-document rows are gone from the compile store, a `doc_deleted` entry is queued, and after the batch the merged row whose only source it was is gone | the compile-store delete skipped |
| X13 | T3 shared page | integration | a merged row with sources `[d1, d2]`, `d1` deleted | `source_doc_ids == [d2]`, the row remains | the strip update skipped |
| X14 | T2 disable / enable | integration | disable, then enable, a compiled fork document | a `doc_disabled` then a `doc_enabled` entry; after each batch the merged page is absent, then present | the status publisher's read left on the fork store |
| X15 | T4 re-parse | integration | re-parse a compiled fork document (fork purge, then the run) | between purge and the new compile the old per-document rows are still in the compile store; after it only the new generation | the purge extended to the compile store |
| X16 | T5 dataset delete | integration | delete a fork dataset that has a compile collection | the collection is gone; the tenant collection's other datasets are untouched | the drop left to the bounded surface |
| X17 | E1 wiki routes | integration | `GET /datasets/:id/artifacts` and one page read on a fork dataset after X10 | 200 with the page | the service scope's selector removed (bounded refusal) |
| X18 | E1 no compile yet | integration | the same routes on a fork dataset that never compiled | the upstream answer for "no wiki" (an empty list), not a refusal and not a created collection | a read that creates the store |
| X19 | E6 structure route | integration | `GET /datasets/:id/artifacts/structure` on a fork dataset | the upstream answer; **replaces RC-644 P14** | P14's refusal restored |
| X20 | E4 deviation, pinned as such | integration (sidecar-backed query) | fork retrieval with `include_knowledge_compilation` true and false on a compiled fork dataset | the same hits both ways, none with `compile_kwd` | none (a deviation pin: it fails when inclusion is implemented, by design) |
| X21 | isolation | integration | an upstream-kind and a fork-profile dataset of one tenant, both compiled | each dataset's compile rows are in its own collection; neither route returns the other's pages | the selector applied without the dataset id |
| X22 | selector, fail closed | unit (router) | a compile-shaped request for a fork dataset **without** the selector | the bounded refusal, never the compile store | a filter-based inference added |
| X23 | selector, upstream no-op | unit (router) | a request with the selector for an upstream-kind dataset | served by the upstream store exactly as without it | |

Runtime acceptance (lab stack, after the pins): bind a wiki template group to a throwaway fork-profile dataset,
parse one document with the chat stub in script mode, wait for the compile log to reach COMPLETED, read the page
through the artifacts route, delete the document and see the page go; then the usual log scan
(`byte drift|traceback|panic`) and one retrieval smoke per test dataset.

## 6. Open and SUSPECTED

Operator decisions (§3.4): retrieval inclusion on fork datasets (E4), and the wiki trigger (A8). The interim (§4)
is a third: refuse at the binding entries now, or leave the plan refusal as the only guard until the fix.

Corrections this file makes to its inputs:

- RC-650's register line and the brief say a bound fork document is silently ignored. It is refused at the next
  parse (H13). The register entry should be corrected by the lab session.
- RC-650's register line says prod compiles wiki inside a dataflow Pipeline. Prod compiles on the plain path, and
  wiki is an operator-started dataset task (§1.2).
- Three brief cites moved (H3, H10).

SUSPECTED or not lead-read cells:

| Cell | What is not established | How to settle it |
|---|---|---|
| H7 | No canonical mode reaches the compile through an indirectly loaded module. | Trace `canonical_bootstrap.load_index_modules` and each mode's fork calls. |
| H13 | The refusal at runtime (never observed: 0 bindings). | Bind a group to a throwaway fork dataset and parse. |
| R1, R5, R8 (`search.py`), R11, R12, R13 (generator line), R15 (`search.py`) | *explorer* cites in `ragflow_p1`, not re-read. | Re-read the cited lines. |
| R4 | Whether the per-document pass writes wiki-style synthesis pages for a non-wiki template with `synthesis.enabled`. | Read `runner.py:281-601`. |
| R14 | Prod's re-parse handling of old compile rows (inferred from stable ids). | Trace the re-parse purge in `document_service.py`. |
| A4 | Which fork rows are compile input. | Read prod's `_load_chunks_for_doc`. |
| A5 | `ResolveDeps` on a fork dataset (embedding and stub chat). | Read `knowledge_compiler/common` `ResolveDeps`; X6 pins it. |
| S2, S6 | `sidecar.go`, `enrich.go`, `purge.go` cites are grep lines, bodies not read. | Read the bodies. |
| T2 | A fork document's delete and status paths reach `deleteDocEngineData` and the status publisher. | CodeGraph callers of `document_crud.go:402,454` against the fork document routes. |
| T5 | A fork dataset delete's engine calls. | Trace the dataset delete and the bounded `DropChunkStore`. |
| E3 | The upstream retrieval route is not reached for a fork dataset. | Read `search.go:400-440` and the fork-served branch. |
| E5 | Whether a fork-profile chat reaches `compiled_serve`. | CodeGraph callers of `compiled_serve.go:153`. |
| B1, B2 | Whether the reset's admission (`CheckReset`, and apply-parser-config's) already refuses a new group id before any write. | Read the `DocumentEffects.CheckReset` implementation and the apply-parser-config handler. |
| A3 | Whether the component accepts the whole fork `parser_config` as its params. | Read `component.go:779-846`. |
| X1 | The pin's expected value is a placeholder: what the plan result says in place of the refusal is a design choice. | The fix-unit design. |
| B8 | Which web page offers the group selector on a fork dataset. | Read `web/src` dataset settings; needs the bundle check if changed. |
| §2.6 | The whole per-site table is *explorer* work without CodeGraph or Serena; method-value call sites can be missing. | A CodeGraph `callers` pass over `DocEngine` methods before the fix-unit design fixes the selector's site list. |
| §3.2 Y, Z | Costed from the cells above, not from a trial; the gateway's admission rules for unpredicted rows were not read. | Only if the operator's E4 call makes Y the shape. |
| Not covered | Dataset version history and restore of compile products for a fork dataset (`chunkversion`, `artifact_version.go`, `restore_*.go`): engine-independent parts **SUSPECTED** unaffected; their engine calls go through the writer and reader and take the selector. Navigation (`NavService`) and skills on fork datasets: not read. | Enumerate with the fix-unit design. |

Impact checked: `codegraph explore` was used once for orientation and returned mostly unrelated symbols; the call
paths in this file were followed by reading the cited functions and by grep. No `codegraph impact` run was made,
because no symbol is changed in this unit. The fix-unit design owes the impact pass for the symbols it changes
(`forkQdrantRouter` methods, `runForkDocument`, `forkPipelineResult`, the plan refusal).
