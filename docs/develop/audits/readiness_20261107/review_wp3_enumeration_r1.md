# Review r1: WP3 enumeration (`wp3_enumeration.md`, commit 485ba43f8)

Reviewer: codex gpt-6.1-sol (profile: default), merged with the agent's own source verification. Every finding below was re-read at the cited lines. Origin per finding: [codex], [agent], or [both].
Question: is the enumeration complete and correct (a-d). Read-only; no container or DB touched.

## Findings (incremental)

### R-1 [agent]
- UNIT: §4 row "Chunk list/get (`GET .../documents/:doc/chunks`, `ChunkService.List`)"
- VERDICT: WRONG (Medium)
- REASON: `ChunkService.List` never issues the filter-only `doc_id` shape. Without keywords it sets an `OrderBy` (`chunk_order_int`, `page_num_int`, `top_int`, `create_timestamp_flt`); with keywords it sets `MatchExprs`; in both cases `Filter` has two keys (`doc_id`, `must_not`). `qdrant.DocEngine.Search` refuses all three (non-empty OrderBy/MatchExprs at `docengine.go:355-357`, filter other than single-key `doc_id` at `:365-367`). No fork route replaces `GET .../chunks` (`router.go:410` goes to `ChunkHandler.ListChunks` → `chunkService.List`, `handler/chunk.go:160`, no `ForkSettingsMode` branch). So the row's "already served" is false: chunk list (and its keyword search) is refused by the engine on fork datasets.
- EVIDENCE: `internal/service/chunk/chunk.go:865-870` (OrderBy), `:876-878` (MatchExprs), `:921-924` (Filter `doc_id` + `must_not`), `:886-888`; `internal/engine/qdrant/docengine.go:355-367`.
- SCOPE: §4 row text only (state it as engine-refused, and either place keyword chunk search in or out of WP3 with reach evidence). VERIFIED.

