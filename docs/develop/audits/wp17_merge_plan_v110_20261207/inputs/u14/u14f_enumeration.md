# U14-F enumeration: request shapes the merge changed that reach the bounded engine for a fork scope (2026-12-10)

Deliverable of U14-F step 2, reviewed before any code. BASE `72032afa8` (first parent of the merge `4d904b8ed`,
checked by `git log -1 --format=%P`). TIP `0e2a67c02`. Raw per-call-site extraction (98 rows: 22 NEW, 13 CHANGED, 63
UNCHANGED): `u14f_callsites_raw.md`. Red pins: `u14f_red_pins.md`.

**Review:** `review_u14f_enum_sol_r1.md` (sol, REVISE on text only; no verdict changed). Findings 1-4 and C2, C4 and
C5 were verified by the lead at file:line and are applied below. No round 2: these were wording fixes, and the
conclusions held under the reviewer's independent sweeps.

## Method
1. **Surface.**
   - The router (`internal/engine/fork_qdrant_router.go`) forwards to the bounded engine (`qdrant/docengine.go`):
     - for a fork-profile dataset: `Search`, `GetChunk`, `DeleteChunks`, `UpdateChunks`, `DropChunkStore`,
       `ChunkStoreExists`, `InsertChunks`, `CreateChunkStore`;
     - unconditionally: the fork methods `DocumentChunksIndexed`, `ScrollAvailableIDs`, `DetachDocumentOwner` and
       `WipeVisualGraph`.
   - The metadata methods (`fork_qdrant_router.go:288-320`) are always forwarded to the bounded engine. The one
     changed metadata request, `FetchDocMetaByKB` `{kb_id: [], id: []}` (`metadata.go:411-421`), is served by
     `docengine.go:809-832` (sol r1 finding 2).
   - Neither file changed in BASE..TIP, apart from the `VectorColumnName` helper in `docengine.go`.
   - The router has no `Walk` and no `GroupChunks`. So `engine.WalkRows` and `engine.VisitChunkGroups` both page the
     router's `Search`.
2. **Helpers between the caller and the engine.** `git diff BASE..TIP -- internal/engine/*.go` adds two:
   - `group.go` `VisitChunkGroups` adds `kb_id: []string{DatasetID}` to the caller's filter. This is RC-619.
   - `walk.go` `WalkRows` passes the caller's request through unchanged, except for `Offset`/`Limit`.

   `probe.go` and `stub.go` do not touch requests.
3. **Callers.** These are the non-test files whose engine-call lines changed in BASE..TIP (`git diff -G` over the call
   names): 16 files, all in the raw table.
   - The fork methods have no caller in those files.
   - `document_parse.go` and `wiki_refresh.go` changed, but not on their engine-call lines. They were read by hand:
     the re-parse clear's own calls are unchanged.
   - **Completeness argument (sol r1 finding 3).** The -G sweep cannot see a new caller that reaches an engine call
     whose line did not change. Two reviewer sweeps close that gap:
     - the finite set of Search requests the bounded engine served at BASE: 7 sites. Six are unchanged at TIP; the
       seventh is RC-619. BASE `LoadDocProducts` was already refused, because it projects `q_*_vec`;
     - the normalized BASE vs TIP texts of every DeleteChunks, UpdateChunks and metadata call.

     A regression must be a request the bounded engine served at BASE, so no request outside that set can be one.
4. **Engine instance.**
   - `engine.Get()` is the router in the lab (`newQdrantEngine`, `fork_qdrant_router.go:61-66`).
   - Every service instance in the table is `engine.Get()` or is injected from it: `document.go:66`,
     `dataset/service.go:67`, `chunk.go:137-139`, `compiledSearchEngine()` → `engine.Get()`. The ingestion and compile
     deps are "INFERRED `engine.Get()`" in the raw table; this audit treats them as the router.
5. **Verdict rule.** The bounded engine accepts:
   - `Search`: exactly `{doc_id}`, with one index, one dataset, and no MatchExprs, OrderBy or RankFeature
     (`docengine.go:356-372`);
   - `UpdateChunks`: a one-key update (`available_int` or `pagerank`) on its own condition shapes, with every other update refused by the `default` branch (`:583-609`);
     anything else is refused;
   - `DeleteChunks`: the `parseChunkCondition` delete shape (`:179-258`). Keys outside `kb_id`, `doc_id`, `id` and
     `available_int` are refused;
   - `InsertChunks` and `CreateChunkStore`: always refused.

   A row is a **regression** only if the bounded engine served it at BASE and refuses it at TIP, on a path a fork
   dataset reaches. A **flip** is the reverse.

## Verdicts: NEW and CHANGED rows

