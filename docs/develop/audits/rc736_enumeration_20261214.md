# RC-736 enumeration: engine `Search` reads that a fork-profile dataset sends to the bounded engine (2026-12-14)

This is the enumeration deliverable under the first-shot rule, and it is reviewed before any design. It answers two
questions:

1. Which management reads fail, or silently answer nothing, because the lab router sends a fork-profile dataset's
   read to the bounded `qdrant.DocEngine`, whose `Search` refuses the read's shape?
2. Which callers would a wider `Search` admission newly admit? This matters because the refusal is the Gate Q1
   backstop.

The fact tables are in `audits/rc736/out_{a1,a2,b,c}.tsv`: 83 rows, one per call site, 15 columns, with file:line
cites. Four fact-only units (Sonnet explorers) produced them. The lead assigned the verdicts below and verified every
"broken" row in code.

## Method

- **Sites.** The sites are every `.Search(` call on a document engine outside the engine implementations: 69 from a
  grep over `internal/` for `SearchRequest` and `(ctx, req)` forms, 10 builder-variable calls (`nlp/retrieval.go`,
  `memory.go`, `graph/pipeline.go`), and 4 helper calls inside `internal/engine/`. Those helpers are `group.go:56`
  (`VisitChunkGroups`), `walk.go:83` (`WalkRows`) and `compile_store.go:85/90`. The full list is
  `audits/rc736/sites.txt`; all 83 rows came back. One row, `nlp/retrieval.go:299`, is the `RetrievalService.Search`
  wrapper, not an engine call, so there are 82 engine sites. The r1 review diffed a fresh `.Search(` sweep against
  the list and found no missing site outside the engine implementations. `infinity/walk.go:70` passes `e.Search` as
  a method value inside an engine and cannot reach the router.
- **Columns.** Each row records the site, the enclosing function, the entry (a route or task, reached by call path),
  the engine value it holds (router, `compileStoreView` or other), the index kind, the `KbIDs` cardinality, and
  `OrderBy`, `MatchExprs`, `RankFeature`, the exact `Filter` keys, a `*`/`*_vec` projection, the window, the fork gate
  on the path, and the error handling.
- **Admission.** The lead applied the bounded admission rule (`internal/engine/qdrant/docengine.go:391-415`) to the
  shape columns in code. The rule admits a request only if it has:
  - no order, no match and no rank;
  - one index and one dataset;
  - a filter of `{doc_id}` or `{doc_id, kb_id}`;
  - no `*` or `_vec` projection.
- **Routing.** A site can reach the bounded engine only through the router (`fork_qdrant_router.go:257-272`). That
  happens in two cases: a dataset index with a fork-profile `KbID`, or a non-dataset index (memory, skill).
  `compileStoreView.Search` (`compile_store.go:83-91`) sends every dataset-index read to the upstream `ChunkStore`,
  so sites holding the view never reach the bounded engine.
- **Gap: logs.** The cross-check against logs was not available. The lab API and ingestor logs start at the 03:32Z
  deploy and hold no refusal string.
- **Gap: live probe.** A live probe of the image route was not run, because reading a lab API token was denied in
  this session. The image row (B2) is verified in code only.

## Verdicts

### Broken management reads: the error reaches the user

| # | Site | Entry and reach | Why the bounded engine refuses | Effect |
|---|---|---|---|---|
| B1 | `service/chunk/chunk.go:1145` `ChunkService.List` | `GET /api/v1/datasets/<ds>/documents/<doc>/chunks`. A click on a document name opens the chunk page (register RC-736 "Reach") | `OrderBy`, or a text `MatchExpr` when keywords are given. The filter is refused as well: `must_not.exists=compile_kwd`, plus `id?`, `id_prefix?` and `available_int?`, while `searchFilter` (`docengine.go:362-385`) admits only `{doc_id[,kb_id]}`. So lifting the order and match refusal alone still refuses every request that reaches `Search`; an unusable id prefix answers empty without asking the engine (`:1139-1142`) | The chunk page of every fork document fails with 500 (RC-736) |
| B2 | `service/document/document_artifact.go:166` `imageDocumentID` | `GetDocumentImage` (`:45-65`) for `GET /documents/images/:image_id`, and `GetDocumentImageForDocument` (`:87`) for `GET /documents/:id/images/:image_id` | `Filter{img_id}`, with `doc_id` only on the second route. `img_id` is not an admitted key, and without `doc_id` `searchFilter` fails | The error is not `ErrDocumentImageNotFound`, so `GetDocumentImage` logs it and returns "Failed to find document image". So every chunk image of a fork dataset fails to load (chunk page cards, and any citation image that uses this route). Verified in code; **no live probe** |
| B3 | `handler/dataset.go:950` dataset graph | `GET /api/v1/datasets/:id/graph` (`router.go:380`). The web calls it from the knowledge-graph page (`web/src/pages/dataset/knowledge-graph/index.tsx:12` → `use-knowledge-request.ts:696-711`) | `Filter{kb_id: list, knowledge_graph_kwd}` | `jsonInternalError` answers HTTP 200 with `CodeServerError` (`handler/error.go:43-52`), so the knowledge-graph page of a fork dataset shows a server error. The open-source dataset sidebar offers no knowledge-graph entry for any dataset (`web/src/pages/dataset/sidebar/index.tsx:42-73`, ee stub `use-dataset-sidebar-extra-items.ts:13`), so the page is reached by direct URL (`routes.tsx:273`) or the API only (review r1 F1) |

