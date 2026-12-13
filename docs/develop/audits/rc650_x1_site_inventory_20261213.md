# RC-650 X1 stage a: site inventory table, amended pass r2 (enumeration, 2026-12-13)

Read-only enumeration at HEAD `9190d45342` (production `.go` identical to `6fee37f7a8`: `git diff --name-only 6fee37f7a8..HEAD` lists no non-docs file). Input brief: `docs/develop/audits/rc650_x1_inventory_brief.md`. No code, no other file touched.

**Amendment r2.** This file applies the lead rulings R1, R4, R5, R7, R8 of section 7 to the first table (`rc650_x1_site_inventory_20261213.md`): scope gains `ingestion/service/ingestion_service.go`, `server/bootstrap/agent.go`, `ingestion/forkrun/purge.go`; no `engine.CompileStore(` call exists at HEAD (so no `view-injection` row yet; the four planned ones are in section 3); class `unreachable-on-fork` takes the 16 rows of R7; `fork_embedding_check.go:314` is `source` (R4); `purge.go` rows are `source` (R8); section 5 is recounted by script; section 2 owners follow. Sections 6 and 7 are verbatim from r1: section 6 describes the r1 state and is superseded where section 7 rules otherwise.

**KEY format.** KEY keeps `|` as separator, escaped `\|` inside the table cell. The checked-in pin table (a separate testdata file X1 writes from this table) uses `::` as separator (R9); this markdown stays the reviewed record.

**Output location.** Written under the session scratchpad; the caller copies it to `docs/develop/audits/`.

## Method (and what a missed site would look like)

- Scope: 147 production `.go` files (no `_test.go`): the 144 of r1 (seven directories plus three named files, found by `find`, recursively) plus `ingestion/service/ingestion_service.go`, `server/bootstrap/agent.go`, `ingestion/forkrun/purge.go` (R1, R8). Subdirectories swept: `ingestion/knowledge_compile/templates/wiki`, `ingestion/task/tool`, `ingestion/task/indexdoc`, `agentic_rag/decisionhead`, `service/document/testdata`, `service/dataset/testdata`: zero verb or `engine.Get` sites in them (see Brief challenges item 6 for whether the pin recurses).
- Verb sweep: text search for `\.(CreateChunkStore|InsertChunks|UpdateChunks|DeleteChunks|DropChunkStore|ChunkStoreExists|Search|GetChunk)\b` (no `(` required, so method values would show) over those files: 129 hits. Helper and `engine.Get` sweep: `\bengine\.(Get|WalkRows|VisitChunkGroups|RefuseDatasetFeature|Type|InitDocEngine)\b|\bWalkRows\b|\bVisitChunkGroups\b`: 41 hits. Enclosing function from the nearest preceding `^func ` line, then verified for all 156 rows: the nearest preceding column-0 line that is neither blank nor a comment must start with `func ` (154 did; the 2 others, `GrepAdapter.fetchScoped` and `NewPipelineExecutor`, close a multi-line signature, checked by hand; none sits at package level); `<n>` counted per (function, verb) in line order. Receiver provenance was read from constructors and field declarations (grep and `sed`); `codegraph callers` was used only as a spot check (`NewBm25Adapter`, `WalkRows`), because CodeGraph does not enumerate syntactic occurrences by name.
- Dropped as not call expressions (listed in "Excluded occurrences"): comments, one struct field type, `&entity.Search{}` literals.
- Method values of a verb or of a helper in scope (`f := x.Search`, a verb passed as an argument): none found, because the verb pattern needs no `(` and every one of the 129 hits is a call, a comment or an `entity.Search` literal; no `WalkRows`/`VisitChunkGroups` value either.
- A missed site would be: a selector split over two lines (`x.` at line end; checked: no line in scope starts with `.Verb`), an aliased import of `ragflow/internal/engine` (checked: every one of the 34 importing files in scope uses the bare path, no alias), a site inside a package-level `var f = func` (checked: every row has a named enclosing func), a verb reached through an interface-embedded wrapper with a different method name (not a verb occurrence; the pin cannot see it either), or a line with two occurrences (checked by a per-line count: exactly one such line, `structure_graph.go:108`, two rows).
- Build tags: of the 144 files only `stub.go` files (`!ee`), `knowledge_compile/dataset_log_kinds_stub.go`, `service/dataset/{compilation_kinds_stub,ingestion_permission_stub}.go` (`!ee`), `knowledge_compile/structure_integration.go` (`integration`), `agentic_rag/decisionhead/session*.go` (`cgo`, `!cgo`) carry a constraint. None contributes a row (the stubs have no verb or `engine.Get`; `structure_integration.go` only calls `WriteMergedStructure`). So every row below is in an untagged file.
- Class rule for `engine.Get` rows (applied uniformly): the class of the handle the call yields for that consumer (compile when the consumer is a compiled-row reader or writer, `both` for a service handle from which a pass derives a second store, `router-on-purpose` when the consumer stays on the router, `source` when it feeds a fork source purge).
- Class rule for a site a fork dataset cannot reach (R7; r1 used `router-on-purpose`): class `unreachable-on-fork`, the guard stays in the evidence (C26, C27, C29, `service/dataset/embedding.go`, all five `pipeline_executor.go` rows). `router-on-purpose` keeps only rows a fork dataset reaches that stay on the router by decision. Class `view-injection` (R1) is for `engine.CompileStore(...)` calls only.
- Design sources: `rc650_fix_design_20261213.md` §1.1, §2.0, X1, X4-X9 change sites; site table `rc650_engine_site_table_20261213.md` rows A1-E14.
- r2 sweeps over the three added files, same patterns: verb sweep: `purge.go` 3 hits (`:149`, `:191`, `:323`), the other two none; helper and `engine.Get` sweep: `agent.go:74,:80,:94`, `purge.go:483`, `ingestion_service.go` none (`:572` is `WithStorage(e.deps.Engine, e.deps.DB)`, a field, not `engine.Get`). `engine.CompileStore(`: no occurrence anywhere under `internal/` (grep), so no `view-injection` row exists at HEAD. No aliased import in the three files (`purge.go:12`, `agent.go:29` bare; `ingestion_service.go` does not import `engine`). `purge.go:483` sits in the package-level `var Purgers = func()`, so the r1 statement that no row is in a package-level `var f = func` no longer holds for that one row (enclosing name `Purgers`). No method value of a verb in the three files.
- R5 (pin recurses into subdirectories of the scope): changes nothing at HEAD, because the r1 `find` already recursed and found zero sites in every subdirectory, and no `engine.CompileStore(` exists anywhere.

## Rows

KEY separator `|` is escaped as `\|` inside the table cell (pin table: `::`, R9). OWNER is in section 2.

