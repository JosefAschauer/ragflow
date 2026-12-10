# M0 enumeration: the live vision lane on the eval route (2026-12-10)

M0 of `../design.md` r1. Every fact below was read in this session, in source or by a read-only probe of the lab
(MySQL `ragflow-go-stack-mysql-go-1` as `golab`; qdrant-go at `172.20.0.2:6333`). Line numbers refer to the main
checkout at `87ff6565ea`. A claim that is not checked is marked UNVERIFIED.

## Verdict: the shape differs from design r1, so the design is amended before M1 (M0 failure state)

Three findings contradict r1. Each one changes what M1 can build.

| # | Design r1 says | Fact | Evidence |
|---|---|---|---|
| X1 | Controls (F5): the reference is the worker's INFO line "Vision vision candidate: key=… page=…", collected from the probe process | **The line is neither emitted nor collectable.** (1) Go reads a worker's stderr only to keep the last line that matches the worker's grammar (ready, exit code, retirement) and discards every other line by design: no input or fork output reaches the logs. (2) No canonical worker sets a root log level or calls `init_root_logger`, so Python's default WARNING drops `logging.info`. The only root handler added is `RerankFallbackRecorder` at WARNING. The template's `log: level: info` is the Go logger, not the worker. | `internal/forkquery/worker/process.go:31-36`, `154-177`; `grep logging vision_sidecar/canonical*.py` finds no level set (canonical_query.py:628-661 is the WARNING recorder); `vendor/common/log_utils.py:27-48` is never called by a canonical worker; template `service_conf.go-lab.yaml.tmpl:172` |
| X2 | Controls: the one fused entry point is `RetrieveLegs` through the forkeval evaluation job | **The job cannot give the per-question page list, and today it runs no retrieval at all.** (1) It runs only stored gold cases that have truthy `gold_citations` and a question, so Q-F, which has no labels, cannot go through it. (2) The lab eval store holds no `gold_sets/` and no `eval_citation_feedback.jsonl`, only `eval_runs/`, so the job has 0 cases. (3) A result row carries scores (`recall`, `page_recall`, `mrr` …) and `top_docs` (five labels), not the ranked chunks or pages, so the F8 projection cannot be applied to it. | `internal/forkeval/jobs/runner.go:621-641`; `ls /home/jo/rf/ragflow-go-lab/eval-store/` (only `eval_runs/`); `vision_sidecar/fork_eval_copy.py:222-243` |
| X3 | Controls: `EvalTopK` raised to 20 "if the config allows it" | **Raising it is a template change plus an api recreate.** `payload()` sends it as both `page_size` and `top_k`, and the route reads `top_k` as `knn_top_k`. The job's text dense lane therefore fetches 10 candidates, while `/retrieval` defaults to 1024. The job path and `/retrieval` are different fused paths, and they also differ in the legs (below). | `runner.go:492-502`; `route.go:561-571`; template `:153-164`; `fork_sidecar_config.go:167`, `823` |

## 1. Collections, scope, condition and threshold (vision lane, eval route and `/retrieval` alike)

