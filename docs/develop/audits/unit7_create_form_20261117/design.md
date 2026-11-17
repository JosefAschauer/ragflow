# Unit 7 design v3.1: both create forms; upstream-profile datasets on the lab's Qdrant engine (2026-11-17)

v3.1 applies the five findings of the sol review of C0 and v3 (`c0_v3_review_sol.md`, ACCEPT WITH FIXES). Each was
checked at its cited lines first; all five hold. The resolutions are in §12d. In short: default 5 is gone
(coordinator default 7), gaps 7 and 8 are settled refusals (default 8), U4 is retargeted at the live `list_chunks`
path, the navigation gate also covers `ListChildren`, and the Elasticsearch score scale is now documented, not
recalled.

v3 takes the eight rows that C0 found uncovered (U1-U8, `c0/c0_report.md` r2, `8faf93fe9`) and the C0 author's three
additions. Each row was re-read at its cited lines on branch `lab/u7-create-forms` before it was taken; all eight
hold. The resolution per row is in §12c. Gates G1-G4 passed on qdrant-go 1.19.0 and G5 is measured, so the "by docs"
marks on those capabilities are now "measured (C0)". v3 recommended dropping coordinator default 5; that is decided
(default 7) and applied in v3.1.

v2 folds review r1 (astra, `design_review_r1_astra.md`, `713580751`, SHIP WITH FIXES). Every finding was re-read at
its cited lines before it was accepted; all twelve (F1-F8, R1-R4) hold. The resolution per finding is in §12. v2 also
records the coordinator defaults of `../seam_audit_20261114/all_dataset_decisions.md` (`aaa7da0eb`) in §10.

v2.1 folds review r2 (astra, `design_review_r2_astra.md`, `fce66b6f2`, SHIP WITH FIXES). The fold-ins N1-N5 are
binding. Each was re-read at its cited lines on `fce66b6f2` before it was folded in, and all five hold. The places
each one changes are listed in §12b. v2.1 also records coordinator defaults 5 and 6 (`1003adc56`). No r1 resolution
changes.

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
  new collection per upstream dataset, separate from the fork's collections. Six medium downsides and eight named
  feature gaps are listed in §3.5. Text-to-SQL, GraphRAG search and wiki search over an upstream dataset are refused
  at the feature's entry with a message the user sees (§3.4b); nothing falls back silently.
- Coordinator defaults 6, 7 and 8 are recorded (§10).
  - Default 6: wiki search over an upstream dataset is refused by name. That covers the agent's `wiki_query` tool
    (§3.4b).
  - Default 7: default 5 is dropped. An upstream dataset on Qdrant may use the table parser; the `text_to_sql` chat
    gate stays for a field map written outside Go.
  - Default 8: dataset navigation with keywords and the wiki graph with keywords are refused by name. With wiki
    search they share one follow-up, per-field lexical indexing.
  - One point is left for the operator's information (§10): dense scores are raw cosine, while Elasticsearch
    rescales (RC-184).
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
  is an explicit type. It holds the bounded engine and the `ChunkStore` in **named fields, not embedded**, and
  implements every `engine.DocEngine` method itself, so a method without a routing rule does not compile (review R1).
  For each call it asks the fork predicate and forwards:

