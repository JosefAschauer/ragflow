# W2a step 1, run 1 (2026-10-20 17:31-17:33 UTC, main `fa2fad5b5`): FAIL, stopped by the caps

Run: `docker compose -f docker/compose.w2a-paid.yml run --rm paid` (sinusitis_a, stream). Evidence: `step1/paid_*.txt`
(key scan clean: no key fragment, no `sk-or-v1-` token).

## What happened

- Preflight passed: egress probes 341/341 in their wanted state (the paid route reachable), `rerank_before` 200.
- Retrieval, section walk and evidence selection ran as in step 0; grounding started (25 batches, 6 parallel).
- Every grounding request failed while being written: 56 `SideEffectDenied("side_effect_denied")` from
  `canonical_bootstrap.audit` (`:174-176`) inside asyncio's `_SelectorSocketTransport._write_sendmsg`
  (`selector_events.py:1094`, `sock.sendmsg`), 38 SDK retries (`OpenAI_APICV` keeps the SDK's 2 retries), 18
  chat-completions records, all `APIConnectionError` with no HTTP status, 0 response ids, 0 tokens.
- The 61st HTTP attempt to `openrouter.ai:443` raised `paid_call_cap` (64 attempts counted); the turn stopped at
  85.9 s, `rerank_after` skipped. `step1_gate: FAIL`. No turn after it.

## Cause (verified in code)

`canonical_bootstrap.audit` denies `socket.sendmsg` whose address argument is not an admitted `(IP, port)`; on a
connected socket the event carries address `None`, which the comment at `:170` says "nothing admitted uses it". The
paid path does: httpx → anyio → asyncio's selector transport writes TLS records with `sendmsg` when several buffers
are queued. Step 0's loopback stub was plain HTTP and never reached it. Plain `socket.send` on the same connected
socket raises no audit event, so the denial protects nothing that `connect`'s check does not already: the socket
could only connect to an admitted address.

## Spend

Each attempt opened a TCP + TLS connection through the forwarder to openrouter.ai and failed writing the HTTP
request (the request record could not be sent), so no completion was requested: 0 response ids, 0 usage. Whether
OpenRouter recorded anything is visible only in its activity log (operator).

## Impact beyond W2a

Answer mode in the api (W2b) will run the same hook with the same https chat endpoint, so it would fail the same
way. Other modes: the ingestor's TOC/chat-stub path and the query workers talk plain HTTP to local endpoints (no
observed failure); any https endpoint under `isolate()` with queued writes is exposed.

## Proposed fix (needs design review: a guard in every sidecar mode)

Admit `socket.sendmsg` with address `None` when the socket's peer (`args[0].getpeername()`) is in `_CONNECT_ALLOW`;
keep denying unconnected or non-admitted peers. Pins: connected admitted peer → allowed; connected non-admitted peer
→ denied; unconnected → denied; addressed sendmsg unchanged; a real TLS write under `isolate()` against a local TLS
server (the cell step 0 missed). Then the free step-0 re-run, then step 1 again.

## Pre-existing finding (review_sendmsg_r1.md #8)

asyncio's selector transport catches `BaseException` around its write (`selector_events.py:1100` on 3.13.11, `:1108`
on 3.12) and turns the hook's `SideEffectDenied` into a connection error, so the SDK retried; the attempt cap, not
the hook, stopped the turn. `test_canonical.py:356` ("denials are not swallowed by exception handlers") therefore does
not hold for asyncio transport callbacks. Lab-only (the sidecar hook); not a production defect. The W2a caps bound
it; recorded here rather than in the production bug register.

# Step 1, run 2 (2026-10-20 20:50-21:01 UTC, main `b0879d453`, after the sendmsg fix b3efbc719): FAIL (deadline, tokens)

Evidence `step1_run2/paid_*.txt` (key scan clean). The paid path works: preflight passed, 24 grounding calls
(`OpenAI_APICV`, model `qwen/qwen3-vl-235b-a22b-instruct`) answered with response ids and usage, 0 hook denials.

