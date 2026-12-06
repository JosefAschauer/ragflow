# Query mode wire contract (`fork-query.v1`)

The fork's retrieval core (`Dealer.retrieval`, `retrieval_by_children`) in a long-lived worker
(Gate Q1, `docs/develop/audits/go_query_seam_20261008/gate_q1_plan_v2*.md`). Go owns the route shell of
`POST /api/v1/retrieval` (request decoding, validation, authorization, model resolution, the key mapping and the
envelope) and the read gateway; the worker computes and writes nothing. The probe worker (`PROBE.md`,
`fork-probe.v1`) is this worker for the fork's coverage and evaluation jobs: `retrieve` frames with `legs` and four
pure frames; query mode refuses both.

## Process

- Start: `/lab-python/bin/python -B /sidecar/canonical_query.py`, cwd `/sidecar`, clean environment, the same
  read-only mounts as the other modes. One request at a time per worker.
- Isolation: `canonical_bootstrap.isolate("query")`: the audit hook, cleared environment (thread caps
  `OMP/OPENBLAS/MKL_NUM_THREADS=2`, `TOKENIZERS_PARALLELISM=false`), `RLIMIT_CORE` 0, `RLIMIT_FSIZE` as the other
  modes, `oom_score_adj` 1000. No process-lifetime alarm and no `RLIMIT_CPU`.
- Network: only the `allow` endpoints of the start frame (name resolution and connections); every other socket
  is denied. No Redis (inert configuration), no SQL (peewee connect/execute denied).
- Budgets are the parent's: the start frame is read under the 60 s input deadline; the **start-up budget**
  (start frame to `ready`; imports measured at about 22 s, about 1.5 GiB RSS, in the lab image) and every
  **request deadline** are enforced by the parent, which kills the process group and replaces the worker on
  overrun, crash, a `fatal` frame or a protocol error. The worker never times itself.
- stdout carries frames only; fork and native logs go to `/dev/null`. stderr carries one line at `ready`
  (`canonical-query: ready import_seconds=… rss_mib=… max_rss_mib=…`) and, on exit 1, `canonical-query: <code>`.
  EOF on stdin ends the worker with exit 0.

## Frames

Each frame is a 4-byte big-endian unsigned length followed by that many bytes of UTF-8 JSON (one object;
duplicate keys, `NaN`/`Infinity` and depth over 64 are refused). Request frames are at most 16 MiB, result
frames at most 64 MiB.

### start (parent → worker, once)

```json
{"type": "start", "gateway_url": "http://127.0.0.1:9384", "allow": [["127.0.0.1", 9384], ["jina-egress", 8080]],
 "settings": {"qdrant": {"sparse_model": "token", "sparse_vocab_size": 4294967296, "text_index_tokenizer": "multilingual"}}}
```

- `gateway_url`: `http`, host and port only (no path). The gateway's `host:port` must be in `allow`.
- `allow`: 1–16 distinct `[host, port]`: the gateway and the model endpoints the requests will name.
- `settings.qdrant`: exactly production's text sparse triple (`service_conf.yaml` qdrant keys); anything else is
  refused (`qdrant_settings`). Go sends it from `fork_sidecar.qdrant_text_sparse`, the source of index mode's
  `settings` too; both are checked by one validator (`canonical_bootstrap.read_settings`, Gate SV-c).

### ready (worker → parent, once)

`{"type": "ready", "protocol": "fork-query.v1", "import_seconds": 22.2, "rss_bytes": …, "max_rss_bytes": …,
"provenance": {"fork_commit": …, "manifest_sha256": …}, "executed": [{"program": "/sbin/ldconfig", "count": 2}, …]}`

### retrieve (parent → worker)

```json
{"type": "retrieve", "request_id": "r-1", "token": "<gateway token, 16-512 chars [A-Za-z0-9._~+/=-]>",
 "tenant_ids": ["<distinct: the tenants of the kbs, first appearance over the kbs in id order>"],
 "kbs": [{"id": "…", "tenant_id": "…", "status": "1", "embd_id": "…", "tenant_embd_id": "…|int|null",
          "permission": "me|team", "parser_config": {…}, "name": "…", "language": "…", "pagerank": 0,
          "vision_generation": 0}],
 "documents": ["doc id", …] | null,
 "models": {"embedding": <model cfg>, "vision": <vision cfg> | {"lookup_error": "<text>"} | null,
            "sparse": {"mode": "sentence_transformers", "model_id": "naver/splade-v3-distilbert"} | null,
            "rerank": <model cfg> | null},
 "params": {"question": "…", "page": 1, "size": 30, "similarity_threshold": 0.2, "vector_similarity_weight": 0.3,
            "doc_ids": <equal to documents>, "knn_top_k": 1024, "knn_num_candidates": 2048, "highlight": false,
            "rerank_candidates_count": null, "include_knowledge_compilation": true}}
```