- **Collections:**
  - The resolver names, per dataset, `ragflow_{tenant}_{kb}_vision` (generation 0 for all three), then the legacy
    tenant-wide `ragflow_18ae692a25c011f0b40b0242ac140007_vision`. The search loop skips names that do not exist.
    Source: `search.py:283-306`, `vision_rag.py:129-140`.
  - qdrant-go today has the three per-KB collections and no legacy tenant-wide vision collection (collection list,
    read-only GET).
  - Each per-KB collection has the vectors `vision_dense` and `vision_late`, plus the sparse vector `sparse` (TCM
    schema read; the other two are taken from the design's census).
- **Doc scope:**
  - Without `doc_ids` the route calls `implicitScope`, which returns nil (no doc filter) when the readable valid
    documents equal the valid count and every non-valid document is readable. Otherwise it returns the readable list.
    Source: `route.go:701-705`, `761-786`; `store.go:192-205`; `permission/query_scope.go:76-115` (status valid only).
  - All documents are status 1: TCM 55, Psychology 17, music 19.
  - Psychology's permission is `me` and the other two are `team`; the owner is tenant user
    `18ae692a25c011f0b40b0242ac140007`.
  - **Scope is nil for a user who reads every document: the owner.** Another user can get a doc list, and on
    Psychology an empty scope. The run must use the owner. M1 preflight: one `/retrieval` call per dataset with a
    non-empty answer.
- **Condition as built**, one dict for the prefetch and the final stage (`search.py:599-601`, `1207-1232`;
  `qdrant_conn.py:569-612`):
  - `available_int` becomes `must_not range(lt 1)`, which also **admits points without the field**. The design's
    "≥ 1" is not the same thing; the harness copies the `must_not` form.
  - `must_not vision_context_only_b == true` (the search loop adds it again, `qdrant_conn.py:1665`).
  - `artifact_group_kind` and `navigation_kind_kwd` each become `IsEmpty` on `must`.
  - `kb_id MatchAny [kb]` is added because `dataset_ids` is set (`qdrant_conn.py:572-574`).
  - No `doc_id` while the scope is nil.
  - After the Qdrant limit, a Python post-filter `_matches_condition` re-applies the same condition
    (`qdrant_conn.py:1683-1699`). With the same condition it drops nothing, but the harness applies it too, so any
    point it drops is counted rather than lost silently.
- **Query shape:** one `query_points` per existing collection (`qdrant_conn.py:701-822`).
  - The prefetch is `vision_dense` MaxSim with limit `max(20, 128)` = 128 and the condition.
  - The query is `vision_late` MaxSim with limit `query_limit` = `max(limit+offset, topn, …)` = 20.
  - `score_threshold` is set only when > 0.
  - There is no `search_params` (quantization `none`) and no global stage (stages 2; `wants_global` false,
    `search.py:625`).
  - Hits are merged across collections by score and sliced `[0:20]` (`qdrant_conn.py:1792-1802`).
- **Threshold:** `vision_score_threshold` is 0.0 on all three datasets, so the lane sets no threshold
  (`search.py:610-612`).
- **Dedup and log point:** `to_candidates` drops `vision_context_only_b`, dedups by `candidate_key` with
  `prefer_regions` False on this route (`canonical_query.py:691-711` passes no `prefer_vision_regions`), and logs each
  kept candidate (`search.py:677-714`). Per X1, nothing outside the process sees that log.

## 2. Optional lanes per dataset (lab `fork_dataset_profile.parser_config`, the route's only config source)

The route reads `fork_dataset_profile.parser_config`, not a `vision_settings` column (`route/store.go:127`;
`route/datasets.go:15-33`). The values below were read this session.

| key | TCM `415b04a6…` | Psychology `119fa2d4…` | music `fb3d6b9e…` | Effect on the vision lane |
|---|---|---|---|---|
| `vision_sparse_mode` / model / topk | sentence_transformers / `naver/splade-v3-distilbert` / 24 | same | same | The `page_sparse` lane is a separate list that joins RRF only. (b) vision-alone is unaffected (`search.py:716-735`, `2641-2648`) |
| `visual_graph_enabled` / `neighbor_k` | **true / 2** | false / – | false / – | TCM: neighbours are appended after the genuine hits (`search.py:737-739`, `765-772`). **Inert today:** the relation query (`search.py:789-801`) targets `ragflow_{tenant}`, where `knowledge_graph_kwd=relation` and `visual_graph_kwd=vg1` both count 0. Positive control: TCM `kb_id` count 387,035 |
| `vision_score_threshold` | 0.0 | 0.0 | 0.0 | none |
| `vision_search_stages` / `candidate_k` / `topk` | 2 / 128 / 20 | same | same | as §1 |
| `vision_quantization` / `token_pool` / `use_toolkit` | none / none / true | same | same | no rescore, no global |
| RRF weights / k | `0.25,0.10,0.65` / 60 | same | same | fused path only |
| `tag_kb_ids` | null | null | null | the route would refuse a tag dataset (`route.go:659-663`) |

- **Chat-only vision rerank:** `_apply_vision_branch` reranks only when `vision_rerank_mdl` is passed
  (`search.py:2591-2602`). `canonical_query.py:691-711` passes none, so it is **off on `/retrieval` and the eval job**.
  The post-fusion cross-encoder runs only when the request carries `rerank_id` (`route.go:641-650`).
- **Grounding:** on by default (`VISION_GROUNDING_ENABLED_DEFAULT` True, top 12, `vision_rag.py:527-528`).
  `_ground_page_candidates` returns the same list in the same order: every return at `search.py:991-1064` returns
  `candidates` (it adds boxes). So it does not affect page rank.
- **`page_sparse` actually on:**
  - Go builds `plan.sparse` from the same config (`route/vision.go:87-89`), and the worker builds the model in
    `_resolve_vision_context` (`search.py:554-557`).
  - Whether the SPLADE model loads inside the query and probe workers is **UNVERIFIED**. It matters only for the
    fused number; M1 preflight should check that one fused answer has a `source_branch` `page_sparse` chunk, or
    record the lane as off.

## 3. Encoder entry point

- The live call is `vision_bundle.encode_visual_query(question)` (`search.py:606`). The bundle is
  `LLMBundle(tenant, vision_model_config)` (`search.py:546`).
- `LLMBundle.encode_visual_query` calls `self.mdl.encode_visual_query` and then **writes token usage**
  (`TenantLLMService.increase_usage_by_id`) when tokens come back and the model is not Builtin
  (`llm_service.py:263-267`). A harness outside a bound worker must therefore call the model object, not the bundle,
  to stay read-only.
- The model is `HuggingFaceVisionRetrieval` (`vision_retrieval_model.py:957-987`). With a base_url and a known Jina v4
  name it uses the remote runtime (`huggingface_retrieval_runtime.py:39-49`).
  - Lab tenant model: `jinaai/jina-embeddings-v4`, provider HuggingFace, instance `default`, `extra.base_url`
    `http://model-egress:18080` (tenant_model join, no key column read).
  - `encode_visual_query` POSTs `/pooling` and checks for 128-d rows (`huggingface_retrieval_runtime.py:242-248`).
- **UNVERIFIED:** which key the worker sends (Go injects `api_key=self.keys["model"]`, `canonical_query.py:684`),
  whether the forwarder needs it from a harness, and whether two encodings of one question are byte-identical. These
  are M1 preflight items (design: otherwise compute once and store).

## 4. The forkeval evaluation job: parameters and start

- **Start:** `POST /api/v1/datasets/:dataset_id/evaluation` with body `{"mode": "retrieval"}`, as a logged-in user with
  `use` on the dataset (`router.go:386`; `handler/fork_eval.go:502-536`). Results come from `GET` on the same path,
  per user.
- **Cases:** `Store.GoldSet(dataset)`, which merges captured and managed cases (`store/gold.go:368-400`). Managed cases
  are written by `PUT /api/v1/datasets/:id/gold_cases` (`router.go:385`) into `<eval-store>/gold_sets/<id>.json`. The
  eval store is the rw bind `/home/jo/rf/ragflow-go-lab/eval-store` → `/ragflow-go/eval-store`
  (`compose.go-app.yml:135`, `181`). **It is empty today** (X2).
- **Retrieval payload:** `dataset_ids [kb]`, `page 1`, `page_size = top_k = EvalTopK` (10), `similarity_threshold`
  0.0, `vector_similarity_weight` 0.3, no `rerank_id` (`runner.go:492-502`).
- **Legs:** `FrameLegs{SymbolDomains: domains}`. `RetrievalByChildren` stays false, so the job skips
  `retrieval_by_children`; `/retrieval` applies it (`runner.go:657-666`; `route/frame.go:88-92`;
  `canonical_probe.py:186`).
- **Pool:** the probe worker, one worker, endpoint `model-egress:18080` only, no reranker
  (`service_conf.go-lab.yaml.tmpl:153-164`).
- **Scoring:** `_chunk_docs` takes a chunk's pages from `page_num` / `page_num_int` / `page` first and from
  `positions[*][0]` only when none of these is present (`fork_eval_copy.py:90-127`). F8's rule (positions) differs
  from this for chunks that carry both.

## 5. Where the worker's INFO candidate lines land

Nowhere (X1). The line exists in source (`search.py:701-705`) but is filtered twice: by Python's default level inside
the worker, and by Go's stderr grammar outside it. The API container log (62 lines since the 17:37 start) holds only
Go lines. This log is not evidence on its own, because nothing shows that a probe retrieval ran since then; the
source reading is the evidence.

## Addendum after the r2 review (`../review_m0_r2_sol.md`, checked by the lead)

- **X1 is stronger than stated (F8):** both canonical workers point fds 1 and 2 at /dev/null before running fork code
  (`canonical_query.py:847-855`; `canonical_probe.py:249-258` per the reviewer). No fork log line leaves the process,
  whatever the level.
- **X3 and §4 depth (F5):**
  - `top_k` is the knn depth, 10 on the eval job and 1024 on `/retrieval`.
  - The text window is `max(30, ceil(64/page_size)*page_size)` (`search.py:2742-2743`): 70 for both the eval job
    (page_size 10) and E-a (page_size 20).
  - The eval job also expands the question with symbols in the probe, which changes the vision encoding too, and it
    runs on its own pool.
- **§1 condition placement (F6):** the filter goes on the stage-1 prefetch; the final `vision_late` query carries none
  (`qdrant_conn.py:791-822`). For (b) this is equivalent. "One dict for the prefetch and the final stage" is wrong.
- **`retrieval_by_children` (F7):** 0 `mom_id` points in the text and vision collections of all three datasets
  (reviewer's count; positive `kb_id` controls 16,119, 387,035, 3,352). It is inert today.
- **Not enumerated (Q4), for M1:**
  - the gateway's admitted collections and shape checks (`gateway.go:144-206`);
  - the frame-bound sources of `parser_config` and the vision generation;
  - the RRF merge of one candidate_key across lanes;
  - a hydrated vision chunk's id is its source text chunk id;
  - the query pool's config (template `:110-117`).

## Options for the amendment (for the design r2 decision, not decided here)

- **Reference for F5:** neither `vision_sidecar/` (a live bind mount) nor the Go stderr grammar (a deliberate
  no-input-in-logs invariant) may change for this measurement. The candidates are:
  - **R-a (proposed):** a sibling process in a throwaway lab-app-image container calls the vendored
    `Dealer._vision_branch_candidates` itself, with the stored embedding behind an encoder double and the real
    Qdrant, config and condition. Its returned list (post-dedup; neighbours inert, so it is also the pre-neighbour
    list) is the reference, and the harness's direct (b) must match it key for key. The report must say that this is
    the same code in a sibling process, not the live worker.
  - **R-b:** a weaker live-consistency check. The vision-sourced chunks of one `/retrieval` answer per dataset must
    appear in (b)'s list in (b)'s relative order. This is necessary, not sufficient, because RRF and
    child-substitution reorder them.
- **Fused entry point:**
  - **E-a (proposed):** `/retrieval` (query pool) with the parameters pinned: `page_size 20`, `top_k` left at the
    route default 1024, threshold 0.0, weight 0.3, no `rerank_id`, owner user. It returns chunks with
    `positions` / `page_num`, so pages can be projected. It is reported as the interactive path, with the
    `retrieval_by_children` difference stated.
  - **E-b:** the eval job, after a managed gold-set PUT per dataset. This is a lab-state write, it covers Q-C only,
    it returns the job's own scores at 10, and a change to 20 needs the template and a recreate.