- **Timeline:** turn start 20:51:11; retrieval + section walk + selection 74 s (walk prefetches 29, page searches 36);
  grounding from 20:52:25, 6 in parallel as configured: all 25 calls started within 62 s, 24 answered in 3.0-73.3 s
  (median 10.4 s). The 25th call (started +62.3 s) never answered; at 600 s the turn stopped with `turn_deadline`
  before Stage 2 and faithfulness ran. One HTTP attempt without a response id (that call).
- **Cause of the stall:** the grounding call has no per-request timeout, only the SDK client's default (600 s),
  longer than the turn cap. (Corrected 2026-10-21: `vision_grounding_request_timeout_seconds` is not an unset dialog
  setting; it exists only in a comment, `chat_model.py:957`, read by no code, in the lab and in production.) A single slow provider response
  holds the turn. Production has the same setting (its slowest logged turn: 390 s).
- **Tokens:** grounding prompts 25,961-27,350 tokens (median 26,888), completions median 275: 651,739 tokens for 24
  calls. The design's 15-21k per grounding call (production log, 2026-09-26) is exceeded by ~30-80%; a complete turn
  would be about 0.68-0.70 M (with Stage 2 ~10k+, faithfulness), so 13 turns project to about 9 M, above D15's 7 M.
  Production's 340-550k per non-reasoning turn (25 grounding calls) is below the lab's 652k for 24: the per-call
  prompt is larger in the lab (cause not yet traced; candidates: region image size/count per batch, prompt
  composition).
- **Gate:** FAIL (deadline; ids 24 vs calls 25; A1/F1 0; G 24; projection 8.47 M > 7 M). Stopped; no further turn.
- **Spend so far:** run 1 0 tokens (no request sent); run 2 651,739 tokens.

## Token gap traced (2026-10-21, free, read-only; operator chose "trace first")

Same question (sinusitis_a), production turn 2026-09-03 14:27 (`ragflow_server.log.1:1453`) vs lab:

| | production 2026-09-03 | lab (step 1 run 2 / step-0 re-run) |
|---|---|---|
| grounding route | budget 25, per_call 10, regions_per_batch 1, parallel 6 | identical |
| kb_prompt evidences | 47 | 47 |
| tokens per grounding call | 12,469-13,861 | 25,961-27,350 (prompt) |
| final reference chunks | 52: 45 vision (`vision`), 5 text (`vision+text`), 2 other | 54: 30 text (26 `text`, 4 `page_sparse`), 15 vision, 9 other |
| reference text | 30,811 chars, median 420 | 83,655 chars, median 1,852 (text chunks median 2,004) |

Equal in both: the grounding template (`rag/prompts/vision_multimodal_grounding.md`), `vision_pipeline.py`, `vision_rag.py`
(sha256), the image objects (same MinIO keys and byte sizes), the 1280 px resize; `dialog_service.py` differs only in
tenant-id ordering (F-Q-10) and `cv_model.py` only in no-choices error handling. The operator confirms one region per
batch, as both sides log.

**Cause:** the evidence mix. The lab's retrieval admits long text chunks from the plain `text` branch where
production's 2026-09-03 turn grounded almost only vision chunks; the grounding prompt carries that text, so each call
is about twice as large. **Likely origin (inference, not measured):** every production grounding measurement predates
inv-171 (text sparse vectors, deployed 2026-10-08) and later ranking changes; production has logged no grounding turn
since 2026-10-05. The lab runs the fork vendored after them, so ~27k per call is probably production's current cost,
not a lab defect. Confirming that needs one production-shaped measurement (e.g. a read-only retrieval of the same
question on production to compare the evidence mix; no LLM call).

## Correction (2026-10-21, `grounding_text_audit.md`, main agent verified the two key lines)

