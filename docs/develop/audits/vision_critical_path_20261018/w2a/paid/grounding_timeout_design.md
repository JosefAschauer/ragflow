# Grounding request timeout (2026-10-21, v2 after review r1)

Operator decisions (2026-10-21): fix the missing grounding timeout in the lab fork, then rerun the 5 W2a turns that
have not run yet; default **600 s**. Found by W2a (`step1_findings.md`, steps 2-3 and rerun). Register candidate
"Grounding requests have no timeout".

## Hard facts (verified this session; review r1 corrections folded in)

- `vision_sidecar/` is bind-mounted live into the lab api and ingestor; answer mode (W2b) and the W2a harness run the
  vendored fork's `dialog_service.async_chat`. No ingestion is RUNNING (no open lab `task` rows; last update 2026-10-08).
  Lab stack: Python 3.13.11, openai 2.29.0, httpx 0.28.1, httpcore 1.0.9, anyio 4.13.0.
- Grounder calls: exactly two, both through `vision_pipeline._async_multimodal_chat` (`:5693-5710`, two transports:
  chat messages `:5709`, `images=` `:5710`). They are `dialog_service.py:2532` (batched, in `_ground_one_batch`, retry
  loop `_GROUNDING_BATCH_RETRY_ATTEMPTS = 3`, `vision_pipeline.py:4961`, 1 s / 2 s sleeps, under
  `asyncio.Semaphore(grounding_parallel)` `:2574`) and `:2693` (single call, in the image-limit loop,
  `_GROUNDING_IMAGE_LIMIT_MAX_ATTEMPTS`, `vision_pipeline.py:4072`). Tests call or monkeypatch it
  (`test_dialog_service_prompt_sanitization.py`, `test_dialog_service_final_answer.py:788, :906`).
- `multimodal_mdl` is an `LLMBundle` (`vision_pipeline.py:5498`; `LLMBundle.async_chat` `llm_service.py:583-622`); the
  TCM grounder resolves to `cv_model.OpenAI_APICV` → `Base.async_chat` (`cv_model.py:291-321`). That method catches `Exception` and
  returns `"**ERROR**: …", 0`; clients use SDK defaults (`:764-765`: 600 s httpx *read* timeout, 2 SDK retries).
  `CancelledError` is a `BaseException`: cv_model, chat_model and openai's client do not swallow it; httpcore closes
  the connection under a cancellation shield and re-raises (review r1 Q1).
- Batched path: `**ERROR**` → retry (unless image-limit) → `_fallback_evidence_blocks` (skips chunks with empty
  content, `vision_pipeline.py:4985-4990`) → gap `grounder_error[_text_fallback]` (`:2560-2569`), logged once in
  "Grounding gaps" (`:2611`). No code reads the reason strings; the W2a harness and a vendored test match only the log
  prefix. If the batched pass yields no evidence, the single call runs with all images (`:2619-2623`).
- Single path: an `**ERROR**` reply that is not an image-limit error reaches the parse. In extraction mode
  `_clean_multimodal_grounded_text` rejects it (`vision_pipeline.py:4518`), and `_multimodal_grounding_failure_answer`
  (`dialog_service.py:2809-2815`, `vision_pipeline.py:5180-5183`) answers with the fixed "insufficient visible evidence"
  text. Other modes get the condensed fallback when the locator text yields kept units, otherwise the plain text path.
- `vision_grounding_request_timeout_seconds` is named only in a comment (`chat_model.py:957`, production `:1076`).
  `_llm_generation_config` drops `vision_*` keys from gen_conf (`vision_pipeline.py:5939`). Defaults:
  `chat_api.py:220-237`; sibling reader `vision_grounding_max_completion_tokens` (`vision_rag.py:473-487`: missing →
  default, negative → 0 = off, invalid → default). Lab dialog llm_setting: `docker/config_go/tcm-models.staged.json:130-145`.
