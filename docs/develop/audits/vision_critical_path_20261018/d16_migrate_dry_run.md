# D16 §7 migrate dry run on a copy of the lab DB (2026-11-08)

Branch `lab/d16-v100` at merge commit `eb7b95f5f`; binary `/home/jo/rf/ragflow-go-lab/build-v100/bin/ragflow_server`
(sha256 `b212b304…`, unchanged after the run). Method: D15 §8.6 (`d15_migrate_dry_run.md`). Evidence:
`d16_migrate_dry_run/`.

## Setup

- Copy: one `mysqldump --single-transaction --quick --no-tablespaces` of the lab `ragflow_go` as `golab` (19.8 MB,
  finished 2026-11-07 23:59:16 UTC, 57 tables, marker `v1.0.0-rc3.dev7`). A lab parse was running. The lab database
  was only read: one grants/size probe and the dump.
- Throwaway: `d16-dryrun-mysql` at the lab image digest (`mysql@sha256:2764fe57…`), the lab server flags, network
  `d16-dryrun-net` (`--internal`, alias `mysql-it`, no published ports). `golab` has the same grants as on the lab
  (`ALL PRIVILEGES ON ragflow_go.*`), and the migrate ran as `golab`, the user the deploy uses.
- Migrate: `ragflow_server --migrate` in `ragflow-go-lab-app:local`, read-only rootfs, uid 1000, cwd `/ragflow-go`,
  the worktree `conf/` mounted at `/ragflow-go/conf` (the same place as in the deploy), and a copy of
  `service_conf.go-lab.yaml` with only `mysql.host`/`password` changed. The configuration dump lines are removed from
  the logs.
- Snapshots (`snap.sh.txt`): D15's script plus `connector`, `pipeline_operation_log`, `system_settings` in full and
  the per-table owner-source/`user_id` counts with `migrateResourceUserIDs`' own column list
  (`internal/dao/resource_user_id_migration.go`).

## Pre-checks (`pre_checks.txt`, `user_id_backfill.txt`, `system_settings_seed.txt`)

- Marker `v1.0.0-rc3.dev7`. Every tenant (3) has an active owner `user_tenant` row.
- Rows with no owner source (owner column empty and, where there is one, fallback empty): 0 on every resource table.
  Rows: `dialog` 4, `file` 147, `knowledgebase` 27, `document` 116. The other 8 tables have 0 rows, including
  `connector`. `skill_spaces` does not exist yet.
- `system_settings`: all 15 names in `conf/system_settings.json` were missing (the table held 4 rows: the marker and
  3 others).
- Widths before: `pipeline_operation_log.pipeline_title varchar(32)`, `tenant.name varchar(100)`.

## Result, run 1 (`migrate_run1.txt`)

- Exit 0 in about 1.1 s (00:00:29.265 to 00:00:30.377). Marker `v1.0.0-rc3.dev7` -> `v1.0.0.1` (`marker_diff.txt`).
- Schema (`schema_diff.txt`): `user_id varchar(32) NOT NULL DEFAULT ''` and `idx_<table>_user_id` on the 12 existing
  resource tables; new table `skill_spaces` (with `user_id`); `pipeline_operation_log.pipeline_title` 32 -> 255,
  `tenant.name` 100 -> 128 (the log says "Widened name column" for both); `pipeline_operation_log.pipeline_version_id`
  added (NULL on all 281 rows); `chat_channel.agent_id varchar(32) NULL` + `idx_chat_channel_agent_id` (facts S6).
  Nothing was dropped or renamed. The widened columns lose their explicit `CHARACTER SET utf8mb4` clause in
  `SHOW CREATE TABLE`, but the charset does not change: it equals the table default (utf8mb4 /
  utf8mb4_unicode_ci), so MySQL simply stops printing it.
