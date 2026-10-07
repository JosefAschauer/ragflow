# Gate V acceptance 3, O2 Docling range (Conquest pages 97-108) - 2026-10-07

Verdict: NOT COMPLETED. Oracle recording succeeded; the Go replay is refused by the Python sidecar's index-mode
boundary (`envelope_fields`) before any lab text or vision point is written. No comparison was run: there is
nothing in the lab to compare. This is a Go/Python contract defect in the vision index request, not a data mismatch.
Not committed. Vendor tree and production untouched (production read with SELECT only).

Scratch root (all inputs/outputs): `/tmp/claude-1000/-home-jo-rf-ragflow-go/06dd5f99-6e6d-479d-ae7f-eae824cfe474/scratchpad/`
(`in/` oracle inputs, `out/` oracle evidence and export, `replay.sh`, `replay.log`, `oracle.log`, `lab-after-fail/` lab dump,
`attempt1/` the first, superseded attempt).

## Run identity

| Item | Value |
|---|---|
| lab dataset (new, label `gv-o2-docling`) | `556143a3c88448c38f59de71c8000e62` |
| lab document | `100b18056c13493ca020ef055f619817` (name = location = the D6 O2 name, `Anna’s Archive.pdf` with U+2019) |
| tenant | `b6d5c4fe0e4445399d07b8102c27d857` |
| ingestion_task id (picked, not a DB row) | `78975f55e2af41b7b3481c1429714b07` |
| pipeline_log_id / generation | `0b9bed34788343909053c9ea750c42a0` |
| ordinal, range | 0, (96,108] |
| ledger / fork task id | `2653e5344080f49a302ded292254beea` (sha256 of id NUL generation NUL 0 NUL 96 NUL 108, first 32 hex; oracle and Go formula agree) |
| source | `oracle/conquest.pdf`, 41237184 bytes, sha256 `b932e06e976bef3786ca0512767291eab950e4be7d8b5f474581d33cb2f27d1b` (copy used by the oracle has the same sha); lab document size 41237184 |

## Lab setup commands (lab writes only)

```
labpy.sh /audit/d6_lab.py dataset gv-o2-docling        -> dataset 556143a3...
labpy.sh /audit/d6_lab.py upload gv-o2-docling /oracle/conquest.pdf "<D6 O2 name>"   -> uploaded 100b1805...
labsqlw.sh < in/cfg.sql   # UPDATE fork_dataset_profile.parser_config ...; REPLACE INTO fork_document_config ...
```
The document was not parsed (no `ingestion_task` row, no `POST .../parse`). Round trip of both stored configs against the
files given to `make_spec.py`: equal (`rt.sh`: `doc_config roundtrip True`, `kb_config roundtrip True`).
Preflight before every oracle and replay: `ingestion_task` RUNNING count 0 (`preflight.txt`: 2026-10-07T11:36:49Z for the first run).

### Models

