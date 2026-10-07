# Gate V slice 3 — design survey: the fork's vision step inside index mode

Read-only survey, 2026-10-07, against plan `gate_v_plan_v3.md` (V1 seam, v3.1 amendments R3-1, R3-7, R3-8,
R3-10). Nothing was changed. Paths are relative to `/home/jo/rf/ragflow_go`; `V/` is
`vision_sidecar/vendor/`. Line numbers are of the current tree. One read-only check ran: the lab image
(`ragflow-go-lab-app:local`) imports `visual_rag`, `sentence_transformers`, `pdfplumber`, `requests`, `httpx`,
`xxhash`; `test_canonical_index` passes 6/6 there; the ingestor container has `ShmSize` 64 MiB, `Memory` 12 GiB,
`PidsLimit` 512.

## 1. The refactored TaskHandler's vision chain

`V/rag/svr/task_executor_refactor/task_handler.py`, `_run_standard_chunking_impl` (starts ~L920):

1. L928-932 setup: `ctx = self._task_context`, `task_id = ctx.id`, `task_tenant_id = ctx.tenant_id`,
   `task_dataset_id = ctx.kb_id`, `task_doc_id = ctx.doc_id`.
2. L938-942: `binary` is the source from storage (`File2DocumentService.get_storage_address` +
   `_get_storage_binary`). Index mode has neither; it takes `binary` from the new `source` field.
3. L944: `chunks = await chunk_service.build_chunks(binary, ...)`. This is the one list object that is then
   embedded in place (`embed_chunks(chunks, ...)` ~L982), inserted (`insert_chunks(task_id, task_tenant_id,
   task_dataset_id, chunks)` ~L1015) and passed to vision. Index mode has the equivalent: `chunks =
   copy.deepcopy(request["chunks"])` (`canonical_index.py:225`), and R3-10 requires the vision call to take that
   same `chunks`, not `request["chunks"]`.
4. Vision block L1023-1054:
   - `from rag.svr.task_executor import _supports_vision_sidecar_indexing, _effective_vision_parser_config,
     run_vision_sidecar` (L1027).
   - `vision_enabled = is_vision_enabled(_effective_vision_parser_config(ctx.raw_task))` (L1032);
     `vision_required = vision_enabled and _supports_vision_sidecar_indexing(ctx.raw_task)`. If enabled and not
     supported, the fork only logs and indexes text-only (never in scope: PDF only).
   - `await run_vision_sidecar(ctx.raw_task, binary, chunks, ctx.progress_cb, task_tenant_id=...,
     task_dataset_id=..., task_doc_id=..., inserted_text_chunks=True)` (L1041-1050).
   - `except Exception as e: ctx.progress_cb(-1, msg=f"Vision indexing failed: {e}"); raise` (L1051-1054).
   - Reached only when `chunks` is non-empty and `insert_chunks` returned truthy (the `if not chunks` branch
     returns before; L971-982). Index mode must mirror this: vision only after the `inserted` check
     (`canonical_index.py:240-241`), never in the empty-chunks early return (L226-228).
5. Task dict keys read along the chain (the same dict object is `ctx.raw_task` and `request["task"]`, not a
   copy): `id`, `tenant_id`, `kb_id`, `doc_id`, `name`, `type` (must equal `FileType.PDF.value`), `from_page`,
   `to_page`, `language`, `parser_config`, `kb_parser_config`. `size`, `location` are not read by vision.
   Go's `forkTask` (`internal/ingestion/forkrun/runner.go` ~L316-327) sends all of them.
6. Progress binding: `TaskContext.__init__` (`task_context.py` L283-289) binds
   `partial(callbacks.progress, self.id, self.from_page, self.to_page)`; `ctx.progress_cb` is that partial.
   Vision calls `progress_callback(msg=...)` and `progress_callback(-1, msg=...)`, which map to
   `canonical.progress(task_id, from_page, to_page, prog=None|-1, msg)` (`canonical.py:257-260`).

`V/rag/svr/task_executor.py` chain inside `run_vision_sidecar` (L1511-1618):

| Step | Anchor | Notes |
|---|---|---|
| `gc.collect()`, `torch.cuda.empty_cache()` if available | L1527-1534 | `CUDA_VISIBLE_DEVICES=""` so false |
| `progress_callback(msg="Loading vision model...")` | L1537 | |
| `resolve_vision_runtime(task)` | L449-470 | `parser_config = _effective_vision_parser_config(task)` (L414-446: deep copy of `task["parser_config"]`, KB values for `VISION_PARSER_CONFIG_KEYS` override, doc `enable_vision_rag is False` wins); returns `(None, None)` unless `settings.DOC_ENGINE_QDRANT` and `enable_vision_rag` |
| model config | L456-462 | `vision_retrieval_id` set: `get_vision_model_config_by_name(tenant_id, LLMType.VISION_RETRIEVAL, name)` (>=2 `@` goes to provider-instance tables, else legacy `get_model_config_by_type_and_name`); else `tenant_vision_retrieval_id`: `get_model_config_by_id(...)`; else RuntimeError |
| `LLMBundle(tenant_id, model_config, lang=task["language"])` | L463 | `LLM4Tenant.__init__` (`tenant_llm_service.py` L708-735) |
| sparse model | L464-469 | `vision_sparse_mode(pc) != "off"`: `get_vision_sparse_model(mode, vision_sparse_model_id(pc))` (`vision_sparse.py` `get_vision_sparse_model`; `sentence_transformers` mode builds `SentenceTransformersSparseModel(model_name)`) |
| `build_vision_points(task, binary, chunks, vision_model, sparse_model, progress_callback)` | L1184-1508 | below |
| empty-points handling | L1547-1575 | native-prose-only returns; else RuntimeError |
| insert loop | L1577-1597 | batches of <=4 points; `has_canceled(task.get("id"))` (module global, patched); `thread_pool_exec(settings.docStoreConn.insert, batch, vision_index_name(tenant, kb), kb)`; a non-empty result calls `progress_callback(-1, ...)` then raises |
| failure | L1598-1617 | `except TaskCanceledException` and `except Exception`: `progress_callback(-1, ...)` (the latter), then `await cleanup_partial_document_index(...)` when `inserted_text_chunks`, then `raise` |

