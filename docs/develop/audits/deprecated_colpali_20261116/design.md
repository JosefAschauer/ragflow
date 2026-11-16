# Design: replace `_ColPaliEngineAdapter` with a Sentence Transformers v6 `MultiVectorEncoder` adapter (2026-11-16, r2)

Author: design agent (Opus), for the lab coordinator. Inputs:
- `enumeration.md` (§6 is the operator decision);
- `design_review_r1_sol.md` (r1 findings F1-F12, all addressed here);
- the operator decisions in §9.1, which are binding.

Code is the fork `/home/jo/rf/ragflow_p1` at `fb972ca9c` and the lab vendor copy `vision_sidecar/vendor`. Line numbers
refer to `rag/llm/vision_retrieval_model.py` unless another file is named.
- Byte-identical in both trees: `vision_retrieval_model.py`, `search.py`, `vision_rerank_model.py`, `vision_sparse.py`,
  `visual_graph.py`, `artifact_enrichment.py`.
- Different, cited as **fork / vendor**: `task_executor.py`, `vision_rag.py`, `llm_service.py`.

Scope:
- Load `vidore/colqwen2.5-v0.2` and the ColQwen/ColPali family through ST v6 `MultiVectorEncoder` (MVE), in-process.
- Make `athrael-soju/colqwen3.5-4.5B-v3` (320-d) an option for new datasets, out of process only (Q1).
- jina-embeddings-v4 stays the default. Nothing switches automatically, and no dataset is migrated except the
  `qdrant_vision_test` re-parse.
- Upgrade transformers (U0) in the main image and in `jina-hf-runtime`.

"Verify" marks an ST v6 or transformers detail the implementer confirms against the installed package.

## 1. Impact checked

### 1.1 Adapter contract and callers

| Item | Fact |
|---|---|
| Interface | `_LocalVisionAdapter :256-296`: `matches`, `load` returning `(model, processor)`, `encode_visual_pages` returning `list[np.ndarray]`, `encode_visual_query` returning `np.ndarray` |
| Dispatch | `_LOCAL_HF_ADAPTERS :645-650`; `_resolve_adapter :1010-1017`, first match wins, no match raises `RuntimeError :1014` |
| Load | `_load_cache_entry :1045-1076`: device `:1046`, dtype bf16 on CUDA else fp32 `:1047`. The snapshot resolves local-first and is never refreshed, with no revision parameter (`_resolve_snapshot_path :63-79`); `config.json` read at `:1049` |
| Cache | One entry per (`cls.__name__`, name, endpoint, token) `:967`, `:1086`, so the rerank subclass gets its own entry. Eager load `:999`; TTL eviction `:960-961` |
| **RC-162** | `resources() :951-954` raises when `processor is None`, and adapters 1 and 2 return `(model, None)` (`:325`, `:413`), so in-process jina-v4 and nemotron cannot run (since `a83a5f024`) |
| Identity | Only `_load_local_model` calls `record_load` (`:177`, `:183`). Taken at `:1067`/`:1075`, exposed as `loaded_identity :1214`, read by `scripts/vidore_ladder.py:110,300` |
| Callers | encode wrappers `:1231-1245`; `HuggingFaceVisionRerank` (`vision_rerank_model.py:34-44`); LLMBundle `encode_visual_pages`/`encode_visual_query` (`llm_service.py` fork `:253`/`:261`, vendor `:249`/`:257`); the ingest OOM ladder `_encode_visual_batch_resilient` (`task_executor.py` fork `:1217-1270`, vendor `:1276-`), which catches any `Exception` and halves the batch; query `search.py:588-620`; **concurrent** `encode_visual_query` through `asyncio.gather`/`thread_pool_exec` (`visual_graph.py:693-702`, `:1171-1174`, batches of up to 32); `pool_group_vectors` (`artifact_enrichment.py:1718-1737`, dimension-agnostic). CodeGraph misses the method-value calls; grep found them |

### 1.2 Downstream: every size comes from the data

- Ingest (`task_executor.py` fork `:1541-1572`, vendor `~:1608-1640`):
  - `pool_multivector_tokens` (`vision_rag.py` fork `:327`, vendor `:329`) keeps the dimension.
  - Stage-1 `vision_dense` comes from `pool_multivector_toolkit` (`:805-853`). Under `auto` (Q5), "colqwen" maps to
    gaussian (`:856-878`); conv1d (`:880-887`) is for "colpali" only.
  - `vision_global` comes from `pool_multivector :766-780`.
  - `dense_size`/`late_size` are maxima over the data (fork `:1550-1551`, vendor `:1617-1618`) and go to
    `create_vision_idx` (fork `:1639`, vendor `:1706`).
