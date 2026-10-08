# Gate Q1 — fork retrieval through a sidecar query worker (plan v2, 2026-10-08)

Supersedes v1 after review round 1 (`review_gate_q1_plan_v1.md`: DO NOT SHIP, F1–F24). Evidence, all measured:
`measurements.md` (M1–M3), `q1a/inventory.md` (29 branches + 32 fault injections of the unwrapped fork route;
shapes S1–S23; adapter list; swallowed-exception table), `query_seam_map.md`. Rules: L1 as amended by the operator
on 2026-10-08 (the lab may change the fork's part to work with upstream; no working production function is retired;
vendored changes are recorded), L2–L28, the seam RFC (Python owns retrieval, fusion, rerank; Go authorizes,
delegates, validates, persists).

Staging unchanged: **Q1** retrieval, **Q2** the chat stream, **Q3** real reranker / VLM / chat model.

## Decision: the route shell in Go, the retrieval core in the worker (option B)
The inventory shows the fork's route body can only be loaded through `import api.apps` (every blueprint,
`init_settings()`, a reachable Qdrant and `minio.host` at import; 18.6–22.3 s, ≈1.83 GiB), and its shell is thin:
request aliasing, `dataset_ids` checks, `accessible` + team join, embedding-model agreement,
`list_documents_by_ids`, `search_id`, the key rename, `pop("vector")`, the response helpers. Under the amended L1
the shell moves to Go (pinned by a shared golden against the fork's route), and the worker runs only the fork's
computation: `Dealer.retrieval`, `retrieval_by_children`, `label_question`. This removes F13 (handler conflation is
resolved by a dedicated handler), F18 (no Quart helpers), and most of F3/F4 (no route-level ORM).

## Outcome
`POST /api/v1/retrieval` on datasets that all carry a fork profile answers as the fork's route does (same request
fields and aliases, same validation messages, same response JSON incl. key mapping and `doc_aggs`), computed by the
fork's unchanged retrieval core in a long-lived worker, every store read through a Go read gateway bound to the
request's delegation, every refusal surfacing as an error.

## Scope
- In: text hybrid (dense + token sparse RRF, production's `sparse_model: token`), zero-hit retry (S-shapes incl. the
  `document_ids` filter-only scroll), vision branch (per-dataset and the legacy tenant-wide collection, existence
  guarded as in the fork; MaxSim + SPLADE; the 3-stage `vision_global` shape is admitted as recorded since lab
  ingestion can create it — production uses 2 stages), `similarity_threshold`, `vector_similarity_weight`,
  `top_k`, `knn_*`, `rerank_candidates_count`, `document_ids`, `highlight`, paging (local), `retrieval_by_children`,
  `label_question` with empty `tag_kb_ids`, team-shared datasets, rerank through a local deterministic stub.
- Refused by name (deferred list; all unused in production, map §4 and the 2026-10-08 SELECTs): `toc_enhance`,
  `use_kg`, `keyword`, `cross_languages`, `meta_data_filter` auto/semi_auto (each needs a chat model: Q3);
  `metadata_condition` and response metadata enrichment (0 production dialogs; never create
  `ragflow_doc_meta_<t>`); datasets with non-empty `tag_kb_ids` (0 in production; reads outside the delegation);
  `search_id` (0 search apps); mixed fork/non-fork dataset sets; fork-profile datasets on Go's other retrieval
  callers (`/datasets/search`, searchbots, Dify, agent tool, TOC enhance). Fork-profile chats get a named refusal
  instead of `**ERROR**` until Q2.
- Mirrored as measured, recorded: `doc_aggs` over the whole candidate pool (F11 is fork behaviour; the scope check
  covers it, below), duplicate chunk ids when both vision collections hold the same dataset's points (only with a
  legacy collection; production has none since 2026-06-01).

## Design