- `kbs`: the request's `dataset_ids` in request order; exactly these columns (`KnowledgebaseService.get_by_ids`/
  `get_by_id` answer from them; any other column or dataset is denied). `vision_generation` is the row's
  `knowledgebase.vision_generation` (P-RC267 U4), a non-bool int in `0..2147483647`: absent (checked before the
  column set) or any other value is `vision_generation`. The core names each dataset's vision collection with it:
  `KnowledgebaseService.get_vision_generations` answers `{id: vision_generation}` from the rows (empty ids dropped,
  an id without a row omitted, no ids `{}`, as `knowledgebase_service.py:495-500`), and `annotate_group_displays`
  reads `kb.vision_generation`. Request order governs only what the route
  builds from `dataset_ids`: `kb_ids`, the route's `kb` (`kb_ids[0]`, `get_by_id`) and so the embedding model's
  tenant. `get_by_ids` answers like production MySQL (`WHERE id IN (...)` without `ORDER BY`, a range scan on
  `PRIMARY`): one row per id, sorted by `id`. Everything the fork builds from those rows follows that order; in
  particular the first vision-enabled row's `parser_config` decides the vision settings (`vision_topk`,
  `vision_sparse_topk`, `vision_candidate_k`, stages, ...; search.py:442), and the vision check below uses the
  same order. Python's string order equals MySQL's collation order for the fork's lowercase hex ids.
  Status must be `"1"`; a truthy `parser_config.tag_kb_ids` is refused (`tag_kb_ids`): the worker passes
  `rank_feature=None`, which is what `label_question` returns without tag KBs.
- `tenant_ids` distinct, in the fork's order (F-Q-10): first appearance over the kbs in id order (`dict.fromkeys`
  over `get_by_ids`' rows); the worker checks it exactly (`tenant_order`). Equal scores across tenant collections keep
  this order; `retrieval_by_children` looks parents up in every tenant's collection.
- `documents` / `params.doc_ids`: the route's `doc_ids` after its checks: `null` (unrestricted) or a non-empty
  list; both fields must be equal.
- `params` are the route's values after its validation and defaults (`question` already stripped and non-empty;
  `size` 1–100). There is no `top`: the route never passes it, so `Dealer.retrieval` keeps its default 1024.
  `must_not` is derived: `{"exists": "compile_kwd"}` when `include_knowledge_compilation` is false.
- `models`, credential-free. The worker reads the keys once at start, before `ready` (a secret that exists but
  cannot be read is a `fatal` start-up failure, never an error inside a request); no mount = empty key:
  - `/run/secrets/model-api-key` (the index-mode helper): the embedding and vision models only.
  - `/run/secrets/rerank-model-api-key` (readable in query mode only): the rerank model only. The embedding key is
    never sent to the rerank endpoint.
  - `embedding`, `rerank`: index mode's `model_config` shape: `llm_factory`, `llm_name`, `model_type`
    (`embedding` / `rerank`), `api_base` (`http`), `max_tokens`, optional `profile`, `runtime_model_name`,
    `is_tools`. Never `api_key`, `api_key_payload` or `id` (no usage accounting is reached, plan v2.2).
  - `rerank` also carries `needs_key` (boolean, required): Go's declaration that the reranker takes a key. With
    `needs_key: true` and no rerank key mounted the request is refused (`rerank_model_key`): the fork would swallow
    the reranker's 401 into the unreranked order with code 0 (search.py:2100-2115).
  - `vision`: index mode's `vision_model_config` shape (`ref` = the datasets' `vision_retrieval_id`, a
    `model@instance@provider` ref; `model_type` `vision_retrieval`), or `{"lookup_error": text}` when Go could not
    resolve it: the fork's lookup then raises `LookupError(text)` and the fork answers text-only (search.py:446).
  - `vision`/`sparse` must agree with the fork's own vision decision over `kbs` (`is_vision_enabled`, one
    `vision_retrieval_id`, one sparse mode and model): both `null` when no dataset is vision-enabled or the
    settings disagree (F-Q-4); otherwise `vision` set and `sparse` = the first vision dataset's sparse mode/model
    (`null` for mode `off`; only the provisioned SPLADE model is admitted).
  - Every model `api_base` endpoint must be in the start frame's `allow`.