| KEY | CLASS | RECEIVER | LINE | SITE-TABLE ROW | EVIDENCE |
|---|---|---|---|---|---|
| `agentic_rag/agent.go\|Run\|engine.Get\|1` | router-on-purpose | `(returns the handle)` | 760 | E13 | design 1.1 E13 (agent.go:760) |
| `agentic_rag/bm25_service.go\|Bm25Adapter.SearchBm25\|Search\|1` | router-on-purpose | `b.docEngine` | 134 | D30 | design 1.1 E13: agentic_rag stays on the router; handle comes from bootstrap/retrieval.go:40,74 (engine.Get()) |
| `agentic_rag/compiled_evidence.go\|searchOriginalChunksForQuestion\|Search\|1` | not-engine | `svc` | 249 | NEW | receiver svc = runtime.GetRetrievalService() (compiled_evidence.go:232), a retrieval service, not a DocEngine |
| `agentic_rag/compiled_evidence.go\|readCompiledClaimsByChunk\|engine.Get\|1` | router-on-purpose | `(returns the handle)` | 285 | E13 | design 1.1 E13 (compiled_*.go) |
| `agentic_rag/compiled_evidence.go\|readCompiledClaimsByChunk\|Search\|1` | router-on-purpose | `de` | 297 | D27 | design 1.1 E13 (compiled_*.go); de = engine.Get() at :285 |
| `agentic_rag/compiled_evidence.go\|searchClaimRows\|engine.Get\|1` | router-on-purpose | `(returns the handle)` | 572 | E13 | same |
| `agentic_rag/compiled_evidence.go\|searchClaimRows\|Search\|1` | router-on-purpose | `de` | 576 | D28 | design 1.1 E13; de = engine.Get() at :572 |
| `agentic_rag/compiled_knowledge.go\|datasetsHaveCompiledKnowledge\|Search\|1` | router-on-purpose | `de` | 74 | D24 | design 1.1 E13; de parameter from toolsForRun (agent.go:760 engine.Get()) |
| `agentic_rag/compiled_knowledge.go\|datasetsHaveClaims\|engine.Get\|1` | router-on-purpose | `(returns the handle)` | 129 | E13 | same |
| `agentic_rag/compiled_knowledge.go\|datasetsHaveClaims\|Search\|1` | router-on-purpose | `de` | 134 | D25 | design 1.1 E13; de = engine.Get() at :129 |
| `agentic_rag/compiled_serve.go\|fetchCompiledProducts\|engine.Get\|1` | router-on-purpose | `(returns the handle)` | 158 | E13 | same |
| `agentic_rag/compiled_serve.go\|fetchCompiledProducts\|Search\|1` | router-on-purpose | `de` | 163 | D26 | design 1.1 E13; de = engine.Get() at :158 |
| `agentic_rag/grep_service.go\|GrepAdapter.fetchScoped\|Search\|1` | router-on-purpose | `g.docEngine` | 192 | D30 | package agentic_rag stays on the router (E13 names compiled_*/agent.go/tool_navigate_structure; grep adapter not named: INFERRED same decision); handle bootstrap/retrieval.go:73 |
| `agentic_rag/kg_service.go\|KgAdapter.graphRowsExist\|Search\|1` | router-on-purpose | `a.docEngine` | 410 | D30 | same as grep adapter (not named in E13: INFERRED); handle bootstrap/retrieval.go:84 |
| `agentic_rag/kg_service.go\|KgAdapter.kgSearchRaw\|Search\|1` | router-on-purpose | `a.docEngine` | 454 | D30 | same |
| `agentic_rag/kg_service.go\|KgAdapter.loadPassages\|Search\|1` | router-on-purpose | `a.docEngine` | 536 | D30 | same |
| `agentic_rag/locate_search.go\|runLocateSearch\|Search\|1` | not-engine | `svc` | 158 | NEW | receiver svc = runtime.GetRetrievalService() (locate_search.go:117), not a DocEngine |
| `agentic_rag/tool_graph_explore.go\|GraphExploreTool.invokableRun\|engine.Get\|1` | router-on-purpose | `(returns the handle)` | 155 | NEW | fallback engine for the feature gate only (:155-157); package agentic_rag has no view |
| `agentic_rag/tool_navigate_structure.go\|engineStructureReader.ReadStructure\|engine.Get\|1` | router-on-purpose | `(returns the handle)` | 200 | E13 | design 1.1 E13 and 2.0 (:200); X9 adds a named guard at the entry |
| `agentic_rag/tool_navigate_structure.go\|engineStructureReader.ReadStructure\|Search\|1` | router-on-purpose | `de` | 212 | D29 | design 1.1 E13 and 2.0: reads through engine.Get() (:200), stays on the router; X9 adds a named refusal at the entry |
| `agentic_rag/tool_navigate_structure.go\|readStructureDocCore\|engine.Get\|1` | router-on-purpose | `(returns the handle)` | 751 | E13 | design 1.1 E13 and 2.0 (:751); X9 guard at :731-732 |
| `agentic_rag/tool_navigate_structure.go\|structureNodeLoader\|Search\|1` | router-on-purpose | `de` | 769 | D29 | design 1.1 E13 (:751 passes engine.Get()); de parameter |
| `ingestion/forkrun/purge.go\|EnginePurger.purgeDocumentAt\|ChunkStoreExists\|1` | source | `p.Engine` | 149 | C14 | R8: fork source purge on the router; X7 relies on the purge staying the source delete |
| `ingestion/forkrun/purge.go\|EnginePurger.purgeDocumentAt\|DeleteChunks\|1` | source | `p.Engine` | 191 | C16 | R8: `{doc_id}` delete on the router; X7 relies on it staying the source delete (site table calls C16 both-style; R8 rules source) |
| `ingestion/forkrun/purge.go\|EnginePurger.imageRefs\|Search\|1` | source | `p.Engine` | 323 | C15 | R8: image-ref read of the source rows by `{doc_id}`; stays on the router |
| `ingestion/forkrun/purge.go\|Purgers\|engine.Get\|1` | source | `(returns the handle)` | 483 | E12 | R8: handle goes to `EnginePurger{Engine: docEngine}`, the fork source purge; the enclosing function is the package-level `var Purgers = func()` (the only such site in scope) |
| `ingestion/knowledge_compile/reader.go\|pageThrough\|Search\|1` | compile | `eng` | 165 | A1,A3,A5,A6 | design 1.1 injection table E2: reader on the view; one syntactic site serves A1,A3,A5,A6 (all compiled rows) |
| `ingestion/knowledge_compile/reader.go\|engineReader.loadDocProductTypes\|engine.VisitChunkGroups\|1` | compile | `r.eng` | 245 | A2 | E2 wholesale; helper call (adds kb_id filter) |
| `ingestion/knowledge_compile/reader.go\|engineReader.LoadMergedProduct\|Search\|1` | compile | `eng` | 400 | A4 | E2 wholesale |
| `ingestion/knowledge_compile/reader.go\|engineReader.SearchSimilar\|Search\|1` | compile | `eng` | 701 | A7 | E2 wholesale |
| `ingestion/knowledge_compile/wiki_contribution.go\|engineWikiContributionStore.Get\|Search\|1` | compile | `s.engine` | 107 | A8 | E2 wholesale (contribution store) |
| `ingestion/knowledge_compile/wiki_contribution.go\|engineWikiContributionStore.GetMany\|Search\|1` | compile | `s.engine` | 150 | A9 | E2 wholesale |
| `ingestion/knowledge_compile/wiki_contribution.go\|engineWikiContributionStore.Put\|InsertChunks\|1` | compile | `s.engine` | 185 | A10 | E2 wholesale |
| `ingestion/knowledge_compile/wiki_contribution.go\|engineWikiContributionStore.PutMany\|InsertChunks\|1` | compile | `s.engine` | 203 | A11 | E2 wholesale (site table: no production caller) |
| `ingestion/knowledge_compile/wiki_contribution.go\|engineWikiContributionStore.Delete\|DeleteChunks\|1` | compile | `s.engine` | 245 | A12 | E2 wholesale |
| `ingestion/knowledge_compile/wiki_contribution.go\|engineWikiContributionStore.ClearDataset\|DeleteChunks\|1` | compile | `s.engine` | 253 | A13 | E2 wholesale |
| `ingestion/knowledge_compile/wiki_map_store.go\|wikiMapVersionStore.GetWikiMapActiveState\|Search\|1` | compile | `s.engine` | 52 | A14 | MAP store: built from E2 engine (consumer) and E5 compile handle (wiring :705,:871); design 1.1 E5 row |
| `ingestion/knowledge_compile/wiki_map_store.go\|wikiMapVersionStore.PutWikiMapActiveState\|InsertChunks\|1` | compile | `s.engine` | 94 | A15 | same |
| `ingestion/knowledge_compile/wiki_map_store.go\|wikiMapVersionStore.ensureInfinityChunkStore\|ChunkStoreExists\|1` | compile | `s.engine` | 123 | A16 | same; X1 page: explicit create before first write |
| `ingestion/knowledge_compile/wiki_map_store.go\|wikiMapVersionStore.ensureInfinityChunkStore\|CreateChunkStore\|1` | compile | `s.engine` | 152 | A17 | same |
| `ingestion/knowledge_compile/wiki_map_store.go\|wikiMapVersionStore.GetWikiMapVersions\|Search\|1` | compile | `s.engine` | 187 | A18 | same |
| `ingestion/knowledge_compile/wiki_map_store.go\|wikiMapVersionStore.PutWikiMapVersions\|InsertChunks\|1` | compile | `s.engine` | 259 | A19 | same |
| `ingestion/knowledge_compile/writer.go\|engineWriter.DeleteMergedWikiPages\|DeleteChunks\|1` | compile | `eng` | 184 | A20 | E2 wholesale (writer) |
| `ingestion/knowledge_compile/writer.go\|engineWriter.removeMergedWikiLinksToPages\|Search\|1` | compile | `w.eng` | 224 | A21 | E2 wholesale |
| `ingestion/knowledge_compile/writer.go\|engineWriter.removeMergedWikiLinksToPages\|UpdateChunks\|1` | compile | `w.eng` | 272 | A22 | E2 wholesale |
| `ingestion/knowledge_compile/writer.go\|engineWriter.WriteMerged\|InsertChunks\|1` | compile | `eng` | 498 | A23 | E2 wholesale |
| `ingestion/knowledge_compile/writer.go\|engineWriter.loadWikiPageContent\|Search\|1` | compile | `eng` | 558 | A24 | E2 wholesale |
| `ingestion/knowledge_compile/writer.go\|engineWriter.loadWikiPageContent\|GetChunk\|1` | compile | `eng` | 590 | A25 | E2 wholesale |
| `ingestion/knowledge_compile/writer.go\|engineWriter.WriteMergedStructure\|InsertChunks\|1` | compile | `eng` | 843 | A26 | E2 wholesale |
| `ingestion/knowledge_compile/writer.go\|engineWriter.WriteMergedStructure\|DeleteChunks\|1` | compile | `eng` | 851 | A28 | E2 wholesale |
| `ingestion/knowledge_compile/writer.go\|mergeExistingStructureBuckets\|Search\|1` | compile | `eng` | 877 | A27 | E2 wholesale; eng parameter from WriteMergedStructure |
| `ingestion/knowledge_compile/writer.go\|engineWriter.DeleteStructureForDocs\|Search\|1` | compile | `eng` | 1054 | A29 | E2 wholesale |
| `ingestion/knowledge_compile/writer.go\|engineWriter.DeleteStructureForDocs\|DeleteChunks\|1` | compile | `eng` | 1101 | A30 | E2 wholesale |
| `ingestion/knowledge_compile/writer.go\|engineWriter.DeleteStructureForDocs\|Search\|2` | compile | `eng` | 1122 | A31 | E2 wholesale |
| `ingestion/knowledge_compile/writer.go\|engineWriter.DeleteStructureForDocs\|DeleteChunks\|2` | compile | `eng` | 1148 | A32 | E2 wholesale |
| `ingestion/knowledge_compile/writer.go\|structureMarkers\|engine.WalkRows\|1` | compile | `eng` | 1176 | A33 | E2 wholesale; helper call (WalkRows falls back to Search paging on the router) |
| `ingestion/knowledge_compile/writer.go\|engineWriter.stripSources\|Search\|1` | compile | `eng` | 1413 | A34 | E2 wholesale |
| `ingestion/knowledge_compile/writer.go\|engineWriter.stripSources\|UpdateChunks\|1` | compile | `eng` | 1460 | A35 | E2 wholesale |
| `ingestion/knowledge_compile/writer.go\|engineWriter.stripSources\|DeleteChunks\|1` | compile | `eng` | 1491 | A36 | E2 wholesale |
| `ingestion/knowledge_compile/writer.go\|engineWriter.artifactRowAfterUpdate\|GetChunk\|1` | compile | `w.eng` | 1513 | A37 | E2 wholesale |
| `ingestion/knowledge_compile/writer.go\|engineWriter.datasetArtifactRows\|engine.WalkRows\|1` | compile | `w.eng` | 1829 | A40 | E2 wholesale; helper call |
| `ingestion/knowledge_compile/writer.go\|engineWriter.loadActiveDocumentWikiPages\|Search\|1` | compile | `eng` | 1903 | A38 | E2 wholesale |
| `ingestion/knowledge_compile/writer.go\|engineWriter.DeleteMergedForVariant\|DeleteChunks\|1` | compile | `eng` | 1990 | A42 | E2 wholesale |
| `ingestion/knowledge_compile/writer.go\|engineWriter.DeleteMergedForVariant\|DeleteChunks\|2` | compile | `eng` | 2001 | A43 | E2 wholesale |
| `ingestion/knowledge_compile/writer.go\|engineWriter.DeleteMergedForVariant\|DeleteChunks\|3` | compile | `eng` | 2020 | A44 | E2 wholesale |
| `ingestion/knowledge_compile/writer.go\|engineWriter.DeleteMergedForVariant\|DeleteChunks\|4` | compile | `eng` | 2046 | A45 | E2 wholesale |
| `ingestion/knowledge_compile/writer.go\|engineWriter.DeleteMergedForVariant\|DeleteChunks\|5` | compile | `eng` | 2058 | A46 | E2 wholesale |
| `ingestion/knowledge_compile/writer.go\|engineWriter.dropWikiGraph\|DeleteChunks\|1` | compile | `eng` | 2085 | A39 | E2 wholesale |
| `ingestion/knowledge_compile/writer.go\|engineWriter.loadMergedWikiPages\|Search\|1` | compile | `eng` | 2110 | A47 | E2 wholesale (site table: no production caller) |
| `ingestion/knowledge_compile/writer.go\|engineWriter.insertWikiGraphChunks\|InsertChunks\|1` | compile | `eng` | 2362 | A41 | E2 wholesale |
| `ingestion/service/fork_document.go\|newForkRunner\|engine.Get\|1` | source | `(returns the handle)` | 104 | NEW | handle goes to forkrun.EnginePurger (fork-source purge, fork_document.go:140); design X7: Purge stays the source delete. Design does not say where X5's compile gets the view (challenge) |
| `ingestion/task/knowledge_compiler_wiring.go\|loadActiveSourceChunks\|Search\|1` | source | `docEngine` | 368 | B1 | design 1.1 E5 row: B1 reads SourceEngine (router); a swap would return no sources and trigger full replace; pin P1.4 |
| `ingestion/task/knowledge_compiler_wiring.go\|replaceLockedDirtyWikiProducts\|Search\|1` | compile | `docEngine` | 473 | B2 | design 1.1 E5 row: compile handle B2-B10 |
| `ingestion/task/knowledge_compiler_wiring.go\|replaceLockedDirtyWikiProducts\|InsertChunks\|1` | compile | `docEngine` | 534 | B3 | E5 compile handle |
| `ingestion/task/knowledge_compiler_wiring.go\|replaceLockedDirtyWikiProducts\|DeleteChunks\|1` | compile | `docEngine` | 614 | B4 | E5 compile handle |
| `ingestion/task/knowledge_compiler_wiring.go\|clearWikiActiveStates\|DeleteChunks\|1` | compile | `docEngine` | 639 | B5 | E5 compile handle; docEngine parameter from kcWiringDeps.Engine; X5 DiscardForkCompile reuses this filter (planned row) |
| `ingestion/task/knowledge_compiler_wiring.go\|kcWikiPageStore.FindSimilarPages\|Search\|1` | compile | `s.docEngine` | 1206 | B7 | E5 compile handle (page store, E6) |
| `ingestion/task/knowledge_compiler_wiring.go\|kcWikiPageStore.GetPageBySlug\|Search\|1` | compile | `s.docEngine` | 1252 | B8 | E5 compile handle (page store) |
| `ingestion/task/knowledge_compiler_wiring.go\|kcWikiPageStore.FindPagesBySourceChunks\|Search\|1` | compile | `s.docEngine` | 1276 | B9 | E5 compile handle (page store) |
| `ingestion/task/pipeline_executor.go\|insertChunksForIngestion\|InsertChunks\|1` | unreachable-on-fork | `eng` | 167 | NEW | design 1.1 injection table: pipeline_executor.go:158,:177,:290 n/a, fork documents never run the executor (delta F6); upstream-kind: router = store |
| `ingestion/task/pipeline_executor.go\|insertFinalChunksForIngestion\|InsertChunks\|1` | unreachable-on-fork | `eng` | 179 | NEW | same (:177) |
| `ingestion/task/pipeline_executor.go\|NewPipelineExecutor\|DeleteChunks\|1` | unreachable-on-fork | `deps.Engine` | 292 | NEW | same (:290 closure); handle deps.Engine = ingestor engine.Get() (E1) |
| `ingestion/task/pipeline_executor.go\|PipelineExecutor.loadDocumentCompiledState\|Search\|1` | unreachable-on-fork | `docEngine` | 896 | NEW | handle s.deps.Engine (:888, :945, READ) = the executor handle of :167/:292; the executor never runs for a fork document (design 1.1 injection table). X5 moves the bodies into free functions, planned rows (section 3) |
| `ingestion/task/pipeline_executor.go\|PipelineExecutor.reconcileDocumentCompiledProducts\|DeleteChunks\|1` | unreachable-on-fork | `docEngine` | 967 | NEW | handle s.deps.Engine (:888, :945, READ) = the executor handle of :167/:292; the executor never runs for a fork document (design 1.1 injection table). X5 moves the bodies into free functions, planned rows (section 3) |
| `server/bootstrap/agent.go\|NewAgentServices\|engine.Get\|1` | router-on-purpose | `(returns the handle)` | 74 | E14 | memory service handle (`service.NewMemoryService`): memory messages, not dataset rows; no view (design 1.1: memory indexes stay on the bounded engine, `fork_qdrant_router.go:100-105`) |
| `server/bootstrap/agent.go\|NewAgentServices\|engine.Get\|2` | both | `(returns the handle)` | 80 | E5 | design 1.1 E5 row: `InitKnowledgeCompilerDeps(db, source, compile)`; this one call yields the router (source handle, B1) and is the base of the compile view; planned `view-injection` row in section 3 |
| `server/bootstrap/agent.go\|NewAgentServices\|engine.Get\|3` | router-on-purpose | `(returns the handle)` | 94 | E9 | design 1.1 E9: wikisearch has no view; bounded refusal stays |
| `service/datasetartifact/service.go\|DatasetArtifactService.searchCompiledWithMatch\|Search\|1` | compile | `docEngine` | 98 | D1,D3,D5,D6,D8,D9,D14,D18 | design 1.1 E11: compiledSearchEngine on the view; one site serves every searchCompiled read |
| `service/datasetartifact/service.go\|DatasetArtifactService.compiledSearchEngine\|engine.Get\|1` | compile | `(returns the handle)` | 125 | E11 | design 1.1 E11: helper at :117-125 becomes engine.CompileStore(engine.Get()) |
| `service/datasetartifact/service.go\|DatasetArtifactService.walkCompiled\|engine.WalkRows\|1` | compile | `s.compiledSearchEngine()` | 144 | D10 | E11 (compiledSearchEngine) |
| `service/datasetartifact/service.go\|DatasetArtifactService.GetWikiPage\|engine.Get\|1` | compile | `(returns the handle)` | 461 | E11 | design 1.1 E11 (:461) |
| `service/datasetartifact/service.go\|loadWikiPageBody\|GetChunk\|1` | compile | `docEngine` | 493 | D7 | E11: caller passes engine.Get() at :461 (becomes the helper) |
| `service/datasetartifact/service.go\|DatasetArtifactService.UpdateWikiPage\|UpdateChunks\|1` | compile | `docEngine` | 557 | D8 | E11 (compiled wiki rows) |
| `service/datasetartifact/service.go\|DatasetArtifactService.DeleteWikiPages\|engine.Get\|1` | compile | `(returns the handle)` | 772 | E11 | design 1.1 E11 (:772) |
| `service/datasetartifact/service.go\|DatasetArtifactService.DeleteWikiPages\|DeleteChunks\|1` | compile | `docEngine` | 784 | D11 | E11: engine.Get() :772 |
| `service/datasetartifact/service.go\|DatasetArtifactService.RestoreWikiPage\|UpdateChunks\|1` | compile | `docEngine` | 946 | D12 | E11 |
| `service/datasetartifact/service.go\|DatasetArtifactService.RestoreWikiPage\|InsertChunks\|1` | compile | `docEngine` | 963 | D12 | E11 |
| `service/datasetartifact/service.go\|DatasetArtifactService.ListWikiTopics\|engine.VisitChunkGroups\|1` | compile | `s.compiledSearchEngine()` | 1005 | D13 | E11 (compiledSearchEngine) |
| `service/datasetartifact/service.go\|DatasetArtifactService.visitReadableSourceGroups\|engine.VisitChunkGroups\|1` | compile | `s.compiledSearchEngine()` | 1139 | D2,D4,D13 | E11 (compiledSearchEngine); name says source but the groups read are compiled rows, access check is a callback over ids (design X9 E11 confirmation) |
| `service/datasetartifact/service.go\|DatasetArtifactService.GetWikiAlteration\|engine.VisitChunkGroups\|1` | compile | `s.compiledSearchEngine()` | 1451 | D15 | E11 (compiledSearchEngine) |
| `service/datasetartifact/service.go\|DatasetArtifactService.DeleteDocumentGraph\|engine.Get\|1` | compile | `(returns the handle)` | 1676 | E11 | design 1.1 E11 (:1676) |
| `service/datasetartifact/service.go\|DatasetArtifactService.DeleteDocumentGraph\|DeleteChunks\|1` | compile | `docEngine` | 1698 | D16 | E11: engine.Get() :1676 |
| `service/datasetartifact/service.go\|DatasetArtifactService.SkillSourceDocGroups\|engine.VisitChunkGroups\|1` | compile | `s.compiledSearchEngine()` | 1807 | D19 | E11 (compiledSearchEngine) |
| `service/datasetartifact/service.go\|DatasetArtifactService.DeleteSkills\|engine.Get\|1` | compile | `(returns the handle)` | 1837 | E11 | design 1.1 E11 (:1837) |
| `service/datasetartifact/service.go\|DatasetArtifactService.DeleteSkills\|DeleteChunks\|1` | compile | `docEngine` | 1859 | D20 | E11: engine.Get() :1837 |
| `service/datasetartifact/structure_graph.go\|graphRowSearch\|engine.Get\|1` | compile | `(returns the handle)` | 69 | E11 | design 1.1 E11 (:69) |
| `service/datasetartifact/structure_graph.go\|graphRowSearch\|Search\|1` | compile | `docEngine` | 81 | D21,D22 | E11: engine.Get() :69. Also serves the source read of structureSourceOrder (:606); X9 branches in the caller, not at this site |
| `service/datasetartifact/structure_graph.go\|visitGraphTemplateGroups\|engine.Get\|1` | compile | `(returns the handle)` | 108 | D23 | design 1.1 E11 (:108); same line as the VisitChunkGroups call |
| `service/datasetartifact/structure_graph.go\|visitGraphTemplateGroups\|engine.VisitChunkGroups\|1` | compile | `engine.Get()` | 108 | D23 | E11 (:108) |
| `service/dataset/crud.go\|DatasetService.deleteDataset\|DropChunkStore\|1` | compile | `d.docEngine` | 684 | C20 | design X8: guard forkProfile==nil leaves upstreamStore; the drop runs through engine.CompileStore(d.docEngine) for every dataset |
| `service/dataset/crud.go\|DatasetService.dropUpstreamStoreAfterDelete\|DropChunkStore\|1` | compile | `d.docEngine` | 881 | C21 | design X8 (:839-841 guard removed, call on the view) |
| `service/dataset/crud.go\|DatasetService.deleteDatasetEngineData\|DeleteChunks\|1` | both | `d.docEngine` | 1262 | C19 | site table marks C19 both and design 1.1 names it; design X8 covers the compile half by dropping the collection (:684), not by a second DeleteChunks here |
| `service/dataset/embedding.go\|DatasetService.CheckEmbedding\|GetChunk\|1` | unreachable-on-fork | `d.docEngine` | 111 | NEW | not reachable on a fork dataset: handler/dataset.go:1066-1069 sends a fork dataset to checkForkEmbedding before CheckEmbedding (READ); a non-fork source sampler, handle unchanged |
| `service/dataset/embedding.go\|DatasetService.storedVectorDimension\|Search\|1` | unreachable-on-fork | `d.docEngine` | 345 | NEW | not reachable on a fork dataset: only caller validateEmbeddingSwitch (embedding.go:309) <- DatasetService.UpdateDataset (update.go:154-163) <- handler UpdateDataset (handler/dataset.go:616), whose fork branch at handler/dataset.go:539-543 sends a fork dataset to UpdateForkDataset (Terra r1 F1, lead-read); a non-fork source sampler, handle unchanged |
| `service/dataset/embedding.go\|DatasetService.storedVectorDimension\|GetChunk\|1` | unreachable-on-fork | `d.docEngine` | 368 | NEW | not reachable on a fork dataset: only caller validateEmbeddingSwitch (embedding.go:309) <- DatasetService.UpdateDataset (update.go:154-163) <- handler UpdateDataset (handler/dataset.go:616), whose fork branch at handler/dataset.go:539-543 sends a fork dataset to UpdateForkDataset (Terra r1 F1, lead-read); a non-fork source sampler, handle unchanged |
| `service/dataset/embedding.go\|DatasetService.sampleRandomChunksWithVectors\|Search\|1` | unreachable-on-fork | `d.docEngine` | 386 | NEW | not reachable on a fork dataset: handler/dataset.go:1066-1069 sends a fork dataset to checkForkEmbedding before CheckEmbedding (READ); a non-fork source sampler, handle unchanged |
| `service/dataset/embedding.go\|DatasetService.sampleRandomChunksWithVectors\|Search\|2` | unreachable-on-fork | `d.docEngine` | 431 | NEW | not reachable on a fork dataset: handler/dataset.go:1066-1069 sends a fork dataset to checkForkEmbedding before CheckEmbedding (READ); a non-fork source sampler, handle unchanged |
| `service/dataset/embedding.go\|DatasetService.sampleRandomChunksWithVectors\|GetChunk\|1` | unreachable-on-fork | `d.docEngine` | 454 | NEW | not reachable on a fork dataset: handler/dataset.go:1066-1069 sends a fork dataset to checkForkEmbedding before CheckEmbedding (READ); a non-fork source sampler, handle unchanged |
| `service/dataset/fork_embedding_check.go\|DatasetService.forkEmbeddingSample\|GetChunk\|1` | source | `store` | 314 | NEW | R4 (lead): receiver `store` is `forkEmbeddingStore` (fork_embedding_check.go:77), which needs `ScrollAvailableIDs`; the view does not implement it (P1.5), so it can only be the bounded fork store itself; reads fork source points. Unaffected by CompileStore |
| `service/dataset/service.go\|NewDatasetService\|engine.Get\|1` | both | `(returns the handle)` | 67 | E12 | design X8: view derived from d.docEngine (CompileStore(d.docEngine)); docEngine stays the router |
| `service/dataset/update.go\|DatasetService.writeDatasetPagerankChunks\|UpdateChunks\|1` | source | `d.docEngine` | 713 | NEW | {kb_id} pagerank_fea write; the bounded engine serves exactly this shape (site table 0, S-Upd); design silent: compiled rows are not given the dataset pagerank (challenge) |
| `service/dataset/update.go\|DatasetService.writeDatasetPagerankChunks\|UpdateChunks\|2` | source | `d.docEngine` | 715 | NEW | {exists: pagerank_fea} remove; same |
| `service/document/document_artifact.go\|DocumentService.imageDocumentID\|Search\|1` | source | `s.docEngine` | 166 | C30 | image routes look up a source chunk by img_id; design X7 table does not list it; handle unchanged |
| `service/document/document_crud.go\|DocumentService.sweepDocumentChunks\|DeleteChunks\|1` | both | `s.docEngine` | 675 | C10 | design X7 table: both sweeps of deleteDocEngineData are both |
| `service/document/document_crud.go\|DocumentService.sweepDocumentChunks\|DeleteChunks\|2` | both | `s.docEngine` | 680 | C11 | same (retry) |
| `service/document/document_dataset_update.go\|DocumentService.applyDocumentRename\|ChunkStoreExists\|1` | unreachable-on-fork | `s.docEngine` | 1175 | C29 | not executed on qdrant: only for ES/OpenSearch (document_dataset_update.go:1173-1175, READ); design X7 rename: unchanged |
| `service/document/document_dataset_update.go\|DocumentService.applyDocumentRename\|UpdateChunks\|1` | source | `s.docEngine` | 1183 | C28 | design X7 "Rename (D6)": no compile-store rename added; refusal pinned by P7.9 |
| `service/document/document.go\|NewDocumentService\|engine.Get\|1` | both | `(returns the handle)` | 66 | E12 | design X7 mechanism: compileEngine = engine.CompileStore(s.docEngine) set where docEngine is set; docEngine stays the router (class of the handle: two-store) |
| `service/document/document_parse.go\|DocumentService.clearParseResults\|ChunkStoreExists\|1` | source | `s.docEngine` | 510 | C1 | design X7 table: the gate gates the source passes only; compiled passes run on the view |
| `service/document/document_parse.go\|DocumentService.deleteDocumentChunkImages\|Search\|1` | source | `s.docEngine` | 1057 | C6 | design X7 table: images stay on the router |
| `service/document/knowledge_compile_status.go\|DocumentService.documentKnowledgeCompileTypes\|engine.VisitChunkGroups\|1` | compile | `s.docEngine` | 74 | C2,C9 | design X7 table: variant read on the view (site table C9 says both: design wins) |
| `service/document/wiki_refresh.go\|DocumentService.updateDocumentChunkAvailability\|UpdateChunks\|1` | both | `s.docEngine` | 52 | C13 | design X7 table: toggle keeps one id list per store |
| `service/document/wiki_refresh.go\|DocumentService.loadAvailabilityToggleChunkIDs\|Search\|1` | both | `s.docEngine` | 75 | C12 | same |
| `service/document/wiki_refresh.go\|DocumentService.loadDocumentRowIDs\|Search\|1` | both | `s.docEngine` | 167 | C3,C7,C8 | one helper site serves compiled passes (C3,C8: view) and the source pass (C7: router); handle becomes a parameter in X7 (challenge) |
| `service/document/wiki_refresh.go\|DocumentService.deleteDocumentRows\|DeleteChunks\|1` | both | `s.docEngine` | 220 | C4,C7,C8 | same shared helper (delete half) |
| `service/document/wiki_refresh.go\|DocumentService.deleteDocumentGeneratedChunks\|DeleteChunks\|1` | both | `s.docEngine` | 259 | C5 | design X7 table: both |
| `service/nlp/datasetnav.go\|NavService.docEngine\|engine.Get\|1` | compile | `(returns the handle)` | 164 | E8 | design 2.0: injection site is :164; fallback becomes engine.CompileStore(engine.Get()) |
| `service/nlp/datasetnav.go\|NavService.navSearch\|Search\|1` | compile | `de` | 210 | A49,A52,A53,A55,A58,D17 | E8: view; every nav read goes through this one site; retrieval-side readers get a named refusal in the callers (X9), not here |
| `service/nlp/datasetnav.go\|NavService.UpsertDoc\|UpdateChunks\|1` | compile | `de` | 1002 | A50 | E8 |
| `service/nlp/datasetnav.go\|NavService.UpsertDoc\|InsertChunks\|1` | compile | `de` | 1076 | A51 | E8 |
| `service/nlp/datasetnav.go\|NavService.UpsertDoc\|InsertChunks\|2` | compile | `de` | 1130 | A51 | E8 |
| `service/nlp/datasetnav.go\|NavService.UpsertDoc\|InsertChunks\|3` | compile | `de` | 1155 | A51 | E8 |
| `service/nlp/datasetnav.go\|NavService.cleanupEmptyCluster\|DeleteChunks\|1` | compile | `de` | 1256 | A54 | E8 |
| `service/nlp/datasetnav.go\|NavService.maybeSplitCluster\|UpdateChunks\|1` | compile | `de` | 1447 | A57 | E8 |
| `service/nlp/datasetnav.go\|NavService.maybeSplitCluster\|DeleteChunks\|1` | compile | `de` | 1472 | A54 | E8 |
| `service/nlp/datasetnav.go\|NavService.maybeSplitCluster\|InsertChunks\|1` | compile | `de` | 1528 | A59 | E8 |
| `service/nlp/datasetnav.go\|NavService.mergeClusterDescription\|UpdateChunks\|1` | compile | `de` | 1645 | A57 | E8 |
| `service/nlp/datasetnav.go\|NavService.appendDocToCluster\|UpdateChunks\|1` | compile | `de` | 1791 | A57 | E8 |
| `service/nlp/datasetnav.go\|NavService.deleteNavDoc\|DeleteChunks\|1` | compile | `de` | 1838 | A54 | E8 |
| `service/nlp/datasetnav.go\|NavService.findClusterContainingDoc\|Search\|1` | compile | `de` | 1890 | A56 | E8 |
| `service/nlp/datasetnav.go\|NavService.removeDocFromCluster\|UpdateChunks\|1` | compile | `de` | 1944 | A57 | E8 |
| `service/user_delete.go\|UserDeletionService.backends\|engine.Get\|1` | both | `(returns the handle)` | 192 | E12 | fallback engine for the user delete; X8 derives the view from it, source passes stay on it |
| `service/user_delete.go\|userDeletionData.preStageExternal\|DropChunkStore\|1` | both | `docEngine` | 246 | C22 | design X8: per-dataset drop on the router (fork rows by {kb_id}) and on the view (compile collection) |
| `service/user_delete.go\|userDeletionData.deleteExternalData\|ChunkStoreExists\|1` | unreachable-on-fork | `docEngine` | 556 | C26 | non-qdrant branch only (:553-555 continue on qdrant); CompileStore of a non-router engine is the engine; design X8 does not name it |
| `service/user_delete.go\|userDeletionData.deleteExternalData\|DeleteChunks\|1` | unreachable-on-fork | `docEngine` | 563 | C26 | same |
| `service/user_delete.go\|userDeletionData.deleteExternalData\|ChunkStoreExists\|2` | both | `docEngine` | 580 | C24 | design X8: documents of surviving datasets, {doc_id} delete also on the view (INFERRED that the gate is both: the X8 page names only the delete, :580-590) |
| `service/user_delete.go\|userDeletionData.deleteExternalData\|DeleteChunks\|2` | both | `docEngine` | 587 | C25 | design 1.1 names C25 both; X8 change site :580-590 |
| `service/user_delete.go\|userDeletionData.dropDatasetStoresAfterDelete\|DropChunkStore\|1` | router-on-purpose | `docEngine` | 671 | C23 | design X8: already drops the compile collection through the router after the commit (profile rows gone, user_delete.go:657-665) |
| `service/user_delete.go\|dropUserChunkStore\|DropChunkStore\|1` | unreachable-on-fork | `docEngine` | 702 | C27 | per-dataset ids reached only on non-qdrant (:537 guard) or memory index ids; not dataset rows on qdrant |
| `service/user_delete.go\|dropUserChunkStore\|DropChunkStore\|2` | unreachable-on-fork | `docEngine` | 708 | C27 | same (whole-index drop for other engines) |
| `service/wikisearch/engine_service.go\|engineWikiService.AvailableFor\|Search\|1` | router-on-purpose | `s.engine` | 55 | D35 | design 1.1 E9: wikisearch has no view; bounded refusal stays |
| `service/wikisearch/engine_service.go\|engineWikiService.QueryPages\|Search\|1` | router-on-purpose | `s.engine` | 110 | D35 | design 1.1 E9 |
| `service/wikisearch/engine_service.go\|engineWikiService.BackfillChunks\|GetChunk\|1` | router-on-purpose | `s.engine` | 167 | NEW | design 1.1 E9 (whole package); reads original chunks by id |

