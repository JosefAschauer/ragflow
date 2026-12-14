# RC-736 design: named fork reads for the chunk list, the image owner and the dataset graph (2026-12-14)

Input: the reviewed enumeration `audits/rc736_enumeration_20261214.md` (B1 chunk list, B2 image lookup, B3 dataset
graph). This design is reviewed before any code. Facts below were checked in this session; each names its source.

## Hard facts

- **Engine wiring.** `engine.Get()` (`internal/engine/global.go:66`) returns the `forkQdrantRouter` itself on the lab.
  The community `registerChunkHistory`/`registerMetadataHistory` are no-ops (`internal/engine/stub.go:23-27`), so no
  wrapper sits between the services and the router. `ChunkService` (`chunk.go:139`), `DocumentService`
  (`document.go:69`) and `GetKnowledgeGraph` (`handler/dataset.go:928`) all hold that value. An optional interface
  on the router reaches all three.
- **Callers.** `ChunkService.List` has one production caller (`handler/chunk.go:222`). `imageDocumentID` has two:
  `GetDocumentImage` (`document_artifact.go:53`) and `GetDocumentImageForDocument` (`:87`). The graph handler sits on
  `router.go:380` only.
- **Q1 backstop.** `qdrant.DocEngine.Search` (`docengine.go:391-415`) refuses order, match and rank, more than one
  index or dataset, and every filter other than `{doc_id[, kb_id]}`. It stays unchanged.
- **Prod list contract** (`ragflow_p1/api/apps/restful_apis/chunk_api.py:796-890`, `rag/nlp/search.py:1560-1574`
  and `:1717-1724`, `rag/utils/qdrant_conn.py:526-545` and `:576-604`). This is read-only evidence:
  - The filter is `doc_id`, `kb_id` scope, `id?` and `available_int?`, and
    `must_not.exists = [compile_kwd, artifact_group_kind, mom_kwd]`. Each excluded field becomes an `is_empty`
    condition on `must`. Navigation rows (`navigation_kind_kwd`) are **not** excluded.
  - `available_int=0` becomes `must range lt 1`. Any other value becomes `must_not range lt 1`, so a row without the
    field counts as available.
  - The order is `chunk_order_int`↑, `page_num_int`↑, `top_int`↑, `create_timestamp_flt`↓. It is applied as stable
    sorts from the last key to the first. The key is `(1, None)` for a missing value, which puts it last ascending and
    first descending; `(0, tuple(v))` for a list; and `(0, v)` otherwise.
  - The total is exact.
  - Keywords run through a backend-ranked `text_lexical` sparse query plus highlight. A full scroll scoring is not
    allowed.
- **Lab data (qdrant-go, 2026-12-14).**
  - `page_num_int` and `top_int` are lists. Some text rows have no `chunk_order_int`.
  - `document_index` navigation rows carry `doc_id`, `chunk_order_int` and `available_int=1`, so prod lists them.
  - `mom_kwd` is 0 everywhere, while `artifact_group_kind` is 53,181 in `ragflow_18ae…`.
  - The upstream `chunks_ragflow_*` collections hold no `artifact_group_kind` and no `mom_kwd` rows, so `List`'s
    upstream branch is not changed.
  - Payload indexes on the text collection include `kb_id`, `doc_id`, `available_int`, `compile_kwd`,
    `artifact_group_kind`, `navigation_kind_kwd` and `knowledge_graph_kwd`. There is **no** index on `img_id` or `id`.
- **Image ids (lab data).**
  - Text rows mostly have `img_id = <kb_id>-<own id>`, but 7 of 615 rows in `ragflow_b6d5…` point at another chunk's
    image, so a key lookup of the suffix is not a proof.
  - Vision rows reuse text-style image ids: 71 of 122 distinct vision `img_id`s in the six `ragflow_b6d5…_vision`
    collections have **no** text row carrying them.
  - `display_img_id` (`<kb>-<id>.display.v1`, 10 text rows) is read by no lab web or Go route. Prod's web uses it
    (`display_img_id || image_id`). That is a web parity gap, not RC-736.
- **Dataset graph.**
  - No lab writer produces `knowledge_graph_kwd="graph"`. The Go compiler dropped the blob
    (`tree/graph.go:184`, `structure/structure.go:300`), and the lab's fork pipeline builds no GraphRAG.
  - Every lab collection holds 0 graph, entity and relation rows.
  - Prod reads the first `{kb_id, knowledge_graph_kwd: graph}` row (`dataset_api_service.py:1224-1262`).
