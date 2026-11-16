# Design: replace `_ColPaliEngineAdapter` with a Sentence Transformers v6 `MultiVectorEncoder` adapter (2026-11-16)

Author: design agent (Opus), for the lab coordinator. Input: `enumeration.md` (same folder), including §6, the operator
decision. Code is in the fork `/home/jo/rf/ragflow_p1` at `fb972ca9c`. Line numbers refer to
`rag/llm/vision_retrieval_model.py` unless another file is named; the lab vendor copy is byte-identical.

Scope:
- Load `vidore/colqwen2.5-v0.2` and the ColQwen/ColPali family through Sentence Transformers (ST) v6
  `MultiVectorEncoder`.
- Make `athrael-soju/colqwen3.5-4.5B-v3` (320-d) an option a new dataset can choose (operator, 2026-11-16).
- jina-embeddings-v4 stays the default for new and existing datasets. Nothing switches automatically, and no dataset is
  migrated or re-encoded except `qdrant_vision_test` (re-parse, with operator OK).

"Verify" marks an ST v6 API detail the implementer must confirm against the installed package.

## 1. Impact checked

### 1.1 Adapter contract and callers

| Item | Fact |
|---|---|
| Interface | `_LocalVisionAdapter :256-296`, classmethods: `matches`, `load` returning `(model, processor)`, `encode_visual_pages` returning `list[np.ndarray]`, `encode_visual_query` returning `np.ndarray` |
| Dispatch | `_LOCAL_HF_ADAPTERS :645-650`; `_resolve_adapter :1010-1017`, first match wins, no match raises `RuntimeError :1014` |
| Load | `_load_cache_entry :1045-1076`: device cuda/cpu `:1046`, dtype bf16 on CUDA else fp32 `:1047`. Snapshot local-first, Hugging Face second, never refreshed (`_resolve_snapshot_path :63-79`); `config.json` read at `:1049` |
| Cache | One process-wide entry per (name, endpoint, token) `:967`, `:1086`; eager load in `__init__ :999`; TTL eviction `:960-961` |
| **Defect (RC-162)** | `resources() :951-954` raises if `processor is None`, and adapters 1 and 2 return `(model, None)` (`:325`, `:413`). So in-process jina-v4 and nemotron cannot run; this has been so since `a83a5f024` (2026-07-27). Re-read by the coordinator 2026-11-16. Production uses jina through `jina-hf-runtime`, so nothing showed it |
| Identity | Only `_load_local_model` calls `record_load` (`:177`, `:183`); it is taken at `:1067`/`:1075` and exposed as `loaded_identity :1214`. Read by `scripts/vidore_ladder.py:110,300` |
| Callers | encode wrappers `:1231-1245`; `HuggingFaceVisionRerank` subclasses the class (`vision_rerank_model.py:34-44`); ingest `task_executor.py:1217-1270` (the OOM ladder catches any `Exception` and halves the batch); query `search.py:588-620`. CodeGraph (lab vendor): no other callers |

### 1.2 What happens to a multivector downstream

Every size is taken from the data, none from the model name.
- Ingest (`task_executor.py:1541-1572`):
  - `pool_multivector_tokens` (`vision_rag.py:327-346`) keeps the dimension.
  - Stage-1 `vision_dense` comes from `pool_multivector_toolkit` (`:805-853`). In `_auto_pool_strategy :856-867`,
    "colqwen" maps to gaussian (`:869-878`); conv1d (`:880-887`) applies to "colpali" only.
  - `vision_global` comes from `pool_multivector :766-780`.
  - `dense_size`/`late_size` are maxima over the data (`:1550-1551`) and go to `create_vision_idx` (`:1637-1648`).
- Qdrant:
  - one collection per dataset (`vision_rag.py:114-122`);
  - sizes come from the caller (`qdrant_conn.py:294-322`);
  - a collection with other sizes is refused, not reused (`:1121-1159`).
- Query: `search.py:588-620` encodes, pools a global vector with `pool_multivector`, and prefetches with the same token
  dimension.
- Scoring: `maxsim_score :753-764` L2-normalises per token (`:743-751`); Qdrant uses COSINE + MAX_SIM. The output only
  has to be a float32 `(tokens, dim)` array.
