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
  - The total of the plain list (no keywords) is exact. On the keyword path it is the size of the sparse candidate
    window, marked `gte` (U4; review r1 F9, Neon r2 R2-7).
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
// Request types in internal/engine/types (the bounded methods on qdrant.DocEngine cannot import internal/engine;
// review r1 F10). The interface and the engine.* helpers live in internal/engine/fork_reads.go (new), on the
// pattern of RefuseDatasetFeature.
type DocumentChunkList struct {
    IndexName, DatasetID, DocID string
    ChunkIDs    []string // exact ids (?chunk_ids= / ?id=)
    IDPrefix    string   // already normalized by service.NormalizeChunkIDPrefix
    AvailableInt *int
    Keywords    string   // non-empty: coded refusal, see U1
    Offset, Limit int
    Fields      []string // the caller's projection; sort keys are fetched and stripped
}
type DocumentImageOwner struct {
    IndexName, DatasetID, ImageID, DocID string // DocID "" on the legacy route
    Generations []int64 // vision generations to read, resolved by the router (U2)
}
type DatasetGraphRow   struct{ IndexName, DatasetID string; Fields []string }

type forkReader interface {
    ListDocumentChunks(ctx context.Context, q DocumentChunkList) (*types.SearchResult, bool, error)
    FindDocumentImageOwner(ctx context.Context, q DocumentImageOwner) (docID string, served bool, err error)
    DatasetGraph(ctx context.Context, q DatasetGraphRow) (*types.SearchResult, bool, error)
}
// engine.ListDocumentChunks(ctx, docEngine, q) etc.: a nil engine or an engine without forkReader answers
// served=false; the caller then runs its existing Search. That is one branch at each of the three callers.
```

- **Router.** It resolves the surface with `surfaceOfScope(ctx, []string{q.DatasetID})`, the same classifier
  `Search` uses (Classify guards the exact spelling; `surfaceOfDataset` does not, review r1 F6). On `surfaceBounded` it calls the
  bounded method and answers `served=true`. On `surfaceUpstream` it answers `served=false`, and the caller's existing
  `Search` goes to `store.Search` exactly as today. A profile-lookup error is returned as the error. A dataset id
  that is empty is refused by name, as `Search` refuses a request without datasets.
- **Bounded methods** live on `qdrant.DocEngine` and build Qdrant filters directly, using the `scope`/`additional`
  form that `scrollChunks` already takes. U1 reads the whole document with `scrollChunks`; U2 and U3 read one page
  of `limit 1` through `ScrollPoints`, except U2's legacy tenant-wide vision collection, which uses `scrollMatching`
  (it pages to the end, `limit 256`). All reuse `normalizeNumbers` and `externalPointID` (Neon r2 R2-7).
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
  - **Missing collection.** When `CollectionExists` answers false, answer `served=true` with an empty result and
    total 0, as `Search` does (`docengine.go:432-435`) and prod does through `index_exist` (`chunk_api.py:838`).
    A raw scroll there would error into a 500 (review r1 F3).
  - **Scroll.** Read the whole document with `scrollChunks`. The projection is `Fields` ∪ {`id`, `doc_id`,
    `chunk_order_int`, `page_num_int`, `top_int`, `create_timestamp_flt`}, plus `available_int` when `AvailableInt`
    is set. `ScrollPoints` strips every key outside the projection (`storage.go:97-130`), so without it the re-check
    below would see no value and count every row as available (Neon r2 R2-4). Every added key is stripped again at
    the answer unless the caller asked for it.
  - **Availability re-check.** When `AvailableInt` is set, re-check each row's `available_int` after the scroll as
    prod does with `float()` (`qdrant_conn.py:475-485`), so a string value such as `"0"`, which a Qdrant range does
    not match, is classified as prod classifies it (review r1 F7).
  - **Prefix.** When `IDPrefix` is set, keep only rows whose `id` starts with it. This happens before the sort,
    the total and the window. Qdrant has no prefix match on an unindexed keyword, and the whole document is in memory
    anyway.
  - **Sort.** Prod's stable multi-pass sort, last key first, in Go:
    - A missing value is last ascending and first descending.
    - Two lists compare lexicographically, then by length. An empty list is a present value: it sorts before
      every non-empty list, and a missing key still sorts last (prod `(0, ())` against `(1, None)`).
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
  - **Result (lead, 2026-12-14, by call path): class A.**
    - Every fork answer frame passes through `vision_sidecar/canonical_answer.py:639-640` `format_answer` →
      `conversation_service.structure_answer` (`:188`) → `chunks_format` (`:195`). That covers both the `async_chat`
      branch (`:658`, `:694`) and the `rag_agent` branch (`:701`). `generator.py:461-465` emits `image_id` for visual-artifact
      and vision-provenance chunks, and Go stores that reference verbatim (`chat_fork_stream.go:283-290`).
    - The web's citation carousel (`reference-image-list.tsx`) always takes the doc route. Inline citation images
      (`markdown-content`) take the doc route when `doc_aggs` holds the document, and the legacy route otherwise.
    - The chunk list's `image_id` takes the doc route (`chunk-card`).
    - The fork retrieval test returns `img_id` without `image_id`, so it shows no image (no route).
    - Record: `audits/rc736_step0_20261214.md`.
- **Bounded read (`DocEngine.FindDocumentImageOwner`):**
  0. **Collection presence.** Every collection the read touches (the text collection, each per-dataset vision
     collection, the legacy one) is probed with `Client.CollectionExists` (`vision.go:62-74`) before it is
     scrolled. `false` skips that collection; an error is returned as the error. A 404 from `/points/scroll` is
     never read as "absent" (`StatusError` has no body, so a proxy or wrong-path 404 would become an image 404;
     Neon r2 R2-3).
  1. **Text collection.** `scope` is `kb_id`; `must` is `img_id` (MatchValue), plus `doc_id` when given. Use limit 1
     and project `doc_id` and `img_id`. `kb_id` and `doc_id` are indexed, and `img_id` is checked inside that set.
  2. **If nothing is found, the dataset's vision collections at `q.Generations`.** These are
     `VisionCollectionNames(tenant, dataset, generation)` (`vision_lifecycle.go:10`), the per-dataset collection of
     each generation plus the legacy tenant-wide one. The names are deduplicated, so the legacy collection, which
     does not depend on the generation, is read once.
     - **The router resolves the generations; the engine stays DB-free** (review r1 F1). `forkrun` imports
       `engine/qdrant`, so the engine cannot call `forkrun`'s unexported `datasetVisionGeneration`/
       `documentVisionGenerations` (`purge.go:104`, `:123`). **Both functions move to `dao` verbatim**, with their
       semantics unchanged (Neon r2 R2-1): the current generation reads `knowledgebase.vision_generation` alone and
       a missing row is an error. `ForkProfileDAO.GetWithVisionGeneration` is **not** a substitute: it joins the
       profile and answers `(nil, 0, nil)` when a row is absent. `forkrun` calls the moved `dao` functions, so there
       is one implementation, and its existing tests (`purge_generations_test.go`, including the SQL callback hook
       at `:170`) stay green unchanged.
     - **One generation policy for both routes** (review r1 F5). On the doc route, the document's generations
       (`documentVisionGenerations`). On the legacy route, a new `dao` query next to the moved ones: the current
       generation followed by every distinct `task.vision_generation` with `task_type IN ('', <enrichment>)` (the
       same predicate as `documentVisionGenerations`) and `task.doc_id IN (SELECT id FROM document WHERE kb_id = ?)`.
       `task` has no `kb_id` column. There is **no** `document.status` filter, because `DocumentDAO.GetByID` on the
       doc route has none (Neon r2 R2-5). So the doc route's generations are a subset of the legacy route's. When the
       legacy route finds an owner at a generation that the owner's own rows do not name, the delegation to the doc
       route answers 404, so the image is still served on both URLs or on neither.
     - **Read.** On the per-dataset collection, match `kb_id`, `img_id` and `doc_id` when given. On the legacy
       tenant-wide collection, match `img_id` and `doc_id` when given, **without** `kb_id`: its points may carry no
       `kb_id`, and `ScrollPoints` always adds one from the scope (`storage.go:65-80`). So this read uses
       `scrollMatching` (as `VisionDocumentImageIDs` does, `vision_lifecycle.go:176-186`), not `scrollChunks`.
  3. **Answer.** The owner `doc_id` when the payload's `img_id` equals the request's exactly; otherwise `""`.
  4. **Dataset check, fork datasets only (in the bounded read).** A legacy-collection hit can name a document of
     another dataset in the same tenant (review r1 F2). The image bytes are read from the image id's bucket
     (`document_artifact.go:100`), not from the owner document's dataset. On the doc route the legacy read has no
     `kb_id` either, so a cross-dataset read is possible on both URLs. **Before any collection is read**,
     `FindDocumentImageOwner` answers `""` when the image id's bucket (the part before the first `-`) is not
     `q.DatasetID`. Both routes end in `GetDocumentImageForDocument` → `imageDocumentID(ctx, doc.KbID, imageID,
     doc.ID)` (`document_artifact.go:64`, `:88`), so the doc-route call compares the bucket with the document's own
     dataset; the legacy route's first call passes the bucket itself as the dataset. A `""` maps to
     `ErrDocumentImageNotFound` before the storage read. No new DB read, no new caller branch (Neon r2 R2-2, narrowed
     2026-12-14).
     - **Why only fork datasets (the precondition failed for upstream, 2026-12-14).** The three checks:
       - Writers (`explorer`, `audits/rc736_img_id_writers_20261214.md`): every Go writer and every vendored fork writer builds `<kb_id>-…`,
         except the Dataflow parser: `vendor/rag/flow/parser/parser.py:1479` and `pdf_chunk_metadata.py:328` call
         `image2id` without a bucket, so they write `imagetemps-<uuid>` (`base64_image.py:36`).
       - Fixtures: `TestGetDocumentImageForDocumentAllowsIndexedSharedBucketImage` (`document_test.go:5262`) and
         `TestGetDocumentImageConvertsStoredTIFF` (`preview_image_test.go:103`) serve an `imagetemps-…` id on the doc
         route on purpose. An unconditional caller guard breaks both.
       - qdrant-go (`audits/rc736_img_id_count_20261214.py`): 0 of 686,596 fork text and vision points carries an
         `img_id` or `display_img_id` whose prefix is not the payload `kb_id`. The upstream `chunks_ragflow_*` collections hold **no** `img_id` point at all: no data,
         not "0 mismatches".
       - Fork reach of the `imagetemps` writers, by call path: they run under `run_dataflow`, which needs a
         `dataflow_id`. Every fork parse passes `forkrun.Runner.Run` → `refuseCustomPipeline` (`runner.go:311`,
         `admit.go:147`), which refuses a document with a pipeline id (rebase invariant L19). So no fork dataset
         holds an `imagetemps` id, and the bounded read, which only fork datasets reach, is the right place.
     - Upstream datasets keep today's behaviour: a shared-bucket image proven by an indexed chunk of the document is
       served. That is unchanged and pinned (row below).
- **Caller (`imageDocumentID`):**
  - Call `engine.FindDocumentImageOwner` first, and run the existing `Search` on `served=false`.
  - `""` maps to `ErrDocumentImageNotFound`, so a miss is a 404 and not "Failed to find document image".
  - The ownership proof stays. Prod's route has none (`document_api.py:2119-2150`), and the lab does not drop it.
- **Failure state:** a Qdrant error, a `CollectionExists` error or a failed generation read returns the error, which
  is logged and rendered as today. It is never a 404. A collection for which `CollectionExists` answers `false` is
  skipped, not an error.

### U3 — dataset graph (B3)

- **Job:** `GET /datasets/:id/graph` answers prod's object for a fork dataset.
- **Bounded read (`DocEngine.DatasetGraph`):** `scope` is `kb_id`; `must` is `knowledge_graph_kwd` MatchAny
  `["graph"]` (an indexed field). Use limit 1, the caller's projection and scroll order. Prod takes `sres.ids[:1]`
  from the same unsorted read.
- **Caller (`handler/dataset.go:950`):** call `engine.DatasetGraph`, and run the existing `Search` on `served=false`.
  - The rest of the handler is unchanged: parsing, the empty object for no row or bad JSON (prod skips a bad first
    row inside `[:1]` and answers empty too), and `sortKnowledgeGraph` (`handler/dataset.go:1537-1577`), which
    already trims as prod does.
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
  the recording. U1's coded refusal is the state until then. The golden pins prod's keyword total, which is not
  exact: it is the size of the candidate window, marked `gte` (`qdrant_conn.py:1745`, `:1799`; review r1 F9).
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
| U1 | missing text collection | served, empty, total 0 (not 500) |
| U1 | empty list vs missing key; number vs list | `[]` before non-empty and before missing; the declared number-as-one-element order |
| U1 | `available_int` stored as a string | classified as prod's `float()` classifies it, with `available_int` **not** in `Fields` (kills a projection without it, R2-4); the key is absent from the answer row |
| U1 | keywords on a fork doc | coded DataError, not 500 |
| U1–U3 | profile or scroll error | an error, never `served=false` and never an empty answer |
| U1–U3 | dataset id in another letter case | a fork dataset whose profile row matches only under a case-insensitive collation (MySQL, integration tier) answers `dao.ErrForkMixedRetrieval`, as `Search` does; a `surfaceOfDataset` mutant serves it instead (R2-6) |
| U1 | upstream dataset | `served=false`; the existing `Search` runs with the unchanged request |
| U1 | Q1 backstop | `DocEngine.Search` with `OrderBy` or `MatchExprs` still refuses |
| U2 | text hit, legacy route / doc route | owner found; doc route with another document's image is not found |
| U2 | vision-only image | owner found through the vision collection |
| U2 | miss | `ErrDocumentImageNotFound` (404), not "Failed to find document image" |
| U2 | legacy-collection hit without `kb_id`; hit on another dataset's document of the same tenant | found / rejected on both routes; the caller has read access to **both** datasets, so the rejection comes from the bucket check and not from `CheckDocumentAccess` (R2-6) |
| U2 | fork dataset, doc route, the image id's bucket is another dataset (a chunk of the document carries it) | the bounded read answers `""` without reading a collection; 404 before any storage read (R2-2) |
| U2 | upstream dataset, doc route, shared-bucket id `imagetemps-…` proven by an indexed chunk | served as today; kills a guard moved to the caller unconditionally (2026-12-14 narrowing). The existing `…AllowsIndexedSharedBucketImage` and `…ConvertsStoredTIFF` stay green unchanged |
| U2 | image of an earlier vision generation | served on both URLs |
| U2 | failed generation read | an error, not 404 |
| U2 | `CollectionExists` answers an error / `false` | an error, not 404 / skipped, and the next collection is read (R2-3) |
| U2 | legacy collection with two generations | read once (names deduplicated) |
| U2 | moved `dao` generation functions | missing `knowledgebase` row is an error; the existing `forkrun` purge tests stay green unchanged (R2-1) |
| U2 | legacy generation query | a generation stamped only on a purge-open task row, or on another dataset's document, is not read; a disabled document's generation is read (R2-5) |
| U2 | upstream dataset | `served=false`, existing path |
| U3 | seeded graph row / none | the row's JSON answered / the empty object |
| U3 | two graph rows, the first with bad JSON | the empty object (prod `[:1]` then skip); the engine pin asserts `len(Chunks) == 1`, which kills a dropped `limit 1` (R2-6) |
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

## Review record and remaining risk

- r1: Codex gpt-6.2-sol, SHIP WITH CHANGES, F1–F11 (`audits/rc736_design_review_r1.md`).
- r2 (final round): Neon, 450 s, SHIP WITH CHANGES, R2-1 to R2-7, all verified by the lead against the code and folded
  (`audits/rc736_design_review_neon_r2.md`). The R2-2 fold places the bucket check on both routes, not on the legacy
  route alone, because the doc route's legacy vision read also carries no `kb_id`.
- Remaining risk (round cap reached; the r2 folds themselves are unreviewed and go to the diff review):
  - The bucket check is narrowed to fork datasets and moved into the bounded read (2026-12-14, U2 step 4), because
    upstream writes shared-bucket `imagetemps-…` ids. This narrowing is unreviewed and is binding on the diff review,
    which must confirm that the fork-reach argument (`runner.go:311`) holds for every fork write path.
  - The R2-6 collation pin needs MySQL (integration tier). SQLite's default collation cannot express it. Lab MySQL
    has `fork_dataset_profile.kb_id` and `knowledgebase.id` as `utf8mb4_unicode_ci` (checked 2026-12-14), so the
    pin is buildable as written.

## Register candidates (not fixed here)

- `?id=` differs from prod for every dataset kind (SDK caller). A miss answers an empty list instead of "Chunk not
  found". A hit is subject to page, available and keywords, so `?id=x&page=2` answers an empty page, where prod
  returns the chunk and ignores the rest (`chunk_api.py:838-848`, review r1 F8).
- `sortKnowledgeGraph` sorts with `sort.Slice` (unstable; Python's sort is stable) and filters edges when the graph
  has no `nodes` (prod leaves them unfiltered), for every dataset kind (review r1 F4).
- The lab web does not use `display_img_id` for reference images (prod: `display_img_id || image_id`).
