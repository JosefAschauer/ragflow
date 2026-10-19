# W2a step 0 review r1 — commit 1ff82cbb3 (lab/w2a-step0)

Reviewer: codex gpt-6-astra (profile: default), every finding re-verified against the code by the Claude reviewer;
two extra findings (#5, #6) from the Claude pass. Raw Codex output:
/tmp/claude-1000/-home-jo-rf-ragflow-go/49471b96-21d4-4166-8ecf-11cd1cdf88cf/scratchpad/codex-w2a-step0-r1.out
Codex verdict DO NOT SHIP; reviewer verdict after verification: SHIP WITH FIXES (#1 is blocking for the run).

## Impact checked
CodeGraph initialized for /home/jo/rf/ragflow_go-w2a-step0 (Codex: impact/callers/callees/explore/node); Serena is
Go-only, so Python dynamic edges (method values, monkey-patches) were checked by reading the consumers.
- isolate/_symbol_map_reads/_mount_point/allow_database/_MODE: answer-only admissions (ANSWER_READS, symbol env,
  database endpoint) gated on mode == "answer"; query/validate/admit/canonical unchanged.
- install_endpoint_check -> TenantLLMService.model_instance: the only construction point on the path (LLM4Tenant
  llm_service.py:716; direct callers are api/apps only). All registries (Chat/Cv/Embedding/Rerank/VisionRetrieval/
  VisionRerank/Seq2txt/TTS/Ocr) behind it; empty or unparsable api_base -> SideEffectDenied (fail closed).
- install_recorders wraps LLMBundle async_chat, async_chat_streamly, async_chat_streamly_delta, describe,
  describe_with_prompt, describe_with_prompt_and_logprobs, image_refusal; no .mdl.* chat call bypasses LLMBundle
  in api/ or rag/. httpx HTTPTransport/AsyncHTTPTransport patched (QueryTransport inherits the sync patch).
- run_turn vs vendored chat_api.py:1597-1830; structure_answer conversation_service.py:186-236 (touches only
  conv.message/reference).
- read_kbs/install_kb_adapters: callers read_request, install_adapters (query) and bound/AnswerWorker (answer).
- Stand-in: q1e_qdrant_proxy.classify (ADMITTED reads, CANNED PUTs never forwarded), document SELECT, MinIO get_object.

## Findings
| # | Severity | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|
| 1 | High | vision_sidecar/harness/w2a_step0.py:441-442 | `image_refusal` is counted as a chat call. It is a local image-size check (LLMBundle llm_service.py:384-388 -> JinaRerank rerank_model.py:290), invoked once per candidate image in Dealer._rerank_candidates_post_fusion (search.py:2069-2105). With the multimodal reranker, >40 image candidates hit `paid_call_cap` in retrieval before any grounding call; with fewer, the per-turn "chat calls" count (step 0's pre-run list of paid calls, compared with production's 27-28) is still inflated and the budget shrinks. | Drop `image_refusal` from the cap list (record it separately if wanted); pin: 41+ refusal checks leave `calls` at 0. | VERIFIED |
| 2 | Medium | w2a_step0.py:847-848 (report) | Overall PASS requires the two rerank controls but neither runs nor consumes the item-4 L14 negative probes (OpenRouter forwarder 172.31.250.10:443, openrouter.ai:443, host listeners refused); nothing in the compose header or README tells the operator to run them against the step-0 container. A run without probes reports `result: PASS`. | Run harness/egress_probe.py targets in-process before the first and after the last turn (TCP connect only) and fold "all refused" into all_pass, or require a probe-results file in --out; pin both failure cells. | VERIFIED |
| 3 | Low | w2a_step0.py:402-408, 581 | The 600 s limit: `asyncio.wait_for` cannot interrupt sync work blocking the loop, and `check_time` runs only on chat calls/attempts, so free gateway/store requests continue past 600 s until the driver's 660 s kill. Paid calls stay bounded (each chat call and chat attempt checks the deadline first). | Call `caps.check_time()` on every http_attempt (all hosts) and in the GatewayReads/ObjectReader path; pin a non-chat attempt at t=601 denied. | VERIFIED |
| 4 | Low | w2a_step0.py:602-608 | After a boundary event the loop breaks but still runs `rerank_after` (DB reads + one local rerank call) with a fresh recorder; design step 3 "any boundary event stops the run". Free (local reranker), so no spend. | Skip post-controls when the last outcome has `boundary`; record "skipped after boundary". | VERIFIED |
| 5 | Low (latent, paid variant) | w2a_step0.py:402-408, 471-483 | The attempt cap counts only `httpx.HTTPTransport`/`AsyncHTTPTransport` and matches `(url.host, url.port)`. httpx 0.28 gives `port None` for a default port (`https://openrouter.ai/...` -> ('openrouter.ai', None)), so a paid variant keyed ('openrouter.ai', 443) never counts; LiteLLM factories use litellm 1.84's default aiohttp transport (http_handler.py:860-897), which is not patched. Not on TCM's step-0 path (OpenAI-API-Compatible -> OpenAI SDK -> AsyncHTTPTransport, chat_model.py:321-322, 1265). | Normalize port with the scheme default; count at `httpx.Client.send`/`AsyncClient.send` (any transport); pin both. | VERIFIED (httpx/litellm behaviour); impact on steps 1-3 SUSPECTED until the paid spec exists |
| 6 | Low | vision_sidecar/canonical_answer.py:405-535 | The route copy has no drift pin against vendor/api/apps/restful_apis/chat_api.py session_completion and is not recorded as a vendored lab change (W0 §3.3 heading); a re-vendor that changes the route leaves the copy silently stale. | Pin the sha256 of the vendored session_completion source (ast.get_source_segment) with the reviewed value, and list the copy in the vendored-change record; or defer explicitly to W2b. | VERIFIED |

Codex's "Chat not found as LookupError differs from the route response" is a declared deviation (setup TurnError),
not counted.

## Verified clean
- Topology: compose joins only qdrant-go-private, model-egress, answer-rerank (all internal; forwarders to
  jina-hf-runtime:8080 and jina-reranker-m0:8000, compose.go-egress.yml); no answer-chat, no openrouter host map, no
  *-api-key mounts. Endpoint check: allow list excludes openrouter.ai; rewrite only on exact TCM base
  (tenant_model_service.py api_base = instance extra.base_url, as go_rows reads it); rewritten config drops
  api_key_payload. A missed rewrite fails closed (SideEffectDenied model_endpoint).
- Writes: worker has no MinIO endpoint in its socket allow list and only ObjectReader.get; stand-in calls only
  get_object; Qdrant PUT index/create answered canned, never forwarded; golab_answer SELECT-only plus evaluator fails
  any non-SELECT. TCM provider-instance configs carry no `id`, so increase_usage_by_id is not reached (W0 §0.4).
- isolate("answer") widens no other mode (allow_database, ANSWER_READS, symbol env all mode-gated).
- run_turn matches session_completion's served lines (flags, pops, history filter, reference slot/prior_reference,
  empty llm_id default, merge_generation_config, legacy/non-legacy stream order, first rag_agent yield, sanitize).
- Masked columns: remove_field + data descriptor covers class access, instance get/set, constructor kwargs, row
  hydration; missing table / stale relocated entry fail start-up.
- Caps 41st call / 61st attempt are raised before the original call / transport send.
- call_site: G1 caller `_ground_one_batch` (dialog_service.py:2532) and G2 inline in `async_chat` (:2693) call `_async_multimodal_chat` directly, so the labels hold.
- Stub keys and reply anchors exist verbatim in the vendored templates (follow_up_turn_planner, retrieval_query_rewrite, follow_up_intent_classifier, vision_multimodal_grounding incl. `Task mode:`/`Evidence order:`/`Rules:`, vision_grounded_answer `Evidence:`/`Answer contract:`, answer_faithfulness_check, answer_revision, citation_attribution, answer_shape_classifier + generator.py:1715 system text, vision_answer_expansion, citation_prompt; `\nID: ` generator.py:714).
- Pass criteria vs item 8: MISS, :2611/:2613/:2621 lines (text and WARNING/ERROR levels verified), G2-after-G1,
  region drop (:4810), faithfulness_verdict passed/skipped (to_trace keys verified), citations, boundary codes,
  RC-21, statement verdicts, S31/S33 coverage all present.
- Secrets: no fork log of model configs/keys found; evidence records SQL text with param counts only; stub key dummy.
  MinIO write-capable creds (declared deviation) stay in the non-isolated stand-in; the worker's audit hook does not
  admit /ragflow-go.

## Tests touched
Re-run by this reviewer: host `python3 -B -m unittest test_q1e_prod` 102 tests OK (the ISOLATION_ENV AST pin holds with the subscript env assignment). Evidence gap (not a fix): JinaRerank uses `requests`, so rerank calls never appear in `record["http"]`; that field undercounts non-chat endpoints.
test_canonical_answer.py, test_answer_stub.py, test_w2a_step0.py (new). Gaps: #1 (no pin that non-chat bundle
methods leave the budget), #2 (no probe cell), #3 (non-chat deadline cell), #4 (post-boundary cell), #5 (default-port
and non-httpx-transport cells), #6 (route drift).

## Verdict
SHIP WITH FIXES. #1 blocks step 0 (likely `paid_call_cap` in the first turn's rerank) and #2 leaves an item-4 control
outside the pass result; fix both before the run. #3-#6 are low and may be recorded gaps.
Process notes: compose mounts the MAIN checkout's vision_sidecar, so the branch must be merged (with the
no-RUNNING-ingestion check) before `docker compose run`; Codex's run created an untracked .serena/ directory in the
worktree (Serena MCP project config), no tracked file changed.