| Row (TIP) | Fork reach | BASE bounded | TIP bounded | Verdict |
|---|---|---|---|---|
| `document/knowledge_compile_status.go:66` `documentKnowledgeCompileTypes` | yes, through four callers: delete (`document_crud.go:402`), keep-file removal (`:454`), re-parse clear (`document_parse.go:510`), status publish (`knowledge_compile_status.go:38`). The publish only logs and returns (`:37-42`): enabling or disabling a document in a fork dataset silently skips the compile event | served (`Search {doc_id:[d]}`) | refused (`{doc_id, kb_id:[kb]}`) | **REGRESSION: RC-619.** Red pins: router, delete, keep-file |
| `knowledge_compile/reader.go:249` `loadDocProductTypes` | none in practice. Its only caller is `RebuildDataset` step 4 (`consumer.go:444, 542`). Step 3, `DeleteMergedForVariant(nil)`, returns `errDatasetStructureUnsupported` at the engine-type gate `datasetStructureSupported` (`writer.go:364-376`, `:1898-1900`): `GetType()` is `"qdrant"` through the router (`fork_qdrant_router.go:366`). That holds for every dataset on a qdrant deployment, at BASE (`writer.go:1505`) and at TIP (sol r1 finding 1) | step 4 not reached | not reached | same verdict; flips to "served" under the fix (see "Flip set") |
| `knowledge_compile/reader.go:169` `pageThrough` | compile consumer | refused. The BASE inline loops carried OrderBy, and their filters carry keys other than `doc_id` | refused: the OrderBy is gone (e.g. `reader.go:428-433` vs BASE `:257-260`), but the filter keys still refuse them | unchanged verdict; the requests did change (sol r1 C4) |
| `knowledge_compile/reader.go:712` `SearchSimilar` (`VectorColumnName` helper) | compile consumer | refused (MatchExprs) | refused | unchanged |
| `knowledge_compile/writer.go:223, 271, 1434, 1750` (new reads and updates) and `:1327` (OrderBy added) | compile consumer | every enclosing path already holds a refused call at BASE: `scope_kwd`, `or`, `compile_kwd` or `knowledge_graph_kwd` delete keys; `type_kwd` search keys | refused. The reads at `:223`, `:1327` and `:1750` carry `kb_id`, `type_kwd` or OrderBy. `:271` (UpdateChunks) sits behind the refused read at `:223`. `:1434` is a GetChunk (a shape the engine serves) behind refused calls | unchanged (refused at BASE and TIP; sol r1 C4) |
| `task/knowledge_compiler_wiring.go:469` and `:1202, 1248, 1272` | dirty-wiki compile | refused: `loadActiveSourceChunks` `{doc_id, available_int}` and `InsertChunks` at BASE; store reads `{type_kwd, …}` | refused | unchanged |
| `datasetartifact/service.go:144, 557, 784, 946, 963, 1005, 1139, 1451, 1807` | artifact, wiki and skill routes | every read is `searchCompiled`, which merges `kb_id` plus `type_kwd`/`compile_kwd` keys: refused. `UpdateWikiPage` (`:557`) sits behind the refused search at `:521`; the `default` branch of the bounded update refuses its value map | refused | unchanged. `DeleteWikiPages` (`:784`) sends `{id: [], kb_id: string}`, which the bounded engine would serve (`docengine.go:186-215`); the verdict holds only because nothing in production calls it. `:946`, `:963` and `ListWikiTopics` have no production caller either (sol r1 C5) |
| `datasetartifact/structure_graph.go:104` `visitGraphTemplateGroups` | structure routes | `graphRowSearch` on the same routes merges `kb_id` plus `knowledge_graph_kwd`: refused | refused (`knowledge_graph_kwd`) | unchanged |
| `dataset/embedding.go:345, 368` `storedVectorDimension` | **none.** `handler/dataset.go:540-566` sends a fork dataset to `UpdateForkDataset` before `UpdateDataset` (`:616`), and `UpdateDataset` is the only caller of `validateEmbeddingSwitch` | n/a | n/a | not reached |
| `ingestion/service/doc_state.go:150` | none: a fork profile, or an unreadable one, returns early (`doc_state.go:138-148`) | n/a | n/a | not reached |
| `chunk/chunk.go:1145` (List gains `id_prefix`) | chunk API | refused (OrderBy, `must_not`) | refused | unchanged |
| `chunk/chunk.go:1364, 2016` (new `GetChunk`) | chunk API | `GetChunk` is served by the bounded engine. `:1364` only logs on error; `:2016` is the read `UpdateChunk` already did at BASE `:1208` | served | unchanged outcome: the following `UpdateChunks` (2+ value keys) is refused at BASE and TIP |
| `chunk/chunk.go:1448, 1702` (`UpdateChunks`) | chunk API | refused (2+ value keys) | refused (2+ value keys; `:1702` only dropped `content_ltks`/`content_sm_ltks`) | unchanged, no flip |
| `chunk/chunk.go:2119` (`InsertChunks` moved) | chunk API | refused | refused | unchanged |
| `agentic_rag/compiled_evidence.go:297, 516/576`, `grep_service.go:192` | agent tools | refused (`entity_type_kwd`, `available_int`, `must_not` filters; MatchExprs) | refused; `IndexNamesFor` may also give 2+ indexes, which is refused | unchanged |
| `agentic_search.go:128`, `locate_search.go:158` | retrieval service, not DocEngine | n/a | n/a | out of surface |
| `user_delete.go` (moved; `preStageExternal` drop, `deleteExternalData` skips qdrant in the dataset loop) | admin user delete | same call arguments | same | shapes unchanged. The order changed (the drop moved to the pre-stage). That is not a request shape; noted only |

