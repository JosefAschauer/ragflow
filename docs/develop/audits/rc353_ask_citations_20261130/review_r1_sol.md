Reviewer: codex gpt-6.2-sol (profile: default), merged with in-model checks. Every Codex finding below was re-opened at its file:line. Codex exit 0. `git status` shows the tree unchanged (untracked files only, as before).

# RC-353 design r1 review (docs/develop/audits/rc353_ask_citations_20261130/design.md @ 0b5d92766)

## Impact checked
Tool: the `codegraph callers` CLI, run by me and by Codex (Codex also ran impact/node). I did not use Serena. No method-value or callback use of these symbols turned up; the only function values involved are the resolver U2 plans to add.
- InsertCitations (citation.go:68): 2 production callers, ask_service.go:288 (run) and chat_pipeline.go:3139 (decorateAnswer); 5 tests (citation_test.go:300-335).
- InsertCitationsWithVectors (citation.go:84): 1 production caller (InsertCitations:79); 2 tests (citation_test.go:247, 264).
- KbPrompt (kb_prompt.go:69): 1 production caller (ask_service.go:216); 7 tests (kb_prompt_test.go).
- HydrateChunkVectors (chat_pipeline.go:2907): 1 production caller (decorateAnswer:3117); 2 tests.
- NewAskService (ask_service.go:122): 1 production caller (server.go:323, startServer); 18 tests (ask_service_test.go, ask_service_fork_test.go, handler/searchbot_fork_test.go, the search handler fork test).
- nlp.HybridSimilarity (reranker.go:271): production caller RerankStandard (reranker.go:260); 4 tests. QueryBuilder.HybridSimilarity (query_builder.go:674) is a separate zero placeholder that only its own test calls.
- decorateAnswer (chat_pipeline.go:3050): 2 production calls (1422, 1465) and about 10 tests. U3 must change its signature (see F9).

Hard facts checked against code; all hold: server.go:323 nil embedder; ask_service.go:285-290 gate; router :257-263 ErrSearchWithoutDatasets; docengine.go:351-386 refuses the `_vec` projection, and its filter must be a lone doc_id; chat :3117 passes nil kbIDs; reranker.go:271-330 is token-only when all vector similarities are zero; query_builder.go:674 placeholder; fork tkweight/vtweight 0.7/0.3 (Ask) and 1-vsw/vsw (chat).

## Findings

F1. UNIT U3 (and the U4 claim at design:101-103). VERDICT BLOCKER. VERIFIED.
REASON: Go chat scores only when `dim := firstChunkVectorDim(chunksRaw); if dim > 0`. When no chunk carries a vector, which is the lab shape (no `vector` key) and also the case where hydration fails or returns no hits, InsertCitations is never called. The design's claim that chat cites "on the token term alone" until U4 is false while this gate stands. The fork takes the dimension from the answer encoding (`query_dim`, search.py ~1903) and zero-fills every chunk vector that does not match it.
EVIDENCE: chat_pipeline.go:3128-3141; fork rag/nlp/search.py:1902-1911.
SCOPE: U3 removes the `dim > 0` gate and builds chunkVectors without a precomputed dimension, so U1 zero-fills them to the sentence dimension. The U3 pin must use chunks with NO `vector` key plus a hydrator that fails or misses. A zero-filled, sized fixture passes even with the gate in place.