Lab rows (tenant `b6d5c4fe...`): provider `95d23e70...` HuggingFace; instance `9968172b...` `jina-runtime`, `extra {"base_url":"http://model-egress:18080","region":""}`, empty key;
`tenant_model` `371717c0...` `jinaai/jina-embeddings-v4`, model_type 130, `extra {"max_tokens":32768}`. `in/models.json` has exactly these rows in
`prod_models_export.py` format (key `REDACTED`; model_type as the lab's int). Oracle seeded with `--instance-name jina-runtime`,
`--kb-embd-id jinaai/jina-embeddings-v4@jina-runtime@HuggingFace`; `vision_retrieval_id` the same ref.

### Configs (passed unchanged to `make_spec.py`; stored in the lab)

Dataset `fork_dataset_profile.parser_config` (`in/kb_config.json`):
```
{"artifact_enrichment_enabled": false, "enable_vision_rag": true, "graphrag": {"use_graphrag": false}, "raptor": {"use_raptor": false},
 "toc_extraction": false, "vision_answer_expansion": false, "vision_autocrop": true, "vision_autocrop_threshold": 0.95, "vision_batch_size": 8,
 "vision_candidate_k": 128, "vision_global_prefetch_k": 512, "vision_iou_threshold": 0.3, "vision_page_dpi": 144, "vision_patch_percentile": 75,
 "vision_pool_max_rows": 32, "vision_pool_strategy": "auto", "vision_quantization": "int8",
 "vision_retrieval_id": "jinaai/jina-embeddings-v4@jina-runtime@HuggingFace", "vision_rrf_k": 60, "vision_rrf_weights": "0.25,0.10,0.65",
 "vision_score_threshold": 0.0, "vision_search_stages": 2, "vision_sparse_mode": "sentence_transformers",
 "vision_sparse_model_id": "naver/splade-v3-distilbert", "vision_sparse_topk": 24, "vision_token_pool": "none", "vision_topk": 20,
 "vision_use_toolkit": true, "visual_graph_enabled": false}
```
Document `fork_document_config` (`in/doc_config.json`) = `d6_config.merged(...)` over `fork-naive-defaults.json` with the same vision and
off keys plus `layout_recognize: "Docling"`, `pages: [[97, 109]]`. Keys differing from the naive defaults: `artifact_enrichment_enabled` false,
`enable_vision_rag` true (the defaults' false would be a per-document opt-out in `_effective_vision_parser_config`), `graphrag.use_graphrag` false,
`raptor.use_raptor` false, `layout_recognize` Docling, `pages`, `toc_extraction` false, `visual_graph_enabled` false, and the vision_* keys
(`cfgdiff.txt`).

Page convention: the first attempt used `pages [[97,108]]` as instructed; the lab plan answered range (96,107] (`replay.log` in `attempt1/`:
`lab range 0 is (96,107], the recording's (96,108]`, no writes). The fork's window is `pages [[a,b]]` -> (a-1, b-1], as D-gate O2's
`[[97,133]]` -> ranges to 132 shows. Fixed to `[[97,109]]` (lab config rewritten, oracle re-run). The recorded task is (96,108], pages 97-108.

### Differences from production O2 (document `a01897d8...`, KB `44a6b434...`, read-only)

| Key / item | Production | This run | Reason |
|---|---|---|---|
| `layout_recognize` | DeepDOC | Docling | the range under test |
| `pages` | none (whole document) | `[[97,109]]` | one range |
| `vision_batch_size` | 1 | 8 | instruction (also the fork's default) |
| `vision_retrieval_id` | `...@default@HuggingFace` | `...@jina-runtime@HuggingFace` | lab model instance name |
| `visual_graph_enabled` | true | false | refused stage |
| `raptor.use_raptor` | true | false | stage off (not a parse-time gate; kept quiet) |
| `graphrag.use_graphrag` | true | false | stage off; in the doc config the remaining graphrag/raptor sub-keys are the naive defaults (e.g. graphrag `method` light vs production `general`) |
| `artifact_enrichment_enabled` | absent | false | stage off, explicit |
| `toc_extraction` | false | false | same |
| `vision_search_stages` | 2 | 2 (explicit) | same value; no `vision_global` vector, as production (R3-5 stages-3 range is separate) |
| other vision_* (dpi 144, quantization int8, token_pool none, sparse SPLADE v3 distilbert, topk 20, candidate_k 128, sparse_topk 24, rrf 60 / 0.25,0.10,0.65, autocrop etc.) | as listed | same | equal to production |
| non-vision keys (`llm_id` VLLM model, `ocr`, `mineru_*`, `metadata`, `symbol_domain`, ...) | present | absent (naive defaults) | KB config carries only vision and off keys; `llm_id` would trip `llm_extras` |
| embedding/vision model row | instance `default`, max_tokens 4096 | instance `jina-runtime`, max_tokens 32768 | lab row (decision) |

## Oracle recording

Command: `bash vision_sidecar/harness/oracle.sh $W/in $W/out` (from the repo root; `$W` = scratch root). First run 2m01s, second (final) 2m02s.
Final run (`out/`): exit 0, task progress complete, `failure null`, task id `2653e5344080f49a302ded292254beea`, `run_seconds 68.0`,
`total_seconds 115.8`. Stack: oracle network internal=true, no published ports, Qdrant 1.19.0; teardown observed (no oracle containers or network left).

Peak RSS: 4295 MiB (4.19 GiB) self and children (first run 4302 MiB); container limit 12 GiB; V6 threshold (12 GiB) not approached.

Counts (`export/manifest.json`):

| Kind | Count |
|---|---|
| canonical chunks (range) | 22 |
| text points (`ragflow_b6d5c4fe...`) | 22 |
| vision points (`ragflow_b6d5c4fe..._556143a3..._vision`) | 36 = 12 `vision_page` + 16 `image` + 8 `caption` (24 carry `vision_region_chunk_id_kwd`; 16 carry artifact fields) |
| objects | canonical 22, vision 20, source 1 |

Vision encoding in the log: "36 units in 5 batches (size=8)", SPLADE on CPU per batch, no failure.

## Replay

Command: `replay.sh` = `docker create` of `ragflow-go-lab-app:local` with `--volumes-from ragflow-go-app-ingestor-1`, user 0:1000, cap-drop ALL, read-only
root plus the ingestor's tmpfs, 12g, workdir `/ragflow-go`, the prebuilt `/mnt/backup/ragflow-go-lab/build/bin/forkrun-record.test` (15 occurrences of
`TestManualReplayTheOracleRange` in it; built at 8c803ef79 with `cgo,static,manual`), the oracle export mounted at `/oracle-export`, networks
`ragflow-go-lab_qdrant-go-private` and (connected before start) `ragflow-go-lab_model-egress`; `FORKRUN_LAB_CONF=/ragflow-go/lab-conf/service_conf.yaml`;
`-test.run '^TestManualReplayTheOracleRange$' -test.v`.

Attempt 1 (pages [[97,108]]): `replay run: fork profile: plan: lab range 0 is (96,107], the recording's (96,108]` - refused before any write.

Attempt 2 (pages [[97,109]], oracle re-run; final) output verbatim:
```
=== RUN   TestManualReplayTheOracleRange
    vision_replay_manual_test.go:188: index 2653e5344080f49a302ded292254beea: 22 chunks, 22 vision objects allowed, 1s, err=canonical transport: processor failed: envelope_fields
    vision_replay_manual_test.go:368: replay run: fork profile: range 96-108: index: canonical transport: processor failed: envelope_fields
--- FAIL: TestManualReplayTheOracleRange (30.12s)
FAIL
exit=1 oom=false
```
All pre-write checks of the test passed (lab document/dataset/tenant chain, size, source sha256, doc/KB parser configs equal to the oracle's, plan range and
vision step, ledger id equals the oracle's task id, task-field comparison); the failure is inside the sidecar's index request validation.

### Diagnosis (code evidence)

- Go: `internal/visioncanonical/index.go:60` `Source *string json:"source"`; `internal/ingestion/forkrun/runner.go:360`
  `request.Source = &src.BytesB64` - `source` is sent as a bare base64 string.
- Python: `vision_sidecar/canonical_index.py` `_read_vision_inputs` -> `canonical.read_source(request["source"])` (`canonical.py:146-148`)
  calls `fields(source, ("name","sha256","bytes_b64"))`, which raises `BoundaryError("envelope_fields")` for anything but that three-key object; the
  Python tests build it as `dict(name=..., sha256=..., bytes_b64=...)` (`test_canonical_index_vision.py:46`) and later read `request["source"]["name"]`.
- The Go unit tests (`forkrun/vision_test.go:65`, `visioncanonical/index_test.go`) pin the string form and the Python tests pin the object form; no test crosses
  the two, so the mismatch is first visible in this first live vision index call. Fix is a contract decision for the main session (Go sends `{name, sha256, bytes_b64}`
  and the cap check counts `bytes_b64`, or Python accepts the string and takes name/sha from the task); not patched here per instructions.

Other fields were not reached after `source`, so further mismatches in the vision index envelope (`vision_model_config`, `object_keys`) remain unverified.

### Lab state after the failed replay (lab dump, `lab_export.py` against the lab, `lab-after-fail/`)

`{"text_points": 0, "vision_collections": {}, "objects": {"canonical": 22, "source": 1}, "canonical_chunks": [0]}` - the runner stored the 22 canonical objects
and the source before the index call; no text point, no vision collection. A re-run of the replay will purge and re-store (`Runner.Run` purges a prior run of the
document). `lab_export.py` ran for the first time against the lab (read-only; needs `--user 0:1000 --cap-add DAC_READ_SEARCH` to read the 0700 secrets, see `labexport.sh`).

## Compare report

Not run (no lab export of a completed replay). `oracle_compare.py` and the lab dump remain untested against a completed lab range.

## Harness changes

None (`vision_sidecar/harness/` and everything else in the repo unchanged by this run; new files are only this note and scratchpad files).

## To resume

Fix the `source` contract, rebuild the test binary and `ragflow_server`/sidecar as needed, re-run `replay.sh` (oracle export in `out/export` stays valid: its
configs and ids still equal the lab's), then `labexport.sh lab-final` and
`oracle_compare.py out/export lab-final/export --ignore-payload create_time,create_timestamp_flt` (add `--ignore-collections` only for a metadata collection, with reason;
the oracle recording holds none for this range).

## Resumed (main session, 2026-10-07): contract fix, replay, comparison — EQUAL

The refusal above was a Go/Python contract defect: Go sent `source` as a bare base64 string,
the sidecar reads `{name, sha256, bytes_b64}`. Fixed in b261b0749 (Go sends
`visioncanonical.Source`; one golden request in `vision_sidecar/testdata/` is pinned on both
sides). Lab server and `forkrun-record.test` rebuilt at b261b0749 (LLD 20.1.8; --help for
api/ingestor/admin), api/ingestor/admin recreated; no lab task RUNNING. The oracle export of the
run above was reused unchanged (its configs and ids equal the lab's).

Replay (`replay.sh`):
```
=== RUN   TestManualReplayTheOracleRange
    vision_replay_manual_test.go:188: index 2653e5344080f49a302ded292254beea: 22 chunks, 22 vision objects allowed, 1m23s, err=<nil>
    vision_replay_manual_test.go:370: replayed 1 range(s): 22 chunks, 4063 tokens, 1m53s
--- PASS: TestManualReplayTheOracleRange (113.00s)
PASS
exit=0 oom=false
```
Lab export (`labexport.sh lab-final`), then `oracle_compare.py out/export lab-final/export --ignore-payload create_time,create_timestamp_flt` (host python3, numpy 2.2.4):
```
{"ok": true, "text_points": 22, "vision_points": {"ragflow_b6d5c4fe0e4445399d07b8102c27d857_556143a3c88448c38f59de71c8000e62_vision": 36}, "objects": 43, "vectors_checked": 174}
```
Verdict: **EQUAL.** 22 text points, 36 vision points (12 page, 16 image, 8 caption) in
`ragflow_<tenant>_556143a3…_vision`, 43 objects (bytes), 174 vectors (dense, late, sparse) exactly
equal; the only exclusions are the two text-point timestamps the calibration found volatile. The
gateway refused nothing, so the Go unit-id admission, the region-page rule and the settings record
held for every point the fork wrote.
