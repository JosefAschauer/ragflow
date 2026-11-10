# WP3 design v1: fork-retrieval adapter for the upstream retrieval entries

v2.1: sol r2 folded (reviews closed) (`review_wp3_design_r2.md`, three findings).
v2: sol r1 folded (`review_wp3_design_r1.md`: R-1..R-8, C-2..C-7). The coordinator decided two points: the search_id
resolution is hoisted (R-1, R-2), and `bm25_search` is refused by name (C-2).

Date 2026-11-10. Branch `spike/go-qdrant-rc1`. Input: `wp3_enumeration.md` v2 (0ec54907a), with E1-E13, MCP and Q1-Q17.
Design only: no code, and no container, DB or network was touched. The review tier is complex (wire contract and guard
change). Route: codex astra, run once and narrowly on the U1 diff. Sol reviews this design.

## 1. Hard facts the design rests on (re-verified)

| # | Fact | Evidence |
|---|---|---|
| F1 | `Shell.Serve(ctx, Request{Method, ContentType, Body, UserID, Deadline}) Response{Status, Body}`. It decodes the body (`decodeBody`), runs the whole route pipeline in `serve` and renders the chunks with API names (`keyMapping`) last | `forkquery/route/route.go:95-113,285-294,296-577,690-710` |
| F2 | The engine-name chunks exist inside `retrieve` before the rename: `chunks []*pyvalue.Dict` after `parseRanks`, `Pop("vector")`, `checkScope` and `Recheck` | `route.go:666-701` |
| F3 | Validation answers are `Response` values (`errorData`, `getResult`), not errors. Lab refusals and failures are `*labError`, fork exceptions are `*pyExc`/`tryExc`, and all of them are rendered by `errorAnswer` | `route.go:79-90,316-577`; `answers.go:18-60,150-258` |
| F4 | The Shell is built only inside `startForkRetrieval` and is not returned. `forkGateway` already carries the query pool to services (`SetForkEmbeddingCheck`), and `startForkAnswer` gets the registry from it | `server/api/fork_retrieval.go:48-54,163-177`; `server/api/server.go:211-224,244-252` |
| F5 | The agent adapter is built before `startForkRetrieval` (`server.go:153` vs `:211`), so its injection needs a setter | `server.go:148-175,211` |
| F6 | Every entry guard runs after its access checks and **before** model construction and before every Go pre-step (metadata filter, cross-language, keyword, `LabelQuestion`) | agent `retrieval_nlp.go:242-247` (models at `:250+`); `chunk.go:208-213` (pre-steps `:302-374`, models `:383-416`); `dataset/search.go:140-145` (models `:300`); dify `dify_retrieval_handler.go:233-240` (model `:263`, meta `:272`) |
| F7 | `nlp.RetrievalRequest` has no user id and carries resolved model objects (`*models.RerankModel`, `*models.EmbeddingModel`), not references | `service/nlp/retrieval.go:64-91` |
| F8 | The seam refuses mixed sets: `ParserConfigs` answers `RefuseProfile` when any row has no profile. Upstream refuses when any dataset has one | `route/datasets.go:14-33`; `dao/fork_profile.go:408-456` |
| F9 | The worker already runs `retrieval_by_children` and pops `vector` | `vision_sidecar/canonical_query.py:680-703` |
| F10 | The worker passes `rank_feature=None`, so tag datasets are refused before it | `canonical_query.py:693-694`; `route.go:532-537` |
| F11 | The worker frame bounds `size` to 1..100 | `canonical_query.py:275-276` |
| F12 | The fork applies `similarity_threshold` to the text candidates only (`post_threshold`). Vision candidates are fused in afterwards by `_apply_vision_branch` | `vendor/rag/nlp/search.py:2822-2826,2853-2875` |
| F13 | Fork citation text: `chunks_format` shows `cited_content_with_weight or content`, while the prompt reads the page text | `vendor/rag/prompts/generator.py:400-402`; `vendor/rag/utils/vision_rag.py:46-50` |
| F14 | Production Ask has **no embedder**, so `InsertCitations` never runs on any engine | `server.go:316` `NewAskService(chunkService, nil, 0, 0)`; `ask_service.go:282-285` |
| F15 | The fork's own Dify route calls `retriever.retrieval` directly (`page_size=top` up to 1024, threshold default 0.0, KG retrieval). The seam implements only `chunk_api.retrieval_test`. The fork's agent tool and Ask also call `retrieval` directly | `vendor/api/apps/restful_apis/dify_retrieval_api.py:104-105,243-287`; `chunk_api.py:456-640` |
| F16 | Beta-token routes set a user identity through `ResolveBetaAPIToken` → `setAuthIdentity` | `handler/auth.go:137-148`; `router.go:207-224` |
| F17 | The seam checks access as `AccessibleE(kb, UserID)` (the fork rule, L29). The entries check `CheckResource(OperationUse)`, and the agent also checks `CheckCanvasDependencies` | `route/store.go:86-88`; `dao/kb.go:380-400`; `retrieval_nlp.go:226-241` |
| F18 | `formatDatasetSearchChunks` repeats the seam's 7-key map. `golden_test.go:637` builds its inverse | `dataset/search.go:357-380`; `route/golden_test.go:637-643` |
| F19 | On the Qdrant engine every API-created dataset is fork-profile. `Search` admits only the single-key `doc_id` filter | `dataset/fork_routes.go:37-39`; `engine/qdrant/docengine.go:355-367` |
| F20 | A Go `RetrievalByChildren` with engine names would issue the refused two-key `{id, doc_id}` search | `nlp/retrieval.go:1113-1148` |

## 2. Impact checked

The CodeGraph CLI was run on every symbol the design changes. Serena was used where CodeGraph misses method values.