### Wrong surface, error swallowed: an empty answer that looks valid

| # | Site | Entry | Cause | Effect |
|---|---|---|---|---|
| S1 | `service/file/file_commit.go:1295` `readCurrentPageContent` | `GET /datasets/:dataset_id/commits/:commit_id` | A wiki page read of `ragflow_<tenant>` runs through the router (`engine.Get()`). Wiki rows of every profile live in the dataset's `ChunkStore` collection (`compile_store.go:17-19`, X-series). So a fork dataset's read goes to the bounded engine, which refuses the `type_kwd`, `page_type_kwd`, `slug_kwd` and `available_int` filter | The error is logged and the read answers `""`. `readPageContent` (`file_commit.go:1254-1280`) serves the commit's stored snapshot first and falls back to this read only when that fails. The snapshot read on `"es"` storage uses the router's `GetChunk` (`:1268`), which for a fork dataset also addresses the bounded engine, where wiki rows do not live (lead, after review r1 F2). So the commit view goes blank for a fork dataset's commits that have no usable storage snapshot: `"es"`-stored snapshots, older records, and failed storage reads |
| S2 | `service/wikisearch/engine_service.go:55` `AvailableFor`, `:110` `QueryPages` | The agent `wiki_query` tool (`wiki_query.go:94`) | The same wrong surface: router instead of the compile store. The router's `RefuseDatasetFeature` (`fork_qdrant_router.go:417-431`) admits fork datasets. The search then carries `MatchExprs` and a `type_kwd`/`available_int` filter, and the bounded engine refuses it | `AvailableFor` answers false and `QueryPages` answers empty, so a fork dataset's wiki is never searched. Note: `compileStoreView.RefuseDatasetFeature` (`compile_store.go:105-116`) refuses keyword search on the store for every dataset kind. So moving S2 to the view turns a silent empty into an explicit refusal; it does not turn wiki search on |

S1 and S2 are not RC-736: they are a separate defect, compile reads on the router instead of the compile-store view.
They are registered as RC-738.

### Refused by design (Gate Q1): retrieval paths

- `nlp/retrieval.go:931, 951, 998, 1034, 1154` sit behind `guardFork` (`retrieval.go:856`). `:1266` is reached only from a guarded retrieval. `:1584` (`FetchChunkVectors`) is also reached from Ask through
  `RetrievalTest`'s fork branch (`chunk.go:306`) and `HydrateChunkVectors` (`chat_pipeline.go:3153-3226`). What holds
  it off is a data condition, not a code guard: hydration runs only for a chunk that carries `vector`, and fork
  worker chunks are said to carry none, which is unverified. If one did, the refusal would be swallowed into
  token-only citation scoring, not a user-visible error (review r1 F4, PLAUSIBLE).
- The `agentic_rag/*` sites (12 rows) are reached only through `agentic_rag.Run` from `AsyncChat`. The guard is the
  fork chat refusal (`chat_pipeline.go:424-433`, and `bot_completion.go:323-326` for chatbots).
  `tool_navigate_structure` adds its own guard (`:993`). `agentic_reference.go:188` sits behind the same chat guard.
- `graph/pipeline.go:211/243/273` and `graph/retrieval.go:66/111` (KG) are reached only through the Dify (`:283-301`)
  and chat (`:1687-1690`) diversions. The diversion was inferred from the gates, not traced at runtime.

### Already served: the lifecycle shape is admitted

- `document/document_parse.go:1101`, `document/wiki_refresh.go:85/177` (source pass on the router) and
  `ingestion/task/fork_compile.go:209` all use one index, one dataset, a `doc_id` filter and a named projection.
- `ingestion/forkrun/purge.go:324` uses a `doc_id` filter, the `img_id`/`display_img_id` projection,
  `IncludeUnavailable` and `Limit 1<<30`, which is admitted.

### Unreachable for a fork dataset: the guard is cited

- `chunk.go:1932` `nextSourceChunkOrder`. `PrecheckAddChunk` runs `refuseForkChunkWrite` (`chunk.go:1983`) before
  any add path reaches it.
  - The handler runs the precheck before dispatch (`handler/chunk.go:763`), and `AddChunk` runs it again first
    (`chunk.go:2154`, before `:2198`). That handler is `AddChunk`'s only production caller (review r1 F8).
