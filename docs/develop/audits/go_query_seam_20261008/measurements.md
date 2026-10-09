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

# Plan-before-purge step 0 (2026-10-09)

Plan `plan_before_purge_plan_v2.md` §7 step 0, amended by `plan_before_purge_plan_v2_1.md` A11 (M5). Probe
`admit_probe.py` (this directory). Each run: `docker run --rm --network none --read-only --tmpfs /tmp --user 0:1000
--cap-drop ALL --security-opt no-new-privileges --memory 12g --cpus 8 --pids-limit 512 ragflow-go-lab-app:local`
with the api service's read-only binds (`/sidecar`, `/lab-python` and its site-packages bind, `/lab-assets` and its
three sub-binds, `/lab-hf`; `docker/compose.go-app.yml` `x-app`), entrypoint `/lab-python/bin/python3 -B`. The probe
and its input are read-only binds under `/tmp/probe` (an `isolate()` read root: torch reads stack-frame sources while
it imports, which denies any other path). Input: the 25 lab fork documents (23 datasets, 22 with a
`fork_document_config` row) from one read-only SELECT on `ragflow_go` (`document` ⋈ `fork_dataset_profile` ⋈
`knowledgebase` ⋈ `tenant` ⟕ `fork_document_config`), shaped as `planRequest` builds `doc`, `kb_parser_config` and
`chunking_config` (`runner.go:556-568`, `general` sent as `naive`), plus 17 requests of `test_canonical_plan.py`'s
predicate corpus. Nothing was written to the lab stack or its data.

## M4 — admission worker: cold start, RSS, warm admission (two runs)
`t_isolate` = `isolate("plan")` (the closest existing mode; `admit` did not exist yet), `t_load` = `load_plan_modules()`.
Per-document wall = `admission()` + `toc_requested()` on a deep copy of one document's inputs.
| measure | run 1 | run 2 |
|---|---|---|
| `t_isolate` | 0.021 s | 0.019 s |
| `t_load` | 26.72 s | 26.53 s |
| cold start (`t_isolate + t_load`) | 26.74 s | 26.55 s |
| VmRSS / `ru_maxrss` after load | 1,473.8 / 1,473.8 MiB | 1,474.6 / 1,474.6 MiB |
| lab documents (25): median / max per document | 0.249 / 0.458 ms | 0.209 / 0.268 ms |
| corpus (17): median / max per document | 0.099 / 0.110 ms | 0.050 / 0.053 ms |
| one 256-document frame (lab + corpus, cycled) | 0.038 s | 0.034 s |
| VmRSS / `ru_maxrss` after all calls | 1,473.8 / 1,473.8 MiB | 1,474.6 / 1,474.6 MiB |
| `executed()` | `/sbin/ldconfig` ×2, `uname` ×1 | same |
Lab verdicts (both runs): 1 document refused `raptor`, the rest admitted (vision on or off, TOC on or off); no lab
dataset has `visual_graph_enabled` (the copied TCM documents are not imported yet). `load_plan_modules` costs far more
than M1's `activate` alone: `api.db.services.task_service` imports `rag.llm`, which imports torch.

## M5 — validate worker ready frame (`canonical_validate.py`, start frame only; two runs)
| measure | run 1 | run 2 |
|---|---|---|
| start frame → ready (wall, parent side) | 4.46 s | 4.50 s |
| `import_seconds` | 4.141 | 4.199 |
| `rss_bytes` | 62.6 MiB | 63.2 MiB |
| `max_rss_bytes` | 69.1 MiB | 69.3 MiB |
| `executed` | `[]` | `[]` |
The probe starts the validator before M4 loads anything. A first attempt that started it after M4's load reported
`max_rss_bytes` 1,476.6 MiB for the 63 MiB validator: a child's `ru_maxrss` starts at its parent's resident size at
the fork and survives the exec. That attempt is discarded. The pool's bound reads VmRSS (`worker/process.go`
`residentBytes`), which this artifact does not affect.

## Decision and sizing (plan v2 §7 step 0 rule)
- **Option A** (long-lived `fork-admit.v1` worker kind): cold start 26.5-26.7 s > 0.5 s and RSS 1,474 MiB > 256 MiB in
  both runs. Option B (one process per request) is ruled out.
- `fork_sidecar.admit.max_rss_bytes` = 1.5 × 1,474.6 MiB = 2,211.9 MiB, rounded up to 64 MiB: **2,240 MiB**
  (2,348,810,240 bytes).
- `startup_budget` = max(30 s, 3 × 26.74 s) = **81 s** (80.2 s rounded up to the second).
- One call's `timeout` = max(10 s, 20 × 0.458 ms × 256) = max(10 s, 2.3 s) = **10 s**.
- `AdmitBudget` = **60 s**: a 256-document frame took 0.038 s, far under 10 s, so `MAX_ADMIT_DOCUMENTS` stays 256.
- Memory in the api container (12 GiB, `docker/compose.go-app.yml:19`), one worker per pool (lab config
  `fork_sidecar.query.workers: 1`; `admit.workers` default 1; `validate.workers` taken as 1, not configured yet):
  measured: query 1,525 MiB (M1) + admit 1,475 MiB (M4) + validate 69 MiB (M5) + Go api process 178 MiB (VmRSS of
  `ragflow_server --api` in `ragflow-go-app-api-1`, 2026-10-09) = **3,247 MiB**; at the configured bounds: query
  3,072 MiB (`max_rss_mib`) + admit 2,240 MiB + validate 1,024 MiB (the bound its integration test uses) + 178 MiB =
  **6,514 MiB**. Both fit 12,288 MiB. Whichever of this slice and Gate F's validate wiring lands second re-checks the
  sum with both pools configured (v2.1 A11).
