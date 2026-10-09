# Plan-before-purge — plan v2 (2026-10-09)

Slice: a re-parse of a fork-profile document decides the fork admission (the sidecar plan's refusals and the Go-owned
refusals) **before** anything is purged. A refused re-parse answers the refusal and leaves the document, its points,
objects, rows and source as they were. The connector sync's publish/cleanup order is fixed in the same slice, because
the sync is one of the re-parse entries and its existing order already deletes a source the row still names.

Branch `spike/go-qdrant-rc1` at `80f3835a1`. No code was changed for this plan. This plan replaces
`plan_before_purge_plan.md` (v1) and is self-contained. Review of v1: `review_plan_before_purge.md` (SHIP WITH FIXES,
15 findings). Every review claim used here was re-checked against the code at `80f3835a1` (reads of the cited spans; codegraph
`callers` for `StartParseDocuments`, `clearDocumentParseResults`, `GuardDocumentsByID`, `updateDocumentNameOnly`,
`runForkDocument`; Serena `find_referencing_symbols` for `StartParseDocuments`, whose method-value use in
`chunk.go:783` codegraph misses: callers are `Ingest`, `ChunkService.Parse`, `afterSyncDocumentUpsert` and
`ensureSyncDocumentPostWrite`);
lab DB facts are read-only SELECTs on `ragflow_go` (2026-10-09): 24 fork profiles, 25 fork documents (all
`source_type = local`, 0 with a `pipeline_id`, largest 64,662,740 bytes), 0 `connector` rows, 0 `connector2kb` rows.

Sources: `labdata_implementation_report.md` §7.1, `review_labdata.md` (§7.1), `review_lab_test_data_import_plan_v2.md`
G1/G8, `measurements.md` M1, rebase invariants L16, L19, L20, L23, L24, L30 (`docs/develop/go_lab_rebase_prompt.md`),
the fork at `/home/jo/rf/ragflow_p1` `84dca6173` (read only).

## 0. What changed from v1, and where each review finding lands

### 0.1 Summary of v1 → v2

- **The connector sync is fixed, not only recorded (#1 + the upstream defect).** `Upsert` publishes the new source
  inside the parse start, after the clear and before the enqueue, disarms the staged-object cleanup at the write that
  makes the row name the object, and writes `content_hash` last. A refused or failed parse start leaves either nothing
  changed or a row whose source exists and whose hash still differs, so the next sync retries (§2.5).
- **Syncer mode refuses fork-profile re-parses by design** until a syncer service with the sidecar mounts exists
  (§2.6); `--syncer --help` joins the build checks.
- **`pipeline_id` is a Go refusal in `forkrun`**, called by `Runner.Run` and `AdmitDocuments`; `runForkDocument`'s
  copy goes (§2.1.2).
- **The verdict runs on a long-lived worker kind** (`fork-admit.v1`) on `internal/forkquery/worker`, the third
  `worker.Contract` after the query and validate kinds; no semaphore (§2.2). Step 0 measures cold import and RSS
  concretely (§7 step 0).
- **One guard for the whole batch, taken before admission** (`forkrun.GuardDocumentsByID`), passed to the loop with
  `forkrun.WithGuard`; one absolute admission deadline per request (§2.3).
- **The admission also checks** the source object (exists, size equals the row, within the sidecar's limit) and the
  same request shapes and name rule as plan mode (§2.1.4, §2.2.2).
- Records: model-check deviation, E4 visibility window, L24 lost-lease paragraph, the windows in L32, the
  fork-comparison corrections for both fork routes, an injectable pre-check for the chunk tests, the rename as a window
  input (§2.8, §5).
- **New, found while verifying #1:** a successful changed-source sync never removes the object it replaced (upstream
  leak). v2 fixes it in this slice as a separate step with its own pin (§2.5.3, §6 Q7).
- **E5 (document PATCH changing the parser) is admitted in this slice (operator decision 2026-10-09):** the PATCH
  computes the would-be document, admits it under its guard before any write, and a refusal changes nothing (§2.9). **New:** Gate F-e's planned
  `apply_kb` must apply before the admission (§2.8, §7 merge order).

### 0.2 Finding → section map

| Review # | Topic | v2 section(s) |
|---|---|---|
| 1 | Refused sync deletes the new source; the record was wrong | §2.5.1–2.5.2 (order), §4.3 (pins through `Upsert`), §5.1 L32 |
| — | Upstream defect: `Upsert` deletes the staged object after any parse-start error (busy lease, RUNNING task) | §2.5 (same fix, same root cause), §4.3 |
| 2 | `Admitters` unset in syncer mode | §2.6 (refused by design), §4.7 (`--syncer --help`), §5.1 L32 |
| 3 | `pipeline_id` refusal missing from the request side | §2.1.2, §2.7, §4.4 |
| 4 | Long-lived worker option missing; second concurrency mechanism | §2.2, §7 step 0, §6 Q1 |
| 5 | Batch verdict taken before any guard; L32/L24 wording | §2.3, §2.4, §4.2, §5.1 (L32, L24) |
| 6 | Per-call deadline; several datasets can exceed the write timeout | §2.3 step 2, §4.2 |
| 7 | Request model checks stricter than the run's (zero ranges) and than the fork | §2.1.3, §4.4, §5.1 L32, §5.3 |
| 8 | Plan-time shape and name failures outside `admission()` | §2.2.2, §2.8, §4.6 |
| 9 | Source residual closable by a storage stat | §2.1.4, §4.2 |
| 10 | E4: prior points searchable while counts read 0 until the plan ends | §2.7, §5.1 (L20, L23) |
| 11 | L24 lost-lease paragraph still says "pre-run purge" | §5.1 (L24) |
| 12 | E5 missing from L32's open deviations | §2.9 (E5 fixed in this slice, operator decision 2026-10-09; no longer a deviation), §4.4a, §5.1 |
| 13 | Fork comparison: `/documents/parse` order; batch deviation for both routes | §1.1, §5.3 |
| 14 | `ChunkService.Parse` tests break on a profile read | §3, §4.2 |
| 15 | Rename changes `doc.name` without a guard | §2.8, §6 Q3 |
| Q1–Q6 | Open questions | §6 (Q1–Q3, Q5, Q6 "operator default — reversible"; Q4 "operator decision 2026-10-09") |
| new | Superseded sync objects never removed (upstream leak) | §2.5.3, §4.3, §6 Q7 |
| new | Gate F-e `apply_kb` must precede the admission | §2.8, §7 |

### 0.3 Review claims checked: adopted with refinements, none rejected

Every finding's substance was confirmed in the code. Five statements are refined:
- **#1 "the next sync with the same fingerprint is skipped (`Upsert` :68-74, `ensureSyncDocumentPostWrite`)".** There
  are two skip layers. For connectors that send a fingerprint, `SyncRunner.processDocument` skips before `Upsert` is
  called (`internal/syncer/sync_runner.go:406`, `StoredFingerprint` is the row's `content_hash`,
  `sync_document_id_resolver.go:130-145`). `ensureSyncDocumentPostWrite` (`sync_document.go:203-222`) runs only for
  fingerprint-less sources. The conclusion (the state is permanent) holds; v2's fix therefore keys the retry on
  `content_hash`, not on `ensureSyncDocumentPostWrite`.
- **#1 fix options** ("admit before the row update", or "a published, parse-refused outcome"): v2 takes a third
  ordering that covers the upstream defect too (publish inside the parse start), because admitting before the row
  update would not cover a busy lease, a RUNNING task or an enqueue failure.
- **#5 "`HoldGuard` + `Purgers`".** `forkrun.GuardDocumentsByID` (`purge.go:338-359`) already does exactly that (one
  JOIN to the fork-profile documents, then `holdConfiguredGuard`) and is what file and folder delete use with
  `WithGuard` (`file/file_delete.go:72-77`). v2 uses it.
- **#9 "size == doc.Size" by a storage stat.** `storage.Storage` has `ObjectExists` but no size
  (`internal/storage/types.go:59-89`). v2 adds a size capability (§2.1.4); existence alone would leave the size residual.
- **#14 "mirror `GuardForkDocuments`' `dao.DB == nil` no-op".** Not enough: the chunk tests set `dao.DB` (SQLite) and
  `setupChunkTestDB` does not migrate `fork_dataset_profile` (`chunk_test.go:1628-1636`), so the JOIN in
  `GuardDocumentsByID` fails there. The whole guard-and-admit step is an injectable function on `ChunkService`.

Not adopted: Codex's alternative of a full-plan preflight on the worker pool (review, open question 1). It would read
every source into the API and send it to a worker; the storage stat closes the source residual without that (§6 Q1).
The `TypeError` from Codex's `queue_tasks` harness (#8) was not re-run; v2 records the malformed `task_page_size`/
`pages` failures as a residual without depending on the exception type.

## 1. Current call order (verified at `80f3835a1`)

"Purge" is everything that removes a fork-profile document's output: `forkGuard.Purge()` →
`EnginePurger.PurgeDocument` (objects incl. inventory, text rows, metadata, ledger and inventory rows, L23), plus the
upstream steps of `clearDocumentParseResults` that follow it (task supersede and delete, counter release, engine
deletes of generated and source chunks, chunk images). "Refusal" is (a) the sidecar plan's `refused` list
(`canonical_plan.py` `admission()`, `:351-417`) turned into `ErrNotAdmitted` (`runner.go:245-246`), (b) the
ingestor's custom-pipeline refusal (`fork_document.go:195-197`, L19), and (c) the runner's other pre-ledger refusals
(vision model `visionRun` `:376-395`, chat model and key `chatRun` `:399-418`; embedding model `:281`, today *after*
`CreateLedger`).

