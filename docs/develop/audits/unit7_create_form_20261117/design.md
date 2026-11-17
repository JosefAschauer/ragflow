# Unit 7 design v1: both create forms; upstream-profile datasets on the lab's Qdrant engine (2026-11-17)

Design only, no code. Branch `spike/go-qdrant-rc1` at `19bdbea48`. Inputs: `enumeration.md` r2 (`238b443a1`),
`enumeration_review_r1_sol.md`, `../seam_audit_20261114/all_dataset_decisions.md` (rulings of 2026-11-16 and
2026-11-17), `../seam_audit_20261114/fork_predicate_design.md` v1.2 with §6, and the merged predicate
(`internal/forkmode`, `internal/forkprofile`, `d6d587e18`, rebase L57).

Marking used below:
- **by reading**: taken from source at HEAD, not from a run.
- **by docs**: a Qdrant capability taken from its documentation or from the fork's use of it, not yet exercised on the
  lab's pinned server. Each one is a gate in unit C0.
- **measured**: observed in this session with a read-only request.

Nothing in this unit was built or run against the lab except one read-only probe of `qdrant-go` (§2.1).

## 0. Outcome in short

- **Downside verdict (Q1): no major downside found; no blocker.** The upstream surface is feasible on Qdrant with one
  new collection per upstream dataset, separate from the fork's collections. Six medium downsides and five named
  feature gaps are listed in §3. Three of the gaps need the operator's acceptance (§10).
- The fork's 27 datasets keep their collections, their writer (the sidecar) and their bounded Go surface. No data
  migration.
