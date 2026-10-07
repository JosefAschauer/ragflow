# Gate V slice 3 (Python sidecar, index mode) - implementation notes

2026-10-07. Design input: `slice3_survey.md`; plan `gate_v_plan_v3.md` (v3.1). Not committed.

## What changed

- `vision_sidecar/canonical_index.py`: strict request gains `source`, `object_keys`, `vision_model_config`
  (all three present or all null, else `vision_fields`); `read_index_request` returns `(request, binary)`;
  `INDEX_MAX_INPUT = 254,454,444`; `Storage` (get for `object_keys` only, put to the gateway, delete);
  `Gateway.get_object` (GET `/objects/get?bucket=&key=`) and `put_object` (POST `/objects/put?bucket=&key=`,
  `image/jpeg`); `ProgressRecorder`; `vision_decision`; `vision_model_lookup`; `sparse_lookup`;
  `keep_partial_index`; `install_vision_adapters`; `vision_engine`; `endpoints` adds the vision pair; `index()`
  runs the fork's vision step after the text insert.
- `vision_sidecar/canonical.py`: `main()` reads up to `max(MAX_INPUT, INDEX_MAX_INPUT) + 1` (the old read of
  `MAX_INPUT + 1` truncated index requests); each mode enforces its own cap; `run_index_mode` unpacks the tuple
  and calls `index(request, binary)`.
- `vision_sidecar/test_canonical_index.py`: request fixture carries the three null fields; tuple return.
- `vision_sidecar/test_canonical_index_vision.py` (new): 43 tests (unit tier with stubs, plus LAB_RUNTIME tier).

## Decisions taken where the brief left room

- Wire: matches the slice-2 gateway already in the tree (`visiongateway.go`: GET/POST, query `bucket` and `key`,
  JPEG magic checked, `objectQuery` demands exactly those two parameters).
- F1: `ProgressRecorder` records a negative progress without raising. Text phase: if a negative progress was
  recorded and the text phase then raises an `Exception` or returns, the range fails with `parser_failure`, the
  code it had before (pinned: return-False-after-progress, raise-after-progress, truthy-return-after-progress).
  Vision phase: the fork's exception propagates unchanged (`runtime_failure:<Class>:<module>`); the handler
  mirror `progress_cb(-1, msg="Vision indexing failed: ...")` then re-raises; an exception-free vision step that
  recorded a negative progress fails as `parser_failure`.