- Qdrant:
  - one collection per dataset (`vision_rag.py:114-122`);
  - sizes come from the caller (`qdrant_conn.py:294-322`);
  - a collection with other sizes is refused (`:1121-1159`).
- Query: `search.py:588-620` pools the global vector from the query multivector.
- Scoring: `maxsim_score` L2-normalises per token (`:743-764`); Qdrant uses COSINE + MAX_SIM.
- Patch grounding: none for non-jina models (`:727-730`, `:1002-1007`; invariant 206).

### 1.3 Every 128 near a vector

| Place | Effect on 320-d |
|---|---|
| `huggingface_retrieval_runtime.py:36,238`; `:676,694-704` | jina only (the gate is jina-only, `retrieval_runtime_profile.py:23-26`) |
| `task_executor.py` fork `:1550` / vendor `:1617` `else 128` | cannot be reached; delete it |
| `vision_pool_max_rows` clamp (`vision_rag.py` fork `:375`, vendor `:369`), `vision_candidate_k` (`search.py:572`) | counts, not dimensions |

Go has 128 only in Qdrant connector tests; the lab code outside `vendor/` has none.

### 1.4 What `_ColPaliEngineAdapter` does today (`:517-642`)

- Claim: `_FAMILY_RULES` substring match (`:528-549`).
- Load: `colpali_engine.models` via `_resolve_module_attr` (`:595-596`) and `_load_local_model`. The PEFT base resolves
  with the same token and endpoint (`:158-162`), and the adapter is merged (`:170-177`).
- Pages: `mask_non_image_embeddings=True` under the class lock (`:526`, `:552-561`, `:608-624`).
- Queries: `rope_deltas=None` under the lock (`:564-573`, `:626-642`).
- Output: `_to_numpy` (`:733-734`), then `_strip_zero_tokens` (`:736-740`).

## 2. The new adapter: `_MultiVectorEncoderAdapter` (slot 4; adapters 1-3 stay ahead)

### 2.1 Claim

- `matches` is true only if `<resolved_model_path>/config_sentence_transformers.json` has
  `"model_type": "MultiVectorEncoder"`. Review r1 read that value on Hugging Face for both target repos; verify the key
  on the installed ST.
- The checkpoint's own config decides, with no name list. Dense and sparse ST configs don't match. The file is read
  from the snapshot resolved at `:1048`.
- Per family:
  - `vidore/colqwen2.5-v0.2` has no `config.json` and isn't `-hf`, so adapter 3 passes and it is claimed here;
  - ColQwen3.5 has `model_type qwen3_5`, so it passes adapters 2 and 3;
  - adapter 3 keeps `-hf` **colpali/colmodernvbert** repos by name and model_type colpali/colqwen2/colmodernvbert
    (`:446-455`). A ColQwen `-hf` repo stays with adapter 3 only through `model_type colqwen2`.
- Narrowing (Q3, accepted): a family repo without an MVE config raises `RuntimeError :1014`.

### 2.2 `load`

1. **transformers floor.** Read `requirements.transformers` from the ST config (v0.2 `>=5.15`, ColQwen3.5 `>=5.2.0`).
   If ST v6 doesn't enforce it (verify), refuse to load below the floor with
   `RuntimeError("checkpoint requires transformers <spec>")`. Reason: v0.2 warns that older versions ignore
   `key_mapping` and *silently randomise the adapter weights*.
2. **Custom code and revision (Q2).**
   - Custom code is detected from the snapshot: `config.json` has `auto_map`, or `modules.json` lists a module type
     outside the `sentence_transformers` package (verify the key names).
   - Without custom code, load with `trust_remote_code=False`; no pin is needed.
   - With custom code, a pinned `revision` is required: a 40-hex commit, and the snapshot directory must be that commit
     (verify the HF cache layout). Otherwise raise `RuntimeError("custom code requires a pinned revision")`.
   - The pin's path: tenant_llm row extra `revision` → `model_config["revision"]` (`tenant_model_service.py:599`,
     `:670`) → `runtime_constructor_kwargs` (`tenant_llm_service.py:73-85`, `:245-248`) →
     `HuggingFaceVisionRetrieval.__init__` (`:970`) → the cache key (`:1086`) →
     `_resolve_snapshot_path(..., revision=)`, which calls `snapshot_download(revision=)` (`:63-79`).
   - The out-of-process runtime reads the revision from its env, as `jina-hf-runtime` does (`server.py:45`). One policy
     function serves both.
3. **PEFT base.** If `adapter_config.json` exists, `_resolve_snapshot_path(base, token, endpoint)`. This is **only a
   cache pre-fetch**: ST resolves the base itself under `local_files_only` (verify). ColQwen3.5 has no adapter config.