`build_vision_points` (what it does, in order):
- `_render_vision_units(binary, task)` (L891-965, run in a thread): `dpi = vision_page_dpi` from the effective
  config; PDF path calls `rag.utils.pdf_render_isolated.render_pdf_pages_isolated(binary, from_page=task from_page,
  to_page=task to_page, dpi)` (L918-924) under an in-process lock keyed in `sys.modules`; any page failure or
  empty render raises RuntimeError (fail-closed).
- `inspect_pdf_regions(binary, set(pages))` in a thread (L1239); this loop **mutates every chunk**:
  `chunk["source_region_provenance"] = region_provenance(...)` (L1241-1242).
- `_load_structural_region_vision_units` (L763-829; id `xxh64("vision::{doc}::block::{chunk}::{block}::{page}")`;
  crops page images in-process) and `_load_region_vision_units` (L832-872; **reads stored objects**:
  `id2image(chunk["img_id"], partial(settings.STORAGE_IMPL.get))`, called as `get(bucket=, fnm=)`).
- page units (id `xxh64("vision::{doc}::{page}")`), `upright_landscape_for_encoder`, `stamp_navigation_units`.
- optional autocrop (`visual_rag`), `_pad_unit_images_to_aspect_limit`.
- per batch: `_encode_visual_batch_resilient` (L1110-1163: `vision_model.encode_visual_pages` in a thread; retries
  with 2/8/32/128 s sleeps, up to 5 attempts for a single image, then batch halving; polls module-global
  `has_canceled`), optional `sparse_model.encode` in a thread, `pool_multivector_tokens`,
  `vision_model.pool_multivector_toolkit`, optional `pool_multivector` for `vision_global`.
- page and structural units with no `img_id`: `image2id(payload, partial(settings.STORAGE_IMPL.put,
  tenant_id=task["tenant_id"]), payload["id"], task["kb_id"])` (L1462; `base64_image.py` L33-131: JPEG-encode,
  `async with minio_limiter`, `put(bucket=kb_id, fnm=unit id, binary=jpeg, tenant_id=...)`; a `None` return raises
  RuntimeError; `img_id = f"{kb_id}-{unit id}"`). Region units with an `img_id` keep the chunk's own.
- last: `settings.docStoreConn.create_vision_idx(vision_index_name(tenant, kb), dense, late, global, quantization=)`
  (L1497-1503) **after** all images were put and **before** the first point insert. A False return raises
  RuntimeError("stale schema"). Consequence for the gateway: objects are put before the collection exists.
- returns the list of payload dicts; nothing else is returned. `run_vision_sidecar` returns None.

Returns/raises: returns None on success (also on the legitimate native-prose-only case, L1561-1565); raises
`TaskCanceledException` (never in index mode, `has_canceled` is `lambda *a: False`, `canonical_bootstrap.py:341`)
or any `Exception` (RuntimeError for render/no-points/stale schema/insert error). `SideEffectDenied` is a
`BaseException`, so it passes every `except Exception` in the chain (`canonical.py:35`).

## 2. Every external touch inside canonical_index.py's process

`index()` today: `load_index_modules()` -> `Gateway` -> `install_adapters` -> `TaskContext` -> deepcopy chunks ->
`LLMBundle(embedding)` -> `embed_chunks` -> `settings.docStoreConn = qdrant_connection(...)` -> `create_idx` ->
`insert_chunks` (`canonical_index.py:207-243`). `isolate("index")` (`canonical_bootstrap.py:138-184`) runs first:
env cleared, `HF_HUB_OFFLINE=1`, `HF_HOME=/lab-hf`, `DEVICE=cpu`, `CUDA_VISIBLE_DEVICES=""`, `OMP/OPENBLAS/MKL=2`,
`RLIMIT_CPU` = 3 h x cpus, `RLIMIT_FSIZE` = 4 x MAX_SOURCE, SIGALRM at 3 h, audit hook installed.

Audit hook rules (`canonical_bootstrap.py:91-115`): process events recorded and allowed (cap 256 programs);
`getaddrinfo`/`connect` only for allowlisted pairs (`allow_endpoint`, from `endpoints()`); `open` for write only
under `/tmp`; reads only under `/sidecar /lab-python /lab-assets /lab-hf /tmp /usr /lib /lib64 /proc /sys /dev` plus
a few `/etc` files and `/run/secrets/model-api-key`.

