# Review r1: WP3 design v1 (ac5e1a428)

Tier: regular (codex gpt-6.1-sol). Round 1 of 2. Design-only review; no code, container or DB touched.
Reviewer: codex gpt-6.1-sol (profile: default), run read-only (`git status` clean afterwards); every finding below was
re-checked against the code by the invoking reviewer. Codex findings are C-1..C-7, reviewer-side findings R-1..R-8;
duplicates are merged (C-1 = R-1 + R-2; C-6 absorbs the P4d bullet of R-8; C-3 absorbs its navigation bullet).

## Impact checked (reviewer, CodeGraph CLI + grep for literals)

| Symbol | Tool | Callers / readers found |
|---|---|---|
| `route.Shell.Serve` | codegraph callers | `Handler.ServeHTTP`; tests only (`route_test`, `handler_test`, `golden_test.runGoldens`) |
| `dao.NewForkGuard` | codegraph callers + grep | 9 non-test sites: nlp `retrieval.go:51`, dataset `service.go:56`, chunk `chunk.go:132`, agent `retrieval_nlp.go:161`, `dataset_navigation.go:100`, dify `:170` (ErrForkRetrieval x6); `chat_pipeline.go:76`, `chat_channel.go:53` (ErrForkChat); `document_dataset_update.go:252` (ErrForkDocumentPatch). Matches design §2 |
| `ChunkService.RetrievalTest` | codegraph callers | `ask_service.go:86` iface + tests; interface callers (mindmap, searchbot) missed by CodeGraph, listed by the design |
| `DatasetService.SearchDatasets` | codegraph callers | `SearchDataset`, `handler/dataset.go:66`, `mcp_retrieval.go:44`, tests |
| `NewSourcedChunks` | codegraph callers | `ask_service.go:210` + tests (design also names `chat_pipeline.go:3093` via Serena) |
| `translateChunk` | codegraph callers | `NLPRetrievalAdapter.Search` + 7 tests |
| `formatDatasetSearchChunks` | codegraph callers | `SearchDatasets` (`search.go:343`) + 2 tests |
| `runLocateSearch` / `searchOriginalChunksForQuestion` | codegraph callers | agentic_rag tools built in `agentic_rag/config.go:82,86`; run from `service/agentic_pipeline.go` (chat) — design's "chat-only" holds |
| `ErrForkRetrieval` readers | grep (literal) | `ask_service.go:199`, `dataset_navigation.go:262`; qdrant backstop text is a separate const (`docengine.go:344`) |

## Findings