| Symbol (to change) | Result |
|---|---|
| `Shell::Serve` | 35 symbols, all in `route` and its tests. The only non-test caller is `Handler.ServeHTTP` (`route/handler.go:64`) |
| `startForkRetrieval` | `startServer`, `Run` (`server.go:98,66`) |
| `NLPRetrievalAdapter::Search` | runtime `Search` ×3 (`runtime/retrieval.go:120-131`), `runLocateSearch`, `searchOriginalChunksForQuestion` (chat-only reach, behind `ErrForkChat`), tests |
| `ChunkService::RetrievalTest` | `AskService.run` / `RetrievalTest` iface (`ask_service.go:86,153`), `runMindMap`, `SearchBotHandler.RetrievalTest` |
| `DatasetService::SearchDatasets` | `SearchDataset`, handler `SearchDatasets`/`SearchDataset` (`handler/dataset.go:66,70,1216`), `mcpRetrieval` (`mcp_retrieval.go:44,51`) |
| `DifyRetrievalHandler::Retrieval` | routes `POST`/`GET /retrieval` (`router.go:743-744`), 17 dify tests |
| `AskService::run` | `Stream`, `StreamWithOptions` → `handler/search.go:338` `Completion`, `searchbot.go:231` `Ask` |
| `translateChunk` | `NLPRetrievalAdapter.Search` plus 12 tests |
| `NewSourcedChunks` | `AskService.run` **and `ChatPipelineService.decorateAnswer` (`chat_pipeline.go:3093`)**: a change must be additive (Serena confirms these are the only non-test referents) |
| `ChunksFormat` | `AskService.run` and its tests |
| `referenceChunksFromRetrieval` | `RetrievalTool.InvokableRun` and its tests |
| `formatDatasetSearchChunks` | `SearchDatasets` (→ MCP, handlers) |
| `DatasetNavigationByTree::InvokableRun` | its tests and the fork pin |
| `AnyForkProfile` | `NewForkGuard` (→ 9 constructor sites: 6 `ErrForkRetrieval`, 2 `ErrForkChat`, 1 `ErrForkDocumentPatch`). **Not changed**: the design adds a separate classifier, so `ErrForkChat` and `ErrForkDocumentPatch` keep their predicate |
| Serena `keyMapping` (route) | `retrieve` (`route.go:696`), `inverseKeys` (`golden_test.go:639`) |
| `SetForkGuard(` callers | 7 sites: nlp, chat_pipeline, the agent adapter and tests. The chat-pipeline guard is untouched |
| `RetrievalByChildren` callers | `chunk.go:460`, `search.go:342`, `dify:322`, enhancer `:116`. All four are skipped on the fork branch |

### New guard: reach list

The new classifier (U2) replaces `forkGuard` at exactly five entry sites, and each of those sites can fail the call
(`ErrForkMixedRetrieval`, or `ErrForkRetrieval` when the query workers are off):

1. `NLPRetrievalAdapter.Search` (`retrieval_nlp.go:245`). Callers: E1 `RetrievalTool`, E2 `AgenticSearchTool`, E3's
   content recall, the runtime adapter, canvas `Retrieval`, agentbots, and the agentic_rag locate/compiled-evidence
   tools (chat-only, behind `ErrForkChat`).
2. `DatasetNavigationByTree.InvokableRun` (`dataset_navigation.go:176`), E3. This site depends on Q16.
3. `ChunkService.RetrievalTest` (`chunk.go:211`). Callers: E4 searchbot retrieval, E5 searchbot Ask, E6 search
   completions, E7 chat mindmap, E8 searchbot mindmap.
4. `DatasetService.SearchDatasets` (`search.go:143`). Callers: E9 `/datasets/search` and `/datasets/:id/search`, E10
   MCP, E11 `/retrieval` with the fork route off.
5. `DifyRetrievalHandler.Retrieval` (`dify:237`), E12.

The nlp backstop (E13, `nlp/retrieval.go:51,736`) keeps `NewForkGuard(ErrForkRetrieval)`. After WP3 it is an
invariant that no fork dataset reaches Go ranked retrieval. It is reached from every nlp `Retrieval` caller, and the
listed entries never call it for a fork set.

### Pre-steps each entry runs before its guard today

| Entry | Before the guard | Classification |
|---|---|---|
| Agent (E1-E3) | dataset resolution (ids or names), single-tenant check, identity reconciliation, `CheckCanvasDependencies`, `CheckResource` | harmless; kept |
| RetrievalTest (E4-E8) | empty-question check, `CheckResource`, kb load | kept |
| SearchDatasets (E9-E11) | `metadata_condition` → manual filter (pure conversion), `CheckResource`, kb load | kept. The conversion result is forwarded and refused by the seam |
| Dify (E12) | `CheckResource`, kb load | kept. **R-6:** the `top_k` 1..1024 range check and the option parsing (`dify:241-256`) move above the branch, so `top_k` ≤ 0 still answers 400 |

**search_id hoist (R-1, R-2; coordinator decision).** In RetrievalTest and SearchDatasets, classification stays at the
guard position, after the access checks. A mixed set, or a fork set with the workers off, is therefore refused before
any further read. On `ForkAll` the entry then:
1. skips the Go embedding-agreement check (`chunk.go:215-224`, `search.go:147`), because the seam runs its own
   `embeddingAgreement`;
2. runs the existing search_id block, which is only a DB read and builds no model (`chunk.go:240-272`,
   `search.go:154-216`);
3. branches to the adapter with the resolved values:
   - both entries: rerank id, rerank candidates and `meta_data_filter`;
   - RetrievalTest: before the branch it also calls `resolveSearchbotRetrievalParams(req, searchConfig)` (`chunk.go:425`,
     `:493-517`; the request wins over the saved config) and maps `similarity_threshold`, `vector_similarity_weight`
     and `top_k` from it;
   - SearchDatasets: the search_id block already resolves `use_kg`, `keyword`, `similarity_threshold`,
     `vector_similarity_weight`, `top_k` (clamped 1..2048) and `cross_languages` (`search.go:179-205`).

The resolved filter and flags fall under U3's pass-through rule, so a search app with a metadata filter, keyword or
use_kg gets the seam's named refusal. A configured `tenant_rerank_id` gets the adapter refusal. The adapter **never**
forwards `search_id` itself.

