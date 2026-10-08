# Review — Gate Q1 plan v1 (`gate_q1_plan_v1.md`, commit 5e83b008b)

Reviewer: codex gpt-6.1-sol (profile: default), every finding re-verified in-model against the cited
code; findings marked "in-model" were found during that verification and are not in the Codex output.
Read-only review; no file other than this one was changed; no model was called.

Scope read: the plan; `query_seam_map.md`, `measurements.md`, `wire_probe.py`; L13–L28
(`../../go_lab_rebase_prompt.md`), RFC (`../../rfc_go_vision_seam.md`), ledger, AGENTS.md; vendored
`chunk_api.py`, `api_utils.py`, `api/apps/__init__.py`, `search.py`, `qdrant_conn.py`, `tag.py`,
`graphrag/utils.py`, `doc_metadata_service.py`, `knowledgebase_service.py`, `llm_service.py`,
`tenant_llm_service.py`, `redis_conn.py`; `canonical_bootstrap.py`, `canonical.py`, `canonical_index.py`;
Go `router.go`, `handler/dataset.go`, `chat_pipeline.go`, `nlp/retrieval.go`; `docker/compose.go-app.yml`.

Paths below: `V/` = `vision_sidecar/vendor/`, `plan:` = `gate_q1_plan_v1.md` line.

## Findings

### F1 — High — `isolate("query")` cannot host a long-lived worker (in-model)
- Claim (plan:41): the query worker runs under `isolate("query")` "as the other modes".
- Evidence: `vision_sidecar/canonical_bootstrap.py:148` has budgets for `canonical`, `index`, `plan` only;
  `:182-192` sets one process-lifetime `signal.alarm(wall)` and a cumulative `RLIMIT_CPU = wall × cpus`;
  `:180` sets `oom_score_adj 1000`. All three are one-shot-process semantics.
- Failure: a worker that serves many requests is killed by SIGALRM at `wall` seconds of lifetime, or by
  SIGXCPU once its accumulated CPU passes the cap, independent of the parent's per-request deadline;
  requests in flight at that moment fail with a crash, not the named deadline error.
- Fix: define a query-mode isolation: per-request re-armed alarm (or none, parent-enforced only), no
  lifetime `RLIMIT_CPU` (or a recycle count below it), and state the start-up budget separately from the
  request deadline (the lazy first start costs ≈25 s, M1). Pin both in the lifecycle tests.

### F2 — High — Gateway refusals become ordinary exceptions that fork code swallows; "fail closed, named" does not hold (in-model)
- Claim (plan:42-44, 93): refused shapes fail the request with a named error; Go returns the worker
  body verbatim after a scope check.
- Evidence: a gateway HTTP refusal reaches the worker as a qdrant-client exception (`Exception`), and
  the fork catches it silently on several paths: `V/rag/utils/qdrant_conn.py:1159-1164` (`index_exist`
  → False, i.e. "collection absent", empty branch); `:832-845` (`_ensure_text_indexes`, debug log);
  `V/api/db/services/doc_metadata_service.py:1270-1272` (metadata → `{}`); `V/rag/nlp/search.py:448-455`
  (vision model load failure → vision skipped); `:1079-1081` (group display annotation skipped);
  `:2078-2086` (rerank image → text-only); `:2097-2110` (rerank failure → RRF order). Only
  `SideEffectDenied` is a `BaseException` (`vision_sidecar/canonical.py:35`); HTTP refusals are not.
- Failure: a refused `GET /collections/ragflow_<t>_<kb>_vision/exists` (e.g. an allowlist computed
  wrongly) returns a well-formed text-only response with code 0; Go's response scope check passes; the
  user gets a silently different result than the fork and no named error exists anywhere.
- Fix: the gateway records every refusal per delegation token; Go fails the request with the named
  error whenever any refusal occurred, regardless of the worker's body. In-process adapters refuse with
  `SideEffectDenied`. Acceptance 2 must assert the request-level failure, not only the gateway log.