- **`?id=`.** `handler/chunk.go:209-211` maps it to `ChunkIDs`, so a miss answers an empty list for every dataset
  kind. Prod answers "Chunk not found" (DATA_ERROR). The SDK sends `id` (`sdk/python/ragflow_sdk/modules/document.py:85`).
  The gap is not fork-specific and is out of scope here (register candidate, below).
- **No live probe.** Reading a lab API token is not permitted in this session. The live route is therefore exercised
  by an integration test on the real router and qdrant-go (see DONE) or by an operator click.

## Decision: typed named reads, not a wider `Search`

`DocEngine.Search` keeps refusing every non-lifecycle shape, so the Gate Q1 backstop is untouched. Three typed
methods carry the three management reads. They take no `SearchRequest` and no free filter, so no retrieval site can
reach them by building a request shape:

```go
// internal/engine/fork_reads.go (new): the pattern of RefuseDatasetFeature
type DocumentChunkList struct {
    IndexName, DatasetID, DocID string
    ChunkIDs    []string // exact ids (?chunk_ids= / ?id=)
    IDPrefix    string   // already normalized by service.NormalizeChunkIDPrefix
    AvailableInt *int
    Keywords    string   // non-empty: coded refusal, see U1
    Offset, Limit int
    Fields      []string // the caller's projection; sort keys are fetched and stripped
}
type DocumentImageOwner struct{ IndexName, DatasetID, ImageID, DocID string } // DocID "" on the legacy route
type DatasetGraphRow   struct{ IndexName, DatasetID string; Fields []string }

type forkReader interface {
    ListDocumentChunks(ctx context.Context, q DocumentChunkList) (*types.SearchResult, bool, error)
    FindDocumentImageOwner(ctx context.Context, q DocumentImageOwner) (docID string, served bool, err error)
    DatasetGraph(ctx context.Context, q DatasetGraphRow) (*types.SearchResult, bool, error)
}
// engine.ListDocumentChunks(ctx, docEngine, q) etc.: a nil engine or an engine without forkReader answers
// served=false; the caller then runs its existing Search. That is one branch at each of the three callers.
```

- **Router.** It resolves the surface with `surfaceOfDataset(ctx, q.DatasetID)`. On `surfaceBounded` it calls the
  bounded method and answers `served=true`. On `surfaceUpstream` it answers `served=false`, and the caller's existing
  `Search` goes to `store.Search` exactly as today. A profile-lookup error is returned as the error. A dataset id
  that is empty is refused by name, as `Search` refuses a request without datasets.
- **Bounded methods** live on `qdrant.DocEngine` and build Qdrant filters directly, using the `scope`/`additional`
  form that `scrollChunks` already takes. They reuse `scrollChunks`, `normalizeNumbers` and `externalPointID`.
- **Rejected alternatives.**
  - An intent field on `SearchRequest` is still a shape test, and every engine would see it.
  - Widening `searchFilter` by key would put `img_id` scans and graph reads behind the same entry that the Q1
    refusal guards.
  - A `GetChunk` key lookup for images is not a proof: 7 of 615 rows point at another chunk's image, and vision-only
    images have no text row.

## Units

One implementer builds U1–U3 in sequence in one worktree: they share `docengine.go`, the router and the new file.
Each unit is its own commit. U4 is designed separately (below).

### U1 — fork chunk list (B1)

- **Job:** `GET /datasets/<ds>/documents/<doc>/chunks` answers prod's list for a fork document.
- **Input:** the `DocumentChunkList` that `ChunkService.List` builds from its existing request.
- **Output:** a `SearchResult` with the window and the exact total. `List`'s existing row formatting runs
  unchanged on it.
