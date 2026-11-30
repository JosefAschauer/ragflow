Reviewer: codex gpt-6.2-sol (profile: default; binary 0.172.0)
Scope: /home/jo/rf/ragflow_go-rc353, `git diff 5832f211f..HEAD` (production code be7f1acb5). Round 1 of 2.
Codex raw output: /tmp/claude-1000/-home-jo-rf-ragflow-go/15c62b21-a001-4645-a388-d5646d720fd2/scratchpad/codex_rc353.out
Tree after Codex: no tracked change; only untracked .codegraph/ and a new .serena/ (Serena project cache, not code).

## Impact checked
CodeGraph initialised in the worktree; Codex ran `codegraph callers|impact|node`; the main agent cross-checked the production call sites with grep (literals only).
- InsertCitations: AskService.insertCitations (ask_service.go:359), ChatPipelineService.decorateAnswer (chat_pipeline.go:3148); tests.
- splitAnswer, applyCitations: InsertCitations only; tests.
- KbPrompt: AskService.run (ask_service.go:254) only; tests.
- decorateAnswer: AsyncChat, both finalisers (streaming and non-streaming); tests.
- HydrateChunkVectors: decorateAnswer (chat_pipeline.go:3129), AskService.hydrateChunkVectors (ask_service.go:380); tests.
- NewAskService / NewAskEmbeddingResolver: api startServer (server.go:323); tests.
- AskService.run: StreamWithOptions, which SearchBotHandler.Ask, SearchHandler.Completion and AskService.Stream reach.

## Findings

