# Review r1 of s3b_audit.md (r0) — codex-code-reviewer, TIER complex

Reviewer: codex gpt-6-astra (profile: default). Raw output: /tmp/claude-1000/s3b_rev/codex_s3b_r1_2432b9fa.out (exit 0, about 101k tokens).
Every Codex finding below was re-checked against the code by the invoking reviewer agent, which added findings 3-5 from its own pass.
Scope: `docs/develop/audits/vision_critical_path_20261018/s3b_audit.md` (untracked) at `3234e5d22`. Codex left the tree untouched (`git status --short` unchanged apart from this file).

## Impact checked

CodeGraph is initialized. `codegraph callers` was run (reviewer agent and Codex; Codex also ran impact/callees/node):
- `checkScroll` (shapes.go:737): `serveScroll` (gateway.go:419) and the test `shapeOf` (gateway_test.go:501). `parseFilter`: `checkFilter`, `checkVisualGraphFilter`. `checkFilter`: `checkHybrid`, `checkDenseOnly`, `checkMaxSim`, `checkVisionSparse`, `checkScroll`. `stringList` is also called by `checkFilter` itself (not listed in §1; this does not matter). `serveObject`: `ServeHTTP` (gateway.go:110). `restartChain`: `serveScroll`. `checkPoints`: `serveChecked`, `serveNeighbours`. `ForkObjectInventory` readers: `serveObject`, `EnginePurger.PurgeDocument`. All of these match §1.
- Python: `PageChunks.prefetch` has the caller **`PageChunks.get`** (section_evidence.py:107), which the audit does not list (finding 4). CodeGraph misses `doc.pages.prefetch` at :239/:304/:420 (method value), which source reading confirms. `_hydrate_chunk_vectors`: `decorate_answer` inside `async_chat` (dialog_service.py:3259 → :3351) and inside `async_ask` (:4738; not on the chat route). `retrieve_vision_vectors`: `_ground_page_candidates` only. `_hydrate_group_members`: `async_chat` and tests. CodeGraph misses the `_hydrate_chunk_vectors → fetch_chunk_vectors` edge; the call is explicit at dialog_service.py:261.
- A data-store call-site sweep of vision_pipeline.py, section_evidence.py and search.py maps every hit to an R-row or an off-path reason. `_knn_scores` (search.py:1740) is ES-only (the Qdrant branch is at :2565). `chunk_list` is R20. `all_tags`/`tag_query` have no row (finding 5). `sql` is R19. follow_up.py, conversation_service.py and generator.py make no direct store call; generator.py only reaches R17 S26.

## Findings

