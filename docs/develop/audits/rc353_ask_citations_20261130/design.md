# RC-353 design r3: Ask final citations (lab Go)

Date 2026-11-30. Base `spike/go-qdrant-rc1` at `0b5d92766`. Runtime: Go `c9522190`.

## Hard facts (verified this session)

- Runtime: `probe.py` (this directory, `out/probe.log`): Ask over TCM through a throwaway search app, stub reply = a
  verbatim sentence of a retrieved TCM chunk. The final answer has no `[ID:n]`; the reference has 12 chunks and 26
  `doc_aggs` (all retrieved docs).
- `internal/server/api/server.go:323` builds `NewAskService(chunkService, nil, 0, 0)`; nothing sets an embedder, so
  `AskService.run` skips citations (`ask_service.go:285-290`). Consumers: `handler/search.go:398`
  (`/searches/:id/completions`), `handler/searchbot.go:323`.
- Fork `async_ask` (`ragflow_p1/api/db/services/dialog_service.py:5089-5258`):
  - embedder: the datasets' shared embedding model (`_resolve_shared_kb_model_config`, owner tenant `kbs[0].tenant_id`;
    mixed models raise); none found raises `LookupError` before anything streams;
  - `kb_prompt(..., return_chunks=True)` returns `prompt_chunks`, the chunks that fit the budget;
  - `decorate_answer`: `_hydrate_chunk_vectors(retriever, kbinfos.chunks, tenant_ids, kb_ids)`, then
    `insert_citations(answer, [citation_text_for_chunk(ck) for ck in prompt_chunks], [ck.vector ...], embd_mdl,
    tkweight=0.7, vtweight=0.3)` unconditionally (no marker pre-check);
  - reference: `chunks` = `prompt_chunks`; `doc_aggs` = the aggs of cited docs, all aggs when none is cited.
- Fork `insert_citations` (`rag/nlp/search.py:1854-1945`) scores with `qryr.hybrid_similarity` (token + vector);
  `hybrid_similarity` (`rag/nlp/query.py:173-181`) returns the token similarity alone when the vector similarities
  sum to 0. Chunk tokens: `rag_tokenizer.tokenize(qryr.rmWWW(citation_text)).split()`; same for answer pieces.
  Chunk vectors whose dim differs from the answer encoding become zeros.
- Go `InsertCitations` (`internal/service/citation.go:68-103`) is cosine-only (`cosineSimMatrix` → `findCitations`),
  swallows an encode error without a log. `findCitations` matches the fork loop (0.63, ×0.8 while > 0.3, `> max*0.99`,
  cap 4). Callers: `ask_service.go:288`, `chat_pipeline.go:3139` (`decorateAnswer`), tests in `citation_test.go`.
- Go has a fork-faithful hybrid: `nlp.HybridSimilarity` / `nlp.TokenSimilarity` (`internal/service/nlp/reranker.go:271-330`),
  token-only when all vector similarities are 0. (`QueryBuilder.HybridSimilarity` in `query_builder.go:674` is a
  zero placeholder: not usable.)
- Fork chat (`dialog_service.py:3681-3692`) passes `tkweight = 1 - dialog.vector_similarity_weight`,
  `vtweight = dialog.vector_similarity_weight` and `dialog.kb_ids` to hydration. Go chat (`chat_pipeline.go:3117`)
  passes `nil` kbIDs to `HydrateChunkVectors`; on the lab engine the router answers a dataset-index search without
  `KbIDs` with `ErrSearchWithoutDatasets` (`engine/fork_qdrant_router.go:257-263`), so Go chat hydration is dead in
  the lab; and Go chat scores cosine-only.
- `KbPrompt` (`kb_prompt.go:69-88`) silently drops the chunks past the budget, but Ask's reference and marker numbers
  index all retrieved chunks (`ChunksFormat(chunks)`).
- Lab engine for fork-profile datasets (all three test datasets, TCM included): the bounded `DocEngine.Search`
  (`engine/qdrant/docengine.go:351-386`) accepts only a lone `doc_id` filter and refuses `_vec` projections, so
  `HydrateChunkVectors` gets no vectors there. The fork text collection stores the vector as named vector `dense`
  (2048, cosine; `ragflow_18ae…` in qdrant-go), not `q_2048_vec`. Retrieved fork chunks carry no `vector`.