## Excluded occurrences (matched the text sweep, not call expressions, so not pin rows)

- Comments: `agentic_rag/tool_graph_explore.go:64`, `agentic_rag/tool_navigate_structure.go:195`, `service/datasetartifact/service.go:57`, `:135`, `service/wikisearch/engine_service.go:41`, `ingestion/task/chunk_index_writer.go:34`, plus verb names in comments/strings at `knowledge_compile/writer.go:384,466,486,1648,2123,2137`, `ingestion/task/indexdoc/process.go:66`, `ingestion/task/pipeline_executor.go:895,909` (strings), `service/dataset/embedding.go:404`, `service/dataset/fork_embedding_check.go:330`, `service/document/document_dataset_update.go:1040`, `service/nlp/datasetnav.go:1115`, `service/wikisearch/*.go` comments, `agentic_rag` prompt strings.
- Declarations, not calls: `service/nlp/datasetnav.go:103` (struct field `engine engine.DocEngine`), `service/nlp/datasetnav.go:687` (`NavService.Search` definition), `service/dataset/fork_embedding_check.go:80` (interface method `GetChunk`).
- `&entity.Search{}` composite literals: `service/user_delete.go:1305`, `:1337`.
- Non-verb `engine.*` helper calls (take a `DocEngine`, call no chunk verb): see "Helpers found".
- r2 additions: none (the three added files have no comment, declaration or literal match of the sweeps).

