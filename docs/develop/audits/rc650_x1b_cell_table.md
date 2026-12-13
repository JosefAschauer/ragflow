# RC-650 X1b cell table: planted-row pins P1.3 and P1.6 (lead, 2026-12-13 session 13q)

Source: `rc650_fix_design_20261213.md` X1 page (P1.3, P1.6), `rc650_engine_site_table_20261213.md` rows A2, A12, A16, A25,
A28, A30, A36, A37, A54, B4, D7, D11 (their line numbers predate X1a), the X1a brief's binding on X1b
(`rc650_x1a_implementer_brief.md:89-92`) and Terra r1 on the X1a brief (F1). Every anchor below was read at spike
`c5ce6f8265` (X1a merged at `7b7b8f712d`).

## Facts every cell relies on (READ at `c5ce6f8265`)

- **Fork dataset.** A cell's dataset is fork kind only with its `ForkDatasetProfile` row and `forkmode.Set(true)`.
  Without them the router sends the call to the upstream store anyway and the view is indistinguishable from the router.
- **The profile is read per call.** `surfaceOfDataset` calls `forkprofile.Of` on every verb
  (`engine/fork_qdrant_router.go:107-121`); `forkprofile` has no cache. So compiled rows can be planted through the
  router itself while the dataset has no profile row (upstream surface: the dataset's ChunkStore collection), and the
  profile row inserted afterwards. The plant then does not depend on the view under test.
- **Collections.** Source (fork store): the tenant collection `ragflow_<tenant>`. Compile: the dataset collection
  `chunks_ragflow_<tenant>_<kb>` (`engine/qdrant/chunkstore.go:40`, `:57-68`). Tenant `u7it<run>`; each test uses its
  own kb id, so no two tests share a compile collection.
- **Decoy rule.** Each cell plants a source row in `ragflow_<tenant>` with the **same id** (or the same `doc_id`, for a
  read keyed by document) as the compiled row, and a different, recognisable content or variant. The bounded engine
  serves `{id, kb_id}` deletes, by-id reads and `{doc_id, kb_id}` searches, so a misrouted call meets the decoy.
  Source rows are planted with raw HTTP (the X4 pattern, `ingestion/task/fork_compile_qdrant_integration_test.go:104-139`),
  because the seam's bounded engine has no text-write fence (`engine/qdrant_integration.go:40-42`).
- **A misrouted write errors.** Without a fence the bounded `DeleteChunks` returns `ErrTextWriteFenced` after
  `parseChunkCondition` (`engine/qdrant/docengine.go:315-326`, `:56-63`). For the delete cells the mutant therefore turns
  the entry's error non-nil; the decoy is the control that the right collection was touched.
- **`GetChunk` reach.** `loadWikiPageContent` (`knowledge_compile/writer.go:590`) and `loadWikiPageBody`
  (`service/datasetartifact/service.go:495-505`) call `GetChunk` only when the searched row has no content.
  `types.WikiPageContent` reads `content_with_weight`, then `md_with_weight` (`engine/types/compilation.go:169-176`).
  The ChunkStore search projects `SelectFields` (`engine/qdrant/chunkstore_search.go:142`) and neither caller selects
  `md_with_weight`, while `GetChunk` returns the whole payload (`chunkstore.go:442`). A compiled row with its body only
  in `md_with_weight` therefore reaches `GetChunk`.
- **Injection reach per package.** `knowledge_compile` cannot reach E2 (`ingestion/service/ingestion_service.go:573`):
  its cells build `WithStorage`/the writer on `engine.CompileStore(router)` themselves and pin the view on real Qdrant;
  E2 stays pinned by P2 only (named limit). `service/nlp` reaches E8 (`datasetnav.go:160-169`) with `s.engine` nil and
  the router installed by `engine.InstallForIntegration`. `service/datasetartifact` reaches E11 (`compileEngine`,
  `service.go:129-132`) the same way, with `s.docEngine` nil. `ingestion/task` reaches E5 only through the real
  `InitKnowledgeCompilerDeps(db, router)` (`knowledge_compiler_wiring.go:85-89`); a test that assigns
  `kcWiringDeps.Engine` directly lets `e5-swap` survive.

## Cells

Pin ids: `TestRC650X1B<cell>_<Words>` (sub-cells as `t.Run`). "Plant C" = compiled row in the compile collection, "plant
S" = decoy source row in the tenant collection. Every cell also asserts that S is unchanged after the action (same
payload, still present).

