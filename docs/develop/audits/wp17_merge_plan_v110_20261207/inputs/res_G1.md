# res_G1 — server start, CLI, config, build, docker, migrations, storage, admin (WP17 step 2, read-only)

Analyst: G1. Sources: trial merge `/home/jo/rf/ragflow_go-wp17` (markers read in place), `git show HEAD|v1.1.0|db1cd5929:<path>`,
`git log` per file, rebase prompt sections L18, L32, L33, L38, L43, L52, L57, L58, L107, REPORT sections 48-286.
Confidence: `read` = read on both sides and in the merged file; `inferred` = follows from code that was read, not executed.
Nothing was built or run.

## Decisions this group needs (they block rows below)

- **G1-a, migration runner model (blocks `database.go` hunks 3-6, `ragflow_server.go` hunk 7 and the runbook).** At the tag
  `migration.Migrate` runs `dao.MigrateLegacy` (the whole pre-1.1 `--migrate`, including AutoMigrate of `autoMigrateModels`)
  **only while `database_version` has no row** (`runner.go` `migrate`: `if !initialized { baseline }`). After that only
  numbered `vNNNNNN_*.go` steps run, and `Migrate` is called only when `NeedsMigration` says the highest applied ID is below the
  binary's. Consequences for the lab:
  1. Lab steps seated in the baseline (`MigrateLegacy`: model-type layout, fork settings generation, vision generation, fork
     backfill; `migration/legacy.go` after it: enrichment verdicts) run exactly once on the lab DB, at the first `--migrate` of the merged build. That is enough for every
     existing lab step (all already applied on the lab DB, all marker-gated and idempotent), and it is where the D2 renumbering
     would have to go if it ships with the merge.
  2. Any later lab schema change (a new fork-table column, a later lab data step) is never applied by `--migrate`: AutoMigrate
     no longer runs on an initialised DB, and server modes no longer converge anything.
  3. A lab-numbered `vNNNNNN` file collides with upstream's sequence: `register` panics on a duplicate ID, and the runner
     skips every step whose ID is not above the highest applied one, so a lab ID above upstream's hides later upstream steps
     and a lab ID that upstream later reuses is skipped.
  Options: (a) baseline-only now, and a separate decision before the first post-merge lab schema change; (b) one lab pass
  (`fork steps`) that `migration.Migrate` runs every time under the lock after the numbered steps, with `NeedsMigration`
  also answering "needed" while a lab marker is missing. (b) is a lab seam in upstream's runner, so the operator rules.
  Recommendation: (a) for this merge (nothing new is needed now). Record (b) as binding before the next lab schema change.