- Quantization (`vision_rag.py:271-280`, `qdrant_conn.py` up to `:291`) does not depend on dimension.
- `patch_layout` returns `None` for anything that isn't jina (`:727-730`, `:1002-1007`): no ColQwen grounding (as now,
  invariant 206).

### 1.3 Every place that assumes 128-d

| Place | Effect on 320-d |
|---|---|
| `huggingface_retrieval_runtime.py:36,238` | jina remote runtime only (the gate is jina-only, `retrieval_runtime_profile.py:23-26`) |
| `:676,694-704` | `_JinaEmbeddingsV4RemoteProfile` only |
| `task_executor.py:1550` `else 128` | fallback when `dense_vector` has no `.shape`. It cannot be reached because the toolkit returns an ndarray. Delete it |
| `vision_pool_max_rows` clamp 128 (`vision_rag.py:375`), `vision_candidate_k` 128 (`search.py:572`) | row and candidate counts, not dimensions |

The lab code outside `vendor/` has no vector dimension of 128 (grep).

### 1.4 What `_ColPaliEngineAdapter` does today (`:517-642`)

- Claim: `_FAMILY_RULES` substring match on name, `model_type` or architectures (`:528-549`).
- Load: `colpali_engine.models` classes via `_resolve_module_attr` (`:595-596`) and `_load_local_model`. The PEFT base is
  resolved with the same token and endpoint (`:158-162`), the adapter is merged (`:170-177`), `device_map cuda:0`
  (`:146`).
- Pages: `process_images`, one forward pass per batch, `mask_non_image_embeddings=True`, under the class lock (`:526`,
  `:552-561`, `:608-624`).
- Queries: `process_queries` with `rope_deltas=None` under the lock (`:564-573`, `:626-642`); no query prefix of its
  own.
- Output: `_to_numpy` (bf16 to float32, `:733-734`), then `_strip_zero_tokens` (`:736-740`).

## 2. The new adapter: `_MultiVectorEncoderAdapter` (slot 4 in `_LOCAL_HF_ADAPTERS`; adapters 1-3 stay ahead)

### 2.1 Claim

- `matches` is true only if `<resolved_model_path>/config_sentence_transformers.json` exists and declares the
  MultiVectorEncoder model type. Verify the exact key and value, expected `"model_type": "MultiVectorEncoder"`.
- The checkpoint's own ST config decides, so there is no name list. A dense or sparse ST config, such as jina-v4's, does
  not match. The file is read from the snapshot already resolved at `:1048`, with nothing extra fetched.
- Per family:
  - `vidore/colqwen2.5-v0.2` (no `model_type`, not `-hf`, so adapter 3 passes) is claimed here;
  - `-hf` repos and model_type colpali/colqwen2/colmodernvbert stay with adapter 3 (`:446-455`);
  - jina-v4 and nemotron stay with adapters 1 and 2.
- Narrowing: a family repo without an ST v6 config gets `RuntimeError :1014`. Nothing could load it before either
  (Q3).

### 2.2 `load`

1. If `adapter_config.json` exists, resolve the PEFT base snapshot through
   `_resolve_snapshot_path(base, token, endpoint)`, as `:158-162` does today.
2. `MultiVectorEncoder(resolved_model_path, device=str(device), trust_remote_code=True, local_files_only=True,
   token=token, model_kwargs={"dtype": dtype})`. Verify the kwarg names; transformers 5 uses `dtype`.
   - `trust_remote_code=True` as adapters 1 and 2 do (`:323`, `:411`).
   - The model is passed by path, never by name.