4. **Construct.** `MultiVectorEncoder(resolved_model_path, device=str(device), trust_remote_code=<step 2>,
   revision=<pin or None>, local_files_only=True, token=token, model_kwargs={"dtype": dtype})` (verify the kwargs),
   then `model.eval()`.
5. **Modality.** Require `"image"` in `model.modalities` (verify); otherwise raise.
6. **Identity.** `record_load(path, adapter_loaded=<adapter_config.json present>, adapter_path=...)`. Verify that ST
   raises on a bad adapter; U7 is the live backstop.
7. **Return** `(model, None)` (U1).

### 2.3 Encoding

- Pages: `encode_document(images, batch_size=len(images), show_progress_bar=False)`. Exceptions propagate unchanged,
  so the OOM ladder keeps working.
- Query: `encode_query([query], show_progress_bar=False)[0]`.
- Prompts are empty in both repos (v0.2 `{"document": "", "query": ""}`; ColQwen3.5 `{}`). Any template lives in the
  module or processor, and we add none. U7 checks the query token sequence against the model card's reference usage.
- Output: a torch tensor goes through `Base._to_numpy`, an ndarray through `np.asarray(..., float32)`; then
  `_strip_zero_tokens`. Both types are pinned (P7); the real type is on the verify list.
- Not used: ST `similarity`/`meanmaxsim` and HierarchicalTokenPooling. `pool_multivector_tokens` stays the one
  doc-side pooling path.
- Verify on a real model (U7) that pages return image tokens only (`MultiVectorMask` suggests they do).

### 2.4 Lock

- A class-level `threading.Lock` around each `encode_*` call, not around `load`. Reasons:
  - the model is a process-wide singleton;
  - Qwen-VL keeps `rope_deltas` state on the model (`:564-573`);
  - `visual_graph` sends up to 32 concurrent queries.
- U7 checks it on a real model with **concurrent** queries interleaved with page encodes: each query vector must equal
  its serial value. If not, reset `rope_deltas` inside the lock.

## 3. Deletions and dependency

- Delete:
  - `_ColPaliEngineAdapter`, `_FAMILY_RULES` and its patch helpers (`:517-642`), and the entry at `:649`;
  - the `colpali_engine` stub prefix in `test/unit_test/api/db/services/conftest.py:145`,
    `test/unit_test/api/utils/test_api_utils_parser_config.py:94` and `test/unit_test/api/utils/test_tenant_utils.py:95`;
  - `else 128` (fork `:1550`, vendor `:1617`).
- Keep `_resolve_module_attr :121-128` (adapter 3, `:477-478`).
- U3: `pyproject.toml:134` becomes `sentence-transformers[image]>=6.0.0,<7.0.0`, and `uv.lock` is regenerated (5.6.0
  today at `:9874-9875`, specifier `:9196`). Depends on U0.

## 4. ST 5→6 reach

`SentenceTransformersSparseModel` (`vision_sparse.py`): the constructor `:46-50`, `encode_document :87-92` and
`encode_query :95-100` (`convert_to_tensor`, `convert_to_sparse_tensor`, `save_to_cpu`). The query path is used by
`search.py:676`. The existing tests replace the constructor (`test_vision_sparse.py:74-139`), so P10 makes real calls
instead.

## 5. Equivalence and data

- `qdrant_vision_test` (`ba42fce0…`, 1 document) was made by an unknown runtime that can no longer load. It is
  re-parsed in U6, gated on production maturity. The collection stays 128-d.
- **Self-consistency is not enough:** a model with randomised adapter weights is also self-consistent. U7(a) checks
  that the weights took effect.
- Prompts: the "Query: " question doesn't apply (empty prompts). Old pages against new queries remain unknowable; the
  re-parse removes the question.
- jina-v4 datasets are untouched by Track B; U0 checks them by equivalence.

## 6. ColQwen3.5 as an option for new datasets (out of process only, Q1)

### 6.1 Selection

- `parser_config.vision_retrieval_id`: allowlisted at `vision_rag.py:289` (both trees), validated at
  `validation_utils.py:593-594`, `:786-787`, separate from `embd_id` (`db_models.py:1274`). So a new dataset can
  already pair a ColQwen3.5 row with jina-v4 text.
- Gaps:
  - the env bootstrap (`tenant_model_service.py:337-`) registers only one model, so a second needs a manual row;
  - nothing checks that the selected model is a vision model;
  - UI exposure not checked.

  The text/vision split is a separate operator design.

### 6.2 Dimensions

320-d works end to end; sizes come from the data (§1.2), and each dataset has its own collection.

### 6.3 VRAM and the runtime contract (estimates, not measured)