**Result: `documentKnowledgeCompileTypes`, with its four callers, is the only merge-introduced regression on the
bounded surface.** The knowledge-compile reader (`reader.go:249`) has the same shape, but no dataset on a qdrant
deployment reaches it: the rebuild stops earlier, at the engine-type gate, both at BASE and at TIP. The status-publish
caller has no pin of its own; its read is the pinned `documentKnowledgeCompileTypes`.

## Flip set (what the fix would newly serve)
- The candidate fix makes the bounded `Search` accept `kb_id` equal to `KbIDs[0]`. Every request with exactly
  `{doc_id, kb_id=<own dataset>}`, no MatchExprs, OrderBy or RankFeature, and no other key, would go from refused to
  served. The same holds if the router strips that `kb_id`.
- Sources of such a filter at TIP:
  - `VisitChunkGroups` callers whose filter is `{doc_id}` only:
    - `documentKnowledgeCompileTypes` (the intent);
    - `loadDocProductTypes` (not reached, see above).

    All other `VisitChunkGroups` callers add `type_kwd`, `compile_kwd`, `knowledge_graph_kwd` or `available_int`.
  - `searchCompiled`/`searchCompiledWithMatch`/`graphRowSearch` merge `kb_id` too. Every filter of theirs with a
    `doc_id` also carries another key: `service.go:1681` `compiled_graph_kwd`, `:1968` `entity_type_kwd`;
    `structure_graph.go:747`, `:781`, `:886`, `:1209` `knowledge_graph_kwd`; `:1128` is the graph bucket scope,
    which `:502` extends with `knowledge_graph_kwd`. So nothing flips there.
  - `navSearch` (`datasetnav.go:186-195`) and `GetFilters` (`retrieval.go:1195`) merge `kb_id` too. Every nav filter
    carries `type_kwd`, `knowledge_graph_kwd` or MatchExprs, and retrieval adds `available_int` (`:866`). So nothing
    flips there either (sol r1 finding 4).
  - A literal `{doc_id, kb_id}` Search filter outside `internal/engine/`: none. The reviewer's map-literal scan at TIP
    (multi-line literals included) found no literal with exactly those keys.
  - The flip verdict assumes the accept is gated to `shapeSearch`. No delete or update condition outside the engine
    carries a `kb_id` list, so a list-tolerant `kb_id` case would not flip deletes or updates either.
- **Consequence:** the flip set equals the intended set plus one unreachable caller. No route that refused fork
  datasets at BASE starts serving them.

## Pre-existing, not this fix
- `deleteDocumentFull` purged the fork output before the compile-types read already at BASE (`document_crud.go:297`
  purge, `:314` read). Any engine error after the purge strands the row; the merge only made that error certain.
  - Candidate register entry: the next free number is RC-620. Class to be settled in the U14-F records.
- `user_delete.go`: the order of the qdrant dataset-store drop changed. This was not reviewed here.

## Open for the design review
- Where the accept goes. Two refusal points exist:
  - `Search`'s `len(req.Filter) != 1` gate (`docengine.go:367`);
  - `parseChunkCondition`'s `kb_id` case (`:188-191`), which refuses `shapeSearch` and accepts only a `string`.
    `VisitChunkGroups` sends `[]string{id}`; `searchCompiled` merges `[]string`.

  Each point needs its own killed mutant.
- The re-parse pin needs a fake Qdrant that answers "collection exists" (`ChunkStoreExists`), so that the clear reaches
  `documentKnowledgeCompileTypes`. A pin against a collection that exists should also assert that the scroll request
  equals the plain `{doc_id}` one. The current router pin goes green on any acceptance, because its fake answers 404.
