# D16 facts: schema/migrations, native deps + build, non-Go packaging (rc3 03c124615 -> v1.0.0 db1cd5929)

Read-only audit, 2026-11-07. Refs: rc3 = `03c124615`, lab tip = `4a3e80608`, upstream = `v1.0.0`. All upstream content read
with `git show v1.0.0:<path>` / `git diff 03c124615 v1.0.0` (the worktree is mid-merge, so working-tree files are not evidence).
Lab-side file lists from `git diff --diff-filter=A 03c124615 4a3e80608` (lab-only files).

## 1. Schema / migrations

### 1.1 Net schema delta (entity tags + explicit migrate steps)

Nothing is dropped or renamed net. `process_end_at` was added (f3be80433, #21888), reverted (f06c4481a) and the field
removed for good (58360341a, #21906); rc3 had no such field (entity diff shows no removed `ProcessEndAt`), so no DB column
appears or disappears. Pin `entity/pipeline_process_end_at_removed_test.go` guards it.

| # | Commit / PR | Table | Change | Mechanism | Idempotent | Peewee model (db_models.py @ lab tip) | Boundary effect |
|---|---|---|---|---|---|---|---|
| S1 | 84705f75c #21914 (+535e8f6d1 #21921 adds SkillSpace to AutoMigrate) | `dialog`, `knowledgebase`, `document`, `file`, `search`, `memory`, `connector`, `mcp_server`, `chat_channel`, `compilation_template`, `compilation_template_group`, `skill_spaces`, `evaluation_datasets` | ADD `user_id varchar(32) NOT NULL DEFAULT '' ` + index (`idx_<table>_user_id`) | AutoMigrate (entity tag) | yes (AutoMigrate) | Peewee declares none of these `user_id` columns (only conversation/api_4_conversation/user_canvas/user_tenant/invitation_code have one) | ADDED -> tolerated. A Peewee/sidecar INSERT omits it and gets `''` (default) |
| S2 | 84705f75c #21914 | same 13 tables | DATA: backfill `user_id` where NULL/'' from `NULLIF(created_by,'')` (file, knowledgebase, search, document, evaluation_datasets; with `tenant_id` fallback except document) or from `tenant_id` (others). `resource_user_id_migration.go:33-97` | versioned step, last in `--migrate` (`database.go:443`), marker **`v1.0.0.1`** | yes (skip by marker; WHERE user_id IS NULL OR ''). Errors out if `user_id` missing after AutoMigrate | n/a | none on the boundary; document rows with empty `created_by` stay `''` |
| S3 | 6ece20514 #22020 | `pipeline_operation_log.pipeline_title` | WIDEN varchar(32) -> varchar(255) (`common.PipelineTitleLimit`) | `migrateNameColumnWidths` (`migration.go:124-175`), first step after RunMigrations entry; reads ColumnTypes, `AlterColumn` only if narrower | yes | `pipeline_title = CharField(max_length=32)` (db_models.py:1709) | WIDENED -> tolerated (read is fine; Peewee max_length is not enforced on MySQL write; `migrate_db` never alters it). MySQL may rebuild the table (comment says run under `--migrate`) |
| S4 | 6ece20514 #22020 | `tenant.name` | WIDEN varchar(100) -> varchar(128) (`common.TenantNameLimit`) | same `migrateNameColumnWidths` | yes | `name = CharField(max_length=100)` (db_models.py:1143) | WIDENED -> tolerated; Peewee `migrate_db` has no `alter_db_column_type` on tenant.name |
| S5 | 5b54cb0da #21916 | `pipeline_operation_log` | ADD `pipeline_version_id varchar(32) NULL` (no index) | explicit `ALTER TABLE ... ADD COLUMN` in `migrateIngestionLogRunIdentity` (guarded by `HasColumn` + duplicate-column error, MySQL 1060 or PG 42701) | yes | not declared | ADDED -> tolerated |
| S6 | 21032357b (channels: agent workflows) | `chat_channel` | ADD `agent_id varchar(32) NULL` + index | AutoMigrate | yes | already declared: `agent_id CharField(max_length=32, null=True, index=True)` (db_models.py:1766; Peewee `migrate_db` adds it too, :2685) | same column set. GORM's plain `index` tag is checked by NAME (`HasIndex`), so where Peewee already created `chat_channel_agent_id`, AutoMigrate adds `idx_chat_channel_agent_id` beside it: a harmless duplicate index, expect it in the dry-run diff |
| S7 | 13a1974b9 #21955 | `system_settings` | DATA: `SeedSystemSettings` inserts rows from `conf/system_settings.json` whose `name` is missing; never updates existing rows. Runs on **every start** (both migrate and server mode, `database.go:463`), replaces the EE stub `initializeSystemSettingsEE` (removed from `dao/stub.go`) | startup seeder | yes (insert-missing only) | `SystemSettings` declared | rows only. `conf/system_settings.json` is unchanged rc3->v1.0.0 (not in `git diff --stat -- conf`); first entry `enable_whitelist=true`. No Go reader of `enable_whitelist` at v1.0.0 (`git grep` over `internal`, non-test) and none in `vision_sidecar` non-test Python, so that row is inert for the lab. The seeder resolves `conf/system_settings.json` relative to the CWD; the app containers run in `/ragflow-go` with main-checkout `conf/` mounted at `/ragflow-go/conf`, so it WILL fire on the first v1.0.0 start. To verify on the lab DB copy: which seed names are absent (they would appear with file defaults on first v1.0.0 start, e.g. `enable_whitelist`) |
| S8 | 1afe6eaa9 #22083 et al. | system_settings marker | marker constants LOWERED: `knowledgebaseParserConfigTargetVersion` v1.0.0-rc2 -> `v1.0.0-rc2.dev1`; `tenantModelMaxTokensTargetVersion` v1.0.0-rc2 -> `v1.0.0-rc2.dev2` | constants | n/a | n/a | none: lab DB marker `v1.0.0-rc3.dev7` (ledger go_migration_execution.md:296 records it after the D15 `--migrate`; live DB not queried) sorts above both, so they skip |
| S9 | 84705f75c #21914 | `migration_version.go` | version parser accepts a 4th numeric component (`v1.0.0.1` -> `v1.0.0-1`) and orders a PEP 440 post-release above the release and above every rc/dev | code | n/a | n/a | see 1.3 (rollback hazard) |

Other v1.0.0 dao changes with no DDL on shared tables: vastbase/PostgreSQL metadata dialector (`database.go`, `gorm.io/driver/postgres`
v1.5.7, `lib/pq`; only when `DatabaseType()=="vastbase"`, lab is MySQL), `isVastbaseMetaDB` early-return in the
column-alignment specs, `conversation_history_migration.go` uses `Model(historyModel(...))` instead of `Table(...)` (rc1 marker,
already applied), `ingestion_parser_config_migration.go` sorted extractor keys (marker already applied), `JSONMap.Scan` now
accepts a JSON-encoded string and empty string (read-path widening; relevant because the fork/Peewee may have stored quoted JSON).
`model_context.go` deleted (184 lines; owner of consolidated model access, 6aec415a3 #21740) - code, not schema; covered by the
conflict auditors.

### 1.2 Migrate order and marker after v1.0.0

`--migrate` order at v1.0.0 (`database.go:384-453`): IngestionLogRunIdentity -> UserTenantDuplicates -> AutoMigrate loop
-> BillingEE -> ConversationHistory (rc1) -> IngestionParserConfigs (rc2.dev1) -> TenantModelMaxTokens (rc2.dev2) -> Permissions
(rc3.dev4) -> TenantDefaultModels (rc3.dev5) -> TenantModelProviderUserUniqueIndex -> KnowledgeCompileQueues (rc3.dev5) ->
ConversationReferences (rc3.dev7) -> **ResourceUserIDs (v1.0.0.1)**; `RunMigrations` (migration.go:63) now starts with
`migrateNameColumnWidths`. Marker after a v1.0.0 migrate: **`v1.0.0.1`** (`mysql_migration.database.version`). From a DB at
`v1.0.0-rc3.dev7` only S2 (versioned) plus the unversioned S3/S4/S5/S1 DDL do work. The lab tip carries no marker constant
of its own beyond rc3's (`git grep TargetVersion 4a3e80608 -- internal/dao` = rc3 list).

### 1.3 Hazards

- H1 rollback: an rc3/lab-tip binary reading marker `v1.0.0.1` hits `parseMigrationVersion` -> invalid -> `""` ->
  `shouldSkipMigration` returns false (rc3 migration_version.go:117-124), so a `--migrate` run with the OLD binary after
  the v1.0.0 migrate re-runs every versioned rc3 step. Server-mode start does not run them. Rollback = DB restore, not
  binary swap + migrate.
- H2 lab writers leave `user_id = ''` on rows they create after the migrate (S2 backfills only at `--migrate`). Upstream
  creates set it (e.g. `dao/file.go` +`UserID: createdBy/tenantID`, `kb.go:131`, `search.go:154`, `document_crud.go:365`
  fall back to `CreatedBy`). Upstream reader that depends on it: `DocumentDAO.CountByUserID` (v1.0.0 dao/document.go:526-533,
  `WHERE user_id = ?`), used by the upload quota (#22076 92816b46c) -> lab-created docs are not counted (permissive, not a
  failure). Lab-only writers that build these entities (lab tip):
  - `internal/forkquery/labdata/columns.go:211` (Knowledgebase), `:241` (Document), `:267` (File), `:288` (Tenant: name from
    prod, varchar(100) source fits 128), `:515` (PipelineOperationLog, `pipeline_title = parser_id`: fits 32 and 255).
  - `internal/service/dataset/fork_routes.go:279` (fork dataset create: `CreatedBy: tenantID`, no `UserID`).
  - Whether `admitDocuments` (`ingestion/forkrun/admit.go:199`) creates or only updates documents: not settled here (to check
    with codegraph after the merge). Lab-only files other than these touch the 13 tables only with `Model(...).Where/Updates/Pluck`.
  Decision for the plan: set `UserID` in these writers (as upstream does: `created_by`, else `tenant_id`) or accept `''`.
- H3 no lab Go code reads/writes a dropped or renamed column from this range (none dropped/renamed). Readers of the widened
  `pipeline_title`: `dao/pipeline_operation_log.go:245-247`, `ingestion/task/pipeline_executor.go:1008`,
  `service/dataset/ingestion.go:426`, `dao/order_by.go:178` - unaffected by widening.
- H4 Peewee `init_database_tables`/`migrate_db`/`ensure_model_indexes` (would add Peewee indexes/columns) are reached only from
  `vision_sidecar/harness/oracle_run.py:305` and `db_models.py:1084/2739` (inside `init_database_tables`); no lab worker
  start path calls them (grep over `vision_sidecar/**/*.py` excluding tests). Peewee `migrate_db` never narrows
  `tenant.name` or `pipeline_title` (no `alter_db_column_type` for them).
- H5 answer-mode narrowing: only removed/narrowed columns raise `schema_divergent`; this range adds/widens only, so no new
  masked column. (The rc3 tenant-default-column drop from D15 §5a is unchanged by v1.0.0.)

### 1.4 Merge note for the schema auditors

`internal/dao/database.go` and `internal/dao/migration.go` are in the 33-conflict list (`d16_facts/conflicts.txt`). The
resolution must keep, from v1.0.0: `migrateNameColumnWidths` first in `RunMigrations`; the `pipeline_version_id` ADD in
`migrateIngestionLogRunIdentity`; `isDuplicateColumnError` PG branch; `migrateResourceUserIDs` LAST in the migrate list
(its marker `v1.0.0.1` is the highest; if it ran before a lower-marker step, that step would be skipped forever because
the marker is shared, as D15 §8.6 noted for order); `SeedSystemSettings` replacing `initializeSystemSettingsEE`;
`entity.SkillSpace` in `autoMigrateModels`; and the lab's migrate lock around all of it.

Lab server-start guard: the only lab reader that refuses a server start on an unmigrated DB is
`errForkSettingsNotBackfilled` (lab tip `internal/dao/migration.go:1184-1222`, rebase invariant L18). It reads its OWN
`system_settings` row `fork_settings.backfill` and requires value `gate-f-d` (string equality); it does not read the shared
`mysql_migration.database.version` marker, so the move to `v1.0.0.1` does not affect it. It lives in the conflicted
`migration.go`: the resolution must keep it. No other lab code compares the shared marker (grep of lab tip `internal`, `cmd`).

## 2. Native deps + build

### 2.1 Upstream rc3 -> v1.0.0

- `tools/scripts/download_dev_deps.py`, `deps/download_deps.py`, root `Dockerfile`, `docker/entrypoint.sh`: **unchanged**
  (`git diff --stat 03c124615 v1.0.0` lists none of them). Pins at v1.0.0 (same as rc3): ORT `1.29.0`, release tag
  `onnxruntime-v1.29.0-patch2` (download_dev_deps.py:86,96), pdf_oxide `0.3.73` (:101, build.sh:70), pdfium `7809`
  (:106, build.sh:66), ORT archive sha256 pins in build.sh (`check_onnxruntime_deps`, linux-x86_64 `1d41cc9c...74da1`,
  unchanged). Linker selection (`-fuse-ld=lld`, build.sh:864-878) unchanged.
- **office_oxide 0.1.12 -> 0.1.16** comes only from `go.mod` (`github.com/yfedoseev/office_oxide/go v0.1.16`). build.sh:57 and
  download_dev_deps.py:205-210 both derive the version from go.mod. Archive URL (linux/amd64):
  `https://github.com/yfedoseev/office_oxide/releases/download/v0.1.16/native-linux-x86_64.tar.gz`. **No digest is pinned**
  for office_oxide anywhere (download_dev_deps.py only checks the version string inside `lib/liboffice_oxide.a`, :326-329;
  build.sh `check_office_oxide_deps` :496-545 checks `strings liboffice_oxide.a | grep -Fx 0.1.16`). The digest must be
  recorded by whoever downloads it (the plan should record sha256 of the tarball and of `liboffice_oxide.a`).
- build.sh diff (14+/21-): comment for `RAGFLOW_GO_TAGS=ee` ("this tree carries the enterprise sources"); macOS ORT link uses
  `-Wl,-u,_OrtGetApiBase` instead of `-force_load` and adds `-framework Foundation` on darwin. **No Linux behaviour change**, no new
  flags, no path or cache change.
- `internal/development.md`: new "API response helpers" section; macOS link notes; ORT prefix derivation snippet. Docs only.
- `internal/common/environments.go` (+7): new env names `DEEPL_API_KEY`, `QWEATHER_API_KEY`, `MINERU_TIMEOUT`,
  `EXTRACTOR_CONCURRENCY` (default 10, process-wide bound on Extractor chunk jobs; docker/.env documents it).
- go.mod other: `gorm.io/driver/postgres v1.5.7` (Vastbase metadata DB; pulls `jackc/pgx/v5 v5.10.0`, `lib/pq v1.10.9`),
  `richardlehane/mscfb v1.0.8` direct, infinity-go-sdk replace -> `v0.0.0-20261105024148-2fffa346354f`.

### 2.2 Cache-wipe mechanism (why a new root)

`check_office_oxide_deps` (v1.0.0 build.sh:521-529, same code in rc3): when the cached lib's version string differs from
go.mod it runs `rm -rf "${OFFICE_OXIDE_PREFIX}" deps/<asset>` and then `uv run tools/scripts/download_dev_deps.py`. In the
offline builder (`--network none`, `GOPROXY=off`) the download fails AFTER the wipe, so running the v1.0.0 tree on
`build-rc3` would destroy rc3's office_oxide 0.1.12 and fail. `_seed_from_system` (build.sh) copies
`/opt/ragflow-native-libs/office_oxide` (runner image: 0.1.12, per `docker/README.go-lab-build.md`) only when the cache dir is
absent, which would also land on a mismatch. So the new root must hold 0.1.16 before the first build.

### 2.3 Lab tip

- `git diff 03c124615 4a3e80608 -- build.sh`: +5 lines in `run()` (`--migrate` before starting servers; `build.sh --run` only).
  Upstream did not touch `run()`; build.sh merged cleanly (`git status`: `M build.sh`, not conflicted).
- Lab go.mod vs rc3: only `golang.org/x/sys v0.49.0` moved from indirect to direct; v1.0.0 has it indirect again (go.mod not
  conflicted; check `go mod tidy` result does not drop a lab direct import).
- Live binary path: all three app containers bind `/home/jo/rf/ragflow-go-lab/build/bin/ragflow_server` and
  `/home/jo/rf/ragflow_go/conf` (main checkout) (`docker inspect`, 2026-11-07). conf/ changes with the merge
  (`llm_factories.json`, new `conf/models/{minicpm_ocr,somark,synap,wally}.json`, `zhipu-ai.json`, `service_conf.yaml` vastbase
  keys): once the merge lands in the main checkout, a restart of the OLD binary reads v1.0.0 conf. The deploy must swap
  binary and conf together.

### 2.4 Existing roots under /home/jo/rf/ragflow-go-lab/ (ls + `strings` on archives, read-only)

| Root | office_oxide (lib version string) | ORT dirs in native/onnxruntime/static_lib | pdfium | pdf_oxide | go-mod/go-cache/wordnet |
|---|---|---|---|---|---|
| `build` (shared; its `bin/` is the live binary) | `office_oxide` 0.1.12; also `office_oxide.rc1-0.1.9`, `office_oxide.runner-0.1.12`; `deps/office_oxide-v0.1.9.tar.gz` | 1.23.2-glibc2_28, 1.29.0-glibc2_28, `v1.29.0-2da6c6ac8165a16e`, `v1.29.0-d5e6a117d7444fe3`; also `onnxruntime.rc2-2da6c6ac/` | 7809 (VERSION BUILD=7809) | dir present (no version string found by `strings`) | real dirs |
| `build-r36` | 0.1.12 | same four | 7809 | present | symlinks to `build/` |
| `build-rc2` | 0.1.12 | 1.23.2, 1.29.0, `v1.29.0-2da6c6ac...` (no d5e6a117) | 7809 | present | symlinks |
| `build-rc3` | 0.1.12 | same four as `build`; plus `ort-rc2-backup/onnxruntime-linux-x64-static_lib-1.29.0-glibc2_28` | 7809 | present | symlinks |
| `build-r72bin` | - (holds only `ragflow_server`, `ragflow-cli`) | - | - | - | - |

Which ORT dir is the patch2 one (`2da6c6ac` vs `d5e6a117`) is not settled here; D15 §8.7a verified rc3's root digest.
No office_oxide 0.1.16 archive exists anywhere under `/home/jo/rf` (find, maxdepth 4).

### 2.5 What `build-v100` needs

1. Copy from `build-rc3`: `native/` (ORT, pdfium, pdf_oxide unchanged pins), `cpp/` only as a warm cache: upstream CHANGED `internal/binding/cpp` (13 files, +207/-78), so run `build.sh --cpp`
   (or `--all`) on the new root, not `--go` alone, `script-cache/` (ORT linker manifest,
   `ort_dynamic_list.txt`), `deps/cl100k_base.tiktoken`, empty `tmp/`, a PRIVATE `bin/`. Symlink `go-mod`, `go-cache`,
   `wordnet` to `build/` as the other roots do.
2. Replace `native/office_oxide` with the 0.1.16 `native-linux-x86_64.tar.gz` (lib/liboffice_oxide.a + include/office_oxide_c/),
   downloaded on the host (network step, needs OK), sha256 recorded, `strings lib/liboffice_oxide.a | grep -Fx 0.1.16` checked.
3. Seed the shared offline Go module cache (`build/go-mod`) with the three modules that v1.0.0 needs and the cache lacks
   (computed: v1.0.0 go.sum zips missing from the cache minus those already missing at the lab tip):
   `github.com/yfedoseev/office_oxide/go v0.1.16`, `gorm.io/driver/postgres v1.5.7`,
   `github.com/infiniflow/infinity/go v0.0.0-20261105024148-2fffa346354f`. (`jackc/pgx/v5 v5.10.0` and `lib/pq v1.10.9` are
   present.) Writes to the SHARED go-mod are additive (new versions only).
4. Run `GO_LAB_BUILD=.../build-v100 bash docker/go-lab-test.sh` / the builder recipe; confirm LLD 20 and `--help` per mode.

## 3. Other non-Go packaging

- `web/package.json`, `web/package-lock.json`, `web/vite.config.ts`: **unchanged on both sides** (`git diff --stat` empty for
  03c124615..v1.0.0 and 03c124615..4a3e80608). No orphan audit and no lockfile regeneration needed for D16. (web/ has 297
  changed files upstream in source only.)
- Root `Dockerfile`, `Dockerfile_base`, `Dockerfile_ci`, `docker/entrypoint.sh`, `docker/launch_backend_service.sh`: unchanged
  upstream. The lab's `Dockerfile.go-lab-app` / `Dockerfile.go-lab-builder` need no change for v1.0.0: the builder image's
  `/opt` office_oxide stays 0.1.12, which is harmless only because the root's `native/office_oxide` exists (2.2); the README
  sentence "native libraries match the pins of upstream v1.0.0-rc2 (office_oxide 0.1.12)" becomes stale and should say the
  root carries 0.1.16.
- `docker/docker-compose-base.yml`: infinity image v0.7.4 -> v0.7.5 (`infinity_conf.toml` version 0.7.5); vastbase
  `metadata-vastbase` profile, `VB_META_DBNAME`, `OTHER_PG_CONF=lower_case_table_names=1`. Lab doc engine is qdrant
  (`service_conf.go-lab.yaml.tmpl:6`) and DB is MySQL: no effect.
- `docker/service_conf.yaml.template` / `conf/service_conf.yaml`: `vastbase.{name,max_connections,stale_timeout}` (read only
  when DB_TYPE=vastbase). `DatabaseType()` = env `DB_TYPE` else `general.database`; the lab template need not add them.
- `docker/.env`: `ALLOW_ANY_HOST` scope widened (#21949: now also model requests, agent tools, MCP; dev-only);
  `EXTRACTOR_CONCURRENCY` documented; `RAGFLOW_IMAGE` v1.0.0. The lab compose files set neither `ALLOW_ANY_HOST` nor
  `EXTRACTOR_*` (grep of compose.go-lab/app/stack + lab conf template). Whether the lab's egress-proxied model URLs
  (private-host egress containers) now hit the widened host guard is a code question for the conflict auditors (#21949
  `ba80c3de0`, #22072 `b83be6d0a`).
- `docker/nginx/ragflow*.conf`: `index.html` no-store, SPA fallback for `/chunk/...`, immutable `/(chunk|entry|assets)/`. Lab
  compose has no nginx; relevant only if rf-chat-go/frontend serving copies these files (not checked).
- `.github/workflows/release.yml`, `sep-tests.yml`: CI only, not used by the lab.

## 4. Decisions the plan must make

- D-a Lab writers and `user_id` (H2): set `UserID` in `labdata/columns.go` (kb/doc/file) and `fork_routes.go:279` like upstream
  (created_by, else tenant_id), with one pin each, or accept `''` (document quota undercount only). Check `admitDocuments`.
- D-b Migrate step order in the conflicted `database.go`/`migration.go` resolution: `migrateResourceUserIDs` last (marker
  `v1.0.0.1`), `migrateNameColumnWidths` first, inside the lab migrate lock; dry run on a DB copy asserts marker `v1.0.0.1`,
  `tenant.name` varchar(128), `pipeline_operation_log.pipeline_title` varchar(255), `pipeline_version_id` present, 13
  `user_id` columns backfilled, fork tables unchanged.
- D-c Rollback = DB restore (H1: an rc3 binary's `--migrate` re-runs every versioned step after marker `v1.0.0.1`).
- D-d `system_settings` seeding on every start (S7, fires in the lab): list on the DB copy which seed names are missing before
  the first v1.0.0 start and check each one's Go reader (`enable_whitelist` has none); pre-set any whose default would change
  lab behaviour.
- D-g Keep the lab guard `errForkSettingsNotBackfilled` (own marker `fork_settings.backfill`=`gate-f-d`) in the
  `migration.go` resolution.
- D-e New build root `build-v100`: host download of office_oxide 0.1.16 (network, record sha256: none is pinned upstream),
  seed 3 Go modules into the shared go-mod, full `--all` (cpp changed), private bin; never point v1.0.0 at `build-rc3`.
- D-f Deploy swaps binary and `conf/` together (conf is bind-mounted from the main checkout); infinity/vastbase/nginx changes
  need no lab action.

## 5. Not verified here

- Live lab DB marker and missing seed rows (no DB query allowed in this role).
- Which ORT dir in `build-rc3` is the linked patch2 one.
- office_oxide 0.1.16 API: CLOSED as a lab question. No lab-only file imports office_oxide (scan of the 150 lab-added
  non-test files) and `git diff --stat 03c124615 4a3e80608 -- internal/deepdoc/parser/office` is empty, so the only callers are
  upstream's, which v1.0.0 already builds against 0.1.16.
- `admitDocuments` create-vs-update; #21949/#22072 host-guard effect on the lab egress URLs.
