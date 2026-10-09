# Plan-before-purge — plan v1 (2026-10-09)

Slice: a re-parse of a fork-profile document decides the fork admission (the sidecar plan's refusals) **before**
anything is purged. A refused re-parse answers the refusal and leaves the document, its points, its objects and its
rows as they were. Branch `spike/go-qdrant-rc1` at `ffb2ae6a2`. No code was changed for this plan.

Sources: `labdata_implementation_report.md` §7.1, `review_labdata.md` ("Report open questions checked", §7.1),
`review_lab_test_data_import_plan_v2.md` G1/G8, rebase invariants L16, L19, L20, L23, L24 and L30
(`docs/develop/go_lab_rebase_prompt.md`), the fork at `/home/jo/rf/ragflow_p1` (read only).

## 1. Current call order (verified at `ffb2ae6a2`)

"Purge" below is everything that removes a fork-profile document's output: `forkGuard.Purge()` →
`EnginePurger.PurgeDocument` (objects incl. inventory, text rows, metadata, ledger and inventory rows, L23), plus the
upstream steps of `clearDocumentParseResults` that follow it (task supersede and delete, counter release, engine
deletes of generated and source chunks, chunk images). "Refusal" is the sidecar plan's `refused` list
(`canonical_plan.py` `admission()`, `:351-417`; visual graph at `:394-395`) turned into `ErrNotAdmitted`
(`runner.go:245-246`), plus the runner's other pre-ledger refusals (vision model `:260`, chat model and key `:267`).

| # | Entry | Order today (file:line) | Purge before refusal? |
|---|---|---|---|
| E1 | UI re-parse: `POST /api/v1/documents/ingest` `{run: 1, delete: true}` (`web/src/utils/api.ts:278`, route `router.go:324`) | `DocumentHandler.Ingest` `handler/document.go:1458` → `DocumentService.Ingest` `document_ingest.go:35`: validate all docs `:58-71`, skip active tasks `:88-99` → loop per doc `StartParseDocuments` `:112` → storage address `document_parse.go:85` → `lockDocumentParse` `:88` → `clearDocumentParseResults` `:91-92` → RUNNING/STOPPING refusal `:145` → `GuardForkDocuments` `:151` → **`forkGuard.Purge()` `:156`** → supersede queued task `:161` → `DeleteIfTerminal` `:178` → counters `:185` → engine deletes `:205-211` → `IngestDocuments` `:97` (task CREATED, published). Ingestor: lease `ingestion_service.go:554` → `PrepareValidatedRun` `:570` (`resetDocumentForRun`, L16, `ingestion_task_service.go:315`) → fork branch `:1213` → `runForkDocument` `fork_document.go:195` → `Runner.Run` `runner.go:187` → `Sidecar.Plan` `:241` → **refusal `:245-246`** | **Yes — the defect.** A refused document has no points, objects, ledger or counters left; its task ends FAILED with the stage names. Batch: docs before the refused one in the loop are purged and queued (admitted ones run; a later refused one is also purged). |
| E2 | API re-parse: `POST /api/v1/datasets/:id/chunks` (`router.go:423`) | `ChunkHandler.Parse` `handler/chunk.go:204` → `ChunkService.Parse` `chunk.go:741` → batch `AssertIngestionTasksTerminal` `:777` → loop `startParse(..., RerunWithDelete: true)` `:789` → same chain as E1 from `document_parse.go:85` | **Yes**, same as E1. The batch pre-check covers only RUNNING/STOPPING. |
| E3 | Connector sync of a changed source with `auto_parse` | `afterSyncDocumentUpsert` `sync_document.go:188` → `StartParseDocuments(..., RerunWithDelete: rerun)` `:199` (rerun = true from the update path `:168`) → same chain | **Yes** in code. The new source is already stored (`publishSyncDocument` `:160`, `updateSyncDocumentFile` `:164`) before the purge. Lab: 0 connectors at all, 0 bound to fork datasets (SELECT, 2026-10-09). |
| E4 | Ingestor retry and redelivery: `POST /api/v1/datasets/:id/documents/parse` (`router.go:425`), `Ingest` with `delete: false`, NATS redelivery of a RUNNING task after a lost lease | `StartIngestionTask` `handler/document.go:1618` → `CreateForDocuments` `ingestion_task_service.go:106` → `createAndEnqueueWithKBCache` `:597`: COMPLETED → error `:639-640` (never re-run without delete); FAILED/STOPPED → CREATED `:613-638`. Run: `Runner.Run` → `Store.Ledger` `runner.go:204` → **`PurgeDocument` `:209`** when a prior run left ledger rows → `SourceBytes` `:214` → `Plan` `:241` → **refusal `:245`** | **Yes, the runner's own order** (L20: "purges any prior fork output … before planning"). Lower harm: the prior output belongs to a FAILED/STOPPED or interrupted run, which the sweep (`fork_document.go:296-359`, FAILED/STOPPED + ledger) purges anyway. |
| E5 | Document PATCH changing the parser: `PATCH /api/v1/datasets/:id/documents/:doc` with `parse_type` or `chunk_method` (`router.go:415`) | `UpdateDatasetDocument` `document_dataset_update.go:190` → guard `:217` → … → **`forkGuard.Purge()` `:309`** → `resetDocumentForReparse` `:312` (progress 0, parser id). No parse is queued and no plan runs. | Purge with no plan at all. This is the fork's reset on a chunk-method change, not a re-parse. A later re-parse of the reset document (E1/E2) is refused on an already-empty document. Owned by Gate F (F-e PATCH order, F-g reset); see §6 Q4. |
| E6 | Connector rebuild `POST …/connectors/:id/rebuild` (`router.go:655`) | `RebuildConnector` `connector.go:1060` → `deleteConnectorDocumentChunks` `:1107` → guard + **Purge** `:1250-1254` → `connectorDAO.RebuildConnector` deletes the document rows `:1113` → re-sync creates new documents | Out of scope: the documents are deleted and re-created from the source; no plan decides on the old rows. |
| — | Delete-only ingest (`Ingest` with `run != 1`, `delete: true`, `document_ingest.go:155`); document, dataset, file, folder and user delete (L24 guard sites) | guard → purge → row removal | Out of scope: intentional removals, no plan follows. They must stay exactly as they are. |

There is no dataset-level "re-parse all" in upstream Go. `router.go` has no rerun or reparse route. Outside
`service/document`, `chunk.go` and `ingestion_task_service.go`, the only callers of `StartParseDocuments`,
`IngestDocuments`, `CreateForDocuments` or `clearDocumentParseResults` are the handlers named above (grep,
2026-10-09). The UI re-parses a selection through E1.

The sweep (`sweepForkPurges`, `fork_document.go:314`) is not an entry of its own, but it constrains the fix: it purges
every fork document with ledger rows whose ingestion task is FAILED or STOPPED, with no notion of which run wrote the
ledger. Any design that lets a refused re-parse end as a FAILED task while the previous run's ledger rows remain
loses that output within 30 s.

### 1.1 The fork's order (production source, read only, `ragflow_p1` at `84dca6173`)

Both fork re-parse routes check their preconditions first and delete afterwards:
- `/documents/ingest` `_run_sync` (`api/apps/restful_apis/document_api.py:1569`): "prior parse is still active or
  awaiting cleanup" refusal `:1594-1599` → `clear_chunk_num_when_rerun` `:1625` → `update_by_id` `:1633` →
  `_delete_document_indexes_for_reparse` (text rows, vision points, metadata; `:87-102`) `:1635` → task rows deleted
  `:1636` → `DocumentService.run` `:1648` → `queue_tasks` (`document_service.py:2067`).
- `/datasets/<id>/documents/parse` (`:1656`): the same precondition `:1739-1746` (per document, collected as an
  error, the loop continues), then `:1752-1762` in the same order.

The fork has no stage admission: every stage the lab refuses (visual graph, RAPTOR, structure compile, enrichment,
LLM extras, parent chunks, other parsers) runs in production. So the fork does not have this defect; the defect exists
because the lab added refusals (L19) after the point where the fork's deletes happen. The fork's own rule is "every
refusal before the delete", and the lab's refusals belong there too. Mirroring the fork means moving the lab's
admission next to the fork's precondition check. No fork defect is recorded for it (§5.3 has one weaker observation,
not filed).

