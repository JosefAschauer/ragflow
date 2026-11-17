# Unit 7 C0: request-shape enumeration and Qdrant capability gates (2026-11-17)

Input: `../design.md` v2.1 (`b0a73fc6d`), branch `lab/u7-create-forms` from `spike/go-qdrant-rc1` `fce66b6f2`. Read-only
enumeration plus one gate run against the lab's `qdrant-go`. No connector, dispatch or web code.

**Corrections after the sol review (`../c0_v3_review_sol.md`, 2026-11-17).** Two reachability claims below are
wrong. The rows are left as written so the review's citations still match; read them with these corrections:

- **U4 and register candidate 2 (§2, §3.2 "Regexp", §3.6, §6).** `list_chunks` does not call
  `GrepAdapter.ListByDocIDs`; that function has no non-test caller. The tool uses `deepReadService`
  (`tool_list_chunks.go:83`) → `ListDocumentChunkIndex` and `FetchChunksByID` (`grep_service.go:171, 178`) →
  `fetchScoped` (:198-312). `fetchScoped` uses `SearchByRegexp` only when the engine offers it and otherwise lists
  through `Search`. So the deep read is not lost on an engine without regexp. What is true instead: that `Search`
  reads one window of `MAX_RESULT_WINDOW` and only logs a longer document (:289-310). Design v3.1 §3.4 takes that.
- **U1 (§2, §3.1, §3.2, §3.6).** `ListNavChildren` (`dataset_artifact_service.go:993-998`) does not go through
  `ListClusters`. It calls `NavService.ListChildren` (`datasetnav.go:227-235`), which passes its keywords to
  `navKeywordExpressions` itself. The navigation field set therefore has two keyword entries, `ListClusters` and
  `ListChildren`. Design v3.1 §3.4b gates both.

The completeness statement of §0 holds with these two corrections.

Marking used in the tables:
- "§x" means the row is covered by that section of design v2.1.
- **NOT COVERED** means the design does not cover the row. Under C0's failure state it goes back to the design before
  C1 and C2; this report does not design around it.
- wire: the ChunkStore serves the shape through the design's general translation.
- refuse: the ChunkStore refuses it by name.
- gated: a feature-entry gate refuses it before the engine is reached (§3.4b).

## 0. Outcome

- **Gates G1-G4 PASS on qdrant-go 1.19.0, and G5 is measured.** §1 has the evidence. The downside verdict holds:
  - G1 and G2 pass, with negative controls that would have shown a failure.
  - G5 is within the design's "medium" for downside 1.
- **(c) answered by reading; the Elasticsearch half rests on recalled behaviour.** Elasticsearch documentation was
  not consulted in this session, and the lab has no Elasticsearch.
  - Recalled: an Elasticsearch cosine kNN hit, and so `KNNScores`, scores `(1 + cos) / 2`, and the kNN `similarity`
    threshold is raw cosine. The repo's own comments call that score a cosine. The convention is open (U6).
  - Qdrant returns raw cosine (measured).
  - By reading: rank-feature clauses do not change the candidate cut under the recall weights, because the scored
    query's boost is 0.
  - §4 has the evidence.
- **Eight rows are NOT COVERED**, listed in §2. They block C1 and C2 until the design takes them.
  - Until U3 is taken, design §0's "nothing falls back silently" does not hold for `navigate_structure`'s snippet
    pass.
  - U1, U2 and U4 extend the list of gaps for upstream datasets: navigation keyword search, wiki-graph keyword search
    and the `list_chunks` deep read.
  - None of the eight is major in the design's sense: none endangers fork data or the surface's fitness.

## 1. Gates G1-G5 (measured, 2026-11-17, run `20261117t132038`)

How the run was done:
- Probe script: `c0_gates_probe.sh`. Full request and response log: `gates_run_20261117t132038.txt`. Disk figures:
  `gates_run_20261117t132038_disk.txt`.
- The probe ran from a throwaway `curlimages/curl:8.10.1` container on `ragflow-go-lab_qdrant-go-private`, against
  qdrant-go at `172.20.0.2:6333`. `GET /` answered version `1.19.0`, commit `74f3e85b`. The run never touched
  localhost:6333.
- It wrote only to four collections, `u7c0_20261117t132038_{ds,ctl,empty,small}`. An EXIT trap deleted exactly
  those names, and every DELETE asserted the prefix first. All four deletes answered HTTP 200.
- The 14 pre-existing collections were listed with their point counts before and after the run. The two lists are
  identical (`diff` empty; `ragflow_18ae…` 369342 points, `ragflow_b6d5…` 615, `ragflow_trial-tenant` 6, the ten
  `_vision` and two `doc_meta` collections unchanged).
- The values in the table were checked against the committed log with `grep -c`: count 3 (2 hits: ds and ctl),
  2.2287211, 0.8266785, 0.5753642, 0.9805807, 0.7452414, 0.9962406, 0.5883484, point 5's lexical-only vector, point 8's
  empty vector map, and four DELETEs with HTTP 200.
- After the run, a fresh `GET /collections` lists exactly the 14 pre-existing names and no `u7c0_*` name. The script's
  own before and after lists skip that prefix, so this separate listing is the leftover check.
- An earlier run (`20261117t132005`) passed G1-G4 identically. Its G5 batch failed on a shell argument limit, so
  that run is superseded. It cleaned up the same way: before and after lists equal, four deletes HTTP 200.