## 1. Helpers found

`internal/engine/*.go`, every package-level func whose signature (including multi-line ones) takes a `DocEngine`:

| Helper | File:line | Calls a chunk verb? | Call sites in scope |
|---|---|---|---|
| `engine.WalkRows` | `internal/engine/walk.go:51` (unexported `walkByOffset` `:70` does `docEngine.Search` at `:83`; reached only through `WalkRows`) | yes: `Search` (offset paging; ES/Infinity have a walker fast path per site table §0, not read here) | `knowledge_compile/writer.go:1176`, `:1829`; `service/datasetartifact/service.go:144` (3 rows) |
| `engine.VisitChunkGroups` | `internal/engine/group.go:23` (`docEngine.Search` at `:56`; adds `kb_id: [DatasetID]`) | yes: `Search` | `knowledge_compile/reader.go:245`; `service/datasetartifact/service.go:1005`, `:1139`, `:1451`, `:1807`; `service/datasetartifact/structure_graph.go:108`; `service/document/knowledge_compile_status.go:74` (7 rows) |
| `engine.RefuseDatasetFeature` | `internal/engine/fork_qdrant_router.go:469` | no (type-asserts `datasetFeatureGate`) | `agentic_rag/tool_graph_explore.go:157` (router), `service/datasetartifact/service.go:1285` (view after X1: refuses every dataset), `service/nlp/datasetnav.go:293` (view after X1), `service/wikisearch/engine_service.go:76` (router): not rows |
| `engine.Type` | `internal/engine/engine.go:107` | no | `knowledge_compile/wiki_map_store.go:119`, `service/document/document_dataset_update.go:1173`: not rows |
| `registerChunkHistory`, `registerMetadataHistory` | `internal/engine/stub.go:23,27` | no (no-op stubs, unexported) | none |
| `InstallForIntegration`, `NewQdrantEngineForIntegration` | `internal/engine/qdrant_integration.go:49`, `:27` | no (build and install the engine) | none |

