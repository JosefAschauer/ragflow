# D16 v1.0.0 merge — resolution log (worktree /home/jo/rf/ragflow_go-v100, branch lab/d16-v100)

Target: v1.0.0 (`db1cd5929`, 2026-11-06). Base rc3 `03c124615`. Lab tip `4a3e80608`. Plan: `d16_v100_plan.md` (r1 +
§10 operator decisions). 33 conflicted files, 59 hunks; 66 silent both-sides files (`d16_facts/silent.txt`).
Build root `/home/jo/rf/ragflow-go-lab/build-v100` (rc3 natives + office_oxide 0.1.16, archive
`native-linux-x86_64.tar.gz` sha256 `b2409e669a7efbb5380d2c4c8b51f9f0126edee97199a9dde496c7667ec4d48f`; go-mod seeded with
office_oxide/go v0.1.16, gorm postgres v1.5.7, infinity/go 20261105024148-2fffa346354f).

| file | hunk | resolution | attribution / note |
|---|---|---|---|
| internal/common/http.go | 1 | upstream (old helpers deleted; `common/response.go` is the one envelope path) + lab `SuccessNoMessage` (L38) + new lab `ForkJSONResult` (fork `get_json_result`: code, message, data always present; plan U1, O-f) | blend |
| internal/handler/error.go | 1 | ours (L30 retrieval-path MethodNotAllowed through `route.WriteMethodNotAllowed`, fork bytes) | lab |
| internal/dao/database.go | 1-2 (InitDB) | `InitDB` = upstream header (dialect switch: vastbase / MySQL `newMigrationAwareDialector`, per-dialect pool) + lab body (locked `migrateSchema(ctx, conn)`, server-path checks + `requireForkSettingsBackfill`); in the body `initializeSystemSettingsEE` -> upstream `SeedSystemSettings` (#21955, unlocked tail, both modes) and `modelProviderManager = …` dropped (#21749); upstream `buildVastbaseMetaDSN` kept | blend (plan U4) |
| internal/dao/database.go | 1-2 (model list) | one function `autoMigrateModels` (upstream name; its tests call it) holding the union: lab list (fork tables `ForkDatasetProfile`, `ForkDocumentConfig`, `ForkObjectInventory`, `ForkEnrichmentDecision`) + upstream `SkillSpace` (58 entries; upstream 54 and lab 57 both contained, checked by diffing the entity lists) | blend (r1 F7) |
| internal/dao/database.go | 3-5 (migrateSchema) | ours (every step on the lock connection `db`, L18/L38), loop over `autoMigrateModels()`; upstream's new `migrateResourceUserIDs(ctx, db)` (#21914, marker `v1.0.0.1`) added after `migrateConversationReferences`, before the fork settings steps; upstream's `migrateNameColumnWidths` runs in `RunMigrations(ctx, db)` | lab + upstream step |
| internal/dao/migration.go | 1 | ours (one classifier `isDuplicateColumnErr`, typed); extended with `isPostgresDuplicateObjectErr` for vastbase (upstream #20913 behaviour); the auto-merged upstream `pipeline_version_id` add (:521) and `TestIsDuplicateColumnErrorClassification` moved to it, MySQL cases now typed `*MySQLError` (plus a wrapped case and a text-only case that must not match) | lab (one path) |
| internal/admin/service.go | 1-2 | ours (L33 one bootstrap in `bootstrap.go`, L38 `createOwnerTenant` + owner-row defaults, U+2018 name); upstream's #22020 truncation ported into `createOwnerTenant` (`utility.TruncateRunes(nickname+ownerTenantNameSuffix, common.TenantNameLimit)`), so the admin create and `addTenantForAdmin` (bootstrap.go) both truncate | lab + upstream rule |
| internal/handler/dataset.go | 1 | upstream `operationLog.UserID = user.ID` first, then the lab fork-create branch (L31) unchanged | blend |
| internal/service/dataset/crud.go | 1 | upstream signature `CreateDataset(ctx, req)` (identity from ctx) + upstream unauthorized check, then the lab qdrant refusal (L18/L31), before any write | blend |
| internal/service/dataset/create_test.go | 1 | lab imports (`validate`), `permission` dropped; `TestCreateDataset_QdrantEngineWritesForkProfile` carries the identity in ctx and the refusal assertion now names the fork's message (vacuous-pass rule U2) | lab, adapted |
| internal/service/chunk/chunk.go | 1 | lab `forkGuard` (L30) + upstream `checkDatasetAccessFunc func(string) error` | blend |
| internal/service/chunk/chunk.go | 2 | upstream 4-arg `startParseDocumentsFunc` + lab `prepareForkReparseFunc` (L32) | blend |
| internal/service/chunk/chunk.go | 3 | lab deletion of `checkDuplicateIDs` (one helper `service.CheckDuplicateIDs`) + upstream `checkDatasetAccess(ctx, datasetID, op)` | blend |
| internal/service/chunk/chunk.go | 4 | upstream call without `userID` + lab `Admission: admission` (L32 batch admission; dropping it would re-admit per document) | blend (astra pass) |
| internal/service/document/document_upload.go | 1, 3, 4 | upstream `userID` (ctx identity) to `newDatasetDocument` + lab two-return `InsertDocument` (L18 fork snapshot, `docToRawMap(doc, forkConfig)`) | blend |
| internal/service/document/document_upload.go | 2 | upstream signature and identity return first, then the fork's duplicate-name refusal (D14); upstream's `UniqueFileName` auto-rename not taken (one path) | blend |
| internal/service/document/document_ingest.go | 1 | upstream signature `Ingest(ctx, req)` + lab vision-toggle shape check first (fork `_run_sync` order, L31) | blend |
| internal/service/document/document_ingest.go | 2 | ours (L32 batch guard + admission before the first clear, `toggleOnly` steps) with the 4-arg `StartParseDocuments` | lab, upstream signature |
| internal/service/document/sync_document.go | 1 (+ update path, post-write) | ours structure (L32 insert/publish/commit), 4-arg `StartParseDocuments`; upstream's connector-owner identity (`syncDocumentParseContext`, #21914/#21923) computed once at the top of `Upsert` when `AutoParse`, before anything is staged (operator O-b: a sync without an owner changes nothing); insert, update and the skip path's re-enqueue (`ensureSyncDocumentPostWrite`, only caller `Upsert`) use that ctx, so upstream's second derivation there is removed (one path) | blend (astra pass) |
| internal/service/document/sync_document_test.go | 1 | both imports (`forkrun`, `permission`) | both |
| internal/service/document/sync_document_test.go | 2-3 | ours (lab `syncFixture`, `TestSyncInsertEndStates`); the fixture's connector now carries `ID`/`UserID`/`TenantID` (`tenant-1`, the identity the old `StartParseDocuments` argument passed). Upstream's three new tests (operator O-c): `TestSyncDocumentParseContextUsesConnectorIdentity` kept as is; `TestSyncDocumentAutoParseRejectsMissingConnectorOwner` ported onto `syncFixture` (insert and changed-source update: the named refusal, `assertSyncUntouched`, no staged object); `TestSyncDocumentReenqueuesParseWithConnectorOwner` ported (skip-path re-enqueue: task `user_id` = connector owner) | lab + ported upstream |
| internal/service/document/document_test.go | 1 | both (lab L24/L39 tests; upstream `keepFileCleanupDocEngine` + six tests for #730f12ba4 keep-file engine cleanup) | both |
| internal/service/document/document_crud.go | 1 | lab `InsertDocument(ctx, doc, forkOverride) (map, error)` (L18 snapshot in the transaction) + upstream `doc.UserID = doc.CreatedBy` default as its first statement (#21914) | blend |
| internal/service/document/document_dataset_update.go | 1 | lab `revertStatusToggle` (F-V-2) + upstream signature and `CheckDocumentAccess(ctx, …)`; the L38 fork refusal further down is unchanged, after upstream's access and validation checks | blend |
| internal/service/document/document_dataset_update_test.go | 1 | upstream call + lab assertion (L34 "not supported yet") | blend |
| internal/service/document/document_apply_parser_config.go | 1 (+ lab helpers) | upstream signature `(ctx, datasetID)` + lab comment; lab `applyParserConfigRoute` and `applyForkDatasetParserConfig` drop `userID`/`permission.Subject` and check the grant with the ctx identity (upstream's own route does the same); the L38 re-check inside the fork transaction stays where it was | blend |
| internal/handler/document.go | 1 | upstream `RespondError` + lab `document.ValidationValue(value)` (L34 128-char Value cut); upstream PATCH branch (non-qdrant engines) only | blend |
| internal/handler/document_test.go | 1 | upstream fake signature + lab `f.patchResp` | blend |
| internal/handler/document_apply_parser_config.go | 1 | lab message (L38 `reparse_required_documents`) + upstream `RespondSuccess` | blend |
| internal/service/chat_session.go | 1-3 | imports union (`math/big`, `pyvalue`, `forkanswer`, `permission` once, upstream `permissionresponse`) | both |
| internal/service/chat_session.go | 4 | ours (no early `fail`; the lab's `fail` with the `ErrForkChat`/`LabError` frames stays after `sendBounded`); upstream's identity check (`UserIDFromContext`, `CodeUnauthorized`) placed right after the lab `fail`, before normalize, every write and the fork route | blend (astra pass) |
| internal/service/chat_session.go | 5 | ours (L37 split chain: session checks, `forkRoute`, `forkTurn`, then the upstream create) with upstream's 3-arg `createSessionForCompletion`; `forkTurnInput.userID` from the ctx identity | blend (astra pass) |
| internal/service/chat_session_test.go | 1-3 | upstream ctx identity + the lab's trailing `nil` forkBody | blend |
| internal/service/chat.go | 1-2 | upstream `ResolveInfo(permission.WithTenantID(ctx, tenantID), …)` (#22005) + lab `llmSettingModelType(llmSetting)` (fork `_validate_llm_id`; upstream's inline type loop not taken) | blend |
| internal/service/chat.go | 3 | lab doc comment + lab deletion of `checkDuplicateChatIDs` (one helper `CheckDuplicateIDs`) + upstream signature `BulkDeleteChats(ctx, req)` | blend |
| internal/service/chat.go | silent (lab code) | `updateChatREST`: the vision-pair normalizer resolves in upstream's `modelTenantID` (operator O-d; the fork used `current_user.id`, parity deviation recorded for L41); `normalizeModelPair` resolves through `permission.WithTenantID(ctx, tenantID)` (`ModelAccess` deleted upstream). `WithTenantID` keeps an authenticated tenant already in ctx, as upstream's own llm/rerank resolution does | lab adapted |
| internal/service/chat_channel.go | 1-2 | both fields/constructor values: lab `forkGuard` (L30/L37) + upstream `agentRunner` (#22031) | both |
| internal/service/chat_channel.go | 3 | upstream `stream, streamChan` (#22041) + lab trailing `nil` forkBody (channels are never served, L37); agent-bound channels return before the dialog guard, their retrieval is refused by the L30 adapter guard (operator O-e) | blend |
| internal/service/chat_channel_test.go | 1 | union of the AutoMigrate models (`UserCanvas` + `Tenant`) | both |
| internal/service/agent.go | 1 | imports union (`math`, `math/big`, `permission` once; gofmt orders them) | both |
| internal/handler/chat_session.go | 1 | `GetUser`/`userID` dropped (identity from ctx, #21904; the route sits behind `AuthMiddleware`); the lab's single raw-body read (L37 `forkBody`) kept, its error through `RespondError` | blend |
| internal/handler/chat_session.go | 2 | lab single-value decoder (L37) + upstream `RespondError` | blend |
| internal/handler/searchbot.go | 1 | theirs (adapter without `TenantID`, `StreamWithOptions` without a user, #22005); only the `hadError` declaration order differed; the lab's fork final frame (`message ""`, no success after an error, L30) is outside the hunk and unchanged | upstream |
| internal/handler/dify_retrieval_handler.go | 1-2 | both fields and constructor values: upstream `permissionChecker` (#21856) + lab `forkGuard` (L30); the merged `Retrieval` runs `CheckResource`, then the guard, before the embedding model | both |
| internal/handler/dify_retrieval_handler_test.go | 1 | upstream fixture (`permissionChecker: kbSvc`) + lab `forkGuard: noForkProfiles` | both |
| web/.../dataset-action-cell.tsx | 1 | upstream `DatasetActionCellProps` (#21908 `datasetEditButtonDisabled`) extended with the lab's `Partial<UseEnrichmentOverrideShowType>`; lab `useTranslation`; the lab enrichment-override button now `disabled={actionDisabled}` (the upstream edit gate covers the fork write too) | blend |
| web/.../parsing-status-cell.tsx | 1 | lab `DocumentIngestOption` type + upstream `datasetEditButtonDisabled` early return | blend |
| U1 sites (silent, lab code) | — | `fork_settings.go`: oversize body -> `RespondError`; `writeForkRouteError` answers `validate.RouteError` in the fork's envelope: new field `JSONResult` (set by `ServerErrorResponse` for 401 / index_not_found / generic, the fork's `get_json_result` branches, data null) -> `ForkJSONResult`, otherwise `Respond` (no data key: `get_error_data_result` / `get_result` errors); the lab answered every branch with `data:null` before (r1 F2). `fork_embedding_check.go`: body refusal -> `RespondError`; the answer in three envelopes (`ForkCheckAnswer.NotEffective` set by `CheckForkEmbedding`): success `SuccessNoMessage`, not_effective `ForkJSONResult`, else `RespondError`; the lab sent `message:"success"` on success and `data:null` on failures before (r1 F1). `symbol_maps.go`: `ForkJSONResult` (fork `get_json_result(data=sorted(...))`, data present when empty). `document.go:718` (lab projection failure) and dify's two guard 500s: `Respond` (lab-own answers) | lab, fork wire |
| silent compile breaks (lab code vs v1.0.0 API) | — | `internal/service/document/document_test.go`: the `both` take left the lab test's closing braces in the shared suffix; restored. `qdrant.DocEngine.RunSQL` follows the narrowed interface `(ctx, sql, format)` (#42da9923e). Providers are per user (#21740: `GetByTenantIDAndProviderName` removed): new lab helper `dao.TenantProviderByName` (the tenant owner's provider, upstream's ModelFactory / ingestion dispatch rule) used by `forkquery/route` `ProviderByTenantAndName`, `forkrun` `ChatModelResolver` and the vision model resolver; upstream's lookup matches the provider name case-insensitively. `ModelAccess` removed (#22005): `fork_index_model.go`, `dataset/fork_routes.go` `CreateForkDataset` (r1 F3) resolve through `permission.WithTenantID(ctx, tenantID)`; `lockAccessibleDatasetForUpdate` takes the identity from ctx. `chat_fork.go` `forkTurn` uses the 3-arg `createSessionForCompletion`. `handler/dataset.go` `CheckEmbedding` keeps `user` for the fork branch (upstream dropped it). `validate.RouteError` tests carry `JSONResult` | lab adapted |
| internal/handler/document.go (silent, #22020) | — | operator O-a: the three upload routes (local, empty, web) check names through one helper `uploadNameRefusal`: on the fork-profile engine the fork's 255-byte rule and message (`document_api.py:664,732,781`, `FILE_NAME_LEN_LIMIT`), otherwise upstream's 255 characters. Pin `TestUploadNameRefusalFollowsTheEngine` (new file `upload_name_limit_test.go`) | lab (fork parity) |
| U3 `user_id` on lab writers | — | `dataset/fork_routes.go` `CreateForkDataset` writes `UserID` (the creator, as upstream's create); lab-data importer `labdata/columns.go` knowledgebase/file `UserID = created_by`, else `tenant_id`, document `UserID = created_by` (upstream's backfill rule `migrateResourceUserIDs`); `InsertDocument` defaults it for every lab document insert. Pins `TestCreateForkDatasetWritesTheUserID`, `TestImportedResourcesCarryTheirOwner` | lab (operator O-g) |
| provider owner rule (tests) | — | route goldens (`golden_test.go` seed), `forkrun` chat/vision model fixtures seed the migrated shape (provider `user_id` = `tenant_id`, `user_tenant` table present). Pin `TestTenantProviderByNameReadsTheOwnersProvider` (owner's provider over a member's of the same name; no owner row -> `user_id = tenant_id`); mutation: the old tenant-only lookup returns the member's provider, the pin fails | lab |
| model list pin | — | `TestAutoMigrateModelsHoldsTheForkTablesAndUpstreams` (r1 F7) | lab |

## Verification so far (2026-11-07/08)

- Build: `bash build.sh --all` on `build-v100` (offline builder, private bin) exit 0; office_oxide 0.1.16 linked
  (`lib/v0.1.16/liboffice_oxide.a`), LLD 20.1.8 (`/usr/lib/llvm-20/bin/lld`); `--help` of `--api`, `--admin`, `--ingestor`,
  `--syncer` and the top-level usage all print. (Rebuilt again after the test rounds, see below.)
- Web (node_modules of the rc3 worktree; `package.json`/lock identical): `tsc --noEmit` 67 errors, none new by file and code
  against v1.0.0 (68) and the lab tip (75), so all pre-existing; `oxlint src` warnings only. Jest `src/pages/dataset/{dataset,setting}`: all pass except
  `setting/index.test.tsx` (suite does not load: i18next `initReactI18next` undefined) and `change-parser-dialog.test.tsx`
  (one case), both failing the same way on the lab tip and on v1.0.0 with these node_modules (pre-existing, environment).
- Test adaptation, document + chunk (implementer report `scratchpad/impl_tests_document_chunk.md`): 21 test files moved to the
  ctx identity; vacuous pins strengthened (notably `TestForkApplyChecksPermissionFirst` accepted the 401); the two ported sync
  tests needed the `kb-1` row; packages pass (CGO off), tagged tiers typecheck. Mutations (identity removed / guard removed),
  all killed: L32 `TestForkReparseRefusalLeavesTheDocumentUntouched`, L38 `TestForkPatchIsRefusedByName`, L38
  `TestForkApplyChecksPermissionFirst`, L30 `TestRetrievalTestRefusesForkProfileDatasets`.
- Silent-blend hunt (`d16_silent_blend_hunt.md`): no lab line lost, no upstream write or model call ahead of a fork guard,
  no lost call edge into forkrun/forkquery/leases. F1 (upstream comment in `build.sh:28-31` claims enterprise sources in
  this tree; inherited, logged, not changed). F2 fixed: `GetOwnerByTenantID` now answers a synthetic owner
  (`user_id = tenant_id`) instead of not-found, so `dao.TenantDefaultModels`' not-found branch was dead (removed; same
  result) and the `TenantProviderByName` comment was corrected. S1 verified in ragflow_p1 and registered as RC-126
  (dataset rename orphans the `.knowledgebase` folder; fork and lab). Note: upstream's dataset-wide stop (`cancel_all`)
  reaches fork documents through the same stop transition as the per-document stop (smoke after deploy).
- Test adaptation, service + dataset + handler + ingestion/service (implementer report
  `scratchpad/impl_tests_service_handler.md`): tests carry the ctx identity (also where a tenant argument stayed:
  `CreateForkDataset`/`UpdateForkDataset` check access from ctx); `ListTenantAddedModels` -> `ListModelsForUserInTenant`;
  provider fixtures in the migrated shape; channel pin got the stream case; 12 mutants killed (identity removed /
  guard removed / channel owner mutated). Remaining handler failure `TestForkCheckRouteHandsOverAndAnswers` pinned the
  old lab drift (`data:null` on the failure branch); its expectation now follows the fork (`get_error_data_result`, no
  data key). New envelope pins `TestForkCheckRouteAnswersInTheForksEnvelopes`, `TestForkRouteErrorEnvelopes`; with
  `TestUploadNameRefusalFollowsTheEngine` mutation-killed (JSONResult branch off, NotEffective branch off, success via
  `RespondSuccess`, fork byte rule off: each fails its pin; files restored byte for byte).
- Native unit tier (`GO_LAB_BUILD=…/build-v100 bash docker/go-lab-test.sh ./...`): 155 packages ok, two upstream tests
  failed on the lab's fork guards (`TestDatasetNavigation_MaxDocsCannotExceedCap` #b6b453191,
  `TestRetrievalAcceptsWindowsAtTheCap` #21907: "fork guard: no database"); both now use the packages' guard fixtures
  (`datasetDB(t)`, `newTestRetrievalService`) and pass natively.
- Tagged tiers (`build.sh --test-{integration-go,manual,e2e} -run '^$' ./...`): integration and manual compile
  (`test/api` fails at runtime only: its `TestMain` logs in to a live server, the builder has no network); e2e fails to
  compile only in `internal/ingestion/task/pipeline_e2e_test.go` (`NewEngine` without ctx), broken in upstream itself
  (L38 records the same for rc3; v1.0.0 still has it).
- Diff review, astra one pass (`review_d16_diff_astra_r1.md`): SHIP, no defect in the six units. Observations recorded:
  OBS-1 (pre-existing) `SuccessNoMessage` writes `data:null` when data is nil, the fork's `get_result` omits the key
  (no known caller succeeds with nil data; not changed); OBS-2 the owner refusal at the top of `Upsert` also refuses an
  unchanged document of a connector without an owner (upstream refuses only when a parse is queued): the operator's
  "changes nothing" decision; after the deploy's `--migrate` every connector has a `user_id`; OBS-3 the migrate lock
  is held on its own session while the steps run on the pool (pre-existing, L18).
- Migrate dry run (`d16_migrate_dry_run.md`): lab DB copy (one `--single-transaction` dump), `--migrate` with the
  build-v100 binary: exit 0, marker `v1.0.0-rc3.dev7` -> `v1.0.0.1`, only additions/widenings, `user_id` backfilled on
  every row, fork tables byte-identical, 15 `system_settings` seeds; second run identical; five MySQL pins pass (migrate
  lock, add-column race, upload/apply lock order). The lab has no connector rows (connector backfill untested on data).
- Invariant verification (`d16_invariant_verification.md`): no pin or guard site lost (150 -> 151), every new v1.0.0
  entry reaches a fork guard or touches no fork data. One regression R1 fixed: the document rename
  (`validateDocumentName`, PUT /documents/:id) took upstream's 255 characters; on the fork-profile engine it keeps the
  fork's 255 bytes (pin `TestRenameNameLimitFollowsTheEngine`, mutation: the fork branch off fails it). L41 written from
  its §5.