- TCM / music / Psychology: tenant `18ae…`, embedding `jinaai/jina-embeddings-v4@default@HuggingFace`
  (Psychology names its tenant model id). Whether Go's `ModelFactory.NewEmbeddingModel` resolves it for this tenant
  is unverified (checked at runtime by U2's acceptance).

## r2 changes (sol r1, `review_r1_sol.md`, every finding verified at its file:line)

F1 → U3 drops the chat `dim > 0` gate. F2 → U1 ports the fork splitter. F3 → U1 names `qb`/language and a nil-`qb`
failure state. F4 → U1 migrates both call sites (one buildable commit). F6 → U2 ports the fork resolver. F8, F11, F12,
F13 → U2. F9 → U3 threads kbIDs and mirrors the fork's engine skip. F10 → acceptance probe. F5, F7 → registered (out of
scope).

## Units

### U1 — citation core (`internal/service/citation.go`, both call sites)

- `InsertCitations(ctx, answer, chunks, citationTexts, embedder, chunkVectors, tkweight, vtweight)`. Per answer piece,
  `nlp.HybridSimilarity(pieceVec, chunkVecs, pieceTokens, chunkTokens, tkweight, vtweight, qb, "")` with
  `qb = nlp.GetQueryBuilder()`; tokens = `strings.Fields(tokenizer.Tokenize(qb.RmWWW(text)))` (fork
  `rag_tokenizer.tokenize(qryr.rmWWW(t)).split()`; on Infinity `tokenizer.Tokenize` returns its input unchanged,
  `tokenizer.go:565`, a recorded difference). `findCitations` stays (matches the fork loop).
- Citation text (`citationTexts[i]`, built by the caller from the raw chunk map): fork `citation_text_for_chunk`
  (`reference_payload.py:167-175`): first non-empty of `content_with_weight`, `content`, `vision_expansion` through
  `strip_markup`, else `content_ltks`. Page text, not `cited_content_with_weight`.
- `strip_markup` Go port (`common/string_utils.py:42-…`, element sets, entity unescape, whitespace collapse) next to
  the citation code; golden table = inputs run through the fork function with recorded outputs (vendor copy
  `vision_sidecar/vendor/common/string_utils.py`, run with `python3 -B -I`).
- Splitter port (F2): `splitAnswer` / piece fix-up / `applyCitations` follow `search.py:1858-1897,1925-1945` exactly:
  the fork regex `([^\|][；。？!！،؛؟۔\n]|[a-z؀-ۿ][.?;!،؛؟][ \n])` (Arabic comma U+060C / full stop U+06D4,
  not ASCII), anchored match for the fix-up (`re.match`), the separator's first char moved to the previous piece, min
  length 5 characters untrimmed (`len(t) < 5` on runes), marker ` [ID:c]` appended after the piece, each chunk once.
  Pins: expected outputs recorded from the fork function for EN, CJK (`你好世界。这是一个测试。`), comma, decimal,
  Arabic, fenced code, an answer already containing `[ID:0]`.
- Dim mismatch: a chunk vector whose length differs from the piece encoding becomes zeros (fork 1902-1911); no chunk
  vector at all is the same case. Encode error or empty encoding → Warn with the error, answer unchanged.
- Failure states: `qb == nil` (or its term-weight dealer nil, so `TokenSimilarity` would be 0 silently) → Warn
  `citation scoring unavailable`, answer unchanged; pin it.
- Call sites in the same commit: Ask passes 0.7/0.3 (U2 completes Ask); chat passes `1-vsw`/`vsw` (U3).
- Behaviour change, documented in the register entry: at 0.7/0.3 a pure vector match scores ≤ 0.3, below the last
  threshold, so a citation with no token overlap no longer appears on ES/Infinity Ask (fork-faithful).
- Existing fixtures (`citation_test.go:242-335`) rewritten with real chunk text; pins: token-only cite with all-zero
  vectors; a fixture where the weights flip the winner; a dimension-mismatched vector that would otherwise win; nil
  `qb`; encode error.

### U2 — Ask finalisation (`ask_service.go`, `kb_prompt.go`, `server.go`)

