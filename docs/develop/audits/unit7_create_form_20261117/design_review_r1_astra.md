# Unit 7 design v1.1 review, round 1 (astra) (2026-11-17)

Reviewer: codex gpt-6-astra (profile: default). Scope: `design.md` at `cf091a881` (v1.1), with `enumeration.md` r2,
`enumeration_review_r1_sol.md` and `../seam_audit_20261114/all_dataset_decisions.md`. Read-only; no builds, tests or
service probes. Codex left the tree unchanged (`git status`). Every finding below was re-read at the cited lines by the
reviewing agent; findings R1-R4 come from that check and are not Codex's. Severities marked "adjusted" differ from
Codex's own.

## Impact checked

CodeGraph index was initialized and up to date. Tools: CodeGraph `explore/node/callers/callees/impact`, Serena
`find_referencing_symbols` for interface dispatch (it found compile reader/writer references CodeGraph's interface
caller lists omit). The reviewing agent added grep for literals and type assertions only.

| Symbols / contract | Tool | Callers, writers, readers checked |
| --- | --- | --- |
| `DocEngine`, `InitDocEngine`, `qdrant.NewDocEngine` | CodeGraph impact/node/callers | server init → global engine → ingestion, dataset/document services, retrieval, compile/wiki/navigation, agents, admin cleanup, memory, skills |
| `CreateChunkStore`, `InsertChunks` | CodeGraph callers/node; Serena | tenant store creation; ingestion insert callbacks; `AddChunk`; compile `WriteMerged`, `WriteMergedStructure`, `insertWikiGraphChunks`; wiki active/version/contribution stores; dirty-wiki replacement; navigation insert/split; memory, skill |
| `UpdateChunks` | CodeGraph callers/node; Serena | chunk edit/availability, document rename, dataset pagerank, citation feedback, wiki page edits, document availability, compile `StripMergedSources`, navigation clusters, memory |
| `DeleteChunks`, `DropChunkStore` | CodeGraph callers/callees/node; Serena | dataset/document delete, connector rebuild, fork purge, ingestion reconciliation, compile and wiki cleanup, graph/skill artifact delete, navigation cleanup, admin user delete, tenant delete, memory/skill delete |
| `Search`, `GetChunk`, `ChunkStoreExists` | CodeGraph callers/node; Serena | retrieval and vector hydrate; chunk list/get/edit; embedding check; image cleanup; compile readers/writers; wiki search/backfill; navigation; graph retrieval; agentic BM25/grep/compiled evidence; artifact/file services; memory/skills |
| `KNNScores`, `GetScores`, `GetFields`, `GetAggregation`, `GetHighlight`, `GetChunkIDs` | CodeGraph callers/node | `RetrievalService.Search` projection, aggregation, highlights; `scoreSearchResult` → KNN → rerank |
| `RunSQL`, GraphRAG, graph allow-list, regexp | CodeGraph callers/node | SQL chat; GraphRAG via chat, deep research, Dify; agentic KG search; compile writer allow-list; grep optional interface |
| `forkprofile.Of/Scope/Config/Guard`, `forkmode` | CodeGraph explore/callers/node | ingestion/retrieval classification, document PATCH backstop, dataset delete, settings reads; fork create writes knowledgebase and profile rows in one transaction (`fork_routes.go:333-350`) |
| Eight dispatch sites | CodeGraph callers/node/callees | create handler/service, update, embedding check, upload name, document PATCH, document-name check, `checkRename` (also called from `UpdateForkDocument`, beyond the design's table) |
| Delete/profile order | CodeGraph callees/node; read | `deleteDataset` engine cleanup (`crud.go:580-596`) precedes the profile delete (`crud.go:638-642`); admin external cleanup precedes row delete |
| Optional engine interfaces (reviewing agent) | grep for type assertions | `indexedChunkProbe` (`document_dataset_update.go:894`), `visualGraphWiper` (`crud.go:592, 678`, `forkrun/visualgraph.go:166`, `fork_visual_graph.go:507`), `ownerDetacher` (`forkrun/purge.go:133`), `forkEmbeddingStore` (`fork_embedding_check.go:88`), `chunkPagerankAdjuster` (`chat_session.go:945`, not implemented by Qdrant), `regexpSearchable` (`grep_service.go`) |
| Web create/update | CodeGraph node; `git show db1cd5929` | page → dialog → exported `InputForm` → save hook → `kbService.createKb` (only caller: `datasets/hooks.ts:29`); update hook consumers: settings, fork saving button, rename. Upstream `InputForm` is exported; its imports resolve at HEAD |

Verified clean: the query discriminator keeps the raw-body boundary (L31); the user-chosen kind does not violate
`web/AGENTS.md:42-46`; fork create writes both rows in one transaction, so there is no create-time profile window;
`deleteDataset` and admin delete order is as the design states; no import cycle (`engine` already imports `dao`, and
`forkprofile` imports only `dao`, `entity`, `forkmode`); `GetAggregation` and `GetHighlight` are pure over hits in
Elasticsearch too.

## Findings

### F1. Inherited `GetFields` stringifies `tag_feas`, silently zeroing tag ranking
- UNIT: C2/C3 (§3.2 pure helpers, §3.4 `RankFeature`, downside 1b)
- SEVERITY: High
- VERDICT: fix before C2
- REASON: Qdrant `GetFields` turns a map value into `fmt.Sprintf("%v")` ("map[topic:1]"); the reranker reads `tag_feas`
  from the `GetFields` output and drops a string it cannot JSON-parse, so tag scores become 0 without an error.
- EVIDENCE: `internal/engine/qdrant/docengine.go:1108-1111`; Elasticsearch JSON-encodes maps
  (`elasticsearch/chunk.go:2727-2736`); `retrieval.go:992` `GetFields`; `reranker.go:780-790` reads `field[chunkID]`,
  `reranker.go:992-1001` `parseTagFeasRerank` returns empty on parse error. Design 1b says `tag_feas` is "a plain
  object ... scored in Go" and §2.2 calls the helpers already present.
- SCOPE: Qdrant `GetFields` (map → JSON as Elasticsearch), a C2 pin with an object `tag_feas` through `GetFields` into
  the rerank.

### F2. `Total` as the candidate count truncates keyword chunk-list pagination
- UNIT: C2 (§3.4 "Total"; pins C2a, C2g)
- SEVERITY: Medium
- VERDICT: fix the contract
- REASON: the chunk list with keywords sends a `MatchText` (TopN 100) and returns `searchResp.Total` as the page total,
  so `max(TopN, offset+limit)` caps the reported total at 100 for page 1.
- EVIDENCE: design.md:274-275; `service/chunk/chunk.go:936-951`, `:1127`; `query_builder.go:405` (TopN 100).
- Scenario: 250 keyword matches in one document, page 1 of 20: Total ≤ 100, later pages unreachable.
- SCOPE: §3.4 Total rule (exact count of the filtered match set for listings with a match expression, or a named rule),
  a pin with more matches than TopN.

### F3. A fixed seven-field lexical vector cannot serve callers' own `Fields` and boosts
- UNIT: C1/C2 (§3.1, §3.3 lexical spec, §3.4 lexical filter)
- SEVERITY: High
- VERDICT: fix in the design
- REASON: `MatchTextExpr.Fields` carries per-caller fields and boosts, but the design indexes one boost-baked vector over
  seven fixed fields and has no check that a request's fields match it, so other field sets are served silently.
- EVIDENCE: design.md:133, 241-243, 255-268; `engine/types/types.go:145`; `wikisearch/engine_service.go:98`
  (`content_with_weight^2, title_tks^5, content_ltks`; `content_with_weight` is not one of the seven).
- Scenario: wiki search matches against raw `content_with_weight`; on `ChunkStore` it is answered from the seven token
  fields with QueryBuilder's boosts, missing or misranking hits, with no error. (Reviewing agent, Low, same area:
  `important_kwd` is a keyword field in Elasticsearch, matched as a whole value; whitespace-splitting it into
  `lex_terms` matches single words Elasticsearch would not.)