### Q1-1 Go route shell (`/retrieval` only, own handler; F13)
A dedicated handler for `POST /api/v1/retrieval` (and `/datasets/<id>/retrieval` if the fork exposes it — verify
and pin), reading the raw body with the fork's aliases (`doc_ids`→`document_ids`, `size`→`page_size`, path
`dataset_id`), the fork's checks and messages in the fork's order (`dataset_ids` required/list, `accessible` incl.
team membership via the tenant join, same embedding model, `document_ids` belong to the datasets — the fork's
`list_documents_by_ids` semantics, page/size/top_k/threshold/`rerank_candidates_count` validation), then the
delegation (Q1-3), then the response: `pop("vector")`, the fork's key mapping, `get_result` envelope with HTTP 200
(F18: every fork helper answers 200 except the 401 path). Shared golden: request→response pairs recorded from the
vendored route (the inventory probe's harness) asserted by Go and by a sidecar test. `datasetsHandler.SearchDatasets`
keeps `/datasets/search` and refuses fork-profile datasets there by name.

### Q1-2 Query worker (F1, F21, F22)
- Long-lived children of the API process, `fork_sidecar.query_workers` (default 1), started at API start (start-up
  ≈20 s is not charged to any request; until ready, requests wait within their deadline or fail named).
- `isolate("query")`: a vendored-bootstrap change (recorded under L1): start-up budget separate from request
  budgets; no process-lifetime `alarm` and no cumulative `RLIMIT_CPU`; per request the parent enforces the
  deadline (setting, default 600 s = the fork's Quart `RESPONSE_TIMEOUT`, F21) and kills/replaces the worker on
  deadline, crash, protocol error or RSS over a bound; the request fails named. One request at a time per worker
  (recorded throughput difference: the fork serves concurrently; F22), bounded queue in Go.
- Imports: `rag.utils.qdrant_conn`, `rag.nlp.search`, `rag.app.tag`, model modules — not `api.apps`
  (measured separately before slice Q1-b; M1's 23–25 s covered `dialog_service`, which Q2 will add).
- Cross-request state: `Dealer._doc_exists_cache` holds plain existence booleans (F23: the existence endpoint answers
  existence, never "absent" for an out-of-scope id); model client caches; nothing else outlives a request (pinned
  by a two-request test: user B's request after user A's returns nothing of A's).

### Q1-3 Delegation and adapters (inventory §(a); F3, F4, F20)
Go sends `{request_id, deadline, epoch, tenant_ids, kb rows, documents, models, gateway token, params}`:
- kb rows with exactly the columns read (`id`, `tenant_id`, `status`, `embd_id`, `tenant_embd_id`, `permission`,
  `parser_config` from `fork_dataset_profile` (L18)) → `KnowledgebaseService.get_by_ids`/`get_by_id`;
- models resolved by Go, credential-free (keys from the secret files): embedding (incl. the provider-instance and
  legacy numeric `tenant_embd_id` paths — 2 and 1 of 25 production KBs, pinned), vision retrieval
  (`get_vision_model_config_by_name`), SPLADE snapshot (`get_vision_sparse_model`), rerank stub
  (`resolve_model_config`); `get_composite_model_name_by_ids` and `get_model_config_by_id` answered from them;
  `TenantLLMService.model_instance` unwrap and the Langfuse stub (index-mode adapters); configs carry no `id`, so
  usage accounting is not reached — production counts usage per query; recorded deviation (F20);
- `DocumentService.get_by_ids(...).dicts()` → a Go existence endpoint scoped to the token (F23 rule above);
- `settings.STORAGE_IMPL.get(bucket=kb_id, fnm)` → Go object read admitting only inventory keys of delegated
  datasets (rerank images);
- every other ORM, Redis or socket access denied (the audit hook; Redis is only reached by refused branches,
  inventory §(c)).

### Q1-4 Read gateway (inventory S1–S23; F2, F7–F12, F14)
- Admitted only as recorded, strict parse, every **leaf** prefetch/filter carrying `kb_id` ⊆ the delegation (vision:
  the collection's own dataset) and, when the delegation names documents, `doc_id` ⊆ them; collections limited to the
  delegated tenants' text collections and the delegated datasets' vision collections (per-dataset and legacy).
- `retrieve` by ids without filter (S-shape of `retrieval_by_children`, F8): Go fetches, then returns only points
  whose payload `kb_id` ⊆ delegation; any other point fails the request (not filtered silently).
- `PUT …/index` (one per `search()`): answered by Go from the live schema, never forwarded; mismatch → refusal.
- Refusals surface (F2): the vendored `QdrantConnection` (recorded L1 change) raises a dedicated
  `GatewayRefused` that the fork's broad `except` clauses do not swallow (it derives from `BaseException`, like
  `TaskCanceledException`'s treatment, or is re-raised at the measured swallow sites — decided in Q1-b by test
  against every swallow site in inventory §(d)); and Go keeps a per-token refusal ledger and fails the response if
  any refusal occurred, even if the worker returned code 0.
- Response scope check (F11): every chunk's `dataset_id`/`document_id` and every `doc_aggs[].doc_id` ⊆ delegation.
- Epoch (F12): the delegation carries the authorization epoch and expiry; Go re-checks dataset access and
  membership before releasing the response; a revocation mid-request fails it.

### Q1-5 Rerank stub and egress (F19)
Deterministic rerank server (the chat-stub container, new kind) scoring as a pure function of (query, text, image
digest). The API container joins the egress network for the jina runtime and the stub network; the admin service
shares the API network namespace and is checked by the L14 probes (no new reach for admin beyond what the API has;
if it cannot be separated, recorded). L14 amended.

## Oracle (F14–F17)
- Dataset: one small production vision dataset (not TCM), exported read-only into `qdrant-go` together with the
  SQL rows the core needs (kb row, document rows for existence, object inventory and the page/crop images rerank
  reads) — F15.
- Harness: the vendored core (same adapters) on the host against production Qdrant through a **read-only proxy that
  blocks every write** (the `PUT index` is answered locally), Langfuse stubbed, no usage accounting, no Redis — F14.
- Query vectors recorded once from the jina runtime and replayed to both sides.
- Compare: (a) gateway request bodies equal after collection-name mapping; (b) ranked ids equal and dense-leg scores
  equal; sparse-leg and fused scores are **not** gated because IDF is collection-wide and the lab holds a subset
  (F16) — drift reported; (c) `exact=true` on both sides, approximate-vs-exact recall reported separately (F17);
  (d) rerank stub request hashes equal. Stored production `similarity` is not a score oracle (F-Q-7).

## Fork defects recorded with this plan
- F-Q-8: the grounding vision-vector read needs `image_width`, which no stored vision point has (0 of 8 production,
  0 of 6 lab collections); with it present `get_fields` stringifies it and `search.py:812` raises `TypeError` (code
  100). Unreachable on current data; Q2 owns grounding.
- F-Q-9: `json_repair.JSONDecodeError` does not exist (0.35.0 production, 0.60.1 lab), so that `except` clause fails
  in the `use_kg` path.

## Invariants
L29 (new): fork retrieval = Go route shell (golden-pinned) + the fork's retrieval core in a long-lived `query`
worker; delegation-bound read gateway admitting only recorded shapes; refusals surface; responses scope-checked.
Amended: L1 (recorded vendored changes: `isolate("query")`, `GatewayRefused`), L14 (API egress + stub network),
L17 (Qdrant `DocEngine.Search` stays refused), L22 (long-lived worker).

## Acceptance
1. Unit + sidecar tests, every pin mutation-checked; golden route pairs both sides; delegation golden both sides.
2. Worker: deadline kill and replace, crash, protocol error, RSS bound, queue bound, start-up not charged, two
   requests by two users share nothing but existence booleans.
3. Gateway: each S-shape admitted; each refusal named and surfacing (one test per swallow site in inventory §(d));
   two-user forged-filter test; `retrieve` returning a foreign point fails; epoch revocation mid-request.
4. Oracle (above) on the exported dataset.
5. Refusals live (each named), fork-profile chat refusal, `/datasets/search` refusal.
6. No cloud model call (rerank stub transcripts cover every rerank).
7. Review: gpt-6.1-sol on this plan, then each slice diff.

## Slices
Q1-b worker mode, `isolate("query")`, adapters, `GatewayRefused`, golden, fake-gateway tests; Q1-c Go read gateway,
existence and object endpoints, refusal ledger, epoch; Q1-d Go route shell + golden, worker pool, refusals,
networks; Q1-e rerank stub, export, harness, acceptance; ledger and rebase prompt.

## Operator decisions (bundled; Q1 does not block on them)
Q3 egress (reranker on the shared GPU, VLM, chat model); Q2 rf-chat `/chats/<id>/completions`; ≈1.8 GiB per worker;
the commit hash of production's sparse fix (F-Q-3) for a re-vendor decision.