| # | Entry | Order today (file:line) | Purge before refusal? |
|---|---|---|---|
| E1 | UI re-parse: `POST /api/v1/documents/ingest` `{run: 1, delete: true}` (`web/src/utils/api.ts:278`, `router.go:324`) | `DocumentHandler.Ingest` `handler/document.go:1458` → `DocumentService.Ingest` `document_ingest.go:35`: validate all docs `:58-71`, skip active tasks `:88-99` → loop `StartParseDocuments` `:112` → storage address `document_parse.go:85` → `lockDocumentParse` `:88` → `clearDocumentParseResults` `:91-92` → RUNNING/STOPPING refusal `:145` → `GuardForkDocuments` `:151` → **`forkGuard.Purge()` `:156`** → supersede `:161` → `DeleteIfTerminal` `:178` → counters `:185` → engine deletes `:205-211` → `IngestDocuments` `:97`. Ingestor: lease `ingestion_service.go:554` → `PrepareValidatedRun` `:570` (L16) → `runForkDocument` `fork_document.go:195` (pipeline refusal `:196`) → `Runner.Run` `runner.go:187` → `Plan` `:241` → **refusal `:245-246`** | **Yes — the defect.** A refused document has no points, objects, ledger or counters left; its task ends FAILED naming the stages. In a batch, documents before the refused one are purged and queued. |
| E2 | API re-parse: `POST /api/v1/datasets/:id/chunks` (`router.go:423`) | `ChunkService.Parse` `chunk.go:741` → `AssertIngestionTasksTerminal` `:777` → loop `startParse(..., RerunWithDelete: true)` `:789` → same chain from `document_parse.go:85` | **Yes**, as E1. The pre-check covers only RUNNING/STOPPING. |
| E3 | Connector sync of a changed source with `auto_parse` | Syncer process: `processDocument` (fingerprint skip `sync_runner.go:406`) → `Upsert` `sync_document.go:39` → stage object, cleanup armed `:79-89` → `updateSyncDocument` `:141`: row fields `:150`, `publishSyncDocument` (location + `content_hash`) `:160`, file row `:164`, `afterSyncDocumentUpsert` `:168` → `StartParseDocuments(RerunWithDelete: true)` `:199` → same chain. Any error after `:160` returns with the cleanup armed: the staged object is removed while the row names it (`:100-103`). | **Yes** in code, plus the upstream defect (§2.5). Lab: 0 connectors, no syncer service in `docker/compose.go-app.yml`. |
| E4 | Retry and redelivery: `POST /api/v1/datasets/:id/documents/parse` (`router.go:425`), `Ingest` with `delete: false`, NATS redelivery after a lost lease | `CreateForDocuments` `ingestion_task_service.go:106` → `createAndEnqueueWithKBCache` `:597` (COMPLETED → error `:639-640`; FAILED/STOPPED → CREATED `:613-638`). Run: `Runner.Run` → `Store.Ledger` `runner.go:204` → **`PurgeDocument` `:209`** when ledger rows exist → `SourceBytes` `:214` → `Plan` `:241` → **refusal `:245`** | **Yes, the runner's own order** (L20). Lower harm: the prior output is a FAILED/STOPPED or interrupted run's, which the sweep (`fork_document.go:296-359`) purges anyway. |
| E5 | Document PATCH changing the parser (`router.go:415`) | `UpdateDatasetDocument` `document_dataset_update.go:190` → guard `:217` → … → **`forkGuard.Purge()` `:309`** → `resetDocumentForReparse` `:312`. No parse is queued. | Purge with no plan. A later re-parse is refused on an already empty document. **Fixed in this slice** (§2.9, operator decision 2026-10-09). |
| E6 | Connector rebuild (`router.go:655`) | `RebuildConnector` `connector.go:1060` → guard + Purge `:1250-1254` → rows deleted `:1113` | Out of scope: documents are deleted and re-created. |
| — | Delete-only ingest (`Ingest` `run != 1`, `delete: true`); document, dataset, file, folder, user delete | guard → purge → row removal | Out of scope: intentional removals. Unchanged. |

There is no dataset-level "re-parse all" in upstream Go, and no admin re-parse route. `resume-failed-sync`
(`router.go:656`) only schedules a sync task; the syncer process does the work (E3). The callers of
`GuardForkDocuments`, `PurgeDocument`, `HoldGuard`, `StartParseDocuments`, `clearDocumentParseResults`,
`IngestDocuments`, `CreateForDocuments` and `resetDocumentForReparse` are exactly the entries above plus the deletion
paths and the sweep (review "Verified clean", re-checked).

The sweep (`sweepForkPurges`, `fork_document.go:314`) purges every fork document with ledger rows whose task is
FAILED or STOPPED, without run identity. Any design that ends a refused re-parse as a FAILED task while the previous
run's ledger rows remain loses that output within 30 s; the request-side design never creates that state (the
refused document keeps its COMPLETED task).

### 1.1 The fork's order (production source, read only, `ragflow_p1` at `84dca6173`)

Both fork routes check "prior parse is still active or awaiting cleanup" first, and delete afterwards. The routes
differ in the rest of their order and in how a batch fails:
- `/documents/ingest` `_run_sync` (`api/apps/restful_apis/document_api.py:1569`): per document, in one loop: the
  precondition `:1594-1599` returns `DATA_ERROR` **for the whole request at the first failing document, after the
  documents before it were already deleted and queued**; then `clear_chunk_num_when_rerun` `:1625` →
  `update_by_id` `:1633` → `_delete_document_indexes_for_reparse` `:1635` (text rows, vision points, metadata;
  `:87-102`) → task rows deleted `:1636` → `apply_kb` merges the dataset's `llm_id`, `enable_metadata` and `metadata`
  into the document's `parser_config` `:1639-1646` → `DocumentService.run` `:1648` → `queue_tasks`
  (`document_service.py:2067`).