Everything after the branch point is skipped on the fork branch (F6):
- the auto/semi_auto chat-model construction (`chunk.go:275+`) and all other model construction;
- the metadata filter, cross-language rewrite, keyword extraction and `LabelQuestion`;
- nlp `Retrieval`, `RetrievalByChildren` and `hydrateChunkVectors`;
- dify's KG retrieval and metadata enrichment.

## 3. Claim: per entry after WP3

The rows below follow the operator's answers (2026-11-10), which match the recommendations. "Fork set" means every dataset carries the
profile and `fork_sidecar.query` is enabled.

| Entry | Fork set after WP3 | Stays refused, and why |
|---|---|---|
| E1 canvas `Retrieval`, agent `retrieval`/`search_my_dataset` | **Served**: retrieval core of the fork, references carry `CitedContent` | `use_kg` (already `ErrGraphRAGNotSupported`); `cross_languages`, `meta_data_filter` → seam refusals `cross_languages`, `meta_data_filter_*` (Gate Q3/Q1); several tenants (entry rule, Q15) |
| E2 `hybrid_search`, `vector_search` | **Served**; the mode maps to `vector_similarity_weight` (Q13) | as E1 |
| E2 `bm25_search` (no-embedding mode, k > 0.99) | **Refused** `lexical_only` (adapter refusal, C-2) | the fork runs it with no embedding model (`harness/tools/search.py:260-268`, `Dealer.search` lexical branch on `emb_mdl is None`). The worker always builds `embd_mdl` (`canonical_query.py:673`). Gap G9 |
| E3 `dataset_navigation_by_tree` | **Refused** `ErrForkNavigation` when **any** resolved id has a profile (Q16 recommended; C-3) | nav rows are written by the WP1 builder |
| E4 searchbot retrieval | **Served**: chunks with engine names, `labels` empty; search_id resolved Go-side before the branch (§2 hoist) | resolved `meta_data_filter`/`tenant_rerank_id`/`keyword`/`use_kg`, and request `cross_languages` → named refusals |
| E5 searchbot Ask, E6 search completions | **Served**: prompt from the fork chunks, references with `CitedContent`, the fork's message on error | as E4. No `[ID:n]` markers, the same as today on every engine (F14) |
| E7, E8 mindmaps | **Served** (`content_with_weight` present) | as E4 |
| E9 `/datasets/search`, `/datasets/:id/search` (web retrieval test) | **Served**: API names, Python floats; search_id resolved Go-side before the branch (R-2) | `knowledge_compilation_scope` non-empty → refused `knowledge_compilation_scope` (Q13); `metadata_condition` → seam `metadata_condition` |
| E10 MCP `retrieval` | **Served** when every dataset in scope is a fork dataset | mixed scope → `ErrForkMixedRetrieval` (Q14) |
| E11 `/retrieval`, fork route off | **Refused** `ErrForkRetrieval`: the route is off only when the query workers are off, and then the adapter has no Shell | config |
| E12 Dify | **Served** for 1 ≤ `top_k` ≤ 100 (`top_k` ≤ 0 → 400 before the branch, R-6) | `top_k` > 100 or absent (default 1024) → refused `page_size` (F11, Q12); `use_kg` → seam `use_kg`; `metadata_condition` → seam refusal |
| E13 nlp backstop | unchanged refusal | invariant |
| Mixed set, any entry | **Refused** `ErrForkMixedRetrieval` | Q14 |
| Workers off, any entry | **Refused** `ErrForkRetrieval` (text corrected, U2) | config |

## 4. Answers Q1-Q17

**Q1 Layer: DECIDED.** Each of the four entry owners branches at its guard site to one adapter (U3). The adapter
returns the nlp result shape: `Chunks []map[string]any` with engine names, plus `DocAggs` and `Total`. This is the
shape that every family already consumes: agent through `translateChunk`, RetrievalTest returns it,
`formatDatasetSearchChunks` renames it, dify reads it. `runtime.RetrievalChunk` is produced by the agent's existing
`translateChunk`. Dispatch inside nlp `Retrieval` was rejected for three reasons: its request lacks the user id and
model references (F7), and every entry has already run its paid pre-steps and built its models by then (F6).

**Q2 Key names: DECIDED.** Engine names, taken natively from `retrieve` before the rename (F2), with no inverse
mapping. E9 renames them through one exported `route.APIKeys` table, which replaces the duplicate in
`formatDatasetSearchChunks` and `inverseKeys` (F18). This fixes R-4 (Ask document names) and the empty mindmap.

**Q3 Reach: DECIDED.** U1 adds the typed entry `Shell.Retrieve(ctx, userID string, deadline time.Time, payload
*pyvalue.Dict) (Answer, error)` below `decodeBody`. `Serve` becomes `decodeBody` → the same core → render. Serializing
a JSON body and parsing the envelope back was rejected as a shim. `forkGateway` gains `shell *route.Shell` (F4), and
`server.go` injects `forkretrieval.New(shell)` into the four owners through setters, in the pattern of
`SetForkEmbeddingCheck` (F5). Workers off means `forkGateway == nil`, so the adapter is nil and the entries answer
`ErrForkRetrieval`. The deadline is the earlier of the context deadline and `shell.Deadline(now)`.

**Q4 Identity: DECIDED (operator 2026-11-10: refuse, option a).** The adapter passes the identity under which the entry authorized:
`permission.UserIDFromContext`, and for agents the reconciled `sys.user_id` (`retrieval_nlp.go:204-219`). Beta-token
routes carry a resolved user (F16). The seam's `AccessibleE` then runs as a second check. The predicates agree except
for `tenant.status` (L29). The open case is a shared canvas run by a user who passes `CheckCanvasDependencies` but not
`AccessibleE`.
Options:
- (a) Intersection: the run is refused with the seam's "You don't own the dataset".
- (b) Pass the canvas owner as `UserID` (privilege transfer).

