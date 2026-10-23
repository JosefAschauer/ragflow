# D14 rc2 merge — resolution log (worktree /home/jo/rf/ragflow_go-d14-rc2, branch lab/d14-rc2)

Target: v1.0.0-rc2 (ac29b4b29). v0.27.3 (8090ffd8b, 2026-10-23) is the 0.27 maintenance line
(merge-base with rc2 7a750fa86, 2026-09-28; 106 commits not in rc2), not a v1.0 successor -> rc2 stays.
Base 14bb02ee4 (rc1). 51 conflicted files / 107 hunks; 94 files changed on both sides.
Tooling actually present in ragflow_go: zdiff3 only. rerere enabled for this merge; mergiraf NOT wired
(no merge= attributes here) — the handover statement applied to ragflow_p1.

| file | hunk | resolution | attribution / note |
|---|---|---|---|
| cmd/ragflow_server.go | 1 | theirs | upstream moved runAdmin/runIngestor/runSyncer/runAPI into internal/server/{admin,ingestor,syncer,api}; lab edits ported: admin Bootstrap after SetLogger (L33) -> internal/server/admin/server.go; L32 note -> internal/server/syncer/server.go; fork retrieval/admission/validate start + SetForkRetrieval -> internal/server/api/server.go; cmd/fork_{retrieval,admission,admission_test}.go git-mv'd to internal/server/api (package api) |
| internal/dao/ingestion_task.go | 1 | theirs, then lab deletion re-applied | upstream split dao/ingestion.go into ingestion_task.go + ingestion_log.go (rename-detected); lab had deleted DeleteIfTerminal (7f10d84e6 era) -> removed from the new file; no callers remain |
| internal/admin/service.go | 1 | ours | lab moved default-admin creation into admin/bootstrap.go (L33); upstream only renamed utility.GenerateToken -> common.GenerateToken; applied the rename in bootstrap.go (3 sites) |
| internal/admin/user_delete.go | 1 | ours minus TenantModelGroup block | upstream deleted TenantModelGroup(+Mapping) entities; lab fork-table removals (L18/L27) kept |
| internal/agent/tool/dataset_navigation.go | 1 | both: upstream CheckCanvasDependencies first, then lab fork guard | both are refusals before the nav search |
| internal/dao/database.go | 1 | ours (migrateSchema under withMigrateLock) + upstream's migrateIngestionParserConfigs and migrateTenantModelMaxTokens added after migrateConversationHistory, before the fork migrations | CHECK: migrateIngestionParserConfigs vs fork-profile datasets (L2/L18/L31) |
| internal/agent/tool/retrieval_nlp.go | 4 | (1,3) upstream modelConstructors fields + lab forkGuard; (2) ours: lab-deleted NewNLPRetrievalAdapter stays deleted (only a test used it); (4) upstream permission checks first, then lab fork guard (L30) | |
| internal/agent/tool/retrieval_nlp_test.go | 1 | ours | test built the adapter literal after the lab deleted the constructor |
| internal/dao/kb.go | 4 | (1) ours limited to Accessible/AccessibleE (forkquery uses AccessibleE); GetAccessibleIDs/Accessible4Deletion deleted with upstream; (2,3) theirs: new GetByNameInUserTenants; (4) theirs: GetKBByNameAndUserID, GetList, mergeConfig, DeleteByTenantID deleted (no callers) | upstream #20657 (4c9edbfdf) moved resource access into internal/permission; GetKBByIDAndUserID/GetKBByNameAndUserID have no callers left. L29 FOLLOW-UP: permission.membershipSatisfies needs role normal + valid membership (matches fork) but no tenant-status check |
| internal/dao/kb_test.go | 1 | ours minus the two tests of the deleted lookups; LookupsReportDatabaseErrors retargeted to AccessibleE | update L29 pin list |
| internal/dao/migration.go | 2 | both: imports union; lab fork backfill/migrate-lock block + upstream discardOrphanedColumnValues | errForkSettingsNotBackfilled text names docker/entrypoint-go.sh, renamed upstream -> check |
| internal/engine/global.go | 2 | both: imports; qdrant (lab, L17) + vastbase (upstream) engine cases | |
| internal/engine/kvrocks/redis.go | 1 | lab NewLock + upstream Acquire (bool, error) | upstream fixed SETNX-error collapse; lab AcquireWithin/Renew/Owned unchanged |
| internal/handler/searchbot.go | 1 | upstream TenantStreamAdapter{Factory} + lab hadError | |
| internal/handler/document.go | 2 | (1) imports union; (2) DEFERRED: parser_config group | |
| internal/handler/document_test.go | 2 | (1) lab fork fakes, upstream's removal of the metadata fakes; (2) theirs (owner + normal valid memberships) | |
| internal/ingestion/service/doc_state.go + _test.go | 3+2 | whole files = lab (HEAD) | L7: upstream rc2 switched mergeDocMetadata to "new values replace stored" and auto-merged the test bodies (PreservesExistingKey expected Bob, UnionsListValues -> ReplacesListValues); every upstream change in the pair is that semantic -> restored HEAD. Upstream's version is NOT in the merge |
| internal/utility/metadata.go + _test.go | 2+2 | whole files = lab (HEAD) | L7: upstream rewrote UpdateMetadataTo (incoming scalars win; reflect-based); fork port stays |
| internal/server/config.go | 4 | both (SaveConfig + upstream GetAllConfigs doc; qdrant + vastbase export cases); PrintAll keeps the lab's structural redaction (ffdb0ca75..33dfafecc, 4 review rounds); upstream's key-list maskConfigCredentials/sensitiveConfigKeys removed with their 2 tests in config_getallconfigs_test.go | two implementations -> one. Gap: lab rule redacts max_token (suffix "token") — harmless over-redaction in the log |
| internal/server/config/doc_engine_config.go | 3 | both: Qdrant (lab, L17) + Vastbase (upstream) config; parse both | |
| internal/server/config/environments.go | 2 | lab removal of DefaultSuperUser (L33) + upstream GetEnvironments doc; doc-engine env accepts qdrant and vastbase | |
| internal/service/agent.go, agent_sessions.go | 3+1 | imports union; upstream AccessibleCanvasIDs (permission) replaces the lab's GetJoinedTenantIDsByUserID listing | L29 call sites now go through internal/permission -> L29 follow-up |
| internal/service/chat_session.go | 1 | lab "sort" import; upstream dropped utility | |
| internal/service/chat_channel.go + _test | 1+1 | theirs (accessible() moved to permission); test file keeps both the lab L29 pin (non-joined members) and upstream's list-scope test | lab pin will exercise permission's rule -> L29 follow-up |
| internal/service/chat_pipeline.go | 2 | upstream ModelFactory fields + lab forkGuard (L30) | |
| internal/service/chat_pipeline_test.go | 1 | theirs: upstream deleted the harness think-sink tests (the lab's one-line ForkDatasetProfile AutoMigrate edit lived inside them) | check the lab still pins chat fork-guard elsewhere |
| internal/service/chunk/chunk.go + _test | 2+1 | lab forkGuard + upstream checkDatasetAccessFunc; lab deletion of checkDuplicateIDs kept (no callers) + upstream checkDatasetAccess | |
| internal/service/connector.go | 3 | imports union; theirs (canAccessConnector -> permission; accessibleConnectorIDs) | L29 follow-up |
| internal/service/dataset/crud.go | 3 | (1) upstream permission.Subject signature + lab ForkSettingsMode refusal first (L31); (2) ours (body lives in upstreamParserConfig); (3) lab upstreamParserConfig with upstream's new parent_child logic ported in (resolveParentChild, scoped onto chunker nodes, no flat key, delimiters only when requested) + upstream dedupeDatasetName (UniqueName) | fork create (fork_routes.go:229) stores the same column -> no flat parent_child key on fork datasets' knowledgebase.parser_config any more: CHECK readers |
| internal/service/dataset/service.go | 1 | upstream fields (syncTaskDAO, checkpointLoader) + lab forkGuard | |
| internal/service/dataset/create_test.go | 1 | imports union | |
| internal/service/dataset/update.go | 2 | theirs (permission.NewLockingDatabaseChecker on the update lock); lab IsJoinedTenant + its leftover `if !joined` (non-conflict) removed | L29 follow-up |
| internal/service/dataset/update_test.go | 1 | upstream ensureDatasetTestMembership + lab insertDatasetUpdateMembership (tenant status / role) kept for the L29 pin | |
| internal/service/document/document_dataset_update.go | 3 | imports union; upstream's new selection block (FromRequest/Resolve + canvas dependency permission check) ported into the lab's earlier position (after the L24 lease, before the L32 admission), conflict site empty; rename: lab check/apply split kept, both now take kb (upstream re-tokenizes the title with the dataset language) | callers updated: fork_document_update.go:190, fork_document_update_test.go:554 |
| internal/service/document/document_ingest.go | 1 | imports union | |
| internal/service/document/document_upload.go | 4 | upstream selection/newDatasetDocument signature + lab InsertDocument(ctx, doc, override) returning forkConfig; upstream dropped the taken-name reservation here | |
| internal/service/document/sync_document.go | 6 | ours (L32 rewrite) except hunk 2: upstream selection signature; upstream acquireSyncDocumentLock (non-conflict blend) later removed, see L36 and the review section | upstream rc2 fixed the same publish/ack/cleanup problems in its old structure |
| internal/service/document/sync_document_test.go | add/add | ours (1289-line L32 suite) | upstream's 8 tests pin its own structure; FOLLOW-UP: check their scenarios (concurrent revision ack, cancellation ack, cleanup on lookup failure, metadata serialization across revisions) against the lab design |
| internal/service/document/document_test.go | 3 | theirs (fixtures follow the permission package) | |
| internal/service/file/file_delete.go | 1 | imports union | |
| internal/service/ingestion_task_service.go | 1 | ours (L16 resetDocumentForRun) | upstream af753b4e4 fixed the same redelivery double count by no longer zeroing counts; L16 keeps the lab's reset + KB decrement; upstream test expectations from that commit may need the lab semantics |
| internal/syncer/connector/rest_api.go | 1 | ours (L34 pyvalue replaces restAPIQuoteString; upstream's tweak to the removed helper dropped) | |
| internal/service/model_service.go + _test | 3+3 | theirs (model reach via permission; normalizeModelPermissionError; ModelFactory.resolveConfig tests) | L29 follow-up |
| go.mod | 2 | upstream versions; golang.org/x/sys stays direct (lab) at v0.49.0 | go mod tidy pending |
| internal/service/dataset/helpers.go | 4 | imports union; theirs: DropUnscopedParserConfigKeys + size check replace the flat validator; lab ParserConfigError (pydantic loc) dropped | DECISION (operator review): upstream rc2 discards flat parser_config keys (Go reads only component-scoped keys). On qdrant every dataset takes the fork route (L31), so the lab's pydantic-format value checks on the upstream PATCH route would only validate keys upstream now drops |
| internal/handler/document.go | (2) | theirs: handler drops unscoped keys with a warning, refuses oversize | |
| internal/service/document/document_dataset_update.go | — | removed parserConfigError/parserConfigValue and the parser_config value case of fieldErrors; type error kept | r7 pin: 7 parser_config value cases removed, 2 cases trimmed, doc updated |

## Post-resolution compile fixes (in the merge commit)

- Qdrant `DocEngine.CreateChunkStore` / `InsertChunks` take upstream's new `language` argument (unused: text
  collections are the fork's `create_idx`; L17 contract unchanged).
- `internal/service/dataset/fork_routes.go`: `verifyEmbeddingAvailability` takes a `service.ModelAccess`
  (user = tenant, the fork routes' user); `NewModelSolver().ResolveModelConfig` -> `NewModelFactory().ResolveInfo`
  (`target.ID`); `dedupeDatasetName` returns an error; `common.GenerateToken`; `lockAccessibleDatasetForUpdate(ctx, …)`.
- `internal/service/fork_index_model.go` (lab): `ModelFactory.ResolveForkIndexModel` exposes provider/model name,
  API config and context length for `internal/ingestion/service/fork_document.go` (upstream made `resolveConfig`
  private; `MaxTokens` -> `ContextLength`, upstream's successor of the persisted max_tokens). CHECK at step 0: the
  index-mode embedding `max_tokens` equals the pre-merge value.
- `DocumentDAO.GetByNameAndKBID` re-added in `internal/dao/fork_profile.go` (upstream #20594 removed it; the fork
  PATCH's duplicate-name check needs the rows, `DocumentService.query(name, kb_id)`).
- Lab tests ported to upstream APIs: RetrievalModelConstructors fakes, permission-based fakes (file delete,
  chat sessions, dify mock), `deleteDataset(ctx, kb)`, `CreateDataset(…, subject)`, `ModelFactory` arguments.

## Silent-blend checks

- CodeGraph pre (main checkout, c38ed47c8) vs post (worktree) index: functions in lab-touched files that vanished
  and were absent at rc1 = only the four parser_config helpers removed on purpose. Lost call edges from surviving
  callers whose callee still exists: 168, none into fork guards / forkrun / leases (permission refactor,
  tokenizer API, ModelFactory). Lost lab pins: `TestKnowledgebaseDAO_GetKBBy*` (lookups deleted),
  `TestReasoningChatIsRefusedBeforeTheHarness` -> `TestAgenticChatIsRefusedBeforeTheAgent`,
  `TestTenantCanReachProviderTenantFollowsJoinRule` -> `TestModelTenantReachFollowsJoinRule`.
- REAL REGRESSION found and fixed: upstream's new agentic chat branch (`s.agenticRag`) returned before the lab
  fork chat guard; the guard now runs first (L30).
- L7 auto-blend found and reverted: upstream's replace-semantics test bodies had merged into the lab's
  `doc_state_test.go` (PreservesExistingKey expected the new value).
- `docker/entrypoint-go.sh` -> `docker/entrypoint.sh` (upstream rename) kept the lab's migrate-first edits;
  the L18 refusal text and the rebase prompt name the new file.
- `web/`: the lab has no changes since rc1 -> package.json orphan audit not applicable.
- Upstream `migrateIngestionParserConfigs` (first `--migrate` of rc2, marker `v1.0.0-rc2`) rewrites
  `knowledgebase.parser_config` and `document.parser_config` of every row (drops flat keys). Fork paths read
  `fork_dataset_profile` / `fork_document_config` only (forkquery store join, forkrun runner, Gate F
  propagation) -> no fork semantics change; the lab deploy backs up the lab DB first.

## L29 port into internal/permission (design, before code)

Fork rule (`get_joined_tenants_by_user_id`): user_tenant status valid, role normal, tenant status valid. rc2's
permission package already requires a valid membership and, for tenant-visible resources, role normal
(`TenantNormalMember`), and treats `invite` as no membership; it never reads `tenant.status`. Every membership
derivation gets the tenant-status condition for non-owner roles (owner access is the resource-owner path):
`databaseSource.GetMembership` (database_source.go:46), the listings at database_source.go:407, 427, 455, 548,
`tenantIDsForSubject` (model_resources.go:108), the dataset query scope (policy_ce.go:196-198) and
`validateDatasetTenants` (policy_ce.go:211). `loadTenantOwnerIDs` and the owner subqueries
(policy_ce.go:190-195) are owner lookups, not membership, and stay. Pins: the lab's L29 pins re-targeted at the
permission package (chat channel, connector, model reach, dataset update) must fail without the condition.

## L29 decision (operator, 2026-10-23)

Follow upstream's permissioning. The tenant-status port was not applied (patch kept out of tree); the residual
deviation (a member of a disabled tenant keeps access) is recorded in L29. L29 pins keep the invited-member case
through `internal/permission`; their disabled-tenant cases are dropped.

## Unit-tier round 1 (CGO builder, isolated root `ragflow-go-lab/build-rc2`) and fixes

- Fork pins failing on upstream permission checks before the guards: fixtures now seed the tenant's `owner`
  row (fork convention user id = tenant id), migrate `user_tenant`, and run agent retrieval with a runtime
  state carrying the caller; dify/inaccessible expects upstream's 403; the custom-pipeline PATCH pin seeds an
  accessible canvas so it still reaches the fork refusal.
- `internal/service/model_service_test.go`: back to upstream's file plus the lab L29 pin (the lab had rewritten
  the shared fixture for its removed resolver); `makeCanvasWithDSL` back to upstream's `owner` role.
- `TestSyncUpsertInterleavedAttemptsCommitOnePair` hung 10 min: upstream's `acquireSyncDocumentLock` had blended
  into the lab's `Upsert`; removed (L36).
- `TestMapKnowledgebase`: the lab-data importer now calls `dataset.UpstreamParserConfig` (one builder; it still
  fails on a DSL load error); pin moved to the rc2 shape.
- L7: `TestProcessChunksForPipeline_PreservesTypedMetadata` (upstream) set to the vendored fork function's own
  result (run with `python3 -I -B` on `vision_sidecar/vendor/common/metadata_utils.py`).
- L16: `TestPrepareValidatedRunResetsDocumentProgress` (upstream) expects zeroed counts.
- Lock order pin: upstream's locking checker adds the dataset row and the owner `user_tenant` row between the
  lab's knowledgebase lock and the profile lock; knowledgebase first, profile last still hold.
- Mutation check: `TestAgenticChatIsRefusedBeforeTheAgent` fails with the guard moved after the agentic branch.

## Invariant verification (read-only agent, `d14_rc2_invariant_verification.md`)

L1–L36 HOLD at 080249e96; no regression beyond the three fixed above. Stale anchors updated in the rebase prompt
(cmd/fork_* -> internal/server/api, runAdmin/startServer/runSyncer -> internal/server/{admin,api,syncer}, the
build.sh list rule, L6 `Acquire`, L30's pin rename) and `internal/engine/qdrant/COVERAGE.md` (language argument).

Gaps present since rc1 (not merge regressions; lab follow-ups, not production defects):
1. L23/L24: `DELETE /api/v1/tenant/chunk_store` (service/tenant.go:281-296 -> qdrant `DropChunkStore`) and
   `/tenant/metadata_store` drop a fork dataset's text points with no guard or lease.
2. L31: the file-manager rename (file_folder.go `renameLinkedDocuments`) skips the `fork_rename_indexed` probe.
3. L30: agent tool `wiki_query` has no fork guard; Qdrant refuses its search and the tool answers empty, not by name.
4. knowledge_compile consumer: no fork-profile guard; only Qdrant's refusal of `contributions.Get` stops it.
Latent, new in rc2 (L12): `internal/agentic_rag/tool_search_metadata.go` renders raw document metadata (incl.
`outline`) without `DocumentAttributes`; unreachable for fork datasets until agentic chat serves them (Q2).

Data risk closed: rc2's `migrateTenantModelMaxTokens` backfills from `tenant_llm`, which has 0 rows in the lab DB;
`ResolveForkIndexModel`'s `ContextLength` is `tenant_model.extra.max_tokens` (4096 for the datasets' embedding
row), the field the rc1 resolver read.
Dead code left: `KnowledgebaseDAO.Accessible` (test callers only), upstream's `sync_document_lock.go` (unused).

## Review r1 (codex-code-reviewer, TIER complex; `review_d14_rc2_r1.md`)

Codex gpt-6-astra: SHIP, no findings; the reviewer agent's own pass: SHIP WITH FIXES. All findings verified
against the code and fixed:
1. (Medium) Silent blend: rc2 made `UploadEmptyDocument` auto-rename a duplicate name; the fork (and rc1)
   refuse with "duplicated document name in the same dataset". Refusal restored through
   `DocumentDAO.GetByNameAndKBID` (the fork's `query(name, kb_id)`); new pin in
   `TestUploadEmptyDocument_CreatesVirtualDocumentAndFileLink`, mutation-checked.
2. Dead code: upstream's `sync_document_lock.go` and `dao/mysql_session.go` (+ tests) deleted (only the removed
   lock used them).
3. Comments from upstream af753b4e4 that contradicted L16 (`PrepareValidatedRun`, redelivery test) rewritten.
4. `docker/config_go/service_conf.go-lab.yaml.tmpl`: `ragflow:` -> `api:` (rc2 reads only `api.*`; a fresh
   render would otherwise drop `trusted_proxies: []`).
5. The invited-member L29 pins assert upstream's exact hidden denial (404, "Resource not found").
6. (Note) `ResolveForkIndexModel` precedence is extra.max_tokens, then catalog context_length, then catalog
   max_tokens; identical for the lab's jina rows (no context_length in the jina catalog entries); differs only
   for a catalog entry like nvidia/embed-qa-4.
Deploy caveat taken: `migrateIngestionParserConfigs` aborts on an unexpected flat value; dry-run rc2's
`--migrate` on a copy of the lab DB first.

## Migrate dry run on a copy of the lab DB (2026-10-23)

Backup `ragflow-go-lab/backups/ragflow_go_20261023_pre_d14.sql.gz` (mysqldump --single-transaction, "Dump
completed"), loaded into a throwaway MySQL (same image digest, internal network, no ports).
- Run 1 FAILED: `failed to drop tenant model group tables: drop tenant_model_group_mapping: invalid db`. rc2's
  `dropModelGroupTables` uses GORM's MySQL `DropTable`, which runs in `db.Connection`; the lab's
  `withMigrateLock` ran the migrate inside a pinned `Connection` (nested -> ErrInvalidDB). Merge-integration bug
  between L18's lock and an rc2 step; upstream does not lock.
- Fix: the lock session (`GET_LOCK`/`RELEASE_LOCK`) stays pinned, the migrate runs on the pool;
  `errMigratePoolTooSmall` refuses a one-connection pool instead of waiting on itself. Integration pin
  `TestConcurrentMigratesRunOneAfterTheOtherOnMySQL` now creates the two group tables and uses two-connection
  pools, plus the pool-of-one refusal; it fails on the old code with the dry run's exact error (mutation check),
  passes on the fix (run against the throwaway MySQL).
- Run 2 (rebuilt binary, fresh copy): exit 0. Diff: `knowledgebase.parser_config` 27 rows and
  `document.parser_config` 116 rows rewritten (flat Python keys with no Go consumer dropped, each logged),
  `mysql_migration.database.version` v1.0.0-rc1 -> v1.0.0-rc2; `fork_dataset_profile`, `fork_document_config`,
  `fork_object_inventory`, `tenant_model`, every other setting unchanged. Warning seen: "No template directories
  found, skipping canvas template seeding" (rc2 moved the templates to internal/agent/templates; the app image
  mounts only conf/).

## Review r2 (TIER complex, `review_d14_rc2_r2.md`) — final round under the two-round cap

SHIP WITH FIXES, nothing block-grade. Verified and handled:
1. (Medium, regression from the pool change) A lock session that alone dies (KILL, idle timeout, reset) freed
   `GET_LOCK` while the migrate kept writing through the pool. Fixed: a watcher on the lock session checks
   `IS_USED_LOCK(name) = CONNECTION_ID()` every 2 s (keeping it busy) and cancels the migrate's context on loss;
   `errMigrateLockLost` is returned. Pin `TestMigrateStopsWhenItsLockSessionDies` (KILL CONNECTION of the lock
   session), mutation-checked (without the cancel it fails after 30 s), passes against the throwaway MySQL.
   Remaining window: steps already committed before the next 2 s check (idempotent migrations; a second migrator
   would re-check them). Not re-reviewed (cap reached).
2. Stale L36 sentence about the deleted sync lock helper corrected.
3. Deploy step: rename `ragflow:` to `api:` in the live `/home/jo/rf/config_go/service_conf.go-lab.yaml` (after a
   copy); golabinfra never rewrites an existing private config. Without it `trusted_proxies: []` falls back to
   loopback defaults (port and bind address are unaffected).
4. Pre-existing (rc1 text, not fixed here): the empty-document and PATCH duplicate-name messages are lowercase
   without a period ("duplicated document name in the same dataset"); the fork says "Duplicated document name in
   the same dataset." Lab parity follow-up, together with the rc1-era gaps above.

## Deploy (2026-10-23) and the step-0 finding

Deployed: main fast-forwarded (43cc455a2), shared build root natives swapped (office_oxide 0.1.12; 0.1.9 kept as
`native/office_oxide.rc1-0.1.9`), binary installed by rename (old copy `backups/ragflow_server.20261023_pre_d14`),
live config `ragflow:` -> `api:` (copy `backups/service_conf.go-lab.yaml.20261023_pre_d14`), DB backup
`backups/ragflow_go_20261023_pre_d14_migrate.sql.gz`, one `--migrate` (27 kb + 116 document parser_config rows,
marker v1.0.0-rc2), api/ingestor/admin recreated. The first `compose run` failed before creating a container: rc2
moved `rag/res/{ner,synonym}.json` to `internal/rag/res/` (compose mounts fixed, 43cc455a2; the Go loader reads
`internal/rag/res` relative to /ragflow-go). Retrieval smoke: TCM/Psychology/music HTTP 200, code 0, 30 chunks each
(17.3/6.2/3.9 s), no rerank fallback. Logs (10 min): 0 byte drift/traceback/panic/error in api, ingestor, admin.
Vendor verify true.

Step 0 (unpaid stub, `w2a/step0_d14/`): FAIL before any turn — the answer worker's schema boundary refused
(`BoundaryError("schema_unclassified")`): rc2's `--migrate` dropped `tenant_model_group` and
`tenant_model_group_mapping`, which the fork's db_models still define (no fork module outside their own services
uses them). Fix: `canonical_answer.DROPPED_TABLES` masks every column of those two models (column access raises
`schema_divergent`; a column-less whole-model query reaches the database and fails there — no answer path makes one); a stale entry or any other missing fork table still fails start-up. Pins
`test_upstream_dropped_tables_are_masked_whole_not_refused`, `test_a_stale_dropped_entry_fails_start_up_before_any_narrowing`,
EXPECTED_MASKED extended; lab-runtime `test_canonical_answer` 93 OK; mutation (empty DROPPED_TABLES) fails the pin.

Step 0 re-run with the sidecar fix live (main 275a2c16c, `w2a/step0_d14b/`): PASS — 13 of 13 turns, worker exit 0,
rerank controls ok before/after (0.9845), egress probes 341 targets in their wanted state before and after, no
redactions, peak VmHWM 2327 MiB. The first run's evidence stays in `w2a/step0_d14/` (FAIL, schema_unclassified).
Regular review of the sidecar change (gpt-6.1-sol): SHIP WITH FIXES, three Lows fixed (wording: a column-less
whole-model query on a dropped model reaches the DB and fails there; pin label; w0_design_v3 §2.3 step 4).