3. `model.eval()`.
4. Require `"image"` in `model.modalities` (verify the attribute's shape). Otherwise raise
   `RuntimeError("checkpoint has no image modality")`.
5. `record_load(resolved_model_path, adapter_loaded=<adapter_config.json present>, adapter_path=...)`. Verify that ST
   raises on a bad adapter instead of falling back to the base model; if it falls back, compare the loaded PEFT config
   before recording.
6. Return `(model, None)`, with the U1 fix to `resources()`.

### 2.3 Encoding

- Pages: `model.encode_document(images, batch_size=len(images), convert_to_tensor=False, show_progress_bar=False)`. The
  whole batch keeps the OOM halving at `task_executor.py:1217-1270` meaningful; exceptions propagate unchanged.
- Query: `model.encode_query([query], show_progress_bar=False)[0]`. The ST config supplies the "Query: " prompt; we add
  no prefix.
- Output: each `(tokens, dim)` goes through `Base._strip_zero_tokens(Base._to_numpy(t))`, giving float32.
- Not used:
  - ST `similarity`/`meanmaxsim`: scoring stays in `maxsim_score` and Qdrant;
  - HierarchicalTokenPooling: `pool_multivector_tokens` stays the one doc-side pooling path.
- Verify on a real model whether `encode_document` returns image tokens only (the old `mask_non_image_embeddings`). If it
  doesn't, the token count changes but stays self-consistent after a re-parse (U7).

### 2.4 Lock

- A class-level `threading.Lock` around each `encode_*` call, not around `load`. Why:
  - the model is a process-wide singleton;
  - Qwen-VL keeps `rope_deltas` state on the model, which the old adapter reset (`:564-573`);
  - GPU work is serial anyway.
- Lab check (U7): query, page, query must give identical query vectors. If they don't, reset `rope_deltas` inside the
  lock.

## 3. Deletions and dependency

- Delete:
  - `_ColPaliEngineAdapter`, `_FAMILY_RULES` and its patch helpers (`:517-642`), and the entry at `:649`;
  - the `colpali_engine` prefix in `test/unit_test/api/db/services/conftest.py:145`,
    `test/unit_test/api/utils/test_api_utils_parser_config.py:94` and
    `test/unit_test/api/utils/test_tenant_utils.py:95`;
  - `else 128` at `task_executor.py:1550`.
- Keep `_resolve_module_attr :121-128`; adapter 3 still uses it (`:477-478`).
- Dependency:
  - `pyproject.toml:134` becomes `sentence-transformers[image]>=6.0.0,<7.0.0`;
  - regenerate `uv.lock` (5.6.0 today, `:9874-9875`; specifier `:9196`);
  - check that the resolution keeps transformers 5.8.x (≥5.2 for ColQwen3.5) and huggingface-hub 1.21.x.
- The lab follows by re-vendoring.

## 4. ST 5→6 reach

The only other ST use is `SentenceTransformersSparseModel` (`rag/utils/vision_sparse.py:42-92`). Re-verify on v6:
- `SparseEncoder(model_name, device=..., backend="torch")` (`:46-50`);
- `encode_document(texts, convert_to_tensor=True, convert_to_sparse_tensor=True, save_to_cpu=True)` (`:87-92`) still
  returns a torch sparse tensor;
- the 1-D/2-D handling in `_tensor_to_sparse_vectors` (`:53-70`) still holds.

`test/unit_test/rag/utils/test_vision_sparse.py:74-139` replaces the constructor, so it cannot catch a v6 signature
change; P10 does.

## 5. Equivalence and data

- `qdrant_vision_test` (`ba42fce0…`, 1 document) was encoded by an unknown older runtime that can no longer load.
  - Re-parse it under the new adapter (U6, operator OK).
  - The collection stays 128-d, so the size guard passes.
  - Until then it cannot encode queries anyway.
- "Query: " prefix: colpali-engine ≥0.3.13 dropped it, and the ST config restores the trained prompt. Only queries carry
  it. Whether old pages match new queries is unknowable, which is another reason for the re-parse. After it, pages and
  queries come from one runtime.
- jina-v4 datasets are untouched: adapter 1, `jina-hf-runtime` and the 128-d checks don't change.

## 6. ColQwen3.5 as an option for new datasets

### 6.1 Selection

- The vision model is per dataset: `parser_config.vision_retrieval_id`. It is in the allowlist at
  `vision_rag.py:287-291`, validated at `api/utils/validation_utils.py:593-594`, and required with `enable_vision_rag`
  (`:786-787`).
- It is separate from `embd_id` (`api/db/db_models.py:1274`). So a new dataset can already pair a ColQwen3.5
  `vision_retrieval` tenant_llm row with jina-v4 dense text, with no schema change.
- Gaps:
  - `ensure_vision_retrieval_from_env` (`api/db/joint_services/tenant_model_service.py:337-`) registers only the one
    env-configured model, so a second vision model needs a manual tenant_llm row;
  - nothing checks that the selected model really is a vision model;
  - whether the dataset UI exposes `vision_retrieval_id` was not checked.

  The text/vision encoder split is the operator's separate design.

### 6.2 Dimensions

320-d works end to end through the data-derived sizes (§1.2). A new dataset gets its own 320-d collection and a 320-d
global vector. Pooling and quantization don't depend on dimension, and there is no patch grounding.

### 6.3 VRAM and where it runs (estimates; nothing measured, a GPU queue was running)

- Free on the 24 GB GPU: 24 − 8.5 (`jina-hf-runtime`) − 7.1 (reranker) ≈ 8.4 GB, before CUDA contexts and the docling
  parse (about 8 GiB, `task_executor.py:1221-1226`).
- ColQwen3.5 needs about 9 GB of bf16 weights, plus 1-3 GB of activations at `vision_batch_size` 8.
- The cache is per process and loads eagerly, so the task executor and the API would each hold a copy. **In-process
  does not fit.** ColQwen2.5 (about 7.5 GB) is marginal too.
- **Recommendation: out of process**, one container per model:
  - it serves the existing `/pooling` `token_embed` contract that `RemoteVisionRetrieval` already uses (`:1248-1399`;
    any dimension, `_DefaultRemoteVisionProfile :707-710`);
  - the tenant row uses factory `OpenAI-API-Compatible` with `base_url`;
  - the server imports `_MultiVectorEncoderAdapter`, so there is one implementation path. The jina runtime can't host
    it because it pins transformers <5;
  - benefits: one GPU copy, start and stop under operator control, no change to the main-process client;
  - cost: one HTTP call per image (`:1388`).
- The in-process `HuggingFace` path stays for the colqwen2.5 rows and for a GPU that is otherwise idle.

## 7. Pins (none downloads a model)

Setup: a fake `sentence_transformers` module in `sys.modules`. Its `MultiVectorEncoder` records the constructor kwargs,
has `modalities`, and returns torch tensors of a set shape and dtype from `encode_document`/`encode_query`. Snapshot
directories are `tmp_path` trees with `config.json`, `config_sentence_transformers.json` and `adapter_config.json` as
each case needs. Tests go through `_resolve_adapter`, `adapter.load` and `HuggingFaceVisionRetrieval.encode_*`, with
`_resolve_snapshot_path` patched. The pattern follows `test/unit_test/rag/llm/test_vision_retrieval_cache_lifecycle.py`.

| # | Input-shape cell | Assertion | Mutant killed |
|---|---|---|---|
| P1 | `jinaai/jina-embeddings-v4`, dense ST config | adapter 1 | new adapter first / claims any ST config |
| P2 | `model_type qwen3_vl_nemotron_embed` | adapter 2 | order change |
| P3 | `vidore/colpali-v1.3-hf`; `model_type colqwen2` with an MVE config | adapter 3 | new adapter before adapter 3 |
| P4 | `vidore/colqwen2.5-v0.2`: no model_type, MVE config, `adapter_config.json` | new adapter | claim by name or by any ST file |
| P5 | `athrael-soju/colqwen3.5-4.5B-v3`, MVE config, 320-d fake | new adapter; pages/query `(n, 320)` float32 | hard-coded 128 / reshape |
| P6 | "colqwen2.5" name without an ST config; an unrelated name | `RuntimeError :1014` | a leftover name list |
| P7 | page encode, bf16 fake with a trailing zero row | float32 list, zero rows stripped, `batch_size == len(images)`, `encode_document` called and `encode` not | wrong method; missing cast or strip |
| P8 | query encode | `encode_query` with the raw query (no prefix added); 2-D float32 | our own prefix; `encode` used |
| P9 | `load` returning `(model, None)` through `HuggingFaceVisionRetrieval` | encode works; kwargs carry `trust_remote_code=True`, the path, `local_files_only=True`, the dtype; `loaded_identity.adapter_loaded` follows `adapter_config.json`; no image modality raises | `resources()` defect back; name instead of path; identity missing |
| P10 | `SentenceTransformersSparseModel` against installed ST v6 (fake model dir, or `inspect.signature` of the real `SparseEncoder.__init__`/`encode_document`) | the kwargs we pass exist | v6 signature change |
| P11 | `(40, 320)` through `pool_multivector_tokens("mean_2")` and `pool_multivector_toolkit` | 320-d kept; executor `late_size`/`dense_size` = 320 | dimension-coupled pooling |
| P12 | the fake asserts `_MultiVectorEncoderAdapter._lock.locked()` inside the encode calls | true | lock removed |

## 8. Units, in order

| Unit | One job | Input | Output | Named failure state |
|---|---|---|---|---|
| U1 | Fix `resources()`: disposal is detected by `adapter is None` alone | `:951-954` | adapters may return a `None` processor | `DisposedWhileInUse` misfires (P9) |
| U2 | Add `_MultiVectorEncoderAdapter`; delete adapter 4, `_FAMILY_RULES`, `else 128`, the stub prefixes | §2, §3 | fork diff | `ClaimDrift` (P1-P6) |
| U3 | ST to `[image]>=6,<7`; regenerate `uv.lock` | `pyproject.toml:134` | lock with ST 6.x, transformers 5.8.x | `ResolverConflict` |
| U4 | fork tests P1-P12 + the existing vision suites | U1-U3 | green | `PinRed` |
| U5 | lab re-vendor: manifest, `python3 -B vision_sidecar/vendor_tool.py verify`, recreate the API, ingestor and admin containers | fork commit | lab matches the fork | `VendorDrift` |
| U6 | production (operator OK, GPU queue idle): refresh the `vidore/colqwen2.5-v0.2` and base snapshots online (the local-first resolve `:72-75` never refreshes), re-parse `qdrant_vision_test` | U4 deployed | pages re-encoded; ST-v6 query check passes | `StaleSnapshot`, `GpuOOM` |
| U7 | lab GPU check of §2.3/§2.4: image-only tokens; query, page, query gives the same query vector | U5 | recorded result | `RopeStateLeak` |
| U8 (operator-gated) | out-of-process ColQwen3.5 runtime serving `/pooling`, plus an `OpenAI-API-Compatible` tenant row | §6.3 | a new dataset can select it | `RuntimeUnavailable` |

## 9. Open questions for the operator

- **Q1:** approve the out-of-process runtime for ColQwen3.5 (§6.3)? If yes, should the 4 `vidore/colqwen2.5-v0.2`
  `HuggingFace` rows move to it, given the in-process path is marginal on VRAM? That changes stored rows.
- **Q2:** keep `trust_remote_code=True` unconditionally (as adapters 1 and 2 do), or require a pinned revision for
  custom-code checkpoints?
- **Q3:** accept the narrowing in §2.1, where family repos without an ST v6 config fail clearly instead of being claimed?
- **Q4:** U1 also makes in-process jina-v4 and nemotron loadable again (RC-162). Fix it here, or as its own unit?
- **Q5:** for new ColQwen3.5 datasets, keep `vision_pool_strategy` `auto` (gaussian via "colqwen", `:861`), or set it
  explicitly?

Critical files: `rag/llm/vision_retrieval_model.py`, `rag/svr/task_executor.py`, `rag/utils/vision_sparse.py`,
`pyproject.toml` + `uv.lock`, `test/unit_test/rag/llm/test_vision_retrieval_cache_lifecycle.py` (pin pattern).

### 9.1 Operator decisions (2026-11-16, binding)

- **Q1:** out-of-process runtime for ColQwen3.5 only. The four `vidore/colqwen2.5-v0.2` `HuggingFace` rows stay
  in-process until measured.
- **Q2:** custom-code checkpoints (`trust_remote_code=True`) must load from a pinned revision; unpinned custom code is
  refused. This changes §2.2 step 2 and adds a pin (pinned revision accepted; unpinned custom code refused).
- **Q3:** accepted. A family repo without an ST v6 config fails clearly.
- **Q4:** RC-162 is fixed here, as U1.
- **Q5:** `vision_pool_strategy` stays `auto` for new ColQwen3.5 datasets until the gold set says otherwise.
- **Timing:** nothing switches before the lab product is production-mature. This design is implemented and proven in
  the lab first. Production deploy, the `qdrant_vision_test` re-parse (U6) and any encoder or runtime switch wait for
  that milestone.