- **G1-b, one migrate lock (blocks `database.go` hunk 3 and the runbook).** At the tag, `internal/migration/lock.go`
  `withMigrationLock` takes MySQL `GET_LOCK(CONCAT('ragflow:migrate:', MD5(DATABASE())), 0)`, which is a try-lock: a second
  migrator fails at once with "another RAGFlow database migration is running". The pool is raised to 2 when it is 1. There is no
  loss watcher. The lab's `dao.withMigrateLock` (L18; must-keep 3) waits up to 30 min on `ragflow_migrate:<db>`, watches
  `IS_USED_LOCK = CONNECTION_ID()` every 2 s and cancels on loss, discards the connection on a failed release, and refuses a
  one-connection pool. Two locks under different names do not exclude each other, so both cannot stay. Recommendation, keeping
  must-keep 3: one implementation in `internal/migration/lock.go`. The MySQL branch takes the lab's semantics (wait with
  `migrateLockTimeout`, watcher, release handling) under the tag's lock name. The tag's pool raise replaces the lab's
  `errMigratePoolTooSmall` (same safety, fewer refusals). The tag's sqlite and postgres branches stay. `dao.withMigrateLock`,
  `migrateLockName` and `migrateSchema` are deleted. Re-target the lab pins `TestConcurrentMigratesRunOneAfterTheOtherOnMySQL`,
  `TestMigrateStopsWhenItsLockSessionDies` and `TestMigrateLockRunsWithoutALockOffMySQL`, plus the callers in
  `model_type_layout_mysql_integration_test.go:163-280` and `vision_generation_mysql_integration_test.go:120`, onto
  `migration.Migrate`. The alternative (take the tag's try-lock and drop must-keep 3) needs an operator ruling.
- **G1-c, standalone mode under fork mode (blocks `ragflow_server.go` hunk 7, `syncer/server.go` re-seat).** At the tag, a start
  without a mode flag runs admin, API, ingestor, syncer and chatter in one process (`standaloneRun`) and migrates automatically.
  The lab's process-wide state was designed for one mode per process. Example (read): `internal/server/api/fork_admission.go:62`
  installs the package variable `forkrun.Admitters`, and the syncer relies on its default, so that a connector sync into a fork
  dataset is refused (L32, the comment in the deleted `internal/server/syncer/server.go`). In standalone the syncer would run with
  the API's admitters. `checkForkMode` and `checkEnrichmentVerdicts` (`cmd/fork_mode.go:27`, `cmd/enrichment_verdicts.go:27`) list
  only the single-mode types, so standalone skips both start checks. Options: (a) refuse standalone (and chatter) while fork mode
  is on, which is the narrowest seam and the lab compose always names a mode; (b) support it, which needs an audit of every
  process-wide lab singleton (admitters, answer and query pools, fork runtime endpoints, eval store). Recommendation: (a), and
  `checkForkMode` gains `ServerTypeStandalone` and `ServerTypeChatter` if (a) is not taken.
- **G1-d, `--port` and the derived server name at the tag (blocks nothing; it is a choice to record).** Read in tag
  `runServer`: `var port int` is never assigned from `arguments.Port`. `--port N` calls `SetAPIServerHTTPPort(0)`, which fails
  with "invalid port 0", and without `--port` the API name resolves to `api_server_0`. v1.0.0 (HEAD) resolved the port
  (`ResolvePort`). The lab passes no `--port` (compose), so the only effect is the name. This is an upstream defect: fix it
  narrowly (assign `port` from `*arguments.Port`, or from the config's HTTP port when unset, before both setters and
  `ResolveServerName`), or register it. The operator chooses.
- **D2 (provisional) is contradicted by the merged tree and the sidecar; see `entity/types.go`.**

## cmd/ragflow_server.go (7 hunks; the tag rewrites `main` into `runServer` + `standaloneRun`)

Lab commits on the file: `3130eda12`/`99b4754d4` (`--fork-abstain`, L43), `568053748`/`b71089366` (`--repair-linked-files`, L52),
`20f3a335b` (fork mode, L57), `eb30bbe8e` (enrichment verdict migrate + start gate, L58), `28d13266c` (knowledge_compile publisher
in main). Tag: `92e93c40d`, `d6fd68a88` (kingpin), `18b1637b0` (`internal/migration`, mandatory `--migrate`), `687a9dc87`
(standalone), `f28d155eb` (chatter), `2c15dfcda` (desktop), `0b1bfafad`/`e55599b3a`/`682b80f7d` (server refactors).

| file | hunk | lab side | tag side | RESOLUTION | depends-on | guard/pin at risk | conf |
|---|---|---|---|---|---|---|---|
| cmd/ragflow_server.go | 1 (imports) | `knowledge_compile` import for `InitializePublisher` in main (`28d13266c`) | imports `entity/models`, `ingestion/ingestor`, `migration`, `config`, `desktop`, `local`, `syncer`, `chatterpkg`, `kingpin`, `gin`, etc. | combine: the tag's import set plus `ragflow/internal/ingestion/knowledge_compile`. The publisher install is re-seated in `runServer` (hunk 7). | none | `cmd/knowledge_compile_wiring_test.go` | read |
| cmd/ragflow_server.go | 2 (flag var block) | 8 lab vars for `--fork-abstain`, `--repair-linked-files`, `--apply`, `--report`, `--dataset`, `--doc-id`, `--model`, `--language` (L43, L52), on top of v1.0.0's `flag` vars | kingpin `app.Flag(...)` registrations (`config/-f`, `data-dir`, `ui`, `ui-ready-file`, `deepdoc-device`, `profile`, `log-level`, `port`, hidden `not-check-database`, `registerEEFlags`) | combine: take the tag's kingpin block. Register the 8 lab flags as kingpin flags in the same block: `fork-abstain`, `dataset`, `doc-id`, `model`, `language` and `report` as `String()` with `IsSetByUser`, so that absent stays distinct from empty (L43: `--model ""` is a model; the lab sets the pointer only when present); `repair-linked-files` and `apply` as `Bool()`. Do not re-add the v1.0.0 flags the tag dropped (`--admin-host`, `--name`, `-p`, `--ingestor-*`, `--deepdoc-inference-*`, `--init-superuser`); the lab added none of them. | none | `TestParseArgsForkAbstain` (cmd/fork_abstain_test.go:23), the repair arg tests in `cmd/repair_linked_files_test.go` | read |
| cmd/ragflow_server.go | 3 (flag registration / mode list) | `fs.*Var` registrations of the lab flags; mode list incl. `deepdoc` | `modes := admin, api, ingestor, syncer, chatter, migrate` as kingpin bools | take-tag (mode list and bools). The lab flags are registered in hunk 2. `fork-abstain` and `repair-linked-files` stay out of the mode list: they are commands that set `Mode` themselves. | none | — | read |
| cmd/ragflow_server.go | 4 (`fs.Visit` vs mode loop) | `fs.Visit` copies the lab flags into `ServerArgs` | loop over `modeFlags`; "only one mode flag may be specified" | combine: take the tag's loop, then copy the lab flags into `ServerArgs` (pointer only when set by the user). **Clean-merged but wrong, just below this hunk:** the auto-merged lab calls `repairLinkedFilesArgs(args, len(modes) > 0, seen["report"], helpFlag)` and `forkAbstainArgs(args, len(modes) > 0, helpFlag)` sit after the tag's early `if help \|\| version { return args, nil }`. `seen` and `helpFlag` no longer exist (compile error). `len(modes) > 0` is the static six-name list, so it is always true and would refuse every command as "combines with no mode flag". Intent: `modeSet = args.Mode != nil` (after the mode loop); `reportSet` from kingpin's set-by-user on `--report`; `help` from the tag's local `help`; run both lab checks before the tag's early help/version return. That way `--fork-abstain=export --help` still sets `Mode` and prints the command's usage (L43 "with --help the required flags may be absent"). | none | `TestParseArgsForkAbstain`, `TestPrintHelpForkAbstain`, repair arg tests | read |
| cmd/ragflow_server.go | 5 (`printHelp`) | `printHelpTo(w, args)` with sections for no mode, migrate, `fork-abstain` export/ab, `repair-linked-files`, api, admin, ingestor, syncer, deepdoc | one `printHelp` for the standalone/one-mode model + `printEEHelp()` | combine: take the tag's `printHelp` text. Add the lab's standalone-command lines (`--fork-abstain export\|ab`, `--repair-linked-files`) and the lab's three command-usage sections, selected by `Mode` as at HEAD. Keep the writer parameter only if `TestPrintHelpForkAbstain` needs it (it prints to a writer). Drop the per-mode api/admin/ingestor/syncer/deepdoc sections (the tag has no per-mode options). The help exit stays the tag's `return` (exit 0). | none | `TestPrintHelpForkAbstain` | read |
| cmd/ragflow_server.go | 6 (port/name/audit/deepdoc switch) | v1.0.0 per-mode port switch; lab added `ServerTypeForkAbstain`, `ServerTypeRepairLinkedFiles` to the no-port case | `runServer`: port setters for Standalone/API/Admin, `ResolveServerName` for non-standalone modes | take-tag (structure). The lab cases fall away because the tag's name path already handles every non-standalone mode through `bootstrap.ResolveServerName`, which auto-merged with the lab's `fork-abstain` and `repair-linked-files` cases (bootstrap.go:72-80, read). See G1-d for the tag's unassigned `port`. | G1-d | — | read |
| cmd/ragflow_server.go | 7 (InitDB → service run) | `initForkMode()` before InitDB; `InitDB(ctx, migrate)`; migrate path runs `migrateEnrichmentVerdicts`; server path `checkForkMode`, `checkEnrichmentVerdicts`, `checkDatabaseVersion`; `--fork-abstain` / `--repair-linked-files` exit with their own codes before engine/Kvrocks/MQ; `knowledge_compile.InitializePublisher(dao.DB, MQ)` after `InitMessageQueue` | `InitDB()` (open only); `migration.NeedsMigration` + `Migrate` (auto in Standalone and Migrate, refusal otherwise); `models.InitProviderManager`; engine, Kvrocks, storage, MQ; billing for Standalone/API/Ingestion | **needs decision G1-a/G1-c**, then combine on the tag's `runServer`, in this order: (1) `initForkMode()` after `server.Init` + `bootstrap.ApplyConfigOverrides` and before `dao.InitDB()`. (2) The tag's NeedsMigration/Migrate block unchanged; the lab migrate steps run inside `Migrate` (database.go rows), so `cmd/enrichment_verdicts.go` `migrateEnrichmentVerdicts` moves out of cmd (one place). (3) For every type except Migrate: `checkForkMode`, `checkEnrichmentVerdicts` and the fork start gates moved out of `InitDB` (`requireForkSettingsBackfill`, `requireVisionGeneration`, exported from dao as one start check). Their type lists gain `ServerTypeStandalone` and `ServerTypeChatter` unless G1-c (a) refuses those types under fork mode. (4) `--fork-abstain` / `--repair-linked-files`: after the checks and after `models.InitProviderManager`, before `engine.InitDocEngine`. This keeps HEAD's state: HEAD's `InitDB` tail ran `models.InitProviderManager("conf/models")` (HEAD `dao/database.go:433`) before the commands ran, and the tag moved that call into `runServer` after the migration gate. Keep their exit codes: repair returns 2 for a failed applied write, and the tag's `main` turns an error into exit 1, so `runServer` must hand the code back or exit itself after `common.SyncAudit()`, as HEAD did. (5) `knowledge_compile.InitializePublisher(dao.DB, engine.GetMessageQueueEngine())` right after `engine.InitMessageQueue()` and before `server.StartServer` and any `Run` (standalone included). Without it, no process installs a publisher, because the lab's removal from `NewDocumentService` merged clean (`internal/service/document/document.go`, no `InitializePublisher`). (6) `checkDatabaseVersion`: take-tag (deleted; `NeedsMigration` with `--not-check-database` replaces it; the lab never modified it). | G1-a, G1-c, must-keep 3 | `TestMainWiresForkModeAroundInitDB`, `TestInitForkModeFollowsDocEngineOverServiceConf`, `TestCheckForkModeRunsInTheFourUpstreamProcesses` (L57); `cmd/knowledge_compile_wiring_test.go` (both AST pins read `main`'s body; re-target to `runServer`); `cmd/enrichment_verdicts_test.go` (L58) | read (order); inferred (provider manager for AB) |

Clean-merged but wrong, `cmd/`:
- `cmd/ragflow_server.go` lines after hunk 4: see hunk 4 (compile error plus a refusal that is always true).
- `main` in the merged file already calls `reportArgsError(os.Stdout, os.Stderr, os.Args, err)` (lab) on the tag's
  `parseArgsFrom`. Keep it. kingpin probably refuses `-fork-abstain` with a single dash (the `flag` package accepted it;
  inferred from kingpin's long-flag syntax, not run). `reportArgsError`'s detection still matches that spelling, so the error
  line would stay `fork-abstain: args: …`. Acceptable.
- `internal/ingestion/forkrun/vision_replay_manual_test.go:315` (manual tier, lab) calls `dao.InitDB(ctx, false)`. At the tag
  `InitDB()` takes no arguments, so this does not compile under `-tags manual`. Re-target it to `dao.InitDB()` plus
  `migration.NeedsMigration`, or to the lab start check.
- `cmd/ragflow_server_pprof_test.go`: the tag deletes it (base had it, lab did not change it), and `startPProf`/`pprofAddr`
  go with it (now `bootstrap.StartPProf`). No lab pin is lost.

## internal/server/bootstrap/args.go (2 hunks)

| file | hunk | lab side | tag side | RESOLUTION | depends-on | guard/pin at risk | conf |
|---|---|---|---|---|---|---|---|
| bootstrap/args.go | 1 (head of `ServerArgs`) | v1.0.0 fields + Mode comment naming `fork-abstain \| repair-linked-files` | `HelpFlag`/`VersionFlag`/`EnablePProf` become `*bool`; `DataDir`, `UI`, `UIReadyFile`, `AllowNewerDatabase`, `Ready`; `AdminHost`/`AdminPort` dropped | take-tag, and add the lab's two commands to the Mode comment. Every lab reader of `HelpFlag`/`VersionFlag`/`EnablePProf` follows the pointer form (in `cmd/` only). | none | — | read |
| bootstrap/args.go | 2 (tail) | `ForkAbstain`, `Dataset`, `DocID`, `Model`, `Language`, `RepairLinkedFiles`, `RepairApply`, `RepairDatasets`, `RepairReport` (L43, L52) | `DeepdocDevice`, `IngestorTier` | combine: both field sets. | none | — | read |

## internal/common/status_message.go (1 hunk)

| file | hunk | lab side | tag side | RESOLUTION | depends-on | guard/pin at risk | conf |
|---|---|---|---|---|---|---|---|
| common/status_message.go | 1 | adds `ServerTypeForkAbstain`, `ServerTypeRepairLinkedFiles` | adds `ServerTypeStandalone`, `ServerTypeChatter` (`687a9dc87`, `f28d155eb`) | combine: all of them. | none | — | read |

## internal/dao/database.go (6 hunks)

Lab commits: `c1d6ce142`/`c809eba15` (fork tables), `3f890a105`/`cef5e141a`/`84f5ffd36` (fork settings backfill + gate, L18), `88db7ac99`
(withMigrateLock, L18), `6362d782b`/`1f22c0bf1` (enrichment/resource-hold tables, L58), `2b3f46a56` (model-type layout first, L38
unit 8), `c18790310` (vision generation, L107). Tag: `18b1637b0` (InitDB split; MigrateLegacy), `a03c717cc`, `af492ba97`
(`migrateIngestionLegacyConfigs`), `44cb0253c` (agent session versions), `e91c8e043` (`ensureLastLoginTenantColumn`), `2c15dfcda`
(sqlite store), the five `*DataModelsEE` lists.

| file | hunk | lab side | tag side | RESOLUTION | depends-on | guard/pin at risk | conf |
|---|---|---|---|---|---|---|---|
| dao/database.go | 1 (model list) | `ForkDatasetProfile`, `ForkDocumentConfig`, `ForkObjectInventory`, `ForkEnrichmentDecision`, `ForkResourceHold` | `CodexThreadMap` | combine: both. | none | `TestAutoMigrateModelsHoldsTheForkTablesAndUpstreams` | read |
| dao/database.go | 2 (list tail) | `append(append(models, permission…), billing…)` | `dataModels` + permission, billing, chunkVersion, fileCommit, datasetVersion EE lists | take-tag (the five EE lists), with the lab's local renamed back to the tag's `dataModels`, or the reverse, consistently. | D1 (fileCommit EE list only names the ee tables; CE stub) | — | read |
| dao/database.go | 3 (InitDB migrate branch → `MigrateLegacy`) | `if migrateDB { withMigrateLock(…, migrateSchema) }` | `InitDB` ends (open only); `MigrateLegacy(ctx, db)` begins (sqlite branch; RunMigrations …) | **needs decision G1-a, G1-b.** Intent under G1-a (a) and G1-b's recommendation: take the tag's split (`InitDB()` open only; `MigrateLegacy` is the baseline). Put the lab's migrate-only steps into `MigrateLegacy`'s non-sqlite branch in `migrateSchema`'s order: `migrateModelTypeLayout` **first**, before `RunMigrations` (L38 unit 8: it reads the DB's origin before the same run creates it); after the tag's `migrateAgentSessionVersions`, run `migrateForkSettingsGeneration`, `migrateVisionGeneration` and `migrateForkSettingsBackfill` (it writes the fork tables AutoMigrate has just created). The enrichment verdict conversion (`forkrun.MigrateLegacyEnrichmentVerdicts`, moved from `cmd`) **cannot** sit in `dao`: non-test `forkrun` files import `dao` (`chatmodel.go`, `enrich_failure.go`, `enrichment.go`), so that would be an import cycle. Its seat is `internal/migration/legacy.go` `migrateLegacy`, right after `dao.MigrateLegacy` returns, still inside `Migrate`'s lock (no package imports `internal/migration`, so `migration → forkrun → dao` is acyclic). The lock becomes the one in `migration.Migrate` (G1-b), so `withMigrateLock(…migrateSchema)` and `migrateSchema` are deleted. | G1-a, G1-b, must-keep 3 | L18 pins, L38 `TestModelTypeLayout*OnMySQL` (they call `withMigrateLock`+`migrateSchema` directly), L107 `vision_generation_mysql_integration_test.go` | read |
| dao/database.go | 4 (InitDB server branch → MigrateLegacy body) | server path: knowledge-compile column refusal, `migrateIngestionLogRunIdentity`, `autoMigrateRuntimeModels` (fork tables included), `requireForkSettingsBackfill`, `requireVisionGeneration` | the rest of `MigrateLegacy`: dedupe, AutoMigrate, billing, conversation split, …, `migrateResourceUserIDs`, `migrateIngestionLegacyConfigs` (af492ba97), `migrateAgentSessionVersions` | take-tag for the upstream server-path steps (upstream removed them; servers no longer migrate). **Re-seat** the two lab gates as a start check called from `runServer` (`ragflow_server.go` hunk 7 (3)). They stay gates because `NeedsMigration` knows no lab marker. | G1-a | `fork_settings_test.go:479`, `fork_settings_generation_test.go:31`, `vision_generation_migration_test.go` (call the gates directly; these keep working if the functions stay) | read |
| dao/database.go | 5 (`migrateSchema` vs `ensureLastLoginTenantColumn`) | `migrateSchema` (whole lab-ordered migrate) | `ensureLastLoginTenantColumn` (`e91c8e043`) | take-tag `ensureLastLoginTenantColumn`; delete `migrateSchema` (its content is the tag's `MigrateLegacy` plus the lab steps re-seated in hunk 3). | G1-a, G1-b | as hunk 3 | read |
| dao/database.go | 6 (`autoMigrateRuntimeModels`) | production `autoMigrateRuntimeModels` incl. the 5 fork tables | removed from production code; re-defined as a **test helper** in `database_test.go:684` (tag; no fork tables) | take-tag (delete from `database.go`; keeping it gives a duplicate definition with the tag's test helper). Lab tests that need fork tables from that helper must create them themselves. | none | any lab dao test relying on the server-path fork-table creation (inferred; `conversation_reference_migration_test.go:148`, `database_test.go` call sites are tag/upstream) | read |

Clean-merged but wrong / consequences, `dao`:
- **L38-g's premise is gone.** The server path created the fork tables before it refused (`autoMigrateRuntimeModels`). At the
  tag no server mode creates tables, so L38-g's variant (a lab server started before its first `--migrate` leaves fork tables
  that E1 sees) cannot recur. Update L38-g's text; do not port the refusal wording.
- **The shared marker is deleted after the baseline.** `v000001_remove_legacy_database_version.go` deletes
  `system_settings.mysql_migration.database.version` once ID 0 is recorded. Lab readers of that row (read):
  `GetDatabaseMigrationVersion` callers in `migration.go:698`, `tenant_default_models_migration.go`,
  `ingestion_parser_config_migration.go`, `permission_migration.go`, `conversation_history_migration.go`,
  `tenant_model_max_tokens_migration.go`, `resource_user_id_migration.go`, `conversation_reference_migration.go` (all upstream
  legacy steps inside the baseline) and HEAD's `cmd` `checkDatabaseVersion` (deleted at the tag). No lab gate reads it. The lab's
  own rows (`fork_settings.backfill`, `model_type.layout`) are untouched. The lab's `v1.0.0.1` vs af492ba97's `v1.0.0.2` matters
  only inside the one baseline run: `v1.0.0.1` < `v1.0.0.2`, so `migrateIngestionLegacyConfigs` runs once, then
  `migrateAgentSessionVersions` (`v1.0.0.6`).
- `errForkSettingsNotBackfilled` (`migration.go:1300`) names `launch_backend_service.sh` and `build.sh --run`, which the tag
  deletes or changes (see those rows). Reword the message to "run `ragflow_server --migrate` of this build first".

## internal/entity/document.go (1 hunk)

| file | hunk | lab side | tag side | RESOLUTION | depends-on | guard/pin at risk | conf |
|---|---|---|---|---|---|---|---|
| entity/document.go | 1 | `ArtifactEnrichmentVersion *string` (`artifact_enrichment_version`, size 32; also declared in the sidecar Peewee `Document`, `db_models.py:1364`, and added by its `migrate_db`) | `RestoredVersion *int64` (`restored_version`), `RestoredFromParse bool gorm:"-"` (dataset versioning, `4572889e8`) | combine: all three fields. `restored_version` is a Go-only nullable column, so it is not declared in Peewee (precedent `pipeline_operation_log.run_count`, L44 text). The baseline AutoMigrate adds it on the lab DB. | none | sidecar reads of `document` (nullable column; no effect) | read |

## internal/entity/types.go (1 hunk, comment only) — D2

| file | hunk | lab side | tag side | RESOLUTION | depends-on | guard/pin at risk | conf |
|---|---|---|---|---|---|---|---|
| entity/types.go | 1 (doc comment) | 128 = vision_retrieval, 256 = vision_rerank, 512 = decision (L38 unit 8) | 128 = decision, 256 = scoring (`5e5589ddb`) | **needs decision D2**; then the comment states the chosen layout. Facts against the provisional D2 ("Scoring keeps 1<<8, VisionRerank moves"): (1) the vendored sidecar defines `ModelTypeBinary.VISION_RERANK = 256` (`vision_sidecar/vendor/common/constants.py:111`) and decodes `model_type` bits with it (`api/utils/model_utils.py:22,48`). Moving vision_rerank's bit therefore breaks the shared-bit contract with the fork unless the vendored side moves too, which is a vendor edit plus a manifest/digest change and a recreate. (2) The unit 8 precedent (L38) went the other way: an upstream-only type takes a free bit, and the fork's bits stay. (3) L38-e says the `model_type.layout` marker is final, so a second renumbering needs a new marker value and design. **Clean-merged but wrong:** the auto-merged `const` block appends `ModelTypeScoring` after `ModelTypeDecision` under `iota`, so the merged tree already has **Scoring = 1<<10 (1024)**, under a tag comment that still says `(1 << 8)`. The auto-merged `dao/model_migration.go:66-67` `modelTypeStringToBit` gains `"decision": 128, "scoring": 256`, the lab's vision_retrieval and vision_rerank bits. Its callers (grep, read) are legacy migration steps only: `model_migration.go:552,811,1121` and `tenant_model_max_tokens_migration.go:156`, gated by `v0.27.2` and `v1.0.0-rc2.dev2`, which the lab DB is past. The map is wrong, but nothing reaches it on the lab DB (inferred from the gates). | D2 | L38 `TestModelTypeLayout*`; any pin on the bit values | read |

## internal/server/api/server.go (1 hunk)

| file | hunk | lab side | tag side | RESOLUTION | depends-on | guard/pin at risk | conf |
|---|---|---|---|---|---|---|---|
| server/api/server.go | 1 (imports) | `forkeval` (WP9), `ingestion/task`, `_ ingestion/wire` | none of the three | combine: keep `ragflow/internal/forkeval` (used: `forkeval.CheckStore` at merged :115). Drop `ingestion/task` (no `task.` use left in the merged file) and the blank `wire` import (cmd imports it). | none | forkeval store check (WP9 U1) | read |

## internal/server/config.go, config/doc_engine_config.go, config/environments.go, config/ingestor_config.go, config_getallconfigs_test.go

| file | hunk | lab side | tag side | RESOLUTION | depends-on | guard/pin at risk | conf |
|---|---|---|---|---|---|---|---|
| server/config.go | 1 (`GetAllConfigs` switch) | `case "qdrant"` export (Gate D0 `c1d6ce142`) | `case "opengauss"` | combine: both cases. | none | — | read |
| config/doc_engine_config.go | 1 (struct) | `Qdrant QdrantConfig` | `OpenSearch`, `OpenGauss` + the new `OpenSearchConfig` type | combine: the tag's struct and type plus `Qdrant`. | none | — | read |
| config/doc_engine_config.go | 2 (parse tail) | `c.parseQdrantConfig(v); return c.parseForkSidecarConfig(v)` | `c.parseOpenGaussConfig(v); return nil` | combine: `parseQdrantConfig`, `parseOpenGaussConfig`, then `return c.parseForkSidecarConfig(v)`. | none | fork_sidecar config parse pins | read |
| config/environments.go | 1 (doc engine names) | adds `qdrant` | adds `opensearch`, `opengauss` | combine: the union `infinity, elasticsearch, oceanbase, opensearch, seekdb, qdrant, vastbase, opengauss`. | none | `TestInitForkModeFollowsDocEngineOverServiceConf` (DOC_ENGINE=qdrant) | read |
| config/ingestor_config.go | 1 | `ingestor.visual_graph_sweep` (`1138c77e6`, vg U11) | `ingestor.host` / `ingestor.port` (syncer/ingestor HTTP endpoint) | combine: both blocks. | none | — | read |
| config_getallconfigs_test.go | 1 (first import block) | the lab deleted upstream's `TestPrintAllMasksCredentials`, and with it the `viper` import (lab redaction, `ffdb0ca75` et seq.) | stdlib group `os, path/filepath, reflect, strings, testing` + `viper`, moved to the top | combine: `fmt, os, path/filepath, strings, testing`; no `viper`, no `reflect` (0 uses in the merged file). | D6 (whether upstream's redaction test belongs back) | — | read |
| config_getallconfigs_test.go | 2 (second import block) | `strings`, `testing` after `common` (`reflect` removed) | nothing there (moved up) | take-tag (empty; the imports live in hunk 1's block). | none | — | read |

## internal/admin/server.go (2 hunks; file renamed `internal/server/admin/server.go` → `internal/admin/server.go` at the tag)

| file | hunk | lab side | tag side | RESOLUTION | depends-on | guard/pin at risk | conf |
|---|---|---|---|---|---|---|---|
| admin/server.go | 1 | removed `InitDefaultAdmin` call (`23e7b724b`, L33: hardened bootstrap) | `if arguments.InitSuperUser { InitDefaultAdmin() → error }` | keep-lab (no `InitDefaultAdmin`; the lab removed it from `service.go` and the merged file has no definition). | must-keep (L33) | `internal/admin/bootstrap_test.go` | read |
| admin/server.go | 2 | `bootstrap.SetLogger(serverName, args)` then `adminService.Bootstrap(args.InitSuperUser)`, then validator with `adminapi.CheckServicePeriodically` | validator with same-package `CheckServicePeriodically`; SetLogger moved to `runServer` | combine: the tag's validator line, preceded by `if err := adminService.Bootstrap(arguments.InitSuperUser); err != nil { return … }`, with no `SetLogger` (the tag sets the logger in `runServer` before any `Run`, so the bootstrap's messages still reach the log). At the tag `--admin` always sets `InitSuperUser` (`args.InitSuperUser \|\| mode == admin`), and standalone passes it to its admin service, so `Bootstrap(true)` runs on every admin start; the lab compose already passed `--init-superuser`. | L33 | `bootstrap_test.go` `Bootstrap(false)` case (now unreachable from the CLI; keep the test, it pins the function) | read |

## internal/admin/service.go (4 hunks)

| file | hunk | lab side | tag side | RESOLUTION | depends-on | guard/pin at risk | conf |
|---|---|---|---|---|---|---|---|
| admin/service.go | 1 (imports) | `encoding/base64` gone (moved to bootstrap.go) | `database/sql`, `encoding/base64` | combine: `database/sql` (tag use); `encoding/base64` only if a tag-side use remains after hunks 3-4 (inferred: the lab moved the password hashing out). Let the compiler decide. | none | — | inferred |
| admin/service.go | 2 (imports) | keeps `regexp`, drops `strings` | keeps `strings`, drops `regexp` | combine: keep whichever the merged body still uses (both sides removed different uses; check after resolution). | none | — | inferred |
| admin/service.go | 3 (`CreateUser` tenant) | `createOwnerTenant(ctx, tx, userID, user.Nickname)` (U+2018 name, default models on the owner membership; `22dd8faf9`, rc3 default-model move) | inline tenant build without `ApplyDefaultTenantInviteEnabled` (`0c5ff25a2` removed tenant invite settings) | keep-lab (`createOwnerTenant`). | none | admin user-create pins (U+2018 tenant name) | read |
| admin/service.go | 4 (`createOwnerTenant` body / `InitDefaultAdmin` tail) | `ApplyDefaultTenantInviteEnabled(ctx, tx, tenant)` then `Create`; `withConfiguredDefaultModels` | the old admin-tenant `Create(context.Background(), dao.DB, …)` | combine: keep the lab's `createOwnerTenant` + `withConfiguredDefaultModels`, **drop** the `dao.ApplyDefaultTenantInviteEnabled` call (`0c5ff25a2` deleted it from dao and from both upstream tenant creators; it no longer exists at the tag). | none | — | read |

## internal/storage (s3base.go, storage_common.go, storage_common_test.go, gcs_test.go)

| file | hunk | lab side | tag side | RESOLUTION | depends-on | guard/pin at risk | conf |
|---|---|---|---|---|---|---|---|
| storage/s3base.go | 1 | `ObjectSize` + `headObjectContentLength` (RC-507/RC-510 fail-closed probes, `aa788abe1`) | new `ListObjects` doc comment (`b98ff475e`: logical bucket mapping) | combine: the lab's two functions, then the tag's comment on `ListObjects`. | none | `object_size_test.go` | read |
| storage/storage_common.go | 1 (imports) | `common`/`zap` dropped with `moveWithRollback` (`ec9528233`, RC-153 U4: `Storage.Move` removed, L47) | adds `errors`, `net/http`, `gcs`, `minio`, `googleapi` for `IsNotFound`/`IsBucketNotFound` (`22ea6f46d`) | combine: the tag's imports minus `common` and `zap` (no `moveWithRollback` in the merged file; keep them only if another body uses them). | none | — | read |
| storage/storage_common_test.go | 1 | `moveWithRollback` tests deleted (lab removed the function) | `moveWithRollback` tests (modified) + `TestIsBucketNotFoundSeparatesObjectAndBucket404s` | combine: drop every `TestMoveWithRollback_*`; keep `TestIsBucketNotFoundSeparatesObjectAndBucket404s`. | none | — | read |
| storage/gcs_test.go | 1 | `TestGCSStorageObjectExistsDistinguishesMissingFromFailure` (P-GCS, RC-507) | `TestGCSStorageRemoveBucketMissingIsNoop`, `…PropagatesBackendError` (`22ea6f46d`) | combine: all three tests (one `gcsRoundTripper` helper). The lab's GCS `ObjectExists` survives the auto-merged `gcs.go` (it is present at merged `gcs.go:129`; whether `22ea6f46d`'s `gcs.go` edit changes its error mapping is not read, so the lab pin decides). | none | RC-507 GCS pin | read (rows); inferred (gcs.go behaviour) |

Verified surviving lab storage fixes (merged tree, read): `s3Base.Copy` still ensures the destination bucket
(`dfc925069`, RC-146 U0; merged `s3base.go:329-339` identical to HEAD); the Move removal (`ec9528233`) holds in `storage/` (no
`Move` method left in the package).

Cross-group (not G1 files, found while checking the storage rows):
- Merged `internal/service/file/file_folder.go:1132,1251` (inside that file's conflict hunk 1060-1278) still call
  `storageImpl.Move(...)`, which the lab removed (`ec9528233`, L47: one-transaction copy, re-point, release). The tag side of that
  hunk must not survive as written; the group owning `file_folder.go` must re-seat the tag change on the lab's move.
- `22ea6f46d` drops the pre-delete `ObjectExists`/`BucketExistsWithError` probes in `service/file/file_delete.go` and
  `service/user_delete.go`. Those paths are under L44/L50/L51 (rows first, then `ReleaseFileObject`) and RC-507. The owning group
  must check that the tag's removal does not bypass the lab's release.

## Heartbeat to ee, `7c032b97e` (D7; no conflict hunk in G1, so these are clean-merge consequences)

- At the tag, the CE `bootstrap.StartHeartbeat` (`internal/server/bootstrap/stub.go:29`, `//go:build !ee`) returns `nil`:
  "starts no reporter because all community services run in one process". Callers in the merged tree, unchanged:
  `internal/server/api/server.go:387`, `internal/ingestion/ingestor/server.go:210`, `internal/syncer/server.go:130`, and
  `internal/server/chatter/server.go:54`. Each handles `nil`, so nothing fails.
- Consumer: the admin keeps the registry `GlobalServerStore`. The CE `CheckServicePeriodically` (`internal/admin/stub.go:82`)
  only removes stale entries, and `admin/handler.go:1169` and `admin/state.go:46-52` read the store by server type. The lab
  runs api, ingestor and admin as **separate containers** (`compose.go-app.yml`), so in CE no service ever reports and the
  admin's service and status views are empty. Upstream's CE assumes standalone.
- `ServerArgs.AdminHost`/`AdminPort` (the `--admin-host` heartbeat target) leave at the tag. No lab reader exists outside
  `bootstrap/args.go`'s own conflict (grep of the merged tree; `internal/cli` has its own unrelated `AdminHost` config field).
- Resolution under D7: take the tag's stub unless the production fork has an equivalent service-status feature or a fork
  feature calls the registry. Neither was found in G1's files, but the production fork's admin was not checked. This loses
  the admin service list for the per-container lab, which is a visible capability loss, not a correctness issue.

## Deleted at the tag (modify/delete)

- **`internal/server/syncer/server.go`** (UD; the tag removed it in `682b80f7d` "refactor server"). The code moved to
  **`internal/syncer/server.go`** `Run(ctx, serverType, serverName, cancel, arguments)`. That function adds the syncer HTTP server,
  `Ready`, the error channel and `NewSyncer` in the same package. `local.InitAdminStatus` and `SetLogger` moved to `runServer`.
  The lab's only change was the L32 comment before `NewSyncer` ("`forkrun.Admitters` keeps its default here …"). Resolution:
  delete the file (take-tag); re-seat the comment before `NewSyncer` in `internal/syncer/server.go` `Run`. The comment is
  **true only for a syncer-only process**: under standalone the API's `fork_admission.go:62` has replaced `forkrun.Admitters`
  in the same process (G1-c). | depends G1-c | read
- **`docker/launch_backend_service.sh`** (UD; tag `98cda4cdd`). The lab's change was "migrate first" (`42e8e8195`). Nothing in the
  lab invokes the script (REPORT capability table; read: only `.gitignore`, the `errForkSettingsNotBackfilled` text and vendored
  Python tests name it). Resolution: take-tag (delete); reword the error text (dao row above). | none | read

## Build and docker

| file | hunk | lab side | tag side | RESOLUTION | depends-on | guard/pin at risk | conf |
|---|---|---|---|---|---|---|---|
| build.sh | 1 (`run()`) | `--migrate` first, then admin, ingestor (bg), api (fg) with one trap (`42e8e8195`) | `"$RAGFLOW_SERVER_BINARY" "$@"` (one standalone process; it migrates itself) | take-tag. Upstream now runs migrations before services in standalone (the same defect, fixed upstream). The lab does not deploy through `build.sh --run`. Under G1-c (a), `build.sh --run` with `DOC_ENGINE=qdrant` would be refused, which is acceptable for a developer launcher. | G1-c | — | read |
| docker/entrypoint.sh | 1 | multi-process launcher; `go_backend_enabled` includes the ingestor so `--migrate` runs first (`42e8e8195`) | renders `service_conf.yaml` and `exec bin/ragflow_server "$@"` (single process, auto-migrate) | take-tag. The lab image does not use this entrypoint: `Dockerfile.go-lab-app:18` `ENTRYPOINT ["/ragflow-go/bin/ragflow_server"]`. | none | — | read |
| AGENTS.md | 1 | Backend line without "The Python API … pending removal" (`c5adc9193`) | single-process OSS entrypoint, automatic migrations, plus the Python sentence | combine: the tag's single-process text without the Python sentence. Add one clause that the lab names a mode per container and runs `--migrate` separately (runbook). **Note:** the main checkout has an uncommitted `M AGENTS.md`; the merge must not carry or lose it unseen. | none | — | read |
| AGENTS.md | 2 | `cmd/ragflow-cli.go` path; legacy Python line removed | `ragflow_server.go` described as the single-process entrypoint; `cmd/ragflow-cli/`; Python line | combine: the tag's `ragflow_server.go` description; the lab's `cmd/ragflow-cli.go` path (that file exists in both trees); no Python line. | none | — | read |
| go.mod | 1 | `golang.org/x/sys` moved to the direct block (line 98 of the merged file), x/exp old | x/exp `v0.0.0-20260813180055-c1d0aacb2297` indirect, x/sys indirect | combine: the tag's x/exp line; no indirect x/sys line (the direct require stays). Then the build's module check confirms (`bash build.sh --go`). | none | — | read |

## Lab start surfaces (brief premise correction)

The brief names `docker/compose.go-lab.yml` / `compose.go-stack.yml` as the start commands. They are not: go-lab is
`qdrant-go`, and go-stack is MySQL, MinIO, NATS and Kvrocks. The lab app is `docker/compose.go-app.yml` (project `ragflow-go-app`,
entrypoint = the binary): `api` `["--api", "-f", "/ragflow-go/lab-conf/service_conf.yaml"]`, `ingestor` `["--ingestor", "-f", …]`,
`admin` `["--admin", "--init-superuser", "-f", …]`, and no syncer service. Findings:
- **`--init-superuser` is not a flag at the tag** (not registered in the tag's kingpin `parseArgsFrom`; `--admin` implies it).
  `compose.go-app.yml:182` must drop it, or the admin container fails at argument parse. Its comment (L33) stays true.
- Each container names a mode. At the tag each mode refuses an unmigrated DB ("database migration required. Run ragflow_server
  --migrate before starting"), so the compose needs the separate migrate run below. It has none today (L18 already says so).
- `scripts/restart_ingestor.sh:34` runs `./bin/ragflow_server --migrate` before stopping the old ingestor. With G1-b's waiting
  lock this stays correct. With the tag's try-lock it fails when another migrator runs.

## Shared schema widenings: Go and sidecar Peewee sides

All five auto-merged on the Go entity side (merged tree read): `tenant_model_instance.api_key` `varchar(4096)` (`5d234f50b`);
`user.last_login_tenant` size 32 (`e91c8e043`; `ensureLastLoginTenantColumn` in `MigrateLegacy`); model references size 35
on `chat`, `dataset`, `memory`, `skill_search`, `user_tenant` (`c7cd6a090`, through the table-driven `migrateColumnWidths` in
`RunMigrations`; `c556a5909`); `dialog.top_k` without `type:int` (`05c239a8c`). On the lab DB they apply in the one baseline run.

Peewee side (read): `db_models.py` keeps `TenantModelInstance.api_key CharField(max_length=512)`, model references at
`max_length=32`, `Dialog.top_k IntegerField`, and no `last_login_tenant`. Reach by call path: no canonical sidecar mode calls
`init_database_tables`/`migrate_db`/`widen_model_reference_columns`. Callers are the vendored `api/ragflow_server.py`
(never run in the lab), `api/db/init_data.py`, `harness/oracle_run.py:313` (oracle harness) and vendored tests. Peewee does not
enforce `max_length` on writes. Result: the Peewee definitions do not affect the lab DB, so **no vendor edit** (an edit would move
`manifest.json` digests and need an api/ingestor/admin recreate). The one hazard is `oracle_run.py` pointed at the lab DB:
`widen_model_reference_columns` would narrow the 35-character columns to 32, and `migrate_db` would retype `dialog.top_k`.
L38 already says that harness must not target a lab DB; restate it there. Open beyond G1: the sidecar resolves
`dialog.tenant_llm_id`/`knowledgebase.tenant_embd_id` as `tenant_model` ids, so a `gp-<group>` reference (35 characters, the
model-group feature) would not resolve in the sidecar. That is a wire question for the chat/model groups.

## MIGRATION RUNBOOK (draft, lab DB `ragflow_go` in `ragflow-go-stack-mysql-go-1`; depends on G1-a/G1-b/G1-c rulings)

0. **Preconditions.** The merged binary is built offline into a fresh `build-u2adm/bin-<topic>` (`bash build.sh --go`; LLD 20
   checked with `readelf -p .comment`). `--help` is checked per mode through `--entrypoint` on the lab app image. It must show
   the lab commands `--fork-abstain`, `--repair-linked-files` and no `--init-superuser`.
1. **Dry run on a copy (L38-f).** Restore a dump of `ragflow_go` into a scratch database on the lab MySQL. Run the merged
   binary's `--migrate` against it (a config pointing at the copy), then read: `database_version` has rows 0 and 1;
   `system_settings.mysql_migration.database.version` is gone; `fork_settings.backfill` and `model_type.layout` are unchanged;
   the fork tables are byte-identical (checksum per table, as in the D15/D16 dry runs); the widened columns appear in
   `information_schema` (`tenant_model_instance.api_key`, the size-35 model refs, `user.last_login_tenant`,
   `document.restored_version`, `dialog.top_k`); the af492ba97 rewrite touched only node-shape rows (REPORT: all 27 fork
   datasets and their 116 documents were already node shape, so expect no fork row changed); with D2 shipped, the model-type
   rows match the D2 design's list.
2. **Preflight.** Zero active `ingestion_task` rows (CREATED/SCHEDULED/RUNNING/STOPPING) and zero `task` rows with a non-empty
   `task_type` and `0 <= progress < 1`, except the by-design idle `visual_graph_due` markers. No ingestion is RUNNING (the sidecar
   is live-mounted).
3. **Backup.** `mysqldump` of `ragflow_go` (plus the Qdrant snapshot if the merge also touches fork collections), and the current
   binary copied to `ragflow-go-lab/backups/ragflow_server.pre-wp17-<ts>`.
4. **Stop the app.** `docker compose -f docker/compose.go-app.yml stop api ingestor admin`. Stop any other writer
   (`restart_ingestor.sh`, a running `--repair-linked-files --apply`, a `--fork-abstain` command).
5. **Swap the binary.** Write `ragflow_server.new` and `mv -f` it over the bind-mounted file (single-file bind mount inode
   rule).
6. **Compose edit (same deploy).** Drop `--init-superuser` from the admin command (`compose.go-app.yml:182`).
7. **Migrate once, app stopped.** `docker compose -f docker/compose.go-app.yml run --rm --no-deps api --migrate -f
   /ragflow-go/lab-conf/service_conf.yaml`. The tag's `--migrate` mode opens the DB and finds `database_version` missing
   (`NeedsMigration`). `migration.Migrate` takes the one migrate lock (G1-b: the lab's wait/watch semantics under the tag's
   name) and runs the baseline `dao.MigrateLegacy` in this order:
   `migrateModelTypeLayout` (lab, first; S3 marker known, so a no-op on the lab DB; the D2 step goes here or as its own
   marker-gated step if D2 ships) → `RunMigrations` (incl. `migrateColumnWidths`, the `api_key` widening, the model-group drops)
   → log-run identity, user_tenant dedupe → AutoMigrate of `autoMigrateModels` (upstream tables + the 5 fork tables +
   `CodexThreadMap`; adds `document.restored_version`, `user_tenant.tenant_scoring_id`; the dataset-version, chunk-version and
   file-commit EE lists are `nil` CE stubs, read in `dao/stub.go`) → billing → conversation split →
   parser configs → max_tokens → permissions → default models → provider unique index → knowledge-compile queues → DSL version
   columns/bindings → conversation references → resource user IDs (`v1.0.0.1`, already done) → **af492ba97
   `migrateIngestionLegacyConfigs` (`v1.0.0.2`, runs once)** → **`migrateAgentSessionVersions` (`v1.0.0.6`). Because the lab
   marker is below `v1.0.0.5`, it also runs `removeLegacyAgentSessionWorkflows`: it moves `api_4_conversation.dsl` into
   `runtime_state`, then drops the columns `api_4_conversation.dsl` and `version_title`, deletes the automatic draft
   `user_canvas_version` rows and drops `session_snapshot` (`44cb0253c`; read).** → lab
   `migrateForkSettingsGeneration`, `migrateVisionGeneration`, `migrateForkSettingsBackfill` (marker set, so skipped) →
   `ensureLastLoginTenantColumn` → `SeedSystemSettings` → conversation list indexes → `migrateIngestionTaskPipelineLogID` →
   `SeedCanvasTemplates` → (in `internal/migration/legacy.go`, after `dao.MigrateLegacy`) the lab enrichment verdict conversion
   (none left, so a no-op). Then it records ID 0, runs `v000001` (deletes the shared marker) and records ID 1. The widenings are
   not marker-gated: `modifyColumnTypes` (`api_key`, after `dropLegacyTenantModelInstanceAPIKeyIndex`), then
   `requireTenantModelInstanceAPIKeyWidened`, then `migrateColumnWidths` (size 35), all inside `RunMigrations`. Each reads the
   current width and alters only when the column is narrower (read). Exit 0 expected. A lock wait, or "another migration is
   running", means a writer was not stopped.
   Dry-run additions for this step: count `api_4_conversation` rows with a non-null `dsl` before the run, and check
   `runtime_state` after it. Count the `user_canvas_version` rows with `session_snapshot = 1` (they are deleted). The vendored
   Peewee `API4Conversation` still declares `dsl` and `version_title` (`db_models.py:1558,1563`). No canonical sidecar mode
   reaches it: the only non-app use is `document_service.doc_upload_and_parse`, which is not a canonical path, and the
   canonical abstain mode denies document reads. That is inferred by call path, not run.
8. **Verify the schema** as in the dry run (`information_schema`, `database_version`, lab marker rows).
9. **Start in order:** `up -d --no-deps --pull never --force-recreate api`, then `admin`, then `ingestor`. Each start runs the
   tag's `NeedsMigration` (passes) and then the lab start checks (`checkForkMode`, the fork backfill/settings-generation/vision
   generation gates, and for the ingestor the enrichment-verdict gate). Check `sha256sum` of the binary inside each container
   and `RestartCount`.
10. **After.** One retrieval smoke per test dataset (Psychology/music/TCM, `POST /api/v1/retrieval` with the tcm-copy token on
    `127.0.0.1:13000`). Scan api/ingestor/admin logs for `byte drift|traceback|panic`, "database migration required", "Fork
    mode check failed" and "Enrichment verdict check failed". The answer worker's `masked` line.
11. **Rollback.** Restore the dump into `ragflow_go` and put the pre-merge binary back. Do not start the pre-merge binary on the
    migrated DB. Its only downgrade guard, `checkDatabaseVersion`, reads the shared marker that `v000001` deleted, gets "", and
    lets the start through (inferred from HEAD `cmd/ragflow_server.go:818-824`). It would then run over a schema it does not
    know, so the restore is mandatory.

Later migrations (after this merge): under G1-a (a), a lab schema change needs the G1-a (b) mechanism decided first. Under the
tag model, upstream changes arrive as numbered steps and run on the next `--migrate`.

## Per-file one-line summary

- `cmd/ragflow_server.go`: take the tag's kingpin + `runServer`; re-seat the lab flags and commands, fork mode, the start gates
  and the publisher in `runServer`. Hunk 7 needs G1-a/G1-c; the auto-merged lab calls below hunk 4 are wrong.
- `internal/server/bootstrap/args.go`: combine the field sets on the tag's pointer types.
- `internal/common/status_message.go`: union of server types.
- `internal/dao/database.go`: the tag's InitDB/MigrateLegacy split, with the lab steps in `MigrateLegacy` (layout first, fork
  steps last), the lab gates moved to `runServer`, one lock (G1-a, G1-b).
- `internal/entity/document.go`: both fields.
- `internal/entity/types.go`: D2 open. The merged tree silently has Scoring = 1024, and `model_migration.go` maps decision 128,
  scoring 256.
- `internal/server/api/server.go`: keep `forkeval`, drop `task` and `wire`.
- `internal/server/config.go`, `doc_engine_config.go`, `environments.go`, `ingestor_config.go`: unions.
- `internal/server/config_getallconfigs_test.go`: imports without `viper`/`reflect`.
- `internal/admin/server.go`: the lab's `Bootstrap` in place of `InitDefaultAdmin`, no `SetLogger`.
- `internal/admin/service.go`: the lab's `createOwnerTenant`, without `ApplyDefaultTenantInviteEnabled`.
- `internal/storage/s3base.go`, `storage_common.go`, `storage_common_test.go`, `gcs_test.go`: the lab's fail-closed probes and
  Move removal plus the tag's `IsNotFound` and tests.
- `internal/server/syncer/server.go`: delete; the comment moves to `internal/syncer/server.go` (true only outside standalone).
- `docker/launch_backend_service.sh`: delete.
- `build.sh`, `docker/entrypoint.sh`: take-tag.
- `AGENTS.md`: tag text without the Python lines. `go.mod`: tag x/exp, x/sys stays direct.

## Files whose resolution needs a decision

- `cmd/ragflow_server.go` hunk 7: G1-a, G1-c (G1-d for the port).
- `internal/dao/database.go` hunks 3-5: G1-a, G1-b (must-keep 3).
- `internal/entity/types.go` (+ `dao/model_migration.go` map, outside G1): D2.
- `internal/server/syncer/server.go` re-seat comment truth and `build.sh` take-tag: G1-c.
- `config_getallconfigs_test.go`: D6 only if upstream's `TestPrintAllMasksCredentials` should return.

## Open questions

1. G1-a: lab steps beyond the baseline (a lab pass in `migration.Migrate`, or a reserved numbering agreed with upstream).
2. G1-b: confirm must-keep 3 means the lab's lock semantics inside upstream's single lock (recommended), not two locks.
3. G1-c: refuse standalone and chatter under fork mode, or audit the process-wide lab singletons for the in-process case.
4. D2: given `vendor/common/constants.py:111` (`VISION_RERANK = 256`), the unit 8 precedent and L38-e, should the
   provisional D2 flip to "Scoring takes a free bit", which the merged tree already does by accident (1<<10)? Also: what do
   upstream rows written with scoring = 256 need, if any exist (the lab DB has none from upstream; a fresh DB has none)?
5. (Settled) The provider manager: HEAD initialised it in `InitDB` (`database.go:433`). The commands therefore go after the
   tag's `models.InitProviderManager` in `runServer`.
6. G1-d: fix the tag's unassigned `port` in the lab or register it.
7. D7 heartbeat: accept the empty admin service view for the per-container lab, or keep a lab heartbeat (check the
   production fork's admin first).
8. Cross-group: `file_folder.go` `Storage.Move` callers (L47); `22ea6f46d` probe removals against L44/L50/L51/RC-507; the sidecar's
   resolution of `gp-` model-group references.