### F3 — High — Model resolution adapters name the wrong functions and the delegated KB row lacks fields (Codex #1, verified)
- Claim (plan:56, 66): `resolve_model_config`/`LLMBundle` → delegated configs, "other lookups refused";
  dataset rows carry `{id, tenant_id, name, embd_id, parser_config, language, pagerank}`.
- Evidence: embedding resolution is `_resolve_kb_embedding_model_config` → `get_model_config_by_id` /
  `get_model_config_from_provider_instance` and reads `kb.tenant_embd_id`
  (`V/api/apps/restful_apis/chunk_api.py:223-226`); vision resolution is `get_vision_model_config_by_name`
  / `get_model_config_by_id` (`V/rag/nlp/search.py:461-483`); `validate_dataset_embedding_models` calls
  `get_composite_model_name_by_ids` and swallows its failure (`V/api/db/services/knowledgebase_service.py:87-90`);
  `accessible` reads `status`, `permission` and joined tenants (`:571-592`). `tenant_embd_id` is not in
  the delegated row.
- Failure: every request fails on `kb.tenant_embd_id` or a denied lookup; if the vision lookup is
  refused with an ordinary exception, vision is silently skipped (F2).
- Fix: list every lookup the route reaches with its adapter (`get_model_config_by_id`,
  `get_model_config_from_provider_instance`, `get_vision_model_config_by_name`,
  `get_composite_model_name_by_ids`, `get_tenant_default_model_by_type` → refused), and the complete row
  shape (`tenant_embd_id`, `status`, `permission`, …). Build runtime configs in the worker with
  `api_key` from the secret file as index mode does (`canonical_index.py:604-607`); keep keys out of frames.

### F4 — High — `document_ids` membership read is not adapted (Codex #2, verified)
- Claim (plan:25, 63-65): `document_ids` is in scope; adapters cover `accessible/get_by_ids/get_by_id`
  and `DocumentService.get_by_ids`.
- Evidence: `chunk_api.py:439-443` calls `KnowledgebaseService.list_documents_by_ids(kb_ids)`, a SQL join
  (`knowledgebase_service.py:199-208`).
- Failure: every document-scoped request hits the denied database.
- Fix: a delegation-backed `list_documents_by_ids` adapter; pin "The datasets don't own the document …".

### F5 — High — `label_question` reads tag datasets outside the delegation and Redis (Codex #3, verified)
- Claim (plan:26, 67): `label_question` rank features in scope and "runs unchanged on its store reads";
  plan:46-48 says only the doc-existence cache carries cross-request state.
