# Review: U13 conf-mount amendment (PLAN §6 "Amendment 2026-12-10"), override, checklist B/D — sol r1

Reviewer: codex gpt-6.2-sol (profile: default; Codex app binary 0.175.0; EXIT 0; raw output /tmp/ragflow-go-codex-review-u13conf.out)
Scope: PLAN.md §6 amendment block (line 320ff), inputs/u13/compose.u13-conf.yml, checklist rows B/D.



## Wrapper verification notes (written while Codex runs)
- compose.go-app.yml: 0 `$` characters (no interpolation); all volume sources and admin env_file absolute; networks external by fixed name; no profiles, no build, no named volumes. docker/.env differs between trees (image tags, ports, MYSQL_TLS*), COMPOSE_PROFILES identical expression, no COMPOSE_PROJECT_NAME in either.
- main vs merge-base 5df5bd9ce: no conf/, vision_sidecar/, internal/rag/res change; HEAD vs ffdf1d59b: no vision_sidecar or rag/res diff.
- Spot-checks of conf_readers.md in the merged tree: cmd/ragflow_server.go:469 server.Init before :570 migrate return before :576 InitProviderManager(ConfDir()/models) — confirmed; dao/system_settings_seed.go:51-66 Warn-and-continue — confirmed; dao/database.go:827 SeedSystemSettings and :846 SeedCanvasTemplates inside MigrateLegacy — confirmed.
- Q2 lead: merged runner creates `database_version` (internal/migration/runner.go:105-107) and readVersion (:136-150) treats any row as initialized; pre-merge tree has no reference to database_version. A dump restore that does not drop the database leaves the new tables in place.
- Q3 lead: merged parser is kingpin (cmd/ragflow_server.go:73, :125 app.Parse returns error) and registers no `init-superuser` flag; main's compose admin command passes it.
- Q4 lead: pre-merge findAgentTemplatesDir / findIngestionTemplatesDir (canvas_template_seed.go:113-137, 266-280) are cwd-relative internal/... paths; merged adds ConfDir()/canvas_templates first (wp17 canvas_template_seed.go:191-205). Image WORKDIR /ragflow-go (Dockerfile.go-lab-app:16) copies no templates; compose mounts only two rag/res files under internal/. Neither binary finds a dir in the container.
- Q2 evidence: the dry-run dump (/home/jo/rf/ragflow-go-lab/backups/ragflow_go-dryrun-u13-20261210T101836Z.sql) has `CREATE DATABASE IF NOT EXISTS` (line 22), no DROP DATABASE, 59 `DROP TABLE IF EXISTS` / 59 CREATE TABLE. Merged entity tables absent from the dump: `database_version`, `codex_thread_map` (59→61 per checklist D3). A restore by loading this dump keeps both tables and `database_version` rows 0,1.
- Q3 evidence: merged cmd/stub.go:27 registerEEFlags registers nothing; no `init-superuser` flag in the merged parser → kingpin parse error at cmd/ragflow_server.go:125 for main's admin command. Compose files that reference compose.go-app (repo-wide): compose.go-app.q1e.yml, compose.go-app.image-cloud.yml, compose.chat-stub.yml, compose.go-egress.yml, compose.go-stack.yml, compose.w2a-*.yml, Dockerfile.go-lab-app. conf/ has no untracked or ignored files in either tree.
- Q4 runtime evidence: api container cwd /ragflow-go; /ragflow-go/conf/canvas_templates, internal/agent/templates, agent/templates, internal/ingestion/pipeline/template all absent; the running pre-merge api log already has 1 "No template directories found" WARN.
- --migrate initialises only config, audit logger, fork mode, MySQL before returning (wp17 cmd/ragflow_server.go:470-571).

## Impact checked
- `/ragflow-go/conf` readers reached in the merged tree (Codex + wrapper): api/ingestor/admin start: `models/*.json`, `all_models.json` via `InitProviderManager(ConfDir()/models)` (wp17 cmd/ragflow_server.go:576, internal/entity/models/model.go:262; lazy path internal/dao/model_provider.go:37); requests: `private.pem` (internal/common/password.go:200), `agentic_rag.yaml` (internal/agentic_rag/config.go:108); `--migrate` baseline only: `system_settings.json` (dao/system_settings_seed.go:51), `llm_factories.json` (dao/model_migration.go:646, tenant_model_max_tokens_migration.go:138), `canvas_templates/` probe (dao/canvas_template_seed.go:189-205). service_conf comes from `-f /ragflow-go/lab-conf/...` only. ES/OS/Infinity mappings not reached (doc_engine qdrant). conf_readers.md spot-checked at 3 cites: confirmed.
- Compose paths: none resolve differently from the wp17 directory (all absolute, no interpolation); Codex compared resolved JSON (only admin command + 3 conf sources differ). Changes beyond that: project working_dir/config_files labels and the service config hashes (forces a recreate, which is intended).
- `database_version` writers/readers (merged): runner.go:105-107 create, :136-150 readVersion, NeedsMigration at cmd/ragflow_server.go:~551; pre-merge tree: no reference.