**Recommend (a).** It is the fork's rule, and production has 3 canvases with retrieval, all owner-run per the census.

**Q5 Go pre-steps: DECIDED.** None run on a fork set. Their inputs are forwarded and the seam refuses each one by its
existing name: `meta_data_filter` (manual/auto/semi_auto), `metadata_condition`, `cross_languages`, `keyword`,
`use_kg`, `tag_kb_ids` (`answers.go:207-232`). No Go `LabelQuestion` runs (F10). WP4 lifts these refusals in one place.

**Q6 Egress: DECIDED.** The worker reaches embedding and rerank only within `fork_sidecar.query.endpoints` (http).
Cloud https models stay refused as `model_endpoint` until WP4/R14. The Go LLM steps (Ask, mindmap) keep the Go model
factory unchanged. Acceptance uses a scripted LLM (section 7).

**Q7 Thresholds on vision scores: DECIDED.** The adapter adds no threshold and no score filter. The fork's threshold
never touches vision candidates (F12). Remaining limitation: Dify thresholds `score` client-side, and Go cannot
control that. Carried as gap G4.

**Q8 Vision and citation fields: DECIDED.** Two additive fields:
- `SourcedChunk.CitedContent` and `RetrievalChunk.CitedContent`, read from `cited_content_with_weight`.
- `ChunksFormat` and `referenceChunksFromRetrieval` emit `CitedContent` (or `Content` when it is empty) as the
  reference `content`. The prompt keeps `Content` (F13).

The change is additive, so `decorateAnswer` (chat) is untouched. R-V1..R-V3 (vision lane, display, grounding,
artifact fields) pass through the E4 and E9 JSON unchanged and get no struct slot. Carried to WP10 as gap G1.

**Q9 Parent promotion: DECIDED.** It is skipped on the fork branch, because the worker already promoted (F9) and a Go
re-run would hit the refused Qdrant shape (F20). `hydrateChunkVectors` is skipped too: it is a no-op anyway.

**Q10 Ask citations: DECIDED, moot.** Production Ask inserts no markers on any engine (F14). WP3 changes nothing here.
Upstream defect → register (gap G5).

**Q11 Sentinel and ownership: DECIDED.** The three sources are closed at their source:
- No Go metadata filter runs on a fork set, so `NoMatchDocIDSentinel` cannot arise (Q5).
- No dataset-id append (`search.go:326-329`) runs on the fork branch.
- Only the caller's explicit document ids are sent, and an unowned explicit id gets the fork's own message.

**Q12 Window: DECIDED.** `page_size` ≤ 100 is a worker frame bound (F11), not only a route rule. Dify `top_k` > 100,
and dify's 1024 default, get the route's page-size refusal mapped into dify's 400. Serving the fork Dify's 1024 needs
a worker frame change. Carried as gap G3.

**Q13 Modes without a seam key: DECIDED.**

| Mode | Adapter behaviour |
|---|---|
| Agent `KeywordsSimilarityWeight` k | `vector_similarity_weight = 1-k` for k ≤ 0.99, which covers VectorOnly (k < 0.01) |
| Agent `KeywordsSimilarityWeight` nil (R-8) | not sent, so the seam default 0.3 applies |
| Agent `KeywordsSimilarityWeight` k > 0.99 (no-embedding mode, `bm25_search`) | **refused `lexical_only`** (C-2, coordinator). Weight 0 would still embed and run the dense path, which is not the fork's lexical-only mode. Gap G9 |
| SearchDatasets `knn_num_candidates` (C-4) | forwarded as `knn_num_candidates` (U3 field `KNNNumCandidates *int`) |
| `ExcludeCompiled`, `OnlyOriginalText` | `include_knowledge_compilation=false` |
| SearchDatasets `include_knowledge_compilation` | forwarded |
| `knowledge_compilation_scope` non-empty | refused `knowledge_compilation_scope` |
| `tenant_rerank_id` | refused `tenant_rerank_id` (no seam key); `rerank_id` is forwarded as its reference |
| `RankFeature` | not sent (F10) |
| Response `labels` | empty map |
| `use_kg` | forwarded, refused by the seam |
| `highlight` | forwarded |
| Agent highlight | `false` |

Adapter refusals are `*forkretrieval.Error{Refusal: true, Code: "<name>"}` with the message `lab refused <name>:
<reason>`, the same form as the seam's.

**Q14 Mixed sets: DECIDED (operator 2026-11-10: named refusal, option A).**
Options:
- (A) Named refusal `ErrForkMixedRetrieval` on every entry.
- (B) Split the call and merge the results. This needs a Go fusion of rank-derived and hybrid scores, which means new
  semantics in Go. Rejected.
- (C) Drop the non-fork datasets silently. This hides data.
- (A′) As A, but MCP's implicit all-datasets default expands to fork datasets only.

**Recommend (A).** On the lab engine every dataset is fork-profile (F19), so MCP's default is not mixed there. Mixed
sets arise only in deployments that also hold legacy datasets.

**Q15 Multi-tenant: DECIDED.** The agent keeps its single-tenant entry rule (`retrieval_nlp.go:199`), unchanged. The
other entries pass several tenants, and the seam orders them (F-Q-10).

**Q16 Dataset navigation: DECIDED (operator 2026-11-10: keep refused with `ErrForkNavigation` until WP1, option a).**
Options:
- (a) Keep E3 refused with its own `ErrForkNavigation` until WP1 writes the nav rows.
- (b) Lift its guard. Nav search on fork datasets errors and `continue`s (`dataset_navigation.go:223-226`) after a Go
  topic embedding, and the content recall is then served through E1.

**Recommend (a).** Under (b) the tool's primary routing is silently absent and every call spends an extra Go
embedding.

Under (a), the navigation tool does not use the three-way classifier (C-3). Its guard input mixes the raw entries
(names) with the resolved ids (`dataset_navigation.go:334-348`), so a name that is not an id would classify as Mixed.
The tool therefore keeps a plain "any profile → `ErrForkNavigation`" check over that set. This covers a genuinely mixed
navigation set too. The pin keeps the name cases (`retrieval_fork_test.go:159-163`).