- **Bounded read (`DocEngine.ListDocumentChunks`):**
  - **Validate.** `IndexName` must be a text collection (`chunkCollection`). `DatasetID`, `DocID` and `Limit > 0`
    are required, and `Offset >= 0`.
  - **Filter.**
    - `scope`: `kb_id` = dataset.
    - `must`: `doc_id`; `is_empty` on `compile_kwd`, `artifact_group_kind` and `mom_kwd`; `id` MatchAny when
      `ChunkIDs` is set; `available_int` as prod (0 → `range lt 1` on `must`, otherwise `must_not range lt 1`).
    - Navigation rows stay in.
  - **Scroll.** Read the whole document with `scrollChunks`. The projection is `Fields` ∪ {`id`, `doc_id`,
    `chunk_order_int`, `page_num_int`, `top_int`, `create_timestamp_flt`}.
  - **Prefix.** When `IDPrefix` is set, keep only rows whose `id` starts with it. This happens before the sort,
    the total and the window. Qdrant has no prefix match on an unindexed keyword, and the whole document is in memory
    anyway.
  - **Sort.** Prod's stable multi-pass sort, last key first, in Go:
    - A missing value is last ascending and first descending.
    - Two lists compare lexicographically, then by length.
    - Two numbers compare numerically.
    - A number against a list compares as a one-element list. Prod raises a `TypeError` there; the Go answer is
      deterministic. This is named in a comment, not hidden.
    - Ties keep the scroll order (`sort.SliceStable`, one pass per key from the last).
  - **Answer.** `Total` is the count after the prefix. Apply the window. Strip every key not in `Fields`, as
    `Search` does today, so the sort keys never leak into `List`'s default branch. Set `id`/`_id` from
    `externalPointID`.
- **Keywords:** a non-empty `Keywords` answers `served=true` with a coded `CodeDataError`. The message is "keyword
  search in the chunk list of fork dataset <id> is not available yet". It is not a 500 and not the unfiltered list.
  This is U1's stated interim state, tracked as RC-739 until U4 lands.
- **Caller (`chunk.go:1138-1149`):**
  - The invalid-prefix short-circuit stays first.
  - Then call `engine.ListDocumentChunks`. On `served=false`, run the existing `Search` with the unchanged
    `searchReq`.
  - The keyword `matchExprs` building stays where it is, for the upstream branch.
  - The handler renders a coded error through `respondCodedError` (already in `handler/chunk.go`) instead of the
    generic 500. Check that the generic branch at `:227` does not swallow the code.
- **Failure state:**
  - A scroll or profile error returns the error, and `List` answers it as today.
  - A partial scroll is impossible: `scrollChunks` follows the cursor to the end or errors.
  - A wrong-kind dataset answers `served=false`, which falls back to the upstream path.

### U2 — image owner (B2)

- **Job:** both image routes prove ownership for a fork dataset's image ids, text and vision alike.
- **Step 0 (fact, before code):** list which image ids a fork dataset's responses send to the web. The candidates
  are chunk list `image_id`, retrieval-test hits (`retrievalTestFork`) and fork answer references. Record whether
  each path carries `documentId`, which decides the route (`web/src/components/image/index.tsx:44-59`). If an answer
  citation path uses these routes, RC-736 becomes class A. Record the result in the unit's commit message and the
  ledger.
- **Bounded read (`DocEngine.FindDocumentImageOwner`):**
  1. **Text collection.** `scope` is `kb_id`; `must` is `img_id` (MatchValue), plus `doc_id` when given. Use limit 1
     and project `doc_id` and `img_id`. `kb_id` and `doc_id` are indexed, and `img_id` is checked inside that set.
  2. **If nothing is found, the dataset's vision collections.** These are
     `VisionCollectionNames(tenant, dataset, generation)` (`vision_lifecycle.go:10`), both per-dataset and legacy.
     - The generations are the document's (`documentVisionGenerations`, as `forkrun/purge.go:166` reads them) when
       `DocID` is given.
     - On the legacy route they are the dataset's current vision generation. The implementer cites the source that
       fork retrieval uses to pick the collection. If none can be cited without a new DB read in the engine, the
       router resolves the generation and passes it in, and the engine stays DB-free.
     - Match on `img_id`, plus `kb_id` on the per-dataset collection and `doc_id` when given, as
       `VisionDocumentImageIDs` scopes them.
  3. **Answer.** The owner `doc_id` when the payload's `img_id` equals the request's exactly; otherwise `""`.
- **Caller (`imageDocumentID`):**
  - Call `engine.FindDocumentImageOwner` first, and run the existing `Search` on `served=false`.
  - `""` maps to `ErrDocumentImageNotFound`, so a miss is a 404 and not "Failed to find document image".
  - The ownership proof stays. Prod's route has none (`document_api.py:2119-2150`), and the lab does not drop it.
- **Failure state:** a Qdrant error returns the error, which is logged and rendered as today. A collection that does
  not exist is skipped, not an error.

### U3 — dataset graph (B3)

- **Job:** `GET /datasets/:id/graph` answers prod's object for a fork dataset.
- **Bounded read (`DocEngine.DatasetGraph`):** `scope` is `kb_id`; `must` is `knowledge_graph_kwd` MatchAny
  `["graph"]` (an indexed field). Use limit 1, the caller's projection and scroll order. Prod takes `sres.ids[:1]`
  from the same unsorted read.