- VRAM:
  - free ≈ 24 − 8.5 (jina) − 7.1 (reranker) ≈ 8.4 GB, before CUDA contexts and the docling parse (~8 GiB,
    `task_executor.py` fork `:1221-1226`);
  - ColQwen3.5 needs about 9 GB of bf16 weights plus 1-3 GB of activations;
  - in-process there is one copy per process (executor, API), **plus a second in the same process** when the model also
    serves vision rerank (cache key starts with `cls.__name__`, `:1086`);
  - out of process there is one copy;
  - ColQwen2.5 (~7.5 GB) stays in-process until measured (Q1).
- The runtime: one container per model, importing `_MultiVectorEncoderAdapter` (one implementation path). Its tenant row
  uses `OpenAI-API-Compatible` with `base_url`. It must serve `POST {base_url}/pooling`:
  - query: `{"model", "input": <raw query>, "task": "token_embed", "encoding_format": "float"}` (`:1310-1316`);
  - image: `{"model", "messages": [{"role": "user", "content": [{"type": "image_url", "image_url": {"url":
    "data:image/png;base64,…"}}]}], "task": "token_embed", "encoding_format": "float"}`, one image per request
    (`:1318-1325`, `:1388`);
  - response: `{"data": [{"data" | "embedding": <2-D float list>}]}`, optional `usage.total_tokens` (`:1287-1303`). The
    client L2-normalises it (`:1302`) and accepts any dimension (`:670-671`);
  - Bearer auth unless the key is `"x"` (`:1259-1260`); 60 s timeout (`:1250`); no client retry on the query path
    (ingest retries through the ladder);
  - `/score` is optional: rerank falls back to `/pooling` + MaxSim (fork `test_vision_runtime_providers.py:415-440`).

## 7. Pins (none downloads a model)

Setup: a fake `sentence_transformers.MultiVectorEncoder` in `sys.modules`. It records its kwargs, exposes `modalities`
and returns a set shape and dtype. Snapshots are `tmp_path` trees. Tests go through `_resolve_adapter`, `adapter.load`
and `HuggingFaceVisionRetrieval.encode_*`, with `_resolve_snapshot_path` patched (the pattern of
`test_vision_retrieval_cache_lifecycle.py`). Every MVE fixture includes an MVE config.

| # | Cell | Assertion | Mutant killed |
|---|---|---|---|
| P1 | jina-v4 name **+ MVE config** | adapter 1 | new adapter first |
| P2 | `model_type qwen3_vl_nemotron_embed` **+ MVE config** | adapter 2 | order change |
| P3 | `vidore/colpali-v1.3-hf` + MVE; `model_type colqwen2` + MVE | adapter 3 | new adapter before 3 |
| P4a | unrelated name + MVE config | new adapter | claim by name |
| P4b | unrelated name + dense ST config | `RuntimeError :1014` | claims any ST config |
| P4c | unrelated name + sparse ST config | `RuntimeError :1014` | claims any ST config |
| P4d | v0.2 fixture (no config.json, MVE, `adapter_config.json`) | new adapter; base pre-fetch called | v0.2 unclaimed; pre-fetch dropped |
| P5 | ColQwen3.5 fixture, 320-d fake | pages/query `(n, 320)` float32 | hard-coded 128 |
| P6 | "colqwen2.5" name without ST config; unrelated name | `RuntimeError :1014` | leftover name list |
| P7 | page encode, bf16 tensor **and** ndarray returns, trailing zero row | float32, zero rows stripped, `batch_size == len(images)`, `encode_document` called and not `encode` | wrong method, cast or strip |
| P8 | query encode | `encode_query` with the raw query; 2-D float32 | our own prefix; `encode` |
| P9 | `(model, None)` through the wrapper | encode works; kwargs carry the path, `local_files_only`, the dtype; identity follows `adapter_config.json`; no image modality raises; **a disposed entry still raises** | RC-162 back; whole check deleted; identity missing |
| P10 | real ST v6 `SparseEncoder` on a tiny model built in `tmp_path` (BertForMaskedLM + WordLevel tokenizer, no download; feasibility to verify), document **and** query calls | `SparseVector` output with non-empty indices | v6 kwarg or return change |
| P11 | `(40, 320)` through `pool_multivector_tokens("mean_2")` and `pool_multivector_toolkit` | 320 kept; `late_size`/`dense_size` = 320 | dimension-coupled pooling |
| P12 | the fake asserts `_lock.locked()` during encode | true | lock removed |
| P13 | fake raises OOM for more than 2 images, through `HuggingFaceVisionRetrieval` + `_encode_visual_batch_resilient` (sleep and cancel patched) | halves; output order = input order; a single-image failure escapes; lock free afterwards | swallowed error, `[]`, lock leak |
| P14 | installed transformers below the ST config's `requirements` | load raises | floor ignored (F1) |
| P15 | custom-code fixture (`auto_map`) unpinned / pinned commit; plain fixture | refuse / `trust_remote_code=True` + `revision`; plain gets `trust_remote_code=False` | unconditional trust |
| P16 (optional) | `HuggingFaceVisionRerank.similarity` through the new adapter | MaxSim scores | rerank path broken |