### result (worker → parent, one per retrieve)

| outcome | frame |
|---|---|
| success | `{"type": "result", "request_id": …, "ok": true, "ranks": {…}}` — the fork's ranks after `retrieval_by_children`, `vector` popped, before the route's key mapping (`total`, `chunks`, `doc_aggs`, `total_relation`, `total_scope`, `aggregation_scope`) |
| exception inside the computation | `{"ok": false, "error": {"type": "module.Qualname", "repr": repr(e), "str": str(e), "code": getattr(e, "code", None)}}` — `code` keeps its JSON type (`401` matches the route's `== 401`, `"401"` does not; other objects travel as their repr). Go applies the route's mapping in order (`not_found` in `str` → 102; `code == 401` or `401`/`unauthorized` in `repr` → HTTP 401; `index_not_found_exception` in `repr` → 100 fixed text; else 100 `repr`). |
| gateway refusal | `{"ok": false, "refused": true}` — a `GatewayRefused` escaped (see below) |
| lab boundary | `{"ok": false, "boundary": "<code>"}` — the request frame failed validation (`request_invalid` for a value the validation does not name, such as an `api_base` port out of range), or an adapter denied a crossing (`kb_scope`, `object_scope`, `vision_model_ref`, `usage_accounting`, …), or the answer cannot be encoded as a result frame (`encode_frame`: `output_nonfinite` for a `NaN`/`Infinity`, `output_encoding` for a lone surrogate such as `"\ud800"`, which has no UTF-8 form, `output_type`, `output_limit`). Never a fork answer: Go fails the request by name. |

An exception while the worker decides the fork's vision branch before any work (`check_vision_models`, the fork's
search.py:430-439 inside the route's `try`; for example an unhashable `vision_retrieval_id`) is an `error` frame, as
the fork answers code 100 with the repr. No request content ends the worker.

All result frames carry `type`, `request_id` and `rerank_fallback`. A frame that is not a `retrieve` or an
`embedding_check` with a valid `request_id`, a malformed frame (a `NaN`/`Infinity` anywhere included), or a start-up
failure is answered with `{"type": "fatal", "code": "<code>"}` and exit 1.

`rerank_fallback` (RC-21): the fork's post-fusion rerank fallback WARNINGs of this request
(`Dealer._rerank_candidates_post_fusion`: the rerank failed and the answer keeps the fused order), as
`[{"kind": "multimodal" | "cross_encoder", "error": str}]`, `[]` when nothing fell back. The recorder is a
root-logger handler installed when the worker starts; it is reset before each request and taken into its
result frame, whatever the outcome. Records that do not encode (a lone surrogate in a record's `error`) are
dropped and the frame goes out with `[]` (the answer is never lost to them); a frame replaced by an
`encode_frame` boundary carries `[]`. Go decodes the records as strictly as the frame, logs a non-empty list at
WARNING on every outcome, and marks a success answer with a top-level `"rerank_fallback": true` next to `code`
and `data` (never stored, never inside `data`). `testdata/q1_rerank_fallback_result.json` is the worker's frame
for a fallback; both sides pin it.

### embedding_check (parent → worker)

The fork's embedding check (`check_embedding`, `dataset_api_service.py:2122-2344`) on fork-profile datasets
(F-SET-4 v2, `docs/develop/audits/vision_critical_path_20261018/r35_3b/fset4_design_v2.md`). Go runs every step up
to and including the sampler (access, the dataset row, `embd_id`, availability, the owner's model resolution,
`int(check_num)`, one scroll of the dataset's available ids and a by-id read per sampled offset) and sends the
fork's sample dicts; the worker runs `fork_embedding_check.check`, a digest-pinned copy of the per-sample loop and
the verdict (`test_fork_embedding_check.py`), with `emb_mdl = LLMBundle(kb.tenant_id, model)`.

```json
{"type": "embedding_check", "request_id": "c-1", "kb": {"id": "…", "tenant_id": "…"},
 "embd_id": "<the candidate as the request names it: the summary's model>",
 "model": <embedding model cfg, the retrieve frame's shape>,
 "samples": [{"chunk_id": "…", "kb_id": "<kb.id>", "doc_id": "…"|null, "doc_name": "…"|null,
              "vector_field": "q_2048_vec"|null, "vector_dim": 2048, "vector": [0.1, …],
              "page_num_int": …|null, "position_int": …|null, "top_int": …|null,
              "content_with_weight": "…", "question_kwd": ["…"]}]}
```

- Validation (`read_check`): exactly these keys; `kb` ids are identifiers; `embd_id` a non-empty string; `model`
  credential-free with an endpoint in the start frame's `allow`; at most 1000 samples (the fork's sampler never draws
  more), each with exactly the keys above, `kb_id` equal to `kb.id`, `vector` finite numbers of length
  `vector_dim`, `content_with_weight` a string, `question_kwd` a list of strings; the other fields as the fork's
  `.get()` leaves them (null admitted). A refusal is a `boundary` answer (`embedding_check_samples`, …); the worker
  stays.
- No request binding is installed and no store is read: `settings.docStoreConn` stays closed, every bound lookup
  answers `query_unbound`. The model is built as `retrieve` builds the embedding model (the worker's
  `model-api-key`).
- Answer: `{"type": "result", "request_id": …, "ok": true, "check": {"status": true | "not_effective" | false,
  "result": <the fork's second element>}, "rerank_fallback": []}`. `result` is the data dict for `true`, the
  `{code, message, data}` dict for `"not_effective"`, the message string for `false` (the encoder's own failures are
  the fork's `"Embedding failure. …"` verdict). An exception escaping the verdict is the `error` frame, a denied
  crossing a `boundary` frame, as for `retrieve`. Go reads the answer with its own strict decoder
  (`route.CheckResult` accepts a retrieve answer or a check answer, `rerank_fallback` required and empty in the
  latter).
- A frame over the request bound (16 MiB) is refused by Go before the pool (`lab refusal fork_embedding_check_frame`).

## Read gateway (served by Go, every request carries `X-Lab-Token: <token>`)

- `<gateway_url>/qdrant/...`: the Qdrant REST API as `qdrant-client` 1.18 calls it (the inventory's shapes
  S1–S25 and the scroll continuation of `q1a/continuation.md`, plus the answer path's document-metadata reads
  S26–S28 on `ragflow_doc_meta_<tenant>` — one document by id, every document of datasets, named documents of
  one dataset — which every delegation admits scoped to its datasets only, `w2c_audit.md` §4 — and the answer
  path's section reads S29–S30 on the text collection — a page window of one document, one page of one
  document — scoped like the retrieval reads, `s3c_design.md` §2; the query worker sends none of them).
  `PUT …/index` is answered by Go.
- `POST <gateway_url>/documents/exists` `{"ids": [...]}` → `200 {"exists": [ids that exist]}` (plain existence;
  `DocumentService.get_by_ids(...).dicts()`); the Dealer caches these booleans for 120 s across requests, as the
  fork does.
- `GET <gateway_url>/objects/get?bucket=<kb id>&key=<object key>` → `200` raw bytes (multimodal rerank and
  answer images; the worker asks only for buckets of the request's datasets). A key the dataset's fork object
  inventory does not list answers `404` without a marker, an ordinary error (the fork skips that image).
- Refusal marker: HTTP 403 with header `X-Lab-Refusal: <code>`. The worker's httpx transport turns it into
  `GatewayRefused(BaseException)`, which the fork's `except Exception` swallow sites cannot catch; it is not
  retried. Any other status is an ordinary error and keeps the fork's retry and swallow behaviour (for example a
  500 on the visual-graph relation scroll leaves only the genuine vision hits). A 500 on a text collection's
  `exists` is not swallowed: the fork's `search` probes strictly (RC-464, invariant 315), so the answer is the
  fork's exception. Go also keeps its own
  per-token refusal ledger.

## Settings contract (no `init_settings()`)

`DOC_ENGINE_QDRANT = True`; `QDRANT` = the start frame's triple; `retriever` = one process-wide vendored `Dealer`
on the vendored `QdrantConnection` whose client uses the token transport; `STORAGE_IMPL` = the object reader;
`kg_retriever = None`; `docStoreConn` denies. Pinned by `test_canonical_query.py` (`SettingsMutationTests`,
`ErrorFrameTests.test_configure_sets_the_settings_contract`).

## Tests

`test_canonical_query.py`: frames and validation anywhere; in the lab runtime a worker against an in-process fake
gateway (`harness/q1_fake_gateway.py`) with the golden generator's model stubs, diffed against
`testdata/q1_retrieval_goldens.json` and the inventory's request shapes; `embedding_check` frames against the copy.
`test_fork_embedding_check.py`: the copy's digest and statements against the vendored function (anywhere) and its
answers against the fork's own function (`testdata/embedding_check_golden.json`, lab runtime).
