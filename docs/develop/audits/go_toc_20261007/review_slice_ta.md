# Review: Gate T slice T-a (7f1e596a0) — chat model config and scoped LLM cache route

Date: 2026-10-07. Scope: `git show HEAD` (7f1e596a0), read-only. Context read: gate_t_plan_v3.md (v3, v3.1, v3.2),
slice_ta_notes.md, vendored `tenant_model_service.py`, `rag/graphrag/utils.py`, `rag/prompts/generator.py`,
`task_handler.py`, `tenant_llm_service.py`. No tests run against vision_sidecar, no containers touched, no model calls.

Reviewer: codex gpt-6.1-sol (profile: default), every finding re-verified against the code; findings 5-9 added by
the Claude reviewer from its own pass.

## Findings

| # | Severity | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|
| 1 | Medium | internal/ingestion/forkindex/llmcache.go:66 (`llmCacheBodyCap`) | The body cap `5*(32*max_tokens+1024+4)` assumes each input is bounded by the model limit, but the fork hashes the *raw* prompts before `message_fit_in` (generator.py:1462-1464) and `split_chunks` never splits one oversized chunk (generator.py:1970-1987). A large chunk (or a small `max_tokens`, e.g. 1000 -> 165,140 B) makes GET and PUT 413: uncached where the fork caches, and the 413 becomes the attempt's first gateway Refusal. | Bound the four inputs by the request/source limits the gateway already trusts (e.g. the index input cap or the canonical MAX_OUTPUT), not by the answer cap; keep the answer cap only for the value. Pin with an input larger than the old cap. | VERIFIED |
| 2 | Medium | internal/ingestion/forkindex/llmcache.go:33-35, 57-62 | "A token spans at most eight characters" is false: `ragflow_deps/cl100k_base.tiktoken` has 212 tokens longer than 32 bytes (token 58040 is 128 bytes). Also `max_tokens` here is the model's context (`max_length`), and TOC `gen_conf` sets no completion cap. The value cap is therefore not a proven upper bound, and an over-cap answer is a Go-only non-write the fork never does. | Derive the cap from a real bound (128 B/token for cl100k, or a fixed generous cap documented as a lab deviation) and make the non-write observable (see 3). | VERIFIED |
| 3 | Medium | vision_sidecar/canonical_index.py:671-678 (`LLMCacheAdapters.set`) | The adapter ignores the PUT answer, so `{"stored": false}` (Go's over-cap non-write, llmcache.go:176-178) is neither logged nor counted; `cache_errors` stays 0 while the answer is uncached. This is a Go-introduced divergence (the fork has no cap), not a swallowed Redis error. Adapter tests only fake `stored: true`. | Count (or separately report) `stored is not True`; add a pin with a `stored:false` answer. | VERIFIED |
| 4 | Medium | internal/visioncanonical/index.go:198-212 (`validChatField`) with validate.go:12 (`identifier`) | `identifier` rejects `""` and leading/trailing whitespace, so a fork-valid `profile: ""` (kept by both `modelProfile` and the fork's `model_extra.get("profile", ...)`) or a `runtime_model_name`/`llm_name` with surrounding spaces makes `CallIndex` return `ErrRequest` after the resolver succeeded. Python `_read_chat_config` admits any string <=512 for profile/runtime name. `TestIndexChatField` ("empty profile") pins the rejection. | Validate optional strings as Python does (string, length cap, no NUL), or refuse them in the resolver with a named error so the two sides agree; add the case to the resolver fixture. | VERIFIED |
| 5 | Medium | internal/visioncanonical/index.go:128-131, 280-283; internal/ingestion/forkrun/runner.go:435-439 | `cache_errors` is parsed and range-checked, but no consumer acts on it: `Run` folds only `Accounting.ChunkCount/TokenCount` of the range result into `Output` (runner.go:283-297) and nothing logs, records or fails on the count (grep: no use outside index.go). Cache-route 403/413 refusals also do not fail the attempt (sidecar.go:196-205 only warns, and only the first refusal is kept). So the v3.2 acceptance "cache-error count of 0" (finding 50) has no observable surface, which is exactly the "TOC silently runs uncached" outcome item (4) guards against. | Log `cache_errors` with task/doc ids when > 0 and carry it into the run output/progress the acceptance reads (or fail the range when > 0 in acceptance mode). Pin it. | VERIFIED |
| 6 | Medium (latent until the TOC step lands) | vision_sidecar/canonical_index.py:603-614 (`chat_model_key`); internal/ingestion/forkrun/chatmodel.go:312-316 (`ChatEndpoint` cloud) | Cloud mode with no key mount is not refused: the sidecar does not know the mode and sends `lab-chat-stub-no-key` plus the document text to the tenant's real endpoint. The auth failure is swallowed either way (an exception by `gen_toc_from_text`'s `except Exception`, generator.py:1964-1965, or `**ERROR**` text by the `isinstance(ans, str)` guard, :1966), so the task succeeds with no TOC: data egress and a silent TOC loss, contrary to "cloud wired, never used for tests; no silent placeholder to a paid endpoint". Conversely stub mode with a mounted key sends the real key over plain http to the stub. | Refuse the combination before any work: Go checks for `/run/secrets/chat-model-api-key` (same container, L22) when `chat_model: cloud` at `newForkRunner`/`chatRun`, and/or the request carries the mode so the sidecar refuses the placeholder for a non-stub endpoint and never reads the key in stub mode. Pin both. | VERIFIED |
| 7 | Low | internal/ingestion/service/fork_document.go:155-162 (`catalogMaxTokens`) used by chatmodel.go:181-183 | The catalog fallback reads upstream Go's model-provider catalog, while the fork's `_resolve_factory_max_tokens` reads `settings.FACTORY_LLM_INFOS` (vendored `llm_factories.json`) by the *ref's* provider spelling (exact match), whereas Go uses the DB `provider_name`. The pin seeds one catalog into both sides, so it cannot catch a source or case divergence. `max_tokens` becomes `max_length`: it drives `message_fit_in` truncation, the TOC `input_budget`, and the cache cap, so stub request hashes can differ from the oracle. Shared with the vision resolver. | Read max_tokens from the same `llm_factories.json` the sidecar vendors, matched by the ref's provider spelling; pin a case-differing ref. | SUSPECTED (catalog contents not compared) |
| 8 | Low | internal/ingestion/forkrun/runner.go:252-257 (`chatRun` before the ledger) | An unresolvable chat model fails the document before any work, while plan v3 A3 item 33 says it "mirrors the fork (fails after insert and vision)". The end state is close (Go cleans up a failed attempt), but progress/messages and counters differ from the fork and from the plan text. | Either amend A3/33 to record the pre-ledger refusal as a deliberate deviation, or defer the resolution failure into the range as the fork does. | VERIFIED (plan text vs code) |
| 9 | Low | internal/ingestion/forkindex/gateway.go:375-385 with llmcache.go:143-153 | Cache refusals (model-name mismatch 403, malformed frame 403, 413) go through `record` and can become the attempt's single `firstRefusal`, masking a later, more important refusal (e.g. a TOC-point refusal in T4) in the task error; and a sidecar protocol violation (wrong model name) is indistinguishable from a transport error in `cache_errors`. | Keep cache refusals out of `firstRefusal` (count them separately) or keep all refusals. | VERIFIED |

## Verified clean

- Resolver structure vs `resolve_model_config` / `get_model_config_by_id` / `get_model_config_from_provider_instance`:
  right-anchored split (rsplit maxsplit 2 with 2-part -> `default`), single-active-instance fallback, chat bit 1 then
  image2text -> vision bit 8 on the provider path only, status checks, `max_tokens = model_extra or catalog or 8192`
  (by-id: `or 8192`, no catalog), `is_tools` precedence (model, instance [provider path only], decoded key),
  `runtime_model_name`/`profile` precedence, bare `model_obj.model_name` as `llm_name` (= `LLM4Tenant.llm_name`,
  tenant_llm_service.py:714, which the cache key binds). Divergences are refusals only (legacy tenant_llm, joined
  tenants, key payload, non-bool is_tools, non-int max_tokens), documented in the notes. "Stored key dropped" is safe:
  the key never enters the request; the only key source is the separate secret.
- Pin fixture provenance: `harness/gen_chat_resolution.py` runs the vendored `resolve_model_config` unchanged over
  stand-in services (the bitmask query mirrors `bin_and`); `TestChatModelResolverMatchesTheFork` compares every field
  and requires Go to refuse where the fork raised. Not re-run here (lab image).
- Stub mode cannot reach the cloud: Go replaces `api_base`; `chat_model_lookup` returns only the request's config;
  the sidecar's audit hook admits name resolution and connects only for `endpoints()` (gateway, embedding, vision,
  chat api_base). A factory class that hardcodes its own URL is denied with `SideEffectDenied` (a BaseException, so
  `gen_toc_from_text`'s `except Exception` does not swallow it). No tenant-DB re-resolution: `model_instance` runs
  unwrapped from the request dict, `peewee.Database.connect` is denied.
- Cache key: `str()` per part, strict UTF-8 encode per part, Go concatenates bytes and xxh64 seed 0, `%016x`; equal to
  `xxhash.xxh64((a+b+c+d).encode()).hexdigest()` for every valid string (per-part encoding of a concatenation equals
  the concatenation of encodings). Argument order: `set(llmnm, txt, v, history, genconf)` maps the value last.
- Frame parsing: 4-byte big-endian lengths, `size > len(body)` checked before slicing, exact consumption, UTF-8 per
  part, body read through `LimitReader(limit+1)`. GET-with-body works over loopback with Go's server and httpx.
- Miss rule (keyed per attempt, unnamespaced key in a per-gateway map; failed read records no miss), fence on PUT
  only, TTL 24 h via go-redis `Set(..., exp)`, Kvrocks `Get` maps `redis.Nil` to `""` (a miss), namespaces by mode,
  `New` refuses an invalid mode/name. Tenant-shared reads match the fork. Poisoning surface: a compromised sidecar can
  write any key it first misses for the attempt's model name, which is no wider than the fork worker's direct Redis
  access; existing entries cannot be overwritten.
- `gen_json` imports both names at call time (generator.py:1460), so patching `rag.graphrag.utils` attributes in
  `index()` reaches the TOC path; the other from-import sites (task_executor.py:64, chunk_post_processor.py:40,
  raptor.py, graphrag/search.py) are not on the TOC path. `REDIS_CONN` untouched. Adapters installed exactly when
  `chat_model_config` is present; encode errors propagate, transport/gateway errors counted.
- Request/result: `chat_model_config` required key in both goldens (vision golden: only the null field added); Python
  re-decides the TOC predicate (task_handler.py:1003) and ties `ref` to `task.llm_id`; Go's task `llm_id` is
  `in.Tenant.LLMID` on both plan and task; `cache_errors` presence follows the request on both sides; `ProcessSidecar`
  refuses request/attempt disagreement.
- Plan: `toc` is the exact predicate on the raw doc fields; the `toc` refusal is still appended for any
  `toc_extraction`, and `Run` returns `ErrNotAdmitted` before `chatRun`, so execution stays refused. (The refusal also
  catches non-naive documents the fork would not build a TOC for; pre-existing, removed with the refusal in T-b.)

## Tests touched

Go: llmcache_test.go, chatmodel_test.go, toc_test.go, runner_test.go, fork_sidecar_config_test.go, index_test.go,
plan_test.go, fork_redelivery_test.go, vision_replay_manual_test.go (manual tag, not compiled per notes). Python:
test_canonical_index_chat.py (new), test_canonical_index.py, test_canonical_plan.py. Gaps: findings 1-5 are not pinned
(cap pinned only as a formula; `stored:false` never faked; `TestIndexChatField` pins the wrong rejection;
`cache_errors` has no consumer to pin); `kvrocksLLMCache` and the `newForkRunner` mode check are untested (stated in
the notes).

## Verdict

SHIP WITH FIXES. Nothing here executes yet (TOC refused at plan admission), so no defect is live. Finding 6 (cloud
mode without a key) is a precondition for the T-b slice removing the `toc` refusal, not a nice-to-have: it violates
the operator rule. Fix 3-5 in the same slice, and 1-2 before the oracle acceptance.