Fixture collection `ds`:
- Dense vector `q_4_vec`, cosine. Sparse vector `lexical` with `modifier: idf`. `on_disk_payload`.
- Keyword indexes on `lex_terms`, `doc_id` and `kb_id`; integer index on `available_int`.
- Seven points in `kbA` and one in `kbB`. Point 5 carries no dense vector; point 8 carries no vector at all.

Control collection `ctl`: the same points, but `lexical` has no modifier and the collection has no payload index.

| Gate | Request (abridged; full bodies in the log) | Result | Control | Verdict |
| --- | --- | --- | --- | --- |
| G1 | scroll and exact `count` with filter `must kb_id=kbA`, `min_should {conditions: [lex_terms any [alpha], lex_terms any [beta], {must: [lex_terms=beta, lex_terms=gamma]}], min_count: 2}` (the nested `must` is a phrase clause) | ids {1, 2, 6}; count 3 (3 clauses, 2, 2). Point 3 (alpha only) and point 5 (alpha only) are excluded | `min_count: 1` widens the set to {1, 2, 3, 5, 6} | **PASS** |
| G1, no index | the same filter on `ctl`, which has no keyword index | {1, 2, 6}; count 3 | — | see row R-G1 below: an index mutant cannot turn a result pin red |
| G2a | sparse `query {indices [1001,1002,1003]}` `using lexical`, with the G1 filter | 1 (2.2287), 6 (1.6534), 2 (1.4020); only filter matches | — | **PASS** |
| G2b | sparse query alpha+gamma, filter `kb_id` only | point 6 (gamma only) 0.8267 ranks above points 3 and 5 (alpha only) 0.5754 | `ctl` without the idf modifier: 2.0, then 1.0 for 2, 3, 5 and 6 (a tie) | **PASS**: idf changes the order |
| G2c | dense `query [1,0,0,0]` `using q_4_vec`, G1 filter, `score_threshold 0.95` | 1 (1.0), 2 (0.99388) | without the threshold: 1, 2, 6 (0.5) | **PASS** |
| G3 | dense `query [1,0.2,0,0]`, filter `has_id [1,3,4,5,7]` + `kb_id=kbA`, `params.exact`, limit 5 | 1: 0.98058, 3: 0.74524, 4: 0.0; 5 (no dense vector) absent; 7 (kbB) absent | without `has_id`: also 2 (0.99624) and 6 (0.58835) | **PASS**: equal to the hand-computed cosines 1/√1.04, 0.76/√1.04, 0, 0.92/(√1.04·√0.82), 0.6/√1.04 |
| G4 | upsert point 5 with only `lexical`; point 8 with `vector: {}` | both HTTP 200. Retrieve: point 5 has `{lexical}`, point 8 `{}`. A later dense query returns 1, 2, 3, 6, 4 and neither 5 nor 8 | — | **PASS** |
| G5 | empty collection with `q_1024_vec`, `lexical` (idf) and four payload indexes; the same with 400 synthetic points (1024-dim, 60 sparse terms, about 3 KB of payload text each) | disk: empty 480 KiB (segments 428, WAL 16, 2 segments). Small: 6820 KiB (segments 3052, WAL 3732, after the 5 s flush). Process RSS (`/metrics` `memory_resident_bytes`): 568.0 MB before, 600.4 MB after both collections, so +32.3 MB for both together. That is an upper bound; it includes allocator noise | — | measured. The synthetic points stand in for a parsed document, which the lab has none of on this surface. Each upstream dataset's fixed cost is about 0.5 MiB disk and two segments |

Notes from the run:
- **IDF is collection-wide.** It counted the `kbB` point in G2b. That is why a per-dataset collection keeps lexical
  ranking per dataset (§3.1 row 2).
- **A point with no dense vector is absent from a dense query.** It does not score 0 (G3, G4). `KNNScores` then
  answers "absent" for such a chunk. `RerankWithKNN` reads a missing id as 0 (`reranker.go:938-941`), as it does for
  Elasticsearch.
- **R-G1 (design row).** Pin C2m's G1 mutant ("without the keyword index") cannot turn a result pin red: the filter
  gives the same answer without the index. A pin for the index has to read the collection's `payload_schema`.

## 2. Rows not covered by design v2.1