The 2026-09-03 production baseline ran during a reranker outage: `ragflow_server.log.1:1442` "Post-fusion multimodal
rerank failed (jina-reranker-m0 … Max retries exceeded); falling back to RRF order", so all selected units were vision
regions. With a working reranker production already produced the lab's pattern before inv-171: 2026-09-04 11:59
(grounding calls 25.8-30.9k tokens) and 15:43 (case sinusitis_b; 24.3-28.5k). The lab therefore matches healthy
production; the text-heavy grounding is production's deliberate design (F12: herbal-formula text pages promoted by the
cross-encoder blend, alpha 0.7). The "15-21k per call" in `w2a_design.md` mixed outage turns with healthy ones.

Under D16 there is nothing to revert: the current design *is* production's healthy design. A real, separate cost
finding from the audit: the `[Region N | text-only]` section carries full chunk content (no max_chars) and is repeated
unchanged in all 25 batches (~17k tokens × 25 ≈ 420k input tokens per turn), and every batch may cite every text-only
block. A production cost/duplication candidate, not a W2a blocker.

# Step 1, run 3 (2026-10-21 08:57-09:07 UTC, main `6ca1e425d`, D17 caps): turn PASS, gate FAIL on projection only

27 chat calls = 27 response ids = 27 HTTP attempts (G 25 `OpenAI_APICV`, A1 + F1 `OpenAI_APIChat`); 736,548 prompt +
34,305 completion = 770,853 tokens; turn 552.6 s; rerank controls 200 before and after; probes in their wanted state;
0 redactions. Finding: `dialog_service.py:2611` "Grounding gaps (ungrounded batches dropped)". Answer 6,629 chars with
5 citations over 54 reference chunks (production 2026-09-03, reranker down: 3,662 chars, 9 citations, 52 chunks).
`step1_gate: FAIL — token projection 10,021,089 not within 10,000,000` (0.2 % over). Operator D17a: 10.5 M total; steps
2-3 proceed (total budget then set to 15 M by the operator).

# Steps 2-3 (2026-10-21 09:28-10:45 UTC, main `ebe3dfa40`, budget 14,229,147): FAIL, stopped at turn 8 of 12

Evidence `step23/` (key scan clean: no key fragment, no `sk-or-` token; console in `step23/console.txt`).

- **Turns 1-7 PASS** (sinusitis_b, lung_qi_herbs, herpes_table, stomach_meridian_chart, insomnia_acupoints,
  governor_vessel, citri_semen): every chat call has a response id and usage, 309-724 s per turn, peak worker RSS
  2,093-2,280 MiB. insomnia_acupoints passed with a failed faithfulness verdict (answer 15,542 chars carries the
  notice).
- **Turn 8 qi_blood_stagnation FAIL `turn_deadline` (900 s)**: 25 grounding calls issued by +72.9 s; 21 answered in
  5-108 s; four (n 22-25) each took 704-709 s with 4,046-4,096 completion tokens (~6 tokens/s). Stage 2 started at
  +771 s and was cut at 900 s (1 HTTP attempt without a response id). The SDK's 600 s timeout did not fire. The run
  stopped as designed; `rerank_after` was skipped after the boundary, so the run also lists "rerank controls not both ok".
  Not run: nieren_meridian_de, low_back_followup, the two non-stream repeats.
- **Spend:** 211 chat-completions calls, 212 HTTP attempts, 5,020,368 tokens. W2a total so far 5,791,221 of 15 M
  (9,208,779 left).

## Finding: grounding completions hit the 4,096-token limit in every turn

In step 1 run 3 and steps 2-3, 2-10 grounding calls per turn (36 of 195 in steps 2-3; 7 of 25 in step 1) end at
4,046-4,096 completion tokens. The median grounding completion is about 200 tokens. They are the slow calls: 80-709 s
each, against 5-60 s for the rest. They come mostly from late batches (lower-ranked regions), and the same turns log
"Grounding gaps (ungrounded batches dropped)", reason `no_usable_evidence_text_fallback`. The harness records usage
but not completion text, so it is not yet established whether these outputs repeat themselves or quote the
`[Region N | text-only]` blocks every batch carries (see the correction above). Decode speed for the same size of
output ranged from ~50 to ~6 tokens/s, depending on the provider. Production does not log completion tokens per
grounding call, so it cannot be compared from logs. With no grounding request timeout set, one slow provider holds the
whole turn there too.

