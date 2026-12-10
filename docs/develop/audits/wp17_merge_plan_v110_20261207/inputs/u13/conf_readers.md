# conf/ readers in the merged tree (ffdf1d59b) — U13 input

Scope: Go readers of files under conf/ in /home/jo/rf/ragflow_go-wp17 (HEAD ffdf1d59b, clean). Pre-merge = main checkout HEAD 42b6552da5. Diff status: `git diff --name-status 42b6552da5 ffdf1d59b -- conf`.
Search: `git grep` over all *.go for conf/, service_conf, the file names, ConfDir, FindConfFileInProject, embed, ReadFile/Open; then call paths traced by reading the functions. Config keys read from the lab file by key name only (no values printed).
Not verified: lab DB version state (no DB probe allowed), validity of merged JSON files (no JSON parser run), docker compose mounts beyond the -f lines.

## Table

| file under conf/ | reader (merged tree) | modes that reach it | missing / pre-merge version | differs pre vs merged |
|---|---|---|---|---|
| service_conf.yaml | internal/server/config.go Init (called from cmd/ragflow_server.go:463-469) | every mode, including --migrate (Init runs before the migrate return) | with -f: only that file is read, no conf/ fallback. Without -f: searches ./conf, ., /etc/ragflow; not found = env-only, logged, not fatal | yes (+24/-8). Lab runs with -f, so the template is not read there |
| system_settings.json | internal/dao/system_settings_seed.go:51-66 via utility.ConfDir; called from internal/dao/database.go:827 inside MigrateLegacy (database.go:719) | --migrate only, and only as the baseline (see Q1) | missing = Warn "skipping" and continue; parse error = Warn and continue (no seed, no failure). Pre-merge file: the 12 added settings are not seeded (silently fewer rows, fresh DB only) | yes (+12) |
| llm_factories.json | internal/dao/model_migration.go:646 loadFactoryLLMInfos, :669 locateLLMFactoriesFile; callers migrateTenantModels (:487, emptyLLMFactories :604), seedTenantModels (:691, :699), tenant_model_max_tokens_migration.go:138. Reached from dao/migration.go:110 in RunMigrations (dao/migration.go:41), called from database.go:749 in MigrateLegacy | --migrate, baseline only (uninitialized DB) | missing/unreadable/parse error = Warn, returns nil; empty factory list means no tenant_model seeding, no failure (silently fewer rows). Pre-merge: 103 fewer lines = fewer declared model types seeded | yes (+103) |
| models/*.json (24 files: 9 modified, 15 added) | internal/entity/models/model.go:262-300 InitProviderManager; called from cmd/ragflow_server.go:576 (after the migrate return at ~:558-560), and lazily from internal/dao/model_provider.go:37-60 | api, ingestor, admin, syncer, chatter (not --migrate) | dir missing, no .json, or any file fails to parse = error returned at cmd/ragflow_server.go:576-578 ("load model providers"), i.e. fatal startup. Pre-merge: the 15 new providers simply absent, no failure. Merged-file JSON validity UNVERIFIED | yes |
| all_models.json | internal/entity/models/model.go:337-348, inside InitProviderManager (same call as above) | same as models/ | missing or unparseable = error from InitProviderManager = fatal startup | no |
| os_mapping.json | internal/engine/opensearch/chunk.go:2507-2530 loadOSMapping (cwd-relative paths conf/, ../conf/, /app/conf/); internal/engine/opensearch/client.go:131, 253-280 CreateIndexTemplate via utility.FindConfFileInProject (internal/utility/path.go:136-184) | only when doc_engine = opensearch (engine/global.go InitDocEngine builds only the selected engine; INFERRED from its selection logic). Lab doc_engine = qdrant (lab config, key value read) so NOT reached | loadOSMapping: missing = silent inline minimal mapping. CreateIndexTemplate: missing = error | yes (+119/-) |
| skill_os_mapping.json | internal/engine/internal/esoscommon/chunkfuncs.go:487-520 LoadSkillMapping; callers internal/engine/opensearch/chunk.go:88 and :2672 (ensureSkillVectorMappings) | only opensearch (same reason as above) | missing = NOT fatal: silent fallback to GetDefaultSkillMapping(vf) (chunkfuncs.go:~512). Parse error = returned error (fatal on the skill index path, chunk.go:2673-2675). Pre-merge: file absent, so the default is used | yes (new file, 161 lines) |
| doc_meta_es_mapping.json | internal/engine/elasticsearch/client.go:89, 129-156 CreateIndexTemplate; internal/engine/opensearch/client.go:135; internal/engine/elasticsearch/metadata.go:54-58; internal/engine/opensearch/metadata.go:54-58 (all via FindConfFileInProject) | only elasticsearch or opensearch | missing = error returned from FindConfFileInProject (utility/path.go:170, 180) | yes (+10/-) |
| mapping.json | internal/engine/elasticsearch/client.go:85, 140 | only elasticsearch | error on missing | no |
| skill_es_mapping.json | internal/engine/elasticsearch/chunk.go:75 via LoadSkillMapping | only elasticsearch | silent default, as for skill_os | no |
| infinity_mapping.json, skill_infinity_mapping.json, message_infinity_mapping.json, doc_meta_infinity_mapping.json | internal/engine/infinity/chunk.go:58-59, 114, 572; infinity/metadata.go:67; infinity/sql.go:114 (first pass only, not fully traced) | only infinity | UNVERIFIED in full | no |
| agentic_rag.yaml | internal/agentic_rag/config.go:108-150 (defaultConfigPath, loader); used per request at internal/agentic_rag/agent.go:732 | not at startup (runtime, on agentic template resolve) | missing = error when a template is resolved (config.go:196, 206). Not fatal at start | no |
| canvas_templates/ (dir, not present in conf/) | internal/dao/canvas_template_seed.go:191-205 findAgentTemplatesDir; falls back to internal/agent/templates | --migrate baseline only (database.go:846 inside MigrateLegacy) | falls back to the in-repo templates dir (cwd-relative candidates) | no conf file change |
| model.md | no Go reader found (git grep 'model.md' over *.go: none) | none | n/a | yes (+12), docs only |
| private.pem, public.pem | internal/common/password.go:199 LoadPrivateKey (conf/private.pem); not in diff. Callers not traced | UNVERIFIED | UNVERIFIED | no |
| infinity/ES mapping files not listed above | none found | | | |

Also: internal/ingestion/forkrun/factorycatalog.go:18-53 reads <sidecar>/vendor/conf/llm_factories.json (vision sidecar tree, not the repo conf/). Not part of this table.

## Specific answers

1. --migrate and conf/ reads. Yes, but only on the baseline path.
   - cmd/ragflow_server.go: server.Init (config file) at :463-469, then dao.InitDB at ~:548, then migration.Migrate at ~:563, then `if serverType == migrate { return nil }` at ~:558-560 is placed before checkForkMode and models.InitProviderManager (:576). So --migrate never loads conf/models or all_models.json.
   - internal/migration/runner.go:78-90 Migrate: withMigrationLock -> migrate(ctx, locked, migrateLegacy, ordered), then migrateForkSteps.
   - runner.go migrate(): the baseline (migrateLegacy) runs only if `!initialized`, where initialized means a DatabaseVersion row exists (readVersion, runner.go:136-145). Numbered steps (only v000001_remove_legacy_database_version.go, no conf read) run for id > latest.
   - internal/migration/legacy.go:12 -> dao.MigrateLegacy (internal/dao/database.go:719). Non-sqlite branch calls RunMigrations (database.go:749) -> migrateModelData (dao/migration.go:110) -> llm_factories.json reads (model_migration.go:646-700). MigrateLegacy also calls migrateTenantModelMaxTokens (database.go:782, llm_factories via tenant_model_max_tokens_migration.go:138), SeedSystemSettings (database.go:827, system_settings.json), SeedCanvasTemplates (database.go:846, canvas_templates or internal/agent/templates).
   - migrateForkSteps (internal/migration/fork_steps.go:17-30) -> dao.MigrateForkSteps (internal/dao/fork_steps.go:19-30) -> forkrun.MigrateLegacyEnrichmentVerdicts: no conf/ read found (grep).
   - So on an already-versioned DB, --migrate reads no conf/ file except service_conf via Init. The lab DB version state is UNVERIFIED (no DB probe), so whether the baseline runs in the lab is UNVERIFIED.
   - Consequence: a fresh or unversioned DB seeds from the MERGED llm_factories.json and system_settings.json. A pre-merge file would silently seed fewer rows, and a missing file is only a Warn.

2. Is conf/service_conf.yaml read when -f is given? No.
   - internal/server/config.go Init: `if configPath != ""` takes v.SetConfigFile(configPath) and skips the AddConfigPath("./conf"), ".", "/etc/ragflow/" search (config.go:~47-56; the SetConfigName/AddConfigPath branch is the else).
   - The lab compose passes `-f /ragflow-go/lab-conf/service_conf.yaml` (docker/compose.go-app.yml:82, 150, 182). The file's bind source is /home/jo/rf/config_go/service_conf.go-lab.yaml (compose.go-app.yml:32, 112, 156).
   - Other literal references to service_conf.yaml in Go are comments only (internal/admin/service.go:711, internal/common/smtp_config.go:19, cmd/fork_mode.go:14). No os.ReadFile of conf/service_conf.yaml found.
   - Env vars (RAGFLOW_* via AutomaticEnv, config.go:58-61) still override keys in the -f file.

3. skill_os_mapping.json. Read only by the OpenSearch engine (chunk.go:88, :2672). Missing is NOT fatal: LoadSkillMapping falls back to GetDefaultSkillMapping (chunkfuncs.go:~505-512). A parse error is fatal on the skill-index path. Not reached in the lab (doc_engine = qdrant), INFERRED from engine selection.

4. Lab service conf keys and loader behaviour.
   Keys the merged template adds (conf/service_conf.yaml, merged):
   - ingestor.host 0.0.0.0 and ingestor.port 9383 (template :114-115)
   - file_syncer.host 0.0.0.0 and file_syncer.port 9384 (template :150-151). The brief said 9384 is under ingestor; the template has it under file_syncer.
   - deepdoc: name, host, port 9388 (template :153-156)
   - opengauss: host, port, database, user, password, schema, ssl_mode (template :70-77)
   - mysql.tls and mysql.tls_ca_file (template :42-43)
   Loader behaviour when absent (none of these is an error):
   - ingestor: defaults Host "0.0.0.0", Port 9383 set in code (internal/server/config/ingestor_config.go:118-119). Env RAGFLOW_INGESTOR_HOST/PORT override (GetIngestorHostConfig :362-385). Port 0 disables the endpoint.
   - deepdoc: ParseDeepDocConfig defaults name "deepdoc", host "localhost", port 9388 (internal/server/config/deepdoc_config.go:27-41), IsSet guards.
   - opengauss: parseOpenGaussConfig is called unconditionally (doc_engine_config.go:193) and sets SetDefault host localhost, port 5432, user ragflow, database postgres, schema public (opengauss.go:38-52). ssl_mode and password empty. No error.
   - mysql tls: `if sub.IsSet("tls")` (database_config.go:267-268), absent = field stays empty = no TLS (comment database_config.go:50-53). tls_ca_file: same (:271-272). No error.
   - file_syncer: ParseSyncerConfig returns early when absent (syncer_config.go:40-42). The file_syncer section is in the lab file (see below), so it is parsed. Host/port have no code default (syncer_config.go:36-65). Only the syncer mode uses them; not in the lab api/ingestor/admin.
   Pre-merge loader: no ingestor host/port, deepdoc, opengauss or mysql tls parsing exists in 42b6552da5 internal/server/config (git grep found none). So a pre-merge binary ignores these keys silently.

   Lab file (/home/jo/rf/config_go/service_conf.go-lab.yaml) top-level sections and keys present (key names only): general (mode, database, doc_engine, storage_engine, cache_engine, queue_engine, analytic_engine, language); api (host, http_port, trusted_proxies); admin (host, http_port); mysql (host, port, name, user, password, max_connections, stale_timeout, max_allowed_packet, charset); minio; kvrocks; nats; clickhouse; otel; ingestor (mq_type, concurrent_workers, compiler_pool_size); qdrant; fork_sidecar; log (level).
   Keys from the merged template that the lab file LACKS:
   - ingestor.host, ingestor.port (default 0.0.0.0:9383 applies, same value as the template)
   - deepdoc section (name, host, port) (default localhost:9388)
   - opengauss section (all keys) (defaults above)
   - mysql.tls, mysql.tls_ca_file (default: no TLS)
   Keys the lab file HAS that the template has: file_syncer host/port are not in the lab file's key list (awk output lines 149-152 show file_syncer, host, port, max_concurrent_syncs? Check: the lab key list printed 'fork_sidecar', 'log' sections, and no 'file_syncer'). CORRECTION: the lab file has no file_syncer section. Its key list has no file_syncer entry, so file_syncer.host/port are also lacking (defaults none, syncer mode only).
   Also lacking from the template: general.heartbeat_interval (default not checked; general_config.go:59 IsSet guard).

## Pre vs merged, by file (git diff --name-status 42b6552da5 ffdf1d59b -- conf)
- Added (A): skill_os_mapping.json; models/aimlapi, crusoe, greennode, hopbase, morse, nace, onomeo, sarvam, scaleway, shengsuanyun, straitly, teamorouter, uncensoredlabs, unlimited_ocr, wiro.
- Modified (M): doc_meta_es_mapping, llm_factories, model.md, os_mapping, service_conf.yaml, system_settings.json; models/anthropic, google, minimax, ollama, openai, openrouter, paddleocr, siliconflow, systemone.
- Unchanged: agentic_rag.yaml, all_models.json, infinity_mapping.json, mapping.json, message_infinity_mapping.json, doc_meta_infinity_mapping.json, skill_es_mapping.json, skill_infinity_mapping.json, private.pem, public.pem, canvas_templates (absent), models/* not listed above.

## Risk notes for the merge
- A missing or unparseable file in conf/models/ or all_models.json stops api, ingestor and admin at start (cmd/ragflow_server.go:576-578). Merged JSON validity: UNVERIFIED.
- llm_factories/system_settings are baseline-only (fresh or unversioned DB): the merged content matters only for a bootstrap, and a bad file degrades silently (Warn).
- skill_os_mapping.json and os_mapping.json matter only if doc_engine = opensearch.