| # | Row | Evidence | Why it is not covered |
| --- | --- | --- | --- |
| U1 | **Field set `content_ltks^10, content_sm_ltks`**: dataset navigation keyword search (`navKeywordExpressions`, `nlp/datasetnav.go:404-408`) → `searchNavForest` → `ListClusters` → `DatasetArtifactService.ListNavClusters` / `ListNavChildren` (`dataset_artifact_service.go:979-998`) | the error is returned to the API, so it is visible | §3.4 refuses every set except the indexed one. Navigation keyword search over an upstream dataset would fail, and that is not among gaps 1-6 |
| U2 | **Field set `title_tks^10, title_sm_tks^5, content_ltks^2, content_sm_ltks`**: wiki graph keyword search (`DatasetArtifactService.GetWikiGraph`, `dataset_artifact_service.go:636-650`) | the error is returned, so it is visible | same as U1. Not a named gap |
| U3 | **`Search` on a dataset index with empty `KbIDs`, whose caller swallows the error**: `structureNodeLoader` (`agentic_rag/tool_navigate_structure.go:761-776`, the drill-down snippet pass of `navigate_structure`, caller `readStructureDocCore` :756) sends `Filter {id: ids}` without `KbIDs`, and `err → nil` | read | §3.2 R10 refuses the shape by name, so for an upstream dataset the snippet pass would come back silently empty. The design's "C0 checks the rest" needs a decision here: pass the dataset ids, or gate the tool |
| U4 | **Deep read `list_chunks` requires `SearchByRegexp`** for a match-all listing: `GrepAdapter.ListByDocIDs` (`agentic_rag/grep_service.go:64-79`) returns `ErrRegexpNotSupported` when the engine lacks `regexpSearchable` | read | Gap 4 names regexp grep only. `list_chunks` is a plain listing that the ChunkStore could serve, but on qdrant the router withholds `regexpSearchable` (§3.2), so the deep read fails for upstream datasets. The error goes back to the agent as a tool error. Whether the user sees it is not established |
| U5 | **Vectorless writers with no pre-create** (the design's rule: each first writer carries a vector or gets the wiki MAP pre-create): wiki contribution state (`knowledge_compile/wiki_contribution.go:123-135`, never a vector); compile structure rows, where `kg_build_meta` has no vector and entity/relation rows have one only when `len(b.Vector) > 0` (`writer.go:589, 618, 635`); merged and doc-level products (`writer.go:300, 1050, 1863`, vector only when `dim > 0`); wiki products (`knowledge_compiler_wiring.go:333`) | read | These run during knowledge compile, after the document's parse. The parse writes vectors and so creates the collection. That ordering is read, not pinned, and the design states neither the ordering nor a pre-create for them. Into a missing collection each would hit the F7 refusal |
| U6 | **`_score` convention for dense hits** (not only `KNNScores`): `navMergeThreshold = 0.80` is compared with a dense-hit `_score` (`datasetnav.go:42, 838, 1088-1113, 584`). The retrieval `VectorOnly` branch uses `_score` as the similarity against the caller's threshold (`nlp/retrieval.go:558-590`). Compile and claim readers record it (`reader.go:569`, `compiled_evidence.go:1057`, `knowledge_compiler_wiring.go:1010`) | read. The Elasticsearch half is recalled and was not checked against docs | §3.4 leaves only the `KNNScores` convention to C0, but every dense-leg `_score` needs one. The thresholds read it directly. With `(1+cos)/2`, the 0.80 navigation merge means cos ≥ 0.6; with raw cosine it means cos ≥ 0.8. There are two candidates. (a) Recalled Elasticsearch behaviour: a cosine kNN `_score` is `(1+cos)/2`, while the `similarity` threshold is raw. (b) What the repo's comments assume: "clean cosine similarities" (`elasticsearch/chunk.go:2939`) and "Report the engine score as the similarity" (`retrieval.go:558-566`); OceanBase returns raw cosine. The design must pick one and verify it before pins C2c and C2k. Qdrant gives raw cosine (G3) |
| U7 | **`min_score` ExtraOption** on a dense request: knowledge-compile `SearchSimilar` (`knowledge_compile/reader.go:544`). Its comment (:565-568) says "KNN eligibility is enforced by the engine's min_score filter" | grep: no engine reads `min_score` (`grep -rn min_score internal` finds only these two lines) | The design does not say what the ChunkStore does with an `ExtraOptions` key that Elasticsearch ignores. The ChunkStore must ignore it, for parity, or refuse it. Separately, the comment is wrong on every engine (register candidate, §6) |
| U8 | **`Total` of a hybrid request, read as the user's page total**: `ChunkService.RetrievalTest` returns `Total: res.Total` (`chunk/chunk.go:492, 533`), from `RetrievalService.Search` → `searchResult.Total` (`retrieval.go:1012`); also `mcp_retrieval.go:243` `total_chunks` and `total_pages` | read. The Elasticsearch half is recalled and was not checked against docs | §3.4's third rule, "Elasticsearch's kNN is bounded by k in the same way", holds for a dense-only request. A hybrid request on Elasticsearch carries a top-level `query`. From memory, its `hits.total` then counts every document matching the query or the kNN, not bounded by k. If so, the retrieval test's total and page count would differ |

Rows the design covers that C0 nevertheless records as design text to add:
- R-G1 (§1): the index-pin method.
- **Text or dense match plus `OrderBy`.** Elasticsearch sorts by the order and drops the score
  (`elasticsearch/chunk.go:1400-1405`). §3.4 orders only the no-match listing. Every caller that sends the
  combination is behind a gate: `kgSearchRaw` with `mention_count_int` (graph_explore, N2) and `graphRowSearch` (the
  dataset-structure graph allow-list, gap 3). So refuse-by-name is enough, but §3.4 should name it.

## 3. Enumeration tables

### 3.1 `MatchTextExpr.Fields` sets in use (literal sweep of every constructor plus `QueryBuilder`)

| Set | Constructors | Index | Design |
| --- | --- | --- | --- |
| default seven (`title_tks^10, title_sm_tks^5, important_kwd^30, important_tks^20, question_tks^20, content_ltks^2, content_sm_ltks`) | `QueryBuilder.Question` (`query_builder.go:78-86, 402, 616, 654`): retrieval, chunk list keywords (`chunk.go:936-939`), agentic `bm25_search` through its tokenizer (`bm25_service.go:192-199`) | dataset | §3.4 wire |
| empty `Fields` (the engine's default: the seven above, `elasticsearch/chunk.go:2480-2487`) | `bm25_service.go:192, 196` (no tokenizer registered) | dataset | §3.4 wire ("empty = default") |
| `content_with_weight^2, title_tks^5, content_ltks` | `wikisearch/engine_service.go:97` | dataset | §3.4b gated (`QueryPages`, `wiki_query`) |
| `content_ltks, content_sm_ltks` | `agentic_rag/kg_service.go:460` | dataset | §3.4b gated (`graph_explore`, N2) |
| `entity_kwd^10, content_ltks^2` | `graph/search.go:140` (no production caller: `SearchEntities` and `SearchEntitiesByTypes` have test callers only), `graph/pipeline.go:205` | dataset | §3.4b gated (gap 2: chat, deep research, Dify; the only `graph.NewPipeline` callers: `chat_pipeline.go:865`, `deep_researcher.go:394`, `dify_retrieval_handler.go:351`) |
| `content_ltks, from_entity_kwd, to_entity_kwd` | `graph/search.go:177` (no production caller), `graph/pipeline.go:267` | dataset | same, gap 2 |
| `content_ltks^10, content_sm_ltks` | `nlp/datasetnav.go:404` | dataset | **NOT COVERED (U1)** |
| `content_ltks^10, content_sm_ltks` | `dataset_structure_graph.go:1351` | dataset | gap 3: `datasetStructureSupported` refuses qdrant before the search (`dataset_structure_graph.go:670-681`, visible error `errDatasetStructureUnsupported`) |
| `title_tks^10, title_sm_tks^5, content_ltks^2, content_sm_ltks` | `dataset_artifact_service.go:636` | dataset | **NOT COVERED (U2)** |
| `content`; skill fields | `memory.go:1517`; `skill_search.go:361, 409, 468` | memory, skill | §3.2: not a dataset; the bounded surface refuses, as today (L17) |

### 3.2 Request shapes, every `Search` site (non-test; literal sweep of `SearchRequest{`, cross-checked with `codegraph callers Search`: 60 caller functions)

Column key:
- K = `KbIDs`. ✓ means the field is set from a variable; it does not prove the value is non-empty.
- M = match expressions: — none, T text, D dense, T+D+F hybrid.
- O = `OrderBy`.
- `IncludeUnavailable` is ignored by the ChunkStore under §3.4's rule (no default `available_int`, as on
  Elasticsearch; Infinity adds one, `infinity/chunk.go:1527-1529`).

| Site | Feature | Filter keys | K | M | O | Mark |
| --- | --- | --- | --- | --- | --- | --- |
| `forkrun/purge.go:256` | fork purge | `doc_id` | ✓ | — | — | fork only (bounded surface) |
| `task/pipeline_executor.go:567` | compiled-state paging | `doc_id[]` | ✓ | — | — | wire §3.4 row 1 |
| `knowledge_compiler_wiring.go:246, 312` | wiki dirty source, existing products | `doc_id[]`, `available_int` 1/0, `type_kwd[]` | ✓ | — | — | wire (gap 5) |
| `knowledge_compiler_wiring.go:869` | similar wiki pages | `type_kwd` | ✓ | D (`similarity` 0) | — | wire; reads `_score` (U6) |
| `knowledge_compiler_wiring.go:925, 950` | page by slug / by source chunks | `type_kwd`, `slug_kwd`; `source_chunk_ids` (array membership) | ✓ | — | — | wire (gap 5) |
| `wiki_contribution.go:92` | contribution state | `id[]`, `type_kwd`, `available_int` 0 | ✓ | — | — | wire |
| `knowledge_compile/reader.go:167, 228, 254, 304` | compiled product reads | `doc_id`; `id`; `slug_kwd` | ✓ | — | `id` asc (254, 304) | wire |
| `knowledge_compile/reader.go:525` | similar product | `available_int`, `compile_kwd` | ✓ | D (`min_score`) | — | **U7** |
| `knowledge_compile/writer.go:350, 664, 844, 902, 1100, 1429, 1611` | compile writers' reads | `type_kwd`, `available_int`, `kb_id`, `slug_kwd[]`, `scope_kwd`, `compile_kwd[]`, `knowledge_graph_kwd[]`, `source_doc_ids[]` | ✓ | — | `slug_kwd` asc; `slug_kwd, doc_id` asc | wire (gap 5) |
| `wiki_map_store.go:52, 183` | wiki MAP state, versions | `id[]`, `type_kwd`, `available_int` 0 | ✓ | — | — | wire |
| `file/file_commit.go:1170` | wiki page content | `type_kwd[]`, `page_type_kwd[]`, `slug_kwd[]`, `available_int` | ✓ | — | — | wire |
| `document/document_artifact.go:100` | image's document | `img_id` (+ `doc_id`) | ✓ | — | — | wire |
| `document/document_parse.go:933` | chunk images on re-parse | `doc_id` | ✓ | — | — | wire §3.4 row 1 |
| `document/wiki_refresh.go:74, 137` | availability toggle ids | `doc_id[]` | ✓ | — | — | wire |
| `document/knowledge_compile_status.go:67` | compile types of a document | `doc_id[]` | ✓ | — | — | wire |
| `nlp/retrieval.go:791` | ranked retrieval | `GetFilters` (:1069-1089): `kb_id[]`, `doc_id[]`, `available_int` (default 1, :746-748), and the caller's `Filter`. Producers: agent `must_not exists compile_kwd` with `available_int` (`retrieval_nlp.go:449, 482`); search apps `or [{must_not exists compile_kwd}, {scope_kwd}]` (`dataset/search.go:430-444`); chunk retrieval test `id[]`, `available_int` (`chunk.go:982-993`); `metadata.go:109` `id[]` | ✓ | T; D (`similarity`, `num_candidates`, :1059-1065); T+D+F (`0.001,1`); — with an empty question | four-key order only for an empty question with `Sort` (:805-809) | wire §3.4 rows 1-4 |
| `nlp/retrieval.go:1140` | parent chunk (`RetrievalByChildren`) | `id`, `doc_id` | ✓ | — | — | wire |
| `nlp/retrieval.go:1392`, `chunk/vector.go:78` | vector hydrate | `id[]`, select `q_N_vec` | ✓ | — | — | wire §3.4 row 1, pin C2j |
| `nlp/datasetnav.go:170` (`navSearch`; callers `ListClusters`, `ListChildren`, `findBestCluster`, `navScan`, `UpsertDoc`, …) | dataset navigation | `navFilter` (:151-157): `type_kwd[]`, plus the caller's `parent_kwd[]`, `doc_id`, `doc_ids_kwd` | ✓ | —; D (`similarity` 0, reads `_score`); T (`content_ltks^10`) | — | wire; dense: U6; text: **U1** |
| `nlp/datasetnav.go:1693` | cluster containing doc | `type_kwd` | ✓ | — | — | wire |
| `dataset/embedding.go:184, 229` | embedding check sample | `kb_id`, `available_int` | ✓ | — | — | wire |
| `dataset_structure_graph.go:75` | structure graph | the caller's filter (not traced) | ✓ | T (`content_ltks^10`) | yes | gap 3 (the allow-list refuses first) |
| `wikisearch/engine_service.go:54, 80` | wiki availability, wiki query | `type_kwd`, `available_int` | ✓ | — ; T (wiki set) | — | 54 wire; 80 gated (§3.4b, N3) |
| `chunk/chunk.go:946` | chunk list | `doc_id` (+ `available_int`) | ✓ | —, or T (default set) | four-key, without keywords only | wire; pins C2a, F2 |
| `chunk/chunk.go:1448` | next chunk order | `doc_id`, `exists doc_type_kwd`, `must_not exists compile_kwd` | ✓ | — | `chunk_order_int` desc | wire |
| `agentic_reference.go:160` | reference hydrate | `id[]` | ✓ | — | — | wire |
| `dataset_artifact_service.go:82` (`searchCompiledWithMatch`; callers `searchCompiled` ×10, `GetWikiGraph`) | wiki artifacts | `type_kwd[]`, `page_type_kwd[]`, `slug_kwd[]`, `topic_kwd`, `available_int`, `compile_kwd[]`, `doc_id[]` + `compiled_graph_kwd[]` (:186-1075); `HasWiki` and `HasSkill` read `total` | ✓ | —; T (title set) | `outlinks_int` desc + `title_kwd` asc (:173), `weight_int` desc, with no match | listing wire (dataset-wide sorted listing, downside 4); text **U2** |
| `graph/search.go:133-208`, `graph/retrieval.go:59, 96`, `graph/pipeline.go:197, 229, 259` | GraphRAG | `knowledge_graph_kwd` | ✓ | T; T+D+F (caller weights) | `weight_flt` desc | gated (gap 2) |
| `agentic_rag/bm25_service.go:132` | `bm25_search` | — | ✓ | T (default) | — | wire |
| `agentic_rag/tool_navigate_structure.go:201` | structure read | `doc_id[]`, `knowledge_graph_kwd` | ✓ | — | — | wire |
| `agentic_rag/tool_navigate_structure.go:766` | structure snippets | `id[]` | **✗** | — | — | **U3** |
| `agentic_rag/compiled_evidence.go:297, 511` | claims | `entity_type_kwd[]`, `scope_kwd[]`, `doc_id`; dense | ✓ | —; D | — | wire; reads `_score` (U6) |
| `agentic_rag/compiled_knowledge.go:73, 132` | compiled / claims probes | `exists compile_kwd`; `entity_type_kwd[]` | ✓ | — | — | wire |
| `agentic_rag/compiled_serve.go:164` | compiled products | `buildCompiledFilter` (source chunk ids, kinds, types) | ✓ | — | — | wire |
| `agentic_rag/grep_service.go:290` (`fetchScoped`) | grep fallback recall | `available_int` 1, `must_not exists compile_kwd`, `doc_id[]` or `id[]` (:216-225) | ✓ | — | `sortExprFromFields` | wire |
| `agentic_rag/kg_service.go:401, 427, 527` | agentic KG | `knowledge_graph_kwd`, `scope_kwd`, `doc_id`; `id[]` | ✓ | —; T (kg set); D | `mention_count_int` desc | gated (N2) |
| `handler/dataset.go:940` | knowledge-graph view | `kb_id[]`, `knowledge_graph_kwd[]` | ✓ | — | — | wire |
| `memory.go:1339, 1627, 1924, 1961`; `skill_search.go:377, 434, 515` | memory, skills | — | ✗ (not datasets) | T, D, F | `valid_at` desc | bounded surface refuses (L17) |

Regexp: `grep_service.go:85, 257, 354` `SearchByRegexp`. The router withholds `regexpSearchable` (§3.2), so the answer
is `ErrRegexpNotSupported` (gap 4), and the deep read is hit too (U4).

### 3.3 `UpdateChunks`, `DeleteChunks`, `InsertChunks`, `CreateChunkStore`, `DropChunkStore`, `GetChunk`, `ChunkStoreExists` (literal sweep of 110 call lines; `codegraph callers` counts: 14, 20, 10, 4, 6, 12, 13 functions)

`UpdateChunks` (condition → newValue):
- `chunk.go:1165`: `{id, doc_id}` → `{id, available_int}`. The newValue repeats `id`, and the merge must not rewrite the point id.
- `chunk.go:1343`: chunk edit (C1j).
- `chat_session.go:989`: `{id}` → pagerank feedback. A failure is logged and answered `false`; covered by §3.3 F6.
- `dataset/update.go:599, 601`: C1k.
- `document_dataset_update.go:961`: rename, C1i and §4 site 8.
- `wiki_refresh.go:51`: `{id[]}` → `available_int`, C1h.
- `knowledge_compile/writer.go:1146`: `{id}` → `source_doc_ids` (an array replace).
- `datasetnav.go:805, 1250, 1448, 1594, 1747`: `{type_kwd[], doc_id[], kb_id}`, `childCond`, `navClusterCondition` →
  `parent_kwd`, `doc_ids_kwd` and `doc_count_int`, and a cluster `q_N_vec` (:1445).
- `dataset_artifact_service.go:406`: wiki page edit.
- `memory.go:1032, 1187`: not datasets.

All of these are wire under §3.3's merge and §3.4's filters (gap 5 where not pinned). None is NOT COVERED.

`DeleteChunks` shapes:
- `{kb_id}`: `user_delete.go:479`.
- `{doc_id[]}`: `user_delete.go:503`, `crud.go:1009`, `writer.go:1068`.
- `{doc_id}`: `connector.go:1315`, `document_crud.go:499, 504`, `purge.go:124` (fork).
- `{id[], kb_id}`: `pipeline_executor.go:626`, `kc_wiring.go:373`, `wiki_contribution.go:140`, `writer.go:643, 896,
  1159`, `wiki_refresh.go:186`, `datasetnav.go:1059, 1275, 1641`.
- `{kb_id, type_kwd, available_int 0, source_doc_ids[]}`: `kc_wiring.go:395`.
- `{kb_id, scope_kwd, compile_kwd, knowledge_graph_kwd}`: `writer.go:920, 1519, 1552`.
- `{id[], kb_id, available_int, scope_kwd, type_kwd}`: `writer.go:167`.
- `{kb_id, or: [{type_kwd[]}, {type_kwd[], available_int}]}`: `writer.go:1508`.
- `{kb_id, type_kwd[]}` and `{kb_id, compile_kwd[]}`: `writer.go:1534, 1562, 1585`.
- `{doc_id, kb_id, available_int 0}`: `wiki_refresh.go:205`.
- `{knowledge_graph_kwd[], kb_id}`: `handler/dataset.go:1028`.
- Chunk API: `chunk.go:1413` with `{id[], doc_id}` or `{doc_id}` (:1394-1408), C1f.
- `dataset_artifact_service.go:968, 1093` with `{id[], kb_id}`.
- `pipeline_executor.go:177`, the function value called at :453 with `{id[], kb_id}`.
- `dataset_artifact_service.go:406` updates with `{id, kb_id}` → `content_with_weight`, `title_kwd`,
  `outlinks_kwd`.

All of these are terms, `or` and `available_int` (§3.4 filters): wire. Empty `id[]` lists stay a C1 pin item (C1g).

`InsertChunks` and `CreateChunkStore`: see 3.5. `DropChunkStore`: `tenant.go:255`, `user_delete.go:574` (per
dataset), `user_delete.go:580` (`""`: refused by the bounded surface as today), plus memory and skill (not
datasets); the new dataset-delete drop is §3.2 F5. `GetChunk`: `chunk.go:667, 1208`, `chat_session.go:956`,
`embedding.go:97, 252`, `wikisearch:161`, `file_commit.go:1142, 1193`, `dataset_artifact_service.go:358`,
`kc_wiring.go:983`, `writer.go:382`, and `fork_embedding_check.go:314` (fork); all §3.3 `GetChunk`.
`ChunkStoreExists`: `handler/dataset.go:925`, `document_parse.go:477`, `document_dataset_update.go:953`,
`wiki_map_store.go:119`, `user_delete.go:472, 496`, `purge.go:88` (fork), plus memory and skill. Collection
existence is §3.2. `RunSQL`: `chat_pipeline.go:3555, 3572, 3606, 4581`, gated (`text_to_sql`).

### 3.4 Readers of `SearchResult.Total` (sweep of `.Total` in every file of 3.2)

| Reader | Request | Rule (§3.4) | Status |
| --- | --- | --- | --- |
| paging loops `pipeline_executor.go:590`, `kc_wiring.go:271`, `document_parse.go:963`, `knowledge_compile_status.go:103`, `wiki_refresh.go:103, 164` | no match | exact count | covered |
| `dataset/embedding.go:197, 201` (sample size) | no match | exact count | covered |
| `grep_service.go:305` (truncation warning) | no match, ordered | exact count | covered |
| `chunk/chunk.go:1128` (chunk list total) | no match, or text-only | exact count / exact lexical count (F2) | covered |
| `datasetnav.go:191` → `ListClusters` total | no match, text (U1), dense | exact; text refused (U1) | covered except U1 |
| `dataset_artifact_service.go:98` (`searchCompiledWithMatch` total) | no match; text (U2) | exact; text refused (U2) | covered except U2 |
| `dataset_structure_graph.go:98` | gap 3 | — | refused first |
| `nlp/retrieval.go:232, 511, 892, 921` (zero checks, relaxed retry, rerank gate) | dense, hybrid | candidate count | covered: only `== 0` / `> 0` is read |
| `nlp/retrieval.go:1012` → `chunk.go:492, 533` RetrievalTest `total`; `deep_researcher.go:371`; `mcp_retrieval.go:243` `total_chunks` / `total_pages` | hybrid | candidate count | **U8**: the user's total and page count differ from Elasticsearch's `hits.total` |
| `memory.go:1353, 1641, 1943-1977` | memory | — | not a dataset |

### 3.5 First-write shapes (`InsertChunks`, `CreateChunkStore`): vector, and who creates the store

| Writer | Vector | Who creates the store | Status |
| --- | --- | --- | --- |
| `pipeline_executor.go:134, 143` (parse) | `q_N_vec` from the embedding stage | first insert (§3.3) | covered |
| `chunk.go:1635` (`AddChunk`) | embedded | first insert | covered |
| `datasetnav.go:879, 933, 958` | always (`len(vec)`) | first insert | covered |
| `datasetnav.go:1331` | only when `vec` is non-empty | first insert, or F7 refusal | covered by F7 when vectorless; the order is after parse |
| `wiki_map_store.go:94, 255` | none | wiki MAP pre-create (Infinity today, qdrant per §3.3 F7b) | covered |
| `wiki_contribution.go:135` | none | — | **U5** |
| `knowledge_compile/writer.go:300, 635, 1863`; `knowledge_compiler_wiring.go:333` | conditional (`dim > 0`, `len(b.Vector) > 0`); `kg_build_meta` never | — | **U5** |
| `tenant.go:231` (`CreateChunkStore` API) | size from the request | the API | covered (§3.2 R13 admission) |
| `wiki_map_store.go:148` | resolver size | pre-create | covered (F7b) |
| `memory_message_service.go:393, 401`; `skill_indexer.go:935` | — | — | not datasets |

### 3.6 Feature-entry error paths (what the caller does with an engine refusal, for every shape the ChunkStore refuses)

| Refused shape | Entry | Error handling | User sees it | Status |
| --- | --- | --- | --- | --- |
| `RunSQL` | SQL chat | falls through | gated before the model call | §3.4b |
| fusion with caller weights, graph field sets | chat KG, deep research, Dify `use_kg` | swallowed | gated | §3.4b |
| kg field set, mention order | `graph_explore` | swallowed (`kgSearchRaw`) | gated at the tool | §3.4b (N2) |
| wiki field set | `QueryPages`, `wiki_query` | swallowed | gated | §3.4b (N3) |
| structure-graph shapes | dataset-structure graph API | `errDatasetStructureUnsupported` (`dataset_structure_graph.go:679-681`; writer `writer.go:182-195`) | returned to the handler | gap 3, confirmed by reading |
| regexp | `grep_chunks` | `ErrRegexpNotSupported` (`grep_service.go:370`) | returned as the tool error to the agent | gap 4; the error reaches the agent model. A user-visible message is not established |
| regexp capability on a plain listing | `list_chunks` deep read | `ErrRegexpNotSupported` (`grep_service.go:77-79`) | as above | **U4** |
| nav field set | dataset navigation search | returned | yes (API error) | **U1** |
| wiki-graph field set | `GetWikiGraph` keywords | returned | yes (API error) | **U2** |
| empty `KbIDs` | `navigate_structure` snippets | `err → nil` | no (silently empty) | **U3** |
| unknown `ExtraOptions` (`min_score`) | compile `SearchSimilar` | returned to compile | compile task error | **U7** (depends on the decision) |
| `KNNScores` failure | ranked retrieval | design: returned (F8) | yes | §3.4 F8 |

Swallowing callers whose shapes the ChunkStore serves (no refusal reaches them, so there is no gate): `claimSearchRows`
(`compiled_evidence.go:525`), `datasetsHaveCompiledKnowledge` and `datasetsHaveClaims`, `fetchCompiledProducts`,
`fetchChunksByIDs`, the pagerank feedback (`chat_session.go:989`), and `navigate_structure`'s other reads. They would
hide a transport error, as they do today on Elasticsearch. That is pre-existing and not a unit-7 refusal.

### 3.7 Filter-key inventory, range filters, dense and fusion constructors

- **Range filters.** A sweep for `"range"`, `gte`, `lte`, `gt`, `lt` and `_dt"` outside `internal/engine` finds no
  dataset caller. The only hits are the fork's query shapes (`forkquery/shapes.go:567-571`, fork-only) and unrelated
  tool parameters. So the `*_dt` range refusal of §3.5 1b has no caller, and no date index is needed.
- **Filter keys on dataset indices**, from 3.2 and 3.3:
  - document and scope keys: `kb_id`, `doc_id`, `id` (point ids), `available_int`;
  - classification keys: `type_kwd`, `page_type_kwd`, `slug_kwd`, `compile_kwd`, `scope_kwd`,
    `knowledge_graph_kwd`, `compiled_graph_kwd`, `entity_type_kwd`, `entities_kwd` (GraphRAG, gated),
    `parent_kwd`, `doc_ids_kwd`, `img_id`;
  - array membership: `source_chunk_ids`, `source_doc_ids`;
  - existence: `compile_kwd`, `doc_type_kwd`, `pagerank_fea`;
  - operators: `must_not`, `or` (including an `or` that contains a `must_not`).
  That fixes C1's payload-index candidates. Today the design indexes `doc_id`, `lex_terms` and `available_int`. Each
  further key is a scan without an index (by docs); whether to index it is C1's call per §3.1 ("further indexes
  follow C0's shape table").
- **Dense constructors** (`MatchDenseExpr{`, outside the engines) and their `ExtraOptions`:
  - `similarity` + `num_candidates`: `nlp/retrieval.go:1059`.
  - `similarity` 0.0: `kc_wiring.go:878`, `datasetnav.go:565, 1089`.
  - `min_score` (U7): `knowledge_compile/reader.go:539`.
  - none: `compiled_evidence.go:520`.
  - `similarity` = `kgSeedSim`: `kg_service.go:374` (gated).
  - GraphRAG (gated): `graph/search.go:112`, `graph/retrieval.go:216`.
  - Not datasets: `skill_search.go:422, 493`, `memory.go:1572`.
- **Fusion constructors** (`FusionExpr{`):
  - `weighted_sum` with `0.001,1`: `nlp/retrieval.go:692`.
  - Infinity only: `nlp/retrieval.go:673`.
  - Caller weights, refused (gap 2, gated): `graph/retrieval.go:228`.
  - Not datasets: `skill_search.go:508`, `memory.go:1329`.

## 4. (c) `KNNScores` convention and the rank-feature question

- **Convention.**
  - Elasticsearch: `KNNScores` (`elasticsearch/chunk.go:2941-3026`) sends a kNN query with `similarity 0.0`, a
    `terms id` filter and `k = len(ids)`, and returns the hits' raw `_score`. `RerankWithKNN` uses it unchanged as
    `vsim` (`reranker.go:938-941`). The mapping is `q_*_vec` `dense_vector` with `similarity: cosine`
    (`conf/mapping.json:161-167`).
  - Recalled, and not checked against documentation in this session: a cosine kNN hit's `_score` is
    `(1 + cosine) / 2`, and the `similarity` parameter is compared with the raw cosine, not with the score. The repo's
    comments assume a plain cosine (`chunk.go:2939`, `retrieval.go:558-566`).
  - Other engines: OceanBase computes raw cosine (`oceanbase/helpers.go:127-140`). Infinity echoes the first search's
    `_score` (`infinity/chunk.go:2735`). So engines already differ.
  - Qdrant returns raw cosine (G3, measured).
  - If the recalled Elasticsearch behaviour holds, parity needs `ChunkStore` to report `(1+cos)/2` for `KNNScores`
    and for every dense-leg hit's `_score`, with `score_threshold` = raw `similarity`. If the comments hold instead,
    raw cosine is right.
  - The design must choose and verify it before pins C2c and C2k (U6). The verification is a documentation check or
    one Elasticsearch probe outside the lab.
- **Rank features.**
  - Under the recall weights `"0.001,1"`, Elasticsearch parses vector weight 1 (`chunk.go:1279-1283`) and sets the
    scored bool's boost to `1 - 1 = 0` (`chunk.go:1317-1318`).
  - The `rank_feature` clauses are appended to that same bool's `should` (`chunk.go:1382-1395`); the kNN filter is a
    snapshot taken before them (`cloneFilterSnapshot`, :2181).
  - So they add `0 × feature` to the query-side score and nothing to the kNN side. By reading, plus the recalled
    boost semantics, they do not change which candidates come back or their order.
  - §3.4's "accepted; returned in each hit; not applied to the candidate order" matches. Go applies rank features
    afterwards (`applyRankFeatureScoresForIDs`).
  - A side note on the same reading: query-only matches come back with score 0 at the tail (recalled, not checked).
    That supports §3.4's union row; the tail's order on Elasticsearch is then arbitrary, not the sparse order.

## 5. Impact checked

Tools and counts:
- `codegraph callers <m> --file internal/engine/engine.go -l 500 -j` for `Search`, `UpdateChunks`, `DeleteChunks`,
  `InsertChunks`, `CreateChunkStore`, `GetChunk`, `DropChunkStore`, `ChunkStoreExists`, `RunSQL` and `KNNScores`.
  Non-test caller functions outside `internal/engine`: 60, 14, 20, 10, 4, 12, 6, 13, 2, 1.
- `codegraph callers` for `navSearch`, `searchNavForest`, `structureNodeLoader`, `searchCompiledWithMatch`,
  `SetQueryFields` (test only), `NewQueryBuilder`, and the `graph/search.go` entry functions (test callers only).
- Literal sweeps, because codegraph misses closures and interface values (review r2): `SearchRequest{` (82 lines, 73
  after dropping non-engine types), `MatchTextExpr{` (18), and the write-method call lines (110). Both sweeps were run
  through `rtk proxy` so the output was not truncated.

What could not run:
- Serena `find_referencing_symbols` was not run.
  - This subagent had no callable Serena MCP tool schema.
  - The `serena` CLI (`~/.local/bin/serena`) has no command that invokes a tool: `serena tools` offers only `list`
    and `description`.
  - The literal sweeps stand in for it. Every `.Search(` on a `SearchRequest{` literal and every write-method call
    line is listed above.
- A call through a variable holding the method value (`f := de.Search`) would be missed by the literal sweep. One
  function value was seen and traced: `deleteChunksFunc` (`pipeline_executor.go:177`, called at :453).
- Open risk: a run of Serena `find_referencing_symbols` on the `DocEngine` methods should precede C1.

## 6. Register candidates from C0 (not fixed here)

- Upstream: `knowledge_compile/reader.go:544-568` sends `min_score` and its comment says the engine enforces it. No
  engine reads the key, so KNN eligibility for compile `SearchSimilar` is enforced nowhere.
- Upstream: `GrepAdapter.ListByDocIDs` needs a regexp capability for a match-all listing (`grep_service.go:77-79`).
  An engine without `SearchByRegexp` loses `list_chunks` deep read entirely.
- Upstream, Go only: the Go tree has no writer of `parser_config.field_map` (`dao/kb.go:492` is the only reader).
  SQL chat is reachable only from a field map written outside Go (design §3.4b, N5).