## 8. Units and order

### Track A: maintenance. The lab proves it, then production follows with the operator's deploy OK (not gated on production maturity)

**U0. Job:** transformers 5.8.1 → `>=5.15,<6` in the main image, and `jina-hf-runtime` from 4.x to 5.x. **Blocked for the jina runtime by §11** (its remote code does not load on 5.x); split into U0a (main image) and U0b (jina runtime, Q8).

**Input:**
- The fork `pyproject.toml` has **no direct transformers pin**. 5.8.1 (`uv.lock:10662-10663`) arrives transitively,
  through sentence-transformers (`pyproject.toml:134`, `uv.lock:9884`), docling-core (`:2009`) and docling-ibm-models
  3.13.3 (`:2034`). U0 adds an explicit `transformers>=5.15,<6` so the floor is enforced.
- The jina runtime pins `transformers>=4.49,<5` (`docker/jina_runtime/requirements.txt:12`) and
  `huggingface_hub>=0.29,<1`. Both move, to 5.x and hub 1.x; check that `peft<1` and `accelerate` still resolve.

**Main-image consumers and their re-verification:**

| Consumer | Re-verification |
|---|---|
| docling (layout/table models) | its transformers upper bound at resolve time; parse a fixed PDF set before and after, diff the chunks |
| adapter 1 (in-process jina) | cannot load on 5.x through its remote code (§11); fixed only by the U0b loader, then a lab encode compared against the jina runtime |
| adapter 2 (nemotron) | unit tests only; no configured model; recorded as untested live |
| adapter 3 | unit tests; one lab smoke if a `-hf` model is cached |
| `patch_grounding.py:81` (`transformers.models.qwen2_vl.image_processing_qwen2_vl.smart_resize`, a private path) | import works; `test_vision_patch_layout_inv206.py` |
| SparseEncoder | P10 |
| any other import | grep finds only these two files in both trees |

**jina-hf-runtime is one shared container**, on production's network `rf_ragflow-network`. The lab reaches it through
`ragflow-go-egress-jina-egress-1` (`docker/compose.go-egress.yml:66,226`). Rebuilding it in place would change
**production's** encoder. So:
- The lab proof uses a **separate second instance**, built from a copy of `docker/jina_runtime` with transformers 5.x.
  It needs about 8.5 GB of VRAM on the shared 24 GB GPU (reranker 7.1 GB when running, plus the lab P5 queue), so it
  runs only in a free GPU slot. Any stop or start, the production reranker included, needs the operator's OK.
- **Lab equivalence check:**
  - pin `HF_RUNTIME_REVISION` (`server.py:45`) to one commit in both, so only the runtime changes;
  - fixed set of about 20 pages and 20 queries;
  - reference vectors on the existing 4.x container through the egress. It only reads, but it uses the production GPU,
    so it needs the operator's OK. Candidate vectors on the second instance;
  - compare `/pooling` multivectors (128-d) and `/embed` single vectors (`server.py:372`, `:390`);
  - pass criteria (proposal, the operator may adjust): equal token counts; per-token cosine mean ≥ 0.999 and min ≥ 0.99;
    single-vector cosine ≥ 0.999; identical MaxSim top-5 per query;
  - stop the second instance afterwards.
- **Production step:** the fork unit's deploy, with the operator's OK.
  - Land the fork `pyproject.toml`/`uv.lock` and `docker/jina_runtime/requirements.txt`.
  - Swap the shared container: record the same set on the old container, swap, record again, compare against the same
    criteria; roll back to the old image on failure. Two jina instances can't run side by side next to the reranker.
  - Redeploy the main image in the same window.

**Output:** a lock with transformers 5.15+; equivalence reports for the lab and for production.
**Failure states:** `ResolverConflict`, `JinaDrift`, `DoclingDiff`, `GpuSlotUnavailable`.

### Track B: the adapter switch, gated on production maturity (the lab vendor copy leads, the fork follows at the milestone)