- SCOPE: §3.4: refuse by name any `Fields` set other than the indexed one, or define field-aware vectors; C0 table
  lists each caller's field set; a pin per supported set.

### F4. "Refused by name" does not reach the user: callers swallow the connector's refusal
- UNIT: C0/C2 (§3.5 gaps 1, 2, 5; Q4 of the brief)
- SEVERITY: High (contract claim), impact is a silently degraded answer, not data loss
- VERDICT: fix in the design
- REASON: SQL chat, GraphRAG in chat, deep research and Dify, and wiki search log the engine error and continue with
  ordinary retrieval or an empty result, so the named connector refusal is never shown.
- EVIDENCE: `chat_pipeline.go:538-539`, `:3572-3575` (RunSQL failure → `nil, nil`); `chat_pipeline.go:870-872`
  (KG failure → "falling through"); `deep_researcher.go:399-401`; `dify_retrieval_handler.go:359` (error ignored);
  `wikisearch/engine_service.go:105` (error → empty result, nil).
- SCOPE: either feature-entry admission (refuse `use_kg`, SQL field maps, wiki search on upstream Qdrant datasets by
  name) or rewording §3.5 to "degrades silently, logged" with operator acceptance in §10 Q1; public-response pins either
  way.

### F5. The fallback drop is placed on the wrong path; ordinary dataset delete leaves the collection and dataset-level rows
- UNIT: C3 (§3.2 "Dataset delete does not drop the store"; P1 step 3)
- SEVERITY: Medium (adjusted from High: no fork data at risk; P1 would expose it)
- VERDICT: fix in the design
- REASON: no upstream caller drops a per-dataset store on dataset delete (reviewing agent: at `db1cd5929` the only
  `DropChunkStore` callers are user delete, tenant, memory and skills), and the design's fallback adds the drop beside
  `user_delete.go:572`, which `DeleteDatasets` never reaches.