| # | Touch | Where | Covered today by | New adapter needed |
|---|---|---|---|---|
| 1 | `settings.DOC_ENGINE_QDRANT` | `task_executor.py:451` (the only reader on the vision path) | none (False: `DOC_ENGINE` env cleared, default `elasticsearch`, `settings.py:172-177`) | set True (A1) |
| 2 | `settings.QDRANT` | read only by `rag/utils/sparse_vector.py:_sparse_config` (L84-94, used by the text embedder `embedding_model.py:214-223`); default `{}` (`settings.py:216`) so sparse stays off | none needed today | pin: stays `{}` after flip (A1) |
| 3 | `settings.docStoreConn` | `create_vision_idx` (L1497) and `insert` (L1583) | `settings.docStoreConn = qdrant_connection(gateway_url)` at `canonical_index.py:235`, real `QdrantConnection`, qdrant_client REST to `<gateway>/qdrant` | none (reuse). Gateway must accept the vision calls: `collection_exists`, `get_collection` (`_vision_schema_matches`, `qdrant_conn.py:1032`), `create_collection` with multivector config, `update_collection` for `_ensure_sparse_schema` (L821-830, called by `insert` when the collection exists), `upsert` |
| 4 | `settings.STORAGE_IMPL.get` | `id2image` for region units (`task_executor.py:841`), kwargs `bucket=,fnm=` | `Storage` has only `delete` (`canonical_index.py:168-170`) | `get` via `/objects/get` for `object_keys` only (A3) |
| 5 | `settings.STORAGE_IMPL.put` | `image2id` (`task_executor.py:1462`), kwargs `bucket=,fnm=,binary=,tenant_id=`; returns must be non-None | none | `put` via `/objects/put` (A3) |
| 6 | model lookup | `get_vision_model_config_by_name` / `get_model_config_by_id`, imported by name into `task_executor` (L89-95) | none (real ones read SQL, `settings.FACTORY_LLM_INFOS` is None) | replace both on the `rag.svr.task_executor` module (A2) |
| 7 | `TenantLLMService.model_instance` | `tenant_llm_service.py:277-278`: `model_config.get("api_key_payload", model_config["api_key"])` evaluates `["api_key"]` eagerly; vision dispatch via `_vision_model_instance` (L230-245) | DB wrapper removed (`canonical_index.py:165`) | api_key injection in A2 |
| 8 | `LLMBundle` usage accounting | `llm_service.py:224-236`: `increase_usage_by_id` (SQL) only if `model_config.get("id")` and factory != Builtin | none | strict field set, no `id` (A2); plus a deny stub on `TenantLLMService.increase_usage_by_id` as a pin |
| 9 | Langfuse | `LLM4Tenant.__init__` L723 | `TenantLangfuseService.filter_by_tenant` -> None (`canonical_index.py:166`) | none |
| 10 | network: Jina runtime | `HuggingFaceVisionRetrieval.__init__` (`vision_retrieval_model.py:929-973`): remote branch iff `should_use_remote_huggingface_runtime(profile, model_name, base_url)` (`huggingface_retrieval_runtime.py:39-49`: explicit Jina v4 profile, or non-empty base_url with a known Jina v4 model name). The client is `HuggingFaceRetrievalRuntimeClient` using **`requests.post`** to `<api_base>/pooling` (L131-159, `encode_visual_pages` ~L255); header `Authorization` only when key is non-empty and != `"x"` | `endpoints()` allowlists the embedding model host:port and `allow_endpoint` pre-resolves it (`canonical.py:364-365`) | `endpoints()` adds the vision pair when it differs (lab: same `jina-egress:18080`, so none). **If the profile is not remote, the class falls to the local branch (`snapshot_download`, local torch weights, hub egress)**: the config must carry `profile`/`runtime_model_name` or a known Jina name, and a test must pin `remote_runtime is not None` |
| 11 | SPLADE load | `get_vision_sparse_model` (L131 import, L469 call) -> `SentenceTransformersSparseModel` (`vision_sparse.py:38-60`, `SparseEncoder(name, device="cuda" if available else "cpu", backend="torch")`) | none; weights in `/lab-hf` (`splade-weights.txt`: load 6.9 s, 1369 MiB RSS, but **measured outside `isolate()`/the audit hook**) | wrap `executor.get_vision_sparse_model` (A8); verify the load under the hook (reads of `/lab-hf` pass; any hub lock-file write would hit `file_write_denied`) |
| 12 | subprocess | `render_pdf_pages_isolated`: `ProcessPoolExecutor(max_workers=1, mp_context=spawn)` (`pdf_render_isolated.py:80-93`) plus multiprocessing's resource tracker | audit records process events (the C-level `subprocess.Popen` event fires for spawn; programs recorded) but the child **has no audit hook, no rlimit change, no network restriction** (a fresh interpreter; only the env and inherited rlimits carry over) | A5 (acceptance 6) |
| 13 | filesystem writes | `/tmp` only: spawn child, PIL, torch; `/dev/shm` semaphores for the pool (C-level, not audited) | audit allows `/tmp` | none; note `/dev/shm` must exist and be writable (64 MiB default is enough, the PDF travels over a pipe) |
| 14 | Redis | `has_canceled` -> `REDIS_CONN.get` | `executor.has_canceled = lambda *a: False`, `REDIS_CONN = Closed()` (`canonical_bootstrap.py:338-341`); module-global lookup, so `_encode_visual_batch_resilient` and the insert loop use the patched one | none |
| 15 | `cleanup_partial_document_index` | `task_executor.py:473-538`; module-global, called from `run_vision_sidecar` L1604/L1613; touches `DocumentService.delete_chunk_images`, `settings.docStoreConn.delete`, `DocumentService.delete_vision_points_by_doc_id`, `DocMetadataService.delete_document_metadata` (all DB or store) | none | A7: replace with re-raise (see the progress finding below) |
| 16 | `DocumentService` / `TaskService` / `REDIS_CONN` etc. | not reached on the vision path except through #15 | `get_by_id` and `update_chunk_ids` adapters exist for the text insert | none |
| 17 | torch / CPU | SPLADE, `visual_rag` autocrop, `pool_multivector_*` | `OMP_NUM_THREADS=2` etc. from `isolate()` | none |
| 18 | `thread_pool_exec` | one short-lived executor per call (`common/misc_utils.py:245-260`); audit hook is process-wide so thread I/O is covered | n/a | gateway client is shared across threads: `httpx.Client` is thread-safe |