| Unit | One job | Input | Output | Named failure state |
|---|---|---|---|---|
| U1 | remove only the `processor is None` clause from `resources()` (RC-162, Q4) | `:951-954` | adapters may return a `None` processor; a disposed entry still raises | `DisposedWhileInUse` (P9) |
| U2 | adapter + revision plumbing (§2.2); delete adapter 4, `_FAMILY_RULES`, `else 128`, the stub prefixes; in the **lab vendor tree** | §2, §3 | lab diff on a lab branch until U9 (Q7) | `ClaimDrift` (P1-P6) |
| U3 | ST to `[image]>=6,<7`, after U0 | U0 lock | lock with ST 6.x | `ResolverConflict` |
| U4 | lab tests P1-P16 + the existing vision suites | U1-U3 | green | `PinRed` |
| U7 | lab GPU check in a free GPU slot with operator OK, after refreshing the v0.2 and base snapshots online (host cache `/home/jo/rf/.hf-cache` holds v0.2 `6f6fcdf` without an ST config; resolve is local-first, `:72-75`) | U4 | recorded result | `StaleSnapshot`, `AdapterNotApplied`, `PromptMismatch`, `RopeStateLeak` |
| U8 | lab out-of-process ColQwen3.5 runtime (§6.3) + lab tenant row; a new lab dataset selects it end to end | U7 | lab dataset searchable | `RuntimeUnavailable` |

U7 covers:
- (a) the adapter weights took effect: a ViDoRe-subset nDCG@5 within 3 points of the model card's figure, and the
  LoRA-target layers differ from the base and match `adapter_model.safetensors`;
- (b) the query token sequence matches the model card's reference usage;
- (c) pages carry image tokens only;
- (d) concurrent queries interleaved with page encodes equal their serial values;
- (e) the same for ColQwen3.5, in the runtime.

**Milestone: the lab is production-mature (the operator decides).** Then:
- **U9:** the fork follows. Port U1-U3 and U8 to `ragflow_p1`, run the fork tests, and reach parity with
  `python3 -B vision_sidecar/vendor_tool.py verify`. Recreate the lab API, ingestor and admin containers.
  Failure state `VendorDrift`.
- **U6:** production, with operator OK and the GPU idle. Refresh the snapshots, deploy, re-parse `qdrant_vision_test`,
  and run U7(a). Failure states `StaleSnapshot`, `GpuOOM`, `AdapterNotApplied`.
- **U10:** production ColQwen3.5 runtime and tenant row, on operator request.

## 9. Open questions for the operator

- **Q6:** should the pinned-revision rule (Q2) also cover in-process adapters 1 and 2, which pass
  `trust_remote_code=True` unconditionally (`:323`, `:411`)? And should `jina-hf-runtime` require
  `HF_RUNTIME_REVISION` (`server.py:45`)?
- **Q7:** for the vendor-leads-fork period (U2-U8), is a manifest record of the lead acceptable, or should the lab keep
  the change on a lab branch until U9?

### 9.1 Operator decisions (2026-11-16, binding)

- **Q1:** out-of-process runtime for ColQwen3.5 only. The four `vidore/colqwen2.5-v0.2` `HuggingFace` rows stay
  in-process until measured.
- **Q2:** custom-code checkpoints must load from a pinned revision; unpinned custom code is refused (§2.2 step 2, P15).
- **Q3:** accepted: a family repo without an ST v6 config fails clearly.
- **Q4:** RC-162 is fixed here, as U1.
- **Q5:** `vision_pool_strategy` stays `auto` for new ColQwen3.5 datasets until the gold set says otherwise.
- **Q6:** yes. The pinned-revision rule covers in-process adapters 1 (jina-v4) and 2 (nemotron) as well, and
  `jina-hf-runtime` requires `HF_RUNTIME_REVISION`; an unset revision refuses to start. Same refusal shape as Q2.
  Production runs with it unset today (§11), so the production step that brings this rule sets
  `HF_RUNTIME_REVISION=853c867b65b749f3c3c72a06868140d842e04f06` in the same container swap; without it the swap takes
  the production encoder down.
- **Q7:** the lab keeps U2-U8 on a lab branch until U9; the vendor manifest records no lead.
- **Timing:**
  - Track B (the ST v6 adapter switch, the ColQwen3.5 option, the `qdrant_vision_test` re-parse) waits for lab
    production maturity.
  - U0 (transformers in the main image and in `jina-hf-runtime`) is maintenance. The lab proves it on a separate second
    jina instance; production follows as the fork deploy step, with its own equivalence check and the operator's
    deploy OK.

Critical files:
- `rag/llm/vision_retrieval_model.py`
- `rag/svr/task_executor.py` (fork and vendor differ)
- `rag/utils/vision_sparse.py`
- `api/db/services/tenant_llm_service.py`, `api/db/joint_services/tenant_model_service.py` (revision plumbing)
- `pyproject.toml` + `uv.lock`
- `docker/jina_runtime/requirements.txt`

