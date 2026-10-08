# Gate Q1 — fork retrieval through a sidecar query worker (plan v1, 2026-10-08)

Research: `query_seam_map.md` (map), `measurements.md` (M1 start-up, M2 wire, M3 Go shape). Rules: L1–L28
(`../../go_lab_rebase_prompt.md`), the seam RFC (`../../rfc_go_vision_seam.md:17,25,29`: Python owns retrieval,
fusion, rerank, grounding, answer and citations; Go authorizes, delegates, validates and persists), the Gate D
ruling (`go_migration_execution.md`: "Retrieval goes through the Python query seam in the RFC, not
`DocEngine.Search`"). Operator: the cloud chat model is never used to build test products; model egress needs
approval per destination (L14).

The query seam is staged. **Q1** (this plan): retrieval only. **Q2**: the chat stream (`async_chat` through
`chatPipelineRunner`, saved reference and `turn_state`, rf-chat's `/chats/<id>/completions`). **Q3**: real
reranker, grounding VLM and chat model. Q2 and Q3 get their own plans.

## Outcome
`POST /api/v1/retrieval` (and `/api/v1/datasets/<id>/retrieval` if registered, same handler) on fork-profile
datasets returns exactly what the fork's route returns: Go authenticates and authorizes, builds a delegation
(datasets, documents, settings snapshot, resolved models), and a long-lived sidecar query worker runs the
fork's unchanged `retrieval_test` route body; every store read passes a Go read gateway bound to the
delegation; Go checks the response's scope and returns it verbatim.

## Scope
- In: `/retrieval` on datasets that all carry a fork profile (L18); text hybrid (dense + token sparse RRF, as
  production's `sparse_model: token`), vision branch (per-dataset and legacy collections, MaxSim, SPLADE page
  sparse, RRF weights), `similarity_threshold`, `vector_similarity_weight`, `top_k`/`knn_*`,
  `rerank_candidates_count`, `document_ids`, `highlight`, `metadata` enrichment, `retrieval_by_children`,
  `label_question` rank features; rerank through a local deterministic rerank stub (`rerank_id` resolving to it).
- Refused by name (fail closed, on the deferred list): mixed fork/non-fork dataset sets; `toc_enhance`,
  `use_kg`, `keyword`, `cross_languages` (they call a chat model: Q3); `search_id` (search apps: 0 in
  production); fork-profile datasets on Go's other retrieval callers (`/datasets/search`, searchbots, Dify,
  agent retrieval tool, TOC enhance in Go chat). Fork-profile **chats** answer with a named refusal instead of
  today's `**ERROR**` (`chat_pipeline.go:933-940`) until Q2.
- Production usage (map §4): `/retrieval` itself is the dataset retrieval test; its value here is the read
  gateway, worker and models it proves before Q2 puts the chat stream on them.

## Design

### Q1-1 Query worker (process model, M1)
Start-up costs ≈25 s and 1.5 GiB RSS (M1), so a process per request is ruled out. The Go API process starts
`N` (setting `fork_sidecar.query_workers`, default 1) long-lived sidecar children in a new mode `query`
(`fork-query.v1`), lazily on first use, each serving one request at a time over length-prefixed JSON frames on
stdin/stdout. `isolate("query")` as the other modes (audit hook, cleared environment, thread caps), with a
per-request deadline (setting, default 120 s; the fork's route has none — recorded deviation) enforced by the
parent: on deadline, crash, protocol error or RSS above a bound the worker is killed and replaced, and the
request fails with a named error. Requests queue in Go with a bounded wait. Fork module state that outlives a
request (`Dealer._doc_exists_cache`, the token-sparse model cache, model client caches) behaves as in the
fork's long-lived API process; nothing a request returns depends on another request's delegation except
through that cache, which only holds doc-existence booleans keyed by doc id (pinned: a doc deleted between
requests is served as the fork serves it within `_DOC_EXISTS_TTL`).

### Q1-2 Delegation (Go → worker request)
Built by Go after the route's auth (`login_required` equivalent) and the fork's own checks re-done in Go
(`dataset_ids` required, list, accessible, same embedding model across datasets — exact fork messages,
pinned): `{request_id, tenant_id, user_id, request body (fork field names, aliases applied as the fork
applies them), datasets: [{id, tenant_id, name, embd_id, parser_config from fork_dataset_profile (L18) with
the fork's dataset keys, language, pagerank}], documents: allowed doc ids when given, models: credential-free
configs resolved by Go for embedding (Gate D resolver), vision retrieval (Gate V resolver), rerank (new
resolver, stub only in Q1), gateway URL + per-request token}`. Golden request pinned on both sides.

### Q1-3 Adapters in the worker (named, pinned; L13)
- Route body: `chunk_api.retrieval_test` with its decorators unwrapped (`__wrapped__` chain); in its module
  namespace `get_request_json` → the delegated body; `get_result`/`get_error_data_result`/
  `server_error_response` → functions returning the same `{code, message, data}` dict the fork's helpers
  serialize (pinned against the vendored helpers under a minimal Quart app context); `KnowledgebaseService.
  accessible`/`get_by_ids`/`get_by_id` → the delegation (any id outside it: refused); `DocumentService.
  get_by_ids` (existence, `search.py:1234`) and the metadata enrichment reads → a Go read endpoint scoped to
  the delegation; `resolve_model_config`/`LLMBundle` → the delegated configs (other lookups refused);
  `increase_usage_by_id` denied (index-mode adapter); `label_question` runs unchanged on its store reads.
- Store: `settings.docStoreConn` = the vendored `QdrantConnection` over the read gateway (index mode's
  `qdrant_connection`), `settings.retriever` = a vendored `Dealer` on it, `settings.DOC_ENGINE_QDRANT = True`,
  `settings.QDRANT = {sparse_model: token, sparse_vocab_size: 2**32, text_index_tokenizer: multilingual}`
  (production's values, from a lab setting pinned to them).
- Objects: `settings.STORAGE_IMPL` → a read-only object adapter over Go `/objects/get`, admitting only keys
  of the delegated datasets' inventory (rerank image loading).
- SPLADE query encoding runs locally on CPU (Gate V model snapshot); query embedding and vision query
  encoding call the jina runtime through the L14 forwarder (already approved destination); the API container
  joins the egress network the ingestor uses (compose change, pinned by the L14 probes).

### Q1-4 Read gateway (Go, per request; L15 style, M2 shapes)
Every request carries the delegation token; Go answers or forwards only:
- `GET /collections/{c}/exists` and `GET /collections/{c}` for `c` ∈ {`ragflow_<t>` of delegated tenants,
  `ragflow_<t>_<kb>_vision` and the legacy `ragflow_<t>_vision` of delegated vision datasets}.
- `PUT /collections/{c}/index` (M2 step 2, `_ensure_text_indexes`): never forwarded; Go answers success only
  when the collection already has exactly that payload index (read from the live schema), otherwise refuses
  with a named error (query time never changes schema; ingestion creates it — pinned that lab ingestion does).
- `POST …/points/query` in the recorded shapes only (text hybrid: dense + sparse prefetch, RRF; vision:
  `vision_dense` prefetch + `vision_late` nearest; vision sparse nearest), strict parse; every filter at every
  level must carry `kb_id` match-any ⊆ the delegated datasets (vision: the collection's own dataset), the
  fork's exclusion clauses, and, when the delegation names documents, `doc_id` ⊆ them; `with_vector` false;
  limits within the delegated bounds.
- `scroll`/`retrieve`/`count` shapes used by `retrieval_by_children`, `label_question`, group hydration and
  display annotation, and rerank image loading: recorded in slice Q1-a (realistic payloads with groups,
  children, images; stub reranker) and admitted only as recorded, with the same scope rules.
- Everything else (writes, deletes, other collections, unscoped filters): refused, named, logged.
- Response check: every returned chunk's `dataset_id` ⊆ delegated datasets and `document_id` ⊆ allowed
  documents before Go returns the body.

### Q1-5 Go wiring
`datasetsHandler.SearchDatasets` (`router.go:334`): if every requested dataset has a fork profile → delegate
to the query worker and return its `{code, message, data}` verbatim; if none → upstream path unchanged; mixed
→ named refusal. Other retrieval callers check the profile and refuse by name. `RetrievalResult` projection
(M3) is not needed for `/retrieval` (verbatim body); it is defined only when Q2 needs it.

### Q1-6 Rerank stub
A deterministic rerank server (same stub container as the chat stub, new kind) answering the jina/vLLM rerank
API with scores as a pure function of (query, document) text; image inputs hashed into the score. A tenant
rerank model row points at it. Real `jina-reranker-m0` is Q3 (operator decision on egress to a shared
production GPU service).

## Invariants
L29 (new): fork retrieval runs as the fork's route body in a long-lived `query` worker under named adapters;
Go authorizes and delegates; the read gateway admits only recorded query shapes scoped to the delegation and
never forwards a write; responses are scope-checked and returned verbatim. Amended: L17 (Qdrant `DocEngine.
Search` stays refused; fork retrieval goes through L29), L14 (API container joins the model egress network),
L22 (a long-lived worker beside the per-job child).

## Acceptance
1. Unit + sidecar tests; every pin mutation-checked; shared golden delegation and response both sides; worker
   lifecycle (deadline kill, crash replace, protocol error, queue bound, RSS bound).
2. Gateway: each refused shape named (write, other collection, filter without `kb_id`, `kb_id` outside the
   delegation, `doc_id` outside, `with_vector` true, unrecorded endpoint), plus a two-user check (user B's
   delegation cannot read user A's dataset even with a forged filter).
3. Oracle on one small production vision dataset, exported read-only into `qdrant-go` (D6 precedent; text +
   its vision collection; not TCM): query set = stored `turn_state.retrieval_query` of that dataset's dialogs
   (or a fixed list if none); query vectors recorded once from the jina runtime and replayed to both sides by
   an embedding stub. Compare (a) the lab worker's gateway request bodies with a host-run harness executing
   the vendored route against production Qdrant read-only (usage accounting and Redis denied, never inside
   `ragflow_test`): equal after collection-name mapping; (b) ranked ids and scores of the responses: equal,
   with `exact=true` brute-force recomputation on the lab side as arbiter for HNSW ties; (c) rerank stub
   request hashes equal. Stored production `similarity` is not a score oracle (F-Q-7).
4. Sparse: exported points carry migrated token-sparse vectors, so (b) covers the sparse leg; lab-ingested
   points carry none (F-Q-3, same as production's refactored executor) — recorded, not changed here.
5. Refusals live: mixed datasets, `toc_enhance`/`use_kg`/`keyword`/`cross_languages`/`search_id`, fork-profile
   chat (named refusal, not `**ERROR**`), other retrieval routes on fork datasets.
6. No cloud model call: rerank stub transcripts cover every rerank; no chat model configured for Q1 paths.
7. Review: gpt-6.1-sol on this plan, then each slice diff.

## Slices
Q1-a probe the remaining read shapes (children, groups, tags, rerank images) + the response-helper pin;
Q1-b `query` mode, worker framing, adapters, golden; Q1-c Go read gateway + object/doc read endpoints; Q1-d Go
worker pool, delegation, handler wiring, refusals, egress network; Q1-e rerank stub, export, harness,
acceptance; ledger and rebase prompt.

## Operator decisions (bundled; Q1 does not block on them)
- Q3: lab egress to production's `jina-reranker-m0` (shared GPU) and to the grounding VLM / chat model for
  query tests (allowed "later" for grounding and chat tests).
- Q2: rf-chat's `/api/v1/chats/<id>/completions` route (upstream removed the alias by design; rf-chat needs it).
- Memory: each query worker holds ≈1.5 GiB (M1); default one worker in the API container.