- W2a grounding times (steps 2-3 + rerun, all G calls). Most finished in 3-110 s. Eight finished in more than 300 s, all with
  4,046-4,096 completion tokens. Four of those were in passing turns: lung_qi_herbs 445 s and 451 s, herpes_table 428 s, and
  citri_semen 581 s. The other four were in qi_blood_stagnation's run 1, at 704-709 s. Two calls never answered
  (open ~726 s and ~840 s, rerun). At 600 s, only qi_blood_stagnation's six calls would have timed out.
- W2a harness: its SDK `create` wrappers catch `Exception` only (`w2a_step0.py:700-723`). A cancelled call is recorded
  with no response, and `turn_tokens` (`:829`) counts it as 0. The timeout's `**ERROR**` is built above the
  `LLMBundle` wrapper, so no `provider_error` is recorded.

## Change (fork, lab_change)

1. `rag/utils/vision_rag.py`: `vision_grounding_request_timeout_seconds(llm_setting) -> float | None` and
   `VISION_GROUNDING_REQUEST_TIMEOUT_SECONDS_DEFAULT = 600`. Missing, bool, non-numeric, NaN or ±inf → default; a
   numeric string ("120") parses; negative → 0; `0` → None (no timeout, as `0` = no cap for the sibling).
2. `chat_api.py` defaults: `"vision_grounding_request_timeout_seconds": 600`.
3. `_async_multimodal_chat(..., timeout_seconds=None)`: when set, both transports run under
   `asyncio.wait_for(..., timeout_seconds)`. A `TimeoutError` (only the wait's own expiry; an outside cancellation
   still propagates as `CancelledError`) logs a WARNING and returns `GROUNDING_TIMEOUT_ERROR_PREFIX + "{N}s"`
   (`"**ERROR**: grounding request timed out after "`), a module constant in `vision_pipeline.py`. Cancelling closes
   the client-side request. It does not stop generation at the provider, and the lab egress forwarder half-closes
   its upstream side (`tools/golabegress/main.go:81-92`).
4. Batched path passes the timeout; a reply starting with `GROUNDING_TIMEOUT_ERROR_PREFIX` is not retried (the
   wait already spans cv_model's and the SDK's retries), and its gap reason is `grounder_timeout[_text_fallback]`.
   Other `**ERROR**` replies keep today's retries; a transient error followed by a timeout ends as a timeout.
5. Single path passes the timeout. A timeout is not an image-limit error, so it takes the mode-dependent route above
   (extraction: the fixed answer; other modes: condensed fallback or plain text). The existing recovery "batched
   produced nothing → single call" is kept (review r1 #2): it is the fork's last recovery, and it is bounded by the
   same timeout.
6. `chat_model.py:956-958` comment rewritten to what is true (the `timeout` kwarg means one HTTP attempt; grounding's
   bound is the wall-clock wait in `_async_multimodal_chat`).

Why wall clock, not the SDK `timeout=`: httpx's timeout bounds each read, not the request. A provider that trickles
bytes never trips it. A silent hold trips it only after 600 s, and then the SDK retries twice.

