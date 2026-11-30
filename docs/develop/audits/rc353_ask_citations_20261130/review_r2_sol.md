Reviewer: codex gpt-6.2-sol (profile: default), merged with in-model checks. Codex exit 0; `git status` shows no tracked changes. I re-opened every Codex citation used below at its file:line.

# RC-353 design r2 review (round 2, final)

## Impact checked
Tool: the codegraph CLI (callers/impact), run by Codex and by me. I did not use Serena.
- decorateAnswer: 2 AsyncChat calls (chat_pipeline.go:1422, :1465) and about 10 tests.
- ExtractChunkVectors: Ask only (ask_service.go:286).
- RetrievalTest result shaping (nlp/retrieval.go:300-415, RetrievalByChildren :1138-1240): reaches Ask, mind map and /retrieval through the Retriever interface.
- splitAnswer / applyCitations: Ask and chat, through InsertCitations.
- hydrateChunkVectors inside RetrievalTest (chunk/chunk.go:481, 595): RetrievalTest only.
- nlp.GetQueryBuilder / tokenizer.Init: no test in package `service` initialises either (grep shows inits only in nlp/*_test.go, dataset integration tests and ingestion).

## r1 disposition (does r2 resolve it?)
| r1 | r2 | Note |
|---|---|---|
| F1 | Resolved | gate removed; pin uses no `vector` key plus a failing hydrator |
| F2 | Resolved (core) | regex, anchored fix-up, rune length and marker placement match the fork; chat's "adopt only when cited" remains (N5) |
| F3 | Partial | qb source named; the Tokenize error state is missing (N4); test-tier problem (N2) |
| F4 | Resolved | one buildable commit; fixtures rewritten |
| F5 | Deferred | registered |
| F6 | Partial | resolver precedence ported; retrieval still binds its own model (N3); no-KB wire frame (N6) |
| F7 | Deferred | registered |
| F8 | Resolved | |
| F9 | Resolved | |
| F10 | Resolved | the chosen chunk is weak (N7) |
| F11 | Resolved (fork-profile) | |
| F12 | Resolved | |
| F13 | Resolved | |

## New findings

N1. UNIT U2 (and the U4 premise). VERDICT MAJOR. VERIFIED for the plain fork search path; SUSPECTED for other fork retrieval paths.
REASON: Coordinator question 2a, answered in two parts.
(i) Go upstream RetrievalTest chunks DO carry `vector`: the shaper sets `q_<dim>_vec` or a zero vector of query dimension (nlp/retrieval.go:410-415). So the r2 rule "hydrate when a kept chunk carries a non-empty vector" fires for upstream Ask on ES and Qdrant. The upstream Qdrant ChunkStore and ES both serve an id filter plus a `q_<dim>_vec` projection (Codex: chunkstore_search.go:307, chunkstore_filter.go:224, ES chunk.go:2340). Upstream Ask therefore blends vector and token scores after U2.
(ii) The fork's effective behaviour is different. Fork `search()` initialises `retrieval_vector_field = None` (search.py:1716) and never reassigns it before passing it on (:1848). `_build_ranked_chunk` then emits `vector: []` (search.py:348-362). As a result, `_hydrate_chunk_vectors` finds dim 0 and returns (dialog_service.py:289-296), so fork Ask scores on the token term only. The design's hard facts and the U4 goal ("vector parity") assume the fork blends; on this path it does not.
EVIDENCE: nlp/retrieval.go:410-415; fork rag/nlp/search.py:348-362, 1716, 1848; dialog_service.py:289-296.
SCOPE: Before implementation, settle what parity means.
(a) If it means matching the fork's observed output: Ask scores token-only, and U2 omits hydration and the vector term (equivalently, it passes empty vectors).
(b) If it means matching the fork's declared intent: hydrate, and record the divergence in the register.
Then re-scope U4 in the same way. Also check the fork chat retrieval path; I did not verify it.

N2. UNIT U1/U2/U3 (pins). VERDICT MAJOR. SUSPECTED: depends on whether `build.sh --test` runs where a tokenizer dictionary exists.
REASON: U1 hard-wires `nlp.GetQueryBuilder()` and `tokenizer.Tokenize`.
- No test in package `service` initialises either. The global builder is unexported, so it cannot be set from that package.
- `Tokenize` returns "tokenizer pool not initialized" without `tokenizer.Init` (tokenizer.go:523-528).
- The one nlp test that inits the tokenizer says real dictionaries are manual tier (query_builder_language_test.go:33-34).
- The default dictionary path /usr/share/infinity/resource does not exist on this host.
Consequence: every token-cite pin (U1 token-only, U2 verbatim cite, U3 no-vector cite) would land in the nil-qb or tokenize-error state at the unit tier and could not pass.
SCOPE: Either give InsertCitations an injected scorer or tokenizer seam that unit pins can fill with deterministic tokens, or move those pins to the integration or manual tier, which has the dictionary. Name the choice in the design.

N3. UNIT U2 (resolver vs retrieval). VERDICT MINOR. VERIFIED.
REASON: The fork resolves one embedder and uses it for both retrieval and citations. Go RetrievalTest resolves its own model and checks only base names (chunk/chunk.go:231-239). In a mixed legacy-name / tenant-id dataset set, the U2 resolver can pick a different model from the one retrieval used. The result is a dimension mismatch, zero-filled vectors, and a silent drop to token-only scoring. This is a multi-dataset edge case, and it does not hit the lab datasets (one model). Codex rated it MAJOR; I downgrade because the failure is token-only, not wrong output.
SCOPE: Resolve once and pass the result to both stages, or record the divergence.

N4. UNIT U1. VERDICT MINOR. VERIFIED, and a regression in the design text.
REASON: `tokenizer.Tokenize` returns `(string, error)`. r1 had a "tokenizer unavailable → Warn, answer unchanged" state; r2 dropped it, and its token formula ignores the error.
SCOPE: Restore the failure state and give it a pin.

N5. UNIT U1/U3. VERDICT MINOR. VERIFIED (Codex ran the fork function). Pre-existing.
REASON: The fork returns its rebuilt text even when nothing is cited; that includes the `\n` it appends after a fenced block (search.py:1867-1880, 1930). Go Ask (ask_service.go:288-290) and chat (chat_pipeline.go:3137-3139) adopt the decorated text only when `len(cited) > 0`.
SCOPE: Adopt the returned text unconditionally, with a pin for a fenced answer with no citations. Alternatively, register it.

N6. UNIT U2 (no-KB error). VERDICT MINOR. VERIFIED.
REASON: `sseError` already prepends `**ERROR**: ` (handler/searchbot.go:508-514), so the r2 text `**ERROR**: No KB selected` would be emitted as a doubled prefix. Both HTTP entries also reject empty dataset lists before Ask runs (service/search.go:313; handler/searchbot.go:246).
SCOPE: Send the unprefixed message and pin the wire frame. Also run the resolver before retrieval, not just before the LLM call: RetrievalTest rejects mixed models first, with its own message (chunk/chunk.go:237), which would otherwise mask the fork message.

N7. UNIT Acceptance 1. VERDICT MINOR. VERIFIED.
REASON: In the r1 probe, reference chunks 0 and 1 on TCM are both "\nAPPENDIX 4" (vision regions; probe.log:13). Quoting chunk 0 produces a tie, so the cite is [ID:0] [ID:1] and the check is weak.
SCOPE: Quote the first kept chunk that has a sentence of at least about 8 words and unique text.

N8. UNIT U2. VERDICT MINOR. VERIFIED. Pre-existing.
REASON: RetrievalByChildren gives a promoted parent a 1024-zero placeholder when no child vector is found (nlp/retrieval.go:1142, 1222). If that parent is the first kept chunk, the r2 rule "dim from it" requests `q_1024_vec` on a non-1024 dataset and misses. Also, RetrievalTest's own hydrator reads `id`, but shaped chunks carry `chunk_id` (chunk/chunk.go:604 vs nlp/retrieval.go:326), so it is dead today.
SCOPE: Take the dimension from the query or sentence encoding (fork `query_dim`). Register RetrievalTest's dead hydrator. Both are moot under N1 option (a).

## Remaining risk (final round)
- N1, the fork's effective Ask is token-only while the design assumes a blend. Status: design premise; the Go behaviour that follows from it would be a regression from fork output. Requires a decision.
- N2, unit-tier pins cannot tokenize. Status: new in r2 (test design). Risk: pins fail, or they pass vacuously after being retiered.
- N3, two embedding bindings. Status: new in r2, limited to an edge case.
- N4, Tokenize-error state dropped. Status: regression in the design text.
- N5 and N8. Status: pre-existing; register them.
- N6 and N7. Status: new in r2; contract and probe details.
- Runtime evidence gap: on the lab (fork-profile) only the token term is exercised. The vector blend is never exercised at runtime unless the upstream-kind probe in Acceptance 1 runs. This is a risk, not a blocker.
- F5, F7 and fork-profile vector parity (U4) remain deferred. Status: pre-existing; N1 changes what U4 should target.

## Verdict
SHIP WITH FIXES (design). Settle N1 (the parity target for the vector term) and N2 (the pin tier or seam), and fold in N4 and N6 as small text edits. N3, N5, N7 and N8 can be recorded as gaps binding on implementation or added to the register. No third review round is needed for these edits.