**Q17 Error mapping: DECIDED.** Each entry keeps its envelope and carries the fork or lab message verbatim:

| Entry | Mapping |
|---|---|
| Agent | tool error (terminal event as today) |
| RetrievalTest, searchbot retrieval | the existing `RespondError(CodeDataError, msg)` (`searchbot.go:213`) |
| Ask, completions | SSE error frame with the message: `errors.As(*forkretrieval.Error)` **and `errors.Is(ErrForkMixedRetrieval)`** (R-3) join the `ErrForkRetrieval` branch (`ask_service.go:199`) |
| Mindmap | its existing error answer |
| SearchDatasets, MCP | the existing service-error mapping |
| Dify | refusal (`Refusal`, or fork code 102) → 400 `CodeDataError`; failure → 500 `CodeServerError` |

`rerank_fallback` goes to the log only, as the seam already logs it. It gets no slot (gap G6).

## 5. Units

Every unit uses CodeGraph impact first and the `bash build.sh --test ./<pkg>/...` tier (unit tier unless stated).

| Unit | Job | Input | Output | Failure state |
|---|---|---|---|---|
| **U1** route typed entry | Split `serve` at `decodeBody` into a typed core. `Response` gains `Code int` and `Message string`, set by `answer()`. `Shell.Retrieve` returns `Answer{Chunks []map[string]any (engine names, Go-native values via a new `pyvalue.Native`), DocAggs, Total, RerankFallback}` or `*route.Error{Refusal, Code, Message}` built from the same `errorAnswer`/`Response`. Export `APIKeys`. **R-7:** `Retrieve` shares `Serve`'s prelude: an empty `userID` is refused as a lab failure, never passed to `Accessible(id, "")`, and a zero deadline is filled with `Deadline(now)` | F1-F3 | `route` package diff; `Serve` bytes unchanged | the gate fails → stop, no other unit starts. Gate: `TestGoldens`/`TestGoldenClassification`/`TestAuthGoldens` not byte-identical, or `TestKeyMappingAndVector` red. **C-7:** that test stays independent of `APIKeys`; `inverseKeys` may read the exported table, the key-map test may not |
| **U2** classifier and errors | `ForkProfileDAO.Classify(ctx, db, ids) (ForkNone \| ForkAll \| ForkMixed, error)`. New `ErrForkMixedRetrieval` ("a retrieval cannot mix fork-profile and other datasets (lab refusal fork_profile_mixed)") and `ErrForkNavigation` (the navigation tool keeps an any-profile check, not `Classify`; C-3). `ErrForkRetrieval` text becomes "fork datasets are retrieved by the query workers (fork_sidecar.query) (lab refusal fork_retrieval)". `NewForkGuard` is unchanged. Classification is a set comparison over **distinct** ids: it selects the profiled ids and compares them with the distinct request ids. `RetrievalTest` passes ids undeduplicated (`chunk.go:177-207`), and the seam tolerates repeats (`route.go:596-600`). The entries have already rejected any id without a kb row | `dao/fork_profile.go:408-456` | dao diff | DB error → returned as error, never as a scope |
| **U3** adapter | `internal/forkquery/retrieval` (package `forkretrieval`): `Request` (UserID, DatasetIDs, Question, Page, PageSize, DocumentIDs, TopK, KNNNumCandidates *int (C-4), Similarity, VectorWeight, RerankCandidates, RerankID, IncludeCompilation *bool, Highlight, LexicalOnly bool (→ refusal `lexical_only`, C-2); there is no SearchID field (R-2); plus forwarded-for-refusal fields CrossLanguages, Keyword, MetaDataFilter, MetadataCondition, UseKG) → payload `*pyvalue.Dict` → `Shell.Retrieve` → `Result{Chunks, DocAggs, Total}` / `*Error`. Adapter refusals per Q13. Deadline per Q3. Forward-for-refusal rule: forward only values the seam would refuse:
- `metadata_condition` only when its `conditions` list is non-empty (the empty list means no filter today:
  `TestDifyRetrieval_EmptyMetadataConditionDoesNotUseSentinel`);
- `meta_data_filter` only when its `method` is not `disabled`;
- `cross_languages` only when non-empty;
- `keyword` and `use_kg` only when true.

U1 normalizes the seam's empty success for a whitespace-only question (`doc_aggs` is a **dict**, `route.go:371`) to
empty lists.

