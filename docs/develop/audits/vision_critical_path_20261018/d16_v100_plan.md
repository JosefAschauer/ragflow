# D16 plan: merge upstream v1.0.0 into the lab (r1, 2026-11-07; amended after review_d16_plan_r1.md)

Status: reviewed once (codex `TIER: regular`, gpt-6.1-sol, SHIP WITH FIXES; dispositions §12); operator decisions
§10 recorded. Binding for the resolution. Brief:
`d16_v100_brief.md`. Inventories (enumeration deliverables, read-only): `d16_facts/inv_document.md` (18 hunks),
`d16_facts/inv_chat.md` (22), `d16_facts/inv_dao_admin_dataset_web.md` (19), `d16_facts/facts_schema_deps.md`
(schema, natives, packaging). Per-hunk log to come: `d16_v100_merge_log.md`.

## 1. Hard facts (verified 2026-11-07)

- Worktree `/home/jo/rf/ragflow_go-v100`, branch `lab/d16-v100` at lab tip `4a3e80608`;
  `git merge --no-ff --no-commit v1.0.0` (`db1cd5929`) in progress; merge base rc3 `03c124615`. zdiff3 + rerere
  (preimages recorded, nothing auto-resolved). Nothing committed, nothing in the main checkout touched, nothing deployed.
- 33 conflicted files, **59 hunks** (marker count; the three inventories add up to 18 + 22 + 19). 99 files changed on
  both sides; 66 merged silently (`d16_facts/silent.txt`). v1.0.0 deletes or renames no lab-edited file and changes
  nothing under `vision_sidecar/`.
- The worktree CodeGraph index is the pre-merge lab tip (callers on the lab side are exact; re-sync after the merge
  commit). `codegraph callers StartParseDocuments`: API `Ingest`, `startParse`, sync insert/update/post-write and tests;
  plus the `chunk.go` function value `startParseDocumentsFunc`. No ingestor, forkrun or VG caller.