### R-2 [agent]
- UNIT: §1 impact table and guard-completeness paragraph; §5 header
- VERDICT: WRONG (Low)
- REASON: counts do not match source. Non-test `NewForkGuard(dao.ErrForkRetrieval)` constructions are 6 (5 entry guards: `retrieval_nlp.go:161`, `dataset_navigation.go:100`, `chunk.go:132`, `dataset/service.go:56`, `dify_retrieval_handler.go:170`; plus nlp backstop `nlp/retrieval.go:51`), not "7 + backstop". All `NewForkGuard` constructor sites are 9 (6 + `ErrForkChat` x2 + `ErrForkDocumentPatch` x1), not 10 (`bot_completion.go:325` calls the pipeline's guard, it is not a constructor). Test files referencing `ErrForkRetrieval` are 10, not 11 (the 11th row in §5, `docengine_fork_test.go`, does not reference it).
- EVIDENCE: `grep -rn "NewForkGuard(" --include=*.go internal | grep -v _test.go`; `grep -rln ErrForkRetrieval --include=*_test.go .` → 10 files.
- SCOPE: the three counts. No entry is missing because of this (all guard sites are in §2). VERIFIED.

### R-3 [both]
- UNIT: §0 surprise 2 (`hydrateChunkVectors` → `FetchChunkVectors` as an engine read the adapter "still meets"), §3b `vector` row ("`hydrateChunkVectors` (E4) would try to fetch vectors from the Qdrant engine"), §4 row `hydrateChunkVectors` ("every chunk is 'missing'" → engine Search), Q9
- VERDICT: WRONG (Medium)
- REASON: `hydrateChunkVectors` derives the vector dimension from the first chunk that carries a non-empty `[]float64` `vector` and returns before any engine call when none does (`dim == 0`). The seam pops `vector` from every chunk (`route.go:680-682`), so on a seam answer every chunk lacks a vector, `dim` stays 0 and `FetchChunkVectors` is never called: no Qdrant read, no refusal, no warning. The claimed second refusal layer exists only for `RetrievalByChildren`/`RetrieveByChildren`, not for vector hydration. (Consequence for Ask, §0 surprise 6, is unchanged: vectors stay absent.)
- EVIDENCE: `internal/service/chunk/chunk.go:535-569` (collect missing; `dim` loop; `if dim == 0 { return }` at `:565`, before `FetchChunkVectors` at `:569`).
- SCOPE: §0 surprise 2 sentence on hydrate, §3b `vector` row, §4 hydrate row, Q9 list. VERIFIED.

### R-4 [both]
- UNIT: §0 surprise 3 last sentence ("`NewSourcedChunks` (Ask, search completions) has fallbacks for both"); §3b rows `id` ("MATCH ... and `NewSourcedChunks`") and `document_id, document_keyword, dataset_id` (no CONVERT stated for Ask)
- VERDICT: WRONG (Medium)
- REASON: `NewSourcedChunks` reads the document name from `docnm_kwd` or `document_name`. The seam renames `docnm_kwd` to `document_keyword` (`route.go:292`), which `NewSourcedChunks` does not read. On a seam answer passed through unchanged, every Ask/search-completion reference has an empty `DocName` (no error). The other six keys do have a fallback. §2 E5 lists the aliases correctly (`docnm_kwd|document_name`); only the conclusion in §0/§3b is wrong, and Ask/search completions (E5, E6) are missing from the set of consumers that need a key CONVERT.
- EVIDENCE: `internal/service/chunk_types.go:205` (`DocName: getStr(ck, "docnm_kwd", "document_name")`); `internal/forkquery/route/route.go:286-294` (`"docnm_kwd": "document_keyword"`).
- EVIDENCE (codex, also verified): the empty name then reaches the prompt and references, `internal/service/kb_prompt.go:42,104`.
- SCOPE: §0 surprise 3, §3b `id` and `document_keyword` rows, Q2 consumer list. VERIFIED.

### R-5 [agent]
- UNIT: §0 surprise 2 (`RetrievalByChildren` "2 keys → refused, swallowed as a warning"), §3b `mom_id` row, §4 rows `nlp.RetrievalByChildren` and `RetrieveByChildren`, Q9
- VERDICT: WEAK (Low) — the claim is conditional on key names and the doc states it unconditionally
- REASON: `RetrievalByChildren` groups a chunk under its parent only when it carries `mom_id` **and** a non-empty engine-name `doc_id`; otherwise the chunk is kept and no engine read happens. A seam answer uses API names (`document_id`, `dataset_id`, `route.go:286-294`), so passed through unchanged it never reaches the Qdrant 2-key `{id, doc_id}` Search: parents are silently not promoted, no warning. The refusal described occurs only if the adapter renames keys back to engine names (Q2). The agent enhancer delegates to the same function (`retrievalbridge/enhancer.go:108-117`), so the same holds for E1-E3. Together with R-3, the "second refusal layer" of surprise 2 is not unconditional: it depends on the Q2 answer.
- EVIDENCE: `internal/service/nlp/retrieval.go:1113-1127` (`momID` and `doc_id` checks, `remainingChunks` fallback); `internal/agent/retrievalbridge/enhancer.go:116`.
- SCOPE: surprise 2 wording of the condition, §4 two rows, Q9 (link to Q2). VERIFIED.

### R-6 [codex]
- UNIT: §3a `document_ids` row (E1-E3, E4-E8, E9-E11 columns) and Q11
- VERDICT: MISSING (Medium)
- REASON: the `NoMatchDocIDSentinel` incompatibility is recorded only for dify, but `ApplyMetaDataFilter` returns `[]string{NoMatchDocIDSentinel}` whenever named manual conditions match nothing, and the agent enhancer, `RetrievalTest` and `SearchDatasets` all forward that result as their doc scope. The seam answers "The datasets don't own the document ..." for any id not owned by the datasets, so a no-match metadata filter becomes an error instead of an empty answer on all four families, not only dify.
- EVIDENCE: `internal/service/metadata_filter.go:758-761`; `internal/agent/retrievalbridge/enhancer.go:74`; `internal/service/chunk/chunk.go:315-317`; `internal/service/dataset/search.go:256-258`; `internal/forkquery/route/route.go:381-393`.
- SCOPE: §3a `document_ids` cells for E1-E11, Q11. VERIFIED.

### R-7 [codex]
- UNIT: §3a `question` row (MATCH in every column)
- VERDICT: WRONG (Low)
- REASON: the seam strips the question and answers an empty success for an empty or whitespace-only one; `RetrievalTest` and `SearchDatasets` reject an empty question (no strip, so whitespace passes), and dify rejects an empty `query` with HTTP 400. The behaviours differ on the empty input, so MATCH does not hold unconditionally.
- EVIDENCE: `internal/forkquery/route/route.go:366-372`; `internal/service/chunk/chunk.go:175-177`; `internal/service/dataset/search.go:29-31`; `internal/handler/dify_retrieval_handler.go:213-215`.
- SCOPE: the `question` row cells. VERIFIED.

### R-8 [codex]
- UNIT: §3a `page`/`page_size` row, E9-E11 column ("API may pass >100 → fork's ValueError")
- VERDICT: WRONG (Low)
- REASON: the dataset search handlers (`/datasets/search`, `/datasets/:id/search`, and `/retrieval` when the fork route is off) validate pagination with `common.ValidatePagination` (≤ 100) before the service; MCP validates its window too. An over-100 page never reaches the service, so it would never reach a seam.
- EVIDENCE: `internal/handler/dataset.go:1264-1266` → `:1372-1376` (`validateSearchParams` → `ValidatePagination`); `internal/common/pagination.go:48-53`; `internal/handler/mcp_retrieval.go:56`.
- SCOPE: the E9-E11 pagination cell. VERIFIED.

### R-9 [codex]
- UNIT: §3a `rerank_candidates_count` row, E4-E8 column ("64; 100 with a search app")
- VERDICT: WRONG (Low)
- REASON: Ask/search completions default to `DefaultAskRerankCandidatesCount = 100` and mindmap to config-or-100, with or without a search app; 64 applies only to searchbot retrieval. (§2 E7 already states 100 for mindmap; the §3a cell contradicts it.)
- EVIDENCE: `internal/service/ask_service.go:36,167-170`; `internal/handler/mindmap.go:150`.
- SCOPE: the E4-E8 cell. VERIFIED.

## Checked and found correct
- (a) Entry completeness: no missing guarded entry. All `NewForkGuard(dao.ErrForkRetrieval)` sites map to E1-E13; `RetrievalTest` callers are only Ask, searchbot retrieval and `runMindMap`; `AskService.Stream`/`StreamWithOptions` callers are only searchbot Ask and search completions; MCP, `/retrieval` fallback and dify are covered. Unguarded doc-engine readers (chunk list R-1, dataset artifact/structure-graph browsing, wiki search) are compile-product or listing reads, not retrieval entries; only chunk list's description is wrong.
- (b) Spot-checked and correct: surprises 1, 4, 6, 7, 8, 9, 10 citations; `keyMapping` (`route.go:286-294`); `translateChunk` (`retrieval_nlp.go:610-627`); `mindMapSections` (`mindmap.go:174-185`); dify guard → HTTP 500 `CodeServerError` (`dify_retrieval_handler.go:237-239`); Ask error mapping (`ask_service.go:195-203`); `ExtractChunkVectors` nil per chunk; router lines 196, 213-215, 222, 336, 342-343, 386-387, 439, 743-744; `formatDatasetSearchChunks` 7-key mapping; `ForkSettingsMode`; Qdrant `Search` shape rule.
- (d) §5 is complete for upstream refusal pins: the 10 test files referencing `ErrForkRetrieval` plus `TestSearchRefusalsNameTheForkRoute`; every test name and line matches. `nlp/fork_guard_test.go` only installs a no-op guard (not a pin). No MCP pin, as stated.

## Verdict
SHIP WITH FIXES. No missing entry and no wrong MATCH/CONVERT/MISSING verdict that changes the entry set. Medium corrections the design depends on: R-3 and R-5 (surprise 2's "second refusal layer" does not hold for hydration and is conditional on key names for parent promotion), R-4 (Ask loses document names on seam keys), R-6 (sentinel affects every metadata-filtering entry), R-1 (chunk list is engine-refused, not "already served"). R-2, R-7, R-8, R-9 are Low.