- `chunk/vector.go:78` is reached only when `forkprofile.Scope` is `ForkNone` (`chunk.go:227-243`).
- `dataset/embedding.go:386/431` sit behind the `forkDatasetOf` diversion (`handler/dataset.go:1066-1073`).
- `knowledge_compiler_wiring.go:396` `loadActiveSourceChunks` is on the non-fork branch after `forkprofile.Of`
  (`:232-236`).

### Never on the bounded engine: these sites hold `compileStoreView`

The 16 `knowledge_compile` sites (consumer, writer, reader, MAP store, wiki contribution), `datasetartifact/service.go:99`,
`structure_graph.go:81`, `nlp/datasetnav.go:212/1908`, and the helpers `group.go:56` and `walk.go:83` in production all
read the upstream store. The exception is `structure_graph.go:631` `structureSourceOrder`, which uses the router and
diverts a fork-only dataset to `GetChunk` first (`:605-626`).

### No production caller: dead for the purpose of reach

- `dataset/embedding.go:345` (`validateEmbeddingSwitch`).
- `graph/search.go:46-90`.
- `knowledge_compile/reader.go:400` (`LoadMergedProduct`).
- `writer.go:2110` (`loadMergedWikiPages`, test-only).
- `grep_service.go` `ListByDocIDs`.
- `AllWikiPageStates`, `ListWikiTopics`, `RebuildWikiContributionBaselines`.
- `DeepResearcher.Research`.
- `datasetartifact` `HasWiki`/`HasSkill`/`CurrentWikiPages`/`ExistingWikiPages`.

These are recorded, not acted on.

### Not a fork issue; out of scope, unchecked

`memory.go:1374/1662/1958/1998` and `skill_search.go:405/480/584` search non-dataset indices, and the router sends
those to the bounded engine for every dataset. They carry `MatchExprs`/`OrderBy`, which the bounded engine refuses.
Whether memory and skill stores can exist on the lab's qdrant at all (store creation) is unchecked. This is a
separate check, not part of RC-736.

## What a wider `Search` admission would newly admit

The order and match refusal is the Q1 backstop for every retrieval site above. A keyword `List` request
(`MatchText` plus `doc_id`) has the same shape as a doc-scoped retrieval. So widening `DocEngine.Search` by shape
would admit any retrieval site whose guard is ever bypassed. The B1 fix therefore needs a named list entry or an
explicit intent, not a looser shape test. That choice belongs to the design, which follows this review.

## Design inputs: prod's contract and the lab data (read-only)

These facts are for the design, which comes after the review.

- **Prod `list_chunks`** (`ragflow_p1/api/apps/restful_apis/chunk_api.py:796-890`).
  - It sends `sort=True` and `must_not.exists = [compile_kwd, artifact_group_kind, mom_kwd]`, plus `id?` and
    `available_int?`.
  - `?id=` uses `docStoreConn.get`. A row of another document, a compile row, a GROUP row or a parent answers
    "Chunk not found".
  - Without keywords, the order is `chunk_order_int` asc, `page_num_int` asc, `top_int` asc and
    `create_timestamp_flt` desc (`rag/nlp/search.py:1719-1724`). That is an in-memory, stable `_sort_hits` with
    None last when ascending and first when descending, and an exact total.
  - Keywords use a `text_lexical` sparse query (Python `build_text_lexical_query`) plus `MatchText`. The ranking is
    done by the backend, with highlight. An empty sparse query answers 0. A full scroll scoring is prohibited.
- **Lab `List` excludes only `compile_kwd`.** qdrant-go counts (2026-12-14) are below. Fork compiled rows live in the
  `chunks_ragflow_*` collections. So any fork list must also exclude GROUP points.

  | Collection | `artifact_group_kind` | `navigation_kind_kwd` | `compile_kwd` | `mom_kwd` | Points |
  |---|---|---|---|---|---|
  | `ragflow_18ae692a…` | 53,181 | 1,077 | 0 | 0 | 406,510 |
  | `ragflow_b6d5c4fe…` | 0 | 10 | 0 | 0 | 615 |

- **The web chunk page sends** `page`, `size` ≤ 100, `keywords`, `available_int`, `chunk_ids` and `chunk_id_prefix`
  (`web/src/hooks/use-chunk-request.ts:253-266`). The prefix is lab-only.
- **Building blocks.**
  - Go has no `text_lexical` query builder, so a keyword list at prod parity needs the Python side.
  - The fork retrieval route (`internal/forkquery`) runs the Python worker behind a shape allowlist. S16
    (`shapes.go:251-253`) is a doc-scoped scroll on `kb_id+doc_id` that excludes `artifact_group_kind` and
    `navigation_kind_kwd`.