- EVIDENCE: design.md:224-228, 464; `dataset/crud.go:579-583`, `:1003-1009` (delete by `doc_id` of the document list);
  `admin/user_delete.go:569-580`; navigation cluster rows carry `doc_id = kbID` (`datasetnav.go:916-917`), so they
  survive the `doc_id` delete.
- SCOPE: `deleteDataset` drops the upstream dataset's collection after `deleteDatasetEngineData`, profile-less only,
  before the row transaction (keep R7's order); C0 question answered now; pin collection absence after dataset delete.

### F6. Renaming a document before the first parse fails after the SQL rename
- UNIT: C3/D1 (§4 site 8; §3.3 `UpdateChunks` missing collection; pin D1k)
- SEVERITY: Medium
- VERDICT: fix in the design
- REASON: §3.3 makes a missing collection `ErrIndexNotFound`, collections are created lazily, and `applyDocumentRename`
  writes SQL first and only skips the engine on Elasticsearch with zero chunks.
- EVIDENCE: design.md:237, 332; `document_dataset_update.go:928-961`. Reviewing agent: Infinity, the per-dataset
  precedent the design follows, returns nil on a missing table (`infinity/chunk.go:599-606`); `dataset/update.go:603`
  tolerates `ErrIndexNotFound` only for pagerank. The same applies to the other `UpdateChunks` writers on a dataset
  without a collection (availability, chunk feedback, wiki refresh).
- SCOPE: §3.3 missing-collection rule for `UpdateChunks` (Infinity's no-op is the consistent choice for a lazily
  created store) or a guard at each caller; pin rename of an unparsed document beside D1k.

### F7. A vectorless first write has no collection-creation path
- UNIT: C0/C1 (§3.3 `InsertChunks`; G4; pins C1c, C1d)
- SEVERITY: Medium
- VERDICT: resolve before C1
- REASON: the collection's dense size comes from the first chunk carrying a vector, but wiki MAP state/version rows are
  inserted vectorless and pre-create a store only on Infinity.
- EVIDENCE: design.md:129, 235, 447; `knowledge_compile/wiki_map_store.go:73-94`, `:114-117`, `:232`.
- SCOPE: define the initial state (create with the dataset's embedding size resolved as for Infinity, or refuse by
  name); pin vectorless-first-write followed by a dense insert. Adding the named vector later is the ≥1.18 step §3.1
  chose to avoid.

### F8. A failed `KNNScores` falls back to a rerank with zero vectors
- UNIT: C2 (§3.4 `KNNScores`; pin C2k)
- SEVERITY: Medium (adjusted from High: only on a failed second request)
- VERDICT: fix in the design
- REASON: on a `KNNScores` error `scoreSearchResult` logs and calls `RerankStandard`, which reads `q_N_vec` from the
  chunks; Qdrant hits do not select it (`retrieval.go:864`), so vector similarity becomes 0 and the threshold can drop
  every hit.
- EVIDENCE: `retrieval.go:605-620`, `:863-866`; `reranker.go:236-248` (`zeroVector` default).
- SCOPE: add the vector column for Qdrant on this path or return the error; pin an injected `KNNScores` failure through
  retrieval.

### R1. The router's embedding makes C3's "compile-time" failure state false and promotes optional interfaces past the predicate (reviewing agent)
- UNIT: C3 (§3.2 router, §7 C3 failure state)
- SEVERITY: Medium
- VERDICT: fix in the design
- REASON: a router that embeds `*qdrant.DocEngine` satisfies `DocEngine` through promotion, so a chunk method left
  un-overridden compiles and goes to the bounded surface; for the same reason every optional interface the fork engine
  implements reaches callers without the predicate.
- EVIDENCE: design.md:176-186, 433; type assertions listed under "Impact checked". Today each is gated to fork paths
  (`crud.go:592, 664` check `forkProfile != nil`; `checkRename` is site 8), but the design names only
  `DocumentChunksIndexed`.
- SCOPE: C3 holds the bounded engine in a named field (not embedded) and implements `DocEngine` explicitly, or a test that
  enumerates `DocEngine`'s methods by reflection against the router's rule table; §3.2 lists each optional interface
  with its gate.

### R2. "Nothing reaches `ChunkStore` by having no profile row alone" does not hold (reviewing agent)
- UNIT: C3 (§3.2 admission)
- SEVERITY: Low
- VERDICT: fix the wording or add a check
- REASON: any non-empty `datasetID` without a profile row (an unknown id, or a fork dataset after its delete committed)
  is admitted, and `InsertChunks` creates a collection on first write, so a writer racing a fork dataset's delete leaves
  an orphan `chunks_ragflow_<tenant>_<kb>` collection.
- EVIDENCE: design.md:190-197, 235; profile removed at `crud.go:638-642`.
- SCOPE: §3.2 states the residual or makes `InsertChunks`/`CreateChunkStore` require the knowledgebase row; SUSPECTED as
  to how often it is reachable.

### R3. The router's "fork mode off" branch is unreachable (reviewing agent)
- UNIT: C3 (§3.2 line 188-189; pin R5)
- SEVERITY: Low
- VERDICT: note
- REASON: fork mode is on exactly when the engine is qdrant (`forkmode.go:31-39`) and the router is built only in the
  qdrant case, so R5 pins a state production never reaches until the D1 signal moves (§9).
- SCOPE: R5 kept as a unit pin with that note in §8.

### R4. `_id` of a `ChunkStore` hit is unspecified (reviewing agent)
- UNIT: C2 (§3.1 point id, §3.4 hits)
- SEVERITY: Low, SUSPECTED
- VERDICT: specify
- REASON: points are stored under `StorageID(chunk id)` and the design says hits carry `_id` without saying which id;
  retrieval and `KNNScores` callers treat `_id` as the chunk id (`retrieval.go:576-578`;
  `elasticsearch/chunk.go:2950`).
- SCOPE: §3.4 states `_id` = original chunk id; C2c asserts it.

## Units and pins (Q5)

C0's gates G1-G5 exercise Qdrant capabilities only; none of F1-F8 is a server capability, so C0 as written would pass
with every one of them open. Add to C0's shape table: each `MatchTextExpr.Fields` set in use (F3), each `Total` reader
(F2), each first-write shape (F7), and each feature-entry error path (F4). Missing pins: F1 (object `tag_feas` through
`GetFields`), F2 (matches > TopN), F5 (collection gone after `DeleteDatasets`), F6 (rename before parse), F7
(vectorless first write), F8 (injected `KNNScores` failure), R1 (router method coverage).

## Verdict

SHIP WITH FIXES. The layout, the query discriminator, the web split and the delete order are sound. F1, F3 and F4 must
change the design before C2 and the gap acceptance in §10; F2 and F5-F8 and R1 are design text plus pins.