F2. UNIT U1. VERDICT MAJOR. VERIFIED from code; the splitter outputs are emulated in Python (Go was not executed). Pre-existing; U2 is the first change that exposes it on Ask.
REASON: The design keeps splitAnswer/applyCitations as they are, but they are not fork-faithful:
(a) In the regex's first alternative, Go has ASCII `,` and `.` where the fork has U+060C and U+06D4 (byte dump: citation.go:29 vs search.py:1887). Go therefore splits on every comma and period.
(b) Go keeps the separator inside the piece and re-attaches it with `MatchString` (matches anywhere). The fork splits the separator out and re-attaches it with `re.match` (anchored at the start).
(c) The minimum-length check counts trimmed bytes (`len(strings.TrimSpace(t)) >= 5`) where the fork counts characters with no trim (`len(t) < 5`).
Emulation of the two splitters:
- "Hello world. This is a test." gives fork ['Hello world', '. ', 'This is a test.'] and Go ['Hello world. ', 'This is a test.']. The fork marker lands before the period, the Go marker after it.
- "你好世界。这是一个测试。" gives Go ['你好世界。这', '是一个测试。']: the marker lands inside a word.
- "In his life, a plague ..., and he wrote 3.5 books." is one fork piece and four Go pieces, so different text is scored.
The existing split tests (citation_test.go:129-175) assert only counts and UTF-8 validity. The design's pin "code block untouched (existing)" (citation_test.go:103) only checks the piece count.
EVIDENCE: citation.go:29, 31, 120-128, 137-151, 162-178; fork search.py:1866-1897.
SCOPE: In U1, port the fork's split, re-attach and length rules, and pin them against fork outputs recorded per input (EN, CJK, comma, decimal, Arabic, fenced code). Alternatively, register it as a separate RC and record that U1 delivers scoring parity only.

F3. UNIT U1. VERDICT MAJOR. VERIFIED.
REASON: The design does not say where the QueryBuilder `qb` and the `language` come from. `GetQueryBuilder()` is nil until `InitQueryBuilder` runs. `tokensToDict` returns an empty map when qb or termWeight is nil, so the token similarity is 0 with no error. The design's failure state ("tokenizer unavailable → Warn") cannot detect this. With all-zero vectors (fork-profile until U4), every Ask would then emit no markers and no log.
EVIDENCE: reranker.go:325-330 (tokensToDict nil guard); query_builder.go:102-106; nlp.NewQueryBuilder is marked deprecated (query_builder.go:108).
SCOPE: U1 names the source (the global `GetQueryBuilder()`), adds a failure state for nil qb or termWeight (Warn, answer returned unchanged), and adds one pin for that cell. Note also that `tokenizer.Tokenize` returns its input unchanged when engineType is "infinity" (tokenizer.go:565). The fork tokenizes regardless, so the U1 token path differs on Infinity. Record this.

F4. UNIT U1 (callers, tests, sequencing). VERDICT MAJOR. VERIFIED.
REASON: The new InsertCitations arity breaks both production callers and 5 tests unless U1 migrates them in the same commit. The design says "U1 → (U2, U3 in parallel; both call the new signature)", which leaves the tree unbuildable between units. The existing happy fixtures (citation_test.go:242-305) carry no chunk text and assert cosine-only winners. Under weights of 0.7/0.3 or 1-vsw/vsw the same fixtures pass for a different reason or flip, so they silently stop testing what they test now.
Behaviour change the design does not name: under 0.7/0.3 a pure vector match scores at most 0.3, which is below the loop's last threshold (0.63 × 0.8^n while > 0.3, so the last one is about 0.32). Ask and chat on ES/Infinity will stop citing sentences that share no tokens with a chunk. This is fork-faithful, but it should be stated.
EVIDENCE: citation.go:68-81, 249-273; ask_service.go:288; chat_pipeline.go:3139; citation_test.go:242-335.
SCOPE: U1 migrates both call sites mechanically (chat at weights 1-vsw/vsw, or a stated placeholder), rewrites the happy fixtures with real chunk text, and names the behaviour change in the design and the register entry.

F5. UNIT U1. VERDICT MINOR. VERIFIED. Pre-existing, in the shared helper.
REASON: The fork falls back to the token score when `np.sum(sims[0]) == 0`; Go requires every cosine to be 0. The two differ only when cosines cancel out (signed embeddings), which is rare. The helper is shared with RerankStandard, so a fix also reaches retrieval reranking.
EVIDENCE: fork query.py:173-181; reranker.go:285-297.
SCOPE: Register it, or fix it in U1 with a cancellation pin and a RerankStandard regression check. This is not required for RC-353.

