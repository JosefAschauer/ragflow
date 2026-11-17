# Fork predicate: enumeration and design (2026-11-15, v1.2)

The seam audit's cross-cutting finding (`enumeration.md`, "Extra database reads on non-fork paths"): upstream-owned
paths ask "does this dataset carry a fork profile?" with a fork-table read, in many shapes, and a failed read fails
the upstream request. This unit enumerates every such site, then designs one predicate. It is a design only; no code
in this unit (first-shot rule: enumeration and design reviewed before implementation). v1.1 folds review r1 (sol,
`fork_predicate_review_r1.md`, SHIP WITH FIXES; every finding re-checked by the main agent). v1.2 folds review r2
(final round, `fork_predicate_review_r2.md`, SHIP WITH FIXES: one Medium (the lab's mode source), seven Low cell and
wording edits). The remaining risk is none in the design's mechanism. The P2 precondition is unenforced and stays
operational: no code checks that the app is stopped during an import or restore.

Branch `spike/go-qdrant-rc1` at `5a10a27a5`. Method: `codegraph callers` for `AnyForkProfile`, `Classify`,
`NewForkGuard`, `ProfileConfig(s)`, `LockProfileConfig`, `ForkProfileDAO.Get`, `DeleteByDataset`,
`SnapshotDocumentConfig`, `GuardForkDocuments`, `GuardDocumentsByID`, `hasForkProfile`, `forkProfileOf`,
`leaseForkRun`, `ForkDocumentConfigs`, `MarkVisualGraphDue`, `ForkSettingsMode` and the `apply/checkFork*` helpers;
Serena `find_referencing_symbols` on the stored `forkGuard` fields; literal sweeps for `fork_dataset_profile`,
`fork_document_config`, `entity.ForkDatasetProfile|ForkDocumentConfig`, `NewForkProfileDAO()` and the `"qdrant"`
spellings in non-test Go.

## 1. Measured facts the design rests on

- F1. **Creators of a profile row**, the only two:
  - `CreateForkDataset` (`service/dataset/fork_routes.go:305-318`): knowledgebase row and profile in one transaction;
  - the labdata importer (`forkquery/labdata/importer.go:653-660`): both rows in phase 1, one transaction (`:1204`).
    The importer has no server mode: it runs only as the `manual`-tagged `TestManualImportLab`, configured by
    environment variables, not by `service_conf`.
- F2. **Removers:**
  - `deleteDataset` (`service/dataset/crud.go:636`, inside the delete transaction);
  - admin user delete (`admin/user_delete.go:1093`, admin process);
  - importer rollback (`importer.go:1343-1347`): row by row in reverse journal order with no transaction, so the
    profile goes before its knowledgebase row;
  - and, outside code, the documented restore from backup.
  Apart from the importer-rollback window (profile gone, knowledgebase row still present), no path adds or removes
  a profile on a live dataset. The same claim at `document_apply_parser_config.go:184-186` needs the same
  qualification; that is a comment fix in the implementation unit. Profile updates (`SetVisionSettings`,
  `WriteVisionState`, `UpdateConfig`) never create a row, and `backfillForkDataset` skips a dataset without one
  (`dao/migration.go:1545-1551`).
- F3. **On the Qdrant engine, every dataset create goes through the fork route** (`handler/dataset.go:251-265`).
  - Lab database: 27 of 27 valid datasets carry a profile.
  - So in the lab, the "non-fork path" reads are the dispatch for fork datasets, not waste.
  - The population that pays a read with nothing to find is a deployment on another engine (upstream's own
    configuration) running this tree. That is the seam cost.
  - Amended by unit 7 (`../unit7_create_form_20261117/design.md` v2.1 §4, §5.1; takes effect with its unit D1).
    Create then routes by the `dataset_kind` query value. An absent value, or `fork`, still takes the fork route in
    fork mode. `upstream` creates a dataset without a profile row on the Qdrant engine. So "every dataset create goes
    through the fork route" stops holding, and a profile-less dataset in fork mode is a supported upstream dataset,
    not a gap.
- F4. **The fork-mode signal is "the effective doc engine is Qdrant"**: `Config.DocEngineType()`, where the
  `DOC_ENGINE` environment variable overrides `service_conf` (`server/config/general_config.go:105-109`). The lab
  sets no `DOC_ENGINE`: api, ingestor and admin share one bind-mounted `/home/jo/rf/config_go/service_conf.go-lab.yaml`
  (`doc_engine: qdrant`, `docker/compose.go-app.yml:31, :87, :131`). `docker/.env:36` is read only by the upstream
  compose files. It is spelled in these places:
  - `ForkSettingsMode` on the dataset routes and on `DocumentService` (`fork_routes.go:38`,
    `fork_document_update.go:32`), called from `handler/dataset.go:254, 501, 1040`, `handler/document.go:1144, 1705`,
    `service/dataset/crud.go:64, 869`, `service/document/document_dataset_update.go:600` and
    `server/api/fork_models.go:22`;
  - the `VisionStore` probes `engineVision` (`ingestion/forkrun/purge.go:63`) and
    `service/dataset/fork_vision_settings.go:53`.
  These are distinct from **engine-capability checks**, which stay engine checks because they describe what Qdrant
  can do, fork or not:
  - `document_dataset_update.go:895` (the engine cannot rename indexed chunks);
  - `user_delete.go:316` (the Qdrant engine refuses memory messages, L17);
  - `user_delete.go:572` (the user's chunk store).
  Gating the fork on the engine type couples the fork to the Qdrant connector the operator plans to give upstream:
  with the connector upstream, "engine is qdrant" no longer means "fork stack".
- F5. **No startup check ties profile rows to the engine.** An engine change from `qdrant` to another engine with
  profile rows present would leave fork datasets on upstream paths. Only the read-based guards catch that today.

## 2. Enumeration (non-test sites reached from upstream-owned paths; fork-owned bodies excluded)

Roles:
- **guard**: refuse by name;
- **dispatch**: pick the fork or the upstream branch;
- **lease**: a profile read, then run leases when fork (`GuardForkDocuments`, or `GuardDocumentsByID` with a raw
  `JOIN fork_dataset_profile`, `forkrun/purge.go:469`);
- **apply**: a fork config read or write in its own transaction on an upstream parse or ingest path;
- **projection**: add fork keys to a response;
- **tx**: inside the caller's transaction, a write or a read that must commit with its cause (L18 lock order);
- **sweep**: a background loop;
- **engine**: already engine-gated, zero reads off Qdrant.

Process: A = api, I = ingestor, M = admin, S = syncer (it builds its own `DocumentService`, `syncer/syncer.go:60`).

| # | Site | Role | Proc | Read shape |
|---|---|---|---|---|
| 1 | `service/chat_pipeline.go:292` `AsyncChat` | guard | A | `AnyForkProfile` per turn |
| 2 | `service/bot_completion.go:325` `ChatbotCompletion` | guard | A | same |
| 3 | `service/chat_channel.go:361` `handleIncomingMessage` | guard | A | same |
| 4 | `service/nlp/retrieval.go:736` `Search` (`guardFork`) | guard | A | same |
| 5 | `agent/tool/dataset_navigation.go:177` | guard | A | same |
| 6 | `service/document/document_dataset_update.go:252` `UpdateDatasetDocument` | guard | A | same |
| 7 | `service/dataset/metadata.go:32, :128` → `refuseForkMetadataConfig` (`fork_routes.go:765`) | guard | A | `ProfileConfig` |
| 8 | `service/chunk/chunk.go:214` `RetrievalTest` | dispatch | A | `Classify` |
| 9 | `service/dataset/search.go:145` `SearchDatasets` | dispatch | A | `Classify` |
| 10 | `agent/tool/retrieval_nlp.go:247` `Search` | dispatch | A | `Classify` |
| 11 | `handler/dify_retrieval_handler.go:157` `classifyForkScope` | dispatch | A | `Classify` |
| 12 | `service/chat_session.go:1267` → `chat_fork.go:74` `forkRoute` | dispatch | A | knowledgebase rows LEFT JOIN profile (`forkquery/route/store.go:109`) |
| 13 | `service/document/document_apply_parser_config.go:202` | dispatch | A | `ProfileConfig` |
| 14 | `ingestion/service/ingestion_service.go:1290` `defaultRunDocumentTask` | dispatch | I | `Get` per task |
| 15 | `ingestion/service/ingestion_service.go:584` `handleAndExecute` → `leaseForkRun` (`fork_document.go:298`; `HoldRunLease` at `:309-313`) | lease | I | `Get` per task (a second read beside 14) |
| 16 | `service/dataset/crud.go:537` `deleteDataset` | dispatch | A | `Get` |
| 17 | `service/document/document_crud.go:290` `deleteDocumentFull` | lease | A, S (`sync_prune_service.go:62` `DeleteStale`) | `Get` |
| 18 | `service/document/document_crud.go:355` `RemoveDocumentKeepFile` | lease | A | `Get` |
| 19 | `service/document/document_parse.go:436` `clearParseResults` (re-parse) | lease | A, S (`sync_document.go:273`) | `Get` |
| 20 | `service/dataset/crud.go:525` `deleteDataset` | lease | A | `Get` |
| 21 | `service/connector.go:1300` `deleteConnectorDocumentChunks` | lease | A | `Get` |
| 22 | `service/file/file_delete.go:73` `deleteSingleFile`, `:154` `deleteFolderRecursive` (also from `service/skill_space.go:575, :580` → `DeleteFiles`) | lease | A | `GuardDocumentsByID` (JOIN) |
| 23 | `service/document/document_ingest.go:158` → `PrepareForkReparseWith` (`document_reparse.go:39`); also `service/chunk/chunk.go:845-853` through the method value `PrepareForkReparse` | lease | A | `GuardDocumentsByID` (JOIN) |
| 24 | `admin/user_delete.go:547` `guardForkDocuments` | lease | M | profile pluck on `dao.DB`, before the delete transaction |
| 25 | `service/document/document_parse.go:140` `checkForkKB` (with `ApplyKB`), `:156` `applyForkVisionToggle`, `:174` `applyForkKB` (`StartParseDocuments`; the syncer passes neither `ApplyKB` nor `EnableVisionRAG`) | apply | A | `ProfileConfig`, own transactions (`fork_document_update.go:569, :663`) |
| 26 | `service/document/document_ingest.go:88` `checkForkDocumentRow`; `:173, :211, :240` `applyForkVisionToggle` | apply | A | `ProfileConfig`, `DocumentConfigs` (`fork_document_update.go:612, :619`) |
| 27 | `service/dataset/crud.go:401` `GetDataset` | projection | A | `ProfileConfig` |
| 28 | `service/document/document_crud.go:440` `ForkDocumentConfigs` (document list `handler/document.go:1349`, PATCH response `:1801`) | projection | A | `AnyForkProfile` |
| 29 | `service/document/document_crud.go:424` `InsertDocument` | tx | A, S | `SnapshotDocumentConfig` per upload |
| 30 | `service/document/document_crud.go:559` `deleteDocRecordWithCounters` | tx | A, S (`sync_document.go:197`) | `DeleteDocumentConfigs` |
| 31 | `dao/connector.go:378` `RebuildConnector` | tx | A | `DeleteDocumentConfigs` |
| 32 | `dao/ingestion_task.go:166` `IngestionTaskDAO.Delete` → `MarkVisualGraphDue` (`visual_graph_ledger.go:169`) | tx | A (`ingestion_task_service.go:686, :954`) | profile pluck per completed-task delete |
| 33 | `service/dataset/crud.go:636` `deleteDataset` | tx | A | `DeleteByDataset` |
| 34 | `admin/user_delete.go:1093`, `:1102`, `:1105`, `:1136` | tx | M | profile and document-config deletes, `MarkVisualGraphDue` |
| 35 | `ingestion_service.go:292` `startForkPurgeSweep` → `forkPurgeCandidates` (`fork_document.go:357`) | sweep | I | JOIN at start and every 30 s |
| 36 | `ingestion_service.go:294` `startForkVisualGraphSweep` (`fork_visual_graph.go:194`) | sweep | I | profile read, only with `ingestor.visual_graph_sweep` on |
| 37 | `service/dataset/crud.go:869` `ListDatasets` → `ProfileConfigs` | engine | A | one per page, only with `ForkSettingsMode` |
| 38 | `forkrun.SetVisionDocAvailability` (`document_dataset_update.go:145, :216`, `document_parse.go:1019`) | engine | A | `Get` only on Qdrant |
| 39 | `forkrun.DropDatasetVision` (`crud.go:585`, `user_delete.go:452, :468`) | engine | A, M | `Get` only on Qdrant |
| 40 | `ForkSettingsMode` call sites (F4) | engine | A | none |

Not fork-table reads, and so outside the gate:
- the enrichment-marker sweep (`ingestion_service.go:293`, `task` table only);
- `dao.DeleteDatasetRows` for the visual-graph marker rows (`crud.go:653`, `user_delete.go:1132`): it deletes
  nothing when fork mode is off.

`requireForkSettingsBackfill` (`dao/database.go:398`) reads a fork marker in every `InitDB`. That is a startup read,
not a request path.

The knowledgebase row is already loaded by upstream code at 6, 13, 16-21, 25-31 and 33. At 1-5 and 8-11 the request
carries only ids. Site 12 loads it in the fork's own joined query.

## 3. Design

**D1. One fork-mode signal.**
- A fork-owned `forkmode.Enabled()` is decided once at process start from the effective
  `Config.DocEngineType()`. It replaces `ForkSettingsMode` and gates the two `VisionStore` probes. The probes still
  return the vision client that their callers use.
- The engine-capability checks in F4 stay engine checks.
- For now `Enabled()` keeps today's meaning: the effective engine is Qdrant.
- Before the Qdrant connector PR, the signal moves to its own configuration key, because the fork must not switch
  on with an upstream Qdrant engine. That later step is a separate reviewed change, named here so the connector PR
  cannot ship without it.

**D2. A startup consistency check, with stated preconditions.**
- Every process that runs a site above (api, ingestor, admin, syncer) refuses to start when fork mode is off and
  `fork_dataset_profile` holds any row. The message names the count and the fix: restore the Qdrant engine, or
  remove the profiles with their datasets.
- This turns F5 from fail-open into a loud stop. With the preconditions below, it makes D3 exact.
- Preconditions, written into the runbook and the D2 message:
  - P1. All processes of a stack run one effective mode. In the lab, that is the one shared `service_conf` file
    (`doc_engine`) and no `DOC_ENGINE` in any service (F4). In upstream's compose files it is `DOC_ENGINE` in
    `docker/.env`. The D2 message names both knobs. An engine change is a stop of the whole stack, not a rolling
    restart.
  - P2. The labdata import, its rollback and a backup restore run with the app stopped. Nothing enforces this
    today: `assertNoLabWork` runs on rollback only, and it checks for lab changes to imported rows, not for a
    stopped app. The importer has no `service_conf` and so no fork-mode signal of its own (F1). The precondition is
    how profile-creating steps are kept out of a fork-off process's lifetime.
- A cross-process runtime check is not added. P1 and P2 are cheap and observable; a periodic re-check would be
  another fork-table read on every process.

**D3. One fork-owned predicate entry, zero reads when fork mode is off.**
- A fork-owned package, for example `internal/forkprofile`, exposes the shapes the sites use:
  - `Scope(ctx, kbIDs) (dao.ForkScope, error)` for dispatch;
  - `Guard(refusal)` for guards;
  - `Of(ctx, kbID) (*entity.ForkDatasetProfile, error)` for leases, the ingestor and the apply sites;
  - `Projection(ctx, kbIDs)` for responses.
- With fork mode off, each returns "none" without a database call. D2 guarantees no profile row exists then, so
  the answer is exact, not a guess.
- With fork mode on, each runs today's query unchanged.
- Amended by unit 7 (design v2.1 §3.2, §4). The amendment takes effect with unit 7's C1-C3 and D1; until they land,
  the bullets above describe HEAD and every dataset on the qdrant engine is fork-profile. After that: with fork mode
  on, a "none" answer no longer means "a dataset this
  deployment does not have". It names an upstream dataset, which upstream's routes and the engine router's
  `ChunkStore` serve. The eight dataset-kind sites of unit 7 §4 dispatch on `Of`, `Config` or `Scope` per dataset
  instead of on fork mode. `Scope`'s `ForkMixed` stays a refusal. D3's shapes, their zero reads off fork mode and
  their fail-closed reads (D6) are unchanged.
- Readers that fit none of the four shapes take an early `if !forkmode.Enabled()` return at their entry:
  - `forkRoute` (site 12);
  - `GuardDocumentsByID` (22, 23);
  - the user-delete pluck (24);
  - the apply helpers (25, 26).
  Each keeps its own query and transaction when fork mode is on.
- The tx sites 29-34 take the same gate and keep their query on the caller's `tx` (L18).
- The sweeps 35 and 36 are not started when fork mode is off. The gate sits where they start
  (`ingestion_service.go:292, :294`), not inside their fork-owned bodies.
- Result: a deployment in upstream's configuration touches no fork table at run time (startup reads only), and a
  fork-table problem cannot fail its requests.
- Moving each call site onto this entry is part of the per-cluster untangle designs (`enumeration.md`, "Largest
  class-A clusters"). This design fixes the API they move onto, so each upstream file keeps a one-line call.

**D4. No cross-request cache.** Rejected on F1 and F2:
- profile rows are created by the api and the importer, and removed by the api, admin, the importer rollback and a
  backup restore, so no process-local cache can be invalidated by every writer;
- the importer rollback's order (profile before knowledgebase, no transaction) would let a cache record "no
  profile" for an id that is re-imported as a fork dataset;
- a stale "none" fails open on every guard.
Revisit only if a measurement in fork mode shows the per-request read matters. The reads there are primary-key or
`IN` lookups on a table with one row per dataset.

**D5. No request-scoped memo.** The double read on one chat turn (site 12, then 1 on the upstream branch) happens
only for a dialog whose datasets carry no profile while fork mode is on. By F3, the create path no longer produces
such datasets, so the memo would add an API for a population that does not exist in the lab. The same holds for the
two ingestor reads per task (14, 15) in fork mode: both run for fork datasets only once fork mode is on. Recorded,
not adopted.

Amended by unit 7 (design v2.1; takes effect with its unit D1). The premise "the create path no longer produces such
datasets" stops holding. With fork mode on, `POST /api/v1/datasets?dataset_kind=upstream` creates profile-less
datasets. So the double read now has a population:
- a chat over upstream datasets (site 12, then 1);
- every ingestor task of an upstream dataset (14, 15);
- unit 7's engine router, which reads the profile once per engine call (its §3.2, cost line).
D5's decision stands: no memo. Each read is a primary-key or `IN` lookup. D4's reasons against a cache apply to a memo
that outlives one call. A request-scoped memo would add an API and a staleness window over the importer rollback.
Revisit only on a measurement in fork mode, as D4 says.

**D6. Failure policy unchanged.** In fork mode, guards, dispatch and leases fail closed on a read error, as today.
For the projections (27, 28) a read error still fails the response: in fork mode it cannot be complete without the
fork config, and off fork mode there is no read once D3 covers every site in §2. No behaviour change is proposed, so
no operator decision is needed.

## 4. Verification plan for the implementation unit

- Pins, one per cell:
  - fork mode off: each predicate shape and each early-return site returns none, and each sweep does not start,
    with a database that errors on any `fork_*` table access (a GORM callback that fails the statement), covering
    sites 1-39 through their entry points, including the method-value entries of rows 22 and 23 (`skill_space.go`,
    `chunk.go`). An early return yields a non-nil empty `Guard`, because callers use `Holds`, `Release` and `Context`
    on it;
  - fork mode on: today's pins unchanged;
  - startup check: off with one profile row refuses; off with none starts; on with rows starts;
  - `forkmode.Enabled()` follows `DOC_ENGINE` over `service_conf`.
- Mutation checks:
  - remove the gate at each shape and early return: the off pin fails;
  - remove the startup check: its pin fails.
- Live check in the lab (fork mode on): the P5 U2 smoke and one retrieval per test dataset, results unchanged.

## 5. Failure states

- A site found later that reads a fork table from an upstream path is a gap: it takes the D3 gate in the same unit,
  or it is recorded in this table as an open row.
- The D2 check fails a deployment that is mid-way through an engine change: intended. The message is the procedure.

## 6. Implementation record (2026-11-17, branch `lab/fork-predicate` from `a86e86d41`)

Re-enumeration on `a86e86d41` (`codegraph callers` for every symbol in the method line, the literal sweeps, the
`forkrun.*` calls from non-fork files). Line drift only, except three sites, each gated in this unit (§5):

| # | Site | Role | Proc | Read shape | Gate |
|---|---|---|---|---|---|
| 41 | `service/file/file_folder.go:726` `moveIntoFolder` (RC-153 unit 3 U4) | lease | A | `GuardDocumentsByID` (JOIN) | the row-22 early return |
| 42 | `service/document/file2document.go:327` `linkDatasetFile` (U6 ocr_override carry) | apply | A | `GetDocumentConfig` | read only in fork mode; the link goes on with no override |
| 43 | `admin/user_delete.go` fork_object_inventory deletes beside row 34 | tx | M | delete by kb_id, doc_id | inside row 34's gate |

`runRepairLinkedFiles` reaches no gated site (its callees read no fork table), so it is not a fifth D2 process.
`applyForkKB` keeps no gate of its own: it runs only after `checkForkKB` reported a profile. Rebase entry L57.
