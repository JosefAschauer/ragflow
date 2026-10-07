# Gate V slice 5 (acceptance-3 oracle harness) - notes

2026-10-07. Plan `gate_v_plan_v3.md` v3.1 (R3-2, R3-3, R3-9, R3-11), review round 3 (`review_gate_v_plan_v1.md`),
`runtime-calibration.md`, `slice3_notes.md`, `slice4a_notes.md`. Not committed. The O2 runs were not started; the
Go replay was not run (compiled and vetted only). Production was read with SELECT only (model rows); the lab stack
was read (ingestion_task, tenant/model/dataset rows) and not written.

## Files

| File | Purpose |
|---|---|
| `docker/compose.gate-v-oracle.yml` | throwaway mysql 8.4 (lab digest), redis 7.4, qdrant 1.19.0 (qdrant-go digest), pgsty/minio (lab digest); own project and internal network; anonymous volumes; no published ports; runner on the oracle network plus the lab's `ragflow-go-lab_model-egress` only |
| `vision_sidecar/harness/oracle.sh` | driver: preflight (no lab ingestion_task RUNNING), throwaway secrets, up, evidence, run, optional self-test, `down -v`, secrets removed |
| `vision_sidecar/harness/oracle_run.py` | the recording (steps below) |
| `vision_sidecar/harness/oracle_common.py` | env, throwaway service conf, store probes, the fork's `init_settings` |
| `vision_sidecar/harness/oracle_export.py` | dump text and vision points, vectors, objects and the replay recording |
| `vision_sidecar/harness/lab_export.py` | the same dump for the lab's stores (read-only), same format |
| `vision_sidecar/harness/oracle_compare.py` | comparison of two exports (the spec below, implemented) |
| `vision_sidecar/harness/prod_models_export.py` | host helper: production provider/instance/model rows, SELECT only, key redacted |
| `vision_sidecar/harness/make_spec.py`, `make_smoke_pdf.py` | seed spec builder; the 3-page smoke PDF |
| `internal/ingestion/forkrun/vision_replay_manual_test.go` | `manual` Go replay (package `forkrun_test`) |
| `docs/.../slice5_evidence/smoke/` | smoke evidence (seeded rows, run log, stack evidence, manifest, compare reports) |

Vendor tree untouched. Harness imports the fork through `lab_imports.activate` (manifest-verified) and none of the
sidecar's adapters (no `canonical_bootstrap`, no audit hook, no ORM guard).

## How the recording works (`oracle_run.py`)

1. Env as `isolate()` sets it, minus the hooks: `OMP/OPENBLAS/MKL_NUM_THREADS=2` (R3-9; asserted, `torch.get_num_threads()` is 2),
   `DEVICE=cpu`, `CUDA_VISIBLE_DEVICES=`, `HF_HOME=/lab-hf`, offline, `DOC_ENGINE=qdrant`, `TE_RUN_MODE=0`,
   `EMBEDDING_BATCH_SIZE=16`, `DOC_BULK_SIZE=4` (the values the lab's index request carries; the fork's defaults are 16 and 32).
2. Service conf (JSON, a YAML subset) written to `/tmp`: `mysql`, `minio` (single bucket `ragflow-go`, no prefix, as the lab's),
   `redis`, `qdrant` with exactly the lab conf's keys `host`, `http_port`, `timeout: 60`. Every destination is an `oracle-*` throwaway.
3. The fork's own `common.settings.init_settings()` and `api.db.db_models.init_database_tables()` (all tables from the fork's models).
   The harness creates the single bucket (the fork never does in single-bucket mode).
4. Seed (below), source PDF stored where the fork reads it, task row built by hand as `queue_tasks` builds one range.
5. The fork's `get_task` (collect()'s receipt path), then `TaskManager.run_refactored_task` with the executor's own limiters,
   `set_progress` and `has_canceled`. Unchanged `NullRecordingContext`. Pass-through observers only: storage put/get log with a
   phase label (canonical until `build_chunks` returns, vision after), a deep copy of `build_chunks`' return (the canonical
   chunk rows; embedding mutates them afterwards), progress messages.
6. Read back: task, document, dataset rows, `system_settings`, Redis keys, peak RSS; then the export.