**Bound per turn (review r1 #1), stated, not capped further:** each batch holds its semaphore slot through its
attempts. Worst case: ceil(batches / parallel) waves × (timeout + up to 2 transient-error attempts + 3 s sleeps), plus
one more timeout for the single-call recovery. For TCM (25 batches, 6 parallel) that is 5 × 600 s + 600 s in the
pathological all-stall case. The observed case (a handful of slow calls starting within ~75 s) ends grounding by
~675 s. The W2a 900 s turn cap stays the harness's backstop. A stage-level deadline would be a separate design.

Surfacing (contract 5): a WARNING per timeout, and the named gap reason in "Grounding gaps". The value is a dialog
setting (contract 2).

## Change (W2a harness)

7. The SDK `create` wrappers also catch `asyncio.CancelledError`. They record the entry (`error: "CancelledError"`,
   the requested completion cap from `max_tokens` / `max_completion_tokens`) and re-raise. The turn-end cancellation
   at a `turn_deadline` is recorded the same way.
8. Budget: `turn_tokens` charges each cancelled call an estimate: the largest `prompt_tokens` among that turn's
   recorded responses plus its requested cap. The provider likely bills a non-streaming generation that the client
   abandons. `paid_measurements` reports measured and estimated tokens separately; the budget stop and the run total
   use their sum. A turn with grounding timeouts can PASS. Its findings list each timed-out call ("grounding timeout")
   with the estimate. That is the designed, surfaced degradation, not a stop.

## Not in scope

GUI field (the lab web has none). The text-only duplication candidate. Stage 2 / faithfulness timeouts. A
stage-level grounding deadline. `LLMBundle.async_chat` ends its Langfuse generation only on `Exception`
(`llm_service.py:600-607`), so a cancelled call leaves the span open and skips `_report_usage`. That is pre-existing
and now routine; it goes in the register note. Production gets the fix steps (same diff) through the register entry.

## Pins (shape × path, one per cell; each mutation-checked)

| Shape | Path | Expected |
|---|---|---|
| missing / 0 / -5 / "120" / 120 / True / "abc" / NaN / inf | helper | 600 / None / None / 120.0 / 120.0 / 600 / 600 / 600 / 600 |
| slower than the timeout, chat transport and `images=` transport | `_async_multimodal_chat` | timeout `**ERROR**` text in ~timeout; inner coroutine cancelled |
| faster than the timeout | same | reply unchanged |
| `timeout_seconds=None` | same | no wait (slow reply still returned) |
| outside cancellation during the wait | same | `CancelledError` propagates (not converted) |
| one batch times out, others answer | batched flow | one model call for that batch, gap `grounder_timeout_text_fallback`, others grounded |
| more batches than slots, one slot stalls | batched flow | the others run in the remaining slots; all results kept in order |
| transient `**ERROR**` then timeout | batched flow | two calls, reason `grounder_timeout…` |
| transient `**ERROR**` only | batched flow | retried as today |
| every batch times out, no fallback text | batched → single | single call runs with the timeout |
| single path times out: extraction / condensed / plain | single flow | fixed answer / condensed fallback / plain text path |
| image-limit error then timeout | single flow | right-size retry, then the timeout route |
| dialog default | `chat_api` | key present, 600 |
| harness: cancelled create | recorder | entry `error: CancelledError` with cap; re-raised |
| harness: turn with one cancelled G | `turn_tokens` / measurements | estimate = max prompt + cap, in the budget sum and reported separately; finding listed; turn PASS |

Verification: vendored unit tests for the touched files and `test_w2a_step0` in the lab image. The changed vendored
files (`rag/utils/vision_rag.py`, `api/apps/restful_apis/chat_api.py`, `api/db/services/vision_pipeline.py`,
`api/db/services/dialog_service.py`, `rag/llm/chat_model.py`) are recorded as `lab_change` entries with
`vendor_tool.record_lab_changes` (`go_lab_rebase_prompt.md:57-70`), with the pinned set in `test_vendor.py` updated,
then `vendor_tool.py verify`. Then the lab-suite subset, the merge with no ingestion RUNNING, a retrieval smoke on the
three datasets, and the api/ingestor log scan. Last, the W2a rerun (5 turns, budget 8,463,737).

## Review r1 → v2 (`review_gtimeout_r1.md`, ACCEPT WITH CHANGES; every finding verified)

| # | Change |
|---|---|
| 1 | per-turn bound stated (waves × timeout + single-call recovery); no stage deadline in scope |
| 2 | single-call recovery kept explicitly, bounded by the timeout; pinned |
| 3 | evidence corrected (8 completions > 300 s); operator chose 600 s |
| 4 | single path described by mode; pin split |
| 5 | Langfuse span on cancellation: pre-existing, register note |
| 6 | read-timeout wording corrected |
| 7 | harness records cancelled calls and charges an estimate; timeout turns PASS with a finding |
| 8 | "connection not left open" narrowed to the client side |
| 9 | helper values specified as the sibling's; pins per value |