## 2. The fix

### 2.1 What decides: one verdict, the fork's own predicates

The refusal is `admission(request, fork)` (`canonical_plan.py:351-417`). It reads only the request's `doc` (`type`,
`name`, `parser_id`, `parser_config`), `kb_parser_config` and `chunking_config.img2txt_id`, and the fork modules'
predicate functions. It does not read the source bytes and does not depend on `queue_tasks`, which `plan()` runs first
(`:420-428`) only to compute the ranges. `queue_tasks` and `admission` take deep copies (`:426`, `:357`), so the
verdict is the same whether or not `queue_tasks` ran first.

Is the plan side-effect free? Yes, by construction: `load_plan_modules` replaces `peewee.Database.connect` and
`execute_sql` with a denial before any fork import (`canonical_bootstrap.py:465-472`); `PlanRecorder.install` captures
every `queue_tasks` write (`canonical_plan.py:120-240`: document updates, task inserts, Redis seeds, queue messages);
`DeniedDocStore` refuses chunk deletes; `SourceStorage` serves only the plan's own source. Is it cheap? Not measured.
It reads the whole source (up to 128 MiB, base64 in the request), starts one Python process, imports the fork's plan
modules and counts PDF pages. Its budget is 170 s (`sidecar.go:41`), and the API's write timeout is 180 s (ledger,
Q1-d3 review). A batch of N documents would run N plans one after another.