### Finding F1 — `progress(-1)` masks every vision error (needs a decision)

`canonical.progress` raises `SideEffectDenied("parser_failure")` for `prog < 0` (`canonical.py:257-260`), and index
mode binds that same function (`canonical.py:366`, `canonical_index.py:223`). In `run_vision_sidecar`, the
`except Exception as e:` branch calls `progress_callback(-1, msg=...)` first (L1611): it raises a `BaseException`
from inside the handler, so (a) the original RuntimeError is replaced by `parser_failure` in
`failure_code` (stderr then reads only `canonical: parser_failure`), and (b) `cleanup_partial_document_index` is
never reached. The same holds for the insert-error branch (L1590) and for `task_handler.py:1052`. The plan's
"adapter that re-raises the original error untouched" is therefore reached only on the `TaskCanceledException`
branch, which never fires in index mode. Options:
- (recommended) bind an index-mode progress that records the failure as a bounded event (class name only, no
  message text) and returns instead of raising for `prog < 0`; the call sites all `raise` or `return False`
  right after (verified: `chunk_service.py:407-472`, `task_executor.py:1590,1611`, `task_handler.py:1052`). Then
  the original exception reaches `failure_code` (`runtime_failure:RuntimeError:<module>`) and A7 is exercised.
  This also changes the text path's diagnostics (`parser_failure` becomes `insert_failed`/the real class), so the
  Go side's error mapping and one pin each need re-checking.
- keep raising and accept that vision failures are all `parser_failure`; then A7 is dead code and should not be
  written. Either way, pin which one holds.

## 3. Request, input caps and Go today

`canonical_index.py`:
- `REQUEST_FIELDS` (L25-26): `schema, request_id, scope, profile, task, chunks, collection, model_config,
  embedding_batch_size, doc_bulk_size, gateway_url`; `fields(request, REQUEST_FIELDS)` demands the exact set
  (`canonical.py:52-55`).
- `model_config` (L61-63): `MODEL_FIELDS = {llm_factory, llm_name, model_type, api_base, max_tokens}` all required,
  `MODEL_OPTIONAL = {profile, runtime_model_name, is_tools}`; anything else (including `api_key`) is the generic
  `model_config` error. Credential injected at use: `dict(request["model_config"], api_key=model_key(),
  model_type="embedding")` (L229); `model_key()` reads `/run/secrets/model-api-key`, empty if absent (L194-204).
- Order in `index()`: embed (L233-234) -> `docStoreConn` + `create_idx` (L235-237) -> `insert_chunks` (L238-239)
  -> `inserted` check (L240-241) -> return `{token_count, vector_size, chunk_count, embedding_events}` (L242-243).
  The vision call slots between L241 and L242.
- Task validation in `read_index_request` (L46-49) is thinner than canonical's (`canonical.py:109-136`): no
  `name/size/type/from_page/to_page/language/parser_config` checks. Vision needs them, so they move or repeat.

Go today:
- `internal/visioncanonical/index.go` L26-38: `IndexRequest{Schema, RequestID, Scope, Profile, Task, Chunks,
  Collection, ModelConfig, EmbeddingBatchSize, DocBulkSize, GatewayURL}`; `IndexModelConfig` has only the five
  required fields (no `profile`, `runtime_model_name`, `is_tools`; the vision config needs the first two, V4).
  `CallIndex` rejects `len(data) > limits.MaxRequestBytes` (index.go ~L88).
- `forkrun/runner.go` `indexRange` (~L267-300): builds the request from `canonical.Chunks`, `taskJSON`,
  `modelConfig`; builds `objects` ([bucket,key] pairs) from `canonical.Objects` for the gateway attempt; does not
  have `src` (the `Source`) in scope (`Run` holds it, L113-118; `canonicalRange` gets it) so `indexRange` needs it.
