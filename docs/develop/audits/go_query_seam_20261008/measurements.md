# Query seam measurements (2026-10-08)

All runs: `ragflow-go-lab-app:local`, `--network none`, the ingestor's read-only sidecar mounts,
`canonical_bootstrap.isolate("index")` (audit hook, limits, cleared environment). No model, no store.

## M1 — start-up cost of the fork query stack (`startup_probe.py`, two runs)
| step | run 1 | run 2 |
|---|---|---|
| bootstrap (`isolate`, `lab_imports.activate`) | 3.13 s | 3.19 s |
| `rag.utils.qdrant_conn` | 8.76 s | 9.73 s |
| `rag.nlp.search` (after the above) | 0.00 s | 0.00 s |
| `api.db.services.dialog_service` | 11.96 s | 12.09 s |
| total | 23.85 s | 25.02 s |
| max RSS | 1,525 MiB | 1,524 MiB |
Processes recorded: `/sbin/ldconfig` ×2, `uname` ×1 (the index-mode set). Consequence: a process per query
is ruled out (≈25 s and 1.5 GiB before the first request); the query seam needs a long-lived worker.

## M2 — the fork's retrieval wire (`wire_probe.py`)
The vendored `Dealer.retrieval` (unchanged) with the vendored `QdrantConnection` pointed at a recording fake
Qdrant on loopback that serves production's real collection-info bodies (read-only GETs of production's
text collection and the TCM vision collection). `settings.QDRANT = {sparse_model: token, sparse_vocab_size:
2**32, text_index_tokenizer: multilingual}` (production's). Adapters for the probe only:
`KnowledgebaseService.get_by_ids/get_by_id` (one KB), `DocumentService.get_by_ids` (existence), a
2048-d embedding stub (`encode_queries`, token sparse via `Base.encode_sparse_queries`); vision run: TCM KB
`476a19c4…` vision settings and a stubbed `_resolve_vision_context` (multivector 12×128, SPLADE query
`{5,77,1001}`). No reranker.

Text-only request sequence:
1. `GET /collections/ragflow_<tenant>/exists`, `GET /collections/ragflow_<tenant>`.
2. `PUT /collections/ragflow_<tenant>/index?wait=true` ×2: `{"field_name": "content_with_weight",
   "field_schema": {"type": "text", "tokenizer": "multilingual", "lowercase": true, "on_disk": true}}` —
   a schema write issued at query time (`qdrant_conn.py:832-845`, `_ensure_text_indexes`, called from the
   search path `:1426/1557`).
3. `POST /collections/ragflow_<tenant>/points/query`: `prefetch` = [dense 2048-d, `using: dense`,
   `score_threshold` = similarity_threshold, `limit` 1024; token sparse (`indices` in the 2**32 space,
   `values` IDF-ish), `using: sparse`, `limit` 1024], `query: {fusion: rrf}`, `limit` 1024,
   `with_vector: false`, `with_payload: true`. Each prefetch filter: `must` [`kb_id` match any of the
   requested KBs, `is_empty artifact_group_kind`, `is_empty navigation_kind_kwd`], `must_not`
   [`available_int` range lt 1].
Vision run adds:
4. `GET …/ragflow_<tenant>_<kb>_vision/exists` and `GET …/ragflow_<tenant>_vision/exists` (legacy), then for
   each existing one: `POST …/points/query` with `prefetch` [multivector, `using: vision_dense`, `limit`
   vision_candidate_k 128] and `query: {nearest: multivector}`, `using: vision_late`, `limit` vision_topk 20;
   filter `must` [`is_empty artifact_group_kind`, `is_empty navigation_kind_kwd`, `kb_id` any], `must_not`
   [`available_int` lt 1, `vision_context_only_b` true].
5. `GET` collection info, then `POST …/points/query` `{query: {nearest: sparse}, using: sparse, limit:
   vision_sparse_topk 24}` with the same filter, on both vision collections.
Result keys: `aggregation_scope, chunks, doc_aggs, total, total_relation, total_scope`; chunk keys include
`chunk_id, content_with_weight, doc_id, kb_id, similarity, vector_similarity, term_similarity,
source_branch, vision_scope, vision_hit, image_id, display_image_id, positions, …` (full list in the run
output). Not yet recorded: rerank (model and image reads), group display/hydration reads, TOC/children
retrieval, follow-up paths.

## M3 — Go consumer shape
`internal/service/nlp/retrieval.go:79-83`: `RetrievalResult{Chunks []map[string]interface{}, DocAggs
[]map[string]interface{}, Total int64}`; constructed at the five `NewRetrievalService` sites (map §3.4). The
fork's chunk dicts fit `Chunks` verbatim; `doc_aggs` and `total*` need a projection pinned against the fork
route's response.