Options:

| | Decision path | For | Against |
|---|---|---|---|
| **D1 (recommended)** | New sidecar mode `fork-admit.v1` in `canonical_plan.py`: a batch of documents, one process, no source. For each document it returns `admission()` and `toc_requested()`, the same two functions `plan()` calls, under the same module load and ORM denial. | One decision function shared with the run. Cheap: no source, no `queue_tasks`, one process per request. | New protocol surface: Python mode, Go caller with strict result validation, tests on both sides. |
| D2 | Reuse `fork-plan.v1` per document from the API. | No new protocol. Also catches a missing or resized source before the purge. | Reads each source into the API (memory shared with the query workers, 12 GiB cgroup). N × plan time in one request, against the 180 s write timeout. |
| D3 (rejected) | Port the predicates to Go. | No Python call. | A second implementation of the fork's predicates. L19 requires the fork's own predicates, so the two would drift. |
| D4 (rejected) | No request-time check: move the request's purge into the runner, after its plan. | One place. | (1) A refused run ends FAILED with the previous run's ledger rows still present, and the sweep (`fork_document.go:296-359`) purges them within 30 s. (2) `resetDocumentForRun` (L16) zeroes the counts before the runner is reached, so the document shows 0 chunks while its points stay searchable. (3) The request cannot answer the refusal. |

Step 0 of the implementation measures D1 and D2 (wall time and RSS, in the app image, on a 30-page PDF and on the
largest lab PDF). D1 stays the default unless D2's per-document wall time is small enough that a 50-document batch
fits well inside the write timeout. Then D2 removes the protocol work, and the plan records that choice.

Model checks: the runner refuses three more things before its ledger, and they are decidable from the database alone:
the vision model (`visionRun`, `runner.go:376-395`), the chat model (`chatRun`, `:399-418`) and the embedding model
(`EmbeddingConfig`, today `:281`, *after* `CreateLedger`). These go into one Go function, `admitModels(ctx, tenant,
kb, verdict)`, that both the request and the run call. Copied production datasets carry production model refs, so an
unresolvable ref is a realistic refusal after the purge (reasoned, not observed). Two checks are about the
ingestor's environment and stay run-only: the chat key file (`requireChatKey`, `:425-438`; the API must not mount the
key) and the LLM cache. The vision range cap (`MaxVisionRangePages` = 65,536 pages) needs ranges and also stays
run-only.

### 2.2 Request side (E1, E2, E3)

New in `internal/ingestion/forkrun` (`admit.go`):
- `type Admitter interface { Admit(ctx, []AdmitInput) ([]Verdict, error) }`, with `ProcessSidecar.Admit` calling
  `visioncanonical.CallAdmit` (new, strict result: one verdict per requested document, ids equal and in order,
  `refused` unique, `vision` ⇔ `vision_settings`, as `plan.go` validates the plan).
- `var Admitters func() (*Admissions, error)`, a hook like `Purgers` (`purge.go:250`) that tests replace. It returns
  a composite: the sidecar `Admitter`, the `Store` (profile, `fork_document_config`, read through `SQLStore`), the
  `Models`, and `ChatMode`/`ChatStubURL` for `admitModels`. Request-side loads: the tenant row (`img2txt_id`,
  `llm_id`, `asr_id` for `chunking_config`) is read once per dataset.