- Cleanup adapter: `async def` that returns None (the fork's own `raise` follows it), not a re-raise.
- Ref/sparse/legacy refusals run in `index()` right after the fork modules load, before the gateway, the embedder
  or any write, using the fork's own `_effective_vision_parser_config`, `_supports_vision_sidecar_indexing`,
  `is_vision_enabled`, `vision_sparse_mode`, `vision_sparse_model_id`.
- Sparse: the fork spells off as `off` (default); `none` is refused by name (the fork would raise
  "Unsupported vision sparse mode"). Only `sentence_transformers` + `naver/splade-v3-distilbert` otherwise.
- `vision_model_config.profile` and `runtime_model_name` are required keys (value `None` or str); `max_tokens` int.
- `object_keys` pairs: both parts `identifier`, bucket must equal `scope.kb_id`, no duplicates, <= `MAX_OBJECTS`.
- Text-only ranges send `source`, `object_keys`, `vision_model_config` as null (Go must send the keys).

## Findings

1. The spawned PDF renderer child is NOT visible in `executed()`: multiprocessing's spawn uses
   `_posixsubprocess.fork_exec` directly, which raises no `subprocess.Popen` audit event (observed: only
   `/sbin/ldconfig`, `fc-list`, `uname` from import-time probes were recorded). The child runs fine under
   `isolate("index")` (2 of 3 pages rendered, PNG bytes) and inherits `RLIMIT_CPU`, `RLIMIT_FSIZE`,
   `RLIMIT_CORE` (pinned), but it has no audit hook and no network restriction beyond the container's. The test
   proves creation by counting `fork_exec` calls. Acceptance 6 as worded ("recorded in executed") cannot hold.
2. SPLADE (`naver/splade-v3-distilbert`) loads and encodes under `isolate("index")` with `HF_HOME=/lab-hf`
   read-only, no audit denial (pinned in LAB_RUNTIME).
3. Changed text-path code mapping avoided: all earlier `parser_failure` outcomes are preserved (see above).
4. Not covered here: a successful end-to-end `run_vision_sidecar` against a stub Jina server and recording
   gateway (collection create, puts, upserts). The lab test drives the real fork through render failure only.
5. Memory of a maximal request (blob + schema sniff parse + second parse + decode) is not measured;
   `request_schema` still `json.loads` the whole blob.
6. Go still has to change in step: `IndexRequest`/`IndexModelConfig` fields, the index cap
   (254,454,444 = `(maxSource+2)/3*4 + 64 MiB + 8 MiB`), `src` into `indexRange`, and the plan-mode `vision` refusal.

## Mutation table (every row: break, observe failure, restore; harness `mut.py` in the session scratchpad)

All 49 mutants were caught; full suites green after restore.

| id | mutation | caught by |
|---|---|---|
| M01 | Storage.get skips the object_keys test | StorageTests get (2) |
| M02 | Storage.put returns None | put returns a value |
| M03 | vision config accepts `id` | rejection table |
| M04 | vision gets a copy of chunks | same-object flow pin |
| M05 | vision gets request["chunks"] | same-object flow pin |
| M06 | api_key not named | rejection table, named-first |
| M07 | api_key_payload not named | rejection table |
| M08 | engine flag not restored | engine flag (2) |
| M09 | engine flag never set | engine flag (2) |
| M10 | QDRANT sparse guard removed | vision_engine pin |
| M11 | negative progress raises | recorder + flow (4) |
| M12 | cleanup adapter not installed | install pin |
| M13 | usage deny not installed | install pin |
| M14 | sparse wrapper admits bm25 | sparse (2) |
| M15 | decision skips sparse refusal | decision refusals |
| M16 | lookup skips ref check | lookup refusals |
| M17 | lookup skips tenant check | lookup refusals |
| M18 | lookup skips type check | lookup refusals |
| M19 | by_id serves | install + lookup refusals |
| M20 | lookup returns an id | lookup result |
| M21 | cap off by one | cap pin (254,454,444) |
| M22 | cap check dropped | boundary + main (2) |
| M23 | main truncates at MAX_INPUT | main read pin |
| M24 | endpoints omit the vision pair | endpoints |
| M25 | put scope check dropped | put refusals |
| M26 | put key check dropped | put refusals |
| M27 | put bytes check dropped | put refusals |
| M28 | put allowed in a text-only range | put outside vision |
| M29 | text-path failure conversion dropped | text path code |
| M30 | post-vision recorder check dropped | negative progress w/o exception |
| M31 | post-insert recorder check dropped | text path code |
| M32 | vision handler progress/re-raise dropped | handler message pin |
| M33 | vision without inserted check | failed insert flow |
| M34 | vision_inputs check dropped | decision-vs-request flow |
| M35 | ref equality dropped | decision refusals |
| M36 | get_object skips status check | gateway route |
| M37 | put_object uses PUT | gateway route |
| M38 | all-or-none vision fields dropped | rejection table |
| M39 | object bucket unchecked | rejection table |
| M40 | vision called in a text-only range | flow (2) |
| M41 | legacy ref (<2 `@`) admitted | rejection table |
| M42 | model_type unchecked | rejection table |
| M43 | task/source name+size unchecked | rejection table |
| L01 | lookup drops `profile` | lab: remote runtime for an unknown model name |
| L02 | no cleanup adapter | lab: real fork error replaced by DB guard |
| L03 | recorder raises | lab: real error masked |
| L04 | usage deny missing | lab |
| L05 | sparse wrapper admits any | lab |
| L06 | engine flag never restored | lab |

Not mutation-checked (they assert fork facts, no sidecar logic): the render child under `isolate()`, the SPLADE
load under the hook.