| # | Severity | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|
| 1 | Medium | s3b_audit.md:92, :122 | R11's trigger is wrong. `retrieval_by_children` builds the parent with `"vector": []` and copies only a child's `*_vec` key (search.py:2978-2986). Ranked chunks carry no `*_vec` key, and on Qdrant their `vector` is `[]`: `retrieval_vector_field` is None (:1477) and the main reads send `with_vector false`. So `dim` stays 0 and `_hydrate_chunk_vectors` returns at dialog_service.py:239-245. On top of that, the call sits behind `elif embd_mdl and not answer_self_cited` (:3348), after the structured-attribution and multimodal-fallback branches. A4b is therefore not "data-gated (needs `mom_id` parents)"; it is likely unreachable on the Qdrant answer path. The wire shape the audit gives for the case where it does run is correct. | Restate R11/A4b's gate. Record it as unreachable on Qdrant unless a chunk can carry a vector, and give the reason for the admit-or-record decision. | VERIFIED |
| 2 | Low (Codex: Medium) | s3b_audit.md:52-54 | "every family below filters on delegated `kb_id`, so its answers pass the kb check by construction" is false for the by-id families. That covers A4 and A6 in §3 and the admitted S25/S26, which carry ids and no kb filter. Their answers go through `checkPoints` (`serveNeighbours` gateway.go:385; `serveChecked`), which the classifier does not replay, so "ADMIT" for them means only that the request is admitted. No live failure is predicted: the ids come from delegated chunks. | Word it as request admission only. §6 pins for A4/A6 (if admitted) and the by-id families need a cell for the response check. | VERIFIED |
| 3 | Low | s3b_audit.md:119 (A1c row) | A1c is attributed to the `limit=total` re-query, but continuations follow the first query too. The filter-only search path calls `_scroll_points` (qdrant_conn.py:1501, :788-789), which exhausts every page whatever `limit` is; `limit` is sliced in memory (:1531). The store log shows the pattern f,c,f,c (first page, continuation, identical first page, continuation) in 20 TCM body chains, e.g. `sinusitis_a`. One body's first page appears three times in a turn; the audit does not explain that repeat. | Restate A1c. Pins need a continuation after the first page and another after the restart. | VERIFIED |
| 4 | Low | s3b_audit.md:93-94 | The R12/R13 caller list omits the lazy `PageChunks.get` → `prefetch([page])` (section_evidence.py:107-111): any later page the walk needs sends a one-page A1. It is the same family (1-302 values recorded), so no verdict changes, but the reader inventory is incomplete. | Add `get` as a caller. Keep a one-value `page_num_int` cell in the pin table. | VERIFIED |
| 5 | Low | s3b_audit.md:80-104 | The tag readers have no §2 row. `label_question` (rag/app/tag.py:123-143) runs as an argument of every `retriever.retrieval` call (dialog_service.py:1562, :1597, :1633, :1858) and reaches `all_tags_in_portion`/`tag_query` (search.py:2825-2860) when a KB has `tag_kb_ids`. Go refuses that before any read (chat_fork.go:344), so no verdict changes; this is a completeness gap only. | Add a "Go-refused (RefuseTagKBs)" row. | VERIFIED |

## Verified clean

- Counts: families_tcm.txt sums to 2,246 and families_music.txt to 112. The TCM store has 4,565 rows: 2,246 Qdrant requests and 2,319 object reads over 1,473 keys, with 20 404s over 12 keys (insomnia_acupoints 4, low_back_followup 8, its non-stream repeat 8). worker_stderr.log has 20 lines of `skipped image load failure`, which confirms the F2 "fork degrades per image" claim.
- A1/A1c/A2: all `limit 256`, one kb_id, non-negative ints, up to 302 page values, all on the TCM text collection. `checkScroll` sends them to `documentScrollLeaf`, and `parseFilter` refuses the scalar `doc_id` clause (`filter`). The S33 control replays as S21, S21, filter.
- A4/R6: the gate is right (non-region scope, `image_width`/`image_height` > 0, query multivector; search.py:808-815). A vision `POST /points` gets `RefusalRoute` without the visual graph and `RefusalWithVector` from `checkNeighbourFetch` with it.
- A6/R16: `with_vector false`, admitted as S25 only with `VisualGraph` (gateway.go:208-222).
- A5: `serveObject` refuses an inventory miss (gateway.go:719-721). An inventory hit with a storage miss is `backendFailure` instead.
- R2/R8/R10: requests admitted (S16/S18/S22/S17).
- Swallowing: `_retry` catches only `Exception`; `thread_pool_exec` passes a BaseException through the executor future. The worker maps `GatewayRefused` to `refused` and retires (canonical_answer.py:349-350). The other vendored `except BaseException` sites re-raise (vision_retrieval_model.py:1025) or are off-path (channels, user_api, graphrag). The visual_graph.py gathers treat non-Exception results as control flow. §0's list of these sites is incomplete, but its conclusion holds.
- Scroll-chain pressure: filter-only scrolls always run to the end, and `settleChain` forgets finished chains, so `maxChains=64` (registry.go:87) is not at risk from A1.
- Response size: the largest recorded response is 11.8 MB, under the 64 MiB relay cap (gateway.go:61, :299).

## Tests touched

None. `s3b/zz_s3b_classify_test.go` is a scratch overlay, not in the package.

## Verdict

ACCEPT WITH CHANGES. No reader on the live path is missing, and every verdict holds. Fix findings 1-5 in the text before the design step uses the audit; finding 1 changes the admit-or-record decision for A4b.