- Wiring and the import graph. `forkModels` (`fork_document.go:124-177`) is unexported in `ingestion/service`, and
  its `EmbeddingConfig` uses `service.NewModelSolver`. `forkrun` cannot import `internal/service`, because
  `internal/service/connector.go` imports `forkrun`. `service/document` cannot import `ingestion/service`, which
  imports it. So `ingestion/service` exports a constructor (`NewForkModels`), and API mode sets `forkrun.Admitters`
  in `cmd/ragflow_server.go` beside `startForkRetrieval`. `cmd` already imports `ingestion/service`
  (`ragflow_server.go:41`). The ingestor's `newForkRunner` uses the same constructor. With no `fork_sidecar`, the
  hook answers an error, so a fork-profile re-parse is refused by name instead of purging.
- No image or compose change: the api service already mounts `/sidecar`, `/lab-python` and `/lab-assets` (compose
  `x-app`) and already runs Python children (the Q1-d3 query workers). It reads `fork_sidecar` from the shared
  `service_conf` yaml.
- Budget and concurrency in the API: an admission deadline of `AdmitBudget` (set from step 0, well under the 180 s
  write timeout) bounded by the request context; a process-wide semaphore of N concurrent admission processes
  (default 2; the api container has `pids_limit: 512` and 12 GiB shared with query workers at 1.5–1.8 GiB each).
  Contention waits within the request context. A timeout, contention past the deadline or any sidecar failure
  fails closed: the re-parse is refused with the error and nothing is changed.
- One request builder for both modes: factor `planRequest`'s `doc`/`chunking` maps (`runner.go:556-568`) and the
  profile vs `fork_document_config` choice (`:225-238`) into shared helpers, so the request and the run send the
  plan the same inputs.
- `type Admission`, unexported fields, built only by `AdmitDocuments(ctx, kb, tenant, docs) (*Admission, error)`. It
  makes one `Admit` call for all of the dataset's documents, then runs `admitModels` per admitted document. Any
  refusal returns an error that wraps `ErrNotAdmitted` and names every refused document with its stages
  (`document <id>: fork profile: stage not admitted: visual_graph`). `Admission.Admits(docID)` is what the clear
  checks.

In `internal/service/document`:
- `clearDocumentParseResults` takes a re-parse argument (`nil` for delete-only). Order:
  `GetByDocumentID` (`:140`) → RUNNING/STOPPING refusal (`:145`) → `GuardForkDocuments` (`:151`) → **new: if the guard
  holds the document (new `Guard.Holds(docID)`; `Guard` exposes no targets today, `purge.go:214-219`, and the empty
  `&Guard{}` of a non-fork dataset answers false without another read) and this is a re-parse, require `Admission.Admits(doc.ID)`; with no token, call
  `AdmitDocuments` for this one document under the held lease** → `Purge()` (`:156`) → the rest unchanged. Placed
  this way, the cheap refusal runs first and the lease is held: no queued delivery starts between the verdict and
  the purge, and a CREATED/SCHEDULED task is superseded only after admission. This is the fork's precondition slot
  (§1.1).
- `StartParseOptions` gains `Admission *forkrun.Admission`. `StartParseDocuments` passes it, or nil, through to the
  clear, and its order is otherwise unchanged.
