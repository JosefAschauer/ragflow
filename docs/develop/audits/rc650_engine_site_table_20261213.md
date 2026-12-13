# RC-650 engine call-site table, 2026-12-13 (read-only enumeration at HEAD 6fee37f7a8)

Status: COMPLETE (sections A-E written; UNSURE and Not covered lists at the end).

## 0. Rules applied (READ at HEAD)

Router: `internal/engine/fork_qdrant_router.go`. For `CreateChunkStore`, `InsertChunks`, `UpdateChunks`, `DeleteChunks`,
`DropChunkStore`, `ChunkStoreExists` the surface is picked by `surfaceOf(baseName, datasetID)` (`:100-124`): empty dataset id or a
non-tenant-text index stays bounded; otherwise `forkprofile.Of` non-nil => bounded, nil => upstream ChunkStore. `Search` and
`GetChunk` route by `surfaceOfScope(KbIDs / datasetIDs)` (`:221-238`; `Search` `:257-272`, `GetChunk` `:240-255`): all fork => bounded, none => upstream, mix =>
`dao.ErrForkMixedRetrieval`; `Search` on a dataset index with empty `KbIDs` => `ErrSearchWithoutDatasets`. The router implements
neither `RowWalker.Walk` nor `ChunkGrouper.GroupChunks` (only the ES/Infinity engines do: `elasticsearch/scroll.go:71`,
`infinity/walk.go:49`, `elasticsearch/group.go:45`, `infinity/group.go:19`), so `engine.WalkRows` (`engine/walk.go:51-63`) and
`engine.VisitChunkGroups` (`engine/group.go:23-`) fall back to repeated `Search` with offset paging. `VisitChunkGroups` adds
`kb_id: []string{DatasetID}` to the caller's filter (`group.go:42-44`).

Bounded engine (`internal/engine/qdrant/docengine.go`), the cells below cite these lines:

- **S-Search** `Search` `:385-452`: refuses MatchExprs / RankFeature / OrderBy (`:389`), `len(IndexNames)!=1 || len(KbIDs)!=1`
  (`:392`), non-tenant-text collection (`:397`), and a filter that `searchFilter` rejects (`:400-403`); `searchFilter` `:353-382`
  accepts exactly `{doc_id}` or `{doc_id, kb_id}` (kb_id equal to the dataset, string or one-element list); any other key set
  (including `{doc_id, exists}`, `{doc_id, kb_id, X}`, filters with no `doc_id`) => refused by name. SelectFields `*` or `*_vec` =>
  refused (`:416-418`). No availability filter (`IncludeUnavailable` changes nothing, `:380-384` comment). Result is scroll order,
  not ranked; missing collection => empty (`:434-437`).
- **S-Del** `DeleteChunks` `:315-343` via `parseChunkCondition` `:179-259` (shapeDelete): keys `kb_id` (== dataset), `doc_id`
  (string or list), `id` (list), `available_int` (only with `doc_id`); any other key (`compile_kwd`, `exists`, `knowledge_graph_kwd`,
  `type_kwd`, ...) => `unsupported("chunk condition key ...")` (`:253`); `id`+`doc_id` together only when `doc_id` is a string
  (`:244-246`); no `id`/`doc_id` selector => only `{kb_id}` alone (`:248-254`).
- **S-Upd** `UpdateChunks` `:606-`: only `{available_int: n}` with condition parsed as shapeAvailability (`{id:[..]}` or
  `{doc_id: string}`, optional `kb_id`; `available_int` key and a `doc_id` list refused), `{pagerank_fea}` with `{kb_id}` alone,
  and `{remove: pagerank_fea}`; every other new-value shape => refused (`:654`). A missing collection => `ErrIndexNotFound`.
- **S-Ins** `InsertChunks`/`CreateChunkStore` `:84-89`: always refused.
- **S-Exists** `ChunkStoreExists` `:126-131`: collection-level answer for `ragflow_<tenant>` (true if the tenant collection exists,
  regardless of dataset).
- **S-Drop** `DropChunkStore` `:669-675`: `DeleteChunks({kb_id})`, empty dataset refused.
- **S-GetChunk** `GetChunk` `:563-604`: by id, point of another dataset reads as absent, missing collection => nil.

Verdict vocabulary: SERVED (the call succeeds and acts on fork-store rows), REFUSED (error by name from a rule above), SERVED-EMPTY
(call succeeds against the fork store but returns/acts on nothing because compiled rows are not there), n/a (call cannot reach a
fork-profile dataset or does not touch the engine).

Method note: rows were located by `codegraph callers/node`, `grep` over the engine verbs, and Serena `find_referencing_symbols`
(sections below mark which).


Common entry chains (READ), used in the HOW REACHED column:

- **CC** (consumer chain): `--ingestor` mode, `ingestor/server.go:118-119` builds `Deps{Engine: engine.Get()}`; `ingestion_service.go:547`
  `newKnowledgeCompileConsumer` (`:569-574`, `WithStorage(e.deps.Engine, e.deps.DB)` at `:572`); `compileLoop` `:550-556` →
  `Consumer.Run` `consumer.go:164` → `claimAndProcess` `:199` / `tryClaimAndProcess` `:209` → `processClaim` `:287` →
  `processBatch` `:707` (goroutine `:332-335`). No `knowledge_compile` file has a fork-profile gate.
- Recorders: `SetArtifactVersionRecorder` / `SetArtifactRemovalRecorder` have no production caller in this tree (grep), so
  `artifactRecorders()` (`artifact_version.go:106-111`) returns nil, nil here; `newWikiPageVersionRecorder` returns nil (`stub.go`,
  `//go:build !ee`). `commitService` is non-nil (`service.go:89`), so `loadWikiPageContent` runs inside `WriteMerged` (`writer.go:408-420`).

## A. `internal/ingestion/knowledge_compile/` (production code)

Column key: ROWS = rows the call is meant to touch. VERDICT cites rules in section 0. Index is always `ragflow_<tenant>`
(`fmt.Sprintf("ragflow_%s", tenant)`), dataset arg = `kb`/`datasetID`.

### A.1 Reader (`reader.go`, `engineReader{eng}`)