| Cell | Package | Entry (HEAD) | Plant | Action | Assertion | Killing mutants |
|---|---|---|---|---|---|---|
| A2 | knowledge_compile | `engineReader.loadDocProductTypes` `reader.go:240` (site `:245`) | C: `doc_id=d`, `compile_kwd` of variant V1, non-empty content. S: same `doc_id=d`, `compile_kwd` of a different variant V2 | `loadDocProductTypes(tenant, kb, [d])` on `engineReader{CompileStore(router)}` | `out[d]` holds exactly V1 | `kc-view-search` |
| A12 | knowledge_compile | `engineWikiContributionStore.Delete` `wiki_contribution.go:244` (site `:245`) | C and S both with id `wikiContributionStateID(kb, d)` | `Delete(tenant, kb, d)` on the store built on the view | nil error; C gone; S present | `kc-view-delete` |
| A16 | knowledge_compile | `wikiMapVersionStore.PutWikiMapActiveState` `wiki_map_store.go:73`, `ensureInfinityChunkStore` `:118` (site `:123`) | S only (the tenant collection exists); **no** compile collection | `PutWikiMapActiveState` on `NewWikiMapVersionStoreWithVectorSizeResolver(db, view, size 2)` | nil error; compile collection exists at size 2 and holds the active-state row; S unchanged | `kc-view-exists` (the router answers true from the tenant collection, the create is skipped, the vector-less insert fails `ErrStoreMissing`) |
| A25 | knowledge_compile | `engineWriter.loadWikiPageContent` `writer.go:532` (site `:590`) | C: a `wiki_page` row, `available_int=1`, `page_type_kwd=T` (or `compile_kwd=wiki` with `entity_type_kwd`), `slug_kwd=T/<slug>`, body B1 in `md_with_weight` only. S: same id, body B2 in `md_with_weight` (Terra r1 F7: `wikiPageCommitTargetForRow`, `writer.go:642-668`, `types/compilation.go:159-166`) | `loadWikiPageContent(tenant, kb, [product])`, the product with Meta `kind=page`, `page_type=T`, `slug=<slug>` | result for the page key is B1 | `kc-view-getchunk`; `kc-view-search` (the search goes to the bounded engine, which refuses `OrderBy`, `docengine.go:389`) |
| A28 | knowledge_compile | `engineWriter.WriteMergedStructure` `writer.go:695` (site `:851`) | C: an existing structure row R that the new buckets supersede (stale id; template: `rc644_qdrant_integration_test.go`). S: same id as R | `WriteMergedStructure(tenant, kb, buckets)` | nil error; R gone; the new rows are in the compile collection; S present | `kc-view-delete` |
| A30 | knowledge_compile | `engineWriter.DeleteStructureForDocs` `writer.go:1032` (site `:1101`) | C: entity row G, `scope_kwd=dataset`, `knowledge_graph_kwd=entity`, `source_doc_ids=[d]`. S: same id as G | `DeleteStructureForDocs(tenant, kb, [d])` | nil error; G gone; S present | `kc-view-delete`; `kc-view-search` (A29 on the bounded engine is refused) |
| A36 | knowledge_compile | `engineWriter.StripMergedSources` `writer.go:1344` → `stripSources` `:1381` (site `:1491`) | C: row R1, `available_int=1`, `source_doc_ids=[d]`. S: same id as R1 | `StripMergedSources(tenant, kb, [d])` | nil error; R1 gone; S present | `kc-view-delete`; `kc-view-search` |
| A37 | knowledge_compile | `artifactRowAfterUpdate` `writer.go:1509` (site `:1513`), from the update job `:1459-1473` | C: row R2, `available_int=1`, `source_doc_ids=[d, e]`, content B1, a row type that is **not** `wiki_page`/`wiki_section` (`datasetArtifactHistoryRows` drops those, `artifact_version.go:120-130`). S: same id as R2, content B2 | `StripMergedSources(WithArtifactVersion(ctx, 1), tenant, kb, [d])` with an artifact-version recorder the test can read (`recordArtifactVersions`, `artifact_version.go:140`; without a version > 0 nothing is recorded, Terra r1 F6) | R2 in the compile collection has `source_doc_ids=[e]`; the recorded row carries content B1 and `source_doc_ids=[e]` | `kc-view-getchunk` (the read-back meets S: the recorded content is B2) |
| A54a | service/nlp | `NavService.RemoveDoc` `datasetnav.go:1850` → `deleteNavDoc` `:1812` (site `:1838`) | C: a `nav_doc` row N, `doc_id=d`, `parent_kwd` = root. S: same id as N | `RemoveDoc(tenant, kb, d)` on a `NavService` with no engine, router installed | nil error; N gone; S present | `nl-e8-nowrap` (`docEngine` returns `de`: the A55 search is refused); `nl-view-delete` |
| A54b | service/nlp | `cleanupEmptyCluster` `datasetnav.go:1219` (site `:1256`), reached from `RemoveDoc` `:1876` | C: **no** `nav_doc` row for d (Terra r1 F1: with one, the delete at `:1838` runs first and a delete mutant never reaches `:1256`); `nav_cluster` row K with `id = navClusterID(tenant, kb, c)` (`:1169`), `title_kwd=c`, `parent_kwd` = root, `doc_ids_kwd=[d]`, `doc_count_int=1`. S: same id as K | `RemoveDoc(tenant, kb, d)`: `deleteNavDoc` finds nothing, `findClusterContainingDoc` finds K, `removeDocFromCluster` empties it, `cleanupEmptyCluster` deletes it at `:1256` as the first delete of the path | nil error; K gone; S present | `nl-e8-nowrap`; `nl-view-delete` |
| A54c | service/nlp | `maybeSplitCluster` `datasetnav.go:1340` (site `:1472`) | C: a `nav_cluster` K2 above the split thresholds with member `nav_doc` rows carrying vectors (the package's threshold variables may be lowered in the test; if they are constants, plant enough rows). S: same id as K2 | `maybeSplitCluster(tenant, kb, K2, vecCol)` | nil error; K2 gone; two split clusters in the compile collection; S present | `nl-e8-nowrap`; `nl-view-delete` |
| B4 | ingestion/task | `replaceLockedDirtyWikiProducts` `knowledge_compiler_wiring.go:467` (B2 search `:481`, site `:622`) | C: `wiki_page` row W, `doc_id=d`, `available_int=0`. S: same id as W | `InitKnowledgeCompilerDeps(db, router)`, then `replaceLockedDirtyWikiProducts(request{tenant, kb, d}, nil rows, …, fullReplace=true)` | nil error; W gone; S present | **`tk-e5-swap`** (binding: `SourceEngine = engine.CompileStore(eng)`, `Engine = eng`; B2 then reaches the bounded engine, which refuses three keys); `tk-view-delete` |
| D7 | service/datasetartifact | `GetWikiPage` `service.go:444` → `loadWikiPageBody` `:495` (site `:467`) | C: a `wiki_page` row P, `available_int=1`, `slug_kwd=<type>/<slug>`, body B1 in `md_with_weight` only. S: same id as P, body B2 | `GetWikiPage(tenant, kb, type, slug)` on a service with no injected engine, router installed | `ContentMd == B1` | `da-d7-get` (site `:467` passes `engine.Get()`); `da-view-getchunk` |
| D11 | service/datasetartifact | `DeleteWikiPages` `service.go:774` (sites `:778`, `:790`) | C: row P2; S: same id | `DeleteWikiPages(tenant, kb, [P2])` | returned `[P2]`; P2 gone; S present | `da-d11-get` (`:778` takes `engine.Get()`); `da-view-delete` |
| P1.6 | engine | `compileStoreView.InsertChunks` / `CreateChunkStore` `compile_store.go:39-51` | fork dataset with its knowledgebase row; no compile collection | (a) a vector-less `InsertChunks` through `CompileStore(router)`; (b) `CreateChunkStore(size 2)` through the view, then the same insert | (a) `errors.Is(err, qdrant.ErrStoreMissing)` and the collection answers 404; (b) nil error, the row is stored in the compile collection, the tenant collection untouched | `en-view-insert` (the router sends the fork insert to the bounded engine, which answers `ErrUnsupported`, `docengine.go:84-89`, not `ErrStoreMissing`; Terra r1 F4); `en-view-create` |

## Mutants

A mutant is a patch against the X1b tip; its prefix names the package run it is judged on. The same view patch appears
under each prefix that needs it.

| Id | Patch | Judged on |
|---|---|---|
| `kc-view-search`, `kc-view-getchunk`, `kc-view-delete`, `kc-view-exists` | in `compile_store.go`, the view's `Search` / `GetChunk` / `DeleteChunks` / `ChunkStoreExists` returns the router's method unconditionally | knowledge_compile pins |
| `nl-e8-nowrap` | `datasetnav.go:168` returns `de, nil` | service/nlp pins |
| `nl-view-delete` | as `kc-view-delete` | service/nlp pins |
| `tk-e5-swap` | `knowledge_compiler_wiring.go:87-88`: `SourceEngine = engine.CompileStore(eng)`, `Engine = eng` | ingestion/task pins |
| `tk-view-delete` | as `kc-view-delete` | ingestion/task pins |
| `da-d7-get`, `da-d11-get` | `service.go:467` passes `engine.Get()`; `service.go:778` assigns `engine.Get()` | service/datasetartifact pins |
| `da-view-getchunk`, `da-view-delete` | as the `kc-` patches | service/datasetartifact pins |
| `en-view-insert`, `en-view-create` | the view's `InsertChunks` / `CreateChunkStore` returns the router's method unconditionally | engine pins |

**Kill rule.** A mutant is KILLED only if every cell that lists it fails under it, by name: the mutant table records the
failing pin names, and the gate checks each listed cell's pin among them. A mutant that kills only some of its listed
cells is a STOP, not a pass.

## Limits named, not pinned here

- E2 (`ingestion_service.go:573`) has no planted-row cell: no package test reaches the ingestion service's
  `WithStorage` with a router. P2 (X1a) pins its presence; a swap or discard at E2 is P2's, with the known limit the
  ledger records (`v := CompileStore(de); _ = v`, `defer`/`go`, tuple assignment).
- E5's second caller `server/bootstrap/agent.go:80` passes `engine.Get()` to `InitKnowledgeCompilerDeps`; `tk-e5-swap`
  is inside that function, so B4 covers both callers' handle assignment.