`settings.QDRANT` justification: the lab's index mode never runs `init_settings`, so the fork sees `QDRANT = {}` with
`DOC_ENGINE_QDRANT` forced true and a refused `sparse_model` (`canonical_index.vision_engine`). The oracle needs the connection
keys to connect, so it sets `{host, http_port, timeout}` (the lab conf's own keys; production's `sparse_model: token` is absent).
Every other read (`sparse_model` falsy, `text_index_tokenizer`, `sparse_vocab_size`: `qdrant_conn.py:67,349`, `sparse_vector.py:89`)
resolves to the code default on both sides. The run asserts `DOC_ENGINE_QDRANT`, no `sparse_model`, and the key set.
Observed in the smoke: text points carry `dense`, `text_lexical` and an empty `sparse`, as expected with no text sparse model.

Task id: `oracle task id = sha256(ingestion_task_id \0 generation \0 ordinal \0 from \0 to)[:16]`, Go's `runner.ledgerID`. The replay
builds its `IngestionTask` from the recording's run identity, so the lab's fork task id equals the oracle's and every task-id-bearing
payload field is comparable by construction.

## Seeded row classes (all recorded without secrets in `seed_evidence.json`)

MySQL (peewee models, `Model.create`): `user`, `tenant` (model columns empty, as the lab's tenant), `user_tenant`,
`tenant_model_provider`, `tenant_model_instance` (production's row, `extra.base_url` rewritten to `http://model-egress:18080`, `api_key`
= `/run/secrets/model-api-key` if mounted, else empty), `tenant_model` (production's type 130 row), `knowledgebase` (lab dataset
`parser_config`, `embd_id`, `tenant_embd_id` = the seeded model id), `document` (lab document config, `run`/`progress` set by
`begin2parse`), `file` (+ `file2document`; `source_type` "knowledgebase" so `get_storage_address` answers `(kb_id, location)`), `task`
(by hand: id, doc_id, from/to page, `digest` over the chunking config exactly as `queue_tasks` hashes it, begin_at, priority).
Empty by design: `tenant_langfuse`, `tenant_llm`. Written by the fork itself during the run: `system_settings` (one text-lexical
migration state row for the text collection), the task and document progress columns.
Redis: `doc:chunking_pending:<doc>` = 1 (`seed_doc_chunking_counter`, as `queue_tasks`; the fork credits and consumes it).
MinIO: the source at `(kb_id, location)`. Qdrant: nothing seeded (the fork creates collections).
Production reads: `tenant_model_provider`, `tenant_model_instance`, `tenant_model` of tenant `18ae692a...` (HuggingFace, instance `default`,
`jinaai/jina-embeddings-v4`); `prod_models_export.py` is SELECT-only and never reads the key (`api_key_present: true` only).

## Smoke run (3-page PDF, vision on, SPLADE, DeepDOC, `vision_search_stages: 3`)

Input: `make_smoke_pdf.py` (page 1 native text, table, vector chart; page 2 raster-only; page 3 native text plus raster figure). A text-only PDF
would yield no page units: the fork drops native-prose pages (`_native_prose_context_pages`).
Ids: tenant `aaaa...a1`, kb `bbbb...b1`, doc `cccc...c1` (parameters of `make_spec.py`; the O2 runs use the lab document's).

| Item | Count |
|---|---|
| Task | progress 1.0 in 18.0 s (run), 65.7 s (process); retry_count 1; task digest recorded |
| Canonical chunks (build_chunks) | 3 |
| Text points (`ragflow_<tenant>`) | 3 (named vectors `dense` 2048, `text_lexical`, `sparse` empty) |
| Vision points (`ragflow_<tenant>_<kb>_vision`) | 6: 3 page units (`vision_page`), 3 region units (2 `image`, 1 `table`); each with `vision_dense`, `vision_late` (251-779 x 128), `vision_global` (128), `sparse` (144-384 SPLADE entries) |
| Structural units | 0 (this parse produced none; the unit-id port's structural path is not exercised by the smoke) |
| Objects | 7: 3 canonical (chunk images), 3 vision page images (JPEG), 1 source |
| Peak RSS | 3.0 GiB (self and children report the same figure), 3 pages |

Stack evidence: oracle network `internal=true`; containers expose 6333/6379/9000/3306 inside the network, none published; Qdrant 1.19.0.
Teardown observed: no `ragflow-go-oracle` containers, network or labelled volumes remain; the secrets directory is removed.

Checks run on the smoke:
- Determinism: two recordings of the same input differ only in text-point `create_time` and `create_timestamp_flt` (three points). With those two
  fields ignored, all 33 vectors (dense, late, global, sparse), 9 point payloads and 7 objects are bytewise equal (`determinism-run2-vs-run3.json`).
  So Jina late/global vectors and SPLADE-on-CPU sparse values reproduce exactly across separate processes in this harness, which matches the calibration.
- Self-test (`ORACLE_SELFTEST=1`): `lab_export.py` against the live throwaway stores, compared with the in-session export: pass, exact
  (`selftest-compare.json`). This exercises the lab-side dump and the comparison; it has not touched the lab.
- Unit-id parity (temporary test, removed): Go's `expectedVisionUnits` over the recorded canonical rows admits 11 ids; the oracle stored 6, all inside the 11
  (the superset the plan expects: region units the fork dropped). No mismatch on a real unadapted fork run.

## Comparison spec (implemented in `oracle_compare.py`)

`oracle_compare.py <oracle export> <lab export> [--ignore-payload create_time,create_timestamp_flt] [--ignore-collections ...] [--sparse exact]`; exit 0 only if all pass.
1. Collections: same names (after `--ignore-collections`; the oracle may hold a doc-metadata collection the lab keeps elsewhere) and an exactly equal
   `config` dict (create-time vector params, hnsw, quantization, on_disk, sparse params).
2. Text points: same point ids; payloads equal field by field except the listed volatile fields; `dense`, `text_lexical`, `sparse` vectors exactly equal (float32).
3. Vision points per collection: same ids (the stored set equals the oracle's, not only a subset of Go's admission set); payloads equal field by field;
   `vision_dense`, `vision_late`, `vision_global` exactly equal (shape and values); `sparse` index sets and values exactly equal. `--sparse bounded --sparse-atol X`
   exists for a recording whose calibration says otherwise; the calibration says exact (same image, CPU, two threads), and the smoke confirms it.
4. Objects: same `(bucket, key)` sets with the same phase (canonical / vision), same size, sha256 and bytes.
Volatile fields: only `create_time` and `create_timestamp_flt` on text points (observed); vision payloads carried none. Any additional exclusion needs a reason in the evidence.
Lab dump: `lab_export.py` (needs the lab MinIO credential files and qdrant-go on the lab network, read-only); it keeps points with the document's `doc_id`
and every object under the kb bucket (the O2 datasets hold one document each; with more documents the object set would need narrowing).
Untested against the lab itself (only against the oracle stack).

## Go replay (`vision_replay_manual_test.go`, tag `manual`, package `forkrun_test`)

`TestManualReplayTheOracleRange`: real `Runner.Run` against the lab with the sidecar's `Canonical` replaced by the oracle's recording (chunk rows as raw JSON, objects
with bytes from `export/objects/`). Plan and index are the real `ProcessSidecar` (index mode, forkindex gateway, run lease, vision runtime lease, tenant lock);
store, purger, models are the lab's real ones, built as `ingestion/service.newForkRunner` builds them. Before any write it refuses unless: lab document, dataset and tenant
exist and chain; document size and source sha256 equal the recording's; `fork_document_config` and the profile `parser_config` equal the oracle's configs; the plan has
exactly the recorded range(s) and a vision step; the ledger id would equal the oracle's task id; the lab's task fields `parser_config`, `kb_parser_config`, pages, ids,
`embd_id`, `tenant_embd_id`, `parser_id` equal the oracle's task dict (other shared keys are reported in `replay_result.json`).
Environment: `FORKRUN_LAB_CONF`, `FORKRUN_REPLAY_ORACLE` (the oracle export directory), optional `FORKRUN_REPLAY_OUT`.
Verification here: `bash <builder-test.sh> -tags "cgo static manual" -vet=all -run '^TestManualReplayTheOracleRange$' -v ./internal/ingestion/forkrun/` built and vetted the
package with the manual tag (the test compiled and failed immediately on the missing environment, as designed; nothing connected to anything).
Build for the run: `go test -c -o /src/bin/forkrun-replay.test -tags "cgo static manual" ./internal/ingestion/forkrun/` through the builder, then run in a container with
`--volumes-from ragflow-go-app-ingestor-1`, the lab and model-egress networks, the lab conf, and the oracle export mounted (the same shape as `d6_record.sh`, plus networks).

## Deviations from the plan text

1. The unchanged `NullRecordingContext` path is used; canonical chunks come from a pass-through wrapper on `ChunkService.build_chunks`, not from a `RecordingContext` (which stores a reference that embedding then mutates).
2. `get_task` (with receipt side effects) rather than `task_view`: it is what the fork's `collect()` does; the throwaway DB takes the writes.
3. Tenant model columns are the lab tenant's (empty), not production's tenant row; the models come from production's provider/instance/model rows.
4. The model key file `/run/secrets/model-api-key` does not exist anywhere in the lab (not mounted on the ingestor): the seeded key is empty, as the lab's embedding request carries none.
5. The replay test is an external test package: `internal/service/document` (the source address resolver) imports `forkrun`, so an in-package test cannot import it. It duplicates the `newForkRunner` wiring and `forkModels.EmbeddingConfig` (drift risk: change both together).
6. The oracle task id is derived with the lab's ledger formula (not a fresh uuid) so task-id-bearing fields compare equal; the replay uses the recorded run identity for its `IngestionTask`.
7. One range per recording (a TaskHandler run is one task). The DeepDOC secondary range and the `vision_search_stages 3` range are separate recordings with their own documents.
8. The replay skips the ingestor's completion bookkeeping (document counts, status, pipeline log).

## What the main session must decide before the O2 runs

1. Lab prerequisites (all lab writes, so yours): the lab DB has no `fork_dataset_profile.vision_settings` column yet (slice 4a's migration has not run there); the lab tenant has no
   vision-capable model row (only type 2, instance `jina-runtime`, `max_tokens` 32768) while production binds embedding and vision through one type-130 row (instance `default`, `max_tokens` 4096);
   the designated O2 document currently has `enable_vision_rag: false`, `vision_retrieval_id: null`, sparse off. It needs vision on, a `vision_retrieval_id` that resolves in Go's resolver, SPLADE settings, and
   `pages: [[97,108]]` so the plan is exactly the recorded range. Whatever the lab's configs are, they must be passed to `make_spec.py` unchanged (`--doc-config`, `--kb-config`); the replay refuses a difference.
2. Model row parity: align the oracle's seeded embedding row (`--instance-name jina-runtime --kb-embd-id jinaai/jina-embeddings-v4@jina-runtime@HuggingFace` makes names equal) and `max_tokens` (4096 vs 32768 can change
   truncation of a chunk over 4096 tokens). Choose which side changes; both sides must agree before the recording.
3. Run identity: pick the lab `ingestion_task` id and `pipeline_log_id` (generation) up front; `make_spec.py` takes them and the replay reuses them.
4. Source: the oracle stores the PDF at `(kb_id, location)`; `--location` must equal the lab document's location, `--doc-name` its name, and the PDF its stored bytes (same sha256 and size).
5. Resource: smoke peak RSS was 3.0 GiB for 3 pages with DeepDOC (SPLADE on CPU); a 12-page Docling range is unmeasured against the 12 GiB container limit (plan V6). Docling's canonical stage runs inside the oracle here, not in the replay.
6. Sequencing: each oracle run encodes through the shared Jina runtime (smoke: three runs of 6 units each, production idle). `oracle.sh` checks no lab task is RUNNING; the vision lease
   (`fork_vision_runtime`) is not held by the oracle (R3-6 allows "only while no lab range is in flight"). Run the oracle, then the replay, never concurrently.
7. If the O2 parse yields an outline, the fork writes document metadata into a Qdrant metadata collection in the oracle (empty in the smoke); the lab keeps metadata elsewhere. Use `--ignore-collections` and compare metadata separately.
8. Whether to commit the harness and the evidence under `slice5_evidence/` (88 KiB).

## Not verified

The lab-side dump against the lab; the replay run itself; structural units (none occurred); a Docling or 12-page range; multi-document datasets for `lab_export.py`; behaviour with `use_raptor`/`do_raptor` true
(only `do_raptor` gates parse-time RAPTOR, `canonical_plan.py:350`; the smoke disabled `use_raptor` and `use_graphrag` to keep the task queue quiet, the oracle spec takes the lab's config as is).