- **Caller (`handler/dataset.go:950`):** call `engine.DatasetGraph`, and run the existing `Search` on `served=false`.
  - The rest of the handler is unchanged: parsing, and the empty object for no row or bad JSON.
  - Out of scope, recorded: the handler does not apply prod's node and edge trimming (pagerank top 256, weight top
    128, `dataset_api_service.py:1256-1261`). That holds for every dataset kind, so it is a register candidate.
- **Class note:** today no lab writer produces the row, so for a fork dataset the honest answer is the empty object.
  The named read keeps that answer correct when a writer appears. The pin seeds a row.
- **Failure state:** a Qdrant error is answered through `jsonInternalError` as today.

### U4 — keyword search in a fork chunk list (RC-739; designed separately)

- **Job:** prod parity for `keywords` on a fork document: a backend-ranked `text_lexical` sparse query plus the
  `MatchText` and the highlight.
- **Why it is separate:**
  - It needs the Python `build_text_lexical_query` (Go has no builder), so it runs through `internal/forkquery`:
    a new worker operation plus a new admitted gateway shape.
  - The q1a inventory (`audits/go_query_seam_20261008/q1a/inventory.md`) covers retrieval shapes only. There is no
    recorded list-keyword request.
- **First deliverable:** record prod's `list_chunks` keyword request on the lab sidecar image with the vendored code
  (as `q1a/inventory_probe.py` did), then the wire contract with one golden tested on both sides. The design follows
  the recording. U1's coded refusal is the state until then.
- **Failure state:** while U4 is open, keyword search on a fork chunk page answers the coded refusal. The id search
  (`chunk_ids`, prefix) and the plain list work.

## Pins (one per cell; mutation-check each)

Every pin runs against the real code under test. Engine pins use the qdrant-go integration tier, because the bounded
engine's tests already run there.

| Unit | Cell | Pin asserts |
|---|---|---|
| U1 | plain list, mixed kinds | compile, GROUP and parent rows are absent; the navigation row is present; the total is exact |
| U1 | `available_int=0` / `=1` / unset | 0: only `<1` rows. 1: rows without the field included. Unset: all rows |
| U1 | `ChunkIDs` | only the named ids, of this document; an id of another document is absent |
| U1 | prefix | the prefix narrows before the total and the window |
| U1 | sort | list keys lexicographic; missing `chunk_order_int` last; missing timestamp first under desc; ties in scroll order |
| U1 | window | offset beyond the total answers empty with the right total |
| U1 | projection | sort keys absent from the row unless requested |
| U1 | keywords on a fork doc | coded DataError, not 500 |
| U1 | upstream dataset | `served=false`; the existing `Search` runs with the unchanged request |
| U1 | Q1 backstop | `DocEngine.Search` with `OrderBy` or `MatchExprs` still refuses |
| U2 | text hit, legacy route / doc route | owner found; doc route with another document's image is not found |
| U2 | vision-only image | owner found through the vision collection |
| U2 | miss | `ErrDocumentImageNotFound` (404), not "Failed to find document image" |
| U2 | upstream dataset | `served=false`, existing path |
| U3 | seeded graph row / none | the row's JSON answered / the empty object |
| U3 | upstream dataset | `served=false`, existing path |

## DONE

- Package tests are green:
  - `bash build.sh --test ./internal/engine/... ./internal/service/chunk/... ./internal/service/document/...
    ./internal/handler/...`;
  - the qdrant-go integration tier for the engine pins;
  - every pin mutation-checked, with each mutant killed.
- One handler-level integration test drives `ListChunks` on the real router and qdrant-go for a seeded fork
  dataset, from the HTTP handler to the bounded engine. Without it, or an operator click after the deploy, U1 is
  reported UNVERIFIED on the live route.
- Lab deploy per the binary recipe, then the smoke:
  - one retrieval per test dataset;
  - a scan of the API logs for `byte drift|traceback|panic`;
  - if the operator can, a click on a fork document's chunk page and a chunk image.
- Register: RC-736 FIXED for B1 plain, B2 and B3. RC-739 is registered for the keyword interim with the trigger
  "U4 lands". The class of RC-736 is updated from U2 step 0.

## Register candidates (not fixed here)

- `?id=` miss answers an empty list instead of "Chunk not found", for every dataset kind (SDK caller).
- `GetKnowledgeGraph` does not trim nodes and edges as prod does, for every dataset kind.
- The lab web does not use `display_img_id` for reference images (prod: `display_img_id || image_id`).