- Resolver injected into `AskService` (`func(ctx, datasetIDs) (Embedder, tenantIDs []string, err error)`), built in
  `server.go`, port of `_resolve_shared_kb_model_config` (`dialog_service.py:604-617`) as `async_ask` uses it
  (`:5104-5128`):
  - no KB rows: datasetIDs empty → `**ERROR**: No KB selected`; non-empty → `**ERROR**: The selected KB is not valid`
    (fork yields these as a final answer; Go: one error delta with that text);
  - distinct non-empty `tenant_embd_id` > 1 → `**ERROR**: Knowledge bases use different embedding models.`; exactly 1
    → resolve that tenant model id for owner tenant `kbs[0].TenantID`;
  - else distinct non-empty `embd_id` > 1 → same error; 1 → resolve by name;
  - none, or lookup failure → `Embedding model not found for async_ask` error delta.
  - `tenantIDs` = distinct `kb.TenantID` in request order.
  Runs before the LLM call. A nil resolver (unit tests) keeps today's no-citation output. One pin per case.
- Prompt chunks: `KbPromptKept(chunks, budget) (string, int)`; `KbPrompt` wraps it. Raw maps and `SourcedChunk`s come
  from ONE nil-filtered slice so index k is the same chunk in both (F12).
- Hydration (fork `_hydrate_chunk_vectors`, `dialog_service.py:276-316`): only when some kept chunk carries a
  non-empty `vector` (dim from it; no probe encode); skip on engine types infinity / oceanbase / serenedb; pass
  `datasetIDs`. Errors logged, not fatal. Fork-profile chunks carry no vector, so Ask over them skips the fetch (no
  refused-search Warn) and scores on the token term until U4.
- `InsertCitations(visible, kept, citationTexts, embedder, vectors, 0.7, 0.3)` unconditionally (fork).
- Reference: `chunks` = `ChunksFormat(kept)`; `doc_aggs` = entries of `result.DocAggs` whose `doc_id` is a cited
  chunk's doc; when that list is empty (none cited, or cited docs absent from aggs) → all `DocAggs` (F8).
- Final answer: append the API-key hint when the decorated answer contains `invalid key` / `invalid api`
  case-insensitively (fork `:5233`).
- Pins: each resolver case; verbatim-sentence answer over 2 chunks → `[ID:k]` on the quoted chunk; budget keeps 1 of
  2 where the dropped chunk is the one the answer quotes → no marker, reference 1 chunk; doc_aggs matched / none cited
  / cited-but-unmatched; nil map in the retrieval chunks keeps index alignment; hint appended; nil resolver unchanged.

### U3 — chat call site (`chat_pipeline.go`)

- `decorateAnswer` gets the chat's dataset ids (thread through its two callers `:1422`, `:1465` and tests) and passes
  them to `HydrateChunkVectors`; skip hydration on infinity / oceanbase / serenedb (fork `:285`).
- Remove the `dim > 0` gate (`:3128-3141`): call `InsertCitations` whenever `embModel != nil` and the answer has no
  markers; vectors missing or mis-sized become zeros inside U1 (fork). Keep the existing agentic probe-encode for the
  hydration dim.
- Weights `1 - vsw` / `vsw` from the chat's `vector_similarity_weight`.
- Lab reach: fork-profile chats are refused before this pipeline (`chat_pipeline.go:282-297`), so U3 affects
  upstream-kind datasets and non-lab engines only.
- Pins: chunks with no `vector` key + failing hydrator → a verbatim sentence is still cited (F1; a sized zero fixture
  does not bite); fake engine records `KbIDs`; a fixture where `vsw` flips the winner.
- Register: new RC entry (chat scored cosine-only; chat hydration dead on the lab engine; chat skipped citations when
  no chunk had a vector).

### U4 — fork-profile vector read (separate design after merge)

Bounded engine id-filtered read of the `dense` vector (`q_<dim>_vec` → `dense`) for fork-profile chunks, and the
retrieval/forkquery chunk carrying a `vector` placeholder so hydration triggers. Own design, sol review, one astra
diff pass. RC-353 stays open for vector parity until then.

## Order