F6. UNIT U2 (embedder resolver). VERDICT MAJOR. VERIFIED in code; runtime impact SUSPECTED.
REASON: The design copies the Go chat rules (EmbdID plus a base-name validator). Fork Ask uses `_resolve_shared_kb_model_config`:
- `tenant_embd_id` takes precedence: two distinct tenant_embd_ids raise even when they share a base model, and the fork resolves by id.
- It falls back to `embd_id` names only when no tenant_embd_id is set.
- It raises LookupError when nothing resolves.
The design itself notes that Psychology names its tenant model id. The design's failure list also misses the "EmbdID empty" cell: Go chat silently yields a nil model there, where the fork raises.
EVIDENCE: fork dialog_service.py:604-617 and 5114-5128; chat_pipeline.go:2219-2236; pipeline_params.go:146-166; entity/dataset.go:158-159 (TenantEmbdID exists).
SCOPE: Port the fork resolution order in the U2 resolver, with one pin each for: tenant_embd_id precedence, two distinct tenant_embd_ids with the same base, legacy name only, nothing set (error delta), and mixed models. Also add the fork's no-KB final (`**ERROR**: No KB selected` / `The selected KB is not valid`, with final and an empty reference) as its own cell, or state that Go keeps its current behaviour there.

F7. UNIT U2 (prompt chunks and reference). VERDICT MAJOR. VERIFIED. Pre-existing gap, not in the out-of-scope list.
REASON: The fork's `prompt_chunks` is not a budget prefix. Its `kb_prompt` removes navigation chunks, dedupes text and evidence, caps chunks per document (`max_chunks_per_doc=2`) and sentence-trims oversized chunks. Go KbPrompt is a pure prefix. `KbPromptKept` therefore fixes the alignment between markers and the reference for Go's own prompt, but the set of citable and referenced chunks still differs from the fork. The design's out-of-scope list names only the budget size.
EVIDENCE: fork rag/prompts/generator.py:677-740 (navigation, `_dedupe_prompt_chunks`, `max_chunks_per_doc`); kb_prompt.go:69-88.
SCOPE: Add "Ask prompt chunk selection (navigation, dedupe, per-document cap, trim)" to the out-of-scope register entry, or bring it into U2. Do not claim reference parity until then.

F8. UNIT U2 (doc_aggs). VERDICT MINOR. VERIFIED.
REASON: The fork falls back to all aggregations whenever the filtered list is empty. That includes a cited chunk whose document has no entry in doc_aggs. The design states the fallback only for "none cited".
EVIDENCE: fork dialog_service.py:5221-5224 (`if not recall_docs`); design.md:84-85.
SCOPE: Restate the rule as "filtered list empty → all", and add a pin for the cited-but-unmatched cell.

F9. UNIT U3 (scope and safety). VERDICT MINOR. VERIFIED.
REASON:
(a) decorateAnswer has no kbIDs parameter (chat_pipeline.go:3050-3067). U3 must add one and thread `kbIDStrings(kbs)` through both calls (1422, 1465) and about 10 decorateAnswer tests. The design does not say so.
(b) ES: kbIDs become a `kb_id` terms filter (elasticsearch/chunk.go:2221-2225), which is safe and matches the fork. Infinity: with nil kbIDs it reads the bare `ragflow_<tenant>` table, which holds no chunks; with kbIDs it reads the per-dataset tables (infinity/chunk.go:1114-1125). U3 therefore activates a vector read that the fork skips entirely on Infinity, OceanBase and SereneDB (fork dialog_service.py:285). Go has no equivalent skip. The outcome is likely harmless, but it is a change in behaviour.
(c) Chats over fork-profile datasets are refused before this pipeline (chat_pipeline.go:282-297), so U3 only affects upstream-kind lab datasets and non-lab engines. The new RC entry should say so.
SCOPE: Add the parameter threading to U3's scope. Either add the fork's engine skip or record the Infinity divergence. Correct the register wording.

F10. UNIT Acceptance 1. VERDICT MAJOR. VERIFIED.
REASON: probe.py takes the quoted sentence from a separate `/retrieval` call that returns 30 chunks. That sentence appears in none of the 12 reference chunks of the Ask request ("plague wiped" occurs only twice in out/ask_frames.json, both times in answer frames). A correct U1-U3 could therefore still fail the acceptance check "chunk n contains the quoted sentence".
EVIDENCE: probe.py:4, 49-60; out/ask_frames.json; design.md:7-8, 111-112.
SCOPE: Pick the sentence from a chunk the same Ask request kept. For example, run Ask once to capture its reference, then script the stub with a sentence from that reference, or pin the question and dataset so the top chunk is stable.