- Evidence: `V/rag/app/tag.py:123-142` reads `parser_config.tag_kb_ids`, calls
  `KnowledgebaseService.get_by_ids(tag_kb_ids)`, `all_tags_in_portion`/`tag_query` over those KBs (their
  tenants' collections, `V/rag/nlp/search.py:2784-2809`), and `get_tags_from_cache`/`set_tags_to_cache`
  (`V/rag/graphrag/utils.py:272-290`, Redis, 600 s TTL, key = hash of kb ids). The worker's inert config
  has `redis: {}` (`canonical_bootstrap.py` `write_inert_config`).
- Failure: a dataset with `tag_kb_ids` is refused by the KB adapter (outside delegation) or by the
  gateway's `kb_id ⊆ delegated` rule; admitting the tag KBs implicitly widens authorization; the
  production 600 s Redis cache makes production results depend on earlier requests, which the lab does not reproduce.
- Fix: either refuse `tag_kb_ids` datasets by name in Q1, or add an explicit tag-read capability to the
  delegation (tag KB ids, their tenants, read-only aggregation shapes) plus a named Redis adapter, and
  record the cache difference. Correct plan:46-48.

### F6 — High — `meta_data_filter` (auto/semi_auto) calls a chat model and is neither in scope nor refused (Codex #4, verified)
- Evidence: `chunk_api.py:446-454` resolves a chat model and builds `LLMBundle`; `apply_meta_data_filter`
  calls `gen_meta_filter(chat_mdl, …)` (`V/common/metadata_utils.py:245, 267`).
- Failure: violates "no cloud chat model in tests", or fails through an unnamed lookup.
- Fix: refuse `meta_data_filter.method ∈ {auto, semi_auto}` by name before model resolution; add to
  acceptance 5. Decide `metadata_condition` and manual `meta_data_filter` explicitly (see F7).

### F7 — High — Metadata reads go to `ragflow_doc_meta_<tenant>` (not allowlisted), through the peewee model, and create the collection on miss (in-model)
- Claim (plan:25, 65, 80-81): metadata enrichment in scope; reads → "a Go read endpoint"; gateway admits
  only text and vision collections.
- Evidence: `enrich_chunks_with_document_metadata` → `DocMetadataService.get_metadata_for_documents`
  (`V/api/utils/reference_metadata_utils.py`, `doc_metadata_service.py:1237-1272`) → `_search_metadata`:
  `Knowledgebase.get_by_id` on the peewee model (`:263`, not the service class), `index_exist` on
  `ragflow_doc_meta_<tenant>` (`:128`, `:271`) and `create_doc_meta_idx` when absent (`:272-277`, a
  collection create at query time). `metadata_condition` and manual `meta_data_filter` go through
  `get_flatted_meta_by_kbs` (`:905-935`, same model call and collection). Exceptions are swallowed (`:1270`).
- Failure: if the plan's "Go read endpoint" adapter replaces only `get_metadata_for_documents`, the
  `metadata_condition` path still reaches the denied DB/unlisted collection; any refusal yields `{}`
  silently (F2). In the oracle harness (F12) the create is a production write.
- Fix: name adapters for both `get_metadata_for_documents` and `get_flatted_meta_by_kbs` backed by Go's
  native metadata store (L17: `ragflow_doc_meta_<tenant>` is Go-native), or refuse `metadata_condition`
  by name; never admit the create. Export the doc-meta points for the oracle dataset.

### F8 — High — Identity reads (`retrieve`) cannot follow filter-based scope rules (Codex #5, verified)
- Claim (plan:87-92): every filter must carry `kb_id ⊆ delegation`; `with_vector` false; scroll/retrieve
  admitted "with the same scope rules".
- Evidence: `retrieval_by_children` → `QdrantConnection.get` (`V/rag/nlp/search.py:2908`) sends point ids
  with no filter, ignores `dataset_ids`, and asks for the `dense` vector
  (`V/rag/utils/qdrant_conn.py:1166-1189`).
- Failure: the rule refuses valid parent substitution; relaxing it lets the worker read any point id in
  the shared tenant collection; the final response check runs after the worker already holds the payload.
- Fix: a separate admission rule for retrieve: Go fetches, checks every returned payload's `kb_id`
  (and `doc_id` against the allowed documents) before returning it to the worker, and states which vectors
  are allowed (the fork asks for `dense`).

### F9 — High — Common query shapes are not recorded; strict parse turns fork results into errors (in-model)
- Claim (plan:85-89): `points/query` admitted only in the M2 shapes.
- Evidence: M2 used `Dealer.retrieval` directly with a fake that always returns hits (`wire_probe.py`),
  so it never exercised: the zero-hit retry (`V/rag/nlp/search.py:1567-1584`: filter-only search when a
  `doc_id` filter exists, else a min_match 0.1 / similarity 0.17 retry); the `doc_id` filter of
  `document_ids`/`metadata_condition` (incl. the `["-999"]` sentinel, `chunk_api.py:481-482`); `must_not
  {exists: compile_kwd}` when `include_knowledge_compilation` is false (`chunk_api.py:518-520, 566`); the
  `weighted_sum` dense+text fallback when the token-sparse query is empty (`search.py:1549-1550`); page > 1
  offsets; multi-tenant `idx_names`; the route's `label_question` rank features.
- Failure: any query with no hit above threshold (common) sends the retry shape, the gateway refuses,
  `server_error_response` returns `{code: 100, message: repr(e)}` where the fork returns `{code: 0, data:
  {total: 0, …}}`.
- Fix: extend Q1-a to drive the unwrapped route (not `Dealer.retrieval`) through every branch above and
  admit those shapes, or refuse the request parameters that produce them by name before delegation.

### F10 — High — Three-stage vision search is admitted at ingest but its query shape is not (Codex #6, verified)
- Evidence: L25 admits any `vision_search_stages` (`../../go_lab_rebase_prompt.md:748`); the three-stage
  query nests a `vision_global` prefetch (`V/rag/utils/qdrant_conn.py:710-723`); M2 recorded two-stage only.
- Fix: record and admit the stage/pooling/quantization variants L25 admits, or refuse them by name at query time.

### F11 — High — `doc_aggs` is outside the response scope check (Codex #7, verified)
- Claim (plan:94-95): the check covers each returned chunk's `dataset_id`/`document_id`.
- Evidence: `doc_aggs` is built from the whole fused candidate pool, not the page
  (`V/rag/nlp/search.py:2698-2717`), entries `{doc_name, doc_id, count}`; the route renames keys only in
  `chunks` (`chunk_api.py:587-596`).
- Fix: check every `doc_aggs[].doc_id` against the delegation's documents too, without rewriting the body.

### F12 — High — Authorization is not rechecked at return time; the delegation lacks the RFC's epoch and cancellation (Codex #8, verified)
- Evidence: RFC (`../../rfc_go_vision_seam.md:29`): the delegation is short-lived and carries an
  authorization epoch and cancellation; "Go rechecks revocation, membership, cited chunk scope and
  snapshot identity before accepting the terminal event". Plan:51-57 has no epoch, expiry or
  cancellation; plan:94-95 checks against the delegation as built.
- Failure: access revoked (team membership removed, dataset deleted or invalidated) while the request
  queues (plan:44) or runs (≤120 s) is still answered.
- Fix: add epoch/expiry/cancellation to the delegation; revalidate access before releasing the body;
  in-flight revocation test beside the two-user test.

### F13 — High — Go's `SearchDatasets` serves both `/retrieval` and `/datasets/search`; the wiring contradicts the refusal list (in-model)
- Claim: plan:98-100 delegates inside `datasetsHandler.SearchDatasets`; plan:29 refuses fork-profile
  datasets on `/datasets/search`.
- Evidence: `internal/router/router.go:334` (`v1.POST("/retrieval", …SearchDatasets)`) and `:373`
  (`datasets.POST("/search", …SearchDatasets)`). The fork keeps `/datasets/search` on a different route
  (`V/api/apps/restful_apis/chunk_api.py:386-387` comment). The handler first binds a typed Go struct
  and answers Go messages ("question is required", "kb_id is required", `internal/handler/dataset.go:1085-1125`).
- Failure: as written, `/datasets/search` on fork datasets runs the fork's `/retrieval` body (wrong route
  semantics) instead of the named refusal; typed binding rejects bodies with Go messages before the
  fork's checks run, so "exact fork messages" cannot hold.