U1+U2+U3 are one implementation unit (one commit must build: U1's signature reaches both callers). Then code review
(sol), merge, deploy, U4 design.

## Acceptance (runtime, after deploy)

1. `probe.py` v2: first Ask (stub reply `x`) records the final's reference chunks; the stub reply is then a sentence
   of reference chunk 0's content; second Ask (same question) → final has `[ID:n]`, reference chunk n contains the
   sentence, `doc_aggs` contains its doc. TCM (fork-profile, token term). Upstream-kind throwaway dataset if feasible
   (`?dataset_kind=upstream`, tiny txt) — otherwise recorded as not exercised.
2. RC-350 smoke re-run (`audits/rc350_deploy_20261130/smoke.py`): 26/26.
3. Logs: no `byte drift|traceback|panic`; no Warn from the Ask resolver on TCM.

## Out of scope (registered)

- F7: fork `kb_prompt` drops navigation chunks, dedupes, caps 2 per doc, trims oversized chunks (`generator.py:677-740`);
  Go `KbPrompt` is a budget prefix, so citable/referenced chunks still differ. New RC entry.
- F5: fork falls back to token-only when cosines SUM to 0; Go when all are 0 (also reaches `RerankStandard`). New RC
  entry.
- Ask prompt budget vs fork `derive_prompt_budget`; `_normalize_markdown_structure` (RC-355).

## r3 amendments (sol r2, `review_r2_sol.md`; binding over r2 where they differ; unreviewed: review cap reached, the code review checks them)

- N1 (verified in the fork: `search()` keeps `retrieval_vector_field = None`, `search.py:1716,1848`; ranked chunks take
  that column, `:392,:1165`, so they carry `vector: []`; `_hydrate_chunk_vectors` returns at dim 0; chat and Ask
  share `retrieval()`): the fork's Ask and chat citations score on the token term only. Reference by dataset kind:
  - fork-profile chunks carry no `vector` → no fetch, zero vectors, token term only (= prod output);
  - upstream-kind chunks carry a vector (`nlp/retrieval.go:410-415`) → hydrate + blend (upstream's intent).
  U4 is dropped from RC-353 (RC-353 closes on the token-term probe). The fork's dead hydration is registered as a new
  prod candidate (operator decides; changing it would move prod citations).
- Embedder only when needed (advisor): the resolver's DB checks (no KB, mixed `tenant_embd_id` / `embd_id`) run before
  retrieval (N6); the model itself is instantiated only when some kept chunk carries a non-empty `vector`. With none,
  `InsertCitations` runs with zero vectors and no encode (token term only; nil embedder allowed in that case). A model
  lookup/encode failure then → Warn + token-only, not an error (recorded divergence: the fork raises
  `LookupError`; on the fork-profile path its encode result cannot change the score).
- N6: error texts are sent WITHOUT the `**ERROR**: ` prefix (`sseError` adds it, `handler/searchbot.go:508-514`); pin
  the wire frame. The no-KB case stays (service-level), though both HTTP entry points reject empty lists earlier.
- N8: hydration dim = the embedder's encoding dim (one probe encode, or the piece encoding), never the first kept
  chunk's vector length (parent placeholders are 1024 wide, `nlp/retrieval.go:1142,1222`). Register the dead
  `RetrievalTest` hydrator (reads `id`, chunks carry `chunk_id`, `chunk/chunk.go:604` vs `nlp/retrieval.go:326`).
- N3: Ask's embedder may differ from RetrievalTest's own binding (`chunk/chunk.go:231-239`, base names only) on
  datasets mixing a tenant model id and a legacy name; recorded divergence (result: dim mismatch → token-only).
- N2 / N4: the scorer is injected, not read from globals: `InsertCitations` takes a `citationScorer` (qb + tokenize
  func) built by the caller from `nlp.GetQueryBuilder()` and `tokenizer.Tokenize`. Failure states, each pinned: nil
  qb or nil term-weight dealer → Warn `citation scoring unavailable`, answer unchanged; `Tokenize` error → same.
  Unit pins fill the seam with a deterministic tokenizer and a term-weight dealer built in-test (prove wiring only).
  Real-token parity: one golden recorded from the fork's `insert_citations` with zero vectors (vendor copy, `python3
  -B -I`, at the tier where the tokenizer dictionaries exist: integration or manual; name the tier in the pin).
- N5: adopt the fork's rebuilt text unconditionally (also when nothing is cited, e.g. the `\n` after a fenced block)
  in Ask; chat keeps its current adopt-if-cited rule (registered, chat-wide change outside RC-353).
- N7: the probe quotes the first kept chunk that has a long sentence unique among the kept chunks.
- Acceptance 1 upstream-kind case is REQUIRED: a throwaway upstream-kind dataset (`?dataset_kind=upstream`, one tiny
  txt, real parse/encode), one Ask and one stub chat turn on it, each with `[ID:n]` on the quoted chunk. Log check
  adds: no `citation scoring unavailable` Warn.
- Registered (new RC entries, this session): fork dead hydration (N1), F5 sum-vs-all zero fallback, F7 kb_prompt
  parity, N3, N5 chat, N8 dead RetrievalTest hydrator, U3 chat defects.