## 10. Binding gaps from sol review r2 (final round; `design_review_r2_sol.md`)

Review r2: ACCEPT WITH FIXES.
- F1-F12 from r1 are resolved, and Track A/U0 is clean.
- The new findings are all in the Q2 revision plumbing (Track B). There is no third review round, so each one below is a
  binding requirement on U2/U4. The U2 code review checks them one by one.

| # | Severity | Requirement |
|---|---|---|
| N2 | High | Refuse custom code that points at another repo: an `auto_map` or `modules.json` entry of the form `repo--module.Class` with `repo` ≠ the checkpoint. transformers loads such code with `code_revision`, which defaults to `revision` only for the same repo (transformers 5.8.1 `dynamic_module_utils.py:606-625`; re-check on ≥5.15). Add a P15 cell. |
| N1 | Medium | The pin is stored in `tenant_model.extra` (the builders read it: `tenant_model_service.py:551-584`, `:659`), not on `TenantLLM`, which has no `extra` column (`db_models.py:1231-1249`). Rows resolved through the legacy `TenantLLM` path (`:45-81`, `:148-159`) carry no pin, so custom code is refused there. Pin the path from storage to the constructor. |
| N3 | Medium | Lab boundary: add an optional `revision` field to the Go vision config (`internal/visioncanonical/index.go:37-46`, built at `internal/ingestion/forkrun/visionmodel.go:124-131`) and to the Python exact-field check (`vision_sidecar/canonical_index.py:44-45`, `:126-135`, `:459-473`). One golden fixture is tested from both sides (cross-boundary rule). Without it, every custom-code checkpoint is refused in the lab; v0.2 is unaffected. |
| V1 | Medium | `verify_api_key` builds the vision model through the same kwargs helper and loads it eagerly (`provider_api_service.py:985-991`, `:1016`, `:1088`, `:1110-1126`). Include these calls in the revision path and pin them. |
| V2 | Medium | `revision` belongs in the cache key (`:962-966`, `:1086`), and `runtime_constructor_kwargs` must keep it when `profile` is empty (`tenant_llm_service.py:73-85` returns early). Add a §7 cell: `model_config.revision` with no profile → constructor → cache key → `_resolve_snapshot_path(revision=)`. Two revisions of one model give two cache entries. |
| V3 | Low | U0 lab check: pin `HF_RUNTIME_REVISION` only on the second instance, to the commit production already resolved (`853c867b65b749f3c3c72a06868140d842e04f06`, §11). Don't recreate the production container for the reference vectors. Keep the old jina image tagged for rollback; the jina Dockerfile installs without a lock, so a rebuild changes more than transformers. |
| V4 | Low, pre-existing | `peft` is in neither `pyproject.toml` nor `uv.lock`, yet v0.2 is a PEFT LoRA adapter. In U3, check what ST v6 depends on, and add `peft` explicitly if it isn't pulled in. U7(a) is the live backstop. |
| V5 | Low | P13 gets a second fake mode that always raises, so "a single-image failure escapes" is actually asserted. |
| V6 | Low | Our transformers-floor check is unconditional, whether or not ST enforces it, so P14 has something to test. |

Remaining unrun gates, by design: ST API behaviour, numerical equivalence, the U0 equivalence check and the U7 GPU checks.

## 11. U0 blocker: jina-v4's remote code does not run on transformers 5 (lab session, 2026-11-16; proposal, operator decision Q8 open)

Found while preparing the U0 second instance. Static reading, read-only probes and public HF/PyPI metadata; nothing was
built or run.

**Finding:**
- `jinaai/jina-embeddings-v4` ships its own model code: `qwen2_5_vl.py` (2,717 lines, a frozen copy of the transformers
  4.5x Qwen2.5-VL modeling), `modeling_jina_embeddings_v4.py` (609), `custom_lora_module.py` (193). The repo's latest
  commit is still `853c867b` (2026-04-08, "Integrate with Sentence Transformers v5.4"). Its ST path (`modules.json` →
  `custom_st.Transformer`) loads the same code.
- Its rotary embedding (`qwen2_5_vl.py:878-887`) does `ROPE_INIT_FUNCTIONS[self.rope_type]` with
  `rope_type = "default"` (`config.json:31,60`). transformers 5.x has no such key:
  - main image (`ragflow_test`), transformers 5.8.1: `['dynamic', 'linear', 'llama3', 'longrope', 'proportional', 'yarn']`;
  - 5.23.0 wheel (`modeling_rope_utils.py:669-676`): same keys, no shim;
  - `jina-hf-runtime`, 4.57.6: still has `'default'`.