**Value domain (R-5).** The payload uses `decodeBody`'s value domain only: `*big.Int`, `float64`, `string`, `bool`,
`[]any` and `*pyvalue.Dict`. A Go `int` would be `convType`, and `validatePageSize` would then silently answer the
default 30 (`route/pyvalue.go:109-137`, `route.go:156-173`) | U1 `Answer` | package plus unit tests with a fake `Worker`/`Store` as in `route_test.go` | any `route.Error` → `*Error` (no partial result); nil Shell → constructor returns nil |
| **U4** wiring | `forkGateway.shell`; `server.go` calls the four `SetForkRetrieval` setters (each defined by its owner unit, U5-U8; R-4) after `startForkRetrieval`. The dify handler is built after it (`server.go:320-330`), so it may also take the adapter in its constructor | U3, U5-U8 (setters) | server diff | missing setter → the entry answers `ErrForkRetrieval` (never upstream retrieval on a fork set); pinned per entry |
| **U5** agent (E1, E2; E3 per Q16) | Defines `NLPRetrievalAdapter.SetForkRetrieval`. Replace the guard with Classify → branch. Request mapping per §4 Q13: k nil → no weight sent; k > 0.99 → `lexical_only` refusal. Navigation: any-profile → `ErrForkNavigation` over entries plus resolved ids (C-3). `translateChunk` + `CitedContent`; `referenceChunksFromRetrieval` content rule | U2, U3 | `agent/tool` diff | adapter error → tool error; no fallback to nlp |
| **U6** RetrievalTest family (E4-E8) | Defines `ChunkService.SetForkRetrieval`. Classify at `chunk.go:211`; on `ForkAll` skip `:215-224`, run the search_id block (`:240-272`), call `resolveSearchbotRetrievalParams` (`:425`), then branch before `:275` (§2 hoist). Map `RetrievalTestRequest` with the resolved values, including the resolver's threshold, weight and `top_k` (`tenant_rerank_id` → refusal) → Request. Return `RetrievalTestResponse{Chunks, DocAggs, Labels: &{}, Total}`. Ask: the error branch also names `ErrForkMixedRetrieval` (R-3), plus `SourcedChunk.CitedContent` and `ChunksFormat` | U2, U3 | `service/chunk`, `service` diff | adapter error → returned; Ask SSE error frame |
| **U7** SearchDatasets family (E9-E11, MCP) | Defines `DatasetService.SetForkRetrieval`. Classify at `search.go:143`; on `ForkAll` skip `:147`, run the search_id block (`:154-216`), then branch (§2 hoist). Map the request with the resolved values and `knn_num_candidates` (C-4). Rename through `route.APIKeys`, `ConvertFloatsToPyFormat`, `Labels: &{}` | U1 (`APIKeys`), U2, U3 | `service/dataset` diff | as U6 |
| **U8** dify (E12) | Defines the dify setter (or constructor argument). The option parsing and the `top_k` 1..1024 check (`dify:241-256`) move above the branch (R-6); branch at `dify:237`. Request: one dataset, `page_size=top_k`, `knn_top_k=top_k`, `similarity_threshold=score_threshold` or **0.0** (fork dify default, F15), no rerank, `metadata_condition`/`use_kg` forwarded. Docs read as today; metadata enrichment skipped | U2, U3 | handler diff | per Q17 |
| **U9** pins and rebase | Flip the 10 refusal pin files (section 6). Write rebase invariant **L42** (section 8) and mark L30's "every upstream retrieval entry refuses" bullet superseded by L42 | U5-U8 | tests + `go_lab_rebase_prompt.md` | a pin that passes on a mutant → that unit goes back alone |
| **U10** acceptance (integration tier) | The two cells in section 7 | U4-U8 deployed to the lab | recorded run | lab busy → wait; cell red → UNIT/VERDICT record against the owning unit |

Dependencies:
- U1 and U2 run in parallel.
- U1 → U3.
- U2 and U3 → U5, U6, U7, U8. These four run in parallel; each owns its setter and its own package files.
- U1 → U7 (`APIKeys`).
- U3 and U5-U8 → U4 (R-4). U4 changes only the server package.
- U4-U8 → U9 → U10.

## 6. Pin table (one pin per cell) and mutants

### Scope × family

The fork-set cells use a fake `Worker`. The engine is a recording fake that must see zero `Search` calls on the fork
branch.

**P2 fixture (C-6):** the worker answer carries one chunk with a non-empty `mom_id` and `doc_id`. Without it,
`RetrievalByChildren` returns before any engine call (`nlp/retrieval.go:1114-1132`), so mutant (i) would survive. The
agent cell also uses an enhancer spy that must see zero `RetrieveByChildren` calls.

| Scope \ family | Agent (U5) | RetrievalTest (U6) | SearchDatasets (U7) | Dify (U8) |
|---|---|---|---|---|
| none | P1a upstream path, adapter not called | P1b | P1c | P1d |
| all + adapter | P2a chunks via `translateChunk`, 0 engine calls | P2b engine names, `Labels` empty, 0 engine calls | P2c API names: decoded `chunks` and `doc_aggs` structurally equal to Serve's for the same worker answer (not bytes: E9 uses `ConvertFloatsToPyFormat` and gin, Serve uses `jsonify`) | P2d records from `doc_id`/`similarity`/`content_with_weight` |
| all, adapter nil | P3a `ErrForkRetrieval` | P3b | P3c | P3d |
| mixed | P4a `ErrForkMixedRetrieval`, adapter not called | P4b | P4c | n/a: dify classifies one `knowledge_id` (C-6, R-8; P4d dropped) |

Mutants each row must kill:
- P1: the branch taken on `ForkNone`.
- P2: (i) `RetrievalByChildren` or the enhancer still called; (ii) the result from upstream nlp; (iii) API names on
  the agent path or the RetrievalTest path; (iv) engine names on E9.
- P3: a nil adapter falls through to upstream.
- P4: mixed served, or mixed sent to the seam.
- P4e (extra cell): duplicate ids `[a, a]` with `a` fork-profile classify as `ForkAll`. Mutant: a count compared with
  `len(ids)`.
- P4n (navigation, C-3, R-8): the cases (a) an all-fork id, (b) a name `"FORK"` resolving to a fork id, and (c) a
  mixed set all answer `ErrForkNavigation` before the nav search. Mutant: navigation uses `Classify`, which answers
  Mixed for case (b).

### Typed entry, adapter and consumers