# Steps 2-3 rerun (2026-10-21 11:18-11:33 UTC, main `fe537bd00`, completion text recorded, budget 9,208,779): FAIL at turn 1 of 5

Evidence `step23b/` (key scan clean). qi_blood_stagnation failed `turn_deadline` again, by a different route: no reply
ran to 4,096 tokens this time (largest 1,328). Call n 23 failed after 144 s with `JSONDecodeError` (no HTTP status: a
200 whose body was not JSON) and the fork retried that batch (n 26 at +174 s); calls n 25 and 26 never answered before
900 s (~840 s and ~726 s open). 24 responses, 745,042 tokens. Not run: nieren_meridian_de, low_back_followup, the two
non-stream repeats. W2a total 6,536,263 of 15 M (8,463,737 left).

What the recorded text shows: long grounding replies are verbatim transcriptions of the region's page text (n 18:
5,895 chars of a dense formula-history page; n 21: a full herb monograph). The 4,096-token replies in earlier runs
are therefore most likely dense pages transcribed until the completion limit cut them. That reading is an inference;
none of them was recorded with text.

## Finding: grounding requests have no timeout (production too)

`_async_multimodal_chat` (`vision_pipeline.py:5709`) calls `async_chat` without `timeout`; `OpenAI_APICV` builds its
clients with SDK defaults (`cv_model.py:764-765`: 600 s, 2 retries). The 600 s is a read timeout and does not bound a
slow response. Both W2a stops on this case came from single grounding requests running 700-840 s; production has the
same code, so one slow provider holds a production turn just as long. Register candidate added.

# Steps 2-3 completion (2026-10-21 16:37-17:07 UTC, main `f73605177`, RC-24 timeout 600 s): PASS, 5 of 5

Evidence `step23c/` (key scan clean). qi_blood_stagnation 813 s, nieren_meridian_de 139 s, low_back_followup 170 s,
sinusitis_a#non_stream 330 s and low_back_followup#non_stream 333 s all PASS. 126 calls = 126 response ids = 126 HTTP
attempts; rerank controls 200 before and after; probes in their wanted state; peak RSS 2,234 MiB. 2,699,302 tokens
(estimated 0: no call was cancelled). The timeout did not fire: the slowest call took 464 s.

**W2a paid totals:** 13 planned turns, 12 passed. The 13th, qi_blood_stagnation, failed twice before RC-24 and then
passed. Tokens: step 1 run 3 770,853; steps 2-3 5,020,368; rerun 745,042; completion 2,699,302. Total 9,235,565 of
the 15 M budget (D17a). Runs 1-2 of step 1 add 651,739, outside D17a's count.

## Finding (corrects the "dense pages" inference above): grounding replies copy shared locator text, again in every batch

The capped replies now have recorded text. Each batch is sent one image region, yet its capped reply carries 19-26
`[Region N …]` blocks. The same paragraph ("Acute and severe pain is usually caused by Excessive pathogenic factors…")
opens five different qi_blood_stagnation batches (n 15, 22-25), and index pages are copied under unrelated region
numbers. The parser dropped 18 blocks citing regions not sent in that batch. Across qi_blood_stagnation's 25 grounding
replies, 49,769 of 103,051 output characters sit in blocks whose text already appeared in another batch's reply
(sinusitis_a: 12,790 of 42,270). The repeated text comes from the locator text that every batch shares: the main
locator over all prompt chunks plus the `[Region N | text-only]` section (`grounding_text_audit.md` C2, C3, C5). So the
register candidate "text-only grounding blocks repeated in every batch" costs **output** tokens and time as well as
input tokens: the replies that run to 4,096 tokens and the slowest calls (170-464 s here; up to 709 s before) are
mostly these copies.