- Caps: `canonical.py:21-22` `MAX_SOURCE = 128 MiB (134217728)`, `MAX_INPUT = (MAX_SOURCE+2)//3*4 + 8 MiB =
  187,345,580`; `sidecar.go:27-47` `maxRequest = (maxSource+2)/3*4 + 8<<20` shared by `SidecarLimits` for plan,
  canonical and index. R3-1 index cap = 178,956,972 + 67,108,864 + 8,388,608 = **254,454,444** in both languages.
  Other places that bake in the old cap: `canonical.py:390` (`main()` reads `MAX_INPUT + 1` from stdin **before**
  mode dispatch, so a larger index request would be truncated and refused as `input_limit`; main must read
  `max(...) + 1` and each mode must check its own cap; canonical mode then re-reads from the `BytesIO` with its own
  limit, `canonical.py:91-93`), `canonical_index.py:32`, and `arm_input_deadline` (60 s for the read; fine).
  `request_schema(blob)` (`canonical.py:349-356`) `json.loads` the whole blob just to read `schema`: with a
  ~250 MB request this adds a full parse and a copy; consider a prefix sniff. Memory in the sidecar process for a
  maximal request: blob + str + parsed dict + decoded source + render copies; measure under the 12 GiB container
  (shared with the Go ingestor and other sidecars; the process is the first OOM victim, `oom_score_adj` 1000).
- Plan mode currently **refuses** vision documents (`canonical_plan.py:~283-285`, `is_vision_enabled_for_doc` ->
  `refused: "vision"`); that refusal is what slice 3 and the Go lease predicate replace.

## 4. Adapter-by-adapter sketch (Python)

Design rule: put each adapter in a function that takes its collaborators explicitly (`executor`, `settings`,
`gateway`, request fields), so the unit tier can drive it with `SimpleNamespace` stubs without importing the fork,
and the lab tier can drive it with the real modules in a fresh process.

### R0. Request shape and validation (`read_index_request`)
Recommend one shape: three new always-present, nullable fields (exact field set preserved; Go serializes `null`
for ranges without vision).

```python
VISION_FIELDS = ("source", "vision_model_config", "object_keys")
INDEX_MAX_INPUT = (MAX_SOURCE + 2) // 3 * 4 + MAX_OUTPUT + 8 * 1024 * 1024      # 254,454,444, pinned == Go
REQUEST_FIELDS = (..., "gateway_url") + VISION_FIELDS

def read_index_request(blob):                      # returns (request, binary_or_None)
    if len(blob) > INDEX_MAX_INPUT: raise BoundaryError("input_limit")
    ...existing...
    present = [request[k] is not None for k in VISION_FIELDS]
    if any(present) and not all(present): raise BoundaryError("vision_fields")
    if not any(present): return request, None
    binary = read_source(request["source"])                 # canonical.py:146: name, b64 strict, digest, <= MAX_SOURCE
    task = request["task"]
    if task.get("name") != request["source"]["name"] or task.get("size") != len(binary) (type int):
        raise BoundaryError("task_source")
    if task.get("type") != "pdf" or not task["name"].lower().endswith(".pdf"): BoundaryError("unsupported_type")
    from_page/to_page ints 0 <= f < t <= 100000; language non-empty str <= 64; parser_config, kb_parser_config dicts
    object_keys: list of [bucket, key] <= MAX_OBJECTS, bucket == scope["kb_id"], key matches
        r"[A-Za-z0-9_.:-]{1,255}", no duplicates                      # same alphabet ObjectCapture.put enforces
    vm = request["vision_model_config"]
    for named, code in (("api_key", "vision_model_credential"), ("api_key_payload", "api_key_payload"),
                        ("id", "vision_legacy_model")):
        if named in vm: raise BoundaryError(code)                      # R3-7, R2-9: named reasons first
    check set(vm) as for the text model_config (MODEL_FIELDS, MODEL_OPTIONAL) and vm["model_type"] == "vision_retrieval"
    return request, binary
```
`endpoints(request)` appends the `vision_model_config["api_base"]` pair when it is not already present
(dedupe; lab: no change). `run_index_mode` (`canonical.py:359-367`) unpacks the tuple.

### R1. Where the vision call slots in (`index()`)

```python
        inserted = await ChunkService(ctx).insert_chunks(...)
        if not inserted: raise BoundaryError("insert_failed")
        # Same decision as task_handler.py:1027-1033, by the fork's own functions.
        from rag.svr.task_executor import (_effective_vision_parser_config, _supports_vision_sidecar_indexing,
                                           run_vision_sidecar)
        from rag.utils.vision_rag import is_vision_enabled
        enabled = is_vision_enabled(_effective_vision_parser_config(ctx.raw_task))
        if enabled != (binary is not None): raise BoundaryError("vision_inputs")      # no silent text-only
        if enabled and not _supports_vision_sidecar_indexing(ctx.raw_task): raise BoundaryError("vision_unsupported")
        if enabled:
            install_vision_adapters(request, gateway, modules, binary)
            await run_vision_sidecar(ctx.raw_task, binary, chunks, ctx.progress_cb,
                                     task_tenant_id=ctx.tenant_id, task_dataset_id=ctx.kb_id, task_doc_id=ctx.doc_id,
                                     inserted_text_chunks=True)
```
`chunks` is the object `embed_chunks` and `insert_chunks` mutated (R3-10; `ctx.raw_task` is `request["task"]`).
The fork's `except Exception: progress_cb(-1,...); raise` wrapper is handler code; skip it (see F1). Free
`request["source"]["bytes_b64"]` after decoding (`request["source"] = None`) to cap peak memory.