| # | Severity | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|
| 1 | MAJOR, regression | internal/service/ask_service.go:170-178, internal/service/ask_embedding.go:141-150, internal/handler/searchbot.go:246-320 | `/searchbots/ask` runs the new resolver on request-supplied dataset IDs before any access check. The resolver is now the first DB read, and it leaks whether a foreign dataset exists and how its embedding is configured. | Run the `OperationUse` check per dataset before binding, either in the resolver or in the handler (the fork does this with `_accessible_kbs`, bot_api.py:330). Add a wire pin for an inaccessible dataset. | VERIFIED |
| 2 | MAJOR, regression (not the lab's engine) | internal/service/chat_pipeline.go:2926-2931; pin internal/service/ask_citation_test.go:386 | Deviation 6 copies the fork's premise that these engines carry vectors inline. Go retrieval does not: `src` has no `q_N_vec`, so GetFields drops it on Infinity, OceanBase and SereneDB, and the shaper writes a zero vector. The skip therefore removes the only vector source for chat and Ask on those engines. | Delete the engine skip. Hydration already fetches only signal-less chunks, so it is harmless where vectors are present. Replace `TestHydrateChunkVectorsEngineSkip`, which pins the defect. | VERIFIED that retrieval carries zero vectors; SUSPECTED that FetchChunkVectors works on OB/SereneDB |
| 3 | MINOR, pre-existing | internal/service/chat_pipeline.go:3117-3127 | Chat still takes the hydration dimension from the first chunk vector (deviation 9). A promoted parent carries a 1024-wide zero placeholder (nlp/retrieval.go:1142,1222), so with a model of another width chat requests the wrong `q_N_vec`. | Register it under "U3 chat defects" (design r3 l.189). Not required for RC-353. | VERIFIED |
| 4 | MINOR, regression (tiny) | internal/service/citation_text.go:90 | Go `html.UnescapeString` keeps the invalid code points that Python `html.unescape` drops (`&#11;`, `&#1;`..`&#8;`, `&#xE;`..`&#x1F;`, `&#xFDD0;`.., `&#xFFFE;`..). | Strip Python's `_invalid_codepoints` after unescaping. Add one golden. | VERIFIED |
| 5 | MINOR, test gap | internal/service/ask_citation_test.go:307-346; internal/service/chat_citation_test.go:59-65 | Two pins pass even if the guarded behaviour is removed. Neither Ask hydration nor the weights pin makes the winner depend on a vector: the verbatim token match wins either way, so a mutant that discards the vectors before scoring survives. The chat failing-fetch pin does not assert that the fetch was attempted. | Make one Ask case where only the hydrated vector picks the winner. Assert `len(eng.requests)==1` in the chat pin. | VERIFIED |
| 6 | MINOR, evidence | docs/develop/audits/rc353_ask_citations_20261130/impl/mutant_results.tsv | "53 mutants killed" does not reconcile with the TSV (detail below). | Correct the claim. Mark build or panic kills as such. | VERIFIED |

Detail for finding 1. kbDAO.GetByIDs (dao/kb.go:170) has no tenant filter. Before this diff, the first read of kb_ids was RetrievalTest's `CheckResource(OperationUse)` (chunk/chunk.go:192). The distinguishable outcomes are:
- nonexistent id: "The selected KB is not valid";
- a foreign id with no model: "Embedding model not found for async_ask";
- own KB plus a foreign KB on another model: "Knowledge bases use different embedding models.";
- a foreign id that binds: "retrieval failed".

The saved-search completion path already checks access first (search.go:321), so only `/searchbots/ask` is exposed.

Detail for finding 2. The evidence chain:
- retrieval.go:773-791: `src` does not include the vector column.
- retrieval.go:997: GetFields(src).
- infinity/chunk.go:2248, oceanbase/helpers.go:28 and serenedb/search.go:561 copy only the listed fields.
- retrieval.go:410-415: a missing column becomes zeroVector.

Before the diff, chat on these engines refilled vectors through FetchChunkVectors. After it, scoring is token-only. On Infinity the token term is weak as well, because `tokenizer.Tokenize` returns the text untokenized (tokenizer.go:565). The lab runs Qdrant (`GetType()=="qdrant"`, qdrant/docengine.go:73), which is not in the skip list, so lab runtime and the upstream-kind acceptance are unaffected. That is why this is MAJOR and not BLOCKER.

Detail for finding 6. The TSV holds 52 distinct IDs: M1-M51 plus M53. M52 is absent, and M53 is not in make_mutants.py. The first M33, M36 and M39 rows are KILLED with `fail=[]` (a build failure, not a test kill); their re-runs kill properly. M12 and two M39 rows die by panic.

## Answers to the brief

Q1, fork parity. All of the following match rag/nlp/search.py:1862-1945:
- splitAnswer: fence handling, unterminated fence, Python `re.split` with the separator captured, the first-character give-back via an anchored match, and the `len<5` rune filter.
- findCitations: 0.63 → 0.3 ×0.8, `>0.99·max`, `[:4]` in chunk order.
- applyCitations: markers after each piece, each chunk once.
- Weights: Ask uses 0.7/0.3 (dialog_service.py:5216); chat uses 1-vsw/vsw (3681-3692).

stripMarkup matches common/string_utils.py except for finding 4. The Unicode `\b` emulation and the `\s` class are correct. citationTextForChunk matches reference_payload.py:167-175; reading strings only (deviation 8) is acceptable, since no runtime chunk carries non-string text.

The Ask finalisation matches dialog_service.py:5209-5235:
- kept prefix for scoring and refs;
- doc_aggs narrowed to the cited docs, falling back to all;
- hint after citations;
- unconditional adoption.

The all-zero vs `np.sum==0` fallback in nlp.HybridSimilarity is pre-existing and registered (F5). `_normalize_markdown_structure` is recorded as RC-355.

Q2, regressions. Go chat on Qdrant and ES behaves as before, except that it now scores when no chunk has a dimension, as the fork does. The chat hydration read now names `kbIDs(kbs)` (fork: dialog.kb_ids). The one regression is finding 2, on Infinity, OceanBase and SereneDB.

Q3, concurrency. No race or nil dereference found:
- The `scorer`, `docEngine`, `citationScorer` and `vectorEngine` fields are written only at construction or in tests.
- The api process initialises the query builder before serving and Fatals on failure (server.go:86-88).
- `WeighsTerms` is nil-safe.
- All three pipeline constructors (openai_chat, chat_session, bot) are built only in api/server.go.
- Hydration reassigns `cm["vector"]` and never writes into the shared zeroVector slice.

Q4, deviations:

| Deviation | Verdict |
|---|---|
| 1 | OK |
| 2 | OK |
| 3 | OK: cosineSimilarity returns 0 on length mismatch (reranker.go:567-570) |
| 4 | OK: recorded divergence; NewEmbeddingModel accepts a tenant model id (resolveModelIdentity tries modelDAO.GetByID) |
| 5 | OK on behaviour, but see finding 1 for ordering |
| 6 | NOT OK: finding 2 |
| 7 | OK |
| 8 | OK |
| 9 | Not a defect the design requires fixing in RC-353 (N8 is scoped to Ask's kept chunks; chat defects are registered); finding 3 |

Vacuous pins: finding 5. The manual real-token pin is not vacuous; it was checked against real_token_golden.json, and the `cited` order differs only because the golden is a sorted set.

## Verified clean
- Splitter, threshold descent and marker placement, checked line by line against the fork.
- KbPrompt `kept` and its only caller.
- The nil-chunk filter keeps positions aligned.
- citedDocAggs.
- The hint condition.
- bindAskEmbedding precedence (tenant_embd_id, then embd_id) and the refusal texts without the `**ERROR**: ` prefix.
- The lazy model load is gated on a kept chunk carrying a vector.
- RetrievalTest does return `vector` (chunk/chunk.go:608-632), so the Ask hydration path is reachable at runtime.

## Tests touched
- New: ask_citation_test.go, chat_citation_test.go, citation_manual_test.go (`//go:build manual`), handler/searchbot_ask_citation_test.go.
- Rewritten: citation_test.go.
- Adjusted: chat_pipeline_test.go, kb_prompt_test.go, fork_visible_answer_test.go.
- Removed: the ask_service_test.go cases for ExtractChunkVectors and the old embedder.
- Not run here (read-only).

## Verdict
SHIP WITH FIXES. Codex said DO NOT SHIP. Fix findings 1 and 2: both are regressions and both fixes are small (an access check before binding; delete the engine skip and its pin). Findings 4-6 are cheap and belong in the same fix round. Finding 3 goes to the register.

Worktree note: Codex left an untracked `/home/jo/rf/ragflow_go-rc353/.serena/` (Serena cache). It is not code; do not stage it.