- `/datasets/<id>/documents/parse` (`:1656`): per document, the precondition `:1739-1746` is collected as an error
  and the loop continues; for a passing document `clear_chunk_num_when_rerun` `:1752` (DONE only) → **indexes deleted `:1757`,
  task rows deleted `:1758`, then `update_by_id` `:1759`** (the reverse of `_run_sync`'s update-then-delete) →
  `DocumentService.run` `:1762`.

The fork has no stage admission: every stage the lab refuses runs in production. The defect exists because the lab
added refusals (L19) after the point where the fork's deletes happen. The fork's rule is "every precondition before
the delete", and the lab's refusals belong in that slot. Neither fork route refuses a whole batch before deleting
anything, so the lab's whole-batch refusal is a recorded deviation from both routes (§5.3).

## 2. The fix

### 2.1 What decides

One verdict per document, computed by one function shared with the run wherever the inputs allow it.

#### 2.1.1 The fork's predicates (sidecar)

`admission(request, fork)` and `toc_requested(doc)` (`canonical_plan.py:351-417`, `plan()` `:420-428`). They read the
request's `doc` (`type`, `name`, `parser_id`, `parser_config`), `kb_parser_config` and `chunking_config.img2txt_id`,
and the fork modules' predicate functions. They do not read the source and do not depend on `queue_tasks`
(`admission` deep-copies its inputs, `:357`). The fork modules are loaded by `load_plan_modules` with the ORM denied
before any fork import (`canonical_bootstrap.py:465-472`), so a hidden database read fails closed. These run in the
admission worker (§2.2).

#### 2.1.2 Custom pipeline (Go, #3)

New in `internal/ingestion/forkrun`: `refuseCustomPipeline(doc *entity.Document) error`, which trims
`doc.PipelineID` (as `resolvePipelineID` does, `ingestion/task/task_context.go:147-152`) and refuses a non-empty value
with `fmt.Errorf("%w: custom pipelines are refused in fork-profile datasets", ErrNotAdmitted)`. Callers:
- `Runner.Run`, right after the run-identity check (`runner.go:188-190`) and before the profile read, so before
  `Plan` and before any purge;
- `AdmitDocuments` (§2.3), for every fork document.

`runForkDocument`'s check (`fork_document.go:195-197`) is deleted. The existing pin
(`fork_document_test.go:123-129`: the error contains "custom pipelines are refused" and `sidecar.planned` stays 1)
keeps holding because the check precedes `Plan`. Wrapping `ErrNotAdmitted` lets the request side answer it as a
refusal (`CodeDataError`). Lab: 0 fork documents have a `pipeline_id`; a PATCH with `parse_type` pipeline sets one
(`document_dataset_update.go:291-294`, E5 path; §2.9 admits it there, so the PATCH is refused before any write).

#### 2.1.3 Model checks (Go, #7)

`admitModels(ctx, models Models, mode ChatMode, stubURL string, tenantID string, kb *entity.Knowledgebase, llmID
string, v Verdict) error` in `forkrun`, factored out of `visionRun` (`runner.go:376-395`), `chatRun` (`:399-418`)
and `EmbeddingConfig` (`:281`):
- vision (when `v.Vision`): `Models.VisionConfig` on `v.VisionSettings.RetrievalID`, the ref and `ModelType` checks;
- chat (when `v.TOC`): `Models.ChatConfig` on the tenant's `llm_id`, the ref and `ModelType` checks, `ChatEndpoint`;
- embedding: `Models.EmbeddingConfig` on `embeddingID(kb)`.

Run-only (the ingestor's environment or the plan's ranges): the chat key file (`requireChatKey`, `:425-438`; the API
must not mount the key), the LLM cache (`:400-402`), and the vision range cap (`MaxVisionRangePages`, `:380-384`).

The run calls `admitModels` only when the plan has ranges (`ranges > 0`), as today. The request calls it for every
admitted document, because it has no ranges. Two lab deviations follow, both in the direction of keeping data, and
both recorded in L32 (§5.1) and §5.3:
- a zero-range document with an unresolvable model is refused at the request (output kept); at run it would purge
  and end "Nothing to parse";
- a bad model ref is refused before the purge; the fork deletes first and fails at execution.

The pin `TestAdmitModelsIsSharedByRunAndRequest` states the condition it differs on (§4.4).

#### 2.1.4 The source object (Go, #9)

`AdmitDocuments` stats each admitted document's source at the address the run reads (`SQLStore.SourceAddress`, which
is `DocumentService.GetDocumentStorageAddress`, `fork_document.go:108`): the object exists, its size equals
`doc.Size`, and `0 < size ≤ maxSource` (128 MiB, `sidecar.go:33`, paired with the sidecar's `MAX_SOURCE`). This closes v1's "source read or size
errors" residual for the request without reading the source.

`storage.Storage` has `ObjectExists` but no size (`internal/storage/types.go:59-89`). New narrow interface in
`internal/storage`: `ObjectSizer { ObjectSize(ctx, bucket, name string) (size int64, exists bool, err error) }`,
implemented by all five backends with their native stat (MinIO `StatObject`, as `ObjectExists` already calls it,
`minio.go:270-281`; S3 `HeadObject`; OSS `GetObjectMeta`; GCS `Attrs`; memory `len`). The admission type-asserts it
and refuses with "storage backend cannot report object size" when absent, so a backend without it fails closed rather
than skipping the check. Not added to `storage.Storage` itself: that would touch every test double in the tree
(at least eight) for a check only the admission makes. The test doubles the admission pins use (`fakeUploadStorage`,
`document_test.go:130`) implement it.

The run keeps its own read and size check (`runner.go:214-221`): the object can change between request and run.

### 2.2 Where the verdict is computed: an admission worker kind (#4, Q1)

#### 2.2.1 Options

| | Decision path | For | Against |
|---|---|---|---|
| **A (chosen; operator default — reversible, §6 Q1)** | Admission-only mode `fork-admit.v1` as a **long-lived worker kind** on `internal/forkquery/worker`: `canonical_admit.py`, mode `admit` in `LONG_LIVED_MODES` (`canonical_bootstrap.py:161`), the fork modules loaded once by `load_plan_modules` under `isolate("admit")`; Go side a third `worker.Contract` (`pool.go:56-59`) beside the query kind (`worker.Start`) and the validate kind (`forksettings/validate.Contract`). | One decision function shared with the run. The import cost is paid once per worker, not per request. Concurrency, queue, RSS bound, restart and deadlines come from the existing pool; no second mechanism. No source crosses into the API. | New protocol surface (Python worker, Go contract and strict result check, tests both sides); one more resident Python process in the api container. |
| B | Admission-only mode, one process per request (v1's D1) | No resident process. | Pays bootstrap + fork imports per request (M1 measured 3.1 s for `isolate` + `lab_imports.activate` alone in index mode; `load_plan_modules` not measured yet); needs its own concurrency bound in the API, which the review rules out. Adopted only if step 0 shows the cold start is negligible (§7 step 0 rule). |
| C (rejected) | Full plan per document (v1's D2), on the pool or one-shot | Also catches a missing source. | Reads every source (up to 128 MiB, base64) into the API and the worker; N plans per request against the 180 s write timeout. The storage stat (§2.1.4) closes the source residual without it. |
| D (rejected) | Port the predicates to Go | No Python call. | A second implementation of the fork's predicates; L19 requires the fork's own. |
| E (rejected) | No request-time check; purge in the runner after its plan | One place. | A refused run ends FAILED with the previous ledger, which the sweep purges within 30 s; `resetDocumentForRun` (L16) zeroes counts first; the request cannot answer the refusal. |

#### 2.2.2 Protocol `fork-admit.v1` (`vision_sidecar/ADMIT.md`, new, beside `QUERY.md` and `VALIDATE.md`)

- Start frame `{"type":"start"}`; ready frame `{"type":"ready","protocol":"fork-admit.v1","import_seconds",
  "rss_bytes","max_rss_bytes","provenance","executed"}`, as `canonical_validate.py:349-376` writes it. The worker
  writes `canonical-admit: ready import_seconds=… rss_mib=… max_rss_mib=…` on stderr.
- Request frame: `{"type":"admit","request_id","profile","documents":[{"scope":{"tenant_id","kb_id","doc_id"},
  "doc":{DOC_FIELDS},"kb_parser_config":{…},"chunking_config":{CHUNKING_FIELDS}}]}`. No `source` key. At most
  `MAX_ADMIT_DOCUMENTS` documents (proposed 256, one request per dataset; the Go caller splits larger batches), all of
  one `kb_id` and `tenant_id`, `doc_id` unique.
- Shared validation, not copies (#8). `canonical_plan.py` factors out of `read_plan_request` (`:40-96`):
  `check_doc(doc, scope)` (the `DOC_FIELDS` set, `doc_scope`, `doc_type`, `doc_parser`, `doc_config`,
  `doc_location`, `kb_config`) and `check_chunking(config, doc, scope)` (`CHUNKING_FIELDS`, `chunking_scope`,
  `chunking_document`, `chunking_config`); `canonical.py` factors `check_source_name(name)` out of `read_source`
  (`:146-153`: 1–255 UTF-8 bytes, not `.`/`..`, no `/`, `\`, NUL or control characters). Plan mode and admit mode
  call the same three functions. `doc_source` (name equals the source's name, size equals the decoded length) has no
  source to compare in admit mode; the Go storage stat checks the size (§2.1.4), and the name rule is
  `check_source_name(doc["name"])`. Any violation is a `BoundaryError` for the whole frame (a caller bug), not a
  refusal.
- Per document: `refused, vision_settings = admission(request_for_doc, fork)` and `toc = toc_requested(doc)`, the
  functions `plan()` calls (`:420-428`).
- Result frame: `{"type":"result","request_id","verdicts":[{"doc_id","refused":[…],"vision":bool,
  "vision_settings":{4 keys}|null,"toc":bool}]}`, one verdict per requested document, in request order.
- Failures: `{"type":"fatal","code"}` with a fixed code, never exception text (as the validate worker).
- Isolation: `isolate("admit")`; `admit` joins `LONG_LIVED_MODES` (no CPU budget, input deadline cancelled after the
  start frame); `load_plan_modules` installs the ORM denial before any fork import; no `PlanRecorder` (there is no
  `queue_tasks` call), and `SourceStorage`/`DeniedDocStore` stay unreachable.

#### 2.2.3 Go caller

- `internal/visioncanonical/admit.go`: `AdmitProtocol = "fork-admit.v1"`, `AdmitContract{}` (`Frame`, `Protocol`,
  `Name() = "canonical-admit"`), `NewAdmitPool(cfg worker.Config)` (sets `Start` and `CheckAnswer`, as
  `validate.NewPool` does), `AdmitRequest`/`AdmitResult` types and `CheckAdmitResult`: one verdict per requested id,
  ids equal and in order; `refused` unique labels; `vision` ⇔ `vision_settings` present with exactly the four
  `VISION_SETTING_KEYS`; `vision_settings` absent when `refused` is non-empty; unknown fields refused. A frame it
  rejects ends the worker (pool contract).
- `internal/ingestion/forkrun/admit.go`: `type Admitter interface { Admit(ctx, AdmitInput) ([]Verdict, error) }`;
  `PoolAdmitter{Pool *worker.Pool}` marshals one request per dataset and calls `Pool.Call(ctx, frame)`.
- Config `fork_sidecar.admit` (parsed beside `fork_sidecar.query`, `internal/server/config/fork_sidecar_config.go`):
  `workers` (default 1; 0 = not configured), `queue` (default 8), `startup_budget`, `timeout` (one call: queue wait
  plus computation), `max_rss_bytes`. The pool's `RSSInterval`, `StopGrace` and restart backoffs reuse the query
  pool's constants (`cmd/fork_retrieval.go`). Values for `startup_budget`, `timeout` and `max_rss_bytes` come from
  step 0.
- API mode only: `cmd/ragflow_server.go` `runAPI` starts the pool beside `startForkRetrieval` (`:1057`), stops it at
  shutdown, and sets `forkrun.Admitters` (§2.3). The api service already mounts `/sidecar`, `/lab-python`,
  `/lab-assets`, `/lab-hf` read-only (`docker/compose.go-app.yml` `x-app`), which `isolate()` requires
  (`canonical_bootstrap.py:187`); it needs no network for admission. No image or compose change; the lab config
  (`/home/jo/rf/config_go/service_conf.go-lab.yaml`) gains `fork_sidecar.admit` at acceptance (§4.7).
- With `fork_sidecar.admit.workers = 0` or no `fork_sidecar`, `Admitters` returns `ErrAdmissionNotConfigured`, which
  wraps `ErrNotAdmitted`: a fork-profile re-parse is refused by name and nothing changes.

### 2.3 Request side, batch routes E1 and E2: one guard, one deadline, admit, then the loop (#5, #6)

New in `forkrun` (`admit.go`):
- `var Admitters func() (*Admissions, error)`, a hook like `Purgers` (`purge.go:250`) that tests replace. It returns
  the composite the request needs: the `Admitter`, the `Store` (profile and `fork_document_config` through
  `SQLStore`, plus `Objects` and `SourceAddress` for the stat), the `Models`, and `ChatMode`/`ChatStubURL`. Default:
  `ErrAdmissionNotConfigured`.
- `AdmitDocuments(ctx, kb *entity.Knowledgebase, tenant *entity.Tenant, docs []*entity.Document) (*Admission,
  error)`: for one dataset, per document `refuseCustomPipeline`; one `Admit` call for the documents that pass; per
  admitted verdict `admitModels` and the source stat. Every refusal is collected; if any, it returns one error that
  wraps `ErrNotAdmitted` and names each refused document with its reasons
  (`document <id>: fork profile: stage not admitted: visual_graph`). Any other failure (pool, deadline, model lookup
  error that is not a refusal, storage error) is returned as itself; it changes nothing either.
- `type Admission` with unexported fields, built only by `AdmitDocuments`; `Admits(docID) bool`; `Merge` for the
  per-dataset results of one request.
- One request builder for request and run: `planDoc(in)`/`planChunking(in)` factored out of `planRequest`
  (`runner.go:556-568`), and `planConfigs(profile, docConfig)` out of the profile vs `fork_document_config` choice
  (`:225-238`). Both modes send the same `doc`, `kb_parser_config` and `chunking_config` (pinned, §4.4).
- Wiring and the import graph (verified): `forkrun` cannot import `internal/service` (`service/connector.go` imports
  `forkrun`) and `service/document` cannot import `ingestion/service` (which imports it, `fork_document.go:29`). So
  `ingestion/service` exports `NewForkModels` (the constructor of today's unexported `forkModels`,
  `fork_document.go:124-177`); `cmd` (which imports `ingestion/service`, `ragflow_server.go:41`) builds the
  `Admissions` in API mode; the ingestor's `newForkRunner` uses the same constructor.

New in `service/document` (`document_reparse.go`): `(s *DocumentService) PrepareForkReparse(ctx, docs
[]*entity.Document, kbs map[string]*entity.Knowledgebase) (*forkrun.Guard, *forkrun.Admission, error)`. Order:
1. **Guard first, on the request context.** `g, err := forkrun.GuardDocumentsByID(ctx, ids)` (`purge.go:338-359`):
   one JOIN selects the fork-profile documents among `ids` and takes all their run leases or none
   (`ErrLeaseUnavailable` names the busy document). Upstream documents are not in the JOIN, so a request with no
   fork-profile document gets the empty `&Guard{}` and steps 2–4 do nothing. The guard's lease context is the
   request's context, never the admission deadline's, so the leases outlive step 2's deadline.
2. **One absolute admission deadline** (#6): `actx, cancel := context.WithTimeout(ctx, AdmitBudget)` set once here,
   before any grouping, pool queue wait or model lookup, and used by every step below. `AdmitBudget` (a `forkrun` package `var`, which tests override) comes from step 0
   (proposed 60 s, well under the 180 s `WriteTimeout`, `ragflow_server.go:1262`, which does not cancel the handler's
   context). A request that spans several datasets shares this one deadline.
3. Group the guarded documents by dataset; read each dataset's tenant once (`img2txt_id`, `llm_id`, `asr_id` for
   `chunking_config`); `AdmitDocuments` per dataset; `Merge`.
4. Any refusal or error: `g.Release()`, return it; nothing has changed. Otherwise check `actx.Err()` once more (no
   mutation may start after the deadline) and return `g` and the admission.

Callers:
- `Ingest` (`document_ingest.go`), only for `run == 1 && delete`, after the `toStart` filter (`:88-104`):
  `g, adm, err := s.PrepareForkReparse(...)`; a refusal answers `CodeDataError` with the refusal text (the fork
  answers its own precondition with `DATA_ERROR`), another error the route's existing start-parse code
  (`CodeExceptionError`). Then `defer g.Release()`, `ctx = forkrun.WithGuard(ctx, g)`, and the loop passes
  `StartParseOptions{RerunWithDelete: true, Admission: adm}`.
- `ChunkService.Parse` (`chunk.go`), after `AssertIngestionTasksTerminal` (`:777`): the same, through an injectable
  field `prepareForkReparseFunc` (nil → `document.NewDocumentService().PrepareForkReparse`), like
  `startParseDocumentsFunc` (`chunk.go:93-96`); refusal → `CodeDataError`, other error → `CodeServerError` (the
  route's existing start-parse code).

Effects:
- Each clear's `GuardForkDocuments` finds the enclosing guard in the context and reuses its leases (`covers`,
  `purge.go:238-242`); only the request's guard releases them. No fork run can start between the verdict and the
  purge of any document of the request, and a CREATED/SCHEDULED task cannot go RUNNING during the admission (#5 (b)):
  a delivery that meets a held lease releases its claim and renews its broker lease (`ingestion_service.go:554-558`).
- Cost (recorded in L32): a document queued early in the loop starts only after the request returns its leases, one
  redelivery interval later.
- A clear of a document the token does not admit (the token covers only its documents) runs the per-document check
  (§2.4); in these routes that never happens because the token covers every guarded document.

### 2.4 The clear: the per-document slot

`StartParseOptions` (`document.go:229-235`) gains two fields:
- `Admission *forkrun.Admission`: the batch token (§2.3), or nil;
- `Publish func(ctx context.Context) error`: run after the clear and before `IngestDocuments` (§2.5); nil for every
  caller except the connector sync.

`StartParseDocuments` (`document_parse.go:81-108`) passes `Admission` to the clear and calls `Publish` between the
clear and `IngestDocuments`; its order is otherwise unchanged (storage address `:85`, lock `:88`).

`clearDocumentParseResults(ctx, doc, tenantID, reparse *forkrun.Admission, isReparse bool)` (nil/false for
delete-only). Order:
`GetByDocumentID` (`:140`) → RUNNING/STOPPING refusal (`:145`) → `GuardForkDocuments` (`:151`) → **new: if the guard
holds the document (`Guard.Holds(docID)` = non-empty targets and `covers([]string{docID})`; the empty `&Guard{}` of a
non-fork dataset answers false without another read) and this is a re-parse: if `reparse.Admits(doc.ID)`, continue;
otherwise load the dataset and tenant rows (the clear has only `doc.KbID` and `tenantID`) and call `AdmitDocuments`
for this one document, under the lease just taken, with its own `AdmitBudget`
deadline, and return its refusal or error** → `Purge()` (`:156`) → the rest unchanged.

Placed this way the cheap upstream refusal runs first, the lease is held (by the batch guard or by this clear's own
guard), no queued delivery starts between the verdict and the purge, and a CREATED/SCHEDULED task is superseded only
after admission. This is the fork's precondition slot (§1.1).

Callers without a token: the connector sync (E3, §2.5) and any future caller. Delete-only ingest passes nil/false and
never admits; L24's "a refused clear leaves the document as it was" is unchanged.

### 2.5 Connector sync (E3): publish inside the parse start, hash last (#1 and the upstream defect)

#### 2.5.1 The defect, one root cause

`Upsert` arms the removal of the staged object (`sync_document.go:80-84`) and disarms it only when the whole insert or
update returns nil (`:93-96`, `:100-103`). But the row names the staged object from `publishSyncDocument` on (`:125`,
`:160`), and that write also stores the new `content_hash`. Every error after it (file row `:164`, metadata or
`StartParseDocuments` in `afterSyncDocumentUpsert` `:168`/`:133`) returns with the removal armed. Result: the row names
a deleted object, carries the new hash, keeps the old chunks; for fingerprinted connectors the syncer then skips the
document before `Upsert` (`sync_runner.go:406`), and for the others `ensureSyncDocumentPostWrite` returns early
because a task row exists (`:215-221`). The state is permanent, and a later UI re-parse is admitted, purges, and fails
reading the source.

Upstream triggers today: a busy fork lease, a RUNNING or STOPPING task (`document_parse.go:145`), a task that turned
RUNNING (`:182-184`), any engine or counter error in the clear, a metadata or file-row write error, an enqueue error.
v1's request-side admission adds a deterministic trigger (a refusal). One cause: **the cleanup is keyed on "the
function failed" instead of "no row names the object", and the hash, which is the sync's "done" marker, is written
before the work it marks is done.**

#### 2.5.2 The order

Two rules, both paths:
- **R1 — the staged object is removed exactly when no row names it.** `cleanupLocation` becomes false in the same
  step as the successful write that stores `location`, and true again only if a rollback deletes that row.
- **R2 — `content_hash` is the commit marker, written last**, after the parse start succeeded (or after the publish,
  without `auto_parse`). Until then the row's hash differs from the source's fingerprint, so the next sync calls
  `Upsert` again (both skip layers key on the hash).

Update path (an existing row; E3):
1. Stage the object at a fresh key (`syncDocumentStagedLocation`, `:295-302`); removal armed (as today).
2. Build `next`, an in-memory copy of the row with the new `name`, `size`, `type`, `suffix`, `source_type` and
   `location`. Nothing is written yet.
3. With `auto_parse`: `StartParseDocuments(ctx, next, kb, tenant, {RerunWithDelete: true, Publish: publish})`. Its
   storage-address check, the clear's RUNNING/STOPPING refusal, the guard, the admission (§2.4, on `next`: the new
   name and type, and the stat of the new object with the new size) and the purge all run **before** anything of the
   new source is written. Without `auto_parse`: `publish(ctx)` directly.
4. `publish(ctx)`: one `UpdateByID` of `name`, `size`, `type`, `suffix`, `source_type` and `location` → disarm
   (R1) → `updateSyncDocumentFile` → `SetDocumentMetadata` (when there is metadata). Then `IngestDocuments` (inside
   `StartParseDocuments`).
5. Commit: `UpdateByID(content_hash)` (R2).
6. Retire the superseded object (§2.5.3).

Insert path (a new row): `InsertDocument` (no location, no hash) → `UpdateByID(location)` → disarm (R1) →
`addFileFromKB` → metadata → with `auto_parse` `StartParseDocuments{}` (no delete, so no clear and no admission:
nothing to purge) → commit hash. The existing rollbacks stay: a failed location write or `addFileFromKB` deletes the
row (`rollbackAddFileFromKBError`, `:126`, `:130`) and re-arms the removal (R1). A later failure keeps the row and its
object; the row has no hash, so the next sync takes the update path and re-parses with delete.

End states (update path):

| Fails at | Row | Objects | Prior output | Next sync |
|---|---|---|---|---|
| staging | unchanged | none staged | kept | retries |
| address check, RUNNING/STOPPING, busy lease, admission refusal, stat (before the purge) | unchanged | staged object removed | **kept** | retries (hash differs) |
| clear after the purge (engine, counters, task delete) | unchanged | staged object removed | partly or fully purged | retries; the clear is idempotent |
| the publish write | unchanged | staged object removed | purged | retries |
| file row, metadata, enqueue (after the publish write) | new fields and location, old hash | staged object kept (the row names it) | purged, no task | retries with a fresh object; the previous one is retired at that commit (§2.5.3) |
| the hash write | as above, task queued | kept | new run queued | retries once more: the rerun supersedes a CREATED task, or is refused while RUNNING and retried |

A refused sync therefore changes nothing: the old output stays under the **old** source, and v1's recorded state
("old output under the new source") no longer exists. The cost: a refusal that does not change (a configuration the
lab refuses) repeats at every sync, uploading and removing one staged object each time; the syncer does not retry it
within the sync (`IsRetryable` is false, `sync_runner.go:375`). "Retryable" means the next sync, and also a UI
re-parse, which reads the row's source (it always exists).

The existing pins stay valid: `TestSyncDocumentUpsertRemovesStagedBlobWhenInsertFails` (`document_test.go:944`) and
`…WhenUpdateFails` (`:986`) fail before any row names the staged object (missing dataset; context cancelled after
`Put`, so the publish write fails), and assert exactly R1.

#### 2.5.3 Superseded objects (new finding; pre-existing upstream leak; operator default Q7)

A successful changed-source sync never removes the object the row named before: `sync_document.go` has no `Remove`
except the staged-object cleanup, and nothing else removes a document's previous location (grep of `Remove(` in
`service/document` and `syncer`, 2026-10-09). Each changed sync leaks one source object; R2's retries would add one
per failure after the publish write. Fix in this slice, as its own step and pin:

After the commit, `retireSyncObjects(ctx, kbID, prev)` where `prev` is the set {the row's location before this
`Upsert`, the linked file row's location before it}. Each key is removed when all hold:
- it differs from the new location;
- it has the staged-key shape `sync/<source>/.staged/<token>/<doc_id><ext>` that `syncDocumentStagedLocation`
  writes (keys of other shapes, from older code or from Python, are never removed; the existing test's
  `sync/github/doc-sync-update.txt` is one);
- it is not this document's current location nor its linked file row's current location (no other row can name a
  staged key: each key embeds a fresh `GenerateToken()` and the `doc_id`, `:295-302`, so no table scan is needed);
- without `auto_parse` only: the document has no RUNNING or STOPPING ingestion task (a run that already loaded the row
  may still read the old key). With `auto_parse` the clear already refused a running task, and the new task reads the
  new key.

A removal error is logged and not returned: the commit has happened, and the object stays as it does today.

### 2.6 Syncer mode: fork-profile re-parse refused by design (#2)

Decision: **refuse by design** until a syncer service exists; do not wire the syncer in this slice.

Why:
- The lab has no syncer process: `docker/compose.go-app.yml` defines `api`, `ingestor` and `admin` only, and its
  comment says the sidecar is the ingestor's child (L22). There are 0 `connector` and 0 `connector2kb` rows, and the
  labdata import brings no connectors (all 25 fork documents are `source_type = local`).
- Wiring means a fourth app service with the four read-only sidecar mounts (`/sidecar`, `/lab-python`, `/lab-assets`,
  `/lab-hf`, which `isolate()` checks), `fork_sidecar` config, an admission pool resident in the syncer process (RSS
  inside its own memory limit), and Kvrocks, engine and storage for the guard and purge. None of it can be accepted
  end to end in the lab without a connector, and E3 cannot be exercised otherwise.
- After §2.5, the refusal is harmless and visible: the sync changes nothing and reports the error in the sync log at
  every sync.

Behaviour: `runSyncer` (`cmd/ragflow_server.go:889`) leaves `forkrun.Admitters` at its default, which returns
`ErrAdmissionNotConfigured` ("fork profile: re-parse admission is not configured in this process; connector sync of a
changed source into a fork-profile dataset is refused"), wrapping `ErrNotAdmitted`. If the guard cannot take the
lease first (no Kvrocks client in the process), the guard's own error refuses it; either way nothing changes. A new
document synced into a fork-profile dataset is inserted and, with `auto_parse`, queued without delete: there is no
prior output, the ingestor plans it, and a refusal ends its task FAILED as for any first parse (E4 class, nothing
lost).

Reversal: set `forkrun.Admitters` in `runSyncer` with the same constructor as API mode and add a syncer service with
the mounts. Recorded as an open deviation in L32 and in the ledger's deferred-refusal list (connector sync into
fork-profile datasets). §4.7 adds `ragflow_server --syncer --help`.

### 2.7 Run side (E4)

`Runner.Run` (`runner.go:187-283`) purges a prior run only for a plan that will run:
run identity (`:188`) → **`refuseCustomPipeline`** (§2.1.2) → profile → source read and size (`:214-221`) → configs
(`planConfigs`) → `Plan` (`:241`) → refusal (`:245`) → if ranges > 0: run-only checks (vision range cap, LLM cache,
chat key) and `admitModels` (vision, chat, embedding) → **ledger read and purge of the prior run if ledger rows exist
(moved from `:203-212`)** → zero ranges → `ErrNothingToParse` → `CreateLedger` → ranges (the embedding model is
already resolved, so `:281` goes).

"Nothing to parse" stays after the purge, as the fork deletes and then fails in `queue_tasks`. A refused retry or
redelivery ends FAILED with the prior ledger in place, and the sweep purges it within 30 s: the same end state as
today. `reuse_prev_task_chunks` stays unreachable by the recorder's `get_tasks` returning `None`
(`canonical_plan.py:163-170`); that was always the mechanism, and L20 is reworded to say so.

Visibility window (#10, recorded in L20 and L23): for a retry after FAILED/STOPPED not yet swept, or a redelivery
after a lost lease, `resetDocumentForRun` (L16) zeroes the counts at run start, and the prior run's points now stay
searchable until the plan and model checks finish (at most `PlanBudget`, 170 s, plus the model lookups) instead of
being purged first. This is the effect option E is rejected for, bounded here by the plan time; no code change.

### 2.8 Windows and residuals

Inputs that can change between the request's verdict and the run's plan, with no fence today:
- the profile `parser_config` (no API writer until Gate F-e) and `fork_document_config` (importer and creation only);
- the document's parser and `pipeline_id`, through a PATCH (E5): admitted at the PATCH itself (§2.9), but a PATCH
  between a queued re-parse's verdict and its run is not fenced beyond the PATCH's own lease (it is refused while a
  run holds the lease);
- **the document's name, through `PUT /api/v1/documents/:id` (`UpdateDocument` → `updateDocumentNameOnly`,
  `document_crud.go:118-152`), which takes no guard, and through the dataset-document PATCH's `name`
  (`document_dataset_update.go:230`), which takes the guard only when it may re-parse** (#15; codegraph callers of
  `updateDocumentNameOnly`: exactly these two); `admission()` reads the `.pdf` suffix. The batch guard does not fence
  a rename (its writers do not take the lease);
- the tenant's `img2txt_id`/`llm_id`/`asr_id` (upstream tenant settings) and model rows;
- the source object (a sync can replace it; the run re-reads and re-checks the size).

If a change makes the run refuse, the document was already purged and ends FAILED naming the reason, which is the
fork's outcome when `queue_tasks` fails after its delete. Inside one request the window is closed for runs (the
batch guard, §2.3) but not for these writers.

Gate F fences (`gate_f_plan_v2_2.md` V22-8 active-document refusal, `settings_generation`, tenant lock) are planned
for F-f and cover only the 19 vision keys from enqueue on. Operator default (§6 Q3): record the window now; F-f's fence
covers every key `admission()` reads plus `pipeline_id` and the document name, and reuses `AdmitDocuments`.

Run-only refusals after an admitted request: the chat key file, the LLM cache, the vision range cap, a lost lease,
sidecar failures, a source changed after the stat, and plan-time failures outside `admission()` that only the run
sees (#8): `queue_tasks` raising on a malformed `task_page_size` or `pages` (it computes `range(s, e, page_size)`;
config-driven, so it matches the fork's delete-then-fail order) and `read_source`'s digest and base64 checks (the
source is not sent to admission). The shape and name checks of `read_plan_request`/`read_source` are no longer
run-only (§2.2.2).

E5 (#12): fixed in this slice (§2.9); no longer an open deviation.

`apply_kb` (new): `StartParseOptions.ApplyKB` is unused in Go today (`document.go:231-233`; no reader in `internal/`).
The fork applies it after its delete and before `run` (`document_api.py:1639-1646`), changing `llm_id`,
`enable_metadata` and `metadata` in `parser_config`, which `admission()`'s `llm_extras` predicate reads. When Gate F-e
wires it, the merge must happen before `PrepareForkReparse` (or be applied to the admission's inputs), or the verdict
judges the configuration the run will not use. Recorded in §7's merge order.

### 2.9 Document PATCH changing the parser (E5; operator decision 2026-10-09)

Operator decision (2026-10-09, "use best practices"): validate before mutating, in this slice. Not a reversible
default.

Today (`UpdateDatasetDocument`, `document_dataset_update.go:190-320`): validation `:208` → guard when `parse_type` or
`chunk_method` is present `:215-221` → **writes**: `meta_fields` `:223-227`, `name` `:229-233`, `parser_config`
`:243-274` → the re-parse targets `reparseParserID`/`reparsePipelineID` are computed `:279-307` → `Purge()` `:309` →
`resetDocumentForReparse` `:312` → `enabled` `:317`. A purge failure already comes after those writes (L24 says so).

New order:
1. Validation and the guard, unchanged.
2. **Hoist** `ResolveParseMode` (`:239-241`, read by the `parser_config` write) and the computation of `reparseParserID`/`reparsePipelineID`
   (`:279-307`) above the first write. Both read only `req`, `present`, `kb` and the loaded `doc`; moving them changes
   no result.
3. **Admit** when the guard holds the document (`Guard.Holds`) and a reset will happen (`reparseParserID != nil ||
   reparsePipelineID != nil`): build the would-be document, a copy of `doc` with `ParserID = *reparseParserID` (when
   set, as `resetDocumentForReparse` will write it), `PipelineID = reparsePipelineID` (when set), and `Name =
   *req.Name` when the same request renames it; load the tenant row; call `forkrun.AdmitDocuments(ctx, kb, tenant,
   [wouldBe])` under the held lease with its own `AdmitBudget` deadline. That is the same check as every re-parse:
   the fork's predicates through the admit worker, `refuseCustomPipeline` (a PATCH to a pipeline in a fork-profile
   dataset is refused here), `admitModels`, and the source stat (a document whose source is gone cannot be re-parsed,
   so its output is not purged for a reset either). The configuration the admission sends is the one the run would
   use, `planConfigs(profile, fork_document_config)`: today the PATCH's `parser_config` write goes to the document row,
   which the fork run does not read (`runner.go:225-238`), so it does not enter the would-be configuration. When Gate
   F-e makes the PATCH write the fork configuration, it passes that configuration here (§7 merge order).
4. A refusal answers `CodeDataError` with the refusal text (as the route answers its guard and purge failures) and
   returns: no purge, no reset, no `meta_fields`, `name`, `parser_config` or `enabled` write. Any other admission
   error returns the same way, with nothing written.
5. Admitted (or no reset, or a non-fork dataset): the writes, purge, reset and `enabled` in today's order, unchanged.

A PATCH that does not reset (name or metadata only, or a `chunk_method` equal to the current parser with no pipeline
to drop) never admits. A non-fork dataset gets the empty guard and never admits. With E5 admitted, a later re-parse
of a reset document is no longer "refused on an already empty document" for a parser the PATCH chose.

## 3. Upstream (non-fork-profile) documents keep upstream behaviour (#14)

Admission runs only for documents of a dataset with a fork profile: `GuardDocumentsByID`'s JOIN selects only them,
and the in-clear check runs only when `GuardForkDocuments` returned a guard that holds the document
(`purge.go:224-243`). The only new operation on an upstream re-parse is that one JOIN per request (and none when the
request has no document to start). Upstream order, codes and messages are otherwise unchanged.

The sync order (§2.5) applies to every connector document, fork or not: it is the upstream defect's fix. Its visible
change for upstream documents: a failed parse start no longer leaves the row naming a deleted object; the sync
retries instead of skipping; replaced staged objects are removed.

Tests:
- `internal/service/document`: `setupServiceTestDB` already migrates `ForkDatasetProfile`, `ForkDocumentConfig` and
  `ForkObjectInventory` (`document_test.go:509-540`), so `TestStartParseDocuments_*`,
  `TestClearDocumentParseResults*` and the two staged-object tests must pass unmodified.
- `internal/service/chunk`: `setupChunkTestDB` does not migrate `fork_dataset_profile` (`chunk_test.go:1628-1636`)
  and `dao.DB` is set there, so a direct `GuardDocumentsByID` call would fail its JOIN. The whole guard-and-admit step
  is the injectable `prepareForkReparseFunc` (§2.3). The shared helper `newParseTestService` (`chunk_test.go`) sets it
  to a stub returning an empty guard and a nil admission, so the `TestChunkServiceParse_*` bodies stay unmodified (the
  one fixture change is in that helper). The E2 case of `TestForkReparseRefusesTheWholeBatchFirst` builds its own service
  with the real `PrepareForkReparse`, on `setupChunkTestDB` plus an `AutoMigrate` of the three fork entities in that
  test only.

## 4. Tests

Every pin must fail under its mutation before it counts; the mutation table goes in the implementation report. Tiers
run through `build.sh` only.

### 4.1 Commands

- Unit (no tag): `bash build.sh --test ./internal/service/document/... ./internal/service/chunk/...
  ./internal/ingestion/forkrun/... ./internal/ingestion/service/... ./internal/visioncanonical/...
  ./internal/storage/... ./internal/server/config/...`.
- Integration (`integration` tag; real sidecar in the app image): `bash build.sh --test-integration
  ./internal/visioncanonical/...` for the admit pool through the real worker (as
  `forksettings/validate/validate_integration_test.go`).
- Manual (`manual` tag, local only, never CI): `bash build.sh --test-manual ./internal/ingestion/forkrun/...`.
- Sidecar tests in the lab container, as `test_canonical_plan.py` runs today (L20).

### 4.2 `internal/service/document` and `internal/service/chunk` (unit)

Fixture: `setupServiceTestDB`, a fork profile row, a COMPLETED document with counters, its COMPLETED
`ingestion_task`, one ledger `task` row, one `fork_object_inventory` row; the `forkrun.RunLocks`/`forkrun.Purgers`
fakes as in `TestFileAndFolderDeleteRemoveForkDocumentsUnderOneGuard` (`document_test.go:4564`); a fake
`forkrun.Admitters` that records its calls and whether the fake lease was held at each call; `fakeUploadStorage`
implementing `storage.ObjectSizer`.

| Pin | Asserts | Mutation that must fail it |
|---|---|---|
| `TestForkReparseRefusalLeavesTheDocumentUntouched` (E1 `Ingest{run:1, delete:true}`) | Verdict `refused: [visual_graph]` → `CodeDataError`; text names the document, wraps `ErrNotAdmitted`, names `visual_graph`. `purger.docs` empty; document row, KB counters, task (same id, COMPLETED), ledger and inventory rows byte-equal; no `CreateForDocuments`, no engine `DeleteChunks`; no lease held afterwards. | (a) remove the batch pre-check and the in-clear check; (c) treat a refusal as admitted |
| `TestStartParseRefusalUnderTheGuardPurgesNothing` (`StartParseDocuments(RerunWithDelete)`, no token: the in-clear check) | As above; the admitter was called while the fake lease was held. | (b) move the in-clear check after `Purge()`; (d) call it before `GuardForkDocuments` |
| `TestForkReparseAdmittedPurgesThenEnqueues` | Empty `refused` → order: guard → admit → purge(doc) → task deleted → enqueue. | skip the purge when admitted; enqueue before the clear |
| `TestForkReparseRefusesTheWholeBatchFirst` (E2 through `ChunkService.Parse` with the real `PrepareForkReparse`; and E1, two documents, the second refused) | Neither document purged, enqueued or changed; one `Admit` call carries both. | per-document admission only |
| `TestForkReparseHoldsOneGuardAcrossAdmissionAndClears` (#5) | The fake lock records: both leases taken once before the first `Admit`; no lease released or re-taken until the request returns; each clear's `GuardForkDocuments` reused them (no second acquire). A fake delivery attempted during the loop meets `ErrLeaseUnavailable`. | admit before taking the guard; drop `WithGuard` from the loop's context (each clear re-acquires and is refused by the held lease) |
| `TestForkReparseAdmissionDeadlineCoversEveryDataset` (#6) | `AdmitBudget` is a package `var` the test overrides (like `RunLocks`/`Purgers`), here 200 ms. Two fork datasets; the fake `Admit` records each call's context deadline and blocks 120 ms → both calls carry the same deadline, the second call sees it expire; the request fails with nothing changed; the guard is released. | a fresh deadline per dataset call |
| `TestForkReparseGuardOutlivesTheAdmissionDeadline` | Structural, no timing: the fake `Admit` captures its context and returns success; the test then cancels nothing itself but asserts that, after `PrepareForkReparse` returned (its deferred `cancel` of the admission context has run), the guard's lease contexts are not done and the loop's purge runs under them. | take the guard on the admission context |
| `TestForkReparseAdmissionFailureFailsClosed` | `Admit` returns an error (not a refusal) → `CodeExceptionError` (E1) / `CodeServerError` (E2), nothing purged. | treat an error as admitted |
| `TestForkReparseQueuedTaskSupersededOnlyAfterAdmission` (`ChunkService.Parse`) | A CREATED task plus a refusal → the task is still CREATED, same id. | move `SupersedeUnstartedTask` before the admission |
| `TestForkReparseRefusesACustomPipelineBeforeThePurge` (#3, request side) | A fork document with `pipeline_id = "canvas-1"` → `CodeDataError` containing "custom pipelines are refused"; zero `Admit` calls for it; nothing changed. | drop `refuseCustomPipeline` from `AdmitDocuments` |
| `TestForkReparseRefusesAMissingOrResizedSource` (#9) | Object absent → refusal naming the document; object present with a size ≠ `doc.Size` → refusal; size 0 or > 128 MiB → refusal; each with nothing changed. A storage without `ObjectSizer` → refusal "cannot report object size". | skip the stat; compare existence only |
| `TestUpstreamReparseNeverAdmits` | A dataset without a profile → zero `Admit` calls, empty guard, upstream order and messages. | call the admitter for every dataset |
| `TestDeleteOnlyIngestNeverAdmits` | `Ingest{run:0, delete:true}` on a fork document → zero `Admit` calls, purge happens. | pass a re-parse token on the delete-only path |
| `TestAdmissionTokenCoversOnlyItsDocuments` | A token for doc A does not admit doc B; B gets its own call under its own lease. | `Admits` returns true for any id |
| `TestSyncerModeRefusesForkReparseByDesign` (#2) | `Admitters` at its default → a changed-source `Upsert` with `auto_parse` on a fork document returns an error wrapping `ErrNotAdmitted` with "not configured"; §4.3's "changes nothing" assertions hold. | default `Admitters` to an admit-all fake |

### 4.3 `Upsert` pins (unit, `internal/service/document`; #1, the upstream defect, §2.5.3)

Each asserts through `DocumentService.Upsert`, with `fakeUploadStorage` and the ingestion-task fakes the document
tests use.

| Pin | Asserts | Mutation that must fail it |
|---|---|---|
| `TestSyncUpsertRefusedReparseChangesNothing` (fork) | Existing synced fork document (object B0, hash H0, COMPLETED task, ledger, output); `auto_parse`; fake verdict refuses → error wraps `ErrNotAdmitted`; row (`name`, `size`, `location` = B0's key, `content_hash` = H0) byte-equal; `ObjectExists(row.location)` true; no `/.staged/` key left; `purger.docs` empty; task unchanged. A second identical `Upsert` is not skipped: it calls the admitter again and ends in the same state (no staged keys accumulate). | publish before `StartParseDocuments` (v1 order); write the hash in the publish |
| `TestSyncUpsertBusyParseStartChangesNothing` (upstream defect; non-fork) | Existing synced upstream document with a RUNNING task → error; row unchanged; old object present; no staged key. Then the task turns COMPLETED and the same `Upsert` succeeds: row names the new object, hash = H1, task CREATED, the new object exists. | leave the removal armed after the publish write (the second step then names a deleted object); write the hash before `StartParseDocuments` (the second `Upsert` is skipped) |
| `TestSyncUpsertFailureAfterPublishKeepsTheSource` | An enqueue failure injected after the publish write → error; `ObjectExists(row.location)` true for the new key; `content_hash` ≠ H1; a second `Upsert` re-parses and commits. | disarm only at return (as today) |
| `TestSyncInsertFailureAfterPublishKeepsTheSource` | Insert path with an enqueue failure → the row exists, names an existing object, has no hash; the next `Upsert` takes the update path and enqueues with delete. | as above, insert path |
| `TestSyncInsertRollbackRemovesTheStagedObject` | `addFileFromKB` fails → row deleted (existing rollback) and the staged object removed (re-armed). | do not re-arm after the rollback |
| `TestSyncUpsertRetiresTheSupersededStagedObject` (§2.5.3) | A successful changed sync removes the previous staged key; keeps a non-staged previous key; keeps a key the linked file row still names (its write failed earlier); without `auto_parse`, keeps it while the document has a RUNNING task; a removal error is logged and `Upsert` still succeeds. | drop the file-row check; remove the RUNNING check; retire before the commit |
| `TestSyncDocumentUpsertRemovesStagedBlobWhenInsertFails`, `…WhenUpdateFails` (existing, `:944`, `:986`) | Unchanged. | — |

### 4.4a Document PATCH (unit, `internal/service/document`; E5, operator decision 2026-10-09)

Same fixture as §4.2 (fork profile, COMPLETED document with counters, metadata, ledger and inventory rows, fake
`Admitters`, `RunLocks`, `Purgers` and engine).

| Pin | Asserts | Mutation that must fail it |
|---|---|---|
| `TestForkPatchRefusedParserChangeChangesNothing` | PATCH `{chunk_method: "book", name: "renamed.pdf", meta_fields: {…}, parser_config: {…}}`; fake verdict refuses (`parser:book/DeepDOC`) → `CodeDataError` naming the document and the stage. Document row (name, `parser_id`, `pipeline_id`, `parser_config`, counters, progress, `run`) byte-equal; document metadata unchanged; `purger.docs` empty and no engine delete (points); objects and `fork_object_inventory` rows byte-equal; ledger rows unchanged; no lease held afterwards. | admit after `Purge()`; admit after the `meta_fields`/`name`/`parser_config` writes; treat a refusal as admitted |
| `TestForkPatchAdmitsTheWouldBeDocument` | The `Admit` input carries the new `parser_id`, the new `pipeline_id` and the new name, and the profile/`fork_document_config` configuration, not the stored values or the PATCH's document-row `parser_config`. The admitter was called while the fake lease was held. | pass the stored document; admit before taking the guard |
| `TestForkPatchRefusesACustomPipelineBeforeAnyWrite` | PATCH `{parse_type: pipeline, pipeline_id: "canvas-1"}` → `CodeDataError` containing "custom pipelines are refused"; nothing written, nothing purged. | drop `refuseCustomPipeline` from `AdmitDocuments` |
| `TestForkPatchAdmittedPurgesThenResets` | Empty `refused` → order: guard → admit → writes → purge → reset, as today; the response is today's. | skip the purge when admitted |
| `TestForkPatchWithoutResetNeverAdmits` | Name-only and metadata-only PATCHes on a fork document, and a parser PATCH on a non-fork dataset → zero `Admit` calls; today's behaviour. | admit on every PATCH |

### 4.4 `internal/ingestion/forkrun` and `internal/ingestion/service` (unit)

| Pin | Asserts | Mutation |
|---|---|---|
| `TestRunnerPurgesAPriorRunOnlyAfterAdmission` (replaces `TestRunnerPurgesAPriorRunFirst`, `runner_test.go:395`) | Prior ledger + refused plan → 0 purges, `ErrNotAdmitted`. Prior ledger + vision model error → 0 purges. Prior ledger + admitted → exactly 1 purge, before `CreateLedger`. Fresh document → 0. | restore the purge before `Plan` |
| `TestRunnerFailsWithTheForksMessageWhenItPlansNoTask` (kept, `:311`; comment reworded) | Zero ranges + prior ledger → purged, then `ErrNothingToParse`. | return the zero-range error before the purge |
| `TestRunnerRefusesAKeyedEmbeddingModelBeforeTheLedger` | `EmbeddingConfig` error → no ledger row, no purge. | leave `EmbeddingConfig` after `CreateLedger` |
| `TestRunnerRefusesACustomPipelineFirst` (#3) | `in.Doc.PipelineID = " canvas-1 "` → error wraps `ErrNotAdmitted`, contains "custom pipelines are refused"; `Plan` not called; no purge. Whitespace-only → not refused. | drop the call from `Run`; skip the trim |
| `TestDefaultRunDocumentTaskRoutesForkProfileDatasets` / the existing pipeline pin (`fork_document_test.go:123-129`) | Unchanged assertions (`sidecar.planned` stays 1) with `runForkDocument`'s copy deleted. | drop the `Run`-side call (the pin must fail once the copy is gone) |
| `TestAdmissionRequestMatchesThePlanRequest` | For one `Input`, with and without `fork_document_config`, the admit request's `doc`, `kb_parser_config` and `chunking_config` JSON equal `planRequest`'s. | drop the `fork_document_config` override in one builder |
| `TestAdmitModelsIsSharedByRunAndRequest` (#7) | The same fake `Models` failures refuse in `AdmitDocuments` and in `Run` (ranges > 0) with the same text. With zero ranges, `Run` does not call `admitModels` (purges, then `ErrNothingToParse`) while `AdmitDocuments` refuses: the recorded deviation, asserted both ways. | skip `admitModels` on the request side; call it in `Run` before the zero-range check |
| `TestAdmissionsDefaultIsNotConfigured` | The default hook returns `ErrAdmissionNotConfigured`, which wraps `ErrNotAdmitted`. | default to nil |

### 4.5 `internal/visioncanonical`, `internal/storage`, `internal/server/config` (unit)

- `TestCheckAdmitResult`: one verdict per requested id, in order; unique `refused`; `vision` ⇔ `vision_settings`
  with exactly the four keys, absent when refused; unknown fields refused. Mutations: accept a missing or extra
  verdict; accept `vision_settings` with a fifth key.
- `TestAdmitContract`: frame, protocol and name; `worker.Config.validate` accepts it.
- `TestObjectSizeMemoryStorage` (and each backend's unit where a fake client exists): size and existence.
  Mutation: report `exists` from a non-nil error.
- `TestParseForkAdmitConfig`: defaults, `workers = 0` = not configured, invalid values fail start-up (as `query`).

### 4.6 Sidecar tests (lab container)

- `AdmitModeTests` (`test_canonical_admit.py`): over the predicate corpus (every predicate incl.
  `figure_description`, vision refusals, `visual_graph`), the admit worker's `refused`, `vision`, `vision_settings`
  and `toc` equal `plan()`'s for the same inputs. Mutations: skip `vision_admission`; drop `toc_requested`.
- Shared validation (#8): the admit reader and `read_plan_request` refuse the same `doc_type`, `doc_parser`,
  `doc_config`, `doc_location`, `kb_config`, `chunking_*` shapes and the same names (`/`, `\`, NUL, control
  characters, > 255 bytes, `.`, `..`). Mutation: give admit mode its own copy without the name rule.
- Reader fails closed: a `source` key, unknown keys, mixed datasets, duplicate ids, more than `MAX_ADMIT_DOCUMENTS`
  → `BoundaryError`.
- Under `isolate("admit")`, an admission that touches SQL raises `SideEffectDenied`; `admit` is in
  `LONG_LIVED_MODES`; the ready frame carries `import_seconds` and `rss_bytes`.

### 4.7 Integration, manual, build and acceptance

- Integration: `TestAdmitPoolThroughTheRealWorker` (`integration` tag, `internal/visioncanonical`): Go's admit request
  for the 30-page PDF fixture's document row with `visual_graph_enabled` true and false, through the real pool, equals
  the plan's `refused`.
- Manual: `TestManualAdmitThroughTheRealSidecar` (`manual` tag, beside `forkrun/plan_manual_test.go`) also records
  the warm admission call time on that fixture for the report.
- Build: `bash build.sh --go`; check the Linux linker is LLD 20 (AGENTS.md); then the resulting binary's
  `--api --help`, `--ingestor --help` and **`--syncer --help`** (`cmd/ragflow_server.go` changes for API mode and the
  syncer's unchanged default hook).
- Lab acceptance (writes to the lab; after the operator's go): lab config gains `fork_sidecar.admit` (workers 1) and
  the lab app is rebuilt. (1) Re-parse with delete one document of a lab fork dataset whose profile has
  `visual_graph_enabled: true` (a copied TCM document once labdata runs, or a lab-native one): expect `CodeDataError`
  naming `visual_graph`; before and after, the document row, the Qdrant point counts (text and vision, by `doc_id`),
  the inventory rows and the MinIO object count are equal. (2) Re-parse an admitted document: purged and re-indexed as
  today. (3) The api log shows one `canonical-admit: ready` line with its import time and RSS. E3 is not accepted in
  the lab (no syncer, §2.6); its pins are the unit pins of §4.2–4.3.

## 5. Records

All in the same commit as the code (records ship with the change). L31 stays reserved for Gate F
(`gate_q1_plan_v2_2.md:8`, `gate_f_plan_v2_1.md:4`); this slice takes **L32**.

### 5.1 Rebase invariants (`docs/develop/go_lab_rebase_prompt.md`)

**New L32 — A re-parse is admitted before anything is purged; a connector sync publishes only after its parse start
passed the clear (2026-10-09).**
- Every upstream path that re-parses a fork-profile document with delete decides the admission first: the
  `fork-admit.v1` worker (the fork's `admission()` and `toc_requested()`, the functions plan mode calls, on a
  long-lived `forkquery/worker` pool in the API) plus the Go checks `refuseCustomPipeline`, `admitModels` and the
  source stat. It runs after upstream's RUNNING/STOPPING refusal and before the guard purges or any task, counter or
  chunk changes.
- Batch routes (E1 `Ingest` with delete, E2 `ChunkService.Parse`) take one guard for all their fork documents
  (`GuardDocumentsByID`) **before** admitting, admit every document under it within one absolute deadline, and pass
  the guard to the loop with `WithGuard`; each clear reuses its leases. A refusal answers `CodeDataError`, names each
  document and its reasons, and changes nothing. Cost: documents queued early in the loop start one redelivery
  interval after the request returns. The connector sync (E3) and any caller without a token admit per document in
  the clear, under the clear's own lease.
- The runner refuses a custom pipeline first, and purges a prior run only after its own plan admitted the document and
  its models resolved (and before the zero-range "Nothing to parse" end, as the fork does).
- `Upsert`: the staged object is removed exactly when no row names it; the row's source fields are published inside
  the parse start, after the clear and before the enqueue; `content_hash` is written last; a replaced staged object is
  retired after the commit when nothing names it. A refused or failed sync changes nothing, or leaves a row whose
  source exists and whose hash differs, so the next sync retries.
- A document PATCH that resets the parser (E5) admits the would-be document (new parser, pipeline and name; the
  configuration the run would use) under its guard before any field is written; a refusal changes nothing (operator
  decision 2026-10-09).
- Delete-only paths never admit. Non-fork datasets never reach the worker.
- Open deviations (recorded, not fixed):
  - the verdict-to-run window: profile, `fork_document_config`, parser and `pipeline_id` (PATCH), the document name
    (rename, no guard), tenant model settings and model rows can change between request and run; Gate F fences are
    not landed and cover vision keys only;
  - run-only refusals after an admitted request: chat key file, LLM cache, vision range cap, lost lease, sidecar
    failures, a source changed after the stat, `queue_tasks` failures on malformed `task_page_size`/`pages`;
  - model checks at the request are stricter than the run's (zero ranges) and than the fork's order (it deletes, then
    fails on the model);
  - whole-batch refusal, where both fork routes delete the documents before the failing one (`/documents/ingest`
    stops with `DATA_ERROR`, `/documents/parse` continues and reports);
  - syncer mode refuses a changed-source re-parse in fork-profile datasets by design (no syncer service; §2.6);
  - E4 visibility window: on a retry or redelivery, counts read 0 while the prior run's points stay searchable until
    the plan and model checks end.
- Anchors: `forkrun/admit.go`, `forkrun/runner.go` `Run`, `visioncanonical/admit.go`, `canonical_admit.py`,
  `canonical_plan.py` shared checks, `canonical.py` `check_source_name`, `canonical_bootstrap.py` `LONG_LIVED_MODES`,
  `document_reparse.go` `PrepareForkReparse`, `document_dataset_update.go` `UpdateDatasetDocument`, `document_parse.go` `clearDocumentParseResults`/`StartParseDocuments`,
  `document_ingest.go` `Ingest`, `chunk.go` `Parse`, `sync_document.go` `Upsert`, `storage` `ObjectSizer`,
  `fork_sidecar_config.go` `admit`, `cmd/ragflow_server.go` `runAPI`/`runSyncer`.
- Pins: §4 names, each mutation-checked.

**L19:** after "A refusal fails the task, and the message names the stages." add: "At a re-parse with delete the same
verdict, plus the Go custom-pipeline, model and source checks, is taken before anything is purged and answered to the
request (L32). The custom-pipeline refusal lives in `forkrun` (`refuseCustomPipeline`), called by `Runner.Run` and by
the request's admission." In the anchors, `fork_document.go` loses the pipeline check.

**L20:** replace "A fork run purges any prior fork output of the document before planning (L23), so
`reuse_prev_task_chunks` is unreachable." with: "A fork run purges any prior fork output after its plan admitted the
document and its models resolved, and before writing its ledger (L23, L32). `reuse_prev_task_chunks` is unreachable
because the recorder's `get_tasks` returns `None`. On a retry or redelivery the prior run's points stay searchable
while the counts read 0 (L16), until the plan and model checks end (at most `PlanBudget`)."

**L23:** "Every fork run starts with this purge when a prior run left ledger rows" becomes "Every fork run whose plan
admitted the document purges a prior run's ledger rows before writing its own (the visibility window is in L20)"; pin
rename `TestRunnerPurgesAPriorRunOnlyAfterAdmission`. In the list of rerun paths, `clearDocumentParseResults` (rerun
with delete) gains "after the re-parse is admitted (L32)", and `UpdateDatasetDocument` gains "after the would-be
document is admitted, before any field is persisted (L32)".

**L24 (#5, #11):**
- Run side, lost-lease bullet: "makes the next owner's pre-run purge (or the sweep) remove the attempt's points"
  becomes "makes the next owner's purge, after its plan admitted the document (or the sweep), remove the attempt's
  points".
- Purge side, `clearDocumentParseResults` bullet: "… take the guard before they touch the ingestion task. At a
  re-parse, the admission runs under a held lease before `Purge`: the batch guard of `Ingest`/`ChunkService.Parse`,
  taken before the admission and passed down with `WithGuard`, or the clear's own guard for a caller without a token
  (the connector sync). A refusal releases the lease with nothing changed."
- Dataset-document update bullet: "takes the guard before it persists any field, and purges just before
  `resetDocumentForReparse`" becomes "takes the guard before it persists any field, admits the would-be document
  under it (L32), and only then writes, purges and resets; a refusal releases the lease with nothing written".
- Add `Ingest` (with delete) and `ChunkService.Parse` to the `GuardDocumentsByID` + `WithGuard` users beside file and
  folder delete.

**`vision_sidecar/ADMIT.md`** (new, beside `QUERY.md`/`VALIDATE.md`): frames, fields, bounds, the shared checks, the
isolation, the verdict shape. **`CANONICAL.md`**: one line under "Plan mode `fork-plan.v1`" (`:179`) that the same
predicates are served by the admit worker and that the doc/chunking/name checks are shared.

### 5.2 Ledger (`docs/develop/go_migration_execution.md`)

New checkpoint with the 2026-10-09 checkpoints (ledger lines 133 and 162), not under the stale "Latest checkpoint —
October 3" header:
"**Checkpoint 2026-10-09 — plan-before-purge slice planned (v2).** A re-parse with delete of a fork-profile document
purged its output before the sidecar plan could refuse it (labdata report §7.1, `review_labdata.md`), and the connector
sync removed a staged source the row still named after any failed parse start (upstream). Plan
`audits/go_query_seam_20261008/plan_before_purge_plan_v2.md` (review of v1: `review_plan_before_purge.md`): batch guard,
then admission (`fork-admit.v1` on the worker pool + Go pipeline, model and source checks) before the purge on every
re-parse path and before a parser-changing document PATCH writes anything (operator decision); the runner purges a
prior run only after its plan admits; the sync publishes inside the parse start and commits its hash last; L32. Until it lands: do not re-parse copied TCM documents (labdata report §7.1)."
Deferred-refusal list: add "connector sync of a changed source into a fork-profile dataset (refused in syncer mode
until a syncer service with the sidecar mounts exists; L32)".

On landing, the labdata records follow: `lab_test_data_import_plan_v2_1.md` G8's "refused before any purge" becomes
true; a line in labdata report §7.1 and in the ledger that the step-2 backup is no longer the only recovery.

### 5.3 Deviations and fork defects

- **Lab deviation (L32):** the fork has no stage refusals, hence no refusal-before-delete step. The lab's refusals sit
  in the fork's precondition slot (`document_api.py:1594-1599`, `:1739-1746`).
- **Batch semantics (L32, both routes, #13):** `/documents/ingest` returns `DATA_ERROR` at the first failing document
  after the earlier ones were deleted and queued; `/datasets/<id>/documents/parse` reports the failing document and
  continues. The lab refuses the whole batch before any change (operator default, §6 Q2).
- **Model checks (L32, #7):** the request refuses an unresolvable vision, chat or embedding model before the purge,
  also for a document that would plan zero ranges; the fork deletes first and fails at execution.
- **Order of `/documents/parse` (#13):** it deletes indexes and tasks before `update_by_id` (`:1757-1759`),
  `_run_sync` updates first (`:1633-1636`). No consequence for the lab (the lab's clear has one order); recorded so
  the fork comparison is exact.
- **Fork defect: none recorded** (operator default, §6 Q6). One observation, not verified by execution and not filed:
  in both fork routes the deletes run before `DocumentService.run` → `queue_tasks` (`document_service.py:2067`). If
  `queue_tasks` raises, the document is left with no chunks or tasks and `run = RUNNING`; a re-parse is refused until
  a stop (`:1600-1621` recovers it). A failure mode with a recovery path, not a refusal.

## 6. Open questions — operator defaults

The review's recommendations are the plan's defaults. Each is **operator default — reversible**: the plan proceeds on
it, and the operator may change it before step 1 (or later, with the named cost).

1. **Verdict path — operator default — reversible.** Admission-only verdict (`admission()` + `toc_requested()`, no
   source) on a long-lived worker kind of `forkquery/worker` (§2.2, option A), plus the Go storage stat (§2.1.4).
   Option B only if step 0 shows the cold start is negligible (rule in §7 step 0). A full-plan preflight (option C)
   is not taken: it brings back source reads into the API. Reversal cost: the Go `Admitter` interface is the seam;
   swapping the pool for one-shot processes changes `PoolAdmitter` and the wiring only.
2. **Batch semantics — operator default — reversible.** Whole-batch refusal: no document of the request changes when
   any is refused. Upstream Go already refuses whole requests for its own preconditions (`Ingest`'s first pass,
   `AssertIngestionTasksTerminal`). Recorded as a deviation from both fork routes (§5.3). Reversal: start the admitted
   documents and report the refused ones, like the fork's `/documents/parse`; the guard and token already cover that.
3. **Verdict-to-run window — operator default — reversible.** Record the window now (§2.8, L32). Gate F-f's
   active-document fence covers every key `admission()` reads, plus `pipeline_id` and the document name (rename), and
   reuses `AdmitDocuments`. The in-request part is closed now by the batch guard (§2.3).
4. **Document PATCH (E5) — operator decision 2026-10-09 ("use best practices": validate before mutating, in this
   slice).** The PATCH computes the would-be document, runs the same admission (`AdmitDocuments`: the fork's
   predicates, `refuseCustomPipeline`, `admitModels`, the source stat) under its own guard before any write; a
   refusal changes nothing; an admitted PATCH behaves as today (§2.9). Not a reversible default. Gate F-e, when it
   makes the PATCH write the fork configuration, feeds the would-be configuration into the same call.
5. **Connector sync (E3) — operator default — reversible.** Keep the old output on a refused sync. With §2.5 that is
   now "nothing changes, the next sync retries" (old output under the old source), and syncer mode refuses by design
   (§2.6). Reversal ("purge anyway because the source changed") would need a separate, explicit purge-without-parse
   path; not planned.
6. **Fork observation (§5.3) — operator default — reversible.** Leave it unfiled: a failure mode with a stop/recovery
   path, not a refusal. File only after a reproduction of the post-exception state.
7. **New — superseded sync objects (§2.5.3) — operator default — reversible.** Fix the upstream leak in this slice,
   as its own step and pin, because R2's retries would otherwise add orphans and the standing rule is that a found bug
   gets fixed. Reversal: drop step 3b; the leak then stays as upstream has it and is recorded in L32.

## 7. Order of work

0. **Measure (step 0), before any code.** In the app image, as `measurements.md` M1 ran: `docker run --rm --network
   none ragflow-go-lab-app:local` with the api service's read-only mounts (`/sidecar`, `/lab-python`, the
   site-packages bind, `/lab-assets` and its three sub-binds, `/lab-hf`), entrypoint `/lab-python/bin/python3 -B`.
   This reads the lab's bind sources and writes nothing to the lab stack or its data. The probe
   `admit_probe.py` (in this audit directory, shaped like `startup_probe.py`) records, per run:
   - `t_isolate`: `canonical_bootstrap.isolate("plan")` (the closest existing mode; `admit` does not exist yet);
   - `t_load`: `load_plan_modules()` (`canonical_bootstrap.py:465-484`: ORM denial, `lab_imports.activate`, the
     `PLAN_MODULES` imports); cold start = `t_isolate + t_load`;
   - RSS after load: `VmRSS` from `/proc/self/status` and `ru_maxrss`;
   - warm admission: `admission()` + `toc_requested()` over the 25 lab fork documents' admission inputs (exported
     beforehand by a read-only SELECT of `document`, `fork_dataset_profile`, `fork_document_config` and `tenant`
     into a JSON file passed as a bind) and over `test_canonical_plan.py`'s predicate corpus: median and max wall per
     document, and RSS after all calls;
   - `executed()` (the processes started).
   Two runs; record table M4 in `measurements.md`. **Rule:** option B (one process per request) only if, in both
   runs, cold start ≤ 0.5 s and max RSS ≤ 256 MiB; otherwise option A. (M1 measured 3.1 s for `isolate` +
   `activate` in index mode, so A is expected.) **Sizing from M4:** `fork_sidecar.admit.max_rss_bytes` = 1.5 × max
   RSS after the calls, rounded up to 64 MiB; `startup_budget` = max(30 s, 3 × cold start); one call's `timeout` =
   max(10 s, 20 × max per-document wall × documents per frame); `AdmitBudget` = 60 s unless a 256-document frame's
   measured time exceeds 10 s, then the frame size shrinks. Memory: `query.workers` × the query worker's RSS (M1,
   1.5 GiB) + `admit.workers` × M4's RSS + the Go process must fit the api container's 12 GiB; record the sum.
1. Sidecar: shared checks in `canonical_plan.py`/`canonical.py`; `canonical_admit.py`; `admit` in
   `LONG_LIVED_MODES`; `ADMIT.md`; §4.6 tests in the lab container. `visioncanonical/admit.go` + §4.5 pins; the
   integration test (§4.7).
2. `storage.ObjectSizer` on the five backends + pins; `fork_sidecar.admit` config + pin.
3. `forkrun`: `refuseCustomPipeline` (and delete `runForkDocument`'s copy), shared request builders, `admitModels`,
   `Admitters`, `AdmitDocuments`, `PoolAdmitter`, `Guard.Holds`, runner reorder; §4.4 pins.
   3a. `service/document`: `StartParseOptions.Admission`/`Publish`, the clear's check, `PrepareForkReparse`, `Ingest`,
   the `UpdateDatasetDocument` reorder and admission (§2.9) with §4.4a pins;
   `service/chunk`: `prepareForkReparseFunc`; §4.2 pins; existing suites unchanged (§3).
   3b. `Upsert` order (§2.5.2) and the superseded-object retirement (§2.5.3, Q7); §4.3 pins.
4. `cmd/ragflow_server.go`: admit pool and `Admitters` in `runAPI`; `runSyncer` unchanged (default hook, §2.6);
   `ingestion/service.NewForkModels`. `bash build.sh --go`, LLD 20 check, `--api --help`, `--ingestor --help`,
   `--syncer --help`.
5. Mutation table; review by gpt-6.1-sol (`codex-code-reviewer`) on this plan before step 1, and on the diff.
6. Records (§5) in the same commit as the code; lab acceptance (§4.7) after the operator's go.

Merge order: Gate F-e also changes `Ingest` (`apply_kb`), the document PATCH path (F19 order) and the reset (F-g), and
Gate F reserves L31. Whichever slice lands second rebases onto the other's `Ingest`, `StartParseOptions` and
`clearDocumentParseResults` changes. When F-e wires `apply_kb`, it applies before `PrepareForkReparse` so the verdict
sees the configuration the run will use (§2.8). Gate F-f's fences reuse `AdmitDocuments` (§6 Q3). This slice reorders
`UpdateDatasetDocument` (§2.9); F-e's PATCH order (F19) rebases onto it, keeps the admission ahead of every write, and
passes the configuration it will write as the admission's would-be configuration (§6 Q4).