- By reading, not run: the model raises `KeyError` while it is built on any transformers 5.x. Recorded on RC-162 as a
  second blocker for in-process jina-v4.
- The same code calls `rope_config_validation` (`:230`), which 5.23 keeps only as a deprecated shim with a
  `FutureWarning`, and imports `SlidingWindowCache`, which 5.23 keeps only as an alias of `StaticCache`
  (`cache_utils.py:2355-2356`). All its other `transformers` imports resolve in 5.23 (AST check of every
  `from transformers… import`).
- Upstream: HF discussion #83 ("ImportError: cannot import name 'SlidingWindowCache'", 2026-02-13) is open with no fix.
  No open pull request addresses transformers 5.
- Merged variant `jinaai/jina-embeddings-v4-vllm-retrieval` (`1c64a041`, 2025-09-17): the retrieval adapter merged into
  stock `Qwen2_5_VLForConditionalGeneration` weights, no `auto_map`, but **no `multi_vector_projector`** (824 keys, none
  of them a projector). It gives the single vector only, not the 128-d page multivectors, so it cannot replace the repo
  on its own.
- Side facts on the running production runtime (read-only probes):
  - `HF_RUNTIME_REVISION` is unset, so it loads `main`, resolved to `853c867b65b749f3c3c72a06868140d842e04f06`.
  - `HF_RUNTIME_ATTN_IMPLEMENTATION=flash_attention_2` is set, but `flash_attn` is not installed (the Dockerfile ignores
    its install failure). The remote code falls back to `sdpa` (`modeling_jina_embeddings_v4.py:572-573`), so
    production runs sdpa: the setting misleads but changes nothing.
- The production reranker (`jina-reranker-m0`) runs the `vllm/vllm-openai:v0.25.1` image with its own dependencies; it is
  not built from `docker/jina_runtime`, so U0 does not reach it.

**Consequence (by reading, not run):** U0 as written ("`jina-hf-runtime` from 4.x to 5.x") fails at model load. The
main-image half is unaffected: production serves jina-v4 through the runtime, and in-process jina-v4 is already broken.

**Options for the jina runtime:**

| Option | What | Rule fit | Cost and risk |
|---|---|---|---|
| A. Native loader (proposed) | Load the base weights into transformers 5's own `Qwen2_5_VLForConditionalGeneration`. Merge the `retrieval` LoRA at load (r 32, alpha 32, so scale 1; visual excluded; it also targets the projector). In our own code add the 128-d `multi_vector_projector`, the masked mean pooling for the single vector (image span for pages, attention mask for text, `modeling_jina_embeddings_v4.py:226-251`) and the processor's prompts and image handling. About 200-300 lines, in `server.py` and later in adapter 1. No `trust_remote_code`. | No frozen 4.x code and no deprecated shims; the model code is upstream-maintained. Custom code leaves the jina path, so Q6's pin then guards weights only. | Evidence so far: 5.23 renames the 4.x checkpoint keys for this class itself (`conversion_mapping.py:1015-1019`: `^visual` → `model.visual`, `^model` → `model.language_model`), and the jina base keys use that 4.x layout (`model.layers` 432, `visual.blocks` 384). The `multi_vector_projector.*` keys are not part of the native class and are loaded separately. The LoRA file (`adapters/adapter_model.safetensors`, 1,518 tensors) is keyed per task (`…lora_A.retrieval.weight`, 506 per task) in the v5 layout, including `multi_vector_projector.lora_{A,B}.retrieval`. Remaining risk: numerical differences between the frozen and the native attention and rope code. The §8 equivalence check decides it. Named failure `JinaDrift`. |
| B. Patched copy of the remote code | Vendor the three files at `853c867b`, patch the rope lookup, load locally. | Keeps a frozen copy of transformers 4.x internals plus calls to v5's deprecated shims: conflicts with the no-deprecated rule. | Small first patch; every later 5.x release that removes a shim breaks it again. |
| C. Keep the runtime on transformers 4.57.x | Bump only the main image. | The runtime stays on the old major line; against the operator's "bump transformers, also in prod". | No work now; defers the problem. |

**Proposal (operator decision Q8):**
- **U0a**, main image to `transformers>=5.15,<6`: §8 Track A unchanged. It does not depend on Q8 and proceeds once builds
  are allowed.
- **U0b**, jina runtime via option A. Before any code: a short design of the loader (key map, LoRA merge, projector,
  processor parity, pins) and one sol pass scoped to this section and that design. Then the lab's second instance with
  the §8 equivalence check as the gate; production follows with the same check and the operator's deploy OK. The same
  loader later fixes in-process adapter 1 (RC-162).