| Method | Decision | Fork profile | No profile |
| --- | --- | --- | --- |
| `CreateChunkStore`, `InsertChunks`, `UpdateChunks`, `DeleteChunks`, `DropChunkStore`, `ChunkStoreExists` | `forkprofile.Of(datasetID)` | bounded surface (today's answer, including the refusals) | `ChunkStore` |
| `GetChunk(datasetIDs)`, `Search(req.KbIDs)` | `forkprofile.Scope(ids)` | `ForkAll` → bounded surface | `ForkNone` → `ChunkStore`; `ForkSome` → `dao.ErrForkMixedRetrieval` |
| `Search` with no `KbIDs`, or a non-dataset index (memory, skill) | none | — | bounded surface, which refuses them today |
| `KNNScores` | none | — | `ChunkStore` (only upstream retrieval reaches it; each hit's `_index` must be a `chunks_` collection) |
| Metadata methods, pure helpers, `Ping`, `GetType`, `SupportsPageRank`, `FilterDocIdsByMetaPushdown` | none | bounded engine (kind-neutral) | bounded engine |
| `RunSQL`, `IndexDocument`, `DeleteDocument`, `BulkIndex` | none | bounded engine's refusal | same |

Optional interfaces. Promotion through embedding would have passed every one of them on without the predicate. The
router implements only the ones in this table, each with its gate; a consumer's type assertion on any other fails, as
it does today on engines that lack it.

| Optional interface (asserted at) | Router | Gate |
| --- | --- | --- |
| `indexedChunkProbe.DocumentChunksIndexed` (`document_dataset_update.go:894`) | passed on | fork dataset only; a profile-less dataset gets a named error (it is not asked after §4 site 8) |
| `visualGraphWiper.WipeVisualGraph` (`crud.go:592, 678`; `forkrun/visualgraph.go:166`; `ingestion/service/fork_visual_graph.go:507`) | passed on | fork dataset only, by the predicate on its dataset argument |
| `ownerDetacher` (`forkrun/purge.go:133`) | passed on | same |
| `forkEmbeddingStore` (`dataset/fork_embedding_check.go:88`) | passed on | same; C3 reads its method set and gates each method that names a dataset |
| `VisionStore() *qdrant.Client` (`forkrun/purge.go:66-76` `engineVision`; `dataset/fork_vision_settings.go:52-62` `forkVisionStoreOf`) (review r2 N1) | passed on | none at the router, because it is kind-neutral (the shared vision client). Its consumers already gate by profile (`purge.go:283, 298`) and by fork mode. If it were withheld, a fork dataset delete would leave its vision collection and legacy vision points, a document disable would leave its vision points available, and every fork vision-settings change would be refused `fork_vision_store` |
| `datasetFeatureGate` (new, §3.4b) | implemented | answers for profile-less datasets |
| `chunkPagerankAdjuster` (`chat_session.go:945`) | not implemented | Qdrant has none today; callers take the `GetChunk` and `UpdateChunks` path |
| `regexpSearchable` (`agentic_rag/grep_service.go:77, 256, 353`) | not implemented | callers answer `ErrRegexpNotSupported` |
| `InsertChunksNoRefresh` (`pipeline_executor.go:115`) | not implemented | callers use `InsertChunks`; every write waits |

- A predicate read error fails the call (fail closed, predicate design D6). With fork mode off the predicate answers
  "none" without a read, so every dataset takes `ChunkStore`.
- With fork mode off that branch is not reachable in production today: fork mode is on exactly when the engine is
  qdrant (`forkmode.go:31-39`), and the router exists only in the qdrant case. It becomes reachable when the signal
  moves to its own key (§9). Pin R5 covers it as a unit pin with this note (review R3).
- Admission. A profile-less, non-empty `datasetID` on a dataset index is admitted to `ChunkStore`; that includes an
  id that names no dataset, and a fork dataset whose delete has just committed (review R2). To keep such a call from
  creating a collection, the two creating methods (`CreateChunkStore`, and `InsertChunks` into a missing collection)
  also require the `knowledgebase` row and refuse by name without it. Residual (corrected by code review r1 finding 2): the
  row exists until the dataset delete commits, so a write in flight can recreate and fill the collection after the
  delete's first drop; `deleteDataset` therefore drops the collection again after the commit, after which no write
  can recreate it. Never fork data. Further
  rules:
  - an empty `datasetID`, or a `baseName` that is not `ragflow_<tenant>` (memory and skill indices), skips the
    predicate and goes to the bounded surface, which refuses it as today;
  - `ChunkStore` itself refuses the same two shapes by name, for a deployment without the router;
  - a `Search` on a dataset index with empty `KbIDs` is refused by name by the router. It is not sent anywhere,
    because either surface would answer it with a silent empty read for the other kind. C0 checked every `Search`
    site (`c0_report.md` §3.2): one dataset caller sends no `KbIDs`, and it swallows the error (U3).
  - **U3, `structureNodeLoader`** (`agentic_rag/tool_navigate_structure.go:761-776`, the snippet pass of
    `navigate_structure`): it sends `Filter {id: ids}` with no `KbIDs` and turns an error into nil. Under the rule
    above an upstream dataset would get a silently empty snippet pass. Resolution: its only caller,
    `readStructureDocCore` (:729), already holds `datasetIDs` and uses them for the structure read (:201). It passes
    them on, and the loader sets `KbIDs`. The request then routes like every other id listing and `ChunkStore`
    serves it, so no refusal reaches the swallowing caller. Narrowing an id lookup to the datasets the ids came from
    changes nothing on other engines.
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

**Dataset delete drops the upstream store, in the delete path itself (review F5).** Today `deleteDataset` deletes
chunks by the document list (`crud.go:579-583`, `:1003-1009`) and never calls `DropChunkStore`. At `db1cd5929` no
upstream caller drops a per-dataset store on dataset delete either (the callers are user delete, tenant, memory and
skills), so Infinity keeps the table. Rows that are not keyed by a document survive the `doc_id` delete as well, for
example navigation cluster rows, whose `doc_id` is the dataset id (`datasetnav.go:916-917`). The design:

- `deleteDataset` calls `DropChunkStore(ragflow_<tenant>, kb.ID)` for a **profile-less** dataset on the qdrant
  engine. It runs after `deleteDatasetEngineData`, before the row transaction (pin R7's order is kept), and also
  when the dataset has no documents.
- It uses the profile `deleteDataset` already loaded (`crud.go:539`), so there is no extra read.
- A failed drop stops the delete before any row is removed; the delete can be retried, and the drop is idempotent.
- The earlier idea of placing it beside `user_delete.go:572` was wrong: `DeleteDatasets` never reaches that code.
- Infinity's leftover table on dataset delete is an upstream finding, listed under the register candidates.

### 3.3 Write side

| Method | Behaviour | Named failure |
| --- | --- | --- |
| `CreateChunkStore` | idempotent create with the vector size; an existing collection with another `q_<dim>_vec` size and zero points is recreated; with points it is refused | `dataset collection holds vectors of another size` |
| `InsertChunks` | creates the collection on first write when the batch carries a vector (size from the first such chunk); upsert, `wait=true`; chunks without `id` or `doc_id` are skipped with a warning (Elasticsearch's rule); into an existing collection a chunk without a vector is stored without one; returns an empty id list | a batch **without any vector into a missing collection is refused by name** ("the dataset's store does not exist yet; create it with the embedding size first"): the engine cannot know the dense size, and a collection without the dense vector would need a named vector added later, the step §3.1 avoids (review F7). Whole batch validated before the first request; a transport error after a partial batch is returned, and a re-run is idempotent (same ids) |
| `DeleteChunks` | general condition translation (§3.4 filters), exact count before a `wait=true` filtered delete; a missing collection deletes 0; an empty id list is an error (Elasticsearch's rule) | unknown condition shape → `ErrUnsupported` with the shape |
| `UpdateChunks` | scroll the matching points, merge `newValue` (`remove`, `add` as in Elasticsearch), then: payload write; and, when a lexical source field or `q_N_vec` changed, a vector write with `lexical` and `lex_terms` recomputed from the merged payload. A missing collection is a no-op that returns nil, as Infinity does for a missing table (`infinity/chunk.go:599-606`): the store is created lazily, so "no collection" means "nothing indexed yet" (review F6). A condition without clauses is refused, so it can never rewrite a whole collection | the two writes are not one transaction: a failure between them leaves payload and `lexical` out of step for the touched points; the same update re-run repairs it. Recorded, not hidden |
| `DropChunkStore` | drops the dataset's collection; missing is success | — |
| `GetChunk` | retrieve by `StorageID`, payload plus vector under its `q_<dim>_vec` key | another dataset's id reads as absent |

Why the no-op matters: `applyDocumentRename` writes the SQL rename first and then calls `UpdateChunks`; it skips the
engine only on Elasticsearch with zero chunks (`document_dataset_update.go:928-961`). With `ErrIndexNotFound`, a
rename before the first parse would fail after the SQL write. The same holds for the other `UpdateChunks` writers on
a dataset that has no collection yet (availability, feedback pagerank, wiki refresh). `dataset/update.go:603`
tolerates `ErrIndexNotFound` for pagerank; nil satisfies it too.

Vectorless first writers (review F7): the wiki MAP state and version rows are inserted without a vector
(`wiki_map_store.go:73-94, 232`) and pre-create the store only on Infinity (`ensureInfinityChunkStore`, :114-117,
with the dataset's embedding size from `resolveVectorSize`). That condition is extended to the qdrant engine, so the
store exists with the right size before the vectorless row.

Other vectorless writers (C0 U5). C0's first-write table (`c0_report.md` §3.5) finds writers that carry no vector and
have no pre-create: the wiki contribution state (`wiki_contribution.go:123-135`), compile structure rows
(`writer.go:589, 618, 635`; `kg_build_meta` never has a vector), merged and document-level products
(`writer.go:300, 1050, 1863`) and wiki products (`knowledge_compiler_wiring.go:333`).

- Precondition, now stated: these writers run in knowledge compile, after the document's parse. The parse inserts
  chunks with vectors, and that first insert creates the collection. This ordering is by C0's reading; no test pins
  it today.
- Enforcement: the F7 refusal. If the collection is missing when one of them writes (a parse that produced no chunk
  with a vector, or a store dropped in between), the insert is refused by name and the compile task fails with that
  error (`c0_report.md` §3.6: the error is returned to compile). Nothing is created without a dense vector, and
  nothing is skipped silently.
- No pre-create is added for them. The wiki MAP rows keep theirs because upstream already has that call site; adding
  one to each compile writer would put a lab condition into five upstream functions for a state that should not
  occur.
- Pins U5a and U5b hold both halves: the refusal reaches the task, and after a dense insert each of these row shapes
  is stored.

`lexical` and `lex_terms` are pure functions of the payload: whitespace split of the token fields (they arrive
tokenized, as for Elasticsearch); a `*_kwd` value is **one term, unsplit and as stored**, because Elasticsearch maps
it as a keyword and matches the whole value (review F3); a 32-bit hash of each token as the sparse index, weight = Σ over fields of
boost × tf-part, where the tf-part is min(tf, 1) for `*_tks` and keyword fields and tf / (tf + 1.2) for `*_ltks`. No
tokenizer runs in the engine. The spec gets a version constant stamped on each point (`lexical_spec_kwd`), so a later
change is detectable. `Client` gains a second validated point path for dataset collections; the fork's three-vector
rule is untouched.

### 3.4 Search side

| Request | Qdrant request | Deviation from Elasticsearch |
| --- | --- | --- |
| No match expression (listing, id scans, vector hydrate) | scroll with the translated filter; exact total by count; `OrderBy` sorted client-side over the matched set; offset and limit applied after | cost is linear in the matched set (downside 4) |
| `[MatchDense]` | nearest on `q_<dim>_vec`, `score_threshold` = `similarity`, limit = `TopN`, scope filter; `_score` is the raw cosine | the score scale, see "Dense score convention" |
| a text or dense match together with `OrderBy` | **refused by name** | Elasticsearch sorts by the order and drops the score (`elasticsearch/chunk.go:1400-1405`). Every caller that sends the pair is behind a gate (`kgSearchRaw`, the dataset-structure graph), so nothing reaches it (C0 addition 2) |
| a dense `ExtraOptions` key outside `similarity`, `num_candidates`, `min_score` | **refused by name** | see "Extra options" |
| `[MatchText, MatchDense, Fusion]` with the recall weights `"0.001,1"` | two queries with the scope and lexical filter: the dense query (with its threshold), then the sparse query; the result is the dense hits in dense order, followed by lexical matches not already present, up to the limit | the order inside the lexical-only tail comes from the sparse score, and the 0.001 × text term inside the dense part is dropped |
| `[MatchText]` | sparse query on `lexical` (query terms × boosts), scope and lexical filter, window = offset + limit (not capped by `TopN`) | scores are idf × the tf-part above, not Elasticsearch's per-field best-fields score (downside 2) |
| any `MatchText` whose `Fields` are not the indexed set | **refused by name** | see "Field sets" below |
| `Fusion` with any other weights (GraphRAG) | **refused by name** in unit 7 | gap 2 |
| `RankFeature` | accepted; `pagerank_fea` and `tag_feas` are returned in each hit; not applied to the candidate order | none under the recall weights, by C0's reading: the scored bool's boost is `1 - 1 = 0` and the kNN filter is a snapshot taken before the rank-feature clauses (`elasticsearch/chunk.go:1279-1283, 1317-1318, 1382-1395`) |

- **Field sets (review F3).** `MatchTextExpr.Fields` carries the caller's own fields and boosts
  (`engine/types/types.go:145`). The `lexical` vector bakes in one set: `QueryBuilder`'s seven fields with its
  boosts. `ChunkStore` compares the request's `Fields` with that set (names and boosts; an empty list means the
  default, as in Elasticsearch) and refuses any other set by name. It never answers a different field set from the
  indexed one. Known other set: wiki search sends `content_with_weight^2, title_tks^5, content_ltks`
  (`wikisearch/engine_service.go:98`); `content_with_weight` is raw text, not a token field, so it cannot be served
  from this index. Wiki search is refused at its entry (§3.4b). The agentic knowledge-graph search sends a second
  set, `content_ltks, content_sm_ltks` (`agentic_rag/kg_service.go:458-463`, `kgSearch`; review r2 N2). It is
  refused by name as well, and `graph_explore` is gated at its entry (§3.4b). A further set is served only by a
  further indexed vector, which is a follow-up.
- **Two more field sets (C0 U1, U2).** C0's sweep of every constructor (`c0_report.md` §3.1) finds two dataset
  callers the design did not name:
  - dataset navigation keyword search sends `content_ltks^10, content_sm_ltks` (`nlp/datasetnav.go:404-408`,
    `navKeywordExpressions`; reached through `searchNavForest` :262, whose one caller is `ListClusters` :206);
  - the wiki graph's keyword search sends `title_tks^10, title_sm_tks^5, content_ltks^2, content_sm_ltks`
    (`dataset_artifact_service.go:636-640`, `GetWikiGraph`).
  Both are subsets of the seven fields with other boosts. Serving a subset needs terms and weights per field, that
  is a keyword array and a sparse vector per field instead of one of each. That roughly multiplies the lexical
  storage by the number of fields (downside 5) to serve two secondary searches, so it is not done in unit 7. Both
  are **refused by name at their entry** (§3.4b), in the same way and for the same reason as wiki search (default
  6). Without keywords both features list as before. The three field-set gaps (wiki search, navigation keywords,
  wiki-graph keywords) share one follow-up: per-field lexical indexing.
- **Dense score convention (C0 U6).** Every dense hit's `_score`, and every `KNNScores` value, is the **raw cosine**.
  `score_threshold` is the request's `similarity`, also raw.
  - Why it needs a rule: callers compare the score with fixed thresholds. `navMergeThreshold = 0.80`, `navRecurse`
    and `navMinSim` read a dense hit's `_score` (`datasetnav.go:42-44, 1088-1113`); the vector-only branch reports
    `_score` as the similarity against the caller's threshold (`retrieval.go:558-590`); `RerankWithKNN` uses the
    `KNNScores` value unchanged as the vector similarity (`reranker.go:938-941`).
  - Sources in this repository, all pointing at raw cosine: the Elasticsearch engine's own comment calls the value
    "clean cosine similarities" (`elasticsearch/chunk.go:2939`); OceanBase's `KNNScores` computes
    `cosineSimilarity(queryVector, vector)` and feeds the same consumer (`oceanbase/helpers.go:127-140`);
    `RerankStandard`, the fallback Elasticsearch itself takes when `KNNScores` fails, computes the cosine from the
    vectors (`reranker.go:236-248`). Upstream's tests fix no scale: `chunk_helpers_test.go:157, 1028` feed
    hand-written `_score` values through a fake transport.
  - Qdrant returns the raw cosine (measured, gate G3: 0.98058, 0.74524, 0 against the hand-computed values).
  - **Elasticsearch rescales, by its documentation.** The sol review confirmed from Elastic's dense-vector
    reference (8.19) that a cosine kNN hit's `_score` is `(1 + cos) / 2`. I did not fetch the page myself; the
    statement is the review's. It is still not measured: the lab has no Elasticsearch. So Elasticsearch deployments
    see a compressed scale (0.80 there means a cosine of 0.6), while OceanBase deployments and this surface see the
    raw one. Upstream already runs two scales. This design follows the one its code states and its other Go engine
    implements.
  - Consequence, now a confirmed deviation and no longer a possibility: against Elasticsearch, the same fixed
    thresholds are stricter here. It is part of downside 3 and is recorded for RC-184.
  - How C2 verifies the convention without Elasticsearch: pins C2c and C2k compare `_score` and `KNNScores` with
    hand-computed cosines on the G3 fixture; pin U6 feeds the same fixture vectors through the repository's own
    `cosineSimilarity` and `RerankStandard` and requires equal vector similarities.
- **Extra options (C0 U7).** `ChunkStore` reads `similarity` from a dense expression, and `minimum_should_match`,
  `original_query` and `boost` from a text expression. It accepts and ignores `num_candidates` and `min_score`. Any
  other key is refused by name, so a new option cannot vanish silently.
  - `min_score` is sent only by knowledge compile's `SearchSimilar` (`knowledge_compile/reader.go:544`). No engine
    reads it (grep: these are its only two lines), so ignoring it is what Elasticsearch and every other engine do
    today. Refusing it would break compile's similar-product lookup on this engine alone.
  - The comment there ("KNN eligibility is enforced by the engine's min_score filter", :565-568) is wrong on every
    engine. That is an upstream finding (register candidates), not something this surface should paper over by
    inventing a filter.
- **Rank features through `GetFields` (review F1).** The reranker reads `tag_feas` from `GetFields`' output and
  parses it as JSON (`reranker.go:780-790, 992-1001`). The Qdrant `GetFields` renders a map with `%v`
  (`docengine.go:1108-1111`), which gives `map[topic:1]`; the parser returns an empty map without an error, so every
  tag score would be 0. The fix is in the shared helper: a map value is JSON-encoded, as Elasticsearch does
  (`elasticsearch/chunk.go:2727-2736`). Fork datasets do not reach this helper through upstream retrieval (it is
  guarded), so the change is visible only to upstream datasets.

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
- **Hit ids (review R4).** `_id` and `id` are the original chunk id (`payload.id`), never the storage id.
  `KNNScores` maps chunk ids to storage ids internally and answers by chunk id.
- **Total (review F2).**
  - No match expression: exact count of the filter.
  - Text only: exact count of the scope and lexical filter (a count request with the same filter). The lexical
    filter is boolean, so the count is exact and independent of `TopN` and of the page. This is what the chunk list
    with keywords returns as its page total (`chunk/chunk.go:936-951, 1127`; `TopN` there is 100): with 250 matches,
    page 1 of 20 must report 250.
  - Hybrid (C0 U8): the same exact count as text only. The hybrid's dense query carries the lexical filter, so
    every dense hit is also a lexical match, and the union of §3.4's hybrid row is exactly the lexical match set.
    The retrieval test and the MCP retrieval return this number as the user's total and page count
    (`chunk/chunk.go:492, 533`; `mcp_retrieval.go:243`). Unverified: that Elasticsearch's `hits.total` for a
    request with both `knn` and `query` counts the query's matches. C0 recalls it so; it was not checked against
    documentation. Both sides count exactly: the Elasticsearch engine asks for exact totals
    (`WithTrackTotalHits(true)`, `elasticsearch/chunk.go:1764`), so there is no counting limit to reproduce.
    `Total == 0` still means "no lexical match", which is what the relaxed retry reads.
  - Dense only: the number of candidates returned for limit = max(`TopN`, offset + limit). Elasticsearch's kNN is
    bounded by `k` in the same way.
  - C0 listed every reader of `Total` (`c0_report.md` §3.4); with the hybrid rule above each is covered.
- **`KNNScores`.** One query per `_index` with the candidates' point ids as filter (gate G3), returning the raw
  cosine by chunk id. A chunk without a dense vector is absent from the answer (measured, G3 and G4);
  `RerankWithKNN` reads a missing id as 0, as it does for Elasticsearch.
- **A failed `KNNScores` must not rerank with zero vectors (review F8).** On a `KNNScores` error
  `scoreSearchResult` logs and falls back to `RerankStandard`, which reads `q_N_vec` from the chunks
  (`retrieval.go:605-620`; `reranker.go:236-248`, zero vector when absent). For qdrant the vector column is not
  selected (`retrieval.go:863-866`), so every vector similarity would be 0 and the threshold could drop every hit.
  The design: when the chunks carry no vector column, the `KNNScores` error is returned and the retrieval fails
  visibly. Engines that select the column keep today's fallback. Selecting the column for qdrant was rejected: it
  would return up to 1024 vectors on every search to cover a failure case.
- **Not implemented, refused by name:** `RunSQL`, `SearchByRegexp` (absent, so the caller's
  `ErrRegexpNotSupported`), `IndexDocument`, `DeleteDocument`, `BulkIndex`, memory and skill indices.
- **`list_chunks` deep read (C0 U4, retargeted by the sol review).** C0 and v3 named
  `GrepAdapter.ListByDocIDs` (`agentic_rag/grep_service.go:64`) as the tool's path. It has no non-test caller
  (grep, and the review's Serena run), so a change there would not touch the tool. The live path:
  - `list_chunks` uses the `deepReadService` interface (`tool_list_chunks.go:83`): `ListDocumentChunkIndex` and
    `FetchChunksByID` (`grep_service.go:171, 178`), both `fetchScoped` (:198-312).
  - `fetchScoped` tries `SearchByRegexp` with `.*` only when the engine is `regexpSearchable` (:255). Otherwise, or
    when the engine rejects it, it lists through `Search` with the scope filter, the select fields and the reading
    order (:289-296).
  - The router withholds `regexpSearchable`, so an upstream dataset goes straight to that `Search`. `ChunkStore`
    serves it as a sorted listing (§3.4 row 1). The deep read therefore works on this engine without any change,
    and it is not a gap.
  - What is left is the truncation. That `Search` asks for one window of `deepReadFetchLimit`
    (`common.MAX_RESULT_WINDOW`, :189, :293). A document with more chunks loses its tail, and only a log line says
    so (:301-310). On Elasticsearch this is the degraded path; on this engine it is the only path.
  - Resolution, a general fix in `fetchScoped`'s filter path: it pages (offset by the window) until it has `Total`
    rows, and returns an error if the engine stops short. `ChunkStore`'s listing total is exact (§3.4), so the loop
    ends. The tool's neighbour arithmetic needs the complete index (the function's own comment), so a short read
    must not pass as a short document.
  - Regexp grep with a real pattern stays `ErrRegexpNotSupported` (gap 4).
  - `ListByDocIDs` is dead code upstream; it is listed under the register candidates and not touched.

### 3.4b Feature gate: refusals that reach the user (review F4)

A refusal inside the connector is not enough. These callers log the engine's error and carry on, so the user would
get a silently thinner answer:

| Entry | What it does with the engine error today |
| --- | --- |
| SQL chat, `chat_pipeline.go:532-539`, `:3572-3575` | `RunSQL` failure → `nil, nil`, "falling through" to ordinary retrieval |
| GraphRAG in chat, `chat_pipeline.go:864-872` | "KG retrieval failed; falling through to vector-only" |
| GraphRAG in deep research, `deep_researcher.go:395-401` | warning, continues |
| GraphRAG in Dify retrieval, `dify_retrieval_handler.go:352-359` | error ignored |
| Wiki search, `wikisearch/engine_service.go:98-105` | error → empty result, nil |
| Wiki search through the agent's `wiki_query` tool, `agent/tool/wiki_query.go:94-102` (review r2 N3) | a `QueryPages` error → `emptyWikiResult(), nil`; its `AvailableFor` preflight (:94) can return empty before `QueryPages` runs |
| Agentic graph search, the `graph_explore` tool → `KgAdapter.Explore` → `seedSearch` → `kgSearch`/`kgSearchRaw` (`agentic_rag/tool_graph_explore.go:145-160`; `kg_service.go:374-385, 445-447`) (review r2 N2) | `kgSearchRaw` turns any engine error into nil; a document-scoped empty walk returns a plain empty result (`kg_service.go:317-325`), so the tool renders a successful empty graph |

Decision (coordinator, following the operator's "not hidden" ruling on unit 4 D2): each entry refuses **before** it
starts the feature, by name and visibly, when its selection includes an upstream dataset on the qdrant engine. No
fallback.

- Mechanism: an optional engine interface `datasetFeatureGate` with one method,
  `RefuseDatasetFeature(ctx, feature, kbIDs) error`. The router implements it: it answers the named error when any of
  the datasets is profile-less, nil otherwise. Engines without the interface refuse nothing. A helper in
  `internal/engine` wraps the type assertion, so each entry gains one call.
- Features: `text_to_sql`, `graph_search`, `wiki_search`, and from C0 `nav_keyword_search` and
  `wiki_graph_keyword_search`.
- Where each gate sits:
  - `nav_keyword_search` (C0 U1; second entry from the sol review). The navigation field set is built in one
    function, `navKeywordExpressions` (`datasetnav.go:397-409`), and two entries pass keywords to it:
    - `NavService.ListClusters` (`datasetnav.go:201`), which with keywords calls `searchNavForest` (:206). It
      serves `ListNavClusters` (`dataset_artifact_service.go:979`).
    - `NavService.ListChildren` (`datasetnav.go:227`), which passes its keywords straight to `navSearch` (:232-235).
      It serves `ListNavChildren` (`dataset_artifact_service.go:993-998`). v3 wrongly said `ListClusters` served
      both.
    Each entry runs the gate first, only when its keywords are non-empty. Both already return the error to the API.
    C3 confirms with `codegraph callers navKeywordExpressions` that there is no third keyword-bearing caller; the
    two above and `ListClusters`' keyword-less call (:214, where the keywords are empty by then) are what the
    source shows.
  - `wiki_graph_keyword_search` (C0 U2): in `GetWikiGraph`, inside its `keywords != ""` branch
    (`dataset_artifact_service.go:615`), before the dataset read and the tokenizing. The error returns to the API.
  - Both gates leave the keyword-less listing untouched.
  - `wiki_query` runs the `wiki_search` gate at the tool entry. That is after `CheckCanvasDependencies` and before
    `AvailableFor`, and the refusal is returned as the tool's error, not as an empty result (N3).
  - `graph_explore` runs the `graph_search` gate at the tool entry, before `Explore` and before any seed encoding.
    That is after the empty-scope short-circuits (`tool_graph_explore.go:139-147`), which touch no engine (N2).
  - The `wikisearch` service keeps its own gate in `QueryPages` for its other callers.
- The check runs before any model call. For SQL chat that matters: the SQL is written by the chat model before
  `RunSQL` runs, so a refusal after the attempt would spend a model call to produce nothing.
- Message, the same shape at each entry: `<feature> is not available for dataset <id> on the qdrant document engine`.
  Each entry returns it through its own error channel: the chat stream's coded error, the deep-research step error,
  Dify's error body, the wiki search error, and the agent tool's error (`wiki_query`, `graph_explore`).
- Fork datasets do not reach these entries through upstream code (they are guarded or routed earlier), and the gate
  answers nil for them in any case.

Consequences, stated plainly:
- The table parser is not refused (coordinator default 7). The Go tree has no writer of
  `parser_config.field_map`: `kbDAO.GetFieldMap` (`dao/kb.go:483-500`) is its only reader, and upstream's
  `ValidateParserConfig` drops flat keys on update (`update.go:143-146`). The Go table pipeline
  (`ingestion/pipeline/builtin_registry.go:27`) produces chunks and no field map. So a table dataset created in Go
  skips SQL chat (`chat_pipeline.go:532`) and is answered by ordinary retrieval, on every engine.
- The `text_to_sql` gate in SQL chat stays. It refuses the chat for an upstream dataset that does carry a field
  map, which today can only have been written outside Go. That chat is refused, not answered by ordinary retrieval.
  Whether the Go table pipeline should write a field map is the text-to-SQL follow-up's first question.
- Retrieval test and search on an upstream dataset still work.
- A chat, deep research or Dify request with knowledge-graph use switched on over an upstream dataset is refused; the
  same request without it works.
- Wiki search over an upstream dataset is refused. That holds through the wikisearch service and through the agent's
  `wiki_query` tool.
- The agent's `graph_explore` tool over an upstream dataset is refused, both with and without a seed vector.

This is a new guard, so its reach is listed: ten entries. Five come from r1, r2 added the `wiki_query` tool (N3)
and the agentic `graph_explore` tool (N2), C0 added dataset navigation keywords in the cluster list (U1) and
wiki-graph keywords (U2), and the sol review added navigation keywords in the children list. The gate reads only and writes nothing.

C0's "feature-entry error paths" table (`c0_report.md` §3.6) classified every caller that swallows an engine error:
- The swallowing callers whose shapes `ChunkStore` refuses are all gated above, with one exception, U3, which is
  resolved by giving the request its `KbIDs` (§3.2) so that nothing is refused.
- The remaining swallowing callers send shapes `ChunkStore` serves, so no unit 7 refusal reaches them. They would
  hide a transport error, as they do today on Elasticsearch. That is pre-existing.
- The dataset-structure graph (gap 3) returns `errDatasetStructureUnsupported` to the handler before any search
  (`dataset_structure_graph.go:670-681`), confirmed by C0's reading.
- Regexp grep (gap 4) returns `ErrRegexpNotSupported` as the tool's error to the agent model
  (`grep_service.go:370`). Whether the end user sees a message is not established; the agent sees the refusal and it
  is not turned into an empty result.

### 3.5 Downside evaluation

Severity: **major** = a reason not to build this, or a risk to existing data; **medium** = a cost or deviation the
operator should know; **low** = recorded.

| # | Area | Finding | Severity | Evidence or gate |
| --- | --- | --- | --- | --- |
| 1 | Index layout | One collection per upstream dataset. By docs, Qdrant's guidance prefers few collections; each one carries fixed overhead (segments, WAL). Fine at lab scale (14 collections today); a tenant with hundreds of upstream datasets would feel it | medium | measured (C0 G5): an empty dataset collection costs about 0.5 MiB on disk and two segments; two collections together added at most 32 MB of process memory, an upper bound that includes allocator noise |
| 1b | Payload schema | Elasticsearch types fields by suffix (`_tks`, `_kwd`, `_int`, `_flt`, `_dt`, `_fea`, `_feas`, `q_*_vec`); Qdrant's payload is schemaless JSON. Chunks are stored as sent, with no renames (Infinity renames; this surface does not). Consequences: `tag_feas` is a plain object and `pagerank_fea` a number, scored in Go, not by the server; `position_int` stays a nested array; `*_dt` values are strings, so a date range filter needs its own index and is refused by name; C0's sweep found no dataset caller that sends a range filter (`c0_report.md` §3.7); a filter on a field without a payload index is a scan (by docs). Selects: `row_id()` is ignored, `_score` is filled per hit, `q_<dim>_vec` returns the vector | low to medium | C0's filter-key inventory is C1's input for further indexes; pins C1a, C1q, C2j |
| 2 | Full-text semantics | No server-side analyzer or `query_string`. Terms and `minimum_should_match` are reproduced exactly as a filter; phrase slop is not; text-only ranking is an approximation of Elasticsearch's scoring | medium | by reading §2.2; Infinity and the OceanBase family already differ from Elasticsearch in the same places |
| 3 | Ranking parity | Hybrid retrieval's final order comes from Go's rerank, so it is engine-independent given the same candidates. The candidate set can differ at the edges (item 2, and the dropped 0.001 text term). **Parity against Elasticsearch is not evidenced**: the lab stack has neither Elasticsearch nor Infinity | medium | unit 7 evidences the filter semantics against a Go reference evaluator over fixtures, not against a live Elasticsearch. A side-by-side run is a separate measurement, design first |
| 4 | Sorted listing | A dataset-wide sorted listing reads and sorts the whole matched set client-side (by docs: Qdrant orders by one indexed key only) | medium | document-scoped listings are bounded by the document; the deploy unit times one dataset-wide listing |
| 5 | Storage | Tokens are stored three times per chunk: the token strings, `lex_terms` and the `lexical` vector | low to medium | measured (C0 G5) on 400 synthetic points (1024 dimensions, 60 sparse terms, about 3 KB of payload text each): 6.8 MiB on disk. Synthetic, because the lab has no parsed document on this surface yet |
| 6 | Update atomicity | `UpdateChunks` on lexical fields is two writes (§3.3) | medium | named failure state; pinned by an injected failure |
| 7 | Sparse or BM25 | `modifier: idf` gives idf; tf saturation is client-side and has no length normalisation; 32-bit token hash collisions are possible (the fork accepts the same) | low | by docs and `text_lexical.py` |
| 8 | Delete and update by document | Filtered delete and payload writes on an indexed `doc_id`; counts are exact at the time of the count, as on the fork surface | low | `COVERAGE.md` semantic notes apply unchanged |
| 9 | Tenant isolation | The collection name contains tenant and dataset; hits are re-checked against `kb_id`. As with every engine, the caller authorises the ids | low | `COVERAGE.md` "No tenant authorization is inferred" |
| 10 | The 27 fork datasets | No data change: their collections are neither written nor reconfigured by the new code. The risks are a mis-route in the router (including a delete routed after its profile row is gone, §3.2) and the dispatch changes of §4. Both are pinned with fork mode on; the deploy unit prechecks that no dataset lacks a profile and diffs every existing collection's point count and config before and after | low, given those pins and checks | baseline of §2.1; pins R1-R10, D1f-D1k, P1a |
| 11 | Per-call predicate read | One primary-key read per engine call in fork mode | low | predicate design D4 |
| 12 | Upstream PR fit | `ChunkStore` has no fork dependency and follows Infinity's per-dataset shape. Open points for upstream: the collection name, the lexical spec, and the feature gaps below. The fork-mode signal must leave "engine is qdrant" before the PR (predicate design D1); unit 7 does not change that | medium | §9 |

Named feature gaps for an upstream dataset on Qdrant after unit 7. Gaps 1, 2 and 6 are refused at the feature's
entry with a message the user sees (§3.4b); none is silent:

| Gap | Upstream feature affected | Closing it |
| --- | --- | --- |
| 1 | Text-to-SQL chat (`RunSQL`). Refused only for a dataset that carries a field map, which the Go stack never writes (default 7); a Go-parsed table dataset is answered by ordinary retrieval, as on every engine | follow-up connector unit (coordinator default 1) |
| 2 | GraphRAG search in chat, deep research and Dify (fusion with caller weights, `weight_flt` ordering) | follow-up connector unit: a server-side weighted query (by docs: formula scoring), after its gate |
| 6 | Wiki search (its own field set over raw `content_with_weight`), through the service and the `wiki_query` tool | a further indexed vector for that field set, follow-up (coordinator default 6) |
| 7 | Dataset navigation with keywords, in the cluster list and in the children list (field set `content_ltks^10, content_sm_ltks`); refused at both entries (C0 U1) | per-field lexical indexing, one follow-up shared with gaps 6 and 8 (coordinator default 8) |
| 8 | Wiki graph with keywords (field set `title_tks^10, title_sm_tks^5, content_ltks^2, content_sm_ltks`); refused at the entry (C0 U2) | same follow-up (coordinator default 8) |
| 3 | Dataset-structure graph (engine allow-list) | add `qdrant` to the allow-list once its shapes are pinned; its text shape is the navigation field set, so it follows gap 7 |
| 4 | Regexp grep in agentic retrieval with a real pattern | by docs, Qdrant has no regexp match; stays `ErrRegexpNotSupported`. The `list_chunks` deep read was never part of this gap: it lists through `Search` (§3.4, C0 U4) |
| 5 | Knowledge compile, wiki writes, dataset navigation, agentic retrieval | expected to work through the general translation, but **not pinned in unit 7**; a shape outside the translation is refused by name by the connector. Whether each caller shows that refusal is C0's "feature-entry error paths" table; a caller that swallows it takes the gate of §3.4b |

**Verdict: no major downside.** Nothing here endangers the fork datasets or makes the surface unfit for upstream.
The honest limits are items 2 and 3 (approximate text-only ranking, parity not measured, and a score scale that
differs from Elasticsearch's documented one) and gaps 1-8. Gaps 1, 2 and 5-8 are a reduction against "all upstream
features" for upstream datasets on this engine. Gaps 1, 2, 6, 7 and 8 ship as refusals under coordinator defaults
1, 6 and 8 (§10). C0's verdict on the eight rows agrees: none endangers fork data or the surface's fitness.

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
| 8 | `document_dataset_update.go:890` `checkRename` (callers: `updateDocumentNameOnly` :915, and the fork's `UpdateForkDocument`, `fork_document_update.go:170`, which only ever holds a fork dataset) | on Qdrant, refuses a rename of an indexed document | fork dataset: unchanged. Upstream dataset: no probe, upstream's rename path runs and `ChunkStore.UpdateChunks` rewrites the titles; before the first parse there is no collection and the update is a no-op (§3.3) | `doc` |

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
- No parser is refused at create. The table-parser refusal of v2.1 (default 5) is removed by coordinator default 7
  (§3.4b consequences, §10).

### 5.2 Update

- Backend: sites 3, 4 and 6 of §4. Upstream's `UpdateDataset`, `CheckEmbedding` and document PATCH serve upstream
  datasets unchanged.
- An upstream dataset's embedding model change follows upstream's rule (no chunks yet); the next insert creates the
  collection with the new size (§3.3).
- No parser is refused on update either (default 7). Upstream's `UpdateDataset` and document PATCH set `parser_id`
  as upstream does.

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
| Q9 | **Recommendation: keep refusing a mixed selection.** Every site already does: retrieval test, dataset search, agent tool and Dify answer `ErrForkMixedRetrieval`; chat answers the `fork_profile` refusal or `ErrForkChat` (L42). The two kinds are answered by different stacks with different score scales, and upstream itself refuses to mix datasets of different embedding models. Allowing it would need a fusion design of its own. Recorded as coordinator default 2 (§10); the operator may override |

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
| C0 | Enumerate request shapes and prove the Qdrant capabilities | §2.3, pinned `qdrant-go` | (a) a table consumer × request shape for every `Search`, `UpdateChunks`, `DeleteChunks` site, each marked wire, refuse-by-name or follow-up; (a2) four further tables from review r1: every `MatchTextExpr.Fields` set in use, every reader of `Total`, every first-write shape (with or without a vector, and who creates the store), every feature-entry error path (what the caller does with an engine error, and whether the user sees it); (b) a probe log on a throwaway collection for gates G1-G5; (c) the `KNNScores` convention and the rank-feature question of §3.4 | a gate fails: report it with the request and response body before any connector code. G1 or G2 failing reopens the downside verdict. A row in (a2) that the design does not cover (a field set, a `Total` reader, a vectorless first writer, a swallowing caller) goes back to the design before C1 and C2 | U0 |
| C1 | `ChunkStore` write side | C0 table (`c0/c0_report.md` §3.3, §3.5, §3.7) | create, insert, update, delete, drop, exists, get; wire tests; integration tests. First step: Serena `find_referencing_symbols` on the `DocEngine` write methods, because C0 could not run it and a call through a stored method value would escape its literal sweep | a shape C0 did not list appears: refuse by name and add the row. Serena finds a caller C0 missed: it goes back to the design with its shape | C0 |
| C2 | `ChunkStore` search side | C0 table, C1's layout | filters, listing, lexical parser, dense, hybrid, text-only, multi-dataset merge, `KNNScores`; wire and integration tests | a `QueryBuilder` shape the parser cannot represent: stop and report, no approximation | C0, C1 |
| C3 | Router and wiring | C1 types | `fork_qdrant_router.go` (explicit type, no embedding), `InitDocEngine`, site 8, the store drop in `deleteDataset`, the feature gate and its ten entry calls (including the `wiki_query` and `graph_explore` tool entries), `VisionStore()` passed on, the `KNNScores` error rule in `scoreSearchResult`, the wiki MAP pre-create condition; from C0: the keyword gates at three entries (U1: `ListClusters`, `ListChildren`; U2: `GetWikiGraph`), `KbIDs` on `structureNodeLoader` (U3), paging in `fetchScoped`'s filter path (U4) | a `DocEngine` method without a routing rule does not compile; an optional interface of the bounded engine that is neither passed on nor listed as withheld turns pin R11 red | C1 |
| D1 | Dispatch | §4, §5.1, §5.2 | sites 1-7, the query-value validation, the removed refusal | a ninth dataset-kind reader is found: add it to §4's table in the same unit | U0 |
| W1 | Web | §5.3 | the files of §5.3, Jest tests, `tsc`, lint | the upstream dialog does not type-check at HEAD: report the error; the fix must not edit the upstream file | — |
| G1 | Wire goldens | D1, W1 | golden files in `internal/service/dataset/testdata/` and the tests on both sides that read them | one half cannot produce the golden's bytes: the golden is wrong or a side is; report which | D1, W1 |
| P1 | Deploy and live acceptance | all | backup, snapshot, build, deploy, the acceptance run, the after-snapshot | any existing collection's point count or config differs with no ingestion running: stop, restore, report | all |

C1-C3, D1 and W1 touch disjoint files and can run in parallel once v3 is reviewed (U0 and C0 are done). Reviews: C1, C2 and C3
are complex tier (wire contract, new guard); D1 complex (guards); W1, G1, U0 regular.

The gates below test server capabilities only. None of review findings F1-F8 is a server capability, which is why
C0 also carries the tables of (a2): with the gates alone, C0 would pass with every one of them open.

C0 is done (`c0/c0_report.md` r2): G1-G4 pass on qdrant-go 1.19.0 with negative controls, G5 is measured, and the
14 pre-existing collections were unchanged by the run. Its eight uncovered rows are taken in v3 (§12c), which
unblocks C1 and C2 once v3 is reviewed.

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
| R2 | chunk method, upstream dataset | router → `ChunkStore` only; no request names `ragflow_<tenant>` | forward to the bounded engine |
| R3 | `Search` with `KbIDs` of both kinds | `ErrForkMixedRetrieval`, no request | treat `ForkSome` as `ForkNone` |
| R4 | predicate read error | call fails, no request | swallow the error |
| R5 | fork mode off (unit pin only: not reachable in production until the fork-mode signal leaves the engine type, §3.2) | no fork-table statement (failing GORM callback), `ChunkStore` | call the DAO directly |
| R11 | router coverage (review R1) | `var _ engine.DocEngine` on the router type; a reflection test walks the bounded engine's exported method set and requires each method to be on the router or on the explicit "withheld" list of §3.2 | delete one router method (compile error for a `DocEngine` method, red test for an optional one); embed the bounded engine |
| R12 | each passed-on optional interface, profile-less dataset [4] | named error, no request | forward without the predicate |
| R13 | `CreateChunkStore` and first `InsertChunks` for an id with no `knowledgebase` row [2] (review R2) | refused by name, no collection created | create on a missing row |
| R14 | `VisionStore()` through the router (review r2 N1): fork dataset delete, document availability toggle, vision-settings planning [3] | the vision client reaches `DropDatasetVision`, `SetVisionDocAvailability` and the settings planner; no `fork_vision_store` refusal | withhold `VisionStore()` (list it as withheld) |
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
| C1h2 | update `{id, doc_id}` → `{id, available_int}` (`chunk.go:1165`: the new value repeats `id`) | availability set; point id and `payload.id` unchanged | write `id` from the new value into the payload merge unchecked |
| C1q | a created dataset collection (C0 addition 1) | its `payload_schema` lists `doc_id` and `lex_terms` as keyword and `available_int` as integer | skip one index. A result pin cannot see this: the filter answers the same without the index (measured, C0 row R-G1) |
| U5a | each vectorless compile writer's row into a missing collection: contribution state, `kg_build_meta`, a merged product without a vector, a wiki product [4] | refused by name; the error reaches the compile task | create the collection without a dense vector; swallow the error |
| U5b | the same four rows after one dense insert [4] | stored without a dense vector | require a vector on every row |
| C1i | update title fields by `doc_id` (rename) | payload and `lexical`, `lex_terms` recomputed | payload only |
| C1j | update content and token fields by `id` (chunk edit), with `q_N_vec` | payload, dense and `lexical` rewritten | keep the old dense vector |
| C1k | update `{kb_id}` → `pagerank_fea`; `{exists}` → `{remove}` | set and removed | `remove` sets null |
| C1l | update with no clause | refused | run it |
| C1m | update, second write fails | error returned; re-run converges | swallow the second error |
| C1n | drop, exists, get of another dataset's id | dropped; true or false; absent | read across datasets |
| C1o | lexical spec: seven fields, boosts, tf-parts | fixed sparse vector for a fixture chunk | change one boost |
| C2a | listing by `doc_id`, four-key order, offset and limit | exact window and total | sort by the first key only |
| C2b | listing with `must_not exists`, `id[]`, `available_int` 0 and 1 | Elasticsearch's truth table | invert the `available_int` rule |
| C2c | dense only, `similarity` threshold | hits above it, `_score`, `_index`; `_id` and `id` equal the original chunk id for a chunk whose storage id differs (review R4) | drop the threshold; return the storage id |
| C2d | hybrid, recall weights, `minimum_should_match` 0.3 / 0.1 / 0 [3] | candidates = reference evaluator's set, dense order | ignore `minimum_should_match` |
| C2d2 | hybrid, a chunk that matches the text but is under the dense threshold | returned after the dense hits | return the dense hits only |
| C2e | each of the nine `QueryBuilder` shapes | parsed clauses equal the fixture | treat a phrase as one term |
| C2f | unparseable query text | error naming the position | fall back to dense only |
| C2g | text only | sparse query, lexical filter, descending score | no filter |
| C2h | fusion with other weights | refused by name | run it as the recall pair |
| C2i | two datasets, one without a collection | merged hits, missing one skipped | fail on the missing collection |
| C2j | vector hydrate: `id[]`, select `q_N_vec` | vectors under the selected key | omit the vector |
| C2k | `KNNScores` for returned candidates, one of them without a dense vector | each id's raw cosine, equal to the hand-computed value; the vectorless id absent | return the first search's `_score`; report `(1 + cos) / 2` |
| U6 | the G3 fixture vectors through `ChunkStore` (`_score` of a dense hit, `KNNScores`) and through the repository's `cosineSimilarity` and `RerankStandard` [2] | equal vector similarities | rescale either side |
| U6b | dense search with `similarity` 0.95 on the G2c fixture | the hits with raw cosine ≥ 0.95 only | compare the threshold with a rescaled score |
| U7 | dense request with `min_score`; with `num_candidates`; with an unknown key [3] | served, the key ignored; served; refused by name | refuse `min_score`; ignore unknown keys |
| U8 | hybrid, 30 lexical matches of which 5 pass the dense threshold, limit 10 | `Total` 30; 5 dense hits first, then 5 lexical ones | report the number of hits returned |
| C2n | a text match with `OrderBy`; a dense match with `OrderBy` [2] (C0 addition 2) | refused by name, no request | sort the scored hits |
| U3 | `navigate_structure` snippet pass over an upstream dataset | the request carries `KbIDs`; snippets come back | leave `KbIDs` empty (the router refuses and the loader returns nothing) |
| U4 | `list_chunks` (`ListDocumentChunkIndex`, then `FetchChunksByID`) on an engine without `SearchByRegexp`, document within one window | every chunk in reading order through `Search`; no regexp call | require the regexp capability |
| U4c | the same, document with more chunks than one window | every chunk, across pages; nothing lost | read one window only (today's behaviour: the tail is dropped with a log line) |
| U4d | the engine reports a `Total` it then does not deliver | an error, not a short list | return the short list |
| U4e | an engine with `SearchByRegexp` | today's regexp path, unchanged | page that path too |
| U4b | `grep_chunks` with a real pattern on the engine without regexp | `ErrRegexpNotSupported`, unchanged | route grep through the listing |
| F1 | a hit with an object `tag_feas`, through `GetFields` into the rerank with a matching rank feature | `GetFields` returns JSON; the tag score is non-zero | render the map with `%v` |
| F2 | text-only chunk list, 250 matches, `TopN` 100, page 1 of 20 and page 6 [2] | `Total` 250 on both; page 6 returns matches 101-120 | report the candidate count |
| F3a | `MatchText` with the indexed field set, and with an empty `Fields` [2] | served | — (covered by C2g's mutant) |
| F3b | `MatchText` with wiki search's field set; with the indexed names and one changed boost [2] | refused by name, no request | ignore `Fields` |
| F3c | a chunk whose `important_kwd` holds a two-word value | one term in `lex_terms`; a query for one of the words alone does not match through that field | whitespace-split keyword values |
| F6 | rename, availability switch and pagerank on a dataset without a collection [3] | nil, no write; the SQL rename stands | return `ErrIndexNotFound` |
| F7a | vectorless batch into a missing collection | refused by name, no collection | create a collection without the dense vector |
| F7b | wiki MAP state row on qdrant, then a dense insert | store pre-created with the dataset's embedding size; both writes succeed | leave the pre-create Infinity-only |
| F8 | injected `KNNScores` failure through `RetrievalService`, chunks without the vector column | the retrieval returns the error | fall back to `RerankStandard` |
| F8b | the same failure on an engine that selects the vector column | today's fallback, unchanged | return the error for every engine |
| C2l | **[I-Q]** insert → hybrid search → `KNNScores` → delete on the pinned server | round trip with real scores | omit `lex_terms` on insert: the hybrid search returns nothing |
| C2m | **[I-Q]** gates G1-G4 as tests [4] | pass on 1.19.0 | create the collection without `modifier: idf` (G2), with `min_count` 1 in the filter (G1; the index is pinned by C1q, not here), with the id filter dropped (G3), with the vector made required by the client (G4) |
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
| D1k | rename of an indexed document, both kinds [2] | fork: `errRenameIndexed`; upstream: titles rewritten | probe for every dataset |
| F5a | `DeleteDatasets` of an upstream dataset with documents; with none but with a navigation cluster row [2] | the dataset's collection is absent afterwards; the drop is recorded before the row transaction | drop only when the document list is non-empty; drop after the transaction |
| F5b | `DeleteDatasets` of a fork dataset | no `DropChunkStore` call | drop for every dataset |
| F5c | drop fails | the delete stops, every row still present | ignore the drop's error |
| F4a | SQL chat over an upstream dataset with a field map | the public response carries the named refusal; no chat-model call, no `RunSQL` | let the entry fall through to retrieval |
| F4b | chat with knowledge-graph use on, upstream dataset | named refusal in the response | fall through to vector-only |
| F4c | deep research with knowledge-graph use on | named refusal | continue without it |
| F4d | Dify retrieval with `use_kg` | named refusal in the error body | ignore the error |
| F4e | wiki search over an upstream dataset, through `QueryPages` and through the `wiki_query` tool's result [2] (review r2 N3) | named refusal; the tool returns the error, not `emptyWikiResult()` | gate in `QueryPages` only (the tool turns it into an empty result); gate after `AvailableFor` |
| F4g | `graph_explore` over an upstream dataset, with a seed vector and on the keyword fallback (no vector), unscoped and document-scoped [4] (review r2 N2) | the tool's public result carries the named refusal; no engine `Search` | no gate at the tool entry (the walk renders an empty graph) |
| F4h | navigation **clusters** (`ListNavClusters` → `ListClusters`) over an upstream dataset: with keywords; without [2] (C0 U1) | named refusal in the API response, no engine `Search`; listed | no gate in `ListClusters`; gate the keyword-less listing too |
| F4h2 | navigation **children** (`ListNavChildren` → `ListChildren`) over an upstream dataset: with keywords; without [2] (sol review 3) | named refusal in the API response, no engine `Search`; listed | gate `ListClusters` only (the children search reaches the connector); gate the keyword-less listing too |
| F4i | wiki graph with keywords over an upstream dataset; without keywords [2] (C0 U2) | named refusal in the API response; graph returned | no gate (the connector's refusal would still be visible, but after tokenizing) |
| F4f | each of the ten entries over a fork-only or non-qdrant selection [10] | gate answers nil, behaviour unchanged | refuse for every dataset |
| D1o | upstream create and update with `parser_id` `table` on qdrant [2] (default 7) | created; updated; no refusal | refuse the table parser |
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

Cells with no pin, on purpose: the knowledge compile, wiki, navigation and agentic shapes that C0 marks "wire (gap
5)" beyond the ones pinned above, the gated GraphRAG shapes,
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
  lexical spec, the raw-cosine score scale, and gaps 1-8.
- PR candidates found on the way: enumeration D5 (unbound `name` in `useUpdateKnowledge`), D6 (`UpdateDataset`
  audits as `create_dataset`), D7 (create form does not require `pipeline_version_id`).

## 10. Decisions recorded and operator questions

Coordinator defaults, recorded in `../seam_audit_20261114/all_dataset_decisions.md` (`aaa7da0eb`). They are
reversible; the operator may override each. v2 is written to them:

1. Unit 7 ships without text-to-SQL and without GraphRAG search on upstream datasets. Both are refused by name
   (§3.4b) and each becomes a follow-up connector unit.
2. A mixed fork and upstream selection stays refused (Q9).
3. A create without `dataset_kind` stays a fork create in fork mode (§5.1).
4. An id without a profile row gets upstream's error wording (§4).
5. (Dropped by default 7.) An upstream dataset with the table parser was refused by name on Qdrant at create time
   (`1003adc56`).
6. Wiki search over upstream datasets is refused by name (`1003adc56`), through the service and through the
   `wiki_query` tool (§3.4b). Follow-up: per-field lexical indexing (gap 6).
7. Default 5 is dropped. The Go table parser writes no `field_map`, so such a dataset is answered by ordinary
   retrieval on every engine; refusing it at create would refuse a dataset that works. The `text_to_sql` chat gate
   stays as the guard for a field map written outside Go. v3.1 removes the create and update refusals and pins D1m
   and D1n, and adds pin D1o.
8. Navigation keyword search (gap 7) and wiki-graph keyword search (gap 8) over upstream datasets are refused by
   name, like default 6. With wiki search they share one follow-up unit: per-field lexical indexing on Qdrant.

Defaults 7 and 8 are recorded in the main checkout's `all_dataset_decisions.md` (items 7 and 8); this branch's copy
of that file still ends at item 6.

Nothing is open for a decision. One point is for the operator's information:

**Score scale** (C0 U6, RC-184). Dense scores are raw cosine (§3.4). Elasticsearch rescales a cosine kNN score to
`(1 + cos) / 2` by its documentation (confirmed by the sol review; not measured, the lab has no Elasticsearch). So
the fixed thresholds are stricter on this surface than on Elasticsearch, as they already are on OceanBase. Moving
to Elasticsearch's scale would be a one-line change with pins U6 and C2k.

The reasoning behind default 7, as v3 recommended it (C0 addition 3):
- Default 5 existed to keep a user from building a table dataset whose chats would then be refused by the
  `text_to_sql` gate.
- That refusal needs a field map, and the Go tree never writes one. By grep on this branch,
  `parser_config.field_map` has one reader, `KnowledgebaseDAO.GetFieldMap` (`dao/kb.go:483-500`, called from
  `chat_pipeline.go:523` and `dataset/lookup.go:28`), and no writer. The only other mention is the fork's refusal
  text (`forkanswer/laberror.go:106`). In the fork the field map is written by the Python table chunker
  (`vision_sidecar/vendor/rag/app/table.py:557-587`), which upstream datasets do not run.
- The Go stack does have a table parser: `"table"` is a built-in pipeline (`ingestion/pipeline/builtin_registry.go:27`).
  It produces chunks and no field map. So a table dataset created in Go has `len(fieldMap) == 0`, SQL chat is
  skipped (`chat_pipeline.go:532`), and the chat is answered by ordinary retrieval. That is the same on every
  engine, Elasticsearch included: SQL chat over a Go-parsed table dataset does not exist today.
- So on Qdrant the table parser loses nothing against the other engines, and default 5 refused a dataset that
  works.
- The `text_to_sql` gate stays. It costs one check and is the only thing between an imported field map and a
  silent fallback.
- Not verified: what the Go table pipeline's chunks look like (I did not read the template), and so whether
  retrieval over them is useful. That question is the same on every engine.

The questions as put in v1, now answered by the defaults above:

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

- The Qdrant capabilities behind §3 are measured on 1.19.0 (C0 G1-G4). Still by docs: single-key server ordering,
  and the absence of a regexp match.
- Two Elasticsearch behaviours the design leans on are recalled, not checked, because the lab has no
  Elasticsearch: what `hits.total` counts for a hybrid request (U8), and the union of `knn` and `query` (§3.4). Each
  is marked where it is used. The kNN score scale (U6) is confirmed by Elastic's documentation through the sol
  review, and still not measured.
- The ordering "compile writes after the parse's first dense insert" (U5) is read, not pinned by an existing test.
  If it does not hold somewhere, the compile task fails by name; it does not write a broken collection.
- C0 could not run Serena; C1 starts with it (§7).
- The `query_string` parser is the densest piece of new logic. Its fidelity is bounded by pins C2d-C2f, and by the
  rule that an unknown string is an error.
- Parity with Elasticsearch is argued from the code path, not measured (downside 3).
- Upstream's Go ingestion has not run in the lab; P1 may find missing models or resources unrelated to the connector.
- `UpdateChunks` is two writes (downside 6).
- The profile read before authorisation gives a caller the kind of a foreign dataset id through the error wording
  (§4). Low; it does not give access.
- Collection count per tenant (downside 1) has no bound in code.
- A hand-typed `chunks_…` name passes the fork migration scripts' own predicate (§3.1); runbook note only.
- Once D1 lets upstream datasets exist on qdrant, upstream's `applyDatasetParserConfig` runs there. It is L18's known
  lock-order exception: it locks the knowledgebase row before the documents. Until now it was unreachable on qdrant
  (rebase prompt L18 amendment). It is pre-existing upstream code, and its reachability is new. It goes to the
  register sweep, not into unit 7.

## 12. Review r1 (astra): resolution per finding

Each finding was checked at its cited lines at HEAD `713580751` before the change. All hold.

| Finding | Checked at | Resolution | Where | Pins |
| --- | --- | --- | --- | --- |
| F1 `GetFields` stringifies `tag_feas` | `qdrant/docengine.go:1108-1111`; `elasticsearch/chunk.go:2727-2736`; `reranker.go:992-1001` | Qdrant `GetFields` JSON-encodes a map value, as Elasticsearch | §3.4 | F1 |
| F2 `Total` caps keyword chunk-list paging | `chunk/chunk.go:936-951, 1127` | text-only `Total` is the exact count of the filter; the window is not capped by `TopN` | §3.4 | F2 |
| F3 one fixed field set | `types.go:145`; `wikisearch/engine_service.go:98` | any other `Fields` set is refused by name; keyword values are one term | §3.3, §3.4 | F3a-F3c |
| F4 refusals swallowed by callers | `chat_pipeline.go:532-539, 864-872, 3572-3575`; `deep_researcher.go:395-401`; `dify_retrieval_handler.go:352-359`; `wikisearch/engine_service.go:105` | refusal at each feature's entry, before the feature starts, visible to the user (coordinator decision) | §3.4b | F4a-F4f |
| F5 drop on the wrong path | `dataset/crud.go:579-583, 1003-1009`; `datasetnav.go:916-917` | `deleteDataset` drops the profile-less dataset's store itself | §3.2 | F5a-F5c |
| F6 rename before the first parse | `document_dataset_update.go:928-961`; `infinity/chunk.go:599-606` | `UpdateChunks` on a missing collection is a nil no-op | §3.3, §4 site 8 | F6 |
| F7 vectorless first write | `wiki_map_store.go:73-94, 114-117` | refused by name at the connector; the wiki MAP pre-create covers qdrant | §3.3 | F7a, F7b |
| F8 failed `KNNScores` reranks with zero vectors | `retrieval.go:605-620, 863-866`; `reranker.go:236-248` | the error is returned when the chunks carry no vector column | §3.4 | F8, F8b |
| R1 embedding hides missing rules and promotes optional interfaces | type assertions at the sites in §3.2 | explicit router type, named fields, every `DocEngine` method and every passed-on optional interface written out (coordinator decision) | §3.2, unit C3 | R11, R12 |
| R2 "nothing reaches `ChunkStore` by having no profile" was false | `crud.go:638-642` | wording corrected; the two creating methods require the `knowledgebase` row; residual stated | §3.2 | R13 |
| R3 fork-mode-off branch unreachable | `forkmode.go:31-39` | noted; R5 stays a unit pin | §3.2, §8 | R5 |
| R4 `_id` unspecified | `retrieval.go:576-578`; `elasticsearch/chunk.go:2950` | `_id` and `id` are the original chunk id | §3.4 | C2c |

Also taken from the review: C0's four further tables (§7), and `checkRename`'s second caller in §4.

Not re-verified by this design: the review's statement that no upstream caller at `db1cd5929` drops a per-dataset
store on dataset delete. It is consistent with the HEAD callers read here (`tenant.go:255`, the user delete, memory,
skills) and is quoted as the review's.

## 12b. Review r2 (astra): resolution per fold-in

Each fold-in was checked at its cited lines at `fce66b6f2` before the change. All hold.

| Fold-in | Checked at | Resolution | Where | Pins |
| --- | --- | --- | --- | --- |
| N1 `VisionStore()` dropped by the explicit router | `qdrant/docengine.go:1243`; `forkrun/purge.go:66-76`; `dataset/fork_vision_settings.go:52-62` | passed on through the router, kind-neutral | §3.2 optional-interface table; C3 row | R14 |
| N2 agentic graph search swallows the refusal | `kg_service.go:317-325, 374-385, 445-447, 458-463`; `tool_graph_explore.go:135-160` | `graph_search` gate at the `graph_explore` tool entry, before `Explore`; its field set listed | §3.4 field sets; §3.4b table, gate placement, consequences | F4g, F4f |
| N3 wiki refusal swallowed by the tool | `agent/tool/wiki_query.go:80-102` | `wiki_search` gate at the tool entry before `AvailableFor`; the refusal is the tool's error | §3.4b table and gate placement | F4e |
| N4 default 5 missing | `all_dataset_decisions.md` defaults 5, 6; `crud.go:95-104` | table parser refused at upstream create on qdrant; defaults 5 and 6 in §0 and §10 | §0, §5.1, §10, gap 1 | D1m |
| N5 update bypasses a create-only guard | `update.go:133, 281`; `chat_pipeline.go:517-539` | refused on update as well; the `text_to_sql` chat gate stays as the backstop; upstream's document PATCH (`chunk_method` or `parser_id`) is named as the unguarded third writer | §3.4b consequences, §5.2 | D1n, F4a |

Superseded in v3.1: the table-parser refusals of N4 and N5 and their pins D1m and D1n are removed by coordinator
default 7 (§10). The `text_to_sql` chat gate and pin F4a remain.

## 12c. C0 (`c0_report.md` r2): resolution per uncovered row

Each row was re-read at its cited lines on `lab/u7-create-forms` (`8faf93fe9`). All hold.

| Row | Checked at | Resolution | Where | Pins |
| --- | --- | --- | --- | --- |
| U1 navigation field set | `nlp/datasetnav.go:398-408`; `codegraph callers searchNavForest` (one caller, `ListClusters` :206); v3.1: `ListChildren` :227-235 | not indexed; refused by name at both keyword entries (`nav_keyword_search` in `ListClusters` and `ListChildren`), keyword-less listing untouched; gap 7 | §3.4 field sets, §3.4b | F4h, F4h2, F4f |
| U2 wiki-graph field set | `dataset_artifact_service.go:630-650` | not indexed; refused by name at the entry (`wiki_graph_keyword_search`); gap 8 | §3.4 field sets, §3.4b | F4i, F4f |
| U3 `structureNodeLoader` | `tool_navigate_structure.go:729-776`, `:201`; `codegraph callers structureNodeLoader` (one caller) | the caller passes its `datasetIDs`; the loader sets `KbIDs`. Nothing is refused, so nothing is swallowed | §3.2 admission | U3 |
| U4 `list_chunks` needs regexp | v3: `grep_service.go:64-110` (the wrong function); v3.1: `tool_list_chunks.go:83`, `grep_service.go:171-312` | the tool's live path already lists through `Search` without regexp; the fix is paging in `fetchScoped`'s filter path so a long document is not truncated; grep with a real pattern stays refused | §3.4 | U4, U4b-U4e |
| U5 vectorless compile writers | C0 §3.5 (not re-read line by line: the writer list is C0's) | precondition stated (after the parse's first dense insert); enforced by the F7 refusal, which reaches the compile task; no pre-create | §3.3 | U5a, U5b |
| U6 dense score convention | `elasticsearch/chunk.go:2938-2939`; `oceanbase/helpers.go:125-146`; `reranker.go:236-248, 938-941`; `datasetnav.go:42-44, 1085-1113`; `chunk_helpers_test.go:157, 1028` | raw cosine for every dense `_score` and for `KNNScores`; threshold raw. Verified in C2 against hand-computed cosines and the repository's own cosine code. The live Elasticsearch scale is unverified | §3.4 | C2c, C2k, U6, U6b |
| U7 `min_score` | `knowledge_compile/reader.go:536-568` | accepted and ignored, as on every engine; unknown keys refused by name | §3.4 extra options | U7 |
| U8 hybrid total | `chunk/chunk.go:492, 533` by C0; the union argument in §3.4 | exact count of the lexical filter, as for text only | §3.4 total | U8 |

C0 author's additions:

| Addition | Resolution | Where |
| --- | --- | --- |
| 1, R-G1: an index mutant cannot turn a result pin red | accepted as recorded: the index is pinned by reading `payload_schema` | pin C1q; C2m's G1 mutant changed |
| 2: a text or dense match with `OrderBy` | accepted as recorded: refused by name; every sender is gated | §3.4 table; pin C2n |
| 3: no Go writer of `parser_config.field_map` | confirmed by grep. Default 5 dropped (coordinator default 7) | §10 |

Also folded in from C0: the G5 figures (downsides 1 and 5), the rank-feature reading (§3.4), the `id` repeated in an
availability update (pin C1h2), and the open Serena run (C1's first step). C0's filter-key inventory
(`c0_report.md` §3.7) is C1's input for further payload indexes; the design still requires only the three of §3.1.

## Register candidates from C0 (for the coordinator)

Not fixed in unit 7 except where noted. Proposed wording, upstream origin in each case:

1. **Compile `SearchSimilar` sends `min_score`, which no engine reads.** `knowledge_compile/reader.go:544` puts
   `min_score` into the dense expression's `ExtraOptions`, and the comment at :565-568 says the engine enforces KNN
   eligibility with it. No engine reads the key (grep: those are its only two lines). So eligibility for compile's
   similar-product lookup is enforced nowhere, on any engine. Unit 7 ignores the key for parity (§3.4).
2. **`list_chunks`' filter path reads one window; `ListByDocIDs` is dead code.** (Corrected in v3.1; C0's wording
   named the wrong function.) `fetchScoped`'s metadata-filter path asks for a single window of
   `MAX_RESULT_WINDOW` and only logs when the document is longer (`agentic_rag/grep_service.go:289-310`), so the
   deep read silently loses the tail on any engine that takes that path. Unit 7 fixes it generally (§3.4, U4); it is
   an upstream PR candidate. Separately, `GrepAdapter.ListByDocIDs` (`grep_service.go:64`) has no non-test caller.
3. **The Go tree has no writer of `parser_config.field_map`.** `dao/kb.go:483-500` is the only reader. SQL chat is
   reachable only for a dataset whose field map was written outside Go, so the Go table pipeline
   (`builtin_registry.go:27`) gives no text-to-SQL on any engine. Whether the Go table pipeline should write one is
   the text-to-SQL follow-up's first question.

For RC-184: engines disagree on the dense score scale. Elasticsearch rescales a cosine kNN score to `(1 + cos) / 2`
(Elastic dense-vector reference 8.19, confirmed by the sol review; not measured here), while OceanBase's `KNNScores`
and `RerankStandard` use the raw cosine (`oceanbase/helpers.go:127-140`, `reranker.go:236-248`). The same fixed
thresholds (`navMergeThreshold` 0.80, the similarity threshold) therefore mean different things per engine. Unit 7's
surface uses the raw cosine (U6).

## 12d. Sol review of C0 and v3: resolution per finding

Each finding was checked at its cited lines on `lab/u7-create-forms` before the change. All five hold.

| Finding | Checked at | Resolution | Where |
| --- | --- | --- | --- |
| 1 default 5 superseded; gaps 7 and 8 already decided | main checkout `all_dataset_decisions.md` items 7, 8; `go_lab_rebase_prompt.md:2091` | default-5 bullets, consequences and pins D1m, D1n removed; pin D1o added; the L-section line rewritten; gaps 7 and 8 recorded as settled refusals with one shared follow-up | §0, §3.4b, §3.5, §5.1, §5.2, §7 D1, §8, §10; rebase prompt |
| 2 U4 targets an unused path | `grep -rn ListByDocIDs` (definition and one comment only); `tool_list_chunks.go:83`; `grep_service.go:171-312` | U4 retargeted at `fetchScoped`; the fix is paging its filter path; C0's claim corrected in `c0_report.md` | §3.4, §7 C3, pins U4, U4c-U4e, register candidate 2 |
| 3 navigation gate misses `ListChildren` | `dataset_artifact_service.go:993-998`; `datasetnav.go:227-235` | second gate in `ListChildren`; separate pins for clusters and children; C0's row corrected | §3.4b, gap 7, pins F4h, F4h2 |
| 4 D3 amendment lacks its activation | `fork_predicate_design.md:176-180` | "takes effect with C1-C3 and D1; until then the bullets above describe HEAD" added | predicate design D3 |
| 5 false Elasticsearch counting limit | `elasticsearch/chunk.go:1764` (`WithTrackTotalHits(true)`) | sentence removed; both sides count exactly | §3.4 total |

Also from the review: Elasticsearch's rescaled cosine score is documented, so §3.4, §10 and the RC-184 note state it
as confirmed by documentation, not as recalled.

## Register candidates

- Upstream, Infinity: a dataset delete leaves the dataset's table, and rows not keyed by a document (review F5).
- Upstream: a failed `KNNScores` on an engine without the vector column reranks with zero vectors (review F8); the
  fix here is general.

- Dify retrieval answers a mixed selection with HTTP 500 (§6).
- Dialog and search-app saves accept a mixed dataset set (§6).
- Enumeration D4's remaining part (Q8).