- `idx_chat_channel_agent_id`: the expected duplicate does **not** occur. The lab `chat_channel` had no `agent_id`
  column at all (Peewee's `migrate_db` never ran on the lab database), so GORM adds the column and its only index. The
  duplicate can still appear on a database where Peewee created `chat_channel_agent_id` first.
- Row counts (`row_counts_diff.txt`): only `+skill_spaces 0` and `system_settings` 4 -> 19.
- Backfill (`user_id_backfill.txt`): `user_id` empty on 0 rows of every table, and equal to the expected owner
  expression on every row. `document`/`knowledgebase`/`file` = `created_by` on 116/27/147 rows, `dialog` = `tenant_id`
  on 4 rows. `connector`: 0 empty, but the lab has no connector rows, so the connector backfill went untested on real
  data.
- Unchanged byte for byte (`fork_tables_cmp.txt`): `fork_dataset_profile`, `fork_document_config`,
  `fork_object_inventory` (62 583 rows), `fork_enrichment_decision`, `tenant_model`, `tenant_model_provider`,
  `tenant_model_instance`, `user_tenant`, `tenant`, `ingestion_task`, `connector`. `document`, `knowledgebase`,
  `pipeline_operation_log`: every old column is identical. The only additions are the new columns.
- Seed: "Seeded system settings count 15". All 15 names are now present and their values equal the conf. The 4 rows
  that were there before kept their values, apart from the marker.

## Idempotence, run 2 (`migrate_run2.txt`, `idempotence.txt`)

- Exit 0. No seed line (nothing missing), no widen lines. The snapshots after run 1 and run 2 match in every file:
  schema, counts, marker, every dumped table, and `system_settings` with its timestamps.

## Integration pins on the same server (`integration_results.txt`)

- Run through `docker/go-lab-test.sh` (scratch copy: `REPO` = the worktree, `--network d16-dryrun-net`,
  `build.sh --test-integration-go`, `GO_LAB_BUILD=build-v100`, DSN `root@mysql-it` via `--env-file`), exit 0:
  `TestConcurrentMigratesRunOneAfterTheOtherOnMySQL` (the full v1.0.0 `migrateSchema` under the lock),
  `TestAddColumnAcceptsAColumnAddedAfterItsCheckOnMySQL`, `TestMigrateStopsWhenItsLockSessionDies` (`internal/dao`);
  `TestForkApplyRacingUploadAndPatchDoesNotDeadlockOnMySQL`, `TestUploadRacingDatasetDeleteDoesNotDeadlockOnMySQL`
  (`internal/service/document`). All five PASS, none skipped. Unlike D15, the integration-tagged files compiled
  without a fixture fix.
- The pins use their own databases. A snapshot after the pins equals the one after run 2.

## Unexpected or worth recording

- `chat_channel.agent_id`: the brief's "adds only" list leaves the column out; `d16_facts` S6 lists it. It is new on
  the lab, and its index has no duplicate (see above).
- `Modifying column type dialog.top_k bigint -> int` is logged on both runs, but the column stays `bigint`. D15
  logged the same line, so it predates v1.0.0. It has no effect on the schema.
- `No template directories found, skipping canvas template seeding` is logged on both runs, as in D15.
- The seed sets `enable_whitelist = "true"`. The only readers are the admin frontend (`web/src/pages/admin/whitelist.tsx`,
  `web/src/ee/...`); no Go code reads it in this tree. Check the admin UI after the deploy.

## For the deploy

- The migrate takes about 1 s on this data. `--migrate` must run with cwd `/ragflow-go` and `conf/` mounted there.
  Otherwise the seeder only warns (`conf/system_settings.json not found`) and still exits 0. The lab apps mount the
  main checkout's `conf/`. Its `system_settings.json` is already byte-identical to the worktree's. The 15 names are
  missing on the lab only because the rc3 binary has no seeder (`SeedSystemSettings` is absent from the main checkout).
  After the deploy, check the 15 names, as `system_settings_seed.txt` does; the exit code alone proves nothing.
- Not covered by this run: plan §7's second half, the answer worker and `LabTenantDefaultsTests` on the migrated
  copy. The copy has been removed, so that check needs a fresh dump.
- Cleanup: the throwaway container and network are removed, and so are the scratch password and config files.
