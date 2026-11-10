# WP3 design review, round 2 (final)

Reviewer: codex gpt-6.1-sol (profile: default), findings verified by Claude against the code.
Scope: `wp3_design.md` v2 (df1941b41), limited to the r1 fixes (`review_wp3_design_r1.md`).

## Impact checked

CodeGraph is initialized. Codex ran CodeGraph `callers`/`impact` plus Serena `find_referencing_symbols`.

| Symbol | Callers found |
|---|---|
| `ChunkService.RetrievalTest` | `AskService.run` (ask_service.go:195), `SearchBotHandler.RetrievalTest`, `runMindMap`, permission/refusal tests |
| `DatasetService.SearchDatasets` | `SearchDataset`, `DatasetsHandler.SearchDatasets`, `mcpRetrieval`, unit/integration tests |
| `nlpRequestFromRetrieval` (k → weight, no-embedding) | `NLPRetrievalAdapter.Search`, 5 tests |
| `resolveSearchbotRetrievalParams` | `RetrievalTest` at chunk.go:425, 6 tests |

## Findings

| # | Severity | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|
| 1 | Medium | wp3_design.md:91-96, 280, 333; chunk.go:425, 484-512 | In RetrievalTest, `similarity_threshold`, `vector_similarity_weight` and `top_k` come from `search_config` through `resolveSearchbotRetrievalParams` at chunk.go:425, **after** the `:275` branch point. The hoist (step 3) lists only rerank id, candidates and `meta_data_filter`, and "everything after the branch point is skipped". | U6: call `resolveSearchbotRetrievalParams(req, searchConfig)` before the branch and map its three outputs. P9: add a cell with saved weight/threshold/top_k and omitted request fields (config values sent), plus one with request fields set (request wins). Mutant: "resolver skipped → seam defaults 0.3 / 1024 / 0.2". | VERIFIED |
| 2 | Low | wp3_design.md:93-96 | In SearchDatasets the search_id block also resolves `similarity_threshold`, `vector_similarity_weight`, `top_k` (clamped 1..2048) and `cross_languages` (search.go ~:179-205). The step-3 list leaves them out. U7's "resolved values" covers them only implicitly. | Name them in step 3 and in P10 (one saved-numeric cell). | VERIFIED |
| 3 | Low | wp3_design.md:332 (P8) | The P8 cells for 0.995 and 1 kill a mutant that drops the refusal or changes the threshold upward. No cell at exactly k = 0.99, so a mutant `>= 0.99` survives. | Add k = 0.99 → served with weight 0.01. | VERIFIED |

### Records

**UNIT:** U6 / P9 (R-1 residual)
**VERDICT:** FAIL (Medium)
**REASON:** The branch position is right, but three saved-config fields are resolved after it, so the fork branch would send the seam defaults instead of the search app's saved values. Example: saved weight 0.7 and top_k 200 with the request fields omitted → the seam uses 0.3 / 1024.
**EVIDENCE:** chunk.go:240-272 (search_id block: rerank, candidates, filter, chat_id only); chunk.go:425 `similarityThreshold, vectorSimilarityWeight, topK := resolveSearchbotRetrievalParams(req, searchConfig)`; wp3_design.md:91-104, 280, 333.
**SCOPE:** U6 row, §2 hoist step 3, P9 row. No other unit.

**UNIT:** U7 / P10 (R-2 completeness)
**VERDICT:** PASS with a wording fix (Low)
**REASON:** The block at search.go:154-216 resolves the numeric fields itself, so the hoist is correct in behaviour. The design's list of resolved values is incomplete.
**EVIDENCE:** search.go ~:179-205 (`searchConfig["similarity_threshold"]`, `["vector_similarity_weight"]`, `["top_k"]` with the clamp, `["cross_languages"]`); wp3_design.md:93-96, 334.
**SCOPE:** §2 step 3 text, P10 row.

**UNIT:** U6/U7 branch ordering (R-1, R-2)
**VERDICT:** PASS
**REASON:** Access checks (CheckResource + kb load, chunk.go:185-207; search.go:117-140) come before the guard. v2 classifies there, so mixed and workers-off sets are refused before any further read. On ForkAll it skips the embedding agreement (chunk.go:215-224 / search.go:147), runs the search_id block (a DB read via `GetDetail`, no model built), and branches before chat-model construction (chunk.go:275+) and embedding. U3 has no SearchID field (wp3_design.md:264), and G10 records that search_id is never forwarded. P9 and P10 each cover search_id without a meta filter (served) and with one (named refusal).
**EVIDENCE:** wp3_design.md:87-105, 264, 280-281, 333-334, 418-419.
**SCOPE:** none.

**UNIT:** U3/U5 / P8 (C-2)
**VERDICT:** PASS (Low pin gap, finding 3)
**REASON:** v2 refuses `lexical_only` on exactly `k > 0.99`, the condition that sets `EmbeddingModel = nil` at retrieval_nlp.go:408-410. The P8 cells at 0.995 and 1 kill a drop-the-refusal mutant (bm25 served through the dense path). G9 sits under "Gaps (binding on the next step)".
**EVIDENCE:** retrieval_nlp.go:408; wp3_design.md:199-201, 332, 398, 414-417.
**SCOPE:** P8 row (add a k = 0.99 cell).

## Verified clean: other r1 findings

| r1 id | Folded as proposed | v2 line |
|---|---|---|
| C-1 (alias of R-1/R-2) | partly, see finding 1 | 87-105, 280-281 |
| R-3 mixed Ask error | yes | 280, 339 |
| R-4 setter ownership / dependencies | yes | 278-282, 289-291 |
| R-5 payload value domain, real-adapter pin | yes | 275-277, 331 |
| R-6 dify range check above the branch | yes | 85, 282, 335 |
| R-7 empty identity / deadline prelude | yes | 262, 336 |
| R-8 nil weight, navigation, dify cell | yes | 200, 310, 320-322, 332 |
| C-3 navigation any-profile check | yes | 239-242, 279, 320-322 |
| C-4 `knn_num_candidates` | yes | 202, 264, 281, 334 |
| C-5 reachable typed-entry errors | yes | 330 |
| C-6 parent fixture/spy; P4d removed | yes | 301-303, 310 |
| C-7 independent key-map gate | yes | 262, 328 |

## Tests touched

None. This is a design review; no tests were run.

## Remaining risk

- **Finding 1:** a defect introduced by v2's hoist. Implemented as written, it would regress the current Go entry, which honours saved weight, threshold and top_k for search_id on RetrievalTest. Fix it before U6 starts.
- **Findings 2-3:** wording and pin gaps in v2, with no behaviour change when implemented sensibly.
- **Pre-existing:** G2/G10 (search_id resolution follows the Go entry, not the fork's full config merge) and G9 (lexical-only mode refused until the seam has a no-embedding frame). Both are recorded as binding gaps.
- **Pre-existing:** pins and mutants are design requirements. Kill status is shown only when U9 runs.

## Verdict

SHIP WITH FIXES. Apply findings 1-3 to the design text (U6 row, §2 step 3, P8/P9/P10). No round 3 is needed. The fix is
mechanical and the implementer verifies it in U6.
