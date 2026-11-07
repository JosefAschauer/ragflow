# D16 conflict inventory: document service + document handlers

Read-only audit, 2026-11-07. Worktree `/home/jo/rf/ragflow_go-v100`, branch `lab/d16-v100`, `git merge --no-ff
--no-commit v1.0.0` in progress (ours = lab tip `4a3e80608`, base = rc3 `03c124615`, theirs = v1.0.0 `db1cd5929`).
Line ranges are positions in the conflicted file (zdiff3 markers `<<<<<<<` .. `>>>>>>>`). No resolution has been
applied; the "proposed" column follows the D15 rules (fork guards stay, upstream permission/validation checks run
first; lab invariant semantics win; upstream signature changes are taken and lab callers adapt; one path).

Upstream commits behind almost every hunk: `42fc0bac4` (#21892 permission identity from context), `7dd0164fb`
(#21923 service identity from request context), `b9d814f24` (#22005 remove remaining identity arguments),
`84705f75c` (#21914 user ownership: `user_id` columns), `a26066c87` (#21858 response helpers: `RespondError`/
`RespondSuccess`, `ResponseWithCodeData`/`SuccessWithData`/`ErrorWithCode` deleted, `data,omitempty`),
`6ece20514` (#22020 name limits: bytes -> runes), `730f12ba4` (#20659x RemoveDocumentKeepFile purges engine data),
`fa813113e` (#22021 folder rename/KB folder in one transaction).

Merge context already resolved silently (not conflicts): the handler interface `documentServiceIface`
(`internal/handler/document.go:60-95`) and all handler call sites already carry the v1.0.0 signatures (no
`userID`/`tenantID`), `StartParseDocuments` in `document_parse.go:121` is already upstream's 4-arg form with a new
`UserIDFromContext == ""` early return. Every service hunk below therefore must take the upstream signature.

## Table

| # | file | hunk / lines | function | lab (ours) vs base | upstream (theirs) vs base | lab invariant | signature change / lab callers to adapt | proposed | risk |
|---|---|---|---|---|---|---|---|---|---|
| 1 | service/document/document_upload.go | H1 101-111 | `UploadLocalDocuments` | `InsertDocument(ctx, doc, parserConfigOverride)` returns the fork snapshot (`forkConfig`), used by `docToRawMap(doc, forkConfig)` | `newDatasetDocument(kb, userID, …)` (userID from ctx, `84705f75c`/`b9d814f24`); 1-return `InsertDocument` | L18: "`fork_document_config` rows are full snapshots, created only by `ForkProfileDAO.SnapshotDocumentConfig` inside `InsertDocument`'s transaction (every insert path: upload, empty, web, …)" | function lost its `tenantID` param (already merged at the signature line); test callers below (N1) | blend: upstream `userID` arg to `newDatasetDocument` + lab `var forkConfig …; forkConfig, err = s.InsertDocument(ctx, doc, parserConfigOverride)` | none |
| 2 | service/document/document_upload.go | H2 149-172 | `UploadEmptyDocument` | refuses a duplicate name: `GetByNameAndKBID` -> `CodeDataError "duplicated document name in the same dataset"` (fork `document_api.py` `DocumentService.query(name, kb_id)`) | signature drops `tenantID`; new `userID := permission.UserIDFromContext(ctx)` early return `CodeUnauthorized`; keeps auto-rename `UniqueFileName(name, common.NameLimit255, …)` | D14 merge-log finding 1 (`73473a870`, "empty-document duplicate name refused again (fork)"); L36 "`DocumentDAO.GetByNameAndKBID` lives in `internal/dao/fork_profile.go`"; pin `TestUploadEmptyDocument_CreatesVirtualDocumentAndFileLink` | upstream signature + identity check; the common lines after the hunk already read `existing` (lab) and `ensureKBFolder(ctx, kb, userID)` (upstream) | blend: upstream signature and `userID` early return first, then lab `existing, err := s.documentDAO.GetByNameAndKBID(…)`; drop upstream `UniqueFileName` (one path: the fork refusal). Check the merged lines 172-180 compile (`existing` declared by the lab line, `userID` by the upstream line) | low: upstream's auth return is before the fork refusal, as the rules want |
| 3 | service/document/document_upload.go | H3 187-197 | `UploadEmptyDocument` | `forkConfig, err := s.InsertDocument(ctx, doc, nil)` | `newDatasetDocument(kb, userID, …)` | L18 (as #1) | — | blend: upstream `userID` + lab two-return insert; the later `docToRawMap(doc, forkConfig)` (merged, lab) stays | none |
| 4 | service/document/document_upload.go | H4 358-368 | `UploadWebDocument` | `forkConfig, err := s.InsertDocument(ctx, doc, nil)` | `newDatasetDocument(kb, userID, …)` | L18 (as #1) | function lost `tenantID` (merged) | blend: as #3 | none |
| 5 | service/document/document_ingest.go | H1 40-51 | `Ingest` (head) | `ingestVisionToggle(req.EnableVisionRAG)` first (fork `_run_sync`, `document_api.py:1570-1571`) -> `CodeArgumentError` | signature drops `userID` (`b9d814f24`); dataset check is `permission.NewDatabaseChecker(dao.DB).CheckResource(ctx, ref, OperationRun)` (already merged at 82-85) | L31 (enable_vision_rag on ingest: "a present non-boolean answers the fork's ARGUMENT_ERROR", rebase prompt l.1992) | `Ingest(ctx, req)`; handler fake already upstream (`handler/document_test.go:207`) | blend: upstream signature + lab vision-toggle check (an argument check, not a fork guard; it runs before the permission loop exactly as before) | none |
| 6 | service/document/document_ingest.go | H2 149-202 | `Ingest` (run=RUNNING branch) | `opts` with `EnableVisionRAG`; with delete: one guard + admission over the batch (`PrepareForkReparseWith`, `forkrun.WithGuard`), `ordered` loop with `toggleOnly` steps; `StartParseDocuments(ctx, doc, kb, userID, opts)` | `StartParseDocuments(ctx, doc, kb, StartParseOptions{…})` (no userID) | L32: "Batch routes (E1 `Ingest` with delete, E2 `ChunkService.Parse`) take one guard for all their fork documents … **before** admitting" | `StartParseDocuments` lost `userID`; lab callers: here, `sync_document.go:177,274` (#7, N3), `document_reparse_test.go:357`, `chunk.go:108/115/117/867/869` (other inventory) | ours, with the call changed to `s.StartParseDocuments(ctx, doc, kb, opts)` | low: `StartParseDocuments`' new identity early return runs per document after the batch guard/admission and after earlier `toggleOnly` writes; unreachable via the API (the `CheckResource` loop already needs an identity), reachable only by an internal caller without identity |
| 7 | service/document/sync_document.go | H1 176-189 | `insertSyncDocument` (auto_parse enqueue) | zdiff3 aligned two different functions: ours is the lab L32 insert (`StartParseDocuments(ctx, doc, kb, tenantID, {AfterEnqueue: commit})`, returns `DocumentUpsertResult{}`); base/theirs are the deleted upstream `afterSyncDocumentUpsert` body | `parseCtx, err := syncDocumentParseContext(ctx, input.TaskContext)` (connector owner `UserID` + `TenantID` into ctx, refuses an empty owner/tenant) then 4-arg `StartParseDocuments(parseCtx, …)` (`7dd0164fb`/`84705f75c`) | L32: "A refused or failed sync changes nothing, or leaves a row whose source exists and whose hash is NULL, so the next sync retries" | `StartParseDocuments` lost `userID`; `syncDocumentParseContext` is new (merged at 40-50) | blend: ours structure; inside `if input.AutoParse`: `parseCtx, err := syncDocumentParseContext(ctx, input.TaskContext)` (on error `return service.DocumentUpsertResult{}, err`), then `s.StartParseDocuments(parseCtx, doc, kb, StartParseOptions{AfterEnqueue: commit})`. Option (operator): compute `parseCtx` once at the top of `Upsert` when `AutoParse`, before staging, so a missing owner changes nothing at all | MEDIUM: the new refusal lands after `publish()` (row inserted, file linked, hash NULL, object kept). That end state is L32-sanctioned (next sync takes the update path), but upstream's pin `TestSyncDocumentAutoParseRejectsMissingConnectorOwner` only asserts "no task"; the early-in-`Upsert` option gives "changes nothing" |
| 8 | service/document/sync_document_test.go | H1 17-22 | imports | `forkrun` | `permission` | — | — | both imports (`permission` is needed by the ported upstream test, see #10) | none |
| 9 | service/document/sync_document_test.go | H2 119-178 | `newSyncFixture` vs deleted `setupSyncDocumentTest` | lab fixture (fault injection, storage swap) | upstream's old fixture with `Connector{UserID: "user-1", TenantID: "tenant-1"}` | L32 pins (`TestSync*`) | — | ours; and the lab fixture's `input()` (line 286, non-conflict) must set `Connector{ID: …, UserID: "user-1", TenantID: "tenant-1"}`, else every auto-parse `TestSync*` pin fails on "no owner user_id" | none if the fixture is fixed |
| 10 | service/document/sync_document_test.go | H3 1277-1359 | `TestSyncInsertEndStates` vs deleted `TestSyncDocumentAcknowledgesParseEnqueueAfterCancellation` | lab `TestSyncInsertEndStates` | adds `task.UserID == Connector.UserID` assertion to the deleted test | L32 | — | ours. Then the three upstream tests merged after the hunk (1363-1425: `TestSyncDocumentAutoParseRejectsMissingConnectorOwner`, `TestSyncDocumentReenqueuesParseWithConnectorOwner`, `TestSyncDocumentParseContextUsesConnectorIdentity`) call `setupSyncDocumentTest`, which the lab deleted (D14): keep the third as-is (fixture-free); port the first two onto `syncFixture` (missing owner -> no task, plus the chosen end state of #7; skip-path re-enqueue -> task `user_id` = connector owner), or drop with reason | compile failure until decided |
| 11 | service/document/document_test.go | 5629-6244 | test-file tail | lab tests: busy/exclusive run locks, `TestForkRunLeaseRefusesDocumentRemovalFirst`, file/folder delete under one guard, VG fence tests (L24, L39) | `keepFileCleanupDocEngine` + 6 tests for `730f12ba4` (keep-file path purges chunks and metadata; row kept on engine/metadata failure; one retry of `DeleteChunks`) | L24, L39 (lab block) | — | both (no name collisions: `keepFileCleanupDocEngine` occurs nowhere else; lab fakes are `chunkDeleteCountingEngine`, `exclusiveRunLock`, `testVGFenceLock`) | none; run both sets (the upstream ones go through lab `RemoveDocumentKeepFile`, whose fork guard is a no-op on a non-fork dataset) |
| 12 | service/document/document_crud.go | 388-410 | `InsertDocument` | doc comment + `(ctx, doc, forkOverride) (map[string]any, error)`; snapshot inside the transaction (L18 lock order: document, knowledgebase `doc_num`, profile, config) | `if doc.UserID == "" { doc.UserID = doc.CreatedBy }` before the transaction (`84705f75c`) | L18: "`InsertDocument` (new document row, knowledgebase `doc_num`, profile `FOR UPDATE`, new document config)" | none (all callers already use the lab form: upload x3, `file2document.go:268`, `sync_document.go:151`, tests) | blend: lab signature/comment/body + upstream `UserID` default as the first statement | none |
| 13 | service/document/document_dataset_update.go | 169-234 | `revertStatusToggle` (lab) + `UpdateDatasetDocument` head | adds `statusRevertTimeout` and `revertStatusToggle` (restores status and text/vision availability after a failed toggle, fork defect F-V-2) | signature drops `userID`; `CheckDocumentAccess(ctx, documentID, datasetID, OperationUpdate)` | L27 recorded deviation F-V-2 (rebase prompt l.1535-1539: "(`revertStatusToggle`), so the retry re-applies every store"); the later fork guard (l.260, `dao.NewForkGuard(dao.ErrForkDocumentPatch)`, L38) is outside the hunk and stays after upstream's access + validation checks | `UpdateDatasetDocument(ctx, datasetID, documentID, req, present)`; no lab `userID` use left in the body (checked lines 232-600); handler already calls the new form | blend: ours block (`revertStatusToggle`) + theirs signature/check line | none |
| 14 | service/document/document_dataset_update_test.go | 158-169 | table test (unsupported file family) | expects the fork's "not supported yet" (L34 validate_chunk_method / parser_id refusal ahead of rc3's file-family check) | 5-arg call | L34 | — | blend: upstream call `UpdateDatasetDocument(documentTestContext(t.Context()), "kb-1", "doc-1", req, present)` + lab assertion and comment | none |
| 15 | service/document/document_apply_parser_config.go | 35-42 | `ApplyDatasetParserConfig` | comment "A fork-profile dataset takes applyForkDatasetParserConfig."; `(ctx, userID, datasetID)` | `(ctx, datasetID)`; `CheckResource(ctx, ref, op)` (no `Subject`) | L38: apply-parser-config on fork datasets "re-checks the update grant on that transaction" (`TestForkApplyRechecksTheGrantBeforeWriting`, `TestForkApplyChecksPermissionFirst`) | lab helpers must adapt (N2): `applyParserConfigRoute(ctx, userID, datasetID)` (l.193, `Subject` at l.203-205) and `applyForkDatasetParserConfig(ctx, userID, datasetID)` (`fork_apply_parser_config.go:40`, `Subject` at l.133-135) | blend: upstream signature + lab comment; drop `userID` from both lab helpers and from their `CheckResource` calls (identity from ctx) | none if the two re-checks keep their place |
| 16 | handler/document.go | 1745-1751 | `UpdateDatasetDocument` (upstream PATCH branch, non-fork engine) | `ResponseWithCodeData(…, document.ValidationValue(value))` (128-char Value cut) | `common.RespondError(…, value)` (`a26066c87`) | L34: "`ValidationValue` is the 128-character Value cut, also used by … the handler's type-error Value (`internal/handler/document.go` …)" | `ResponseWithCodeData` deleted upstream; depends on the `internal/common/http.go` inventory | blend: `common.RespondError(c, common.CodeDataError, fmt.Sprintf(… document.ValidationValue(value)))` | envelope: `RespondError` omits `data` (old lab `"data": null`); this branch runs only when `ForkSettingsMode()` is false (non-qdrant), the fork PATCH branch above it (l.1688-1700, `SuccessNoMessage`) is untouched |
| 17 | handler/document_test.go | 218-227 | `fakeDocumentService.UpdateDatasetDocument` | returns `f.patchResp` | 5-arg signature, returns nil | — | — | blend: upstream signature + lab `return f.patchResp, …` | none |
| 18 | handler/document_apply_parser_config.go | 29-40 | `ApplyDatasetParserConfig` handler | message names `reparse_required_documents` when > 0; `SuccessWithData` | `RespondSuccess(c, result, msg)` (`a26066c87`) | L38: parsed documents "are counted in `reparse_required_documents`" (`TestApplyDatasetParserConfigHandlerReportsReparseRequired`) | `SuccessWithData` deleted upstream | blend: lab message logic + `common.RespondSuccess(c, result, message)` | none |

Hunk count: 18 hunks in 12 files (upload 4, ingest 2, sync 1, sync test 3, document test 1, dataset update 1,
dataset update test 1, crud 1, apply-parser-config 1, handler 1, handler test 1, handler apply 1).

## Non-conflicting changes and lab callers that must adapt (N-items)

Each is outside the conflict regions; the build breaks or a lab guard changes unless the resolver handles it.

- **N1 — test callers of the upload functions with the old `tenantID` arg** (compile): `fork_snapshot_test.go:79,99,112`
  (`TestUploadsWriteTheForkSnapshot`, L18 pin; also `ctx := t.Context()` at l.74 has no identity, so after the
  signature fix every upload would answer `ErrUnauthenticated`: use `documentTestContext`), `document_test.go:1565`
  (the lab D14 duplicate-name assertion appended to upstream's adapted
  `TestUploadEmptyDocument_CreatesVirtualDocumentAndFileLink`: drop `"user-1"`).
- **N2 — `CheckResource` lost its `Subject` param** (`permission/types.go:268`, `Checker.CheckResource(ctx, resource,
  operation)` l.331; `42fc0bac4` #21892): lab `applyParserConfigRoute` (`document_apply_parser_config.go:193-214`) and
  `applyForkDatasetParserConfig` (`fork_apply_parser_config.go:40`, re-check at l.133-135) both build a `Subject`. Drop
  the subject and the `userID` param; the transaction re-check stays at its place (L38 pins
  `TestForkApplyRechecksTheGrantBeforeWriting`, `TestForkApplyChecksPermissionFirst`). Integration caller
  `fork_apply_mysql_integration_test.go:118` passes `"tenant-1"` (tagged tier: typecheck with
  `build.sh --test-integration-go -run '^$'`, L38 "Tagged tiers").
- **N3 — `updateSyncDocument` (`sync_document.go:274`) still passes `input.TaskContext.Connector.TenantID`** to
  `StartParseDocuments` (compile). Adapt like #7: `parseCtx, err := syncDocumentParseContext(ctx, input.TaskContext)`
  computed inside `if input.AutoParse` *before* `StartParseDocuments` (so a missing owner refuses before the clear and
  the publish: L32 "changes nothing"), then `s.StartParseDocuments(parseCtx, &next, kb, StartParseOptions{…})`. Note:
  the `BeforePurge`/`Publish`/`AfterEnqueue` closures receive the ctx `StartParseDocuments` passes them (then
  `parseCtx`); they do not depend on identity. `ensureSyncDocumentPostWrite` (l.440-444) already took upstream's form
  cleanly.
- **N4 — lab-only tests with the old `userID` arg and a bare `t.Context()`** (compile, then identity). After dropping
  the arg, wrap the ctx with the same subject the test passed before (`documentTestContextFor(t.Context(),
  "tenant-1")`, user = tenant = `tenant-1`): `document_reparse_test.go:344,357,679,870`, `fork_document_update_test.go:361,387`,
  `ingest_vision_toggle_test.go:25,38,63,74,83,92,119`, `document_dataset_update_r7_test.go:198`, `document_test.go:3280`,
  `document_toc_status_test.go:75`, `document_vision_status_test.go:100-471` (12 calls, `BatchUpdateDocumentStatus` lost
  `userID`, `b9d814f24`). **Vacuous-pass risk:** refusal pins that only check `err != nil` / a non-success code
  (e.g. L32 `TestForkReparse*` via `startParse`, `ingest_vision_toggle_test`) would pass on `ErrUnauthenticated` or a
  permission error if the ctx lacks identity; check each refusal pin asserts its own error (`forkrun.ErrNotAdmitted`,
  the refusal text), and re-run the L32 mutation checks named in `pbp_implementation_report.md` on one sample.
  The compiler enumerates the rest: `bash build.sh --test ./internal/service/document/... ./internal/handler/...`.
- **N5 — `chunk.go` `startParseDocumentsFunc` type and calls** (`internal/service/chunk/chunk.go:104-117,856-869`, its
  own conflict, other inventory): must take the 4-arg `StartParseDocuments`; E2 `ChunkService.Parse` keeps the L32
  batch guard + admission.
- **N6 — `StartParseDocuments` identity early return** (`document_parse.go:122-124`, `7dd0164fb`): runs before
  `GetDocumentStorageAddress`, `lockDocumentParse`, `checkForkKB` and the clear, so it never lands between a fork
  guard and its purge. Callers with identity: API `Ingest` (checked by `CheckResource` earlier), `ChunkService.Parse`
  (API), syncer via `syncDocumentParseContext`. The syncer mode has no request identity: every syncer path must go
  through `syncDocumentParseContext` (N3).
- **N7 — `connector.user_id` must be backfilled before the syncer auto-parses.** `syncDocumentParseContext` refuses a
  connector with empty `user_id`. The column (`84705f75c`) is backfilled from `tenant_id` by
  `resource_user_id_migration.go` (marker `v1.0.0.1`), which runs only under `--migrate`; the lab server start does not
  migrate (memory: "rc3 start does not migrate"). Deploy prerequisite: one `--migrate` with the app stopped, then
  check `SELECT COUNT(*) FROM connector WHERE user_id = ''` is 0. Same for `document.user_id` (owner from
  `created_by`).
- **N8 — `ensureKBFolder` now runs in its own transaction with `knowledgebase … FOR UPDATE`** (`fa813113e` #22021,
  "same lock order as dataset rename"; `newAFileFromKB` takes the tx). It is a separate transaction before
  `InsertDocument`'s, so the L18 order inside `InsertDocument` (document, knowledgebase, profile, config) is unchanged;
  but upload, empty, web and sync insert now lock the knowledgebase row twice in sequence. Re-run
  `TestUploadRacingDatasetDeleteDoesNotDeadlockOnMySQL` and `TestForkApplyRacingUploadAndPatchDoesNotDeadlockOnMySQL`
  (MySQL integration) after the merge; L18's writer list should name `ensureKBFolder`.
- **N9 — `RemoveDocumentKeepFile` now deletes engine data (`730f12ba4`).** Merged lines 345-380: compile types, then
  the lab fork guard + `Purge` (L24, unchanged, first), then task cleanup, then upstream's `deleteDocEngineData`
  (chunks by `doc_id`, metadata, `PublishDeleted`) before `deleteDocRecordWithCounters`. On a fork document this adds
  a native `DeleteChunks` on the Qdrant engine after the fork purge, the same sequence `deleteDocumentFull` already
  has (L17: "deletes by document, id or dataset, scoped by `kb_id` and verified after the delete" are native).
  `deleteDocEngineData` now fails closed on a metadata delete error (was best effort) and retries `DeleteChunks` once:
  a failure after the fork purge keeps the row with its fork output purged; a retry converges (L24 "A purge that
  fails partway … The caller fails, and a retry converges"). No lab change needed; pins: the 6 upstream tests of #11
  plus `TestForkRunLeaseRefusesDocumentRemovalFirst`, `TestFileDeleteRefusesALiveForkRunBeforeTheSourceGoes`.
- **N10 — `UpdateDocument` gains `validateDocumentName` (rune limit, extension, duplicate)** before the rename
  (`document_crud.go:136`); read-only, no fork guard on that route before or after. No interaction.
- **N11 — `UploadLocalDocuments` (`document_upload.go:31-38`, upstream early return on empty identity) and
  `DeleteDocuments` switched to `CheckResource`**: merged cleanly; the lab fork guards in `deleteDocumentFull` run
  after them. No interaction.

## Open decisions (operator)

1. **Upload/PATCH name limit bytes -> runes** (`6ece20514` #22020, silent in `handler/document.go:1053,1126,1150` and
   `validateDocumentName`): upstream now accepts up to 255 *characters* ("File name must be at most 255
   characters."); the fork refuses above 255 *bytes* ("File name must be 255 bytes or less.",
   `vision_sidecar/vendor/api/utils/validation_utils.py:1428`, `api/apps/restful_apis/document_api.py:654,722,770`).
   The upload routes are shared by fork-profile datasets, so a 100-character CJK name is accepted by the lab and
   refused by the fork. No L-number pins the byte rule and no lab test asserts the byte message. Options: take
   upstream (record the parity gap in L41) or keep the fork's byte check on the upload handlers for fork datasets.
2. **#7 placement of the connector-owner refusal**: inside `if input.AutoParse` after `publish()` (row kept, hash
   NULL, L32-sanctioned) vs. at the top of `Upsert` before staging (changes nothing). Recommendation: top of
   `Upsert` (one check for insert, update and skip paths), since the owner is known before any write.
3. **#10 upstream sync tests**: port the two fixture-bound tests onto `syncFixture` or drop them with reason.
4. **Cross-inventory dependency**: #16 and #18 assume the `internal/common/http.go` inventory takes upstream's
   `response.go` helpers (`RespondError`/`RespondSuccess`; `ResponseWithCodeData`, `SuccessWithData`, `ErrorWithCode`
   deleted by `a26066c87`; `data,omitempty`). If that inventory keeps the lab helpers, #16/#18 may stay ours. The fork
   wire (`SuccessNoMessage`, L38) belongs to that inventory; the merged handler still calls `ResponseWithCodeData` at
   `handler/document.go:718` (non-conflict, lab), which compiles only if http.go keeps it.

## Verification after resolution

- `bash build.sh --test ./internal/service/document/... ./internal/handler/... ./internal/service/chunk/...`
- Tagged typecheck: `bash build.sh --test-integration-go -run '^$' ./internal/service/document/...` (and manual/e2e).
- MySQL integration: the two lock-order pins in N8.
- Pins named above: `TestUploadsWriteTheForkSnapshot`, `TestUploadEmptyDocument_CreatesVirtualDocumentAndFileLink`,
  `TestInsertDocumentWritesNoDocumentWithoutItsSnapshot`, `TestForkDocumentConfigHasOneCreator`, the `TestSync*` set,
  `TestForkReparse*`, `TestForkApply*`, `TestForkPatchIsRefusedByName`,
  `TestApplyDatasetParserConfigHandlerReportsReparseRequired`.

## Addenda (caller check and remaining notes)

- CodeGraph callers (pre-merge index, non-test): `DocumentService.Ingest` <- `DocumentHandler.Ingest`
  (`handler/document.go:1401`, router l.310); `UpdateDatasetDocument` <- handler l.1730 (router l.405);
  `ApplyDatasetParserConfig` <- `handler/document_apply_parser_config.go:24` (router l.358);
  `BatchUpdateDocumentStatus` <- handler l.577 (router l.357). All of these already carry the v1.0.0 form in the merged
  tree. CodeGraph reports no method-value `[references]` for these four; the only one for `StartParseDocuments` is
  `chunk.go` (N5). The rest are tests (N1, N4).
- Row #5 order: the lab vision-toggle check (`ingestVisionToggle`) runs before upstream's permission loop. It checks
  only the shape (a non-boolean gives ARGUMENT_ERROR) and reads no data, so it is not a fork guard. This is the fork's
  `_run_sync` order, and D15 kept it. Do not move it behind the `CheckResource` loop.
- Silent in `document_ingest.go:16-18`: `ListIngestionTasks` dropped `userID`. `ingestionTaskSvc.ListByUser` became
  `List` (`7dd0164fb`), which takes the user from ctx (`ingestion_task_service.go:193-202`, `ErrUnauthenticated` when
  empty) and still filters by user id (`ListByUserID[AndDatasetID]`). No lab guard here and no change in scoping.
- Not verified (merge in progress): nothing was compiled. The CodeGraph index shows the pre-merge lab tip. I assumed
  `common.CodeUnauthorized`, `permission.ErrUnauthenticated` and `permission.WithIdentity` exist in the merged tree
  (they are in upstream code that merged cleanly).