`engine.Get()` itself: `internal/engine/global.go:66`. Import alias of `ragflow/internal/engine` in every scope file: none (the package name `engine`). `engine.CompileStore`: not defined and not called at HEAD (X1 adds it); a call is a pinned form (R1), class `view-injection`. Helper call sites in the three r2 files: none (only `engine.Get` at `agent.go:74,:80,:94`, `purge.go:483`).

## 2. Per-unit owner

Owner of the handle change for each `compile` / `source` / `both` row (from the OWNER column of the table build; the design's page named in parentheses).

- **none: stays the source delete (X7 relies on it)** (4 rows): ingestion/forkrun/purge.go:149(source), ingestion/forkrun/purge.go:191(source), ingestion/forkrun/purge.go:323(source), ingestion/forkrun/purge.go:483(source)
- **no unit (R4)** (3 rows): service/dataset/fork_embedding_check.go:314(source), service/dataset/update.go:713(source), service/dataset/update.go:715(source)
- **-** (3 rows): ingestion/service/fork_document.go:104(source), service/document/document_artifact.go:166(source), service/document/document_parse.go:1057(source)
- **- (pin P7.9)** (1 rows): service/document/document_dataset_update.go:1183(source)
- **X1(E11)** (21 rows): service/datasetartifact/service.go:98(compile), service/datasetartifact/service.go:125(compile), service/datasetartifact/service.go:144(compile), service/datasetartifact/service.go:461(compile), service/datasetartifact/service.go:493(compile), service/datasetartifact/service.go:557(compile), service/datasetartifact/service.go:772(compile), service/datasetartifact/service.go:784(compile), service/datasetartifact/service.go:946(compile), service/datasetartifact/service.go:963(compile), service/datasetartifact/service.go:1005(compile), service/datasetartifact/service.go:1139(compile), service/datasetartifact/service.go:1451(compile), service/datasetartifact/service.go:1676(compile), service/datasetartifact/service.go:1698(compile), service/datasetartifact/service.go:1807(compile), service/datasetartifact/service.go:1837(compile), service/datasetartifact/service.go:1859(compile), service/datasetartifact/structure_graph.go:69(compile), service/datasetartifact/structure_graph.go:108(compile), service/datasetartifact/structure_graph.go:108(compile)
- **X1(E11); X9 branch in caller** (1 rows): service/datasetartifact/structure_graph.go:81(compile)
- **X1(E2)** (38 rows): ingestion/knowledge_compile/reader.go:165(compile), ingestion/knowledge_compile/reader.go:245(compile), ingestion/knowledge_compile/reader.go:400(compile), ingestion/knowledge_compile/reader.go:701(compile), ingestion/knowledge_compile/wiki_contribution.go:107(compile), ingestion/knowledge_compile/wiki_contribution.go:150(compile), ingestion/knowledge_compile/wiki_contribution.go:185(compile), ingestion/knowledge_compile/wiki_contribution.go:203(compile), ingestion/knowledge_compile/wiki_contribution.go:245(compile), ingestion/knowledge_compile/wiki_contribution.go:253(compile), ingestion/knowledge_compile/writer.go:184(compile), ingestion/knowledge_compile/writer.go:224(compile), ingestion/knowledge_compile/writer.go:272(compile), ingestion/knowledge_compile/writer.go:498(compile), ingestion/knowledge_compile/writer.go:558(compile), ingestion/knowledge_compile/writer.go:590(compile), ingestion/knowledge_compile/writer.go:843(compile), ingestion/knowledge_compile/writer.go:851(compile), ingestion/knowledge_compile/writer.go:877(compile), ingestion/knowledge_compile/writer.go:1054(compile), ingestion/knowledge_compile/writer.go:1101(compile), ingestion/knowledge_compile/writer.go:1122(compile), ingestion/knowledge_compile/writer.go:1148(compile), ingestion/knowledge_compile/writer.go:1176(compile), ingestion/knowledge_compile/writer.go:1413(compile), ingestion/knowledge_compile/writer.go:1460(compile), ingestion/knowledge_compile/writer.go:1491(compile), ingestion/knowledge_compile/writer.go:1513(compile), ingestion/knowledge_compile/writer.go:1829(compile), ingestion/knowledge_compile/writer.go:1903(compile), ingestion/knowledge_compile/writer.go:1990(compile), ingestion/knowledge_compile/writer.go:2001(compile), ingestion/knowledge_compile/writer.go:2020(compile), ingestion/knowledge_compile/writer.go:2046(compile), ingestion/knowledge_compile/writer.go:2058(compile), ingestion/knowledge_compile/writer.go:2085(compile), ingestion/knowledge_compile/writer.go:2110(compile), ingestion/knowledge_compile/writer.go:2362(compile)
- **X1(E2,E5)** (6 rows): ingestion/knowledge_compile/wiki_map_store.go:52(compile), ingestion/knowledge_compile/wiki_map_store.go:94(compile), ingestion/knowledge_compile/wiki_map_store.go:123(compile), ingestion/knowledge_compile/wiki_map_store.go:152(compile), ingestion/knowledge_compile/wiki_map_store.go:187(compile), ingestion/knowledge_compile/wiki_map_store.go:259(compile)
- **X1(E5)** (8 rows): ingestion/task/knowledge_compiler_wiring.go:473(compile), ingestion/task/knowledge_compiler_wiring.go:534(compile), ingestion/task/knowledge_compiler_wiring.go:614(compile), ingestion/task/knowledge_compiler_wiring.go:639(compile), ingestion/task/knowledge_compiler_wiring.go:1206(compile), ingestion/task/knowledge_compiler_wiring.go:1252(compile), ingestion/task/knowledge_compiler_wiring.go:1276(compile), server/bootstrap/agent.go:80(both)
- **X1(E5) + X4/X6 loader** (1 rows): ingestion/task/knowledge_compiler_wiring.go:368(source)
- **X1(E8)** (14 rows): service/nlp/datasetnav.go:164(compile), service/nlp/datasetnav.go:1002(compile), service/nlp/datasetnav.go:1076(compile), service/nlp/datasetnav.go:1130(compile), service/nlp/datasetnav.go:1155(compile), service/nlp/datasetnav.go:1256(compile), service/nlp/datasetnav.go:1447(compile), service/nlp/datasetnav.go:1472(compile), service/nlp/datasetnav.go:1528(compile), service/nlp/datasetnav.go:1645(compile), service/nlp/datasetnav.go:1791(compile), service/nlp/datasetnav.go:1838(compile), service/nlp/datasetnav.go:1890(compile), service/nlp/datasetnav.go:1944(compile)
- **X1(E8); X9 guard in Search/SummariesByDocIDs** (1 rows): service/nlp/datasetnav.go:210(compile)
- **X7** (10 rows): service/document/document_crud.go:675(both), service/document/document_crud.go:680(both), service/document/document.go:66(both), service/document/document_parse.go:510(source), service/document/knowledge_compile_status.go:74(compile), service/document/wiki_refresh.go:52(both), service/document/wiki_refresh.go:75(both), service/document/wiki_refresh.go:167(both), service/document/wiki_refresh.go:220(both), service/document/wiki_refresh.go:259(both)
- **X8** (7 rows): service/dataset/crud.go:684(compile), service/dataset/crud.go:881(compile), service/dataset/service.go:67(both), service/user_delete.go:192(both), service/user_delete.go:246(both), service/user_delete.go:580(both), service/user_delete.go:587(both)
- **X8 (see challenge)** (1 rows): service/dataset/crud.go:1262(both)

Reading the owner lines:

- X1 owners: E2 = `ingestion_service.go:572` (now in scope: no verb, no `engine.Get`, no row; the injection is a planned `view-injection` row, section 3), E5 = `bootstrap/agent.go:80` (row, class `both`, owner X1(E5)) and `knowledge_compiler_wiring.go:78-81`, E8 = `datasetnav.go:164`, E11 = the datasetartifact helper. For the E2/E5/E8/E11 rows the verb sites themselves are not edited; the handle arrives through the injection.
- **Rows with class `source` or `both` and no owning unit**:
  1. `ingestion/service/fork_document.go:104` `newForkRunner|engine.Get|1` (source): the handle of the fork source purge; no unit changes it, X7 says `Purge` stays the source delete. Open (R6): where X5 builds its view is X5's decision.
  2. `service/dataset/update.go:713,715` (source): owner "no unit (R4)": compiled rows are kept out of fork retrieval (X9), so a dataset pagerank on them has no reader.
  3. `service/dataset/fork_embedding_check.go:314` (source): owner "no unit (R4)": receiver type `forkEmbeddingStore` needs `ScrollAvailableIDs`, which the view does not implement (P1.5), so it is only ever the bounded fork store.
  4. `ingestion/forkrun/purge.go:149,191,323,483` (source, R8): owner "none: stays the source delete (X7 relies on it)".
  5. `service/document/document_artifact.go:166` (source): image routes look up a source chunk by `img_id`; X7 table does not list it; stays on the router.
  6. `service/document/document_parse.go:1057` (source, C6): X7 table says images stay on the router: a router row owned by no unit because nothing changes; X7 should list it as the router half of `clearParseResults`.
  7. `service/document/document_dataset_update.go:1183` (source, C28): only pin P7.9 (refusal), no handle change.
- Rows with owner X7 `source`: `document_parse.go:510` (C1): X7 restructures the gate so it gates only the source passes.
- `both` row without a second call in any unit: `service/dataset/crud.go:1262` (C19), owner "X8 (see challenge)"; R3 confirms `both`, the second-store action is X8's drop of the compile collection.
- `agent.go:80` (E5, `both`): one call yields the source handle (router, B1) and the base of the compile view; owner X1(E5).

## 3. Planned rows (do not exist at HEAD; each unit's brief extends the table in its own commit)

Quoted design lines; classes are the units' stated handles. Keys are proposals; the unit fixes them. INFERRED where the design does not name the verb. The first four rows are the R1 `view-injection` rows (the new pinned form `engine.CompileStore(...)`).

| Planned KEY | Class | Design line |
|---|---|---|
| `ingestion/service/ingestion_service.go\|Ingestor.newKnowledgeCompileConsumer\|engine.CompileStore\|1` | view-injection | E2, design 1.1 injection list: `WithStorage(engine.CompileStore(e.deps.Engine), e.deps.DB)` at `ingestion_service.go:572`; the E2 handle is `e.deps.Engine` (no `engine.Get`), so no HEAD row exists in that file |
| `server/bootstrap/agent.go\|NewAgentServices\|engine.CompileStore\|1` | view-injection | E5, design 1.1: `InitKnowledgeCompilerDeps(db, source, compile)` called from `agent.go:80`; `kcWiringDeps.Engine` is the view, `kcWiringDeps.SourceEngine` the router. INFERRED that the `CompileStore` call is built in `agent.go` (the call at `:80` keeps its `engine.Get()` row, class `both`); if it is built inside `InitKnowledgeCompilerDeps` (`knowledge_compiler_wiring.go:78`) the key is `ingestion/task/knowledge_compiler_wiring.go\|InitKnowledgeCompilerDeps\|engine.CompileStore\|1` |
| `service/nlp/datasetnav.go\|NavService.docEngine\|engine.CompileStore\|1` | view-injection | E8, design 1.1 injection list: "the fallback becomes `engine.CompileStore(engine.Get())`" at `datasetnav.go:164`; the existing row `NavService.docEngine\|engine.Get\|1` stays (class `compile`, the argument of the new call) |
| `service/datasetartifact/service.go\|DatasetArtifactService.compiledSearchEngine\|engine.CompileStore\|1` | view-injection | E11, design 1.1: "one package helper returns `engine.CompileStore(engine.Get())`" (`service.go:117-125`); the seven `engine.Get` rows of datasetartifact (`compiledSearchEngine`, `GetWikiPage`, `DeleteWikiPages`, `DeleteDocumentGraph`, `DeleteSkills`, `graphRowSearch`, `visitGraphTemplateGroups`) collapse to the helper's one `engine.Get` row; the six other KEYS vanish in the X1 commit |
| `ingestion/task/fork_compile.go\|loadForkSourceChunks\|Search\|1` | source | X4: "reads every row of the document with `{doc_id: <id>}` on the router, paged" (Rule step 1); X4 "Change sites": "New function in `fork_compile.go`: `loadForkSourceChunks(ctx, source, tenantID, datasetID, docID)`"; X6 passes `kcWiringDeps.SourceEngine` |
| `ingestion/task/fork_compile.go\|CompileForkDocument\|CreateChunkStore\|1` | compile | X5 step 3: "`CreateChunkStore` on the view with the dataset's embedding size" |
| `ingestion/task/fork_compile.go\|CompileForkDocument\|Search\|1` (or via the moved `loadDocumentCompiledState`, which already has a row) | compile | X5 step 4: "Snapshot the document's compiled ids, variants and task types (`{doc_id}` read on the view)" and "the bodies of `loadDocumentCompiledState` ... become free functions taking the engine" (INFERRED which file holds the verb) |
| `ingestion/task/fork_compile.go\|CompileForkDocument\|InsertChunks\|1` (or the existing insert path) | compile | X5 step 6: "insert on the view; a failed insert compensates as `:499-503` does" (INFERRED: the insert verb may sit in a moved helper) |
| `ingestion/task/pipeline_executor.go\|loadDocumentCompiledState\|Search\|1`, `\|reconcileDocumentCompiledProducts\|DeleteChunks\|1` | compile | X5 "Change sites": the two methods become free functions; the existing rows' KEYS change (function names), the pin entry follows |
| `ingestion/task/fork_compile.go\|DiscardForkCompile\|Search\|1`, `\|DiscardForkCompile\|DeleteChunks\|1` (`{id, kb_id}`), plus the `wiki_map_active` delete (via `clearWikiActiveStates`, existing row B5, or a second `DeleteChunks`) | compile | X5 "Who removes rows": "`DiscardForkCompile(ctx, tenant, dataset, doc)` ... deletes the document's compiled rows on the view (the snapshot read of step 4, then `{id, kb_id}` deletes)" and "deleted with `clearWikiActiveStates`' filter" |
| X5 step 8 `putWikiActiveStates` on the view | compile | X5: "`putWikiActiveStates` on the view": reuses existing rows A15-A17 (`wiki_map_store.go`), no new verb row |
| `ingestion/service/fork_compile` call site in `runForkDocument` (`fork_document.go`) | (not a verb) | X5: "one call between `replayForkMetadata` and `forkPipelineResult`"; the design does not say which handle `CompileForkDocument` gets (challenge 7); if it calls `engine.CompileStore(engine.Get())` there is a new `engine.Get` row, class `compile` |
| `service/datasetartifact/structure_graph.go\|DatasetArtifactService.structureSourceOrder\|GetChunk\|1` | source | X9 Change sites: "for a fork dataset it reads each id with `GetChunk` on the router ... For an upstream-kind dataset the call is unchanged"; the brief's `source` example for E11 has no verb occurrence of its own at HEAD (its read is through `graphRowSearch`, row D21/D22) |
| `service/user_delete.go\|userDeletionData.preStageExternal\|DropChunkStore\|2` | compile | X8: "the per-dataset drop runs on the router (fork rows by `{kb_id}`) and on the view" (INFERRED: a second call expression) |
| `service/user_delete.go\|userDeletionData.deleteExternalData\|ChunkStoreExists\|3`, `\|DeleteChunks\|3` | compile | X8: "the `{doc_id}` delete also runs on the view for a fork dataset" (INFERRED: either a second call or a loop over two handles) |
| X7 helper split of `clearParseResults` into two compile-side helpers and `Reset` calls (`fork_document_update.go:396-421`) | compile | X7: "The compile-side steps of `clearParseResults` become two helpers ... and `Reset` calls the same two"; moved `deleteDocumentCompiledChunks`/`deleteDocumentGeneratedChunks`/`documentKnowledgeCompileTypes` calls: KEYS of existing rows may change; no new verb row except if the helpers hold their own calls (INFERRED) |

The call `engine.CompileStore(...)` is a pinned form from R1 (verb, `engine.Get()`, `WalkRows`/`VisitChunkGroups`, `engine.CompileStore`); its rows get class `view-injection`. The two files added to the scope carry the E2 and E5 injections; the table above has none at HEAD, so P1.2 stays green until X1 adds them with their rows.

## 4. Site-table rows not found at HEAD in scope

A row id appears either under a table row above (its id is in the SITE-TABLE ROW column) or here.

| Site-table id | Reason not a row |
|---|---|
| A48 | `structure_integration.go:16` (`//go:build integration`) has no verb of its own; it calls `WriteMergedStructure` (row A26/A28 in `writer.go`) |
| B6, B10 | reach-only: `putWikiActiveStates` / the deps resolver call the MAP store, whose verbs are rows A14-A19 in `wiki_map_store.go` |
| D31 | `service/dataset/search.go` has no engine verb or `engine.Get` (the `Search` hit at `:177` is a log string); routes to `forkretrieval` |
| C14, C15, C16, E12 (purge.go half) | rows (R8): `ingestion/forkrun/purge.go` joined the scope: C14 `ChunkStoreExists` `:149`, C16 `DeleteChunks` `:191`, C15 `Search` `:323`, E12 `engine.Get` `:483`; class `source` |
| C17, C18 | `purge.go:307` `DetachDocumentOwner` (optional interface, not a pinned verb) and `purge.go:210` `DeleteMetadata` (metadata store, not a chunk-store call): not rows |
| D32, D33, D34, D36, D37 | outside the parsed scope (`service/nlp/retrieval.go`, `service/chat_pipeline.go`, `forkquery/`, `handler/`, `service/agentic_reference.go`, `service/chunk/`, `service/graph/`): not rows |
| E1 | `ingestor/server.go:118-119`: outside scope |
| E2 | `ingestion/service/ingestion_service.go:572`: file now in scope (R1): no verb, no `engine.Get`; the handle is `e.deps.Engine`; the injection is the planned `view-injection` row of section 3, not a row at HEAD |
| E3 | `knowledge_compile/service.go:88-92`: assigns the `WithStorage` engine to reader/writer/store fields; no verb, no `engine.Get`: not a row |
| E4, E6 | `knowledge_compiler_wiring.go:84,87,871-880`: `kcWiringDeps.Engine` field uses, no `engine.Get` or verb call: not rows (the verbs behind them are rows B2-B9) |
| E5 | `server/bootstrap/agent.go:80`: row `NewAgentServices\|engine.Get\|2` (class `both`); its `view-injection` partner is planned (section 3) |
| E8 (injection half), E9 | `server/bootstrap/agent.go:90-93` has no verb or `engine.Get` of its own (`nlp.NewNavService` falls back to `engine.Get()` at `datasetnav.go:164`, row `NavService.docEngine\|engine.Get\|1`); E9 is row `NewAgentServices\|engine.Get\|3` (`agent.go:94`, `router-on-purpose`); the E9 consumer verbs are the three `wikisearch` rows |
| E7 | the direct `kcWiringDeps.Engine` verbs are rows B1-B5 (here `docEngine` parameters of the same functions) |
| E10 | `knowledge_compile/restore_state.go:111-141`: takes `docEngine` as a parameter and builds `engineReader{eng}`/`newWikiContributionStore`; no verb or `engine.Get` in the file: not a row (the site table's UNSURE is settled: parameter, no production caller) |
| E12 (also rows) | covered by rows `NewDocumentService`, `NewDatasetService`, `UserDeletionService.backends`, `newForkRunner`, and (R8) `purge.go` `Purgers\|engine.Get\|1` (`:483`) |
| E13 (also rows) | rows for `agentic_rag`; `connector.go:1375` and other `engine.Get()` outside scope (not in the parsed directories) |
| E14 | `service.NewMemoryService`: handle is row `NewAgentServices\|engine.Get\|1` (`agent.go:74`, `router-on-purpose`); the service body is outside scope |


Coverage check (by script, not by hand): every id of A1-A59, B1-B10, C1-C30, D1-D37, E1-E14 is either in the SITE-TABLE ROW column of at least one row or in the table above (combined cells expanded by hand). Re-run for r2 in the report to the lead. Ids that have a row but no verb text of their own: D2, D4, D13 (the `VisitChunkGroups` rows), D17 (the `navSearch` row), A1/A3/A5/A6 (one `pageThrough` row). C28 is resolved: its enclosing function is `DocumentService.applyDocumentRename`.

## 5. Counts (recounted from the rows by script)

Total rows: 163.

Per class (`view-injection` has no row at HEAD: no `engine.CompileStore(` call exists, so its count is 0; its planned rows are in section 3):

- `both`: 15
- `compile`: 91
- `not-engine`: 2
- `router-on-purpose`: 26
- `source`: 13
- `unreachable-on-fork`: 16
- `view-injection`: 0

Per file x class:

| file | compile | source | both | view-injection | router-on-purpose | unreachable-on-fork | not-engine | total |
|---|---|---|---|---|---|---|---|---|
| `agentic_rag/agent.go` | 0 | 0 | 0 | 0 | 1 | 0 | 0 | 1 |
| `agentic_rag/bm25_service.go` | 0 | 0 | 0 | 0 | 1 | 0 | 0 | 1 |
| `agentic_rag/compiled_evidence.go` | 0 | 0 | 0 | 0 | 4 | 0 | 1 | 5 |
| `agentic_rag/compiled_knowledge.go` | 0 | 0 | 0 | 0 | 3 | 0 | 0 | 3 |
| `agentic_rag/compiled_serve.go` | 0 | 0 | 0 | 0 | 2 | 0 | 0 | 2 |
| `agentic_rag/grep_service.go` | 0 | 0 | 0 | 0 | 1 | 0 | 0 | 1 |
| `agentic_rag/kg_service.go` | 0 | 0 | 0 | 0 | 3 | 0 | 0 | 3 |
| `agentic_rag/locate_search.go` | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 1 |
| `agentic_rag/tool_graph_explore.go` | 0 | 0 | 0 | 0 | 1 | 0 | 0 | 1 |
| `agentic_rag/tool_navigate_structure.go` | 0 | 0 | 0 | 0 | 4 | 0 | 0 | 4 |
| `ingestion/forkrun/purge.go` | 0 | 4 | 0 | 0 | 0 | 0 | 0 | 4 |
| `ingestion/knowledge_compile/reader.go` | 4 | 0 | 0 | 0 | 0 | 0 | 0 | 4 |
| `ingestion/knowledge_compile/wiki_contribution.go` | 6 | 0 | 0 | 0 | 0 | 0 | 0 | 6 |
| `ingestion/knowledge_compile/wiki_map_store.go` | 6 | 0 | 0 | 0 | 0 | 0 | 0 | 6 |
| `ingestion/knowledge_compile/writer.go` | 28 | 0 | 0 | 0 | 0 | 0 | 0 | 28 |
| `ingestion/service/fork_document.go` | 0 | 1 | 0 | 0 | 0 | 0 | 0 | 1 |
| `ingestion/task/knowledge_compiler_wiring.go` | 7 | 1 | 0 | 0 | 0 | 0 | 0 | 8 |
| `ingestion/task/pipeline_executor.go` | 0 | 0 | 0 | 0 | 0 | 5 | 0 | 5 |
| `server/bootstrap/agent.go` | 0 | 0 | 1 | 0 | 2 | 0 | 0 | 3 |
| `service/datasetartifact/service.go` | 18 | 0 | 0 | 0 | 0 | 0 | 0 | 18 |
| `service/datasetartifact/structure_graph.go` | 4 | 0 | 0 | 0 | 0 | 0 | 0 | 4 |
| `service/dataset/crud.go` | 2 | 0 | 1 | 0 | 0 | 0 | 0 | 3 |
| `service/dataset/embedding.go` | 0 | 0 | 0 | 0 | 0 | 6 | 0 | 6 |
| `service/dataset/fork_embedding_check.go` | 0 | 1 | 0 | 0 | 0 | 0 | 0 | 1 |
| `service/dataset/service.go` | 0 | 0 | 1 | 0 | 0 | 0 | 0 | 1 |
| `service/dataset/update.go` | 0 | 2 | 0 | 0 | 0 | 0 | 0 | 2 |
| `service/document/document_artifact.go` | 0 | 1 | 0 | 0 | 0 | 0 | 0 | 1 |
| `service/document/document_crud.go` | 0 | 0 | 2 | 0 | 0 | 0 | 0 | 2 |
| `service/document/document_dataset_update.go` | 0 | 1 | 0 | 0 | 0 | 1 | 0 | 2 |
| `service/document/document.go` | 0 | 0 | 1 | 0 | 0 | 0 | 0 | 1 |
| `service/document/document_parse.go` | 0 | 2 | 0 | 0 | 0 | 0 | 0 | 2 |
| `service/document/knowledge_compile_status.go` | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 1 |
| `service/document/wiki_refresh.go` | 0 | 0 | 5 | 0 | 0 | 0 | 0 | 5 |
| `service/nlp/datasetnav.go` | 15 | 0 | 0 | 0 | 0 | 0 | 0 | 15 |
| `service/user_delete.go` | 0 | 0 | 4 | 0 | 1 | 4 | 0 | 9 |
| `service/wikisearch/engine_service.go` | 0 | 0 | 0 | 0 | 3 | 0 | 0 | 3 |

Per verb or helper (`engine.CompileStore` has 0 at HEAD):

- `ChunkStoreExists`: 6
- `CreateChunkStore`: 1
- `DeleteChunks`: 31
- `DropChunkStore`: 6
- `engine.Get`: 24
- `engine.VisitChunkGroups`: 7
- `engine.WalkRows`: 3
- `GetChunk`: 8
- `InsertChunks`: 15
- `Search`: 49
- `UpdateChunks`: 13

## 6. Brief challenges

1. **Output path.** The brief names `docs/develop/audits/...`; this run could write only to the scratchpad. Copy the file in place. Hard facts otherwise match the code: HEAD `9190d45342`, no non-docs diff against `6fee37f7a8`; the brief's example KEY `service/nlp/datasetnav.go|NavService.docEngine|engine.Get|1` exists at `datasetnav.go:164`; the design's E11 line list (`service.go:461`, `:772`, `:1676`, `:1837`; `structure_graph.go:69`, `:108`) and the helper `:125` match HEAD.
2. **The pin sees the row set, not the handle.** P1.2 is syntactic and compares sites with the table. It cannot tell that `reader.go:165` receives the view; the injection edits (`ingestion_service.go:572`, `bootstrap/agent.go:80,90-94`) are outside the parsed scope, and the new `engine.CompileStore(...)` call is not one of the pinned forms. CLASS is therefore an annotation checked by P1.3/P1.4 and review, not by P1.2. If the lead wants the injection pin-visible, `engine.CompileStore` calls and the two bootstrap files must join the scope.
3. **Mixed-handle syntactic sites.** One syntactic site carries several site-table rows with different intended handles:
   - `service/document/wiki_refresh.go:167` (`loadDocumentRowIDs`) and `:220` (`deleteDocumentRows`): C3/C4/C8 (compile, view) and C7 (source, router). Marked `both`. X7 must make the handle a parameter of these helpers; the design's X7 table says "view" for `deleteDocumentCompiledChunks` and "router" for `deleteSourceChunks` without naming the shared helpers.
   - `service/datasetartifact/structure_graph.go:81` (`graphRowSearch`): compile (D21/D22) but also the source read of `structureSourceOrder` (`:606`). Marked `compile`; X9 branches in the caller and adds a planned `GetChunk` row. There is no verb occurrence of its own for the brief's expected `source` row at HEAD.
   - `reader.go:165` (A1/A3/A5/A6), `datasetnav.go:210` (A49/A52/A53/A55/A58 and the retrieval-side reads), `datasetartifact/service.go:98`: all one handle (compile), so no conflict. The nav site is shared with the retrieval-side callers that X9 refuses in the callers.
4. **Site table vs design disagreement.** C9 (`knowledge_compile_status.go:74`) is `both` in the site table, `compile` (view) in the design's X7 table: design wins, marked `compile`. C19 (`crud.go:1262`) is `both` in the table and the design's two-store list, but X8 adds no second `DeleteChunks`; it drops the compile collection at `:684` instead (an unconditional collection drop covers the compile half). Marked `both`, owner "X8 (see challenge)": the lead should confirm the drop is the intended second-store action, or reclassify `source`. C26 (`user_delete.go:556,563`) is not named by the design; it runs only on non-qdrant engines, marked `router-on-purpose`.
5. **Rows with no design verdict** (classed by what the filter touches; read the lines):
   - `service/dataset/update.go:713,715` (`{kb_id}` / `{exists: pagerank_fea}` updates): `source`, handle unchanged. The design is silent on whether compiled rows in the compile collection should carry a dataset pagerank; today the bounded engine serves only the fork store for a fork dataset.
   - `service/dataset/embedding.go` (6 sites, filter `{kb_id, available_int:1}`): `router-on-purpose`, not reachable on a fork dataset: `handler/dataset.go:1066-1069` sends a fork dataset to `checkForkEmbedding` before `CheckEmbedding` (READ), so no fork dataset reaches these sites and a non-fork dataset has one store.
   - `service/dataset/fork_embedding_check.go:314`: `unsure`. Receiver `store` is the interface `forkEmbeddingStore` implemented by `*qdrant.DocEngine` (the bounded fork store itself, not a `DocEngine`): `not-engine` by receiver type, `source` by what it reads.
   - `agentic_rag` `bm25_service.go`, `grep_service.go`, `kg_service.go`, `tool_graph_explore.go`: classed `router-on-purpose` with the whole package (E13 names only `agent.go:760`, `compiled_*.go`, `tool_navigate_structure.go`; design 1.1 E9/E13 says "stay on the router"). They read source chunks and graph rows on the router; the design does not name them: INFERRED.
   - `ingestion/task/pipeline_executor.go:167,179,292,896,967`: all five `router-on-purpose`: the handle is `deps.Engine` in each (`:888`, `:945` READ), and the design says the executor never runs for a fork document (delta F6). X5 moves the `:896`/`:967` bodies into free functions that the fork step calls on the view: planned rows in section 3, whose KEYS replace these two. The design's "Not covered" site table never listed this file, so all five rows are NEW.
6. **Subdirectories of the scope.** The brief's directory list is not explicit about recursion. `find` recursed into `knowledge_compile/templates/wiki`, `task/tool`, `task/indexdoc`, `agentic_rag/decisionhead`, `service/{document,dataset}/testdata`: zero sites, so the pin can recurse or not with the same result today. A future site in `task/tool` or `task/indexdoc` would only be caught if the pin recurses; state the choice in the X1 brief. `task/indexdoc/process.go:66` mentions `InsertChunks` in a comment.
7. **Where X5's compile gets the view.** `CompileForkDocument(ctx, taskCtx)` has no engine parameter in the design. `fork_document.go` has only one `engine.Get()` (`newForkRunner:104`, handed to `forkrun.EnginePurger`, a source purge). The X5 brief must say where `CompileStore(...)` is built (a new `engine.Get` row in `fork_compile.go`, or `e.deps.Engine` on the `Ingestor`); either way the table gains a row.
8. **Sites outside the parse that the design treats as source/both.** `internal/forkrun/purge.go` (C14-C18: `ChunkStoreExists`, `Search` for image refs, `{doc_id}` `DeleteChunks`, `DetachDocumentOwner`) is not in the brief's file list. Its `DeleteChunks` (C16) is a `both`-style `{doc_id}` delete on the router, and X7 relies on it staying the source delete. A regression there would not fail P1.2. Also outside: `agent/tool/dataset_navigation.go:132,207`, `nav/nav_service_router.go:63-74`, `nav/chunk_agg_router.go:201-205` (the NavService callers X9 guards), `service/chunk/chunk.go` (`markWikiDirty` callers).
9. **Key format.** The KEY contains `|`, which collides with markdown table cells. This file escapes it as `\|`. The pin that reads the checked-in table should either unescape or the table should use a different separator (for example `::`); settle before P1.2 is written.
10. **Hard-fact check on the design's "missed site" lists.** Not verified here (no engine run): the SERVED/REFUSED verdicts of the site table. Only rows, receivers, enclosing functions and classes were produced. No claim here depends on a verdict.
11. **Selection of keys for `n`.** `<n>` is per (function, verb): `engine.WalkRows` and `engine.VisitChunkGroups` count separately from `engine.Get` in the same function (`visitGraphTemplateGroups` has `engine.Get|1` and `engine.VisitChunkGroups|1` on the same line `:108`).
12. **The class set has no "not reachable on a fork dataset" bucket.** Sites that a fork dataset never reaches (C26 and C27 on qdrant, C29 on qdrant, `embedding.go` behind the handler's fork branch, the five `pipeline_executor.go` rows behind delta F6) are classed `router-on-purpose` here with the guard in the evidence, which stretches "stays on the router by decision". Proposal: either add a class (for example `unreachable-on-fork`) so the pin table says what each row means, or accept the stretch. 16 rows are in this bucket (C26 x2, C27 x2, C29, embedding.go x6, pipeline_executor.go x5); `user_delete.go:671` (C23) is `router-on-purpose` for another reason: reachable, but already correct after the commit.
13. **Tools.** The Grep tool was unavailable in this run; every sweep ran as `rtk proxy grep` plus `awk`/`sed` over the files, and CodeGraph was used for two spot checks (`NewBm25Adapter`, `WalkRows` callers), not for enumeration. Receiver provenance was read from constructors and field declarations, and from `bootstrap/retrieval.go:40,73-84` for the agentic adapters.

## 7. Lead rulings (lab session 13o, 2026-12-13; binding on the amendment pass and the X1 code brief)

The file was produced by an explorer (Sonnet) from `rc650_x1_inventory_brief.md` and copied in place by the lead. The
challenges of section 6 are settled as follows; the table is amended to match before its review.

- R1 (ch. 2, pin sees rows only). The parse scope gains `internal/ingestion/service/ingestion_service.go` and
  `internal/server/bootstrap/agent.go`, and a fifth pinned form: every call of `engine.CompileStore(...)`. Its rows get
  the class `view-injection`. Then P1.2 fails when an injection is removed or added, not only when a verb site moves.
- R2 (ch. 3, mixed-handle helpers). `wiki_refresh.go:167`, `:220` stay `both`; the X7 brief must make the handle a
  parameter of `loadDocumentRowIDs` and `deleteDocumentRows` (binding on X7). `graphRowSearch` stays `compile`; the
  planned `structureSourceOrder` `GetChunk` row is X9's.
- R3 (ch. 4). C9 `compile` (the design wins). C19 `both` is confirmed: the second-store action for a fork dataset is
  X8's drop of the compile collection, not a second `DeleteChunks`. C26 per R7.
- R4 (ch. 5). `update.go:713`, `:715` (dataset pagerank) stay `source` with no unit: compiled rows are kept out of fork
  retrieval (X9), so a pagerank on them has no reader. `fork_embedding_check.go:314` is `source`: its receiver type
  `forkEmbeddingStore` needs `ScrollAvailableIDs`, which the view does not implement (P1.5), so it can only ever be the
  bounded fork store. The agentic adapters stay `router-on-purpose` (E9/E13: the router is unchanged for them; INFERRED
  accepted because no handle changes).
- R5 (ch. 6). The pin recurses into subdirectories of the scope.
- R6 (ch. 7). Where X5 builds its view is X5's decision; its brief adds the row.
- R7 (ch. 12). New class `unreachable-on-fork` for the 16 rows a fork dataset cannot reach (C26 x2, C27 x2, C29,
  `embedding.go` x6, `pipeline_executor.go` x5), each with its guard as evidence. `router-on-purpose` keeps only rows
  that a fork dataset reaches and that stay on the router by decision.
- R8 (ch. 8). `internal/ingestion/forkrun/purge.go` joins the parse scope (C14-C18; `ChunkStoreExists` `:149`,
  `DeleteChunks` `:191`, `Search` `:323`, `engine.Get` `:483`): `source`, because X7 relies on the purge staying the source
  delete. The NavService callers outside the scope stay with X9's exclusion pins.
- R9 (ch. 9). The checked-in pin table is a separate testdata file that X1 writes from this table; its KEY separator is
  `::`. This markdown stays the reviewed record.
- R10. The `ingestion/task/fork_compile.go::loadForkSourceChunks::Search::1` row (`source`) exists on `rc650/x4`
  (`69c3784fe3`); it enters the pin table when X4 and X1 are both merged, whichever lands second.