| # | SITE | ENCLOSING FUNC | METHOD | FILTER / CONDITION KEYS | ROWS | BOUNDED VERDICT today | HOW REACHED |
|---|---|---|---|---|---|---|---|
| A1 | reader.go:165 (`pageThrough`), request built :190-196 | `LoadDocProducts` :184 | Search (KbIDs [kb], Limit 5000) | `{doc_id: <string>}`; SelectFields = compiled + wiki fields incl. `q_*_vec` (:194, :148) | compiled (client skips rows without `compile_kwd` :199-202) | REFUSED by projection: `Search` :414-416 refuses any select field with suffix `_vec` (`q_*_vec` has it). The filter alone passes (`searchFilter` :353-358, one key `doc_id`). If the field were dropped the call would be SERVED against the fork store and return source rows that the client skips (SERVED-EMPTY). | only `LoadDocProductsByDocs` overflow fallback :307 (needs `overflow` from :351); not reached on fork because A3 refuses first. No other production caller (codegraph, grep). |
| A2 | reader.go:245 (`VisitChunkGroups`; falls back to `Search` pages of 1000, `group.go:56-83`) | `loadDocProductTypes` :240 | Search via `engine.VisitChunkGroups` (Index `ragflow_<tenant>`, DatasetID kb) | `{doc_id: [<=500 ids]}` + `kb_id: [kb]` added by `VisitChunkGroups` (`group.go:42-44`); Fields `doc_id, compile_kwd, compilation_template_kind_kwd, type_kwd` plus `content_with_weight` (RequireNonEmptyContent :251); `RequireAnyField compile_kwd` only applied for ES/OpenSearch (`group.go:45-47`) | both: returns whatever rows carry the doc ids, source rows included; client keeps rows whose `compile_kwd` maps (:258-261) | **SERVED** (`searchFilter` :353-382 accepts `{doc_id, kb_id}` of one dataset; no `_vec` field). Returns the fork store's rows of those documents; none carries a compile kind, so every row is skipped client-side => empty variant map (SERVED-EMPTY in effect). This is a `{doc_id}` read that does not fail closed. | `recoverDocVariantsBatch` consumer.go:628 via method value `load = reader.loadDocProductTypes` :630-632 ← `RebuildDataset` :534 (no production caller found: grep `RebuildDataset` over `internal cmd` = definition and comments only). |
| A3 | reader.go:165 (`pageThrough`), request built :335-341 | `loadDocProductsBatch` :333 ← `LoadDocProductsByDocs` :278 | Search (KbIDs [kb], Limit 5000) | `{doc_id: [<=500 ids], exists: "compile_kwd"}` (:338) | compiled | REFUSED: two keys but the second is not `kb_id` (`searchFilter` :359-363 => false; error :400-403). | `prepareWikiContributionDiff` wiki_contribution.go:441 ← `processBatch` consumer.go:895 (early return `reader.go:282-284` for an empty completed list); `RebuildWikiContributionBaselines` restore_state.go:116 (no production caller found); consumer.go:630 only when `c.reader` is not `engineReader` (tests). Chain CC. |
| A4 | reader.go:400 | `LoadMergedProduct` :391 | Search (KbIDs [kb], Limit 1) | `{id, available_int: 1, scope_kwd: "dataset"}` | compiled (dataset-level merged row) | REFUSED (no `doc_id`; :400-403). | interface `mergedProductReader` (:69-71) has no caller; no production caller (codegraph, grep). |
| A5 | reader.go:165, request built :424-429 | `LoadMergedWikiPages` :418 | Search (KbIDs [kb], Limit 5000) | `{available_int: 1, scope_kwd: "dataset", type_kwd: "wiki_page"}` | compiled | REFUSED (no `doc_id`). | `processBatch` consumer.go:1112-1113 (after the completion merge); `prepareWikiContributionDiff` wiki_contribution.go:481-482 (only when a diffed document has no stored contribution). Chain CC. |
| A6 | reader.go:165, request built :459-465 | `LoadDocumentWikiPagesBySlugs` :446 | Search (KbIDs [kb], Limit 5000) | `{available_int: 0, type_kwd: "wiki_page", slug_kwd: [slugs]}` (:453-457) | compiled (document-level wiki page rows) | REFUSED (no `doc_id`). | `processBatch` consumer.go:1037-1041 (only if `wikiDiff.affectedKeys` non-empty). Chain CC. |
| A7 | reader.go:701 | `SearchSimilar` :666 | Search with `MatchExprs` (dense), KbIDs [kb], Limit topN | `{available_int: 1, compile_kwd: <kwd>, [type_kwd: wiki_page]}` | compiled | REFUSED (`MatchExprs` :389-391). | `processBatch` consumer.go:1221 inside a compiler job; the candidate list is reset to nil at :1135 before `deduper.Dedup`, so the job list is built from `Dedup(nil)` output (UNSURE: Dedup's result for a nil input was not read; the site is reachable only if it returns candidates). |

### A.2 Contribution store (`wiki_contribution.go`, `engineWikiContributionStore{engine}`; rows carry `doc_id = "wiki_contribution:<doc>"`, `type_kwd = wiki_contribution`, `scope_kwd = doc`, `available_int = 0`, id = sha256(dataset, doc))

| # | SITE | ENCLOSING FUNC | METHOD | FILTER / CONDITION KEYS | ROWS | BOUNDED VERDICT today | HOW REACHED |
|---|---|---|---|---|---|---|---|
| A8 | wiki_contribution.go:107 | `Get` :105 | Search (KbIDs [dataset], Limit 1) | `{id: [stateID], type_kwd: "wiki_contribution", available_int: 0}` | compiled (compile state) | REFUSED (no `doc_id`; :400-403). | `prepareWikiContributionDiff` :465 ← `processBatch` consumer.go:895 (first engine call of a retraction-only batch, because A3 returns early for an empty list). Chain CC. |
| A9 | wiki_contribution.go:150 | `GetMany` :137 | Search (Limit len(chunk) <=200) | `{id: [stateIDs], type_kwd: "wiki_contribution", available_int: 0}` | compiled | REFUSED | `selectWikiPagesForMerge` :567 ← `processBatch` consumer.go:1045 (only if a page's owning document is neither completed nor retracted in the batch). |
| A10 | wiki_contribution.go:185 | `Put` :180 | InsertChunks (Index `ragflow_<tenant>`, dataset) | row keys `id, doc_id, kb_id, compile_kwd, type_kwd, scope_kwd, source_doc_ids, content_with_weight, available_int` | compiled | REFUSED (`InsertChunks` :87-89). | `commitWikiContributions` :630 ← `processBatch` consumer.go:1399 (and :990 for a batch with no completed docs). |
| A11 | wiki_contribution.go:203 | `PutMany` :193 (flush) | InsertChunks | same row shape | compiled | REFUSED | no production caller found (grep `PutMany(`: interface method only; UNSURE, not checked beyond grep of name in non-test code). |
| A12 | wiki_contribution.go:245 | `Delete` :244 | DeleteChunks (dataset) | `{id: [stateID], kb_id: datasetID}` | compiled | **SERVED-EMPTY**: `parseChunkCondition` :179-259 accepts `id` list + `kb_id` == dataset; the id is not in the fork store, delete verifies zero remaining (`DeleteChunks` :315-343) and returns 0. A real contribution row cannot exist there because A10 is refused. | `commitWikiContributions` :625, :635 ← `processBatch` :990, :1399. |
| A13 | wiki_contribution.go:253 | `ClearDataset` :252 | DeleteChunks | `{kb_id, type_kwd: "wiki_contribution", available_int: 0}` | compiled | REFUSED (`type_kwd` key :253; `available_int` without `doc_id` :232-235). | `RebuildDataset` consumer.go:518 (no production caller found). |

### A.3 Wiki MAP store (`wiki_map_store.go`; rows `doc_id = "wiki_map_active:<doc>"` / extract rows, `scope_kwd = doc`, `available_int = 0`)

| # | SITE | ENCLOSING FUNC | METHOD | FILTER / CONDITION KEYS | ROWS | BOUNDED VERDICT today | HOW REACHED |
|---|---|---|---|---|---|---|---|
| A14 | wiki_map_store.go:52 | `GetWikiMapActiveState` :48 | Search (KbIDs [dataset], Limit 1) | `{id: [key], type_kwd: "wiki_map_active", available_int: 0}` | compiled | REFUSED | the store is built at `knowledge_compiler_wiring.go:705` and `:871` (section B). |
| A15 | wiki_map_store.go:94 | `PutWikiMapActiveState` :73 | InsertChunks | row keys `id, doc_id, kb_id, compile_kwd, type_kwd, scope_kwd, source_doc_ids, content_with_weight, available_int` | compiled | REFUSED (`InsertChunks` :87-89) | same |
| A16 | wiki_map_store.go:123 | `ensureInfinityChunkStore` :118 (runs for engine type `qdrant`, :118-120) | ChunkStoreExists (Index, dataset) | none | n/a | SERVED: bounded `ChunkStoreExists` :126-131 answers from the tenant collection (true when it exists, whatever the dataset). | before A15 (:77) and A19. |
| A17 | wiki_map_store.go:152 | `ensureInfinityChunkStore` | CreateChunkStore (vectorSize, parserID "", language) | none | n/a | REFUSED (`CreateChunkStore` :84-86); reached only when A16 returns false. | same |
| A18 | wiki_map_store.go:187 | `GetWikiMapVersions` :174 | Search (KbIDs [dataset], Limit batch) | `{id: [keys <=500], type_kwd: "wiki_map_extract", available_int: 0}` | compiled | REFUSED | same |
| A19 | wiki_map_store.go:259 | `PutWikiMapVersions` :220 | InsertChunks | `wikiMapVersionRow` (rows of `wiki_map_extract`) | compiled | REFUSED | same |

### A.4 Writer (`writer.go`, `engineWriter{eng, db, commitService}`)

| # | SITE | ENCLOSING FUNC | METHOD | FILTER / CONDITION KEYS | ROWS | BOUNDED VERDICT today | HOW REACHED |
|---|---|---|---|---|---|---|---|
| A20 | writer.go:184 | `DeleteMergedWikiPages` :169 | DeleteChunks (kb) | `{id: [ids], kb_id, available_int: 1, scope_kwd: "dataset", type_kwd: "wiki_page"}` | compiled | REFUSED (`scope_kwd` / `type_kwd` keys, :253). | `deleteMissingScopedWikiPages` consumer.go:1613 (delete :1662) ← `processBatch` :1120 (only when `affectedKeys` non-empty); `processBatch` :1371 (stale topic pages). Chain CC. |
| A21 | writer.go:224 | `removeMergedWikiLinksToPages` :194 | Search (KbIDs [kb], Limit 1000) | `{type_kwd: "wiki_page", available_int: 1, kb_id, outlinks_kwd or related_kb_pages_kwd: [targets]}` | compiled | REFUSED (no `doc_id`). | `deleteMissingScopedWikiPages` consumer.go:1667-1670 ← `processBatch` :1120. |
| A22 | writer.go:272 | same | UpdateChunks (kb) | cond `{id: <string>, kb_id}`; new value `content_with_weight` / `outlinks_kwd` / `related_kb_pages_kwd` | compiled | REFUSED (new-value shape :654; also `id` string is not a list, :217-221). | same |
| A23 | writer.go:498 | `WriteMerged` :388 (job closure) | InsertChunks (kb) | rows from `mergedChunkMap` :1249 (dataset-level merged rows: wiki pages, sections, entities) | compiled | REFUSED (:87-89) | `processBatch` consumer.go:1359 (under `withWriteLock`) after the merge steps; chain CC. |
| A24 | writer.go:558 | `loadWikiPageContent` :532 (pre-write, `canRecordWikiCommits`) | Search (KbIDs [kb], Offset/Limit 2000, OrderBy slug_kwd asc) | `{type_kwd: "wiki_page", available_int: 1, kb_id, slug_kwd: [slugs]}` | compiled | REFUSED (`OrderBy` :389; no `doc_id`). The failure is logged and swallowed (:410-418), so the batch continues to A23. | `WriteMerged` :408-420 (only when the products include wiki pages, `:553-555`). |
| A25 | writer.go:590 | `loadWikiPageContent` | GetChunk (baseName, id, [kb]) | by id | compiled | SERVED-EMPTY if reached (:563-604: absent point reads nil); not reached because A24 fails first. | same |
| A26 | writer.go:843 | `WriteMergedStructure` :695 | InsertChunks (kb) | structure entity/relation/`kg_build_meta` rows (:720-830) | compiled | REFUSED | `mergeStructureDataset` consumer.go:1989 ← `processBatch` :1075-1077 (every batch that reaches the completion merge; returns early on zero buckets, :696-698). |
| A27 | writer.go:877 | `mergeExistingStructureBuckets` :863 | Search (KbIDs [kb], Limit 500) | `{kb_id, scope_kwd: "dataset", compile_kwd: [kinds], knowledge_graph_kwd: ["entity","relation"]}` | compiled | REFUSED | `WriteMergedStructure` :713 (before A26). |
| A28 | writer.go:851 | `WriteMergedStructure` | DeleteChunks (kb) | `{id: [staleIDs], kb_id}` | compiled | **SERVED-EMPTY** (id list + kb_id, same as A12). | after A26 succeeded; not reached on fork. |
| A29 | writer.go:1054 | `DeleteStructureForDocs` :1032 | Search (KbIDs [kb], Limit 500) | `{kb_id, scope_kwd: "dataset", knowledge_graph_kwd: ["entity","relation"]}` | compiled | REFUSED | `processBatch` consumer.go:971-972 (retraction or replaced docs). |
| A30 | writer.go:1101 | `DeleteStructureForDocs` | DeleteChunks (kb) | `{id: [ghostIDs], kb_id}` | compiled | **SERVED-EMPTY** (not reached: A29 fails). | same |
| A31 | writer.go:1122 | `DeleteStructureForDocs` | Search (Limit 1) | `{kb_id, scope_kwd, compile_kwd: <kind>, knowledge_graph_kwd: ["entity","relation"]}` | compiled | REFUSED | same (after `structureMarkers`). |
| A32 | writer.go:1148 | `DeleteStructureForDocs` | DeleteChunks (kb) | `{kb_id, scope_kwd: "dataset", compile_kwd, knowledge_graph_kwd: "kg_build_meta"}` | compiled | REFUSED | same |
| A33 | writer.go:1176 (`WalkRows` => `Search` pages, `walk.go:63-90`) | `structureMarkers` :1174 | Search (KbIDs [kb], Limit 1000) | `{kb_id, scope_kwd: "dataset", knowledge_graph_kwd: "kg_build_meta"}` | compiled | REFUSED (this read fails the call: :1163-1172) | `DeleteStructureForDocs` :1116 (`structureMarkers(ctx, eng, baseName, kb)` (:1116)). |
| A34 | writer.go:1413 | `stripSources` :1381 (via `StripMergedSources` :1344 and `StripStructureSources` :1355) | Search (KbIDs [kb], Limit 2000, OrderBy id asc) | `{available_int: 1, source_doc_ids: [docIDs]}`; structure variant adds `scope_kwd: "dataset"`, `knowledge_graph_kwd: ["entity","relation"]` | compiled | REFUSED (`OrderBy` :389; no `doc_id`). | `processBatch` consumer.go:945 (`StripMergedSources`), :956 (`StripStructureSources`), both under `withWriteLock`. |
| A35 | writer.go:1460 | `stripSources` (job) | UpdateChunks (kb) | cond `{id: <string>}`; new value `{source_doc_ids: [...]}` | compiled | REFUSED (new-value shape :654) | same; not reached (A34 fails). |
| A36 | writer.go:1491 | `stripSources` | DeleteChunks (kb) | `{id: [toDeleteIDs], kb_id}` | compiled | **SERVED-EMPTY** | same; not reached. |
| A37 | writer.go:1513 | `artifactRowAfterUpdate` :1509 | GetChunk (baseName, id, [kb]) | by id | compiled | SERVED-EMPTY (bounded GetChunk :563-604 returns nil) | `stripSources` job :1464; not reached. |
| A38 | writer.go:1903 | `loadActiveDocumentWikiPages` :1881 | Search (KbIDs [kb], Limit 2000, OrderBy slug_kwd, doc_id asc) | `{type_kwd: "wiki_page", available_int: 0, scope_kwd: "doc", kb_id}` plus `doc_id: [enabledIDs]` when the document table is readable (:1900-1902) | compiled (document-level wiki page rows; `doc_id` here is a real document id) | REFUSED (`OrderBy` :389; 4-5 keys). Short-circuit: when the document table is readable and no document is enabled, returns nil pages (:1890-1892) and `ProjectWikiGraph` goes to A41/A39 without any Search. | `ProjectWikiGraph` writer.go:1735 ← `processBatch` consumer.go:1390 (every batch that reaches the merge, under `withWriteLock`). |
| A39 | writer.go:2085 | `dropWikiGraph` :2073 | DeleteChunks (kb) | `wikiGraphDeleteFilter` :1787: `{kb_id, compile_kwd: ["wiki_entity","wiki_relation","wiki_page_graph"]}` | compiled | REFUSED (`compile_kwd` key :253) | `ProjectWikiGraph` :1743 (empty page set, recordRemovals true) and :1764; `DropWikiGraph` :1955 ← `RebuildDataset` :515 (no production caller). |
| A40 | writer.go:1829 (`WalkRows` => `Search`) | `datasetArtifactRows` :1816 ← `datasetArtifactIDs` :1803 / `datasetArtifactClearIDs` :1851 | Search (KbIDs [kb], Limit 1000) | caller filters: `wikiGraphDeleteFilter(kb)` (`{kb_id, compile_kwd: [...]}`); `{kb_id, type_kwd: ["nav_doc","nav_cluster"]}`; `{kb_id, scope_kwd: "dataset"}`; `{kb_id, scope_kwd, knowledge_graph_kwd: [...]}`; `{kb_id, type_kwd: [...]}` | compiled | REFUSED (no `doc_id`); the read error is swallowed when no rows were collected (:1839-1841), so the failure shows up at the following delete (A39, A42-A46). | `dropWikiGraph` :2083 (unconditional with recordRemovals true); `ProjectWikiGraph` :1761-1762 (only if a removal recorder is set; none in this tree); `DeleteMergedForVariant` :1989, :2045, :2057 |
| A41 | writer.go:2362 | `insertWikiGraphChunks` :2345 | InsertChunks (kb) | `wiki_entity` / `wiki_relation` rows | compiled | REFUSED | `ProjectWikiGraph` :1767 |
| A42 | writer.go:1990 | `DeleteMergedForVariant` :1970 (variants empty) | DeleteChunks | `{kb_id, or: [{type_kwd: [nav_doc, nav_cluster]}, {type_kwd: [wiki_page, wiki_section], available_int: 1}]}` | compiled (nav + wiki) | REFUSED (`or`, `type_kwd` keys) | `RebuildDataset` :512 (no production caller) |
| A43 | writer.go:2001 | same | DeleteChunks | `{kb_id, scope_kwd: "dataset"}` | compiled (all dataset-scope rows) | REFUSED (`scope_kwd` key) | same |
| A44 | writer.go:2020 | same, VariantWiki | DeleteChunks | `{kb_id, available_int: 1, type_kwd: [wiki_page, wiki_section]}` | compiled | REFUSED | no production caller of `DeleteMergedForVariant` with a non-empty list: `DeleteMerged` :1964 (no caller) |
| A45 | writer.go:2046 | same, Structure/Mindmap | DeleteChunks | `{kb_id, scope_kwd: "dataset", knowledge_graph_kwd: [entity, relation, kg_build_meta]}` | compiled | REFUSED | same |
| A46 | writer.go:2058 | same, Tree | DeleteChunks | `{kb_id, type_kwd: ["nav_doc","nav_cluster"]}` | compiled | REFUSED | same |
| A47 | writer.go:2110 | `loadMergedWikiPages` :2099 | Search (Limit 2000, OrderBy slug_kwd) | `{type_kwd: "wiki_page", available_int: 1, kb_id}` | compiled | REFUSED | no production caller (grep: definition and a log string only) |
| A48 | structure_integration.go:16 -> writer.go:843 | `WriteMergedStructureForIntegration` | InsertChunks (via `WriteMergedStructure`) | as A26 | compiled | REFUSED | no production caller (integration-test entry; grep). |

### A.5 NavService (`internal/service/nlp/datasetnav.go`, `NavService`, engine = `s.engine` or `engine.Get()` :160-170; installed by `bootstrap/agent.go:90-93`)

Callers into the nav service from the compile package: `upsertNavLocked` consumer.go:2116 (`ns.UpsertDoc`) ← `processBatch` :1066 (only when `navIn` is non-empty, tree / page_index products); `removeNavLocked` :2134 (`ns.RemoveDoc`) ← `processBatch` :980 (retraction/replaced docs) and :1057 (completed docs without nav input). Both under `withWriteLock`. `nav.GetNavService()` is `nav.go:173`; if nil the compile logs and skips the upsert (:1062-1065) but errors for removal (`removeNavLocked`, `nav service unavailable while removing documents`).
Every `navSearch` (:186-224) merges `kb_id: []string{kbID}` into a `navFilter` that always carries `type_kwd: [nav_doc, nav_cluster]`, so every nav read has at least `type_kwd` and `kb_id` and is REFUSED by `searchFilter` (needs `doc_id`); nav rows carry the real document id as `doc_id` (nav_doc rows) or the dataset id (cluster rows, :1115). Nav rows: `available_int 0`, `type_kwd nav_doc|nav_cluster`.

| # | SITE | ENCLOSING FUNC | METHOD | FILTER / CONDITION KEYS | ROWS | BOUNDED VERDICT today | HOW REACHED |
|---|---|---|---|---|---|---|---|
| A49 | datasetnav.go:210 (`navSearch`) used at :960 | `UpsertDoc` :921 (first engine call) | Search (KbIDs [kb], IncludeUnavailable) | `{type_kwd: ["nav_doc"], doc_id: [docID], kb_id: [kb]}` | compiled (nav) | REFUSED (three keys, `searchFilter` :376-377 default) | `upsertNavLocked`; chain CC |
| A50 | datasetnav.go:1002 | `UpsertDoc` (stale label refresh) | UpdateChunks | cond `{type_kwd: ["nav_doc"], doc_id: [docID], kb_id}`; new value among `scope_kwd, compile_kwd, title_kwd, content_ltks, content_sm_ltks` | compiled (nav) | REFUSED (new-value shape :654; `doc_id` list refused for shapeAvailability) | after A49 returns a row; not reached |
| A51 | datasetnav.go:1076, :1130, :1155 | `UpsertDoc` | InsertChunks (idx, kb) | nav_doc / nav_cluster rows | compiled (nav) | REFUSED | after `findBestCluster` :1279 (navSearch REFUSED, A52) |
| A52 | datasetnav.go:1280 (navSearch) | `findBestCluster` :1272 | Search with MatchExprs | `navFilter` + `kb_id` | compiled (nav) | REFUSED | `UpsertDoc` :1023 |
| A53 | datasetnav.go:1227, :1237 | `cleanupEmptyCluster` :1219 | Search via navSearch | `{type_kwd: [nav_doc, nav_cluster], id: [clusterID], kb_id: [kb]}`; `{... parent_kwd: [name], kb_id: [kb]}` | compiled (nav) | REFUSED | `RemoveDoc` :1877; `UpsertDoc` :1027 |
| A54 | datasetnav.go:1256, :1472, :1838 | `cleanupEmptyCluster`; `maybeSplitCluster` :1340; `deleteNavDoc` :1812 | DeleteChunks (idx, kb) | `{id: [ids], kb_id: kb}` | compiled (nav) | **SERVED-EMPTY** (id list + kb_id passes `parseChunkCondition`) | `deleteNavDoc` runs after its navSearch (A55) returned ids; `cleanupEmptyCluster` after A53; so not reached on fork |
| A55 | datasetnav.go:1819 (navSearch) | `deleteNavDoc` :1812 | Search | `{type_kwd: ["nav_doc"], doc_id: [docID], kb_id: [kb]}` | compiled (nav) | REFUSED (three keys) | `RemoveDoc` :1851 (first engine call, so `removeNavLocked` fails on fork) ; `UpsertDoc` :1014 |
| A56 | datasetnav.go:1890 | `findClusterContainingDoc` :1881 | Search (KbIDs [kb], Limit 500) | `{type_kwd: "nav_cluster"}` | compiled (nav) | REFUSED (no `doc_id`) | `RemoveDoc` :1862 |
| A57 | datasetnav.go:1447, :1645, :1791, :1944 | `maybeSplitCluster`; `mergeClusterDescription` :1601; `appendDocToCluster` :1748; `removeDocFromCluster` :1917 | UpdateChunks | cond `navClusterCondition` `{type_kwd: [nav_doc, nav_cluster], id: [clusterID]}` or `navChildRehomeCondition` (:1194-1217); new values `parent_kwd`, `doc_ids_kwd`/`doc_count_int`, description/vector columns | compiled (nav) | REFUSED (new-value shape :654) | after the nav reads of A52/A53/A58 succeed; not reached |
| A58 | datasetnav.go:1353, :1382, :1606, :1749, :1922 (navSearch) | `maybeSplitCluster`, `mergeClusterDescription`, `appendDocToCluster`, `removeDocFromCluster` | Search | nav filters (`id` / `parent_kwd`) + `kb_id` | compiled (nav) | REFUSED | same |
| A59 | datasetnav.go:1528 | `maybeSplitCluster` | InsertChunks | nav_cluster rows | compiled (nav) | REFUSED | same |

Nav read routes (`ListClusters` :228, `ListChildren` :257, `searchNavForest` :316/:327/:503, `Search` :687 with `navScan` :758, `SummariesByDocIDs` :873) are covered in section D.

### A.6 Not an engine site, checked

`scheduler.go`, `restore_lease.go`, `wiki_dirty.go`, `dedup.go`, `topic_merge.go`, `wiki_merge.go`, `pool.go`, `event.go`, `dataset_log*.go`: no DocEngine call
(grep for `eng`, `engine.`, `Search(`, `Chunks(` returned only `engine.MessageQueue` types in `scheduler.go:214,225`, `service.go:125,158`).
`wiki_dirty.go` holds the callback `SetWikiDirtyCompiler` (the engine work is in section B). `restore_state.go:111-141`
`RebuildWikiContributionBaselines` builds `engineReader{eng}` and `newWikiContributionStore(eng)` and calls A3 (`:116`) and `PutMany` (A11); no production caller found.

## B. `internal/ingestion/task/knowledge_compiler_wiring.go`

Entry chain **DW** (dirty worker): `ingestion_service.go:543` `knowledge_compile.Provision` → `service.go:164` `go runWikiDirtyWorker` →
`claimWikiDirty` `wiki_dirty.go:210` → `processWikiDirty` `:241-280` → callback `compileDirtyWikiDocument` (`SetWikiDirtyCompiler` at
`knowledge_compiler_wiring.go:87`, an `init()` callback; CodeGraph does not follow it). A dirty row exists only after `MarkWikiDocumentDirty`
(producers in section C: `chunk.go:2305`, `wiki_refresh.go:271`, `document_parse.go:564`). Engine for every site below is
`kcWiringDeps.Engine`, set by `InitKnowledgeCompilerDeps(dao.DB, engine.Get())` at `server/bootstrap/agent.go:80` (`:78-81` stores it), i.e.
the `forkQdrantRouter`; `NewAgentServices` runs for standalone, api and ingestion server types (`cmd/ragflow_server.go:628-664`). No fork-profile
gate in the file (grep `fork` over the file: no production hit).
Entry chain **CP** (compiler component deps): `kc.SetDepsResolver(newKnowledgeCompilerDepsResolver())` (`:84`) installs a resolver that builds
`kc.Deps{WikiPages: &kcWikiPageStore{docEngine: kcWiringDeps.Engine}, WikiMapVersions: mapStore}` (`:871-880`); `kc.ResolveDeps` is called by
the compiler component (`wiki/wiki.go:1331,1336,1400,1418`, `wiki/wiki_map_cache.go:51,86,147`) and by `refreshWikiProductVectors` (`consumer.go:1356`, embedder only).
`NewKnowledgeCompilerComponent("Compiler", ...)` is built in this file at `:246` (dirty path); other pipeline callers of the component were not
enumerated (see Not covered).

| # | SITE | ENCLOSING FUNC | METHOD | INDEX / DATASET | FILTER / CONDITION KEYS | ROWS | BOUNDED VERDICT today | HOW REACHED |
|---|---|---|---|---|---|---|---|---|
| B1 | knowledge_compiler_wiring.go:368 | `loadActiveSourceChunks` :361 | Search (Offset/Limit 1000; fields `id, doc_id, docnm_kwd, content_with_weight, available_int, compile_kwd`) | `ragflow_<tenant>` / `[dataset]` | `{doc_id: [docID], available_int: 1}` | **source** (client keeps rows with empty `compile_kwd`, :387-389) | REFUSED: two keys, second is not `kb_id` (`searchFilter` :359-363; :400-403). This is a source-row `{doc_id}` read; with `{doc_id}` alone it would be SERVED. | `compileDirtyWikiDocument` :230 (reached after the document, template ids and dataset were loaded and the document has templates); chain DW |
| B2 | :473 | `replaceLockedDirtyWikiProducts` :459 | Search (Limit 10000) | `ragflow_<tenant>` / `[dataset]` | `{doc_id: [docID], type_kwd: ["wiki_page","wiki_section"], available_int: 0}` | compiled (document-level wiki rows) | REFUSED (three keys) | `replaceDirtyWikiProducts` :420 (inside a DB transaction, :422-447) ← `compileDirtyWikiDocument` :212, :223, :235, :273 (:212 doc not in dataset or disabled; :223 no template ids; :235 no source chunks; :273 normal finish). A call with `fullReplace=true` and nil rows (:212, :223, :235) therefore reaches B2 without B1 succeeding. Chain DW. |
| B3 | :534 | `replaceLockedDirtyWikiProducts` | InsertChunks | `indexName` / `request.DatasetID` | compiled rows from the component (`wikiCompiledRows`, :402) | compiled | REFUSED (`InsertChunks` :87-89); only when `len(rows) > 0` (:531) | same, after B2 (B2 refuses first) |
| B4 | :614 | `replaceLockedDirtyWikiProducts` | DeleteChunks | `indexName` / dataset | `{id: [staleIDs], kb_id}` | compiled | **SERVED-EMPTY** (id list + kb_id) | only when B2 succeeded; not reached on fork |
| B5 | :639 | `clearWikiActiveStates` :638 | DeleteChunks | `ragflow_<tenant>` / dataset | `{kb_id, type_kwd: "wiki_map_active", available_int: 0, source_doc_ids: [docID]}` | compiled (MAP active state) | REFUSED (`type_kwd` key :253) | `replaceLockedDirtyWikiProducts` :627 (only `fullReplace`), after B2 |
| B6 | :714 → wiki_map_store.go:94 (A15) via `putWikiActiveStates` :699 | `putWikiActiveStates` | `PutWikiMapActiveState` → ChunkStoreExists (A16) + InsertChunks | `ragflow_<tenant>` / dataset | row keys as A15 | compiled | A16 SERVED, A15 REFUSED | `replaceLockedDirtyWikiProducts` :631 (only when `len(activeStates) > 0`), after B2 |
| B7 | :1206 | `kcWikiPageStore.FindSimilarPages` :1175 | Search with dense `MatchExprs` (Limit k) | `ragflow_<tenant>` / `[dataset]` | `{type_kwd: "wiki_page", available_int: 1}` | compiled (dataset-level pages) | REFUSED (`MatchExprs` :389-391) | `wiki.go:1336` ← component `Invoke` from `compileDirtyWikiDocument` :246-250 (chain DW) and any other component invocation (chain CP) |
| B8 | :1252 | `kcWikiPageStore.GetPageBySlug` :1236 | Search (Limit 1) | same | `{type_kwd: "wiki_page", available_int: 1, slug_kwd: slug}` | compiled | REFUSED (no `doc_id`) | `wiki.go:1331`, `:1400` (chain CP) |
| B9 | :1276 | `kcWikiPageStore.FindPagesBySourceChunks` :1260 | Search (Limit k) | same | `{type_kwd: "wiki_page", available_int: 0, source_chunk_ids: [chunkIDs]}` | compiled (document-level pages) | REFUSED (no `doc_id`) | `wiki.go:1418` (type-asserted `WikiPageCooccurrenceStore`; chain CP) |
| B10 | :871 → wiki_map_store.go:187, :259 (A18, A19) and :52 (A14) | `newKnowledgeCompilerDepsResolver` closure :830 | via `WikiMapVersions` | `ragflow_<tenant>` / dataset | as A14/A18/A19 | compiled | REFUSED (reads) / REFUSED (writes) | `wiki_map_cache.go:51-52` (`GetWikiMapActiveState`), `:86` (`GetWikiMapVersions`), `:147` (`PutWikiMapVersions`); chain CP |

Dirty-compile order on a fork dataset (READ): `compileDirtyWikiDocument` reads MySQL only until `loadActiveSourceChunks` (B1); if the document is not in
the dataset or is disabled (`:212`), or has no template ids (`:223`), `replaceDirtyWikiProducts(..., fullReplace=true)` runs B2 first; B2 is refused, the transaction rolls back and
`processWikiDirty` returns the row to `pending` (`wiki_dirty.go:268-278`). On the source-chunk-less branch (`:235`) the same holds. The unbound-loop note (N1 of the prior enumeration) is unchanged.
`recordWikiStagingVersions` / `recordWikiStagingRemovals` (`:1395`, `:1426`) and `recordDatasetArtifact*` (`:137-175`) read no engine rows (DB / version code; grep for engine verbs in those ranges: none).

## C. Document service passes (production code)

Engine for the document service: `s.docEngine` (`DocumentService`), the router in the lab (`engine.Get()` injected at service construction; not re-read per site).
Rows of a fork-profile dataset live in the bounded fork store only today; "compiled" below means the rows a compile writes, none of which exist there because every compile write is refused (section A, B).
Re-parse entry chain **RP**: handler/ingest → `StartParseDocuments` `document_parse.go:138` (rerun at `:181`) → `clearParseResults` `:441`; callers of `StartParseDocuments`: `document_ingest.go:251` (`Ingest`), `sync_document.go:191`, `:292`, `:475`. Delete-only chain: `document_ingest.go:303` → `clearDocumentParseResults` `:395` → `clearParseResults`.
Delete chain **DD**: `handler/document.go:433` `DeleteDocument` → `document_crud.go:217` → `deleteDocumentFull` `:362` (`:236`); `handler/document.go:505` `DeleteDocuments` `:248` → `deleteDocumentFull` `:331` (and `DeleteDocumentsForRestore` `:258`); `sync_prune_service.go:62` `deleter.DeleteDocument`; `RemoveDocumentKeepFile` `:438` ← `file/file.go:36`, `document/file2document.go:242`.

### C.1 `clearParseResults` (`document_parse.go:441-540`), in call order

| # | SITE | ENCLOSING FUNC | METHOD | INDEX / DATASET | FILTER / CONDITION KEYS | ROWS | BOUNDED VERDICT today | HOW REACHED |
|---|---|---|---|---|---|---|---|---|
| C1 | document_parse.go:510 | `clearParseResults` | ChunkStoreExists | `ragflow_<tenant>` / doc.KbID | none | n/a | SERVED (`:126-131`; true whenever the tenant collection exists, whatever the dataset) | RP |
| C2 | knowledge_compile_status.go:74 (`VisitChunkGroups` => `Search` pages, `engine/group.go:56-83`) | `documentKnowledgeCompileTypes` :67, called at `document_parse.go:521` | Search via `VisitChunkGroups` (DatasetID = dataset) | `ragflow_<tenant>` / dataset | `{doc_id: [docID]}` + `kb_id: [dataset]` added by the helper; Fields `compile_kwd, compilation_template_kind_kwd, type_kwd`; `RequireAnyField` applies to ES/OpenSearch only | both: every row of the document comes back, client keeps only rows with a compile kind (`knowledge_compile_status.go:84-108`) | **SERVED** (`searchFilter` `{doc_id, kb_id}`); result: no row carries a compile kind in the fork store => empty variant list => the cleanup event is skipped with a warning (`document_parse.go:525-526`). | RP; also `deleteDocumentFull` `document_crud.go:401`, `RemoveDocumentKeepFile` `:453` (DD) |
| C3 | wiki_refresh.go:167 | `loadDocumentRowIDs` :162 (via `deleteDocumentRows` :200; `deleteDocumentCompiledChunks` :248) | Search (KbIDs [dataset], IncludeUnavailable, Offset/Limit 1000) | same | `{doc_id: [docID]}` (one key) | both (client keeps rows where `isCompiledChunkRow`) | **SERVED**; returns every row of the document, client keeps compiled ones; none in the fork store => no ids => returns nil | `clearParseResults` `document_parse.go:530` and the final pass `:549` (RP) |
| C4 | wiki_refresh.go:220 | `deleteDocumentRows` | DeleteChunks | same | `{id: [<=1000 ids], kb_id}` | per `keep` | **SERVED** (id list + `kb_id`); only reached when C3/C6 returned ids | same |
| C5 | wiki_refresh.go:259 | `deleteDocumentGeneratedChunks` :254 | DeleteChunks | same | `{doc_id: <string>, kb_id, available_int: 0}` | both: every `available_int = 0` row of the document in the fork store (compiled staging rows, but also hidden source rows such as the TOC row and disabled parents, which the client selection does not filter) | **SERVED** (`doc_id` string + `kb_id` + `available_int` is accepted with `doc_id`; `parseChunkCondition` cases `:188-231`); deletes by `available_int < 1` and verifies | `clearParseResults` `document_parse.go:533` (RP) |
| C6 | document_parse.go:1057 | `deleteDocumentChunkImages` :1045 | Search (KbIDs [dataset], Offset/Limit 1000; fields `id, img_id, compile_kwd`) | same | `{doc_id: <string>}` | source (client skips rows with `compile_kwd`) | **SERVED** | `clearParseResults` `:536` (RP) |
| C7 | wiki_refresh.go:167, :220 | `deleteSourceChunks` :237 → `deleteDocumentRows` | Search + DeleteChunks | same | `{doc_id: [docID]}` then `{id: [..], kb_id}` | source (`isSourceChunkRow`: no `compile_kwd`) | **SERVED**: removes the document's source rows in the fork store | `clearParseResults` `:539` (RP) |
| C8 | wiki_refresh.go:167, :220 | `deleteDocumentCompiledChunks` (second, final pass) | as C3/C4 | same | as C3/C4 | per `isCompiledChunkRow` | **SERVED**; nothing compiled to find in the fork store | `clearParseResults` `:549` (RP) |

The pass order is: ChunkStoreExists (C1) → `documentKnowledgeCompileTypes` (C2) → `publishDocumentCleanup` (MySQL backlog) → compiled rows (C3/C4) → generated rows (C5) → images (C6) → source rows (C7) → dirty-bump 2 (MySQL) → compiled rows again (C8). The fork `Guard.Purge` runs before all of them (C.4 below).

### C.2 Document delete (`document_crud.go`)

| # | SITE | ENCLOSING FUNC | METHOD | INDEX / DATASET | FILTER / CONDITION KEYS | ROWS | BOUNDED VERDICT today | HOW REACHED |
|---|---|---|---|---|---|---|---|---|
| C9 | knowledge_compile_status.go:74 | `documentKnowledgeCompileTypes` | as C2 | `ragflow_<tenant>` / dataset | as C2 | both | SERVED (empty variants in effect) | `deleteDocumentFull` `document_crud.go:401` ; `RemoveDocumentKeepFile` `:453` (DD) |
| C10 | document_crud.go:675 | `sweepDocumentChunks` (`:673-688`; called by `deleteDocEngineData` `:629` twice, `:637` and `:644` (before and after the second dirty bump)) | DeleteChunks | `ragflow_<tenant>` / kbID | `{doc_id: <string>}` (no `kb_id`) | both: every row whose `doc_id` is this document id | **SERVED** (`doc_id` string only; `parseChunkCondition` case `doc_id` `:192-207`); rows whose `doc_id` is a different namespace are NOT matched: `wiki_contribution:<doc>` (A.2), `wiki_map_active:<doc>` (A.3), `wiki_map_cache:<doc>` (`wiki_map_store.go:295-297`), and dataset-level rows (`doc_id = <dataset id>`, `consumer.go:1233`) | `deleteDocEngineData` ← `deleteDocumentFull` `:405`, `RemoveDocumentKeepFile` `:480` (DD) |
| C11 | document_crud.go:680 | `sweepDocumentChunks` retry | DeleteChunks | same | same | same | SERVED | same |

### C.3 Availability toggle (`wiki_refresh.go:41-130`)

| # | SITE | ENCLOSING FUNC | METHOD | INDEX / DATASET | FILTER / CONDITION KEYS | ROWS | BOUNDED VERDICT today | HOW REACHED |
|---|---|---|---|---|---|---|---|---|
| C12 | wiki_refresh.go:75 | `loadAvailabilityToggleChunkIDs` :72 | Search (KbIDs [dataset], Offset/Limit 1000; fields `id, compile_kwd, type_kwd, toc_kwd`) | `ragflow_<tenant>` / dataset | `{doc_id: [docID]}` (one key) | both: source rows and any final compiled rows (client drops nav, TOC, wiki, unknown-kwd rows, `:90-107`) | **SERVED** | `updateDocumentChunkAvailability` :41 ← `BatchUpdateDocumentStatus` `document_dataset_update.go:141`; `revertStatusToggle` `:251`; `updateDocumentStatusOnly` `document_parse.go:1136` ← `document_dataset_update.go:559` and the fork PATCH `fork_document_update.go:210` |
| C13 | wiki_refresh.go:52 | `updateDocumentChunkAvailability` | UpdateChunks | same | cond `{id: [<=1000 ids]}`; new value `{available_int: n}` | both (the ids C12 kept) | **SERVED** (`UpdateChunks` `{id}` + `{available_int}` shape, `docengine.go:606-`; also `parseChunkCondition` shapeAvailability accepts an id list) | same |

### C.4 Fork guard purge (`forkrun/purge.go`), reached through `clearParseResults` (`document_parse.go:491`), the fork PATCH `forkPatchEffects.Reset` (`fork_document_update.go:396-421`, `e.guard.Purge()` at `:405`), `RemoveDocumentKeepFile` (`document_crud.go:465`), `deleteDocumentFull` (`:384`), user delete (`user_delete.go:230`)

`Guard.Purge` (`purge.go:610-617`) calls `EnginePurger.PurgeDocument` (`:89`) → `purgeDocumentAt` (`:139`) for each fork-profile document the guard holds (a dataset without a fork profile gets a no-op guard, `purge.go:599-606`). `Reset` itself makes no other engine call (`resetForkDocument` is DB only).

| # | SITE | ENCLOSING FUNC | METHOD | INDEX / DATASET | FILTER / CONDITION KEYS | ROWS | BOUNDED VERDICT today | HOW REACHED |
|---|---|---|---|---|---|---|---|---|
| C14 | purge.go:149 | `purgeDocumentAt` | ChunkStoreExists | `ragflow_<tenant>` / kbID | none | n/a | SERVED | `Guard.Purge` |
| C15 | purge.go:323 | `imageRefs` :322 | Search (KbIDs [kbID], IncludeUnavailable, Limit 1<<30) | same | `{doc_id: <string>}`; fields `img_id, display_img_id` | source | SERVED | `purgeDocumentAt` :153 |
| C16 | purge.go:191 | `purgeDocumentAt` | DeleteChunks | same | `{doc_id: <string>}` | both (every row with this `doc_id`) | SERVED | `purgeDocumentAt` |
| C17 | purge.go:307 | `detachUnderMutex` :296 | `DetachDocumentOwner(index, kbID, docID)` (optional interface, `fork_qdrant_router.go` `forkOnly`) | same | n/a (derived visual-graph rows) | source-derived | SERVED for fork datasets only (router `forkOnly`) | `purgeDocumentAt` :200-204 |
| C18 | purge.go:210 | `purgeDocumentAt` | `DeleteMetadata({id: docID}, tenantID)` | tenant metadata store | n/a | metadata | not a chunk-store call (metadata store, kind-neutral) | `purgeDocumentAt` |

The vision-store calls of the purge (`VisionDocumentImageIDs`, `DeleteVisionDocumentPoints`, `SetVisionDocAvailability` `purge.go:347`, `DeleteDatasetLegacyVision` `:367`, `DropDatasetVisionCollections` `:387`) go through `VisionStore()` (`fork_qdrant_router.go`), not DocEngine chunk verbs, and are not tabulated.

### C.5 Dataset delete (`service/dataset/crud.go`, `deleteDataset` :574; handler `handler/dataset.go:832` `DeleteDatasets` → `DeleteDatasets` `crud.go:452`)

| # | SITE | ENCLOSING FUNC | METHOD | INDEX / DATASET | FILTER / CONDITION KEYS | ROWS | BOUNDED VERDICT today | HOW REACHED |
|---|---|---|---|---|---|---|---|---|
| C19 | crud.go:1262 | `deleteDatasetEngineData` :1256 (called `:660`, only when the dataset has documents) | DeleteChunks | `ragflow_<tenant>` / kb.ID | `{doc_id: [docIDs]}` (list) | both | **SERVED** for a fork-profile dataset (`doc_id` list; `parseChunkCondition` case `doc_id` `:192-207`); rows with another `doc_id` namespace (see C10) and dataset-level rows are not matched | `deleteDataset` :660 |
| C20 | crud.go:684 | `deleteDataset` | DropChunkStore | same | none | n/a | **not called** for a fork-profile dataset: guarded by `upstreamStore := forkProfile == nil && type == "qdrant"` (`:682`) | `deleteDataset` |
| C21 | crud.go:881 | `dropUpstreamStoreAfterDelete` :878, called `:840` | DropChunkStore | same | none | n/a | not called for a fork-profile dataset (same `upstreamStore` guard, `:839-841`) | `deleteDataset` |

Other dataset-delete engine work (no chunk-store verbs): `DeleteDatasetLegacyVision` `:667`, `WipeVisualGraph` `:673`, `:920`, `DropDatasetVisionCollections` `:862` (vision / visual-graph rows, fork profile only).

### C.6 Admin user delete (`admin/handler.go:336` `DeleteUser` → `admin/service.go:302` → `UserDeletionService.DeleteTx` `user_delete.go:153` → `preStage` `:209` → `preStageExternal` `:229`; external cleanup `CleanupUserExternal` `:267`)

| # | SITE | ENCLOSING FUNC | METHOD | INDEX / DATASET | FILTER / CONDITION KEYS | ROWS | BOUNDED VERDICT today | HOW REACHED |
|---|---|---|---|---|---|---|---|---|
| C22 | user_delete.go:246 | `preStageExternal` (qdrant branch :245) | DropChunkStore per dataset | `IndexName(tenant)` / dataset.ID | none; fork dataset => `DeleteChunks({kb_id})` | both: every row of the dataset in the fork store | **SERVED** (`DropChunkStore` `:669-675`, `{kb_id}` alone is a valid dataset-wide delete `:248-254`) | `DeleteTx` → `preStage` |
| C23 | user_delete.go:671 | `dropDatasetStoresAfterDelete` :667 (called from `CleanupUserExternal` `:275-276`, qdrant only) | DropChunkStore per dataset | same | none | n/a | after the commit the profile rows are gone, so the router sends every dataset to the **upstream** ChunkStore (comment `:657-665`); a dataset collection that exists there is dropped | `CleanupUserExternal` |
| C24 | user_delete.go:580 | `deleteExternalData` :439 (documents of datasets that survive) | ChunkStoreExists | `IndexName(tenant)` / kbID | none | n/a | SERVED | `CleanupUserExternal` :270 |
| C25 | user_delete.go:587 | `deleteExternalData` | DeleteChunks | same | `{doc_id: [<=1000 ids]}` | both | **SERVED** | same |
| C26 | user_delete.go:556, :563 | `deleteExternalData` (non-owned dataset branch) | ChunkStoreExists, DeleteChunks `{kb_id}` | same | `{kb_id}` | both | executed only when `docEngine.GetType() != "qdrant"` (`:553-555` `continue`); not executed on the lab engine | same |
| C27 | user_delete.go:537-545, :702, :708 | `deleteExternalData`; `dropUserChunkStore` :697 | DropChunkStore (owned datasets, memories) | same | none | n/a | on qdrant `:537` skips the dataset call; memory drops are not dataset rows | same |

### C.7 Other document-service engine sites seen (outside the RC-650 compile path, listed so the sweep is complete)

| # | SITE | ENCLOSING FUNC | METHOD | FILTER / CONDITION KEYS | ROWS | BOUNDED VERDICT today | HOW REACHED |
|---|---|---|---|---|---|---|---|
| C28 | document_dataset_update.go:1183 | rename (`updateDocumentName`-style helper, `:1160-1190`) | UpdateChunks `{doc_id}` with `{docnm_kwd, title_tks, title_sm_tks}` | source | REFUSED (new-value shape `docengine.go:654`); fork datasets rename through their own probe (`DocumentChunksIndexed`, not read here) | document PATCH (name change); UNSURE: enclosing function name not read |
| C29 | document_dataset_update.go:1175 | same | ChunkStoreExists (only for ES/OpenSearch) | n/a | not executed on qdrant (`:1174`) | same |
| C30 | document_artifact.go:166 | `imageDocumentID` :151 | Search (Limit 1) `{img_id}` or `{img_id, doc_id}` | source | REFUSED (two keys without `kb_id`, or no `doc_id`) | image routes `GetDocumentImage` :45, `GetDocumentImageForDocument` :69, `GetDocumentThumbnail` :116 |

## D. Read routes that can reach a dataset's compiled rows

Fork-dataset reach rule: the engine router sends a fork-profile dataset's Search/GetChunk to the bounded engine (`fork_qdrant_router.go:221-257`); `RefuseDatasetFeature` (`:469`) refuses upstream datasets only, so a fork dataset passes every feature gate and meets the bounded `Search` rules (`docengine.go:389-416`). Name-level fork guards exist only on: `RetrievalService` (`nlp/retrieval.go:59-76`, `ErrForkRetrieval`), chat pipeline (`chat_pipeline.go:91-110, :424-433`, `ErrForkChat`), `bot_completion.go:323-326`, `SearchDatasets` (`service/dataset/search.go:148-162`: all-fork => forkretrieval route, mixed => `ErrForkMixedRetrieval`), dify retrieval handler (`handler/dify_retrieval_handler.go:165-171`). None of the files below `datasetartifact/`, `datasetnav.go`, `agentic_rag/compiled_*` carries a fork-by-name guard (grep for `forkprofile|ForkGuard|ErrFork` in those files: no hits).
Verdict key: REFUSED-ENGINE = the bounded engine refuses the request shape (error returned to the caller); SERVED = answered (empty for compiled rows).

### D.1 `service/datasetartifact/` (handler `handler/dataset_artifact.go`, permission check `:74`, no fork guard)

All reads go through `searchCompiled` / `searchCompiledWithMatch` (`service.go:82-116`, filter = caller filter + `kb_id:[dataset]`, KbIDs `[dataset]`, index `ragflow_<tenant>`), `walkCompiled` (`:138`, `engine.WalkRows` => Search pages) or `VisitChunkGroups` (`:1005, :1139, :1451, :1807`; `structure_graph.go:108`). Engine = `compiledSearchEngine()` `:117` = injected `s.docEngine` else `engine.Get()`; production `NewDatasetArtifactService()` injects none, so `engine.Get()`.

| # | SITE | FUNC | METHOD | FILTER KEYS (+ kb_id) | ROWS | BOUNDED VERDICT for a fork dataset | HOW REACHED |
|---|---|---|---|---|---|---|---|
| D1 | service.go:194 | `HasWiki` | Search via searchCompiled | `type_kwd`, kb_id | compiled | REFUSED-ENGINE (`searchFilter` accepts only doc_id/kb_id) | artifact handler; availability probes |
| D2 | service.go:203-210 (`:1099` `hasReadableSourceGroup`) | `HasWikiWithSourceAccess` | VisitChunkGroups | `type_kwd`, `available_int`, kb_id | compiled | REFUSED-ENGINE | handler |
| D3 | service.go:215 | `HasSkill` | Search | `compile_kwd`, kb_id | compiled | REFUSED-ENGINE | handler |
| D4 | service.go:224 | `HasSkillWithSourceAccess` | VisitChunkGroups | `compile_kwd`, kb_id | compiled | REFUSED-ENGINE | handler |
| D5 | service.go:270, :287, :337 | `ListWikiPages`, `ListWikiPagesWithSourceAccess` | Search (offset paged, OrderBy) | `type_kwd`, `available_int`, optional `or`, `topic_kwd` | compiled | REFUSED-ENGINE (also OrderBy refused `:389-391`) | handler |
| D6 | service.go:449 | `GetWikiPage` | Search | `type_kwd`, `slug_kwd`, `available_int` | compiled | REFUSED-ENGINE | handler |
| D7 | service.go:493 | `loadWikiPageBody` | GetChunk (id, [dataset]) | n/a | compiled | SERVED-EMPTY (router `GetChunk` `:240`; absent point => nil); only reached after D6 found a row, so unreachable for fork | via GetWikiPage |
| D8 | service.go:521, :557 | `UpdateWikiPage` | Search then UpdateChunks `{id, kb_id}` | `type_kwd`, `slug_kwd`, `available_int`; update value = page fields | compiled | Search REFUSED-ENGINE first | handler PUT |
| D9 | service.go:665 | `wikiPageRows` (`CurrentWikiPages`, `ExistingWikiPages`) | Search + OrderBy id | `type_kwd`, `slug_kwd`, `available_int` | compiled | REFUSED-ENGINE | version restore, `wikiPageCommit` |
| D10 | service.go:736 | `AllWikiPageStates` | WalkRows | `type_kwd`, `available_int` | compiled | REFUSED-ENGINE | restore |
| D11 | service.go:784 | `DeleteWikiPages` | DeleteChunks `{id:[..], kb_id}` (engine.Get() direct) | ids | compiled | SERVED (SERVED-EMPTY when ids absent) | restore / wiki delete |
| D12 | service.go:946, :963 | `RestoreWikiPage` | UpdateChunks `{id, kb_id}` / InsertChunks | page fields | compiled | UpdateChunks REFUSED (new-value shape); InsertChunks REFUSED (`:84-89`) | restore |
| D13 | service.go:1005, :1064, :1139, :1194 | `ListWikiTopics*`, `SearchWikiTopicsWithSourceAccess`, `wikiTopicsWithKeywordPages` | VisitChunkGroups / WalkRows | `type_kwd`, `available_int`, `or` | compiled | REFUSED-ENGINE | handler |
| D14 | service.go:1291, :1295, :1344, :1396 | `GetWikiGraph` | Search (counts; MatchExprs on entity keyword search `:1344`) | `knowledge_graph_kwd`/entity-relation filters | compiled | REFUSED-ENGINE (filter shape; MatchExprs refused) | handler |
| D15 | service.go:1451 | `GetWikiAlteration` | VisitChunkGroups | `type_kwd`, `available_int` | compiled | REFUSED-ENGINE | handler |
| D16 | service.go:1684, :1698 | `DeleteDocumentGraph` | Search then DeleteChunks `{id, kb_id}` | `doc_id:[doc]`, `compiled_graph_kwd` | compiled | Search REFUSED-ENGINE (two non-kb keys) | handler |
| D17 | service.go:1709-1760 (`ListNavClusters`, `ListNavChildren`) | delegate to nav service | see D.2 | | | see D.2 | handler |
| D18 | service.go:1751, :1783 | `GetSkillTree`, `GetSkillPage` | Search | `compile_kwd`, `kwd` | compiled | REFUSED-ENGINE | handler |
| D19 | service.go:1807 | `SkillSourceDocGroups` | VisitChunkGroups | `compile_kwd`, `kwd` | compiled | REFUSED-ENGINE | handler |
| D20 | service.go:1845, :1859 | `DeleteSkills` | Search then DeleteChunks `{id, kb_id}` | `compile_kwd` | compiled | Search REFUSED-ENGINE | handler |
| D21 | service.go:1981 (`graphRowSearch` structure_graph.go:81) | `ListDocumentStructureClaims` | Search | `doc_id`, `entity_type_kwd`, optional `compilation_template_ids`, `source_chunk_ids`, + kb_id | compiled | REFUSED-ENGINE | handler |
| D22 | structure_graph.go:512, :519, :606, :746, :965, :974, :1342, :1377 (MatchExprs), :1441, :1489, :1526 | structure graph builders | Search via `graphRowSearch` | `knowledge_graph_kwd`, `entity_type_kwd`, `doc_id`, ... + kb_id | compiled | REFUSED-ENGINE | `ListStructures` handler `handler/dataset_artifact.go:514-540` |
| D23 | structure_graph.go:781, :885, :980, :108 | `visitGraphTemplateGroups` | VisitChunkGroups (`engine.Get()`) | `doc_id`, `knowledge_graph_kwd`, ... | compiled | REFUSED-ENGINE | same |

Service line:ranges for functions come from `rtk proxy grep '^func '` on service.go in this session; per-call filter keys for D14, D21-D23 were sampled (not every filter line read).

### D.2 Navigation reads (`service/nlp/datasetnav.go`; `NavService` installed `server/bootstrap/agent.go:90-93`)

Engine: `s.docEngine()` `:160` = `s.engine` else `engine.Get()`. Every nav read goes through `navSearch` with a `type_kwd` filter plus `kb_id`: `ListClusters` :228, `ListChildren` :257, `searchNavForest` :316, `Search` :687, `navScan` :758, `SummariesByDocIDs` :873. For a fork dataset all are REFUSED-ENGINE (`searchFilter`). `datasetnav.go:293` calls `RefuseDatasetFeature`, which passes fork datasets. Entry points: `service/datasetartifact` (D17), agent tools (`agent/tool/dataset_navigation.go:207, :234`), `agentic_rag/tool_navigate_structure.go`.

### D.3 `internal/agentic_rag/` (the file is `internal/agentic_rag/compiled_serve.go`, not under `service/`)

Engine: `engine.Get()` in every site (`compiled_serve.go:fetchCompiledProducts`, `compiled_evidence.go:searchClaimRows`, `datasetsHaveClaims`), or the `de` parameter of `toolsForRun`/`datasetsHaveCompiledKnowledge` supplied by the caller. No fork guard in these files.

| # | SITE | FUNC | FILTER KEYS (+ KbIDs) | ROWS | BOUNDED VERDICT for a fork dataset | HOW REACHED |
|---|---|---|---|---|---|---|
| D24 | compiled_knowledge.go:74 | `datasetsHaveCompiledKnowledge` | `exists:compile_kwd`, IncludeUnavailable, `id` only | compiled | REFUSED-ENGINE; error swallowed => returns false (tools left undeclared) `:78-88` | `toolsForRun` (agentic run) |
| D25 | compiled_knowledge.go:134 | `datasetsHaveClaims` | `entity_type_kwd` | compiled | REFUSED-ENGINE; error swallowed => false | agentic run |
| D26 | compiled_serve.go:163 | `fetchCompiledProducts` | `exists:compile_kwd`, `source_chunk_ids`, opt. `compile_kwd`, `entity_type_kwd` | compiled | REFUSED-ENGINE; error => nil rows (debug log) | answer path rendering |
| D27 | compiled_evidence.go:297 | claim lookup | `entity_type_kwd`, `scope_kwd`, `source_chunk_ids`, opt. `doc_id` | compiled | REFUSED-ENGINE; error => nil | agentic evidence |
| D28 | compiled_evidence.go:576 | `searchClaimRows` (KNN leg; request built by caller) | claim filter + vector | compiled | REFUSED-ENGINE (vector/MatchExprs); error returned to leg, "no extra claims" | agentic evidence |
| D29 | tool_navigate_structure.go:212, :769 | navigate-structure tool | built request (`req`) | compiled | UNSURE: filter not read; expected REFUSED-ENGINE | agent tool |
| D30 | bm25_service.go:134, grep_service.go:192, kg_service.go:410, :454, :536 | agentic bm25/grep/kg | not read | unknown | UNSURE. `tool_graph_explore.go:157` calls `RefuseDatasetFeature(FeatureGraphSearch)`, which passes a fork dataset | agent tools |

### D.4 Retrieval routes

| # | ROUTE | FORK DATASET TODAY |
|---|---|---|
| D31 | `service/dataset/search.go:148-162` `SearchDatasets` | all-fork: served by the fork route (`forkretrieval.Retriever`), refused `ErrForkRetrieval` when query workers are off; mixed: `ErrForkMixedRetrieval`. Engine not called. |
| D32 | `service/nlp/retrieval.go` `RetrievalService` (guard `:59-76`; engine Searches `:931, :951, :998, :1034, :1154, :1266, :1584`) | refused by name `ErrForkRetrieval` before any model call, when guard installed (`NewRetrievalService` installs `forkprofile.Guard`). Tests override the guard only. |
| D33 | `service/chat_pipeline.go:424-433` (guard), `:1688, :1692` (`RefuseDatasetFeature` KG, text-to-SQL) | chat over fork datasets refused by name `ErrForkChat`; the feature gates are behind it |
| D34 | `forkquery/` (`route/`, `retrieval/adapter.go`, `worker/`) | grep for `engine.`/`DocEngine` in `forkquery`: no chunk-store verbs found by the symbol sweep; it serves fork datasets through its own query workers, not the DocEngine. `adapter.go:23, :125` answers `ErrForkRetrieval` when workers are off. Not read in depth: UNSURE whether the worker reads the compiled rows it serves (`IncludeCompilation` request field `adapter.go:60`). |
| D35 | `service/wikisearch/engine_service.go:55, :86-110` (`QueryPages`; gate `:76`) | gate passes fork datasets; Search then REFUSED-ENGINE (field set / MatchExprs); the error is returned, not emptied |
| D36 | `handler/dify_retrieval_handler.go:171, :297` | forkScope classification => fork route; the `RefuseDatasetFeature` call at :297 is behind it |
| D37 | `service/agentic_reference.go`, `service/skill_search.go`, `handler/skill_search.go`, `service/graph/*`, `service/chunk/*` | listed by the verb sweep; not read for this audit (UNSURE reach) |

## E. Engine injection points

| # | SITE | CONSUMER | ENGINE VALUE PASSED |
|---|---|---|---|
| E1 | ingestor/server.go:118-119 | `--ingestor` `Deps{Engine}` | `engine.Get()` (the router in fork mode) |
| E2 | ingestion/ingestion_service.go:569-574 (`WithStorage(e.deps.Engine, e.deps.DB)` at :572; consumer built :547) | compile Consumer | `e.deps.Engine` = E1 |
| E3 | knowledge_compile/service.go:88-92 | reader (`:88`), writer (`:89`), contribution store (`:90`), `docEngine` (`:92`), `commitService` non-nil `:89` | the engine from E2, same value for all four |
| E4 | ingestion/ingestion_service.go:543 -> knowledge_compile/service.go:164 | `runWikiDirtyWorker` (provisioned on the same service); callback `compileDirtyWikiDocument` set by `init()` `knowledge_compiler_wiring.go:87` | engine via E5 (the callback does not use E2) |
| E5 | server/bootstrap/agent.go:80 `InitKnowledgeCompilerDeps(dao.DB, engine.Get())` (run by `NewAgentServices`, standalone / api / ingestion server types `cmd/ragflow_server.go:628-664`) | `kcWiringDeps.Engine` | `engine.Get()` |
| E6 | knowledge_compiler_wiring.go:84 `kc.SetDepsResolver`; :871, :878 | `kcWikiPageStore{docEngine: kcWiringDeps.Engine}`, wiki map store | E5 value |
| E7 | knowledge_compiler_wiring.go:368, :473, :534, :614, :639 | direct `kcWiringDeps.Engine` verbs in the wiring (rows B1-B5) | E5 value |
| E8 | server/bootstrap/agent.go:90-93 `nav.SetNavService` | `nlp.NavService` | `s.engine` if set else `engine.Get()` (`datasetnav.go:160-170`) |
| E9 | server/bootstrap/agent.go:94 `wikisearch.SetService(wikisearch.NewEngineService(engine.Get()))` | wiki search | `engine.Get()` |
| E10 | knowledge_compile/restore_state.go:111-120 | restore state | not re-read in this pass (UNSURE which value) |
| E11 | service/datasetartifact `NewDatasetArtifactService()` (no engine) | artifact reads and writes | per call `engine.Get()` (`service.go:117`); `NewWithEngine` is test-injected only |
| E12 | document service `s.docEngine`; dataset service; `UserDeletionService.backends()` `user_delete.go:189`; `forkrun` `EnginePurger` `purge.go:483` | section C | `engine.Get()` at construction (not re-verified per site) |
| E13 | agentic_rag, connector.go:1375, datasetartifact `DeleteWikiPages` and others | direct `engine.Get()` | the router |
| E14 | `service.NewMemoryService` | memory messages | not dataset rows |

Every injected value is the same process-wide router (`engine.Get()`); the bounded engine is reached only through it, by dataset.

## Counts

Rows per section: A 59 (A1-A59, written earlier; A.6 lists non-engine files), B 10 (B1-B10), C 30 (C1-C30), D 37 (D1-D37), E 14 (E1-E14). Verdict tally in C (engine verbs): SERVED 22, REFUSED 1 (C30), n/a or not executed 7.

## UNSURE sites

- A7 `SearchSimilar`: reachability (`candidates = nil` at :1135 before `Dedup`).
- A11 `PutMany`: no production caller found.
- C28: enclosing function name at `document_dataset_update.go:1183` not read.
- D29, D30, D37: request/filter shapes or callers not read.
- D34: whether `forkquery` workers read compiled rows.
- E10: engine value in `restore_state.go`.
- Pipeline callers of `NewKnowledgeCompilerComponent` outside the dirty path; interface callers outside the package (Serena not run).

## Not covered

- Serena `find_referencing_symbols` and method-value sweeps (not run; `.serena/project.yml` untouched).
- Test files; `vision_sidecar/`; `engine/*` internals except the bounded engine rules.
- `service/chunk/`, `service/graph/`, `service/memory*.go`, `syncer/connector/notion.go`, `agent/tool/akshare.go`, `service/file/file_commit.go`, `service/chat_session.go`, `service/dataset/update.go`, `embedding.go`, `fork_embedding_check.go`, `ingestion/service/doc_state.go`, `ingestion/task/pipeline_executor.go` (all in the verb sweep, not read here).
- Enterprise (`ee`) paths.

## Lead check (lab session 13m, 2026-12-13)

- Method-value sweep (lead, grep over production `internal/` for engine, reader, contribution and nav verbs used as
  values): two hits only. `consumer.go:630` (`load := c.reader.LoadDocProductsByDocs`) is covered by A3. `InsertFunc`
  (`ingestion/task/chunk_index_writer.go:35`) is built by `insertChunksForIngestion` / `insertFinalChunksForIngestion`
  (`pipeline_executor.go:158`, `:177`, wired `:290`) from `deps.Engine`. That file is in "Not covered": if shape X
  writes compile products through the pipeline executor, the design must add its insert sites.
- Spot-checked against HEAD: C19 (`crud.go:1256-1268`, `{doc_id: [...]}` delete), A3 (agrees with delta §3(d)).
- Known sites outside this table, from the delta: `service/chunk/chunk.go` `markWikiDirty` callers `:1427`, `:1740`,
  `:1875`, `:2275` (delta F45, RC-713).
- Counts in A and the C verdict tally are the agent's rough figures, not lead-recounted.
- `.serena/project.yml` md5 unchanged (`26876eb1f0c84ef9a0595b7e492d5eee`); Serena was not run.