| Pin | Input shape | Path | Mutants |
|---|---|---|---|
| P5 `TestGoldens` etc. byte-identical, plus `TestKeyMappingAndVector` (C-7) | all goldens | `Serve` after U1 | any change to render order or floats. A key-map mutant changes both sides of the goldens (`golden_test.go:637-673`), so only `TestKeyMappingAndVector` catches it |
| P6 typed = Serve | every success golden: `Retrieve` chunks with `APIKeys` applied equal Serve's chunks; `pyvalue.Native` keeps int vs float; a whitespace-only question gives empty `Chunks` and `DocAggs` lists | U1 | rename skipped or applied twice; `*big.Int` → string |
| P7 error equivalence | every error golden **reachable after decoding** (C-5): `route.Error{Code, Message}` equals the rendered envelope's code and message. Transport, method and auth errors stay under P5 | U1 | a `labError` mapped to the wrong code; `tryExc` lost |
| P7b real Retrieve (R-5) | a mapped U3 Request (agent, RetrievalTest and dify shapes) through the real `Shell.Retrieve` with a fake Worker: the frame's `size`, `knn_top_k`, `similarity_threshold` and `knn_num_candidates` equal the request; dify `top_k=101` → page-size refusal | U3 | a Go `int` in the payload (serves 30 rows; 101 served) |
| P8 request mapping, agent | k ∈ {nil, 0, 0.005, 0.3, 0.99 (served, weight 0.01; kills a `>= 0.99` mutant), 0.995 (→ `lexical_only` refusal), 1 (→ refusal)}; `TopK` 0/set; `ExcludeCompiled`; `OnlyOriginalText`; `DocScope`; `RerankID` | U5 | nil mapped to 1.0 (R-8); bm25 mode served through the dense path (C-2); `1-k` dropped; `include_knowledge_compilation` dropped; `TopK` default ≠ 4·TopN |
| P9 request mapping, RetrievalTest | `search_id` whose config has rerank and candidates and **no** meta filter → served with the resolved values; `search_id` whose config has a manual meta filter → seam refusal `meta_data_filter_manual`; saved `similarity_threshold`/`vector_similarity_weight`/`top_k` with the request fields omitted → saved values sent; the same with the request fields set → request values sent; `tenant_rerank_id`; `cross_languages`; `keyword`; `use_kg` | U6 | `search_id` sent; config ignored (64 candidates, no rerank); resolver skipped (searchbot defaults sent); config wins over the request; refusal swallowed; `tenant_rerank_id` passed as `rerank_id` |
| P10 request mapping, SearchDatasets | `search_id` without a meta filter (resolved rerank/candidates sent, `search_id` not sent) and with one (named refusal) (R-2); `search_id` with saved `similarity_threshold`/`vector_similarity_weight`/`top_k`/`cross_languages` → the resolved values sent (`cross_languages` → seam refusal); `knn_num_candidates` 4096 with `knn_top_k` 1024 (C-4); `knowledge_compilation_scope` ""/"all"/"document"; `metadata_condition` with an empty and a non-empty `conditions` list; `meta_data_filter` `disabled` vs `manual`; doc ids + compilation (no dataset-id append) | U7 | `search_id` dropped or forwarded; saved values ignored; `knn_num_candidates` dropped; dataset ids appended; scope ignored |
| P11 request mapping, dify | `score_threshold` absent/0.5; `top_k` −1/0 (→ 400 before the branch, R-6)/8/100/101/absent; `metadata_condition` with empty `conditions` (served, not refused) | U8 | `top_k` ≤ 0 served with 30 rows; default 0.2 instead of 0.0; >100 capped silently; an empty condition forwarded |
| P12 identity | ctx user; canvas `sys.user_id`; beta-token user; `Retrieve` with an empty user → lab failure, `Store.Accessible` not called (R-7) | U1, U5, U6 | entry passes the tenant id or an empty user; empty user reaches `Accessible` |
| P13 deadline | ctx deadline before and after `now+Timeout` | U3 | ctx deadline ignored |
| P14 `CitedContent` | chunk with/without `cited_content_with_weight` | `ChunksFormat`, `referenceChunksFromRetrieval`, prompt (`KbPrompt` uses `Content`) | prompt reads cited text; reference reads page text |
| P15 Ask error | adapter refusal, failure, and a mixed set (`ErrForkMixedRetrieval`, R-3) | `ask_service.go:199` | generic "retrieval failed" |
| P16 dify error status | refusal vs failure | U8 | refusal answered 500 |
| P17 wiring | `startServer` with query on → 4 setters non-nil; off → nil | U4 | one setter missing |
| P18 backstop | nlp `Retrieval` with a fork set still refuses | E13 | backstop removed |

Pins that flip (U9): the agent pins `TestNLPRetrievalAdapterRefusesForkProfileDatasets`,
`TestAgentToolsCarryTheForkRefusal`, `TestAgentHybridSearchCarriesTheForkRefusal`,
`TestCanvasRunCarriesTheForkRefusal`, `TestRuntimeAdapterCarriesTheForkRefusal`; and
`TestRetrievalTestRefusesForkProfileDatasets`, `TestSearchDatasetsRefusesForkProfileDatasets`,
`TestDifyRetrievalRefusesForkProfileDatasets`. Each becomes its P3 cell (adapter nil) and gains its P2 cell.
`TestDatasetNavigationIsRefusedBeforeTheNavSearch` keeps its role and its name cases, asserting `ErrForkNavigation`
(P4n).
`TestAskServiceNamesTheForkRefusal` and the handler fakes in `searchbot_fork_test.go` stay valid, because
`ErrForkRetrieval` still exists for workers-off. `TestSearchRefusalsNameTheForkRoute` and
`TestRetrievalSearchBackstopRefusesForkProfileDatasets` are unchanged. MCP gains P2c and P4c through `mcpRetrieval`,
which closes the enumeration's "no pin" for E10.

## 7. Acceptance cells

Tier: `integration`, run only in the lab after deploy. They need the query workers, `qdrant-go` and the dataset's
http embedding endpoint (local Jina, no paid call). No reranker. Each cell uses a throwaway fork dataset with one
parsed PDF that contains a known sentence.

- **A-agent:** a canvas `Begin → Retrieval → Message` run through `POST /agentbots/:id/completions` under a beta token.
  No LLM is needed for the Retrieval component. **Pass when:**
  - The terminal answer contains the known sentence's chunk.
  - The reference card names the document.
  - There is no `**ERROR**`.
  - The API log has one `fork query` worker call and no Qdrant engine refusal.
- **A-search:** a search app over the dataset, with its `chat_id` set to a scripted OpenAI-compatible stub on
  loopback. The stub returns a fixed text (the `vision_sidecar/test_chat_stub.py` pattern, registered as the tenant's
  chat model). The cell calls `POST /api/v1/searches/:id/completions`. **Pass when:**
  - The final SSE frame has a reference with a non-empty `document_name`.
  - Its `content` equals the chunk's cited text.
  - The answer is the stub's text.
  - The stub received a system prompt containing the chunk text.