### R-1 (High, VERIFIED): U6 input "search_id-resolved values" does not exist at the branch site
- UNIT: U6 (E4-E8).
- VERDICT: FAIL.
- REASON: the design branches at the guard (`chunk.go:211`) and states that everything after the guard is skipped
  (§2, F6), but `RetrievalTest` resolves `search_id` into `meta_data_filter`, `tenant_rerank_id`, `rerank_id`,
  `rerank_candidates_count` (default 100 under a search app) and `chat_id` only after the guard. At `:211` those values
  are the raw request's. A search app with a configured rerank or meta filter would be served with the request's
  defaults (64 candidates, no rerank), and the §3 E4 row ("search_id config fields that resolve to … → named
  refusals") cannot happen, because nothing resolved them. P9's input shape ("`search_id` with rerank/candidates/meta
  filter") is therefore untestable at the stated branch.
- EVIDENCE: guard `internal/service/chunk/chunk.go:208-213`; search_id block `:240-272` (after it).
- SCOPE: U6 only. Either the branch moves below the search_id block (it is a DB read, no model built; the auto/semi_auto
  chat model construction at `:275+` must still be skipped), or the search_id resolution moves above the guard. State
  which, and add it to the §2 "before the guard" table.

### R-2 (High, VERIFIED): E9 drops `search_id` silently on the fork branch
- UNIT: U7 (E9-E11), U3 (Request shape).
- VERDICT: FAIL.
- REASON: `SearchDatasets` also resolves `search_id` after its guard (use_kg, keyword, rerank, meta filter from the
  search config). The design's E9 row, U3 `Request` field list and P10 do not mention `search_id`. U3 has no SearchID
  field, so a `/datasets/search` call with `search_id` on a fork set would be served with the search app's config
  ignored: the opposite of the seam, which refuses a truthy `search_id` by name.
- EVIDENCE: guard `internal/service/dataset/search.go:139-145`; search_id read `:86-89`, resolved `:154-216`;
  request field `internal/service/dataset_types.go:55`; seam refusal `internal/forkquery/route/route.go:312-314`.
- SCOPE: U3 + U7 + P10. Either forward `search_id` (seam refuses `search_id`) or resolve it as R-1 decides for U6;
  add a P10 cell `search_id` set on a fork set.

### R-3 (Medium, VERIFIED): `ErrForkMixedRetrieval` reaches the Ask/completions error branch, which hides it
- UNIT: U2 / U6 (Ask, E5/E6).
- VERDICT: FAIL (Q2 reach).
- REASON: Ask maps only `errors.Is(err, dao.ErrForkRetrieval)` to the error's own text; every other error becomes
  "retrieval failed". Q17 adds only `errors.As(*forkretrieval.Error)`. A mixed set on searchbot Ask or search
  completions returns `ErrForkMixedRetrieval` from `RetrievalTest`, and the SSE frame says "retrieval failed",
  contradicting Q14's "named refusal on every entry". P15 tests only adapter refusal and failure, so no pin catches it.
- EVIDENCE: `internal/service/ask_service.go:195-203`; design §4 Q17 row "Ask, completions"; §6 P15.
- SCOPE: U6 (`ask_service.go:199`) + P15: add `ErrForkMixedRetrieval` (and `ErrForkNavigation` is not reachable here)
  to the named branch, and a P15 cell for a mixed set.

### R-4 (Medium, VERIFIED): U4 → U5-U8 dependency is inverted, and "disjoint files" is false
- UNIT: U4, U5-U8 (dependency graph).
- VERDICT: FAIL (Q1).
- REASON: U4's output is "server diff", but the four setters `SetForkRetrieval(*forkretrieval.Adapter)` it calls are
  methods on `NLPRetrievalAdapter` (`agent/tool`), `ChunkService` (`service/chunk`), `DatasetService`
  (`service/dataset`) and `DifyRetrievalHandler` (`handler`): the same files U5-U8 change, and the branch in U5-U8 reads
  the field the setter fills. Either U5-U8 define the setters (then U4 depends on U5-U8, not only on U3), or U4 edits
  the owner packages (then U4 and U5-U8 are not disjoint and U5-U8 read U4's output). The stated graph
  "U1 → U3 → U4 … U2 and U3 → U5-U8 (parallel, disjoint files)" lets U4 start before any setter exists.
- EVIDENCE: design §5 U4 row and dependency line; server wiring order `internal/server/api/server.go:153-175,211`
  (adapter built before the Shell) and `:320-330` (dify handler built after it).
- SCOPE: §5 dependency line only: put each setter in its owner unit (U5-U8) and make U4 depend on U5-U8.

### R-5 (Medium, VERIFIED): the typed payload has a second value domain that P6/P7 do not cover
- UNIT: U1/U3 (Q3: single path vs second track).
- VERDICT: FAIL (gap in the drift guard, not in the split itself).
- REASON: the shared core reads numbers through `pyInt`/`pyFloat`, which accept only `bool`, `*big.Int`, `float64`
  and `string`; any other Go type is `convType`. `validatePageSize` maps `convType` to the default page size (30), and
  `intParam`/`floatParam` map it to an `errorData` answer. `decodeBody` produces that domain; the adapter (U3) builds the
  `*pyvalue.Dict` from Go `int`/`*int` fields and the design does not bind it to the same domain. An adapter that sets
  `page_size` as a Go `int` would silently serve 30 rows (and dify `top_k=101` would be served, not refused). P5
  guards `Serve`; P6/P7 drive `Retrieve` with decoded goldens, so neither sees the adapter's encoding. The split is a
  single core, but its input contract is not pinned on the adapter side.
- EVIDENCE: `internal/forkquery/route/pyvalue.go:109-137` (pyInt), `route.go:156-173` (validatePageSize: convType →
  default), `route.go:177-201`; design U3 row and P6/P7/P11.
- SCOPE: U3 + pins: state that the payload uses decodeBody's value domain (`*big.Int`, `float64`, `string`, `bool`,
  `[]any`, `*pyvalue.Dict`), and add one U3 cell that runs a mapped Request through the real `Shell.Retrieve` with a
  fake Worker and asserts the frame's `page_size`/`top_k`/`similarity_threshold` (kills "int passed as Go int").

### R-6 (Medium, VERIFIED): dify `top_k` ≤ 0 is served on the fork branch instead of answered 400
- UNIT: U8 (E12).
- VERDICT: FAIL.
- REASON: dify validates `top_k` in 1..1024 (400 `CodeArgumentError`) and parses `score_threshold` after the guard.
  Branching at `dify:237` skips that check. `page_size=top_k` with `top_k=0` or negative reaches `validatePageSize`,
  which returns the default 30 for `n < 1`: a request upstream rejects is served with 30 rows. P11 covers 8/100/101/absent
  only.
- EVIDENCE: `internal/handler/dify_retrieval_handler.go:237-256`; `internal/forkquery/route/route.go:166-167`; design U8,
  P11.
- SCOPE: U8: keep the `top_k` range check (and the option parsing) before the branch; add P11 cells `top_k` 0 and -1.

### R-7 (Low, SUSPECTED): `Retrieve` skips `Serve`'s prelude; the empty-user answer is unstated
- UNIT: U1.
- VERDICT: NOTE.
- REASON: `Serve` answers 401 for an empty `UserID` and defaults the deadline before `serve`. The design puts
  `Retrieve` below `decodeBody`, i.e. below that prelude. With `userID == ""` the core would run `Store.Accessible(id, "")`
  and answer "You don't own the dataset" rather than a lab failure. P12 names "an empty user" as an entry mutant but
  not the U1 behaviour it should hit.
- EVIDENCE: `internal/forkquery/route/route.go:95-113`; design U1, Q3, P12.
- SCOPE: U1: `Retrieve` refuses an empty user as a lab failure (or shares the prelude); one P12/U1 cell.

### R-8 (Low, VERIFIED): pin table cells that are vacuous or missing (P4d and navigation bullets: see C-6, C-3)
- UNIT: U9 (pins), U5, U8, E3.
- VERDICT: FAIL (Q5, coverage only).
- REASON and EVIDENCE:
  - P4d (dify, mixed) cannot be built: dify takes one `knowledge_id` (`dify_retrieval_handler.go:237`
    `[]string{req.KnowledgeID}`), so `Classify` returns None or All. The cell kills nothing; drop it or replace it with a
    dify cell for the workers-off text.
  - E3 (navigation): the design does not say what a **mixed** navigation set answers (`ErrForkNavigation` or
    `ErrForkMixedRetrieval`), and no pin fixes it. `TestDatasetNavigationIsRefusedBeforeTheNavSearch`
    (`agent/tool/retrieval_fork_test.go:148-170`) asserts `errors.Is(err, dao.ErrForkRetrieval)` today and covers the
    all-fork shape only.
  - P8 has no `KeywordsSimilarityWeight == nil` cell. Today nil leaves the nlp default (`retrieval_nlp.go:401`); the
    seam's default is 0.3 (`route.go:431`). A mutant mapping nil to `1-0 = 1.0` survives P8.
- SCOPE: §6 table only.

### C-2 (High, VERIFIED): `bm25_search` is not "weight 0": the fork runs it without an embedding model
- UNIT: U3, U5; §3 E2; Q13.
- VERDICT: FAIL (a §3 claim is false).
- REASON: the fork's BM25 tool calls `retriever.retrieval(query, None, …, vector_similarity_weight=0)`; `Dealer.search`
  takes its lexical-only branch on `emb_mdl is None` and otherwise embeds the question and builds the dense match. The
  worker always builds `embd_mdl` from Go's resolved models. Mapping k > 0.99 to `vector_similarity_weight = 0` still
  embeds (an egress the bm25 mode never makes) and runs the dense path. E2 "Served" for `bm25_search` is therefore not
  the fork's behaviour. (`vector_search` passes weight 1.0 with an embedder, so that mode is fine.)
- EVIDENCE: `vision_sidecar/vendor/rag/advanced_rag/harness/tools/search.py:260-268`; `vision_sidecar/canonical_query.py:673`;
  `vision_sidecar/vendor/rag/nlp/search.py:1695,1725`.
- SCOPE: U3/U5 + §3 E2 + Q13: refuse the no-embedding mode by name (a seam key would be WP4 work), or add the mode in
  the sidecar seam. A numeric P8 cell cannot pin this.

### C-3 (Medium, VERIFIED): navigation's guard input mixes names and ids, so `Classify` answers Mixed
- UNIT: U2, E3 (U5).
- VERDICT: FAIL.
- REASON: `datasetEntriesAndResolvedIDs` returns the trimmed raw entries **plus** the resolved ids. For the pinned
  `"FORK"` name case the set is `{FORK, kb-fork}`; only `kb-fork` has a profile, so the distinct-id comparison U2
  specifies gives `ForkMixed` and the call is refused `ErrForkMixedRetrieval`, not the operator-decided
  `ErrForkNavigation`. U2's precondition "the entries have already rejected any id without a kb row" is false here.
  The design also does not say what a genuinely mixed navigation set answers.
- EVIDENCE: `internal/agent/tool/dataset_navigation.go:172-180,334-348`; pin cases
  `internal/agent/tool/retrieval_fork_test.go:159-163`.
- SCOPE: E3/U5: navigation keeps "any profile → `ErrForkNavigation`" over the resolved ids (it is a refusal either
  way), and the pin keeps the name cases.

### C-4 (Medium, VERIFIED): U3 drops `knn_num_candidates`
- UNIT: U3, U7.
- VERDICT: FAIL.
- REASON: `SearchDatasetsRequest.KNNNumCandidates` is accepted (1..10000) and used; U3's `Request` has no field for it.
  A request with `knn_top_k=1024, knn_num_candidates=4096` would reach the seam without it and get the default
  `max(2048, knn_top_k)`.
- EVIDENCE: `internal/service/dataset_types.go:53`; `internal/handler/dataset.go:1390-1395`;
  `internal/service/dataset/search.go:78-81,219`; `internal/forkquery/route/route.go:446-450`.
- SCOPE: U3 field + U7 mapping + a P10 cell.

### C-5 (Low, VERIFIED): P7 "every error golden" includes inputs the typed entry cannot receive
- UNIT: U1 / P7.
- VERDICT: FAIL (pin unrealizable as written).
- REASON: the error goldens include invalid JSON, non-object bodies, GET and unauthenticated requests. `Retrieve`
  takes a decoded `*pyvalue.Dict` below `decodeBody` (and below `Serve`'s method/user prelude), so those cases cannot be
  fed to it.
- EVIDENCE: design P7; `internal/forkquery/route/decode.go:52`; `route.go:95-113`.
- SCOPE: P7 covers the errors reachable after decoding; transport and auth errors stay under P5.

### C-6 (Medium, VERIFIED): P2 mutant (i) survives the specified input; P4d is unbuildable
- UNIT: U9 (P2, P4).
- VERDICT: FAIL (Q5).
- REASON: "0 engine `Search` calls" does not prove `RetrievalByChildren` was skipped: for chunks without `mom_id` (or
  `doc_id`) it returns without any engine call, so a P2 cell with ordinary chunks lets the mutant live. P4d (dify mixed)
  cannot be built because dify classifies the single `KnowledgeID`.
- EVIDENCE: `internal/service/nlp/retrieval.go:1114-1132`; `internal/handler/dify_retrieval_handler.go:237`.
- SCOPE: P2 cells carry a chunk with non-empty `mom_id` and `doc_id` (and an enhancer spy for the agent); drop P4d.

### C-7 (Low, VERIFIED): P5 alone cannot see a key-map mutant
- UNIT: U1 failure gate (P5).
- VERDICT: NOTE.
- REASON: the goldens rebuild the worker's chunks through `inverseKeys` of the production `keyMapping`; removing a
  mapping entry changes both sides and the bytes still match. `TestKeyMappingAndVector` catches it independently.
- EVIDENCE: `internal/forkquery/route/golden_test.go:637-643,673`; `internal/forkquery/route/route_test.go:299-301`.
- SCOPE: name `TestKeyMappingAndVector` in U1's gate next to the golden tests (and keep it independent of `APIKeys`
  once `inverseKeys` reads the exported table).

## Q4 against the enumeration's §3 seam table (checked row by row)

No further §3 claim is contradicted by the seam limits in `wp3_enumeration.md` §3a/§3b beyond C-2 and R-1/R-2:
- request side: empty/whitespace question (U1 normalizes `doc_aggs`), `page_size` ≤ 100 (E12 refused above 100,
  G3), sentinel and dataset-id append (closed by Q11), `meta_data_filter`/`metadata_condition`/`cross_languages`/
  `keyword`/`use_kg`/tag datasets (forwarded for the seam's named refusals, Q5), `tenant_rerank_id` (adapter refusal),
  `knowledge_compilation_scope` (adapter refusal), several tenants (seam orders them; agent keeps its single-tenant rule),
  https models (refused until WP4, Q6) — all consistent with the §3 rows' "stays refused" column;
- `OnlyOriginalText` → `include_knowledge_compilation=false` loses only `available_int=1`, which the fork's retrieval
  condition applies by default (`vision_sidecar/vendor/rag/nlp/search.py:581`; not traced to the exact call site:
  SUSPECTED-clean);
- response side: engine names give `docnm_kwd` to `NewSourcedChunks` (fixes the empty Ask document name) and
  `content_with_weight` to mindmap and dify; `RetrievalByChildren`/`hydrateChunkVectors` skipped; vision/display/
  artifact fields carried as G1; `labels` empty; `rerank_fallback` G6.

## Answers to the five questions

1. Units: U1, U2, U3 inputs are real. U6/U7's search_id input is not (R-1/R-2); U2's id precondition fails for
   navigation (C-3); U4's setter dependency is mis-drawn (R-4). Failure states cover each unit's own failures; U8's
   misses the `top_k` range check (R-6).
2. Reach: one caller the design does not handle — `ask_service.go:199` hides `ErrForkMixedRetrieval` (R-3). The
   corrected `ErrForkRetrieval` text is read only by `ask_service.go:199` (echoed) and `dataset_navigation.go:262`
   (`errors.Is`); the qdrant backstop text is a separate constant. No other omitted guard caller found.
3. `Retrieve` is designed as one core, not a second track. The drift guard has two holes: the adapter's payload value
   domain (R-5) and P7's unrealizable inputs (C-5); P5 also needs `TestKeyMappingAndVector` (C-7).
4. §3: E2 `bm25_search` "Served" is false (C-2). E4-E8 and E9 "Served" hold only once the search_id handling is decided
   (R-1/R-2).
5. Pins: missing cells R-6 (dify `top_k` ≤ 0), R-8 (nil k), C-4 (knn_num_candidates), R-2 (search_id on E9), R-3
   (mixed on Ask); unkillable mutant C-6 (i); vacuous P4d (C-6).

## Verdict

Codex: BLOCK. Reviewer after verification: **SHIP WITH FIXES, conditional**: v2 must record two decisions before any unit (U1/U2 included) starts — refuse or seam-support the no-embedding `bm25_search` mode (C-2), and where `search_id` is resolved or forwarded for E4-E9 (R-1/R-2). No finding needs a redesign: every fix is local to
the named unit or the pin table. Two Highs change a §3 claim (C-2) or a unit's input (R-1/R-2) and need a decision
recorded in v2 before implementation: refuse or seam-support the bm25 mode, and where search_id is resolved (or
forwarded for the seam's refusal). Round 2 should check only those fixes.