- A fork-owned router in front of the engine picks the surface per dataset with the fork predicate. The same predicate
  replaces the engine-wide test at eight handler and service sites (the enumeration's seven, plus `checkRename`).
- Create carries an explicit kind in the query string: `POST /api/v1/datasets?dataset_kind=upstream|fork`. Bodies stay
  each side's own bytes.
- Mixed fork and upstream selections stay refused, as every site does today (Q9).

## 1. Impact checked

CodeGraph CLI (`codegraph callers`) at HEAD, 2026-11-17. Non-test callers only; tests are named where a pin must
change.

| Symbol | Non-test callers | Tests that change |
| --- | --- | --- |
| `forkDatasetRoutes.ForkSettingsMode` (`handler/dataset.go:54`) | `CreateDataset` :254, `UpdateDataset` :517, `CheckEmbedding` :1056 | `handler/fork_settings_test.go`, `dataset_error_response_test.go`, `fork_embedding_check_test.go` |
| `documentServiceIface.ForkSettingsMode` (`handler/document.go:91`) | `uploadNameRefusal` :1144, `UpdateDatasetDocument` :1705 | `handler/document_test.go`, `upload_name_limit_test.go` |
| `DatasetService.ForkSettingsMode` (`fork_routes.go:41`) | `CreateDataset` `crud.go:66`, `ListDatasets` `crud.go:873`, `wireForkModels` `server/api/fork_models.go:22` | `service/dataset/create_test.go` and the fork route tests |
| `DocumentService.ForkSettingsMode` (`fork_document_update.go:32`) | `validateDocumentName` `document_dataset_update.go:601` | `service/document` rename tests |
| `uploadNameRefusal` (`handler/document.go:1143`) | `uploadLocalDocuments` :1064, `uploadEmptyDocument` :1126, `uploadWebDocument` :1167 | `TestUploadNameRefusalFollowsTheEngine` |
| `DocumentService.validateDocumentName` | `validateDatasetDocumentUpdate` :544, `UpdateDocument` `document_crud.go:138` | — |
| `checkRename` (`document_dataset_update.go:889`) | `updateDocumentNameOnly` | rename tests |
| `DatasetService.CreateDataset` (`crud.go:57`) | handler `CreateDataset` `dataset.go:325` | `create_test.go`, `empty_version_test.go`, `sdk_contract_test.go` |
| `DatasetService.UpdateDataset` (`update.go:34`) | handler `UpdateDataset` (57 edges, the rest tests) | — |
| `DatasetService.CheckEmbedding` (`embedding.go:40`) | handler `CheckEmbedding` `dataset.go:1072` | — |
| `qdrant.NewDocEngine` (`docengine.go:51`) | `InitDocEngine` `engine/global.go:80` | 5 test constructors |
| `DocEngine.InsertChunks` (`engine.go:51`) | 13 call sites: ingestion (`pipeline_executor.go:134, 143`), wiki and compile writers, `datasetnav.go:879, 933, 958, 1331`, `chunk.go:1635` (`AddChunk`), `memory_message_service.go:401` | — |
| `DocEngine.CreateChunkStore` (`engine.go:47`) | `tenant.go:231`, `skill_indexer.go:935`, `wiki_map_store.go:148`, `memory_message_service.go:393` | — |
| `DocEngine.KNNScores` (`engine.go:83`) | `scoreSearchResult` `nlp/retrieval.go:605` | — |
| `qdrant.TextCollection` (`docengine.go:106`) | `chunkCollection` :113, `forkindex/gateway.go:404`, `forkquery/labdata/textvectors.go:91` | — |
| Creators of a `knowledgebase` row (`kbDAO.Create`) | `crud.go:263` (upstream), `fork_routes.go:334` (fork); plus the labdata importer (predicate design F1) | — |
| Web `DatasetCreatingDialog`, `InputForm` | `web/src/pages/datasets/index.tsx:28`; dialog :110 | `datasets/__tests__/dataset-creating-dialog.test.tsx` |
| Web `useUpdateKnowledge` | `use-rename-dataset.ts:13`, `dataset/setting/hooks.ts:84`, `fork-profile/saving-button.tsx:52` | `hooks/__tests__/use-update-knowledge.test.tsx` |

Limits of this impact check, stated so the reviewer does not have to find them:
- The engine's consumers (§2.3) were enumerated by a subagent with grep, not CodeGraph. About 50 `Search` call sites
  outside the main retrieval path are classified by feature and match type only, not by full request shape. Unit C0
  closes that before connector code.
- Serena is Go-only in this repository, so `find_referencing_symbols` could not run on the TS callbacks. The `onOk`
  chain was traced by reading: `datasets/index.tsx` → `DatasetCreatingDialog onOk` → `InputForm onOk` →
  `useSaveKnowledge.onCreateOk` (`datasets/hooks.ts:27`) → `useCreateKnowledge` (`use-knowledge-request.ts:276`) →
  `kbService.createKb`. The dispatch unit runs Serena on the Go method values it touches.
- Enumeration lines that moved since `6e85fada2`: update is `dataset.go:517`, `CheckEmbedding` :1056, the create
  refusal `crud.go:66`, `validateDocumentName` :601. Enumeration D4 is partly stale: the fork create branch now runs
  the quota check (`dataset.go:260`, `datasetAppQuotaRefused`).

## 2. Facts the design rests on

### 2.1 The lab's Qdrant today (measured, read-only, 2026-11-17)

- Server 1.19.0 (`qdrant-go`, image pinned by digest in `docker/compose.go-lab.yml:6`).
- Fork text collections `ragflow_<tenant>`: one dense vector named `dense`, size 2048, cosine; two sparse vectors
  `sparse` and `text_lexical`, both `modifier: idf`; `on_disk_payload`. Points: 369,342, 615 and 6 in the three
  collections. Ten `_vision` collections and two `ragflow_doc_meta_*` collections exist beside them.
- By reading (`vision_sidecar/vendor/rag/utils/qdrant_conn.py:1065-1109`): one text collection holds all of a tenant's
  datasets, split by the `kb_id` payload. `create_idx` raises when the collection exists with another dense size. So
  every fork dataset of a tenant shares one embedding dimension.
- `text_lexical` is computed only in Python (`text_lexical.py:28-76`: `rag_tokenizer`, NFKC, blake2b-32 token index,
  field-weighted log-tf, generation tag in the payload). Go has no encoder; `Client.validatePoint`
  (`connector.go:354-420`) refuses a text point without `dense`, `sparse` and `text_lexical`.
- Writes to a fork text collection sit behind the lexical-migration fence (`forkindex.TextWriteFence`,
  `engine/global.go:80`).

### 2.2 What upstream's engines do (by reading)

- Elasticsearch: one index per tenant, datasets split by `kb_id`. Text is tokenized client-side; the index only splits
  on whitespace (`conf/mapping.json` dynamic templates by suffix). `*_tks` fields score with idf × min(tf, 1) × boost;
  `*_ltks` with default BM25.
- Infinity: one table per dataset, `<baseName>_<datasetID>` (`engine/infinity/common.go:577`). A search runs per
  table; a missing table is normal and skipped (`infinity/chunk.go:1170, 1623`). `InsertChunks` creates the table on
  first write and adds a vector column when the embedding size changes (:148).
- Retrieval (`service/nlp/retrieval.go`):
  - Hybrid request is `[MatchText, MatchDense, Fusion]`. Off Infinity the fusion weights are the fixed pair
    `"0.001,1"` (:673-697): "the first search is a vector recall pass".
  - In Elasticsearch the kNN filter contains the text clause, so the dense leg only sees chunks that match the text
    query at `minimum_should_match` (0.3, then 0.1 on the retry, 0 when the vector weight is ≥ 0.8).
  - The final similarity is recomputed in Go, engine-independent: `RerankWithKNN` takes term similarity from the
    returned token fields and vector similarity from `DocEngine.KNNScores` (:605). An engine reporting `"qdrant"`
    takes that path, and does not get the vector column added to the select list (:863).
  - So on this path the engine's lexical score matters for **which candidates come back**, not for their final order.
- The text query is Lucene `query_string` syntax built by `QueryBuilder.Question` (`nlp/query_builder.go:249-621`):
  weighted terms, synonyms, quoted phrases with slop, boosts and `OR`. Fields and boosts are fixed (:79-118):
  `title_tks^10, title_sm_tks^5, important_kwd^30, important_tks^20, question_tks^20, content_ltks^2,
  content_sm_ltks`.
- `GetHighlight`, `GetAggregation`, `GetFields`, `GetScores`, `GetChunkIDs` are pure functions over returned hits in
  Elasticsearch; the Qdrant engine already has them (`COVERAGE.md`).

### 2.3 What upstream code asks of the engine for a dataset (by grep, feature level)

| Feature | Engine calls | Notes |
| --- | --- | --- |
| Ingestion | `InsertChunks` (optional `InsertChunksNoRefresh`), `DeleteChunks {id[], kb_id}`, `Search {doc_id}` id scans, `ChunkStoreExists` | chunk id = xxhash64 hex of text + doc id; the engine stamps `kb_id` |
| Chunk API | `Search` listing (`doc_id`, `must_not exists compile_kwd`, `id[]`, `available_int`), `GetChunk`, `InsertChunks`, `UpdateChunks` (availability; edit of content and token fields, `tag_feas`, `q_N_vec`), `DeleteChunks {id[], doc_id}` | |
| Retrieval, chat, search apps, agent tools | `Search` text, dense, hybrid, vector-only, sorted listing; `KNNScores`; vector hydrate `Search {id[]}` selecting `q_N_vec` | §2.2 |
| Dataset and document lifecycle | `DeleteChunks {doc_id}`, `DropChunkStore`, `UpdateChunks` pagerank (`{kb_id}` → `pagerank_fea`; `{exists}` → `{remove}`), rename (`{doc_id}` → `docnm_kwd, title_tks, title_sm_tks`), embedding check (`GetChunk`, sampling `Search`) | |
| Knowledge compile, wiki, dataset navigation, agentic retrieval | `InsertChunks`, `UpdateChunks`, `DeleteChunks`, filter and ordered `Search`, some dense or text | ~50 sites, shapes not yet enumerated |
| GraphRAG | `Search` text + dense + fusion with caller weights, `OrderBy weight_flt` | |
| Text-to-SQL over table datasets | `RunSQL` (`chat_pipeline.go:3555-4581`) | |
| Regexp grep | optional `SearchByRegexp` (`agentic_rag/grep_service.go`), else `ErrRegexpNotSupported` | |
| Dataset-structure graph | engine allow-list: infinity, elasticsearch (`knowledge_compile/writer.go:189`) | `"qdrant"` gets an error |
| Skills, memory | `IndexDocument`, `DeleteDocument`, memory indices | not datasets; refused on Qdrant today (L17) |

## 3. Qdrant upstream surface

### 3.1 Layout decision: one collection per upstream dataset

Name: `chunks_<baseName>_<datasetID>`, that is `chunks_ragflow_<tenant>_<dataset>`. Contents:

- one named dense vector `q_<dim>_vec` (cosine), the name upstream's chunk maps already use;
- one sparse vector `lexical` with `modifier: idf`;
- payload = the chunk map without its vector, `on_disk_payload: true`, `kb_id` stamped by the engine,
  `available_int` defaulted to 1;
- payload `lex_terms`: the distinct tokens of the seven lexical fields, as a keyword array;
- payload indexes: `doc_id` and `lex_terms` (keyword), `available_int` (integer). Further indexes follow C0's shape
  table.
- point id: `StorageID(chunk id)` (`connector.go:157`), the original id kept in `payload.id`, as the fork does.

Why not the fork's `ragflow_<tenant>` collection, checked against five constraints:

| Constraint | Effect of sharing |
| --- | --- |
| One `dense` size per collection (2048 in the lab) | An upstream dataset could only use an embedding model of that size |
| `text_lexical` IDF is collection-wide | Upstream points would shift lexical ranking of the 27 fork datasets |
| `text_lexical` needs the Python tokenizer and its generation tag | Go would have to reproduce `rag_tokenizer` bit for bit |
| The write fence | An upstream ingest would stop whenever a fork migration is in flight |
| `validatePoint`'s three-vector rule | Upstream points would need the model's `sparse` vector, which upstream models do not produce |

Why not one upstream collection per tenant (Elasticsearch's shape, and Qdrant's usual multitenancy advice): datasets
of one tenant may use different embedding sizes, so the collection would need a named vector per size, added on
demand. Adding a named vector to a live collection needs Qdrant ≥ 1.18 (by docs: the fork relies on it,
`text_lexical_migration.py:42`). A per-dataset collection needs no such step, makes `DropChunkStore` a collection
drop, and has upstream's own precedent in Infinity. The cost is the collection count (§3.5, downside 1).

Why the `chunks_` prefix: every existing "ordinary text collection" predicate requires the `ragflow_` prefix, so the
new collections are invisible to them without editing vendored Python:

| Predicate | Rule | New name |
| --- | --- | --- |
| Go `qdrant.TextCollection` (`docengine.go:106`) and its callers `chunkCollection`, gateway `ordinaryCollection`, `labdata/textvectors.go:91` | prefix `ragflow_`, not metadata, not `_vision` | excluded |
| Python list-all defaults in `scripts/migrate_pb3_text_vectors.py:148`, `migrate_text_sparse_space.py:79`, `ensure_qdrant_filter_indexes.py:30` | `startswith("ragflow_")` | excluded |
| Python vision scripts | `endswith("_vision")` | excluded |
| Python `is_ordinary_text_collection` (`text_lexical_migration.py:153`) on its own | not vision, not metadata | **included**, but it is only called with a name the sidecar computed (`ragflow_<tenant>`) or one an operator typed |

Residual: an operator who passes a `chunks_…` name to a fork migration script by hand would be let through. That goes
into the runbook, not into code.

### 3.2 Code shape

- New type `qdrant.ChunkStore` in new files under `internal/engine/qdrant/` (standard library and `engine/types`
  only, no fork import). It implements the chunk half of `engine.DocEngine` on the layout above:
  `CreateChunkStore`, `InsertChunks`, `UpdateChunks`, `DeleteChunks`, `Search`, `GetChunk`, `DropChunkStore`,
  `ChunkStoreExists`, `KNNScores`. This is the part meant for upstream.
- The existing `qdrant.DocEngine` is unchanged: the fork's bounded chunk surface on `ragflow_<tenant>`, the metadata
  store and the pure helpers. Its refusals at `docengine.go:82-87` stay, because they are correct for fork datasets:
  their text points are written by the sidecar.
- A fork-owned router (new file `internal/engine/fork_qdrant_router.go`, built in `InitDocEngine`'s `qdrant` case)
  embeds `*qdrant.DocEngine` and overrides the chunk methods. For each call it asks the fork predicate and forwards:

| Method | Decision | Fork profile | No profile |
| --- | --- | --- | --- |
| `CreateChunkStore`, `InsertChunks`, `UpdateChunks`, `DeleteChunks`, `DropChunkStore`, `ChunkStoreExists` | `forkprofile.Of(datasetID)` | bounded surface (today's answer, including the refusals) | `ChunkStore` |
| `GetChunk(datasetIDs)`, `Search(req.KbIDs)` | `forkprofile.Scope(ids)` | `ForkAll` → bounded surface | `ForkNone` → `ChunkStore`; `ForkSome` → `dao.ErrForkMixedRetrieval` |
| `Search` with no `KbIDs`, or a non-dataset index (memory, skill) | none | — | bounded surface, which refuses them today |
| `KNNScores` | none | — | `ChunkStore` (only upstream retrieval reaches it; each hit's `_index` must be a `chunks_` collection) |
| `DocumentChunksIndexed` | none here, see §4 site 8 | bounded surface | not asked |
| Metadata methods, pure helpers, `Ping`, `GetType` | none | embedded engine | embedded engine |

- A predicate read error fails the call (fail closed, predicate design D6). With fork mode off the predicate answers
  "none" without a read, so every dataset takes `ChunkStore`.
- Admission, so nothing reaches `ChunkStore` by having no profile row alone:
  - an empty `datasetID`, or a `baseName` that is not `ragflow_<tenant>` (memory and skill indices), skips the
    predicate and goes to the bounded surface, which refuses it as today;
  - `ChunkStore` itself refuses the same two shapes by name, for a deployment without the router;
  - a `Search` on a dataset index with empty `KbIDs` is refused by name by the router. It is not sent anywhere,
    because either surface would answer it with a silent empty read for the other kind. The five filter-only sites
    read for this design all set `KbIDs` (`pipeline_executor.go:569`, `embedding.go:186, 231`, `handler/dataset.go:942`,
    `document_parse.go:935`, `document_artifact.go:102`); C0 checks the rest.
- Cost: one primary-key read on `fork_dataset_profile` per engine call (per insert batch, per search). No cache, for
  the reasons in predicate design D4.

**The router is the new guard; every writer it reaches** (by grep, file:line; each lands on the surface of its
dataset's kind, so a fork dataset keeps today's answer at each, including today's refusals):

| Method | Writers |
| --- | --- |
| `InsertChunks` | `ingestion/task/pipeline_executor.go:134, 143`; `service/chunk/chunk.go:1635`; `ingestion/knowledge_compile/writer.go:300, 635, 1863`; `wiki_map_store.go:94, 255`; `wiki_contribution.go:135`; `ingestion/task/knowledge_compiler_wiring.go:333`; `service/nlp/datasetnav.go:879, 933, 958, 1331`; not a dataset: `memory_message_service.go:401` |
| `CreateChunkStore` | `service/tenant.go:231`; `wiki_map_store.go:148` (Infinity only); not a dataset: `skill_indexer.go:935`, `memory_message_service.go:393` |
| `UpdateChunks` | `chunk.go:1165, 1343`; `chat_session.go:989`; `dataset/update.go:599, 601`; `document_dataset_update.go:961`; `knowledge_compile/writer.go:1146`; `dataset_artifact_service.go`, `document/wiki_refresh.go`, `file/file_commit.go` (availability by `id[]`); `datasetnav.go`; not a dataset: `memory.go:1032` |
| `DeleteChunks` | `pipeline_executor.go:177, 453, 626`; `dataset/crud.go:1009`; `document/document_crud.go:499, 504`; `connector.go:1315`; `handler/dataset.go:1028`; `admin/user_delete.go:479, 503`; `chunk.go:1413`; `knowledge_compile/writer.go` (11 sites); `knowledge_compiler_wiring.go:373`; `wiki_map_store.go`, `wiki_contribution.go:140, 148`; `datasetnav.go` |
| `DropChunkStore` | `service/tenant.go:255`; `admin/user_delete.go:574, 580`; not a dataset: `memory.go:988`, `skill_space.go:574` |

**Order against profile removal.** The router reads the profile row at call time, and three paths remove that row.
Each was read for this design:

| Path | Engine calls | Profile row removed | Safe |
| --- | --- | --- | --- |
| `deleteDataset` (`dataset/crud.go`) | `deleteDatasetEngineData` → `DeleteChunks` (:1009), then the vision drop and the visual-graph wipe | after them, inside the row transaction (:638) | yes |
| admin user delete | `deleteExternalData` (`user_delete.go:330-580`) | after it, in `deleteDatabaseRows` (:793 on) | yes |
| labdata importer rollback | none through the engine | profile before the knowledgebase row | runs with the app stopped (predicate design P2) |

A later change that moves an engine call behind the row delete would send a fork dataset's delete to `ChunkStore`,
which succeeds on a missing collection and leaves the points in `ragflow_<tenant>`. Pins R7 and R8 hold the order.

**Dataset delete does not drop the store.** `deleteDataset` deletes chunks by document and never calls
`DropChunkStore`; only `tenant.go:255` and the user delete do. An upstream dataset's (then empty) collection would
stay after its dataset is deleted. C0 establishes who drops an Infinity table on dataset delete; the Qdrant
collection follows the same caller. If there is none, C3 adds the drop for a profile-less dataset beside the
existing per-dataset drop literal (`user_delete.go:572`), and it is listed as a general finding.

### 3.3 Write side

| Method | Behaviour | Named failure |
| --- | --- | --- |
| `CreateChunkStore` | idempotent create with the vector size; an existing collection with another `q_<dim>_vec` size and zero points is recreated; with points it is refused | `dataset collection holds vectors of another size` |
| `InsertChunks` | creates the collection on first write (size from the first chunk that carries a vector); upsert, `wait=true`; chunks without `id` or `doc_id` are skipped with a warning (Elasticsearch's rule); a chunk without a vector is stored without one; returns an empty id list | whole batch validated before the first request; a transport error after a partial batch is returned, and a re-run is idempotent (same ids) |
| `DeleteChunks` | general condition translation (§3.4 filters), exact count before a `wait=true` filtered delete; a missing collection deletes 0; an empty id list is an error (Elasticsearch's rule) | unknown condition shape → `ErrUnsupported` with the shape |
| `UpdateChunks` | scroll the matching points, merge `newValue` (`remove`, `add` as in Elasticsearch), then: payload write; and, when a lexical source field or `q_N_vec` changed, a vector write with `lexical` and `lex_terms` recomputed from the merged payload. Missing collection: `types.ErrIndexNotFound`. A condition without clauses is refused, so it can never rewrite a whole collection | the two writes are not one transaction: a failure between them leaves payload and `lexical` out of step for the touched points; the same update re-run repairs it. Recorded, not hidden |
| `DropChunkStore` | drops the dataset's collection; missing is success | — |
| `GetChunk` | retrieve by `StorageID`, payload plus vector under its `q_<dim>_vec` key | another dataset's id reads as absent |

`lexical` and `lex_terms` are pure functions of the payload: whitespace split of the seven token fields (they arrive
tokenized, as for Elasticsearch), a 32-bit hash of each token as the sparse index, weight = Σ over fields of
boost × tf-part, where the tf-part is min(tf, 1) for `*_tks` and keyword fields and tf / (tf + 1.2) for `*_ltks`. No
tokenizer runs in the engine. The spec gets a version constant stamped on each point (`lexical_spec_kwd`), so a later
change is detectable. `Client` gains a second validated point path for dataset collections; the fork's three-vector
rule is untouched.

### 3.4 Search side

| Request | Qdrant request | Deviation from Elasticsearch |
| --- | --- | --- |
| No match expression (listing, id scans, vector hydrate) | scroll with the translated filter; exact total by count; `OrderBy` sorted client-side over the matched set; offset and limit applied after | cost is linear in the matched set (downside 4) |
| `[MatchDense]` | nearest on `q_<dim>_vec`, `score_threshold` = `similarity`, limit = `TopN`, scope filter | none intended |
| `[MatchText, MatchDense, Fusion]` with the recall weights `"0.001,1"` | two queries with the scope and lexical filter: the dense query (with its threshold), then the sparse query; the result is the dense hits in dense order, followed by lexical matches not already present, up to the limit | the order inside the lexical-only tail comes from the sparse score, and the 0.001 × text term inside the dense part is dropped |
| `[MatchText]` | sparse query on `lexical` (query terms × boosts), scope and lexical filter | scores are idf × the tf-part above, not Elasticsearch's per-field best-fields score (downside 2) |
| `Fusion` with any other weights (GraphRAG) | **refused by name** in unit 7 | gap 2 |
| `RankFeature` | accepted; `pagerank_fea` and `tag_feas` are returned in each hit; not applied to the candidate order | to confirm in C0 that Elasticsearch's rank-feature clauses do not change the candidate cut under the recall weights |

- **Why the hybrid row is a union.** Elasticsearch gets both a top-level `knn` and the `query`
  (`elasticsearch/chunk.go:1345-1386`, by reading). By Elasticsearch's documented behaviour (by docs) that returns
  the kNN hits and the query's matches together, scores added. So a chunk that matches the text but falls under the
  kNN `similarity` floor still comes back, at the tail. A dense-only mapping would drop those, and `Total == 0` would
  trigger the relaxed retry more often than on Elasticsearch.
- **Lexical filter.** The `query_string` text is parsed into its top-level clauses; each clause becomes "any of these
  terms" on `lex_terms` (a phrase: all of its terms; slop is not checked); `minimum_should_match` becomes a
  `min_should` count over the clauses (by docs). A string the parser does not recognise is an error naming the
  position, never a silent approximation. The parser covers exactly the nine shapes `QueryBuilder` emits
  (`query_builder.go:354-612`); each is a pin cell.
- **Filters.** `kb_id`, term and terms, `and`, `or`, `exists`, `must_not`, and the `available_int` rule (0 → below 1;
  otherwise not below 1), as `buildBoolQueryFromConditionRaw` and the fork's `_build_filter` both do. `id` maps to
  point ids. The engine adds no default `available_int` filter (Elasticsearch's rule; the caller adds it).
- **Multi-dataset.** One `GET /collections`, then one query per existing `(index, dataset)` collection, merged by
  score; a missing collection is skipped, as in Infinity. Hits carry `_id`, `_index` (the collection) and `_score`.
- **Total.** Exact for listings. For match queries it is the number of candidates returned for
  limit = max(`TopN`, offset + limit). Callers use it for "zero → retry" and paging.
- **`KNNScores`.** One query per `_index` with the candidates' point ids as filter, returning the similarity in the
  convention `RerankWithKNN` expects from Elasticsearch. Which convention that is (raw cosine or Elasticsearch's
  rescaled `_score`) is a C0 item; the pin compares against a hand-computed cosine.
- **Not implemented, refused by name:** `RunSQL`, `SearchByRegexp` (absent, so the caller's
  `ErrRegexpNotSupported`), `IndexDocument`, `DeleteDocument`, `BulkIndex`, memory and skill indices.

### 3.5 Downside evaluation

Severity: **major** = a reason not to build this, or a risk to existing data; **medium** = a cost or deviation the
operator should know; **low** = recorded.

| # | Area | Finding | Severity | Evidence or gate |
| --- | --- | --- | --- | --- |
| 1 | Index layout | One collection per upstream dataset. By docs, Qdrant's guidance prefers few collections; each one carries fixed overhead (segments, WAL). Fine at lab scale (14 collections today); a tenant with hundreds of upstream datasets would feel it | medium | C0 gate G5 measures an empty and a small collection's disk and memory on the lab server |
| 1b | Payload schema | Elasticsearch types fields by suffix (`_tks`, `_kwd`, `_int`, `_flt`, `_dt`, `_fea`, `_feas`, `q_*_vec`); Qdrant's payload is schemaless JSON. Chunks are stored as sent, with no renames (Infinity renames; this surface does not). Consequences: `tag_feas` is a plain object and `pagerank_fea` a number, scored in Go, not by the server; `position_int` stays a nested array; `*_dt` values are strings, so a date range filter needs its own index and is refused by name until C0 lists a caller; a filter on a field without a payload index is a scan (by docs). Selects: `row_id()` is ignored, `_score` is filled per hit, `q_<dim>_vec` returns the vector | low to medium | C0's shape table fixes the index list; pins C1a, C2j |
| 2 | Full-text semantics | No server-side analyzer or `query_string`. Terms and `minimum_should_match` are reproduced exactly as a filter; phrase slop is not; text-only ranking is an approximation of Elasticsearch's scoring | medium | by reading §2.2; Infinity and the OceanBase family already differ from Elasticsearch in the same places |
| 3 | Ranking parity | Hybrid retrieval's final order comes from Go's rerank, so it is engine-independent given the same candidates. The candidate set can differ at the edges (item 2, and the dropped 0.001 text term). **Parity against Elasticsearch is not evidenced**: the lab stack has neither Elasticsearch nor Infinity | medium | unit 7 evidences the filter semantics against a Go reference evaluator over fixtures, not against a live Elasticsearch. A side-by-side run is a separate measurement, design first |
| 4 | Sorted listing | A dataset-wide sorted listing reads and sorts the whole matched set client-side (by docs: Qdrant orders by one indexed key only) | medium | document-scoped listings are bounded by the document; the deploy unit times one dataset-wide listing |
| 5 | Storage | Tokens are stored three times per chunk: the token strings, `lex_terms` and the `lexical` vector | low to medium | measured in G5 on a parsed test document |
| 6 | Update atomicity | `UpdateChunks` on lexical fields is two writes (§3.3) | medium | named failure state; pinned by an injected failure |
| 7 | Sparse or BM25 | `modifier: idf` gives idf; tf saturation is client-side and has no length normalisation; 32-bit token hash collisions are possible (the fork accepts the same) | low | by docs and `text_lexical.py` |
| 8 | Delete and update by document | Filtered delete and payload writes on an indexed `doc_id`; counts are exact at the time of the count, as on the fork surface | low | `COVERAGE.md` semantic notes apply unchanged |
| 9 | Tenant isolation | The collection name contains tenant and dataset; hits are re-checked against `kb_id`. As with every engine, the caller authorises the ids | low | `COVERAGE.md` "No tenant authorization is inferred" |
| 10 | The 27 fork datasets | No data change: their collections are neither written nor reconfigured by the new code. The risks are a mis-route in the router (including a delete routed after its profile row is gone, §3.2) and the dispatch changes of §4. Both are pinned with fork mode on; the deploy unit prechecks that no dataset lacks a profile and diffs every existing collection's point count and config before and after | low, given those pins and checks | baseline of §2.1; pins R1-R10, D1f-D1k, P1a |
| 11 | Per-call predicate read | One primary-key read per engine call in fork mode | low | predicate design D4 |
| 12 | Upstream PR fit | `ChunkStore` has no fork dependency and follows Infinity's per-dataset shape. Open points for upstream: the collection name, the lexical spec, and the feature gaps below. The fork-mode signal must leave "engine is qdrant" before the PR (predicate design D1); unit 7 does not change that | medium | §9 |

Named feature gaps for an upstream dataset on Qdrant after unit 7 (each refused by name, none silent):

| Gap | Upstream feature affected | Closing it |
| --- | --- | --- |
| 1 | Text-to-SQL chat over table-parser datasets (`RunSQL`) | no SQL in Qdrant; needs its own design or stays a documented limit |
| 2 | GraphRAG search (fusion with caller weights, `weight_flt` ordering) | a server-side weighted query (by docs: formula scoring), after its gate |
| 3 | Dataset-structure graph (engine allow-list) | add `qdrant` to the allow-list once its shapes are in C0's table |
| 4 | Regexp grep in agentic retrieval | by docs, Qdrant has no regexp match; stays `ErrRegexpNotSupported` |
| 5 | Knowledge compile, wiki, dataset navigation, agentic retrieval | expected to work through the general translation, but **not pinned in unit 7**; a shape outside the translation is refused by name. C0's table decides which sites get pins now |

**Verdict: no major downside.** Nothing here endangers the fork datasets or makes the surface unfit for upstream.
The honest limits are items 2 and 3 (approximate text-only ranking, parity not measured) and gaps 1-5. Gaps 1, 2 and
5 are a reduction against "all upstream features" for upstream datasets on this engine, so they are put to the
operator in §10 rather than decided here.

## 4. Per-dataset dispatch (Q4)

The predicate's premise changes: with fork mode on, a dataset without a profile row is now a supported upstream
dataset. The eight sites:

| # | Site (HEAD) | Today | After | Data in hand |
| --- | --- | --- | --- | --- |
| 1 | `handler/dataset.go:254` `CreateDataset` | fork route when fork mode is on | by the `dataset_kind` query value (§5.1) | no dataset yet |
| 2 | `service/dataset/crud.go:66` `CreateDataset` | refuses in fork mode | refusal removed | only the handler calls it (§1) |
| 3 | `handler/dataset.go:517` `UpdateDataset` | fork route in fork mode | fork route when `forkprofile.Config(trimmed id)` finds a profile; else upstream's route | path id |
| 4 | `handler/dataset.go:1056` `CheckEmbedding` | fork check in fork mode | same rule as 3 | path id |
| 5 | `handler/document.go:1144` `uploadNameRefusal` | fork's 255 bytes in fork mode | takes the dataset: fork rule when it has a profile, else upstream's 255 characters | `uploadEmptyDocument` and `uploadWebDocument` hold `kb` (read); `uploadLocalDocuments` :1064 to confirm in D1 |
| 6 | `handler/document.go:1705` `UpdateDatasetDocument` | fork route in fork mode | same rule as 3 on the dataset path id | path ids |
| 7 | `service/document/document_dataset_update.go:601` `validateDocumentName` | fork byte rule in fork mode | by `forkprofile.Of(doc.KbID)` | `doc` |
| 8 | `document_dataset_update.go:889` `checkRename` | on Qdrant, refuses a rename of an indexed document | fork dataset: unchanged. Upstream dataset: no probe, upstream's rename path runs and `ChunkStore.UpdateChunks` rewrites the titles | `doc` |

Rules that apply to all of them:
- The decision uses the **trimmed** id; the fork route still receives the raw id, as today. Without the trim, an id
  with stray spaces would find no profile, go to upstream's route, be trimmed there and reach a fork dataset through
  upstream's writer.
- An id with no profile row (unknown, malformed, or an upstream dataset) takes upstream's route and gets upstream's
  answer. That changes the wording of "no such dataset" answers in fork mode from the fork's to upstream's. It is a
  small deviation from L31's parity and is in §10.
- The profile read now comes before the route's own authorisation. A caller without access can tell from the wording
  whether a foreign id is a fork dataset. Both routes still refuse. Recorded as a low risk (§11).
- Upstream's document PATCH keeps its backstop `forkprofile.Guard(dao.ErrForkDocumentPatch)`
  (`document_dataset_update.go:253`). Upstream's dataset update has one non-test caller, the handler, so site 3 is its
  only gate; no second guard is added.
- Site 8 corrects the enumeration's 4c: the rename refusal is not an engine capability once upstream datasets have
  their own collections. Left as is, the probe would look in `ragflow_<tenant>`, find nothing, and rename in SQL only,
  leaving stale titles in the dataset's collection.

`ForkSettingsMode` then has no dataset-kind reader left. It stays for `ListDatasets` (`crud.go:873`, already per
dataset) and `wireForkModels`. `forkmode.Enabled()` sites of predicate design §2 are unchanged.

Engine-capability checks that stay engine checks: `admin/user_delete.go:341` (memories), `:572` (drop the store per
dataset; correct for both kinds through the router).

## 5. Create, update and web

### 5.1 Create (Q2)

`POST /api/v1/datasets?dataset_kind=<value>`, read and validated before the body:

| `dataset_kind` | Fork mode on | Fork mode off |
| --- | --- | --- |
| absent | fork route (today's behaviour; the production fork's API clients send none) | upstream route |
| `fork` | fork route | refused, 101: fork datasets need fork mode |
| `upstream` | upstream route: allow-list, `CreateDatasetRequest`, `DatasetService.CreateDataset`, no profile row | upstream route |
| anything else, or repeated | refused, 101, naming the two values | same |

- The kind is never inferred from the body. A `parser_id` that is also a fork method name (enumeration U4) creates
  what the query value says.
- Neither body changes: the fork validator still sees the raw bytes, upstream's allow-list still sees upstream's
  fields. That is why the kind is a query value and not a body field: a body field would have to be cut out of the
  raw bytes before the fork validator (`extra="forbid"`), and re-serialising breaks the raw-body rule of L31.
- Both branches run the quota check (`datasetAppQuotaRefused`); the fork branch already does.

### 5.2 Update

- Backend: sites 3, 4 and 6 of §4. Upstream's `UpdateDataset`, `CheckEmbedding` and document PATCH serve upstream
  datasets unchanged.
- An upstream dataset's embedding model change follows upstream's rule (no chunks yet); the next insert creates the
  collection with the new size (§3.3).

### 5.3 Web (Q3, Q6)

No engine probe and no backend detection (`web/AGENTS.md:42-46`). The user's choice is the only switch.

| File | Change |
| --- | --- |
| `web/src/pages/datasets/dataset-creating-dialog.tsx` | restored byte-identical to `db1cd5929`. Its imports all resolve at HEAD (`ParserTreeSelect`, `buildParserSelectValue`, `useParserSelectHandler`, `ParseType`, `EmbeddingModelItem`), and its i18n keys exist; type compatibility is the unit's first `tsc` check |
| `web/src/pages/dataset/setting/fork-profile/fork-dataset-creating-form.tsx` (new) | today's fork `InputForm`, moved unchanged |
| `fork-profile/dataset-kind-creating-dialog.tsx` (new) | the dialog the page renders: a two-way choice, then upstream's exported `InputForm` or the fork form; submits `(data, kind)` |
| `fork-profile/use-save-dataset-of-kind.ts` (new) | same return shape as `useSaveKnowledge`; posts the body unchanged with `dataset_kind` in the query; navigates to the new dataset on success |
| `web/src/pages/datasets/index.tsx` | two lines: the dialog and the save hook come from the fork-owned files |
| `web/src/hooks/use-knowledge-request.ts` | `useUpdateKnowledge` restored byte-identical to `db1cd5929` (including its unbound `name`, enumeration D5, which stays an upstream PR candidate) |
| `fork-profile/use-update-fork-knowledge.ts` (new) | sends the fork body unshaped (today's HEAD behaviour) |
| `fork-profile/saving-button.tsx` | uses the fork hook |
| `web/src/pages/datasets/use-rename-dataset.ts` | picks the fork or the upstream update function by the row's `fork_profile`. List rows carry it (`crud.go:898-900`, `forkDatasetKeys`; `IDataset.fork_profile`) |
| `hooks/__tests__/use-update-knowledge.test.tsx` | replaced: it pins the raw-body behaviour that moves to the fork hook |

The settings page already dispatches per dataset (`settingPageOf`), so an upstream dataset opens upstream's page and
saves through upstream's restored hook.

## 6. Q1-Q9

| Q | Answer |
| --- | --- |
| Q1 | Upstream surface in the Qdrant connector, one collection per upstream dataset (§3). No major downside; gaps in §3.5 |
| Q2 | Explicit `dataset_kind` query value, validated; absent means fork in fork mode (§5.1) |
| Q3 | One fork-owned dialog renders the choice, then upstream's byte-identical form or the fork form; no probe (§5.3) |
| Q4 | Eight sites move to the per-dataset predicate (§4); the engine itself is routed per dataset (§3.2) |
| Q5 | Done: the predicate is merged (`d6d587e18`); unit 7 builds on it and amends its premise (unit U0) |
| Q6 | Upstream `useUpdateKnowledge` restored byte-identical; fork-owned `useUpdateForkKnowledge`; rename picks by `fork_profile` (§5.3) |
| Q7 | Goldens for upstream create (built-in, pipeline), settings save (built-in, pipeline) and rename, read by Jest and by the Go route tests (unit G1) |
| Q8 | Unchanged: D4's remaining part (no tenant and feature check, no owner grant on the fork create) goes to the register, not into unit 7. The quota part is already fixed |
| Q9 | **Recommendation: keep refusing a mixed selection.** Every site already does: retrieval test, dataset search, agent tool and Dify answer `ErrForkMixedRetrieval`; chat answers the `fork_profile` refusal or `ErrForkChat` (L42). The two kinds are answered by different stacks with different score scales, and upstream itself refuses to mix datasets of different embedding models. Allowing it would need a fusion design of its own. Needs the operator's confirmation, does not block (§10) |

Findings from the Q9 trace, for the register sweep, not fixed here:
- Dify retrieval answers a mixed selection with HTTP 500 (`dify_retrieval_handler.go:274`) where the other sites
  answer a coded refusal.
- Dialog and search-app saves do not check the kinds (`chat.go:247, 929-937`; `search.go:312-327`), so a mixed set
  saves and fails only at question time. Once both kinds exist this becomes reachable from the web.

## 7. Units

Each unit has one job. A unit that fails goes back alone with its record (UNIT, VERDICT, REASON, EVIDENCE, SCOPE).

| Unit | Job | Input | Output | Failure state | Reads output of |
| --- | --- | --- | --- | --- | --- |
| U0 | Amend the premises in the docs | this design | L18 and L42 text in `go_lab_rebase_prompt.md`; predicate design F3, D3 and D5 ("fork mode on ⇒ every dataset profiled" no longer holds; the double read of D5 now has a population); `COVERAGE.md` scope line | a reviewer finds a place that still states the old premise: fix in the same unit | — |
| C0 | Enumerate request shapes and prove the Qdrant capabilities | §2.3, pinned `qdrant-go` | (a) a table consumer × request shape for every `Search`, `UpdateChunks`, `DeleteChunks` site, each marked wire, refuse-by-name or follow-up; (b) a probe log on a throwaway collection for gates G1-G5; (c) the `KNNScores` convention and the rank-feature question of §3.4 | a gate fails: report it with the request and response body before any connector code. G1 or G2 failing reopens the downside verdict | U0 |
| C1 | `ChunkStore` write side | C0 table | create, insert, update, delete, drop, exists, get; wire tests; integration tests | a shape C0 did not list appears: refuse by name and add the row | C0 |
| C2 | `ChunkStore` search side | C0 table, C1's layout | filters, listing, lexical parser, dense, hybrid, text-only, multi-dataset merge, `KNNScores`; wire and integration tests | a `QueryBuilder` shape the parser cannot represent: stop and report, no approximation | C0, C1 |
| C3 | Router and wiring | C1 types | `fork_qdrant_router.go`, `InitDocEngine`, site 8 | a method without a routing rule: compile-time (the router lists every chunk method) | C1 |
| D1 | Dispatch | §4, §5.1 | sites 1-7, the query-value validation, the removed refusal | a ninth dataset-kind reader is found: add it to §4's table in the same unit | U0 |
| W1 | Web | §5.3 | the files of §5.3, Jest tests, `tsc`, lint | the upstream dialog does not type-check at HEAD: report the error; the fix must not edit the upstream file | — |
| G1 | Wire goldens | D1, W1 | golden files in `internal/service/dataset/testdata/` and the tests on both sides that read them | one half cannot produce the golden's bytes: the golden is wrong or a side is; report which | D1, W1 |
| P1 | Deploy and live acceptance | all | backup, snapshot, build, deploy, the acceptance run, the after-snapshot | any existing collection's point count or config differs with no ingestion running: stop, restore, report | all |

C1-C3, D1 and W1 touch disjoint files and can run in parallel once U0 and C0 are reviewed. Reviews: C1, C2 and C3
are complex tier (wire contract, new guard); D1 complex (guards); W1, G1, U0 regular.

C0 gates on the pinned server:
- G1: `min_should` filter over keyword `match` conditions on an array field.
- G2: sparse query on a named sparse vector with `modifier: idf` plus a filter; dense query with the same filter and
  a `score_threshold`.
- G3: dense query restricted to a list of point ids returns each id's similarity (for `KNNScores`).
- G4: a collection created with one named dense vector accepts points that omit it.
- G5: disk and memory of an empty and of a small dataset collection.

P1 precheck, before the build is deployed (read-only):
- every `knowledgebase` row of any status has a profile row. A row without one would move from the bounded surface
  to `ChunkStore` at deploy. The predicate design counted 27 of 27 **valid** datasets; other statuses were not
  counted;
- every `kb_id` present in a `ragflow_<tenant>` collection belongs to a profiled dataset. Known exception to clear
  first: `ragflow_trial-tenant` holds 6 points of `kb_id` `trial-kb` (measured), a conformance leftover with no
  dataset behind it as far as this design checked.
Either check failing stops the deploy and goes to the operator.

P1 acceptance (lab, fork mode on, no ingestion task RUNNING before the deploy):
1. Snapshot every collection's point count and config; back up MySQL.
2. Create one fork dataset and one upstream dataset from the web, each with its own form.
3. Upstream dataset: parse one document with a built-in parser and one through a pipeline; list, edit, disable and
   delete a chunk; retrieval test; one chat turn; rename the document; set and clear pagerank; delete the document;
   delete the dataset (its collection is gone, by the caller C0 names in §3.2).
4. Fork datasets: one retrieval per test dataset, unchanged; the P5 U2 smoke.
5. A chat that selects both kinds is refused with the recorded wording.
6. Scan API and ingestor logs for `byte drift|traceback|panic`; compare the snapshot.

Upstream's Go pipeline has never run in the lab (every dataset so far is a fork dataset). Step 3 is its first run
there, so missing parser models or resources in the lab image would surface in P1, not earlier (§11).

## 8. Pin table

One pin per cell. A row whose shape lists several values is that many pins, counted in brackets. "Mutant" is the
change that must turn the pin red. **[I-Q]** = integration tier against the lab's
`qdrant-go` (container IP, throwaway `chunks_…` collections; never `localhost:6333`, which is production);
**[I-M]** = integration tier against lab MySQL; no mark = unit tier.

| Pin | Shape | Path | Mutant |
| --- | --- | --- | --- |
| R1 | chunk method, fork dataset | router → bounded surface only | route by "collection exists" instead of the predicate |
| R2 | chunk method, upstream dataset | router → `ChunkStore` only; no request names `ragflow_<tenant>` | forward to the embedded engine |
| R3 | `Search` with `KbIDs` of both kinds | `ErrForkMixedRetrieval`, no request | treat `ForkSome` as `ForkNone` |
| R4 | predicate read error | call fails, no request | swallow the error |
| R5 | fork mode off | no fork-table statement (failing GORM callback), `ChunkStore` | call the DAO directly |
| R6 | each of the five chunk write methods for a fork dataset [5] | today's answer of the bounded surface (`unsupported` for insert and create) | route that method without the predicate |
| R7 | `deleteDataset` of a fork dataset | every engine call is recorded before the profile row's delete | move the engine delete behind the transaction |
| R8 | admin user delete with a fork dataset | same order | same |
| R9 | empty `datasetID`; memory or skill `baseName` [3] | bounded surface's refusal, no predicate read, nothing on `ChunkStore` | send profile-less calls to `ChunkStore` unconditionally |
| R10 | `Search` on a dataset index with empty `KbIDs` | refused by name | forward to either surface |
| C1p | `ChunkStore` called directly with an empty `datasetID` or a non-dataset `baseName` [2] | refused by name, no request | compose a collection name anyway |
| C1a | insert, chunk with vector | point: named vector, `lexical`, `lex_terms`, `kb_id`, `available_int` 1 | drop the `kb_id` stamp |
| C1b | insert, chunk without `id` or `doc_id` | skipped, others written | write it |
| C1c | insert, chunk without vector | stored without a dense vector | reject it |
| C1d | insert into a missing collection | created with the first vector's size | require a prior create |
| C1e | insert, vector of another size, collection has points | named refusal | recreate the collection |
| C1f | delete by `doc_id`, `doc_id[]`, `id[]`, `{id[], doc_id}`, `kb_id` [5] | filtered delete, exact count | drop that key from the filter |
| C1g | delete with an empty id list | error | delete nothing and succeed |
| C1h | update availability by `id[]` and by `doc_id` | payload write only | recompute vectors |
| C1i | update title fields by `doc_id` (rename) | payload and `lexical`, `lex_terms` recomputed | payload only |
| C1j | update content and token fields by `id` (chunk edit), with `q_N_vec` | payload, dense and `lexical` rewritten | keep the old dense vector |
| C1k | update `{kb_id}` → `pagerank_fea`; `{exists}` → `{remove}` | set and removed | `remove` sets null |
| C1l | update with no clause | refused | run it |
| C1m | update, second write fails | error returned; re-run converges | swallow the second error |
| C1n | drop, exists, get of another dataset's id | dropped; true or false; absent | read across datasets |
| C1o | lexical spec: seven fields, boosts, tf-parts | fixed sparse vector for a fixture chunk | change one boost |
| C2a | listing by `doc_id`, four-key order, offset and limit | exact window and total | sort by the first key only |
| C2b | listing with `must_not exists`, `id[]`, `available_int` 0 and 1 | Elasticsearch's truth table | invert the `available_int` rule |
| C2c | dense only, `similarity` threshold | hits above it, `_score`, `_id`, `_index` | drop the threshold |
| C2d | hybrid, recall weights, `minimum_should_match` 0.3 / 0.1 / 0 [3] | candidates = reference evaluator's set, dense order | ignore `minimum_should_match` |
| C2d2 | hybrid, a chunk that matches the text but is under the dense threshold | returned after the dense hits | return the dense hits only |
| C2e | each of the nine `QueryBuilder` shapes | parsed clauses equal the fixture | treat a phrase as one term |
| C2f | unparseable query text | error naming the position | fall back to dense only |
| C2g | text only | sparse query, lexical filter, descending score | no filter |
| C2h | fusion with other weights | refused by name | run it as the recall pair |
| C2i | two datasets, one without a collection | merged hits, missing one skipped | fail on the missing collection |
| C2j | vector hydrate: `id[]`, select `q_N_vec` | vectors under the selected key | omit the vector |
| C2k | `KNNScores` for returned candidates | each id's similarity in the agreed convention | return the first search's `_score` |
| C2l | **[I-Q]** insert → hybrid search → `KNNScores` → delete on the pinned server | round trip with real scores | omit `lex_terms` on insert: the hybrid search returns nothing |
| C2m | **[I-Q]** gates G1-G4 as tests [4] | pass on 1.19.0 | create the collection without `modifier: idf` (G2), without the keyword index (G1), with the id filter dropped (G3), with the vector made required by the client (G4) |
| D1a | create, `dataset_kind=upstream`, golden U1 | upstream route, no profile row | default an unknown value to fork |
| D1b | create, absent, fork mode on, fork golden | fork route, profile row | default to upstream |
| D1c | create, `fork`, fork mode off | 101 | create an upstream dataset |
| D1d | create, invalid or repeated value | 101, nothing written | take the first value |
| D1e | create, `upstream`, `parser_id` equal to a fork method name | upstream dataset | infer the kind from the parser id |
| D1f | update: fork dataset / upstream dataset / unknown id / fork dataset's id with spaces [4] | fork route / upstream route / upstream answer / fork route with the raw id | engine-wide test (first three); decide on the raw id (fourth) |
| D1g | `CheckEmbedding`, both kinds | fork check / upstream check | engine-wide test |
| D1h | upload name of 255 characters and more than 255 bytes × both kinds × three upload routes [6] | fork: refused; upstream: accepted | engine-wide test |
| D1i | document PATCH, both kinds | fork route / upstream route | engine-wide test |
| D1j | document rename name check, both kinds | byte rule / rune rule | engine-wide test |
| D1k | rename of an indexed document, both kinds | fork: `errRenameIndexed`; upstream: titles rewritten | probe for every dataset |
| D1l | **[I-M]** create both kinds, then update each, on lab MySQL with the real validator | rows as designed; each update takes its kind's route | skip the profile row in the fork create: its update takes upstream's route |
| W1a | dialog, upstream choice, built-in | body = golden U1, kind `upstream` | send the fork body |
| W1b | dialog, upstream choice, pipeline | body = golden U2 (no `parser_id`) | keep `parser_id` |
| W1c | dialog, fork choice | body = `fork_settings_create.json`, kind `fork` | add `parse_type` |
| W1d | upstream dialog file | byte-identical to `db1cd5929` (hash check in the test) | any edit |
| W1e | settings save, upstream built-in and pipeline | bodies = goldens S2, S3 | skip `normalizeParserConfig` |
| W1f | settings save, fork | bodies = the two existing fork goldens through the fork hook | route through the upstream hook |
| W1g | rename from the list, both kinds | fork: `{name}` raw; upstream: golden R2 | pick the hook without `fork_profile` |
| G1a | goldens U1, U2, S2, S3, R2 on the Go side | each passes upstream's allow-list and reaches the service unchanged | add a fork-only key to a golden |
| P1a | **[I-Q]** deploy control | every pre-existing collection's point count and config equal before and after | control run of the diff itself: one point added to a scratch collection between two snapshots must be reported |

Cells with no pin, on purpose: knowledge compile, wiki, navigation, agentic and GraphRAG shapes (gap 5; C0 decides),
and ranking parity against Elasticsearch (downside 3).

## 9. Upstream-PR notes

Not for now (operator, 2026-11-17: "not yet"). Recorded so the later PR does not start from zero.

- PR content: `ChunkStore`, the metadata store, the pure helpers and their wire tests. The fork's bounded surface,
  the fence, the vision store and the router stay out.
- Before the PR, the fork-mode signal must move off "engine is qdrant" (predicate design D1). Until then a pure
  upstream deployment on Qdrant would run with fork mode on. It would work (no profile rows, every dataset on
  `ChunkStore`) but read fork tables.
- Points upstream will likely ask about: the collection name (`chunks_` prefix exists for the lab's predicates;
  upstream may prefer Infinity's plain `<base>_<dataset>`), collection-per-dataset against payload multitenancy, the
  lexical spec, and gaps 1-4.
- PR candidates found on the way: enumeration D5 (unbound `name` in `useUpdateKnowledge`), D6 (`UpdateDataset`
  audits as `create_dataset`), D7 (create form does not require `pipeline_version_id`).

## 10. Operator questions

None blocks the start of U0 and C0.

1. **Gaps for upstream datasets on Qdrant** (§3.5): accept that unit 7 ships without text-to-SQL (gap 1), GraphRAG
   search (gap 2), and without pins for compile, wiki, navigation and agentic retrieval (gap 5)? Each is refused by
   name where it does not work. If any must be in unit 7, it becomes a further connector unit.
2. **Q9**: confirm that a mixed fork and upstream selection stays refused.
3. **Default kind**: confirm that a create without `dataset_kind` stays a fork create in fork mode, so existing API
   clients of the fork keep working. The alternative (absent = upstream) would keep upstream's web request untouched
   but break those clients.
4. **Unknown ids**: accept that an id without a profile row gets upstream's wording on update, embedding check and
   document PATCH (§4).

## 11. Open risks

- The Qdrant capabilities behind §3 are by docs until C0's gates pass on 1.19.0. G1 or G2 failing reopens the verdict.
- The `query_string` parser is the densest piece of new logic. Its fidelity is bounded by pins C2d-C2f, and by the
  rule that an unknown string is an error.
- Parity with Elasticsearch is argued from the code path, not measured (downside 3).
- Upstream's Go ingestion has not run in the lab; P1 may find missing models or resources unrelated to the connector.
- `UpdateChunks` is two writes (downside 6).
- The profile read before authorisation gives a caller the kind of a foreign dataset id through the error wording
  (§4). Low; it does not give access.
- Collection count per tenant (downside 1) has no bound in code.
- A hand-typed `chunks_…` name passes the fork migration scripts' own predicate (§3.1); runbook note only.

## Register candidates

- Dify retrieval answers a mixed selection with HTTP 500 (§6).
- Dialog and search-app saves accept a mixed dataset set (§6).
- Enumeration D4's remaining part (Q8).