- Fix: branch on the route (separate handler for `/retrieval`), read the raw JSON body for delegation,
  and pin `/datasets/search` on fork datasets to the named refusal.

### F14 — High — The oracle harness against production Qdrant would write to production (Codex #10, extended in-model)
- Claim (plan:125-127): host-run harness on the vendored route against production Qdrant read-only;
  "usage accounting and Redis denied".
- Evidence: the unchanged query path sends `PUT /collections/{c}/index` (`V/rag/utils/qdrant_conn.py:832-845`,
  called at `:1426`, recorded in M2 step 2), may `PATCH` the collection (`_ensure_sparse_schema`, `:821-830`),
  and metadata enrichment creates `ragflow_doc_meta_<tenant>` when absent (`doc_metadata_service.py:271-277`).
  `LLMBundle` construction reads `TenantLangfuseService` and, for a tenant with Langfuse keys, calls
  Langfuse (`V/api/db/services/tenant_llm_service.py:723-735`) — an external write path.
- Failure: the "read-only" oracle issues schema writes to production Qdrant and may create traces in
  production's Langfuse; this violates the production boundary (CLAUDE.md "never change it otherwise").
- Fix: put the harness behind a recording read-only proxy that blocks every non-read method (answering the
  PUT index like the lab gateway answers it, from the live schema), adapt `TenantLangfuseService` as index
  mode does (`canonical_index.py:567`), and state which production SQL reads the harness makes (read-only,
  permitted) or which it replaces with adapters.