F11. UNIT U2 (runtime cost and logs on fork-profile). VERDICT MINOR. VERIFIED from code.
REASON: Until U4 lands, every Ask on fork-profile pays a one-word probe encode plus a FetchChunkVectors search, which the bounded engine refuses (filter `id`, `q_N_vec` projection; docengine.go:369-381). Each refusal logs a Warn (chat_pipeline.go:2948). Acceptance 3 checks only for "no Warn from embedder resolution", so these Warns are expected but unstated. The fork returns early when no chunk carries a vector (dialog_service.py:295-296): no probe and no fetch.
SCOPE: Either follow the fork (skip hydration when no chunk has a vector, so no probe), or keep the probe and state the expected Warn in Acceptance 3.

F12. UNIT U2. VERDICT MINOR. VERIFIED.
REASON: NewSourcedChunks skips nil maps (chunk_types.go:199-201), so `chunks[:kept]` and `raw[:kept]` and ExtractChunkVectors(result.Chunks) can misalign by index. The design hydrates `raw[:kept]` and scores `promptChunks = chunks[:kept]`.
SCOPE: Build promptChunks and their vectors from the same filtered raw slice.

F13. UNIT U2. VERDICT MINOR. VERIFIED.
REASON: Fork Ask appends the API-key hint when the completed answer contains "invalid key" or "invalid api" (case-insensitive; dialog_service.py:5233-5234). Go adds the hint only to driver errors, case-sensitively (ask_service.go:98-110). This is outside citations but inside the same decorate step.
SCOPE: Add it to U2 or register it.

Pins (Q4), cells missing or not biting. Each needs its own pin:
- U1: nil qb or termWeight (F3).
- U1: a dimension-mismatched vector whose participation would otherwise change the winner. A mismatch pin on a vector that already scores 0 does not bite.
- U1: citation-text source order (content_with_weight, content, vision_expansion, content_ltks) and strip_markup on an HTML table chunk.
- U1: splitter outputs against the fork (F2).
- U1: an answer that already carries [ID:n]. Ask runs unconditionally, so assert the fork's result.
- U2: the budget pin must make the excluded chunk the one that would win if scored.
- U2: doc_aggs in three cells: matched, none cited, cited-but-unmatched.
- U2: the resolver cells from F6.
- U3: a fixture where changing vector_similarity_weight flips the winner. Without it, hard-coding 0.7/0.3 in chat survives.
- U3: chunks with no `vector` key and a failing hydrator (F1).
- U3: a fake engine that records KbIDs shows the ids are forwarded, but it says nothing about ES or Infinity behaviour.

## Not raised
- U4 deferral: correct. The bounded engine refuses both the `id` filter and the `_vec` projection (docengine.go:369-381; retrieval.go:1394-1403).
- Fork weights: Ask 0.7/0.3 and chat 1-vsw/vsw are correct.
- findCitations: matches the fork's loop (0.63, ×0.8 while > 0.3, `> max*0.99`, cap 4).
- Visible answer: ForkVisibleAnswer is equivalent to the fork's _extract_visible_answer, so decorating after it matches the fork.
- citation_text_for_chunk and strip_markup: the design's summary matches the fork source (reference_payload.py:167-175, string_utils.py:42-76).

## Tests touched
None run; this is a read-only plan review.

## Verdict
DO NOT SHIP as written. Revise the design first:
- F1: U3 gate. Without this change, chat on the token term does not work at all.
- F2/F3: splitter parity, or an RC for it, and the qb source.
- F4: commit sequencing and fixture rewrite.
- F6: fork embedder resolution order.
- F7: record prompt-chunk selection as out of scope.
- F10: acceptance probe that uses Ask's own kept chunks.
The rest are MINOR scope or pin additions.
