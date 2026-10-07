# Gate T slice T-a notes: chat-model config path and the scoped LLM cache route (2026-10-07)

Not committed. Plan: `gate_t_plan_v3.md` (v3.2 supersedes earlier text); findings 21, 22, 15, 47-51 of
`review_gate_t_plan_v1.md`. Out of this slice (next): the TOC step itself in `index()`, gateway TOC-point admission,
lifecycle, stub oracle.

## Outcome

- Go resolves the tenant's `llm_id` like the fork's `resolve_model_config(tenant, CHAT, llm_id)` and sends a
  credential-free `chat_model_config` in the index request when the plan's `toc` flag is on (all ranges).
- `fork_sidecar.chat_model: stub|cloud` (default `stub`) and `fork_sidecar.chat_stub_url` decide the endpoint.
- The gateway has `GET`/`PUT /llm_cache` (A2' + v3.2); the sidecar replaces `get_llm_cache`/`set_llm_cache` by name
  when a chat model is present, and reports `cache_errors`.
- The chat model's key is a separate secret; the audit hook admits it.
- TOC stays refused for execution (plan `refused: ["toc"]`), so no real run reaches any of this yet.

## Decisions

1. **Admission (item 2): carry the flag, keep the refusal, no constant.** The plan result gains `toc: bool`
   (`canonical_plan.toc_requested`, the predicate of `task_handler.py:1003`: `parser_id.lower() == "naive"` and a
   truthy `parser_config.toc_extraction`, on the raw task fields). `admission()` still appends `"toc"` to `refused`
   for any `toc_extraction`, so Go's `Run` returns `ErrNotAdmitted` before resolving the chat model or calling the
   sidecar. The next slice deletes that one refusal (plus its comment); Go already sets the chat config on `plan.TOC`.
   Tests drive `fakeSidecar` with `TOC: true, Refused: []` to pin the request path. Plan result is now 10 keys
   (Go `planEnvelope` and `serialize_plan_result` both strict); the historical `d3-plan-results.json` audit recording
   is left as is.
2. **Index mode re-decides TOC (checklist item 34, done cheaply).** `read_index_request` requires
   `chat_model_config` non-null exactly when the task satisfies the same predicate (`toc_inputs`), and `chat.ref ==
   task.llm_id` (`chat_model_ref`). No fork module is needed for this (unlike the vision decision).
3. **Config field set** (derived from `LLM4Tenant`/`TenantLLMService.model_instance`, `tenant_llm_service.py:273-319`):
   required `ref, llm_factory, llm_name, model_type:"chat", api_base, max_tokens`; optional `profile,
   runtime_model_name, is_tools` (omitted when unset). No `id` (it would switch on legacy usage accounting), no key, no
   `api_key_payload`; each is refused by its own name (`chat_model_credential`, `chat_model_payload`, `chat_model_id`).
4. **Resolver** (`forkrun/chatmodel.go`), mirroring `tenant_model_service.py` (this tree: `get_model_config_by_id`
   :618-672, `get_model_config_from_provider_instance` :494-598; the plan's "~466-599" has shifted):
   - ref without `@`: `tenant_model` by id (chat bit must be set, no image2text acceptance by id, max_tokens `or 8192`
     with no catalog, `is_tools` has no instance-extra level, provider must belong to the tenant, instance extra and
     model extra must decode); not an id: `ErrChatLegacyModel`.
   - ref with `@`: right-anchored split, 2-part means instance `default` (also the single-active-instance fallback),
     model by capability bit chat (1), then the image2text fallback bit **8** (`calculate_model_type(["image2text"])`
     normalises to `vision`), logical `model_type` stays `chat`; an invalid model extra is `{}` on this path only;
     `max_tokens = model_extra or catalog or 8192`; `is_tools = model_extra, else instance_extra, else decoded key`;
     provider/instance/model not found is `ErrChatLegacyModel` (the fork then tries legacy `tenant_llm`, which Go does
     not run).
   - `llm_name` is the bare `model_obj.model_name` (the cache key binds it), never the composite ref.
   - The stored key is **dropped, not refused** (a cloud chat model has one); only the `api_key_payload` form is
     refused (`ErrChatKeyPayload`).
   - Go refuses where the fork resolves but the config cannot carry the value: key payload, non-boolean `is_tools`,
     string/fractional/negative `max_tokens`, non-string `profile`/`base_url`, a provider of another tenant (the fork
     also admits joined tenants; the lab does not: `ErrChatForeignProvider`).
   - Shared helpers extracted from the vision resolver (`resolveInstance`, `runtimeModelName`, `modelProfile`); the
     vision resolver now calls them (one path).
5. **Pin against the fork (finding 51).** `vision_sidecar/harness/gen_chat_resolution.py` runs the vendored
   `resolve_model_config` unchanged in the lab image over in-memory stand-ins for the five model services (43 cases:
   28 resolutions, 15 LookupError/JSONDecodeError refusals) and writes `testdata/chat_resolution_cases.json`
   (rows, ref, catalog, fork result). `TestChatModelResolverMatchesTheFork` seeds the same rows into SQLite and compares
   llm_factory, llm_name, api_base, model_type, is_tools, max_tokens, runtime_model_name, profile; a lab test
   regenerates the fixture and fails if the vendored resolver no longer returns it. The oracle-tenant half (the fork
   against the real oracle DB) is deferred to the acceptance runs.
6. **Endpoint modes.** `ChatEndpoint(config, mode, stubURL)`: `stub` replaces `api_base` with `chat_stub_url` (must be
   http with a host; the model name stays the tenant's), `cloud` keeps the resolved base_url (http or https with a
   host). Python `_model_endpoint(config, schemes)`: embedding and vision stay `("http",)`; chat is `("http","https")`,
   port 443 for https (finding 21). The chat host:port joins `endpoints()` only when the field is present.
   `newForkRunner` refuses any `chat_model` other than stub/cloud at start; an empty `chat_stub_url` only fails a TOC
   document (`ChatEndpoint`), so the lab template ships `chat_stub_url: ""` until the stub exists.
7. **Chat key (item 3).** `/run/secrets/chat-model-api-key`, read only by `chat_model_key()`, injected only by the
   chat resolver adapter; `model_key()` (embedding/vision) never reads it and it never falls back to it. The audit hook
   admits exactly that path. **Finding:** with no key the fork's OpenAI-compatible chat client raises `Missing
   credentials` at construction (`openai.OpenAI(api_key="")`; seen in the lab), so a keyless stub run cannot use an
   empty key. With no mount the placeholder `lab-chat-stub-no-key` stands in (the stub ignores it; a keyed cloud
   endpoint rejects it, so the failure is closed); a mounted empty file is refused (`chat_model_key`). **Operator
   how-to for a keyed endpoint:** add a Docker/compose secret (or a read-only file bind) at
   `/run/secrets/chat-model-api-key` in the app container (ingestor), set `fork_sidecar.chat_model: cloud`, and start
   the (not yet defined) https forwarder; the lab compose mounts nothing today. Mount + `cloud` is two deliberate
   changes.
8. **Cache route (item 4).**
   - Body, not query (a GET with a body is unusual; it works here because the sidecar talks to the gateway over loopback with no intermediary, and finding 49 requires the bytes in the body): 4 (GET) or 5 (PUT) parts, each a 4-byte big-endian length + UTF-8 bytes (`llm_name`, `system`,
     `user`, `str(gen_conf)` [, value]); exact consumption, every part valid UTF-8.
   - Key = `xxh64(llm_name + system + user + gen_conf)` seed 0, 16 hex (`forkindex.LLMCacheKey`), pinned against keys the
     vendored `set_llm_cache`/`get_llm_cache` computed in the lab image (`testdata/llm_cache_keys.json`, 9 cases incl.
     non-ASCII, a reordered dict repr, nested conf, empty parts, a boundary-ambiguity pair).
   - Only attempts with `Attempt.Chat` (+ both store callbacks); `llm_name` must equal `Chat.Name` (the bare
     model name) else 403.
   - GET returns `{"hit","value"}`; absent or `""` is a miss and records the key for this attempt. A failed read is a
     500 and records nothing. GET takes no fence (reads stay open after cancel) and hits other tenants' entries.
   - PUT: 403 unless the key missed on a GET of this attempt; value over the cap is `200 {"stored":false}` (silent
     non-write); then `beginMutation` (409 when cancelled/stopping); `Set` with the 24 h TTL set by Go; a failed set is
     500. The miss stays recorded (an idempotent re-PUT of the same key is admitted).
   - **Cap formula:** `value cap = 32 * max_tokens + 1024` bytes (a token spans at most 8 characters of at most 4 UTF-8
     bytes, plus JSON/whitespace slack); `max_tokens <= 0` uses the fork's 8192. Request body cap =
     `5 * (cap + 4)` (four inputs and the value, each bounded by the cap; larger is 413). Pinned by
     `TestLLMCacheValueCapFormula`.
   - Namespace `forkllm:stub:` / `forkllm:cloud:` from `ChatModel.Mode`, set by Go (the runner passes
     `Runner.ChatMode`); `New` refuses an attempt whose chat mode is neither.
   - Kvrocks store: `kvrocksLLMCache` in `service/fork_document.go` over `kvrocks.Get()` (`Get`: `""` for a missing key,
     which is a miss; `Set` false is an error). The runner gets it as `Runner.LLMCache`; `IndexAttempt.Chat` carries the
     model and the `Get`/`Set` callbacks like `PutObject`; `ProcessSidecar.newGateway` sets `gateway.LLMCacheGet/Set`.
     A TOC document without a cache is refused before the ledger.
9. **Sidecar adapters (item 5).** `LLMCacheAdapters` (same signatures as the vendored functions) installed by
   `install_chat_adapters(request, gateway, rag.graphrag.utils)` from `index()` right after `install_adapters`, only when
   `chat_model_config` is present; `REDIS_CONN` is not touched. The plan's wording "in `load_index_modules`" is
   satisfied at the call site instead: `load_index_modules()` takes no request, `index()` has request and gateway; its
   vendor origin of `rag.graphrag.utils` is guaranteed by `lab_imports.VendorFinder` on `sys.meta_path` (the explicit origin list of `load_index_modules` does not name it). Strict `str(x).encode("utf-8")` of each
   input and the value first (a `UnicodeEncodeError` propagates; note a dict's repr escapes a surrogate to ASCII, so a
   surrogate inside `gen_conf` is no encode error, in the fork either); transport/gateway/malformed-answer errors are
   swallowed, logged by exception type only, counted; `set` returns `None`. The cache transport is its own method
   (`Gateway.llm_cache`, raising an `Exception` subclass), not `_call` (which raises `SideEffectDenied`).
   **Boundary of the slice:** `install_chat_resolver(request, task_handler)` (patches `resolve_model_config` in
   task_handler's namespace; everything but the tenant's chat model denies) exists and is tested against the real
   `LLMBundle` in the lab, but `index()` does not call it and `task_handler` is not yet loaded by
   `load_index_modules`: that is the TOC-step slice. The `LLMBundle` itself needs no patch (`install_adapters` already
   patches `model_instance` and the Langfuse lookup).
10. **Result.** Optional `cache_errors` (int >= 0), present exactly for a request with a chat model (Go: `CacheErrors
    *int64`, the envelope check enforces presence both ways); acceptance runs assert 0.
11. **Observation contradicting the round-4 review:** in the lab runtime the vendored `rag.graphrag.utils.REDIS_CONN` is
    constructed inert (`Redis can't be connected. Error: 'host'`), so without the adapters `get_llm_cache` does not
    raise `SideEffectDenied`; it returns the fork's miss and `set` is swallowed (the TOC would run silently uncached).
    The adapters are therefore required whenever a chat model is present (they are installed unconditionally for it) and
    the test records only that the vendored functions stay untouched and cannot reach Redis.

## Files

Go: `internal/ingestion/forkindex/llmcache.go` (+test), `gateway.go` (Attempt.Chat, store callbacks, route, misses);
`internal/ingestion/forkrun/chatmodel.go` (+test), `toc_test.go`, `runner.go`, `sidecar.go`, `visionmodel.go` (helpers),
`runner_test.go`/`vision_replay_manual_test.go`/`service/fork_redelivery_test.go` (Models fakes);
`internal/ingestion/service/fork_document.go` (resolver, mode check, Kvrocks cache);
`internal/visioncanonical/index.go` (`ChatModelConfig`, field, `cache_errors`) and `plan.go` (`toc`) with tests;
`internal/server/config/fork_sidecar_config.go` (+test); `docker/config_go/service_conf.go-lab.yaml.tmpl`.
Python: `vision_sidecar/canonical_index.py`, `canonical_plan.py`, `canonical_bootstrap.py` (audit path),
`test_canonical_index_chat.py` (new), `test_canonical_index.py`/`test_canonical_plan.py` (updated),
`harness/gen_chat_resolution.py`, `testdata/{go_toc_index_request,llm_cache_keys,chat_resolution_cases}.json`,
`testdata/go_vision_index_request.json` (only `"chat_model_config": null` added), `CANONICAL.md`. `vendor/` untouched.

## Goldens

`go_toc_index_request.json` is written by `TestTOCIndexRequestIsWhatTheSidecarReads` (`FORKRUN_UPDATE_GOLDEN=1`, needs a
writable testdata bind; the builder mounts the repo read-only) and admitted by
`ChatRequestTests.test_go_golden_toc_request_is_admitted`; the vision golden gained only the null field and is still
admitted by both sides.

## Outputs

- Go: `builder-test.sh ./internal/ingestion/... ./internal/visioncanonical/... ./internal/server/config/...`: all `ok`
  (forkindex, forkrun, service, visioncanonical, config included); also `./tools/golabinfra/... ./internal/server/`: ok.
- Sidecar suite in the lab image (`test_canonical test_canonical_index test_canonical_plan test_vendor
  test_canonical_index_vision test_canonical_index_chat`): `Ran 194 tests in 475.7s, OK (skipped=1)` (the skip predates
  this slice). The new module alone: 49 tests, 45 on the host runtime (4 lab-only tests skip there).
- Lab-only pins in the new module: vendored keys vs fixture vs adapter parts hashed with xxh64; `gen_json` with the
  adapters (miss, PUT, hit with no second model call, `REDIS_CONN` untouched, gateway down degrades without exception);
  the real `LLMBundle` built from the request at `task_handler`'s names; resolver fixture currency.
- No LLM, cloud or Jina call; no lab ingestion started; production untouched.

## Mutation checks

Each row: the pin broke when the code was changed (code restored and byte-compared afterwards). Go rows were run through
the builder on the owning package, Python rows on the host runtime with the new module and `test_canonical_index`
(plan rows also `PlanBoundaryTests`).

| Pin | Mutation | Failing test |
|---|---|---|
| cache key | system/user swapped; gen_conf omitted; `%x` instead of `%016x` | TestLLMCacheKeyMatchesTheFork |
| model binding | `llm_name` check removed | TestLLMCacheRefusals |
| PUT needs a miss | check disabled | TestLLMCachePutNeedsAMissOfThisAttempt, TestLLMCacheStoreFailures |
| miss = absent or empty | empty value counted as hit | TestLLMCacheEmptyStoredValueIsAMiss (+6) |
| failed read is no miss | get error ignored | TestLLMCacheStoreFailures |
| misses are per attempt | map shared across gateways | TestLLMCachePutNeedsAMissOfThisAttempt |
| namespaces | mode ignored | TestLLMCacheNamespacesFollowTheChatMode (+4) |
| TTL | 12 h | TestLLMCacheMissThenPutThenHit |
| cap formula / boundary / over-cap | 16 B per token; `>=`; no cap | TestLLMCacheValueCapFormula; TestLLMCacheValueCapIsASilentNonWrite (x2) |
| mutation fence | `beginMutation` removed | TestLLMCachePutIsUnderTheMutationFence |
| chat-only route | chat nil check removed | TestLLMCacheRouteIsOnlyForAnAttemptWithAChatModel |
| frame shape | UTF-8 check off; trailing bytes admitted; body cap off | TestLLMCacheRefusals |
| attempt chat validation | invalid mode/name admitted | TestNewRefusesAnInvalidChatModel |
| resolver bits | image2text bit 4; fallback removed; chat bit 2 | TestChatModelResolverFallsBackToImageToText, ...MatchesTheFork |
| by-id branch | instance is_tools consulted; catalog consulted | TestChatModelResolverMatchesTheFork |
| is_tools precedence | instance beats model | TestChatModelResolverMatchesTheFork |
| tenant ownership | foreign provider admitted | TestChatModelResolverRefusals |
| model name | composite ref as `llm_name` | TestChatModelResolverMatchesTheFork |
| key payload | admitted | TestChatModelResolverRefusals |
| legacy ref | not refused by sentinel | TestChatModelResolverRefusals |
| stub / cloud | stub keeps cloud base; cloud accepts any scheme | TestChatEndpointAppliesTheChatMode, TestRunnerTOCRangesCarryTheChatModel, golden |
| runner | chat for every document; attempt/request/mode/endpoint/ref check dropped | TestRunnerNonTOCRangesCarryNoChatModel, ...TOCRangesCarryTheChatModel, ...RefusesTOCBeforeTheLedger, golden |
| sidecar wiring | callbacks / chat model not passed; disagreement admitted | TestProcessSidecarWiresTheLLMCacheRoute |
| plan `toc` (Go) | key count 9; field optional | TestValidatePlanResult |
| request validation (Go) | type unchecked; field unvalidated in `CallIndex` | TestIndexChatField; TestCallIndexRefusesABadChatModel |
| `cache_errors` (Go) | negative admitted; field not in envelope | TestValidateIndexResultCacheErrors |
| TOC predicate | `.lower()` dropped; value ignored; re-decision removed | test_toc_is_decided_again_from_the_task |
| chat request | llm_id tie dropped; credential/id/payload admitted; type unchecked | test_rejections (+named-reason test) |
| endpoints | https for all models; https default port; chat endpoint not allowlisted | test_embedding_and_vision_endpoints_stay_http_only; test_chat_endpoint_schemes_and_default_ports; golden/valid-request tests |
| key files | chat reads embedding file and vice versa; empty placeholder; empty mounted file | test_chat_key_is_its_own_secret, test_each_key_reads_only_its_own_file, placeholder tests |
| audit hook | chat path removed; any secret admitted | test_audit_hook_admits_the_chat_key_file_and_nothing_else_in_secrets |
| resolver adapter | tenant/type/ref ignored; `ref` leaked | test_every_other_lookup_is_denied_by_name, test_the_resolved_config_is_what_the_bundle_constructor_reads |
| adapters | encode swallowed (get, set); lossy encode; empty hit served; set returns value; get raises; errors uncounted | surrogate/parity/count tests |
| install | REDIS_CONN replaced; installed without chat; set not installed | test_install_replaces_the_function_boundary_only_with_a_chat_model |
| transport | little-endian frame; key in URL; non-200 accepted | test_frame_layout; test_get_and_put_send_the_framed_inputs_in_the_body; test_a_non_200_status_is_an_error_even_with_a_hit_shaped_body |
| result | cache_errors default/negative/not counted | test_result_reports_the_cache_error_count; test_adapters_are_installed_before_the_insert_and_errors_reach_the_result |
| plan (Python) | `toc` not serialized; type unchecked | test_result_shape |

Survivors found on the first pass and fixed: the redundant presence guard on `CacheErrors` (removed; the envelope check
already enforces it), the untested `validChatField` call in `CallIndex` (test added), a catalog mutation that could not
change the outcome (mutation corrected), non-200 with a hit-shaped body (test added), `cache_errors` assembled in
`index()` (flow test added).

## Deferred / open

- The TOC step in `index()`, `install_chat_resolver` wiring and `task_handler` loading, removal of the plan `toc`
  refusal, gateway TOC-point admission, lifecycle, stub server and its compose service, the https forwarder, the
  rebase-prompt invariant (L28) and the stub oracle: next slices.
- The fork-side pin used stand-in tables; the oracle tenant's real rows are still to be compared at acceptance.
- `kvrocksLLMCache` and `newForkRunner`'s mode check have no test (they need a Kvrocks client / server config); the
  gateway and runner are covered through fakes. `vision_replay_manual_test.go` (manual tag) was edited for the new
  interface method and not compiled here.
- Joined-tenant providers, legacy `tenant_llm` models and `api_key_payload` models are refused by design.
- Template `chat_stub_url: ""` must be set together with the stub; the running lab config was not changed (the
  ingestor must be restarted by the operator to read new settings; nothing was restarted).

## Review fixes (2026-10-07, findings 1-9 of `review_slice_ta.md`; not committed)

Every finding was re-verified against the code before the change (all nine reproduced as written).

| # | Fix |
|---|---|
| 1, 2 | `forkindex/llmcache.go`: the 32 B/token formula and `LLMCacheValueCap` are gone. `ChatModel{Name, Mode, InputLimit}` (`MaxTokens` removed): the four inputs together are bounded by `InputLimit`, which the runner sets to `maxIndexRequest` (the index request cap, 254,454,444 B, same value as the sidecar's `INDEX_MAX_INPUT`); the answer only by the gateway transport limit (`maxRequestBytes`, 64 MiB, field `cacheValueLimit`). A larger body or answer is a `413` counted as `inputs_too_large` / `value_too_large`; the silent `stored:false` path no longer exists. `New` refuses a chat model without an input limit. |
| 3 | `LLMCacheAdapters.set`: a reply that is not `{"stored": true}` (stored false/absent/non-bool, non-dict) raises `GatewayError` inside the existing try, so it counts in `cache_errors` and is logged by type. Non-200 was already counted. |
| 4 | `visioncanonical.validChatField` follows `_read_chat_config`: ref non-empty, at most 512 characters; factory and model name non-empty of any content (surrounding spaces admitted); `profile`/`runtime_model_name` any string up to 512 characters, empty allowed (characters, not bytes); `api_base` keeps the identifier rule (the sidecar's endpoint check rejects it anyway). Resolver fixture extended (empty profile on model and instance, padded runtime name, blank runtime name kept, empty runtime name falls back, padded model name in the ref) and regenerated in the lab image (`gen_chat_resolution.py`, 52 cases). |
| 5 | Consumer for `cache_errors`: `forkrun.cacheReport` logs a warning (`fork index LLM cache failures`: range task id, document id, count, refusal reasons) when the sidecar's count or the gateway's refusals are above 0, and appends `, LLM cache errors: N[, LLM cache refusals: reason=count ...]` to the range's `index a-b` progress event text for every TOC range (a clean range reads 0; ranges without TOC say nothing). `ProcessSidecar.Index` fills the new `IndexResult.CacheRefusals` (`json:"-"`) from the gateway and logs it. |
| 6 | `chat_model_config.mode` (`stub`\|`cloud`) is a required key of the request (Go `ChatModelConfig.Mode`, set by `ChatEndpoint`; both goldens: the vision golden carries null, the TOC golden gained `"mode": "stub"`). Sidecar: `chat_model_key(mode)`: stub never reads the secret and always returns the placeholder (a mounted real key is never sent to the stub); cloud requires a non-empty file; `_read_chat_config` calls it, so a cloud request without a key is `BoundaryError("chat_model_key")` before any work. Unknown mode: `chat_model_mode`. The mode is not forwarded to the fork's config dict. Go: `Runner.requireChatKey` (field `ChatKeyFile`, default `ChatKeyPath` = `/run/secrets/chat-model-api-key`, the ingestor's own container, L22) runs first in `chatRun` for cloud mode, before the chat lookup, the ledger or any sidecar call; stub never reads the file; error texts never contain key text. |
| 7 | `forkrun/factorycatalog.go`: `LoadFactoryCatalog(dir, manifest)` reads `<dir>/vendor/conf/llm_factories.json` (the same file the sidecar sees as `/lab-assets/conf`, a bind of `vendor/conf`; `/sidecar` is mounted in the ingestor) and checks size and sha256 against the manifest entry `conf/llm_factories.json`. `MaxTokens(factory, model)` is `_resolve_factory_max_tokens`: exact (case-sensitive) factory name, first match wins, entry without `max_tokens` or unlisted model gives 8192. Both resolvers pass the reference's spelling of the provider (`providerName`), not `provider.ProviderName`; `llm_factory` in the config stays the stored name. A catalog entry of 0 (GreenPT `green-s`, `green-s-pro` in the vendored file) is refused (`ErrCatalogMaxTokens`) instead of becoming the model's limit. `newForkRunner` loads the catalog (error = no fork runner) and `service.catalogMaxTokens` (upstream provider catalog) is deleted. |
| 8 | `gate_t_plan_v3.md`: new amendments v3.3 records the pre-ledger failure of an unresolvable chat model as a deviation from the fork (which fails after the insert and the vision step), and marks the superseded A3/33, A2' and finding 50 texts. The L25/L26 text lives in the Gate V plan and the rebase prompt, which carries no TOC invariant yet (L28 is a deferred item of this slice); nothing was changed there. |
| 9 | `refuseCache` counts a cache failure under its reason and never calls `record`, so it cannot become `firstRefusal`; `CacheRefusals()` returns a copy. Reasons: `no_cache`, `method`, `inputs_too_large`, `value_too_large`, `frame`, `model_name` (the sidecar named another model), `write_without_miss`, `stopping`, `store_failed`. |

Also: `record_manual_test.go` did not compile under the `manual` tag since T-a (`recordModels` lacked `ChatConfig`); fixed, and the manual tier now compiles (`build.sh --test-manual ./internal/ingestion/forkrun/ -run '^$'`).
`CANONICAL.md` (request/mode/cache text) updated.

### Verification
- Builder `./internal/ingestion/... ./internal/visioncanonical/... ./internal/server/config/...`: all packages ok (forkindex, forkrun, service, visioncanonical, config included).
- Sidecar suite (lab image, six modules): OK, see the report; the lab test regenerates `chat_resolution_cases.json` and fails if it differs from the vendored resolver.
- Assumption to confirm at acceptance: the production `tenant_model_provider.provider_name` compares case-insensitively (MySQL default collation); the fixture and the Go test emulate that (`caseInsensitiveProviders` rebuilds the SQLite column with `COLLATE NOCASE`), which is what makes a differently spelled reference reach a catalog entry in the fork.

### Mutation table (review fixes)
Each row: one mutation applied to the source, the owning package's tests run, file restored. Go through the builder (`forkindex`, `forkrun`, `visioncanonical`); Python through the lab image (chat test classes).

| Pin | Mutation | Failing test |
|---|---|---|
| 1 inputs bound | body bound 4096; inputs check off; PUT body allowance off | TestLLMCacheAdmitsWhatTheForkCaches, TestLLMCacheRefusals, TestLLMCacheAnswerBeyondTheTransportLimitIsACountedError |
| 2 answer bound | answer cap 4224; default limit 1 MiB; over-limit answered `stored:false` | TestLLMCacheAdmitsWhatTheForkCaches, TestLLMCacheAnswerBeyondTheTransportLimitIsACountedError |
| 3 adapter | stored unchecked; truthy `stored`; `or {"stored": True}` | test_a_write_the_gateway_did_not_store_is_counted, test_a_200_that_did_not_store_is_counted |
| 4 string rules | ref length off / bytes not characters; name or factory as identifier; optional as identifier / bytes / unbounded; mode unchecked / stub only / not on the wire | TestIndexChatField |
| 4 fork parity | empty profile dropped; runtime name trimmed / empty kept; model name trimmed | TestChatModelResolverMatchesTheFork |
| 5 consumer | report empty; log at debug; log always / only on errors / only on refusals; refusals not in text; note always; refusals not attached to the result | TestRunnerReportsLLMCacheFailures; TestIndexReturnsTheGatewayCacheRefusals |
| 6 Go | key check off / always; blank key admitted; default path ignored; mode not set (stub, cloud); input limit in the attempt | TestRunnerCloudModeRefusesWithoutAChatKeyBeforeAnyWork, TestChatEndpointAppliesTheChatMode, TestRunnerTOCRangesCarryTheChatModel, TestTOCIndexRequestIsWhatTheSidecarReads |
| 6 sidecar | stub reads the key; cloud sends the placeholder / accepts an empty file / no early check; lookup ignores the mode; mode forwarded to the fork; mode optional | test_stub_mode_never_reads_the_chat_key_and_sends_the_placeholder, test_cloud_mode_without_a_key_is_refused_before_any_work, test_cloud_mode_never_sends_the_placeholder, test_a_mounted_empty_chat_key_is_refused, test_the_resolved_config_is_what_the_bundle_constructor_reads, test_rejections |
| 7 catalog | resolver uses the stored name (chat, vision); zero not refused (chat, vision); factory case-folded; default 4096; size / sha256 / provenance unchecked; last match wins; entry without max_tokens skipped | TestChatModelResolverCatalogFollowsTheReferenceSpelling, TestVisionModelResolverCatalogFollowsTheReferenceSpelling, TestChatModelResolverMatchesTheFork, TestFactoryCatalogIsTheVendoredFile, TestFactoryCatalogParse |
| 9 counting | refusal also recorded as first; model reason merged with frame; input limit unvalidated; counter map shared | TestLLMCacheRefusals, TestLLMCacheRefusalsAreCountedApartFromTheFirstRefusal, TestNewRefusesAnInvalidChatModel |

Survivors, all equivalent: removing the manifest-entry-present guard in `LoadFactoryCatalog` (a missing entry reads size 0 and fails the size check anyway); removing the `isinstance(answer, dict)` guard in `set` (a non-dict reply raises inside the same try); removing the explicit mode check in `_read_chat_config` (`chat_model_key` then raises the same `chat_model_mode`); tagging `CacheRefusals` for JSON (the result envelope check is an exact field list, so a sidecar-supplied key is rejected either way). Not pinned (as before): `kvrocksLLMCache`, and `newForkRunner`'s catalog load and mode check (need a Kvrocks client and a server config).

## Main-session change after the review fixes
The fixer refused a factory-catalog `max_tokens` of 0 (`ErrCatalogMaxTokens`). The fork's
`_resolve_factory_max_tokens` (`api/db/joint_services/tenant_model_service.py:561-568`) returns the
listed value as is and the caller (`:594`) applies no further default, so a listed 0 stays 0. Both
resolvers now mirror that (chat and vision; vision still refuses a negative value); the two tests
assert 0. Builder (ingestion, visioncanonical, server/config) ok; sidecar suite 200 OK (skipped 1).