## Findings
| # | Severity | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|
| F1 | High | PLAN.md:333-335 (amendment, U15 bullet) | Between step 7 and the U15 recreate nothing reserves the `ragflow-go-app` project: any recreate from main's compose file (e.g. vision_sidecar/harness/q1e_lab_window.py:344-347 `app_recreate`, `-p ragflow-go-app -f <main compose> up --force-recreate api admin`, or the image-cloud overlay) puts api on pre-merge conf/models against the migrated DB and starts admin with `--init-superuser`, which the merged kingpin parser rejects (no such flag; cmd/stub.go:27 registers none; app.Parse error at cmd/ragflow_server.go:125). | State that from F3 until U15 (or rollback) every app compose invocation uses the wp17 file + override, and that q1e/image-cloud windows are not run in that span (or run with the override). | VERIFIED |
| F2 | High | PLAN.md:332 (rollback sentence); also §6.8 | Restore mode unspecified. The dump has `CREATE DATABASE IF NOT EXISTS` (dump line 22), no DROP DATABASE, and DROP/CREATE only for its 59 tables, so an in-place restore keeps `database_version` (rows 000000, 000001) and `codex_thread_map`. The pre-merge binary ignores them, but a retry of U13 then reads latest=1 as initialized (runner.go:92-150), skips the baseline, exits 0 on a pre-merge schema, and the merged api passes NeedsMigration. | Rollback = DROP DATABASE + CREATE + load (or drop both new tables), then the A1 check: `database_version` absent, legacy marker `v1.0.0.1` present, before starting the pre-merge binary. | VERIFIED (code + dump); the second new table name is inferred from merged entity TableNames vs dump |
| F3 | Low | checklist.md:27 (B2) | Row has 5 cells under a 4-column header; the rendered Result column drops the build result (EXIT 0, sha256, copy). | Merge the correction into the Result cell. | VERIFIED |

## Verified clean
- Q1: no other resolution change (paths, .env, networks, volumes, env_file, profiles). docker/.env differs but nothing in compose.go-app.yml interpolates and the services declare no profiles.
- Q2 apart from F2: conf-derived rows (system_settings seed, tenant models from llm_factories) live in tables the dump drops and recreates, so a clean restore reverts them; pre-merge binary + main's pre-merge conf + main compose (with `--init-superuser`, accepted by the pre-merge parser) is the current consistent state.
- Q3: the specified U15 sequence itself has no mixed-conf window: main has no conf/, vision_sidecar/ or rag/res change since merge-base 5df5bd9ce; HEAD vs ffdf1d59b has no vision_sidecar/rag/res diff; conf/ has no untracked/ignored files in either tree. The only window is F1 (an out-of-sequence recreate). Make the U15 equality check a filesystem compare (`diff -r`), since the mount is the directory, not a git tree.
- Q4: not a regression. Pre-merge seeder (canvas_template_seed.go:113-137, 266-280) and merged seeder (wp17 :39-48, :189-205) both look only for cwd-relative internal/... dirs (merged adds ConfDir()/canvas_templates); none exists in the api container (probe: cwd /ragflow-go, all candidates absent); the running pre-merge api log already holds 1 identical WARN; the dump has 0 `canvas_template` INSERTs. Note (pre-existing, not this amendment): the merged seeder runs only in the baseline, so a later template mount would not seed a versioned DB.
- --migrate reaches only config, audit logger, fork mode and MySQL before returning (wp17 cmd/ragflow_server.go:470-571), so the dry-run isolation claim in D2 holds.

## Tests touched
None (plan/checklist/compose override only).

## Verdict
APPROVE WITH CHANGES: F1 and F2 are wording additions to the amendment (no code); F3 cosmetic. Codex's own verdict was REVISE on the same two findings.
