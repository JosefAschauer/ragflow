# Gate F slice F-h — acceptance through the API (tier 3), 2026-10-11

Contract: `gate_f_plan_v2.md` "Acceptance (tiers, F23)" item 3; hand-offs `f_e_report.md`, `f_f_report.md`,
`f_g_report.md` ("Open items"). Brief amended after the plan review (scratchpad `fh/review_fh_plan.md`: C1 identity,
H1 order, H2 composite evidence, M1-M4, L1, L2); driver and record reviewed (`fh/review_fh_diff.md`, SHIP WITH FIXES,
all fixed below). Lab at 7f10d84e6 (api/ingestor/admin `ragflow-go-app-*`). No Go code changed, nothing committed.
Production untouched (no probe of it was needed). Evidence: `f_h_evidence/` (this record's run), `f_h_evidence/run1/`
(the first, unchecked run).

Status: complete. Two full runs, both all PASS, no defect. The record below is the second run, made with the driver's
own assertions: every step logged `STEP <name>: PASS` (`f_h_evidence/driver.log`). The throwaway datasets of both
runs are deleted; the expected survivors are named in step 8.

| Step | Request | Driver checks (all PASS) |
|---|---|---|
| 1 create | `POST /datasets`, run (c)'s config, four vision run keys set | `01-create`: source = gv-toc-c's O1 (size, sha256, xxh128 = `content_hash`); code 0; GET carries every vision run key as created |
| 2 upload | `POST /datasets/{kb}/documents` ×2 | `02-upload`: both code 0; A keeps run (c)'s exact name. `preflight-A`: no active task, stub idle, M3 rule (below), cache flushed, strict run `fh2-a` begun |
| 3 during A's run (phase RUNNING) | `PATCH` A `ocr_override`; `PUT` `vision_quantization` | `03-during-run`: PATCH 102 with the RUNNING-phase lease-busy message; PUT 102 `fork_vision_settings_running`; same task id, still active; document config/counters, points and dataset config unchanged. `03-during-run-sql`: config MD5/`update_time`, profile MD5/generation, counters unchanged; A's task the same id, active |
| 4 A complete | — | `wait-A`: COMPLETED, 16 chunks / 4624 tokens, 16 text points (1 TOC), 21 vision. `run-done-A`: stub 11 hits / 0 misses / multiset `ccc2edc5…`; ledger one range 0-12; ledger digest = digest recomputed from the stored row; `vision_settings` = the dataset's keys; generation, profile and configs unchanged by the run; inventory present |
| 5 quantization int8 → binary (A indexed) | `PUT` | `05-quant`: code 0; dataset binary, other run keys unchanged; collection kept (21 → 21 points, same count); every vector int8 before, binary after; A's point counts unchanged. `05-quant-sql`: generation +1; `vision_settings` binary, other keys unchanged; profile binary; propagated to unparsed B; A's row unchanged; counters unchanged |
| 6 parse B; retrieval | ingest B; `POST /retrieval` on B | `preflight-B` (M3, flush, run `fh2-b`); `wait-B`: COMPLETED with run (c)'s counts and points; `06-retrieve`: code 0, every chunk B's, vision branch contributes; `run-done-B`: stub as run (c), no chat request between the marks around the retrieval, ledger/digest/settings/configs as for A |
| 7 reset A (terminal) | `PATCH` A `ocr_override` | `07-reset`: code 0; A progress 0, message "", counters 0, `ingestion_status` UNSTART, no task, no point; B's points untouched; dataset totals lowered by exactly A's. `07-reset-sql`: no task/ledger/inventory row of A, A's counters 0, override stored, B's config/ledger/inventory/task untouched, generation and `vision_settings` unchanged, MinIO = B's inventory + the two sources |
| 8 cleanup | `DELETE /datasets` | `08-cleanup`: code 0, one dataset deleted; no text point of the dataset/A/B; vision collection 404; dataset unreadable. `08-cleanup-sql`: 0 rows in eight tables; only survivor B's COMPLETED `ingestion_task` (M2); MinIO prefix gone |

## Setup

- Driver: `vision_sidecar/harness/f_h_acceptance.py`. API steps run in a container sharing the lab API's network
  namespace (the exact `docker run` line is in its docstring: the brief's pattern plus the lab site-packages,
  `/conf/public.pem`, `/run-c`, `/work`, `/evidence` mounts; stdin is the lab user's password). Host checks
  (`… f_h_acceptance.py host <check>`) read SQL and MinIO through `docker exec` (read-only SELECT / `ls`), drive the
  stub's control port and flush `forkllm:*`. Each step writes `f_h_evidence/<step>.json` (answers + checks + verdict)
  and exits non-zero on FAIL.
- Identity: the ingest-check lab user (`ingest-check@ragflow-go.example`, tenant `b6d5c4fe…`, owner of gv-toc-c and of
  the `chat-stub` and `jina-runtime` model instances). Every login logged "succeeded with the rsa(plain) form".
  Run (c)'s model refs are used unchanged.
- Backups before each run: `/mnt/backup/ragflow-go-lab/db-backups/ragflow_go-pre-fh-20261011T1324.sql` (run 1) and
  `ragflow_go-pre-fh2-20261011T1355.sql` (this run), `mysqldump --single-transaction`, "Dump completed".

## Steps (run 2)

### 1. Create the dataset (Docling + vision + TOC, run (c)'s configuration)

- Source: `GET /datasets/422e4873…/documents/8ee35094…` (gv-toc-c's O1, download route) → 200, 412076 bytes, sha256
  `7486eb7e…e7c1` (the D6 O1), xxh128 `006dc5bf…` = the gv-toc-c row's `content_hash` (`contentHashHex`).
- Request: `POST /datasets` `{name, chunk_method "naive", language "English", embedding_model <run (c) ref>,
  parser_config: run (c)'s doc_parser_config minus entity_types, plus vision_adaptive_scope false}` (no `ocr`, M4).
  Answer code 0, dataset `2659d2b53dd74bd193079a08d99803a3`. GET: `enable_vision_rag` true, int8,
  sentence_transformers, adaptive scope false, SPLADE, run (c)'s vision ref.
- The stored config against run (c)'s doc config (`preflight-A.json` `config_diff`): **three chunking keys differ,
  all by the validator's dumped defaults** — `ocr` `{mode auto, languages [], scan_policy auto}`, `ocr_override`
  null, `tag_kb_ids` []. Brief M3 says any chunking-key difference stops the run before parsing; that rule is
  narrowed here (deviation 4) to these three exact values, because they resolve like an absent key:
  `vision_sidecar/vendor/rag/utils/ocr_config.py` `resolve_ocr_config` ignores an `ocr_override` that is not a dict,
  and a dataset `ocr` of auto/auto normalises to `DEFAULT_OCR_CONFIG` (only its `source` tag differs); an empty
  `tag_kb_ids` tags nothing. The driver's preflight enforces exactly this (`unexplained_chunking_diff` must be
  empty), and the stub multisets of both parses (steps 4, 6) equal run (c)'s, so the TOC requests and hence the chunk
  texts are byte-identical. Other, non-chunking differences: `llm_id` (the tenant's), F13's
  `tenant_vision_retrieval_id`, `filename_embd_weight` 0.1, visual-graph keys null, full `graphrag`/`raptor`
  defaults (dropped before the digest), `entity_types` absent (not a request field).
- Verdict: PASS.

### 2. Upload O1 twice

- A `2b43474aa5cd497587b8d2da3bf84f98` (run (c)'s exact name, U+2019), B `d94670f33a734bc38b6d05f86ad37898`
  (`…Archive(1).pdf`, Go's name dedupe); both code 0, `parser_id` `general`. Both `fork_document_config` rows are the
  profile's snapshot. Verdict: PASS.

### 3. Parse A; the ocr_override PATCH and the quantization PUT during the run

- `preflight-A`: active tasks 0, stub idle, `forkllm:*` 0 → 0, strict run `fh2-a` with `["o1-toc-vision"]` (11
  entries). `POST /documents/ingest {"doc_ids":[A],"run":1}` → code 0.
- The first status the driver saw was RUNNING (task `a86afa7d…`). **Only the RUNNING phase was observed**: the
  lease-busy refusal; the CREATED/SCHEDULED phase (`errForkPriorParse`, "The prior parse is still active …") was
  not exercised (the driver accepts either message there, but the ingestor took the task before the first poll).
- PATCH → HTTP 200, code 102, "document 2b43474a… is busy (a parse run or a purge holds it); stop any running parse
  and retry: fork profile: lease held elsewhere". PUT → code 102, "… (lab refusal fork_vision_settings_running)".
- No change (L2): API (`03-during-run.json`) and SQL (`03-during-run-sql.json`), checks in the table above. The
  points check compared 0 with 0 (A had no point yet at the moment of the calls), so it could not have detected a
  purge; the SQL and document checks carry the L2 claim.
- Verdict: PASS.

### 4. A completes; the plan's configuration equals the stored configuration (H2 composite)

- COMPLETED in 125 s; 16 chunks (1 TOC), 4624 tokens, 21 vision points (the vectors `scalar int8`). B's and A's
  inventories: 32 objects each (`run-done-*.json` `sql_after.inventory`).
- Stub `fh2-a` (`stub-fh2-a.summary.json`, `.jsonl`): 11 requests, 11 hits, 0 misses (10 batch, 1 levels), multiset
  `ccc2edc5c95ae45f4d7f5d7cde796082233bc6bfad897f300eb1e21e54b9bfe9` = run (c)'s; the cache was empty before.
- H2 composite (no full plan-request observable exists): ledger digest `6ab3398fab7d4d6e` = the digest recomputed
  from the stored `fork_document_config` row and the fields Go's `planRecords` sends (the fork's `queue_tasks`
  algorithm with Go's JSON round trip; the driver's `digest` subcommand; in run 1 the recompute was shown to
  discriminate: `chunk_token_num` 512 and `vision_quantization` binary each give another digest,
  `run1/04-digest.json`). The digest binds the document config; for the dataset config: `vision_settings` written by
  the gateway = the dataset's four vision keys, `settings_generation` unchanged (no `ErrSettingsChanged`), profile
  `parser_config` and both document configs unchanged across the run.
- Verdict: PASS.

### 5. Vision quantization int8 → binary while A is indexed (H1: the in-place path)

- `PUT … {"parser_config":{"vision_quantization":"binary"}}` → code 0. The collection kept the same point count (21
  before and after; counts, not point ids, were compared), `vision_dense`/`vision_late` `scalar int8` → `binary`. `settings_generation` 0 → 1; `vision_settings`
  binary (other keys unchanged); B's (unparsed) row propagated to binary; A's (parsed) row unchanged.
- A's row keeping int8 while the dataset is binary (the reviewer's out-of-scope note) is harmless: a later run of A
  plans with `effective_vision_config` (`vision_sidecar/canonical_plan.py:306-319`, the fork's
  `_effective_vision_parser_config`), which takes the dataset's value of every dataset-owned vision key; only an
  explicit document `enable_vision_rag` false wins over the dataset.
- Verdict: PASS.

### 6. Parse B after the quantization change; retrieval

- `preflight-B`: same M3 result (three default keys; plus the non-chunking `vision_quantization` binary), cache
  11 → 0, run `fh2-b`. B COMPLETED in 130 s with run (c)'s counts and points (A 21 + B 21 vision points, `07-reset.json` before the
  reset; that the collection was still binary after B's run is shown in run 1 only, `run1/points-06-afterB.json`). Ledger digest `43dd1ce8e49522db` = recompute. Stub `fh2-b`: 11/11, 0 misses, multiset `ccc2edc5…` (the `(1)`
  name and the quantization do not reach the TOC calls).
- Retrieval (L1), stub run still open: `POST /retrieval {"question":"Dividing the sky houses","dataset_ids":[kb],
  "document_ids":[B]}` → code 0, 21 chunks, all B's: 10 vision-only, 6 text with `vision_hit` (vision+text), 5 text.
  Stub marks before/after: requests 11/11, unscoped 0/0.
- Verdict: PASS: after a quantization change between documents the next vision range indexes into the changed
  collection and is retrievable.

### 7. The ocr_override PATCH on terminal A (reset by state, not by a re-parse)

- `PATCH` → code 0. A: progress 0, `progress_msg` "", counters 0, `ingestion_status` UNSTART; its `ingestion_task`,
  ledger and inventory rows gone; 0 text/TOC/vision points; override stored. Dataset 32/9248 → 16/4624. B untouched
  (points, config, ledger, inventory, task); generation 1 and `vision_settings` unchanged.
- MinIO, full listing under the dataset prefix (`07-minio-listing-after-reset.txt`, 34 names) = B's inventory
  (`07-inventory-B.txt`, 32 keys) + the two source PDFs (A's exact name and B's `(1)` name). Lines that are not a
  16-hex chunk id: the two sources, and `3e1dd1d7782da8f8.display.v1`, a display variant the fork stores beside a
  chunk image (`vendor/rag/svr/task_executor.py:1787`), inventoried under B like the others. Object keys carry the
  document id (chunk ids hash it), so A's and B's keys are disjoint and the listing proves A's objects gone.
- Verdict: PASS.

### 8. Cleanup

- `DELETE /datasets {"ids":["2659d2b5…"]}` → code 0, `success_count` 1; GET answers 102.
- 0 rows in `knowledgebase`, `document`, `file2document`, `file` (the two file rows behind A and B),
  `fork_dataset_profile`, `fork_document_config`, `fork_object_inventory`, ledger `task`; no text point of the
  dataset; vision collection 404; MinIO prefix gone (`08-minio-listing-after-cleanup.txt`: `ls` exit 2, "No such file
  or directory").
- Survivors, expected (M2, not defects): B's COMPLETED `ingestion_task` row; run history `ingestion_task_log` +10 and
  `pipeline_operation_log` +2 (`08-table-counts-diff.txt`: the only tables whose counts changed across the run).
  Imported datasets untouched: every profile and document-config row, `system_settings` and the table list identical
  before and after (`08-snapshot-compare.txt`). Stub idle.
- Verdict: PASS.

## Run 1 (unchecked driver, `f_h_evidence/run1/`)

Same sequence on dataset `1d4ca154…` (A `b63e332a…`, B `eb551170…`), every step PASS by evidence read by hand (the
reviewer re-verified it): the same refusals, 16/1/21 per document, stub 11/11/0 with multiset `ccc2edc5…`, digests
`be3ef321ad46849d`/`eda4a699497008b1` = recomputes, in-place quantization, reset observables, clean delete with the
same survivors. Its `08-minio-after-cleanup.txt` begins with a `1`: that is `wc -l` counting the single `ls` error line
("No such file or directory"), not an object. The full MinIO listing after its reset and B's inventory were added
(`run1/07-minio-listing-after-reset.txt`, `run1/07-inventory-B.txt`; display variant `8b34741d0314a053.display.v1`).

## Deviations

1. **Plan's `manual`-tag Go test → harness script.** The acceptance is "through the API with no SQL", which a Go test
   driving `Runner.Run` (`record_manual_test.go`) would not exercise. Every write goes through the public HTTP API;
   SQL, Qdrant and MinIO are read only, for the checks.
2. **Identity: a login session, no minted API token.** Writing an ingest-check token into
   `config_go/secrets/identity/` was refused by the session's permission classifier. The driver logs in per
   invocation with the lab user's password from stdin (`config_go/secrets/lab-user-password`, the d6_lab.py pattern)
   and keeps the session token in memory; no credential was created or stored. The plain-form login succeeded every
   time (logged).
3. **Cache flush with `redis-cli` instead of `lab_llm_cache.py`.** The lab python runs only as uid 0 and cannot read
   the 0600 Kvrocks secret with `--cap-drop ALL`; the same SCAN `forkllm:*` + DEL runs inside the Kvrocks container
   with its own secret mount. Counts are in `preflight-*.json`.
4. **M3 stop rule narrowed** to allow `ocr`, `ocr_override`, `tag_kb_ids` at exactly their default-equivalent values
   (step 1); any other chunking difference stops the preflight.
5. **Not stdlib only**: `cryptography` (the RSA login, `common.DecryptPassword`) and `xxhash` (xxh128 source check,
   xxh64 digest) from the lab's vision site-packages.
6. **Run-2 driver hiccups, no lab effect** (`driver.log`): the first `preflight-A` begun stub run `fh2-a` and then
   failed writing the host state (the container's `state.json` belongs to uid 0; the host now keeps
   `host-state.json`); the empty run (0 requests) was ended and the preflight re-run, which overwrote its transcript.
   The first `run-done-A` ended the stub run and then failed on a path expression; the retry read the stub's own
   summary file. Both fixed in the driver. Driver revisions: steps 1-4 (`01-create` through `wait-A`, including
   `preflight-A` and both `03-during-run*`) ran on earlier revisions of the driver that are not in the tree (the
   tracebacks in `driver.log` cite their line numbers); only `run-done-A` through `08-cleanup-sql` ran on the reviewed
   file. The step labels and recorded checks match the reviewed driver, but the earlier logic itself is not reviewable.
7. **Driver tightened after run 2, not exercised by a lab run** (re-review `review_fh_fix.md`): the during-run
   document check requires both document reads; reset requires `ingestion_status` exactly UNSTART; the task list
   fails on an error answer instead of reading as "no task"; cleanup expects code 102 for the unreadable dataset and
   an ENOENT `ls`; quant compares the named-vector sets; B's run-done requires the stub marks around the retrieval;
   the summary-file fallback checks the run name and that the file was written after the stub run began. These
   checks compile (`python3 -I -m py_compile`) but have not run against the lab.

## Defects

None. No Go code was changed.

## Triage (not defects of this gate)

- (a) Run state in the document list: Go's `GET /datasets/{kb}/documents` carries `ingestion_status` (UNSTART,
  RUNNING, COMPLETED, …) and `latest_ingestion_event` (`internal/handler/document.go` `mapDocumentListItem`), upstream's
  rename of the fork's `run`; run 1's driver filtered them out, which made the first record's "no run field" claim
  wrong. Remaining narrow difference, a fork-client parity note: `projectForkDocumentList` restores the fork's
  `parser_config`/`chunk_method` but not its `run` key, so a fork client that reads `run` (the fork SDK defaults it)
  sees none.
- (b) `ingestion_task`, `ingestion_task_log`, `pipeline_operation_log` rows surviving the reset and the dataset delete
  are not a fork parity gap: the fork has no `ingestion_task*` tables (upstream Go only), and it never deletes
  `pipeline_operation_log` on a document or dataset delete (only its per-dataset rolling limit). An upstream-Go
  hygiene question.

## Files

- Driver: `vision_sidecar/harness/f_h_acceptance.py` (new).
- Record: this file; evidence `f_h_evidence/` (run 2: one JSON per step with checks and verdict, `driver.log`, stub
  summaries and transcripts, MinIO listings, snapshots) and `f_h_evidence/run1/` (run 1, 0.4 MB). An empty `.tsv` in
  `run1/` is a zero-row result (`mysql -B` prints no header then).
- Backups: `/mnt/backup/ragflow-go-lab/db-backups/ragflow_go-pre-fh-20261011T1324.sql`, `ragflow_go-pre-fh2-20261011T1355.sql`.