- **Post-deploy smoke** (CLAUDE.md): one `/retrieval` per test dataset, and a log scan for
  `byte drift|traceback|panic`.

## 8. Rebase invariant and binding gaps

**L42 (new, in `go_lab_rebase_prompt.md`):** upstream retrieval entries serve all-fork dataset sets through
`route.Shell.Retrieve`.
- The four owners (`NLPRetrievalAdapter`, `ChunkService.RetrievalTest`, `DatasetService.SearchDatasets`, the dify
  handler) classify their datasets with `ForkProfileDAO.Classify` at the former guard position: after the access
  checks, before model construction and pre-steps.
- They branch to `forkretrieval.Adapter`. RetrievalTest and SearchDatasets branch after their search_id block (a DB
  read only); the adapter never forwards `search_id`. Navigation keeps an any-profile check that answers
  `ErrForkNavigation`. Mixed sets are refused `fork_profile_mixed`, and a nil adapter is refused
  `fork_retrieval`.
- The fork branch runs no Go pre-step, no `RetrievalByChildren` and no vector hydration.
- Chunks keep engine names until E9 renames them through `route.APIKeys`.
- `Serve` and `Retrieve` share one core. Goldens are byte-identical.
- The nlp backstop stays.
- Rule for upstream changes: a new retrieval entry must classify and branch, and must never call nlp `Retrieval` on a
  fork set.

L30's guard bullet is marked superseded by L42.

**Gaps (binding on the next step):**
- **G1:** R-V1..R-V3 fields have no struct slot. Agent references and Ask references lack vision, display and
  grounding data. This goes to WP10 (f3b). Field list: enumeration §3b.
- **G2:** Entry-level parameter parity with the fork's own entries is not established; only the retrieval core is the
  fork's (F15). Examples: the fork agent tool's params, fork Ask/mindmap defaults, and the fork's search_config merge,
  which takes every config key under the request (`chunk_api.py:456-468`), while Go reads five. Each needs its own audit
  before a parity claim.
- **G3:** Dify `top_k` > 100, the fork Dify's KG retrieval and its metadata enrichment are not served. Serving them
  needs a worker frame or a dify seam mode.
- **G4:** Dify's client-side `score_threshold` applies to rank-derived vision scores (documented, not controllable).
- **G5:** Upstream Ask has no embedder in production (`server.go:316`), so no `[ID:n]` markers on any engine. This
  goes to `production_bug_register.md` as a lab-upstream defect, after checking whether prod Ask has the same defect
  (it runs Python there).
- **G6:** `rerank_fallback` is not surfaced to E4/E9 callers.
- **G7:** Capacity: the agent, Ask and mindmap traffic now share the query pool with `/retrieval`. `worker_busy` is
  named but unmeasured. Size the pool in WP14.
- **G8:** `tenant.status` deviation (L29) applies to the entries' first check.
- **U7 binding (found after r2, verified):** SearchDatasets raises `knn_num_candidates` to at least `knn_top_k` at
  `search.go:219`, after the search_id block. U7 applies the same `max(knn_num_candidates, knn_top_k)` before it maps
  the request (or branches after `:219`), so the seam's "must be ≥ knn_top_k" refusal never fires where Go raised the
  value. One P10 cell: candidates below a saved `top_k`, served with candidates = `top_k`.
- **G9 (C-2, coordinator):** the agent's lexical-only mode (`bm25_search`, k > 0.99) is refused `lexical_only`. Full
  fork parity treats this refusal as temporary. Serving the mode needs a no-embedding mode in the sidecar seam: a frame
  flag that makes the worker call `retrieval(..., emb_mdl=None, vector_similarity_weight=0)`, as
  `harness/tools/search.py:260-268` does.
- **G10 (R-1, R-2):** search_id resolution follows the Go entry, not the fork's merge (G2). The adapter never forwards
  `search_id`.

**Gaps recorded after the code review (`review_wp3_code_r1.md`, 2026-11-10):**
- **F3 (twin keys, U7):** `Answer` chunks are Go maps, so the worker's key order is gone, and `formatDatasetSearchChunks`
  lets the engine key win over an API-named twin (`chunk_id` and `id` in one chunk). `Serve` lets the later key win
  (a dict comprehension in the worker's order). E9/MCP and `POST /api/v1/retrieval` therefore differ on such a chunk;
  P2c holds for chunks without twins. Pinned as is by `TestFormatDatasetSearchChunksTwinKeys`. Whether the worker
  ever answers twins is unknown.
- **F4 (wiring, U4):** P17 (`TestWireForkRetrieval`) pins the helper with fake owners, not `startServer`; deleting the
  `wireForkRetrieval` call in `server.go`, or the shell assignment in `startForkRetrieval` (M4-2), passes every unit pin.
  U10's acceptance cells cover the server call.
- **F7 (rerank window, under G2):** the fork branches of RetrievalTest and SearchDatasets send Go's
  `rerank_candidates_count` default (64; 100 with a search app), where the fork's own route leaves it None and takes the
  page-aligned RERANK_LIMIT (`chunk_api.py:563-572`, `search.py:2699-2712`). Upstream Go applies the same 64, so this is
  an entry-parity difference (rerank budget, pagination past 64), not a WP3 regression.
- **F8 (M6-14):** no pin covers skipping the Go embedding-agreement check on the fork branch (`chunk.go`,
  `search.go`); it differs only where Go's and the route's model agreement disagree.
- **F1 (E2 inversion):** `agentic_search.go:74-79` passes the mode weight as the keyword weight, so on fork sets
  `vector_search` is refused `lexical_only` and `bm25_search` is served dense-only (the Go path inverts them the same
  way, `retrieval_nlp.go:464-473`). Pre-existing upstream defect for the register; the pin
  `TestAgenticSearchToolsOverAForkSet` records it and flips with the fix. **Fixed 2026-11-10** (operator): the tool sends the
  complement of the mode's vector weight; the pin is flipped (E2 as designed: `bm25_search` refused, `vector_search`
  served with weight 1.0).