- The dominant upstream change is **identity from the request context** (#21892 `42fc0bac4`, #21904 `ff985091f`,
  #21923 `7dd0164fb`, #22005 `b9d814f24`, #21856 `e9b1b6b48`): service methods lose `userID`/`tenantID` arguments,
  `permission.Subject` and `service.ModelAccess` are deleted, `permission.UserIDFromContext(ctx) == ""` returns
  `ErrUnauthenticated`/`CodeUnauthorized`. Second: **response helpers** (#21858 `a26066c87`): `SuccessWithData`,
  `ErrorWithCode`, `ResponseWithCodeData`, `ResponseWithHttpCodeData`, … deleted; `common/response.go`
  `Respond`/`RespondError`/`RespondSuccess` with `data` emitted only for non-nil struct/array/map/slice.
- Schema (`facts_schema_deps.md` §1): v1.0.0 only adds or widens. `user_id varchar(32) NOT NULL DEFAULT ''` + index on
  13 resource tables (#21914) and the backfill `migrateResourceUserIDs` (marker `v1.0.0.1`, sorts after
  `v1.0.0-rc3.dev7`); `migrateNameColumnWidths` (#22020: `pipeline_operation_log.pipeline_title` 32 -> 255,
  `tenant.name` 100 -> 128); `pipeline_operation_log.pipeline_version_id` (#21916); `skill_spaces`; `SeedSystemSettings`
  (#21955, insert-missing from `conf/system_settings.json`, every start, unlocked). Nothing dropped or renamed, so no
  new `schema_divergent` case at the sidecar boundary (Peewee declares none of the new columns; inserts get `''`).
  Readers of the new `user_id`: on resource tables only `DocumentDAO.CountByUserID` (upload quota,
  `file/file_upload.go:292`); permission checks on datasets/documents read `tenant_id`/`created_by`/`user_tenant`
  (`git grep` over v1.0.0 `internal`, non-test).
- Natives (`facts_schema_deps.md` §2): only office_oxide changes, 0.1.12 -> 0.1.16 (go.mod; no upstream digest). ORT
  1.29.0-patch2, pdfium 7809, pdf_oxide 0.3.73 and linker selection unchanged. Every existing build root holds 0.1.12;
  `build.sh` wipes a mismatching native dir and then downloads (fails offline after the wipe). `internal/binding/cpp`
  changed (13 files): build with `--all` on a new root. The lab tip's only `build.sh` change (`--migrate` in `run()`)
  merged cleanly. `web/package.json`, lock and `vite.config.ts` unchanged on both sides (no orphan audit needed).
- Lab constraint: P5 run 2 is parsing TCM in the lab and owns the ingestor until it drains (brief). The api/admin/
  ingestor apps bind-mount the main checkout's `build/bin/ragflow_server` and `conf/` (docker inspect,
  `facts_schema_deps.md` §3). Therefore nothing from `lab/d16-v100` lands in the main checkout (no merge into
  `spike/go-qdrant-rc1`, no checkout there, no shared `build/bin`) until the deploy window (§9). The build uses a
  private root and a private bin.
- Production `/home/jo/rf/ragflow_p1` and its containers: read-only. localhost:6333 is production Qdrant.

## 2. Method (D15 §2, unchanged)

Merge-over-replay; lab code authoritative, upstream merged in; one logged resolution per hunk (lab / upstream /
blend). Order: §4 cross-cutting units first (they fix the target API every hunk compiles against), then the Go
conflicts in invariant order (dao -> document -> chunk/dataset -> chat -> handlers/tests), then compile fixes outside
the markers (§5), then the silent-blend hunt (§6), then web. Upstream defects inherited from v1.0.0 are logged as
upstream; a fork-derived defect that also exists in ragflow_p1 goes to `production_bug_register.md` the same session.

## 3. Decision rules (D15 §3, unchanged)

Fork guards stay and upstream permission/identity/validation checks run before them; every new upstream early
return, branch or lock in front of a guard is checked against it. Lab semantics pinned by invariants win. Upstream
signature changes are taken and lab callers adapt (identity moves into ctx: `permission.WithIdentity` /
`WithTenantID`). Two implementations of one thing converge to one.

## 4. Cross-cutting units (decided once, before the hunks)

### U1. Response helpers (blocks ~10 hunks in three inventories)

Take upstream's `common/response.go` and delete the old helpers (one envelope path). Keep the lab's
`noMessageResponse`/`SuccessNoMessage` (L38: the fork's `get_result` success envelope). Add one lab writer for the
fork's `get_json_result` shape, `ForkJSONResult(c, httpCode, code, message, data)`, which always emits
`{"code","message","data"}` (data may be `null`/`false`), because `Respond` drops nil and scalar data. Site table
(every lab call of a deleted helper in the merged tree; each mapped to the fork helper it mirrors):

| site | mirrors | new call |
|---|---|---|
| `handler/fork_embedding_check.go:112` (check_embedding result; r1 F1) | three envelopes (`dataset_api.py:1463-1468`): `True` -> `get_result(data)`; `not_effective` -> `get_json_result(code, message, data)`; else -> `get_error_data_result(message)` | `ForkCheckAnswer` gains an envelope field set by `CheckForkEmbedding` (`service/dataset/fork_embedding_check.go:138-152`); handler: `SuccessNoMessage` / `ForkJSONResult` / `RespondError`. Fixes two lab drifts (success sent `message:"success"`, failures sent `data:null`); key-presence pins per branch |
| `handler/fork_embedding_check.go:98` (`embd_id` refusal) | `get_error_data_result` (no `data`) | `RespondError` |
| `handler/fork_settings.go:35,47` (body / validation refusals; r1 F2) | `validate.RouteError` stands for several envelopes (`forksettings/validate/route.go:105-115`): `ServerErrorResponse` 401 / index_not_found / generic = `get_json_result` (`data:null`; 401 as HTTP status), string not_found = `get_error_data_result` (no `data`); `DatasetRouteError` 101 = `{code,message}` | `RouteError` gets an envelope variant (keeps `Status`); handler writes `ForkJSONResult` or `RespondError` by variant; one pin per branch (key presence + HTTP status) |
| `handler/fork_settings.go:50`, `dify_retrieval_handler.go:266,270` (lab 500s) | lab-own, no fork byte contract | `Respond`/`RespondError` |
| `handler/error.go` hunk (retrieval MethodNotAllowed) | fork `server_error_response` bytes via `route.WriteMethodNotAllowed` | ours, unchanged |
| `handler/document.go:718` | read the site; fork helper decides | per site |
| `handler/document.go:1746,1748` (upstream PATCH branch, non-qdrant only) | upstream route | `RespondError` + `ValidationValue` (L34) |
| `handler/document_apply_parser_config.go:35,37` | upstream route (L38 message) | `RespondSuccess(c, result, message)` |
| `handler/chat_session.go` H1/H2 (decode errors) | `{code,message}` as before | `RespondError` |
| `handler/symbol_maps.go:70` | lab route | `RespondSuccess`/`RespondError` |

The full list is re-enumerated by the compiler after U1 (`build.sh --test ./internal/handler/...`); every new site is
added to this table in the merge log with its mirror. Pins: an existing golden or handler test per fork-wire site
(`SuccessNoMessage` sites, check_embedding with `data: null`), byte-compared.

### U2. Identity-from-context adaptation of lab code

- Signatures: take upstream's everywhere (`StartParseDocuments(ctx, doc, kb, opts)` and `chunk.go`
  `startParseDocumentsFunc` in one change; `Ingest(ctx, req)`; `UpdateDatasetDocument(ctx, ds, doc, req, present)`;
  `ApplyDatasetParserConfig(ctx, ds)`; `CreateDataset(ctx, req)`; `ChatCompletions` without `userID` + the lab's
  trailing `forkBody`; `createSessionForCompletion(ctx, chatID, dialog)`; `BulkDeleteChats(ctx, req)`;
  `HandleIncomingMessage(ctx, msg, onDelta)`; `CheckResource(ctx, ref, op)`).
- Lab code outside the markers that breaks: `fork_apply_parser_config.go:40,133` and
  `document_apply_parser_config.go:193-214` (`Subject` -> ctx; the L38 grant re-check stays in place), `chat_fork.go:190`,
  `chat.go` `updateChatREST`/`normalizeModelPair`, `service/dataset/fork_routes.go:256` (`CreateForkDataset`, 4-arg `ResolveInfo` with `ModelAccess`; r1 F3), `fork_index_model.go:39` (`ModelAccess` -> `permission.WithTenantID(ctx,
  tenantID)`, L36 anchor), `handler/dataset.go` `CheckEmbedding` (fork branch needs `userID`: take it from
  `permission.UserIDFromContext(c.Request.Context())` with the empty check before the fork branch).
- `permission.WithTenantID` keeps an authenticated tenant already in ctx (v1.0.0 `permission/types.go:46-51`): a lab site that
  must resolve in a *different* tenant than the request's (none known; the ingestor's `fork_index_model` runs without a
  request identity) cannot use it; each adapted site states which tenant it means (r1 F3).
- Tests: every lab test that passed a user/tenant argument puts the same identity into ctx
  (`documentTestContextFor`, `withDatasetTestContext`, `permission.WithIdentity`); handler fork tests set the request
  context as well as `c.Set("user")`. Lists: `inv_document.md` N1/N4, `inv_chat.md` N2, `inv_dao…` §7/§9, plus (r1 F4) `fork_snapshot_test.go:225`
  (`convertFiles` userID), `fork_apply_mysql_integration_test.go:117` (`WithSubject`),
  `lock_order_mysql_integration_test.go:133` (`DeleteDatasets` 3-arg), `handler/dify_retrieval_fork_test.go:49,64,69` mocks.
- **Vacuous-pass rule** (the merge's main test risk): an identity-less ctx now fails with `ErrUnauthenticated` or a
  permission error before any fork refusal. Every adapted refusal pin asserts its specific error (refusal text,
  `forkrun.ErrNotAdmitted`, `dao.ErrFork*`, code), never only `err != nil`/non-success. Mutation check, one pin per guard
  family, both mutants: (a) identity removed -> the pin fails with a different error; (b) guard removed -> the pin fails.
  Families: L30 retrieval (`TestDifyRetrievalRefusesForkProfileDatasets`, `TestSearchBotAskNamesTheForkRefusal`), L31
  settings (`TestCreateDataset_QdrantEngineWritesForkProfile` + one fork_settings refusal), L32 admission (one
  `TestForkReparse*`), L37 chat (`TestChannelMessageRefusesForkChatBeforeTheSession`, a handler `chat_fork_test` pin),
  L38 (`TestForkPatchIsRefusedByName`, `TestForkApplyChecksPermissionFirst`).

### U3. `user_id` on lab writers (new column, upstream reader `CountByUserID`)

Writers that create resource rows without `UserID`: `forkquery/labdata/columns.go:211` (knowledgebase), `:241`
(document), `:267` (file); `service/dataset/fork_routes.go:279` (fork dataset create). `InsertDocument` gets upstream's
`doc.UserID = doc.CreatedBy` default (hunk), so every lab document insert through it is covered; `admitDocuments`
(`forkrun/admit.go:199`) updates existing documents only. Proposal: set `UserID` as upstream does (the creating user;
`created_by`), one pin per writer. The sidecar writes none of these tables in any worker mode (L15: Go is the single
mutation applier; to be re-confirmed by grep over the sidecar's lab modules, O3).

### U4. Migrate assembly (`database.go`, `migration.go`)

`InitDB` = upstream header (dialect switch, pool settings) + lab body (locked `migrateSchema` on the passed `db`,
`requireForkSettingsBackfill` on the server path). Changes inside the lab body: `initializeSystemSettingsEE` ->
`SeedSystemSettings(ctx, DB)` (unlocked tail, both modes, as upstream); delete `modelProviderManager = …` (#21749);
one model-list function named `autoMigrateModels` (upstream tests call it) holding the **union** of both lists: the
lab's (incl. `ForkDatasetProfile`, `ForkDocumentConfig`, `ForkObjectInventory`, `ForkEnrichmentDecision`) and
upstream's (incl. `SkillSpace`); pin on its contents (every fork model present) (r1 F7). `migrateSchema` gains
`migrateResourceUserIDs(ctx, db)` after `migrateConversationReferences`, before the fork settings steps; upstream's
`migrateNameColumnWidths` runs inside `RunMigrations` on `db`. `migration.go`: ours (one 1060 classifier
`isDuplicateColumnErr`, extended with `|| isPostgresDuplicateObjectErr(err)`); the auto-merged
`migration.go:521` and `migration_test.go:145` move to it (test cases become `*mysql.MySQLError{Number: 1060}`).
Gaps recorded, not fixed: `withMigrateLock` locks only on MySQL (a vastbase migrate runs unlocked; lab is MySQL-only);
`SeedSystemSettings` is a read-then-insert without conflict clause, so processes starting together on a DB missing a
seed row race (upstream gap; neutralized by the deploy order in §9).

## 5. Per-file proposals

The inventories hold the per-hunk detail; the plan takes their proposals with the amendments below.

| file (hunks) | proposal | amendment / reason |
|---|---|---|
| dao/database.go (5) | U4 | — |
| dao/migration.go (1) | ours + U4 fixups | — |
| service/document/document_upload.go (4) | upstream `userID` to `newDatasetDocument` + lab two-return `InsertDocument` (L18); `UploadEmptyDocument`: upstream identity return, then the fork's duplicate-name refusal (D14), no `UniqueFileName` | — |
| document_ingest.go (2) | upstream signature; lab vision-toggle shape check first (fork `_run_sync` order), L32 batch guard + admission kept; `StartParseDocuments` 4-arg | — |
| sync_document.go (1) + N3 | ours structure; connector-owner context `syncDocumentParseContext` | **amended (O-b):** computed once at the top of `Upsert` when `AutoParse`, before staging, so a sync without a connector owner changes nothing (L32 "changes nothing"); insert and update paths reuse it |
| sync_document_test.go (3) | ours; lab fixture `input()` sets `Connector{UserID, TenantID}`; upstream's three new tests: keep `TestSyncDocumentParseContextUsesConnectorIdentity`, port the other two onto `syncFixture` (missing owner -> no row, no task, no object; skip-path re-enqueue -> task `user_id` = connector owner) | O-c |
| document_test.go (1) | both | — |
| document_crud.go (1) | lab `InsertDocument` + upstream `UserID` default first | — |
| document_dataset_update(.go, _test.go) (2) | lab `revertStatusToggle` + upstream signature; test: upstream call + lab assertion | — |
| document_apply_parser_config.go (1) + handler (1) | upstream signature; lab helpers drop `userID`/`Subject` (U2); handler U1 | — |
| handler/document.go (1), document_test.go (1) | U1; fake with upstream signature + `f.patchResp` | — |
| service/chunk/chunk.go (4) | lab `forkGuard`, `prepareForkReparseFunc`, `Admission: admission` (L30/L32) + upstream signatures; `checkDuplicateIDs` stays deleted | astra pass on hunk 4 |
| service/dataset/crud.go (1), create_test.go (1) | upstream ctx signature, lab fork refusal after the unauthorized check; test with `withDatasetTestContext` | — |
| handler/dataset.go (1) | upstream `operationLog.UserID`, then the lab fork branch | `CheckEmbedding` silent break (U2) |
| admin/service.go (2) | ours (L33/L38 `createOwnerTenant`, U+2018 name, one bootstrap); port upstream's `TruncateRunes(…, TenantNameLimit)` into `createOwnerTenant` | — |
| common/http.go (1) | U1 | — |
| handler/error.go (1) | ours (L30 `route.WriteMethodNotAllowed`) | — |
| service/chat_session.go (5), _test (3) | imports union; lab `fail` then upstream's identity check (before any write, before `forkRoute`); lab split session chain with 3-arg create; tests upstream ctx + trailing `nil` | astra pass S4/S5 |
| service/chat.go (3) | lab `llmSettingModelType` with `ResolveInfo(permission.WithTenantID(ctx, tenantID), …)`; `BulkDeleteChats(ctx, req)`, `checkDuplicateChatIDs` stays deleted | O-d for the vision pairs |
| service/chat_channel.go (3), _test (1) | both fields (`forkGuard`, `agentRunner`); `ChatCompletions(…, stream, streamChan, nil)`; test models union | O-e |
| service/agent.go (1) | imports union | — |
| handler/chat_session.go (2) | drop `GetUser`; keep the raw-body read and single-value decoder (L37) with `RespondError` | — |
| handler/searchbot.go (1) | theirs (declaration order only; the fork final frame survived outside the hunk) | — |
| handler/dify_retrieval_handler(.go, _test) (3) | both fields; `CheckResource` then the guard (merged order already right); test sets both | — |
| web dataset-action-cell.tsx, parsing-status-cell.tsx (2) | upstream `datasetEditButtonDisabled` gate + lab `DocumentIngestOption`, enrichment props | the lab enrichment-override button gets `disabled={actionDisabled}` |

## 6. Silent-blend hunt (66 files, `d16_facts/silent.txt`)

Method per file, D15 §6: (1) `git diff 4a3e80608 -- <file>` on the result, hunk by hunk, for lost lab lines and
upstream code placed before a lab guard; (2) CodeGraph pre (main checkout index = lab tip) vs post (worktree,
re-synced after resolution): vanished functions in lab-touched files, lost call edges into fork guards, forkrun,
leases, forkquery; (3) every new early return in a guard-holding function; (4) Serena `find_referencing_symbols` for
interface methods and method values (`documentServiceIface`, `dao.ForkGuard` values, `startParseDocumentsFunc`,
`checkDatasetAccessFunc`, `purgeTaskState`). Guard-bearing files not yet read by an inventory, each checked by name:
`agent/tool/dataset_navigation.go`, `agent/tool/retrieval_nlp.go`, `service/dataset/{search,metadata,update,helpers}.go`,
`service/connector.go`, `service/nlp/retrieval.go`, `service/file/file_delete.go`, `ingestion/service/ingestion_service.go`,
`ingestion/task/pipeline_executor.go`, `router/router.go`, `engine/kvrocks/redis.go`, `service/ask_service.go`,
`service/bot_completion.go`, `service/document/{document_parse,file2document}.go`, `service/ingestion_task_service.go`,
`service/user.go`, `web/src/pages/dataset/setting/index.tsx` (routes fork datasets away from the upstream settings
page; r1 F5), `dao/{kb,user_tenant}.go`, `entity/{dataset,document}.go`, `server/{api/server.go,config.go,
config/environments.go}`. Already read: `chat_pipeline.go` (L36 order holds), `document_parse.go` (identity return
before the lock and the guard), `searchbot.go` final frame. Upstream host-guard changes (#21949 `ALLOW_ANY_HOST`,
#22072) are read against the lab's egress URLs (L14 forwarder; `docker/.env` `ALLOW_ANY_HOST=0`).

## 7. Schema effects and the migrate dry run

- Dry run (D15 §8.6 method): copy of the lab MySQL into a throwaway MySQL (same image digest, internal network, no
  ports), `--migrate` with the v1.0.0 binary, twice if the first fails. Before: list missing `system_settings` seed
  names; count rows with empty `created_by`/`tenant_id` on the 13 tables. After: marker `v1.0.0.1`; every name in `conf/system_settings.json` present (the seeder only warns on a missing or
  unreadable seed file, `dao/system_settings_seed.go:51-59`; r1 F6); `pipeline_operation_log.pipeline_version_id` and
  `skill_spaces` present; `user_id` non-empty
  on every row that has an owner or tenant (`SELECT COUNT(*) … WHERE user_id = ''` per table, expected 0 where a source
  exists), in particular `connector` (the syncer refuses auto-parse for an empty connector owner, `inv_document.md` N7);
  `tenant.name`/`pipeline_title` widths; fork tables (`fork_dataset_profile`, `fork_document_config`,
  `fork_object_inventory`, `tenant_model`, `user_tenant`) byte-identical; expected extra index
  `idx_chat_channel_agent_id` beside the Peewee one (same column set) recorded, not "fixed". Integration pins
  `TestConcurrentMigratesRunOneAfterTheOtherOnMySQL`, `TestMigrateStopsWhenItsLockSessionDies` with the full
  v1.0.0 `migrateSchema`.
- Sidecar: one answer worker against the migrated copy (lab-runtime image) and `LabTenantDefaultsTests`; host tests on
  named files only, `python3 -B`; `python3 -B vision_sidecar/vendor_tool.py verify`.

## 8. Verification (each observed, not assumed)

1. Build root `GO_LAB_BUILD=/home/jo/rf/ragflow-go-lab/build-v100`: native/script-cache/deps copied from `build-rc3`,
   office_oxide 0.1.16 archive downloaded on the host (network step, operator OK) with its sha256 recorded; shared
   go-mod seeded with office_oxide/go v0.1.16, gorm postgres v1.5.7, infinity/go `20261105024148-2fffa346354f`; private
   bin. `bash build.sh --all`; LLD 20 selected; `--help` of api, admin, ingestor, syncer.
2. Unit tier on the touched packages, then `bash build.sh --test` (all); each failure triaged (merge regression / pin of
   superseded behaviour / upstream defect) and logged.
3. Tagged tiers typecheck: `build.sh --test-{integration-go,manual,e2e} -run '^$' ./...` (L38; v1.0.0 adds
   `vastbase_meta_integration_test.go`).
4. U2 vacuous-pass mutations (both mutants per family) recorded in the merge log.
5. MySQL integration (throwaway MySQL): lock pins `TestUploadRacingDatasetDeleteDoesNotDeadlockOnMySQL`,
   `TestForkApplyRacingUploadAndPatchDoesNotDeadlockOnMySQL` (`ensureKBFolder` now locks `knowledgebase FOR UPDATE` in its
   own transaction before `InsertDocument`'s, #22021), the migrate pins of §7, `lock_order_mysql_integration_test.go`.
6. `TestChannelMessageRefusesForkChatBeforeTheSession` with a fixture that grants `validateChannelBinding`, plus a
   stream case (`onDelta != nil`): same apology, no session write.
7. Web: `npm run lint`, `npm run type-check`, touched tests (`parsing-status-cell.test.tsx`, dataset table tests, `dataset/setting/index.test.tsx`).
8. Wiring suite (both halves), sidecar suites (§7).
9. `rebase-invariant-verifier` subagent against L1-L40 on the merge commit.
10. Review: one astra diff pass (TIER complex), narrow: `database.go` InitDB reassembly + `migrateResourceUserIDs`
    placement, U1 fork-envelope wire sites, `chat_session.go` S4/S5, `sync_document.go` owner placement, `chunk.go`
    hunk 4. Everything else: sol (TIER regular). Two rounds at most.

## 9. Deploy (after P5's parse drains; operator window)

Stop admission, wait for no ingestion RUNNING, stop api, ingestor, admin, syncer and every sidecar worker; back up
binary, live `conf/` and DB. Merge `lab/d16-v100` into `spike/go-qdrant-rc1` (conf/ and the binary change together:
both are bind-mounted from the main checkout). Install the binary; one `--migrate` (seeds `system_settings` and
backfills `user_id` before any server process starts, which also removes the seed race); check `connector.user_id`
empty count = 0; then start api/ingestor/admin/syncer and workers. Rollback = DB restore + old binary + old `conf/`
(an rc3 binary does not know marker `v1.0.0.1`). Smoke: one retrieval per test dataset, token count non-zero, log scan
`byte drift|traceback|panic`. Record: ledger checkpoint, `project_rebase_history` memory, L41 in the rebase prompt,
register sweep.

## 10. Operator decisions (2026-11-07, all as recommended)

- O-a Name limit (#22020): the fork's 255-byte rule for fork-profile datasets (L31 "the fork's validators"),
  upstream's 255-character rule elsewhere; one pin each.
- O-b Connector-owner refusal at the top of `Upsert` (a sync without an owner changes nothing).
- O-c Upstream sync tests: two ported onto `syncFixture`, `TestSyncDocumentParseContextUsesConnectorIdentity` kept.
- O-d Vision-pair normalizer on chat PUT/PATCH resolves in upstream's `modelTenantID` (one rule in the function);
  parity deviation from the fork's `current_user.id` recorded in L41.
- O-e Agent-bound channels: no new guard; L30's entry list names the channel agent path (covered by the adapter).
- O-f `ForkJSONResult` writer for the fork's `get_json_result` sites (U1, F1/F2).
- O-g `user_id` set on lab writers as upstream does (U3).
- O-h ee-only billing bypass on fork dataset create: note only.
- O-i Download of office_oxide 0.1.16 and the three Go modules on the host: approved.

## 11. Impact checked

CodeGraph (worktree index, pre-merge lab tip): `StartParseDocuments` (above), `CreateDataset` (33 callers; only the
lab create test adapts), `ChatCompletions` (handler, channel, tests; `chat_fork_test.go:336` found by grep, missed by
CodeGraph), `createSessionForCompletion` (`ChatCompletions`, `forkTurn`), `BulkDeleteChats`, `HandleIncomingMessage`,
`Ingest`, `UpdateDatasetDocument`, `ApplyDatasetParserConfig`, `BatchUpdateDocumentStatus` (handlers already in the
v1.0.0 form). Method values: `startParseDocumentsFunc`, `checkDatasetAccessFunc` (chunk tests). Serena runs in §6 on
the re-synced index. Every symbol a resolution changes gets `codegraph impact` before the edit; the index is re-synced
after the merge commit.

## 12. Review r1 disposition (`scratchpad/review_d16_plan_r1.md`, gpt-6.1-sol; codex NO-SHIP, reviewer agent SHIP WITH FIXES)

| # | verified by the main session | change |
|---|---|---|
| F1 | ragflow_p1 `dataset_api.py:1463-1468` three envelopes; `fork_embedding_check.go:138-152` one `ForkCheckAnswer` shape | U1 row, envelope field + key pins |
| F2 | `validate/route.go:105-115` branches | U1 row, `RouteError` variant |
| F3 | `fork_routes.go:256` `ModelAccess`; v1.0.0 `permission/types.go:46-51` `WithTenantID` keeps an existing tenant | U2 |
| F4 | sites listed by the reviewer | U2 test list (the compiler re-enumerates) |
| F5 | silent file `web/src/pages/dataset/setting/index.tsx` | §6, §8.7 |
| F6 | `system_settings_seed.go:51-59` warns only | §7 postconditions |
| F7 | lab `migrateModels` (HEAD database.go:224, :282-285) vs v1.0.0 `autoMigrateModels` (:246, :287) | U4 union + pin |

Q1 (U1 site list complete), Q3 (migrate order, lock, server-path check) and Q5 (§6 list) passed. Round 2 not run: the
fixes are concrete edits to the units, each verified above; the diff passes (§8.10) re-check them in code.