### F15 — High — A point-only export is not a sufficient lab fixture (Codex #11, verified)
- Evidence: candidates are pruned by SQL document existence (`V/rag/nlp/search.py:1234-1264`, call at
  `:1259`, via the plan's Go existence endpoint over lab MySQL); multimodal rerank loads images through
  `STORAGE_IMPL` (`:2064-2080`), and the plan's object adapter admits only inventoried keys (plan:72-73).
- Failure: exported doc ids have no lab document rows, so every candidate is pruned; images are absent
  from the lab inventory, so rerank falls back to text-only silently (F2).
- Fix: specify lab KB/profile/document rows with production ids and settings, the doc-meta points (F7)
  and the image objects with inventory entries; production SQL/MinIO reads only.

### F16 — High — A one-dataset export changes sparse IDF statistics (Codex #12, verified)
- Evidence: both sparse vectors use `Modifier.IDF` (`V/rag/utils/qdrant_conn.py:359-363`); Qdrant computes
  IDF over the collection, not the filter. `ragflow_<tenant>` holds all of the tenant's datasets; the legacy
  `ragflow_<tenant>_vision` too.
- Failure: oracle (b) "ranked ids and scores equal" fails (or passes by accident) because sparse
  ranks — and through RRF the fused scores and rerank inputs — differ from production for identical points.
- Fix: export the whole tenant collection(s) the query reads, or split the oracle into (i) request-body
  equality and (ii) route-level parity with replayed backend responses, and treat subset retrieval separately.

### F17 — Medium — Lab-side `exact=true` cannot arbitrate production's approximate misses (Codex #13, verified)
- Evidence: no query path sets `exact` (`V/rag/utils/qdrant_conn.py`, no `exact` search param anywhere);
  a rebuilt HNSW graph changes candidates beyond ties.
- Fix: compare exact on both sides for semantic equality, and report approximate recall separately; or
  replay identical backend candidates into both routes.

### F18 — Medium — The response helpers do not produce a uniform `{code, message, data}` (Codex #9, extended in-model)
- Evidence: `get_result` emits `{code, data}` on success and `{code, message}` on error;
  `get_error_data_result` emits `{code, message}` (`V/api/utils/api_utils.py:388-422`).
  `server_error_response`'s 401 branch sets an HTTP status on a Quart response (`:143-146`); without an app
  context `_safe_jsonify` returns a dict (`:57-60`), the attribute set fails inside its `try`, and the
  branch falls through to `EXCEPTION_ERROR` with `repr(e)`.
- Fix: pin each helper's field presence and HTTP status separately (success, data error, exception, 401),
  and say whether Go reproduces the 401 status; drop "{code, message, data}" from plan:62 and plan:99.

### F19 — Medium — Egress and stub topology changes are incomplete (in-model)
- Claim (plan:76, 104): the API container joins the model-egress network; the rerank stub lives in the chat-stub container.
- Evidence: `docker/compose.go-app.yml`: `admin` uses `network_mode: "service:api"`, so it gains the same
  egress; the comment on `chat-stub` says "only the ingestor joins it; the api and admin do not". L14
  (`go_lab_rebase_prompt.md:295-313`) says the index sidecar joins only `index` and `model-egress` and
  requires the probes after any topology change.
- Failure: the API's worker cannot reach the rerank stub; the admin server acquires a production-runtime route unrecorded.
- Fix: amend L14 for the API (and the admin's shared namespace) or move the admin out of the API's
  namespace; add the chat-stub network for the API; add the gateway, forwarder and rerank-stub endpoints to
  the query worker's audit allowlist; repeat the negative probes from the API namespace.

### F20 — Medium — Usage accounting is a fork behaviour the lab drops; delegated configs must carry no `id` (in-model)
- Evidence: `LLMBundle` calls `TenantLLMService.increase_usage_by_id` when `model_config["id"]` is set
  (`V/api/db/services/llm_service.py:313, 332, 380`); the index-mode deny raises `SideEffectDenied`
  (`canonical_index.py:492-493`), so any delegated config with an `id` aborts the request.
- Fix: state that delegated configs omit `id` (as `canonical_index.py:465` does) and record the
  deviation (production counts query-embedding and rerank tokens; the lab does not), or have Go apply the
  usage as the single writer.

### F21 — Low — "The fork's route has none" (deadline) is incorrect (in-model)
- Evidence: `V/api/apps/__init__.py:74` sets Quart `RESPONSE_TIMEOUT` 600 s (env-overridable).
- Fix: record the 120 s deadline as a deviation from 600 s.

### F22 — Low — Serialized worker is an unrecorded behaviour change (in-model)
- Evidence: plan:39-44: default one worker, one request at a time, queue in Go; the fork serves the async
  route concurrently.
- Fix: record the throughput/latency deviation and the queue-wait error; pin that queue wait does not
  consume the request deadline, and that the lazy start (≈25 s, M1) is outside it.

### F23 — Low — Existence endpoint must answer the global fact (in-model, SUSPECTED)
- Evidence: `_doc_exists_cache` is process-wide and keyed by doc id only; a cached `False` is served for
  120 s (`V/rag/nlp/search.py:1243-1264`).
- Failure (if the endpoint answers "absent" for ids outside the current delegation): another user's
  request prunes its own chunk for 120 s.
- Fix: the endpoint returns plain existence (the fork's semantic) for ids the gateway already admitted, or
  the adapter keys the cache per delegation; pin it with two sequential delegations.

### F24 — Low — Anchor (plan:65)
- `search.py:1234` is the `_existing_doc_ids` definition; the `DocumentService.get_by_ids` call is `:1259`.

## Verified clean
- Anchors: `chat_pipeline.go:933-940` (`**ERROR**` on retrieval failure), `router.go:334`,
  `nlp/retrieval.go:79-83` (`RetrievalResult`), RFC lines 17/25/29, `_DOC_EXISTS_TTL = 120.0`
  (`search.py:87`), M2's PUT index at `qdrant_conn.py:832-845` / `:1426`.
- Unwrapping: `login_required` (`V/api/apps/__init__.py:262-263`) and `add_tenant_id_to_kwargs`
  (`V/api/utils/api_utils.py:243-253`) both use `functools.wraps`, so the `__wrapped__` chain reaches the
  body; `tenant_id` is `current_user.id`. The body itself reads no `request`, `current_user` or `g`;
  `get_request_json` is its only request access, and `_safe_jsonify` works without an app context.
- `settings.QDRANT` values match M2; lab collections created through the vendored `create_idx` carry both
  sparse vectors and the text index, so `_ensure_sparse_schema` does not PATCH on lab collections.
- No objection to CPU SPLADE in the API container or to one ≈1.5 GiB worker under the 12 GiB `mem_limit`.
- No cloud model was called in this review.

## Tests touched
None (plan review).

## Verdict
**DO NOT SHIP** (Codex: DO NOT SHIP; in-model verification agrees).

Block v2 (plan text must change before any slice): F1 (process model), F2 (refusal surfacing), F3/F4/F7
(adapter inventory incl. peewee-model calls and the doc-meta collection), F5/F6 (tag KBs, meta filter
chat path), F8/F9/F10 (gateway rules: identity reads, unrecorded shapes, three-stage vision), F11/F12
(response scope incl. `doc_aggs`, return-time revocation), F13 (handler shared with `/datasets/search`),
F14/F15/F16 (oracle: production writes, fixture, IDF).
Edits in v2 without redesign: F17–F24.