### A1. `DOC_ENGINE_QDRANT`
Plan: true for all of index mode, then rerun the Gate D text readback. A narrower, equivalent alternative: set it
just before `run_vision_sidecar` (its only reader on the chain is `task_executor.py:451`), so the text embed/insert
path never sees the flip and no text path is touched. Either way:
```python
settings.DOC_ENGINE_QDRANT = True
assert not settings.QDRANT                      # {} : sparse_vector._sparse_config() -> disabled; never set sparse_model
```
Pin: after the flip `get_sparse_embedding_model() is None` and `HuggingFaceEmbed(...).supports_sparse()` is False
with `settings.QDRANT == {}`; mutation: set `settings.QDRANT = {"sparse_model": "token"}` and the pin fails.

### A2. Vision model lookup (`vision_model_config` + `api_key`)
```python
def vision_model_lookup(request, executor):
    scope, vm = request["scope"], request["vision_model_config"]
    def by_name(tenant_id, model_type, model_name):
        if tenant_id != scope["tenant_id"]: raise SideEffectDenied("tenant_scope")
        if getattr(model_type, "value", model_type) != "vision_retrieval": raise SideEffectDenied("vision_model_type")
        if str(model_name).count("@") < 2: raise SideEffectDenied("vision_legacy_model")      # R3-8
        return dict(vm, api_key=model_key(), model_type="vision_retrieval")
    def by_id(*args, **kwargs): raise SideEffectDenied("vision_legacy_model")                # tenant_vision_retrieval_id
    executor.get_vision_model_config_by_name = by_name
    executor.get_model_config_by_id = by_id
    TenantLLMService.increase_usage_by_id = staticmethod(lambda *a, **k: deny("vision_usage_accounting"))  # pin
```
Notes: patch on the `rag.svr.task_executor` module (names imported at L89-95), not on the joint-service module.
`dict(vm, api_key=...)` is required because `model_instance` evaluates `model_config["api_key"]` as the default
(`tenant_llm_service.py:277`); no `id` key means `LLMBundle.encode_visual_pages` skips accounting
(`llm_service.py:228`). Open: nothing binds `model_name` (the dataset's `vision_retrieval_id`) to the config Go
resolved; add a cheap check `model_name.split("@")[0] == vm["llm_name"]` only if Go's resolver guarantees that form
(otherwise carry the ref in the request). `SideEffectDenied` codes must match `[a-z_]{1,64}` to survive
`failure_code` (`canonical.py:328`).

### A3. Storage (`object_keys`, `/objects/get`, `/objects/put`)
```python
class Storage:                                           # extends canonical_index.py:168
    def __init__(self, gateway, scope, object_keys): self.allowed = {tuple(k) for k in object_keys}; ...
    def get(self, bucket, fnm, **kwargs):                 # called get(bucket=..., fnm=...) by id2image
        if (bucket, fnm) not in self.allowed: raise SideEffectDenied("object_read")
        return self.gateway.get_object(bucket, fnm)       # GET /objects/get?bucket=&key=  -> raw bytes
    def put(self, *, bucket, fnm, binary, tenant_id=None):   # as ObjectCapture.put, canonical.py:187-205
        scope checks (bucket == kb_id, tenant_id == tenant): "object_scope"; key regex: "object_key"; bytes: "object_bytes"
        self.gateway.put_object(bucket, fnm, bytes(binary))   # PUT /objects/put?bucket=&key=  body JPEG
        return True                                           # image2id fails closed on None (base64_image.py:118-131)
    def delete(...): unchanged
# Gateway additions (non-JSON bodies; _call does response.json()):
def get_object(self, bucket, key):
    r = self.client.get(self.base + "/objects/get", params={"bucket": bucket, "key": key})
    if r.status_code != 200 or len(r.content) > MAX_OBJECT_BYTES: raise SideEffectDenied("gateway_refused")
    return r.content
def put_object(self, bucket, key, data):
    r = self.client.put(self.base + "/objects/put", params={"bucket": bucket, "key": key}, content=data,
                        headers={"Content-Type": "image/jpeg"})
    if r.status_code // 100 != 2: raise SideEffectDenied("gateway_refused")
```
Both refusals are `BaseException`, so `id2image`'s `except Exception` (`base64_image.py:~176`) cannot swallow them
(review 13) and `image2id`'s thread-pool future propagates them. Edge: `parse_storage_composite_id` splits
`img_id` on the first `-`; an identifier containing `-` (allowed by `identifier()`) makes the fork read the wrong
bucket (the fork silently drops the region unit on NoSuchKey; this adapter fails the range). Production ids are
uuid hex (no `-`); decide whether Go refuses `-` in kb ids for vision or accepts the divergence.

### A4. Qdrant connection
No change: `settings.docStoreConn` (set before the text `create_idx`, `canonical_index.py:235`) already carries
every attribute `create_vision_idx` and `insert` use (`logger, prefer_grpc, timeout, url, client`; verified in
`QdrantConnection.__init__`, `qdrant_conn.py:65-82`). Gateway-side facts for slice 2: `index_exist` swallows
exceptions and returns False (L1159-1164), so a gateway refusal on the existence probe makes the fork try to
create; `insert` retries 3 times with 1 s sleeps and returns the error list (so a gateway 4xx on upsert becomes
`Insert vision point error: ...`); the points are not built until `create_vision_idx`, i.e. after the page images
are already put.

### A5. Renderer isolation (acceptance 6)
`render_pdf_pages_isolated` spawns an unrestricted child. Replace it on the module (the fork imports it at call
time, `task_executor.py:~913`) with the same algorithm in a child that installs the hook:
```python
import multiprocessing, concurrent.futures
import rag.utils.pdf_render_isolated as r
def render_isolated(binary, from_page, to_page, dpi):
    with concurrent.futures.ProcessPoolExecutor(max_workers=1, mp_context=multiprocessing.get_context("spawn"),
                                                initializer=canonical_bootstrap.isolate_render_child) as pool:
        return pool.submit(r.render_pdf_page_range, binary, from_page, to_page, dpi).result()
r.render_pdf_pages_isolated = render_isolated
```
`isolate_render_child()` (new, module-level so the spawn child can unpickle it): set `RLIMIT_CORE`, `RLIMIT_CPU`,
`RLIMIT_FSIZE`, `SIGALRM` for the remaining budget, `sys.addaudithook(audit)` with empty `_RESOLVE_ALLOW` /
`_CONNECT_ALLOW` (all network denied), no `isolate()`-style mount check needed beyond what the parent did. The
child's sys.path comes from the parent (the vendor dir was inserted by `lab_imports.activate`, L48), `VendorFinder`
is not carried over (only protective), `canonical.py` is re-imported as `__mp_main__` (its `__main__` guard keeps
it inert). Risks: a C-level audit event for the child spawn is recorded (python path appears in `executed`; Go's
`validExecuted` accepts any distinct program string <= `maxProgramBytes`); native libraries (pdfium) are not
under the Python hook; the renderer has never run inside the hooked parent here, so the first lab test must prove
that spawn + `/dev/shm` semaphores + pickling a 128 MiB `bytes` work under `isolate("index")`.

### A6. `has_canceled`
No new adapter. `executor.has_canceled` is replaced in `load_index_modules` (`canonical_bootstrap.py:341`);
`run_vision_sidecar` L1580 and `_encode_visual_batch_resilient` L1125 look the name up in the module globals at call
time, and `TaskCallbacks.has_canceled` captures it after the patch. Go cancels by refusing mutations and killing the
process. Residual: a cancelled range is only noticed at the gateway, so an encode retry ladder (up to ~170 s of
sleeps for one failing image, plus halving) can keep the process alive until Go terminates it; acceptable only
because the parent kills the process.

### A7. `cleanup_partial_document_index`
```python
async def reraise(*args, **kwargs): raise                      # inside the except handler this re-raises the active error
executor.cleanup_partial_document_index = reraise
```
Reachable only if F1 is resolved by a non-raising progress (otherwise `progress(-1)` fires first). `raise` with no
active exception would be a RuntimeError, so the pin must call it from inside an `except` block, and a second pin
must prove the original exception object (not a wrapper) propagates out of `run_vision_sidecar`. Go compensates
(plan V3).

### A8. SPLADE: only `naver/splade-v3-distilbert`, mode `sentence_transformers` or off
```python
original = executor.get_vision_sparse_model
def sparse(mode, model_name=None):
    mode = (mode or "off").strip().lower()
    if mode == "off": return None
    if mode == "sentence_transformers" and model_name == "naver/splade-v3-distilbert": return original(mode, model_name)
    raise SideEffectDenied("vision_sparse_refused")            # bm25, fastembed, minicoil, any other id (R2-3)
executor.get_vision_sparse_model = sparse
```
`_CACHED_MODELS` in `vision_sparse.py` caches the model per process; fine (one process per range). Peak RSS +1.4 GiB.

### A9. Progress binding
Vision gets `ctx.progress_cb` (already the partial, `task_context.py:532`). F1 decides whether the underlying
function raises on `prog < 0`; the signature `(task_id, from_page, to_page, prog=None, msg=...)` is already
compatible with every vision call shape (`msg=` keyword, `(-1, msg=)` positional).

### A10. Same `chunks` object (R3-10)
Pass the local `chunks`; never `request["chunks"]` or a copy. Pin: a fake `run_vision_sidecar` records
`id(chunks)` and the presence of `q_<size>_vec` keys, and the test compares to the object `insert_chunks` received.
Mutation: pass `request["chunks"]` and the pin fails. Note the vision step itself mutates every chunk
(`source_region_provenance`, `task_executor.py:1241`); that happens after the text insert, as in the fork.

### Existing tests and how new ones should be shaped
- `vision_sidecar/test_canonical_index.py` (6 tests, pass in the lab image): request validation by mutation table,
  `endpoints`, `EmbeddingEvents`, `serialize_index_result`, and one real child process for the audit allowlist.
  None import the fork; **`install_adapters` and `index()` have no Python test** (only Go
  `internal/visioncanonical/roundtrip_manual_test.go` and `docs/develop/audits/go_applier_20261003/index_trial.py`,
  per `docs/develop/go_lab_rebase_prompt.md` L13).
- `vision_sidecar/test_canonical.py`: `LAB_RUNTIME = sys.prefix == /lab-python and /lab-assets exists` (L20);
  fork-touching tests are `@unittest.skipUnless(LAB_RUNTIME, ...)` and run a script in a **fresh process**
  (`subprocess.run([sys.executable, "-B", "-c", script, ...])`, e.g. L506-543), because the loader patches
  process-wide state.
- Unit tier (no fork, no network): R0 mutation table (fields all-or-none, `api_key`, `api_key_payload`, `id`,
  `model_type`, bucket/key shape, duplicate keys, name/size/type mismatch), the cap boundary (admitted at
  `INDEX_MAX_INPUT`, one byte more refused; mirror the number in a Go test), `Storage` allow/deny/put-returns-True
  with a recording fake gateway, the model lookup and sparse wrapper as pure functions with stub executors,
  `Gateway.get_object/put_object` against a loopback `http.server` thread (loopback works with `--network none`).
- Lab tier (`LAB_RUNTIME`, fresh process, `isolate()` then `load_index_modules()`): `install_vision_adapters` with a
  fake gateway; assert `settings.QDRANT == {}` and sparse disabled; `LLMBundle` over a HuggingFace vision config
  builds a remote runtime without loading weights (`.mdl.remote_runtime is not None`); `by_name` returns a dict with
  `api_key`, no `id`; legacy ref and `by_id` denied with their codes; spawn-render under the hook; SPLADE load under
  the hook with `/lab-hf`; `run_vision_sidecar` over a tiny generated PDF with a stub Jina server on loopback
  (`/pooling` returning 128-d arrays) and a fake gateway recording `put/get/qdrant` calls, to pin the whole chain
  (order: puts, create, upserts) and F1.
- Manual tier (`manual` tag, Go): replay of recorded chunks through `indexRange` vs the oracle (plan R3-2/R3-3).
- Command shape per the task: `docker run --rm --network none --volumes-from ragflow-go-app-ingestor-1 --user 0:1000
  --tmpfs /tmp -w /sidecar --entrypoint /lab-python/bin/python ragflow-go-lab-app:local -B -m unittest <module>`.
  Loopback servers inside the test process are fine under `--network none`; tests that need `/dev/shm` for the
  spawn pool depend on Docker's default shm.
- Mutation checks to include: drop the `object_keys` membership test, return None from `put`, accept `id` in the
  config, pass a copy of `chunks`, leave the render child unrestricted (a child-side socket connect must raise),
  skip the `settings.QDRANT == {}` assert.

## 5. Open questions and risks

1. F1 (progress raising on -1) decides the diagnostics of every vision failure and whether A7 exists. Needs a
   decision before coding; recommend the non-raising recorder plus a pin, and a re-check of the text path's error
   mapping in Go.
2. Where to flip `DOC_ENGINE_QDRANT`: plan says all of index mode (forces the Gate D readback rerun); setting it
   right before the vision call gets the same behavior without touching the text path.
3. Profile: without `profile` or a known Jina name plus `api_base`, `HuggingFaceVisionRetrieval` takes the local
   branch (hub download, local torch). The Go resolver must always send a remote-selecting `profile`/known name; the
   sidecar should assert `remote_runtime is not None` after construction and refuse otherwise (lab egress also blocks
   the hub, but a failure there would be a confusing timeout).
4. Spawn renderer: unpinned and unisolated today; first execution inside the hooked parent is untested. The child's
   interpreter start-up reads from `/lab-python`; allowed. `executed` will list the interpreter.
5. SPLADE load was calibrated outside the audit hook; confirm no hub lock-file write under `/lab-hf` (read-only mount
   and `file_write_denied` outside `/tmp`).
6. Request size: a maximal vision request is ~243 MiB; `main()` reads, `request_schema` parses it once for the
   schema, `read_index_request` parses it again, then base64-decodes 128 MiB. Needs a measured peak RSS and likely a
   prefix-sniff for `schema`. Go must send `source` only for ranges with vision (the text-only request stays small).
7. `object_keys` binding: the config carries no model ref; nothing ties `vision_retrieval_id` in the task's parser
   config to the config Go resolved (A2 open point). Also `-` in kb ids (A3 edge).
8. Cancel latency during the encode retry ladder (A6), and objects put before the collection exists (A4): the
   gateway's journal must cover objects independent of any collection.
9. `valid` result shape: `validateIndexResult` is exact-object (`index.go`); the plan needs no result change, but if
   the oracle comparison wants sidecar-side unit counts, both sides must change together.
10. Plan mode still refuses `"vision"` (`canonical_plan.py` ~L283); the refusal list and the Go lease predicate
    (R3-6) change in the same slice. Docs: `docs/develop/go_lab_rebase_prompt.md` L13 names the pinned adapters and
    needs L25 added with the code (plan invariants).