- Batch first: `Ingest` (`run == 1 && delete`, after the `toStart` filter, `document_ingest.go:99`) and
  `ChunkService.Parse` (after `AssertIngestionTasksTerminal`, `chunk.go:777`) call `AdmitForkReparse` (a
  `DocumentService` method that groups documents by dataset and reads each dataset's profile once) for every
  target, before the loop. If any document is refused, the request answers `CodeDataError` with the refusal text
  (the fork answers its own precondition with `DATA_ERROR`) and nothing is changed for any document. Otherwise the
  loop passes the token. The per-document call in the clear remains only for callers without a token (E3).
- E3: the connector sync gets the per-document check automatically. A refused sync keeps the old output under the new
  source and reports the refusal to the syncer (§6 Q5).
- Delete-only ingest passes `nil` and never admits. L24's "a refused clear leaves the document as it was" is unchanged.

### 2.3 Run side (E4)

Reorder `Runner.Run` (`runner.go:187-283`) so that a prior run is purged only for a plan that will run:
profile → source and size (`:214-221`) → configs → `Plan` (`:241`) → refusal (`:245`) → if ranges > 0:
`visionRun`, `chatRun` (with the key check), `EmbeddingConfig` → **purge prior run if ledger rows exist (moved from
`:203-212`)** → zero ranges → `ErrNothingToParse` → `CreateLedger` → ranges. "Nothing to parse" stays after the
purge, because the fork deletes and then fails in `queue_tasks` (`document_api.py:1635`, `:1648`). A refused retry or
redelivery now ends FAILED with the prior ledger in place, and the sweep purges it: the same end state as today.
Reuse of previous chunks stays unreachable by the recorder's `get_tasks` returning `None` (`canonical_plan.py:163-170`).
That was always the mechanism; L20's "purges … before planning" was only the reason given for it.

### 2.4 Races, and a run refused after an admitted request

- **Inputs that can change between the request's verdict (T0) and the run's plan (T1):** the profile `parser_config`
  (no API writer today, since Gate F-e is not landed); `fork_document_config` (written only by the importer and at
  creation); the document's parser, through a PATCH (E5, which takes the lease and purges itself); the tenant's
  `img2txt_id`/`llm_id` (upstream tenant settings, unfenced); and model rows. If a change makes the run refuse, the
  document was already purged and ends FAILED with the stage named. That is the fork's outcome when `queue_tasks`
  fails after its delete. Recorded as a residual (§5.1).
- **Gate F fences** (`gate_f_plan_v2_2.md` V22-8 active-document refusal, `settings_generation`, tenant lock) are
  planned for F-f and not implemented. They cover only the 19 vision keys, and only from enqueue on.
  `visual_graph_enabled`, `raptor.do_raptor`, compilation template groups, enrichment and delimiter keys stay
  unfenced (§6 Q3).
- **Run-only refusals after an admitted request:** the chat key file, the LLM cache, a lost lease, sidecar failures,
  and source read or size errors (`runner.go:214-221`; D1 does not read the source). Same residual class; recorded.

## 3. Upstream (non-fork-profile) documents keep upstream behaviour

Admission runs only when `GuardForkDocuments` returned a guard holding the document. That happens only when the dataset
has a fork profile (`purge.go:224-243`). The batch pre-check issues one `fork_dataset_profile` read per dataset and
calls the sidecar only for fork-profile datasets. Upstream code paths, ordering, error codes and messages are
otherwise unchanged. The existing `TestStartParseDocuments_*` and `TestClearDocumentParseResults*` tests must pass
unmodified.

## 4. Tests

Every pin must fail under its mutation before it counts. The mutation table goes in the implementation report.

### 4.1 Go unit tier (no tag; `bash build.sh --test ./internal/service/document/... ./internal/service/chunk/... ./internal/ingestion/forkrun/... ./internal/visioncanonical/...`)

Fixture (`internal/service/document`): the existing SQLite setup (`setupServiceTestDB`), a fork profile row, a
COMPLETED document with counters, its COMPLETED `ingestion_task`, one ledger `task` row and one
`fork_object_inventory` row. It uses the `forkrun.RunLocks`/`forkrun.Purgers` fakes as in
`TestFileAndFolderDeleteRemoveForkDocumentsUnderOneGuard` (`document_test.go:4564`) and a fake `forkrun.Admitters`
that records its calls.

| Pin | Asserts | Mutation that must fail it |
|---|---|---|
| `TestForkReparseRefusalLeavesTheDocumentUntouched` (E1 via `Ingest{run:1, delete:true}`; this is the batch pre-check) | Fake verdict `refused: [visual_graph]` → `CodeDataError`. The text names the document, wraps `ErrNotAdmitted` and names `visual_graph`. `purger.docs` is empty. The document row (counters, progress, parser), the KB counters, the ingestion task (same id, COMPLETED), the ledger and inventory rows are byte-equal to before. No `CreateForDocuments`, no engine `DeleteChunks`. No lease is left held. | (a) remove the batch pre-check *and* the in-clear check; (c) treat a refusal as admitted |
| `TestStartParseRefusalUnderTheGuardPurgesNothing` (`StartParseDocuments(RerunWithDelete, no token)` directly: the in-clear check) | Same assertions as the row above. The admitter was called while the fake lease was held. | (b) move the in-clear check after `Purge()`; (d) call it before `GuardForkDocuments` (lease not held) |
| `TestForkReparseAdmittedPurgesThenEnqueues` | Empty `refused` → order recorder shows admit → purge(doc) → task deleted → enqueue. | (a) skip the purge when admitted; (b) enqueue before the clear |
| `TestForkReparseRefusesTheWholeBatchFirst` (E2 via `ChunkService.Parse` and E1 with two documents, the second refused) | Neither document is purged, enqueued or changed. One `Admit` call carries both documents. | per-document admission only (first document purged) |
| `TestForkReparseAdmissionFailureFailsClosed` | `Admit` returns an error (a sidecar failure, not a refusal) → the request fails and nothing is purged. | treat an error as admitted |
| `TestForkReparseQueuedTaskSupersededOnlyAfterAdmission` (through `ChunkService.Parse` or `StartParseDocuments`; `Ingest` filters CREATED/SCHEDULED out of `toStart`, `document_ingest.go:90`) | A CREATED task plus a refusal → the task is still CREATED with the same id. | move `SupersedeUnstartedTask` before the admission |
| `TestUpstreamReparseNeverAdmits` | A dataset without a profile → zero `Admit` calls, and the existing upstream order and messages. | call the admitter for every dataset |
| `TestDeleteOnlyIngestNeverAdmits` | `Ingest{run:0, delete:true}` on a fork document → zero `Admit` calls, purge happens. | pass a re-parse token on the delete-only path |
| `TestConnectorSyncReparseAdmitsPerDocument` (E3, `afterSyncDocumentUpsert` with `rerun`) | A refusal → no purge, the error is returned. | skip the per-document admission when no token is given |
| `TestAdmissionTokenCoversOnlyItsDocuments` | A token from `AdmitDocuments` for doc A does not admit doc B, which gets its own call. | `Admits` returns true for any id |

`internal/ingestion/forkrun`:

| Pin | Asserts | Mutation |
|---|---|---|
| `TestRunnerPurgesAPriorRunOnlyAfterAdmission` (replaces `TestRunnerPurgesAPriorRunFirst`, `runner_test.go:395`) | Prior ledger + refused plan → `purger.calls == 0`, `ErrNotAdmitted`. Prior ledger + vision model error → 0 purges. Prior ledger + admitted → exactly 1 purge, before `CreateLedger`. A fresh document → 0. | restore the purge before `Plan` |
| `TestRunnerFailsWithTheForksMessageWhenItPlansNoTask` (kept; its comment reworded) | Zero ranges + prior ledger → purged, then `ErrNothingToParse` (the fork's order). | return the zero-range error before the purge |
| `TestRunnerRefusesAKeyedEmbeddingModelBeforeTheLedger` | `EmbeddingConfig` error → no ledger row, no purge. | leave `EmbeddingConfig` after `CreateLedger` |
| `TestAdmissionRequestMatchesThePlanRequest` | For one `Input` (with and without `fork_document_config`), the admission request's `doc`, `kb_parser_config` and `chunking_config` JSON equal `planRequest`'s. | drop the `fork_document_config` override in one builder |
| `TestAdmitModelsIsSharedByRunAndRequest` | The same fake `Models` failures refuse in `AdmitDocuments` and in `Run` with the same text. | skip `admitModels` on the request side |

`internal/visioncanonical`: `TestValidateAdmitResult`: one verdict per requested id, in order; unique `refused`;
`vision` ⇔ `vision_settings` with exactly the four keys; unknown fields refused. Mutation: accept a missing or extra
verdict.

### 4.2 Sidecar tests (lab container, as `test_canonical_plan.py` runs today; L20)

- `AdmitModeTests`: over the predicate corpus, which covers every predicate including `figure_description`, vision
  refusals and `visual_graph`, the admit mode's `refused`, `vision`, `vision_settings` and `toc` equal `plan()`'s for
  the same inputs. Mutations: skip `vision_admission` in the admit path; drop `toc_requested`.
- The request reader fails closed: a `source` field, unknown keys, a document outside the scope, or too many
  documents → `BoundaryError`.
- Under `isolate("plan")`, an admission that touches SQL raises `SideEffectDenied` (existing guard, new mode).

### 4.3 Manual tier (`manual` tag; local only, never CI)

- `TestManualAdmitThroughTheRealSidecar` (beside `plan_manual_test.go`): Go's admission request for the 30-page PDF
  fixture with `visual_graph_enabled` true and false, through the real sidecar, equals the plan's `refused`. This
  test also records the step-0 timing and RSS.

### 4.4 Build and acceptance

- `bash build.sh --go` and `ragflow_server --help` for each changed mode (`--api`, `--ingestor`; LLD 20 checked, per
  AGENTS.md), because `cmd/ragflow_server.go` gains the API-side admitter.
- Lab acceptance (writes to the lab, after the operator's go): with the lab app rebuilt, re-parse with delete one
  document of a lab fork dataset whose profile has `visual_graph_enabled: true` (a copied TCM document once labdata
  runs, or a lab-native one). Expect `CodeDataError` naming `visual_graph`. Before and after, the document row, the
  Qdrant point counts (text and vision, filtered by `doc_id`), the inventory rows and MinIO object count must be
  equal. Then re-parse an admitted document: it is purged and re-indexed as today.

## 5. Records

### 5.1 Rebase invariants (`docs/develop/go_lab_rebase_prompt.md`)

L31 is reserved for Gate F (`gate_q1_plan_v2_2.md:8`, `gate_f_plan_v2_1.md:4`). This slice takes **L32**.

- **New L32 — A re-parse is admitted before anything is purged (2026-10-09).**
  - Every upstream path that re-parses a fork-profile document with delete decides the fork admission first: the
    sidecar's `fork-admit.v1` (`admission()` and `toc_requested()`, the functions plan mode calls) plus `admitModels`.
    It runs after upstream's RUNNING/STOPPING refusal and under the run lease, before the guard purges or any task,
    counter or chunk changes.
  - Batch routes admit every document first. A refusal answers `CodeDataError`, names each document and its stages,
    and changes nothing.
  - The runner purges a prior run only after its own plan admitted the document (and before the zero-range "Nothing
    to parse" end, as the fork does).
  - Delete-only paths never admit. Non-fork datasets never reach the sidecar.
  - Open deviations (recorded, not fixed): the verdict-to-run window (§2.4: dataset, document, tenant or model
    changes between request and run, Gate F fences not landed and vision keys only); run-only refusals after an
    admitted request (chat key file, LLM cache, source read, sidecar failures); a refused connector sync keeps the
    old output under the new source.
  - Anchors: `forkrun/admit.go`, `visioncanonical` admit call and validation, `canonical_plan.py` admit mode and
    `canonical.py` dispatch, `document_parse.go` `clearDocumentParseResults`/`StartParseDocuments`,
    `document_ingest.go`, `chunk.go` `Parse`, `cmd/ragflow_server.go` wiring, `runner.go` `Run` order.
  - Pins: §4 names, each mutation-checked.
- **L19:** after "A refusal fails the task, and the message names the stages." add: "At a re-parse with delete the
  same verdict is taken before anything is purged and answered to the request (L32)."
- **L20:** replace "A fork run purges any prior fork output of the document before planning (L23), so
  `reuse_prev_task_chunks` is unreachable." with: "A fork run purges any prior fork output after its plan admitted the
  document and before writing its ledger (L23, L32). `reuse_prev_task_chunks` is unreachable because the recorder's
  `get_tasks` returns `None`."
- **L23:** "Every fork run starts with this purge when a prior run left ledger rows" becomes "Every fork run whose plan
  admitted the document purges a prior run's ledger rows before writing its own"; pin rename
  `TestRunnerPurgesAPriorRunOnlyAfterAdmission`. In the list of rerun paths, `clearDocumentParseResults` (rerun with
  delete) gains "after the re-parse is admitted (L32)".
- **L24:** in the `clearDocumentParseResults` bullet: "… take the guard before they touch the ingestion task; at a
  re-parse the admission runs under the guard, before `Purge`, and a refusal releases the guard with nothing changed."
- **CANONICAL.md:** a "Admit mode `fork-admit.v1`" section beside "Plan mode `fork-plan.v1`" (`CANONICAL.md:179`):
  request fields, no source, one verdict per document, the same guards.

### 5.2 Ledger (`docs/develop/go_migration_execution.md`)

New checkpoint entry. It goes with the 2026-10-09 checkpoints (ledger lines 133 and 162), not under the stale
"Latest checkpoint — … October 3" header at the top:
"**Checkpoint 2026-10-09 — plan-before-purge slice planned.** A re-parse with delete of a fork-profile document purged
its output before the sidecar plan could refuse it (labdata report §7.1, confirmed in `review_labdata.md`). Plan
`audits/go_query_seam_20261008/plan_before_purge_plan.md`: admission (`fork-admit.v1`) before the purge on every
re-parse path, batch-first; the runner purges a prior run only after its plan admits; L32. Review pending.
Until it lands: do not re-parse copied TCM documents (labdata report §7.1)."

On landing, the labdata records follow: `lab_test_data_import_plan_v2_1.md` G8's "refused before any purge" becomes
true. Add a line to the labdata report §7.1 and to the ledger that the step-2 backup is no longer the only recovery.

### 5.3 Deviations and fork defects

- **Lab deviation (recorded in L32, not a fork defect):** the fork has no stage refusals, so it has no
  refusal-before-delete step. The lab's refusals sit where the fork checks its own re-parse precondition
  (`document_api.py:1594-1599`, `:1739-1746`). That is a lab-only behaviour with no production counterpart.
- **Batch semantics deviation:** the fork's `/datasets/<id>/documents/parse` records a per-document precondition
  failure and continues with the other documents (`:1743-1748`). The lab's admission refuses the whole batch
  (§6 Q2). Recorded as a deviation if the operator keeps the default.
- **Fork defect: none recorded.** One weaker observation, not verified by execution and not filed unless the
  operator asks: in both fork routes, the deletes (`:1635-1636`, `:1757-1758`) run before `DocumentService.run` →
  `queue_tasks` (`document_service.py:2067`). If `queue_tasks` raises, the document is left with no chunks or tasks,
  `run = RUNNING`, and a re-parse is refused until a stop. A Redis queue `assert` or a missing blob are causes found
  by reading the code. The stop path recovers it (`:1600-1621`). This is a failure mode, not a refusal, so it is not
  this defect.

## 6. Open questions for the operator

1. **D1 vs D2.** A new admission-only sidecar mode (default) or plan mode per document from the API (no new protocol;
   reads each source; N plans per request)? Step 0's measurement goes with the answer.
2. **Batch semantics.** Refuse the whole batch when any document is refused (default: no document changes), or start
   the admitted ones and report the refused ones, as the fork's `/documents/parse` loop does for its own
   precondition?
3. **Verdict-to-run window.** Should Gate F-f's active-document fence cover every key `admission()` reads (also
   `visual_graph_enabled`, `raptor`, template groups, enrichment, delimiters, layout, parser), not only the 19 vision
   keys? Default: record the residual now and raise it in Gate F-f.
4. **Document PATCH (E5).** Should a parser change on a fork document that the next plan would refuse be refused at
   PATCH time, before its purge and reset? Default: yes, in Gate F-e (PATCH order F19), not in this slice.
5. **Connector sync (E3).** For a refused sync of a changed source, keep the old output (default: the shared path) or
   purge anyway because the source has changed? 0 connectors exist in the lab today.
6. **Fork observation (§5.3).** File it for production, or leave it?

## 7. Order of work

0. Measure D1 (a prototype admit call) and D2 (`TestManualPlanThroughTheRealSidecar` timed), wall time and RSS, in the
   app image. Record the numbers here. Settle Q1.
1. Sidecar admit mode + `AdmitModeTests` (lab container). `visioncanonical` call + validation + unit pin.
2. `forkrun`: shared request builder, `admitModels`, `Admitters`, `AdmitDocuments`, runner reorder; unit pins.
3. `service/document` + `service/chunk`: clear argument, token, batch-first callers; unit pins; the existing suites
   unchanged.
4. `cmd/ragflow_server.go` API wiring; `build.sh --go`, `--help` per mode, LLD check.
5. Mutation table; review by gpt-6.1-sol (`codex-code-reviewer`) on this plan before step 1, and on the diff.
6. Records (§5) in the same commit as the code; lab acceptance (§4.4) after the operator's go.

Merge order: Gate F-e also changes `Ingest` (`apply_kb`), the document PATCH path (F19 order) and the reset (F-g),
and Gate F reserves L31. Whichever slice lands second rebases onto the other's `Ingest` and `clearDocumentParseResults`
changes. Gate F-f's fences should reuse this slice's `AdmitDocuments` if Q3 extends them.
