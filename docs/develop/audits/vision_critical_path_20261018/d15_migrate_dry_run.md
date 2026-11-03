# D15 §8.6 migrate dry run and §8.7 answer worker on the migrated copy (2026-11-03)

Branch `lab/d15-rc3` at `972dab205` (binary `build-rc3/bin/ragflow_server`, built from `b592289f3`; the commits
after it change tests only). Evidence: `d15_migrate_dry_run/`.

## Setup

- Copy: `mysqldump --single-transaction` of the lab `ragflow_go` (93 MB, 56 tables, marker `v1.0.0-rc2`), loaded into
  a throwaway MySQL at the lab image digest (`mysql@sha256:2764fe57…`) on an internal network (`--internal`, no
  ports). The lab database itself was only read.
- Migrate: `ragflow_server --migrate` in the lab app image with the rc3 binary, the worktree `conf/` and a config copy
  pointing at the throwaway server (`migrate_run1.txt`; the configuration dump lines are removed).
- Snapshots (`snap.sh.txt`): exact row counts, `SHOW CREATE TABLE` per table, ordered dumps of the fork tables,
  `tenant_model*`, `user_tenant`, `tenant`, `knowledgebase`, `document`, `ingestion_task`, `system_settings`.

## §8.6 pre-checks

- Every tenant (3) has a status-`1` owner `user_tenant` row (role `owner`, `user_id = tenant_id`). No tenant reads
  NULL defaults because an owner row is missing.
- Old default columns: two tenants have `llm_id = lab-chat-stub@chat-stub@OpenAI-API-Compatible`; every other default
  column is empty or NULL in all three. No `decision_id` columns exist on the lab tenant table.
- Duplicate `(user_id, tenant_id)` rows: 0. Duplicate `ingestion_task` rows: 0 (as R57 found).

## §8.6 result

- Exit 0 in about 2 s (wall time from the log: 17:20:45.48 to 17:20:47.20). Marker `v1.0.0-rc2` -> `v1.0.0-rc3.dev7`
  (`marker_diff.txt`).
- Per tenant, the owner row after the migrate holds exactly the old tenant values (llm_id for two tenants, empty
  elsewhere). That is what `dao.TenantDefaultModels` reads (status `1`, role `owner`).
- Unchanged, byte for byte: `fork_dataset_profile`, `fork_document_config`, `fork_object_inventory`,
  `fork_enrichment_decision`, `tenant_model`, `tenant_model_instance`, `ingestion_task`.
- Changed as each step intends: `document` and `knowledgebase` have every old column equal plus
  `pipeline_version_id` NULL; `tenant_model_provider` has `user_id` = tenant id on all 5 rows, and the unique index
  `(provider_name, tenant_id)` became `idx_tenant_provider_user_unique (provider_name, tenant_id, user_id)`;
  `user_tenant` gained the 16 default columns and `idx_user_tenant_user_tenant`; `tenant` lost its 14 default columns.
- References: the 4 `conversation_reference` rows moved into the assistant message rows (same conversation, position
  3, same md5 of the reference text); both reference tables were dropped. `api_4_conversation_reference` was empty.
- Schema delta otherwise as plan §5a-2 lists (`schema_diff.txt`): new `agent_webhook_credential`,
  `knowledge_compile_docs_{backlog,inflight}`; `dialog.decision_id`/`tenant_decision_id`, `user.role_id`,
  `tenant.invite_enabled`/`role_id`, `api_token.user_id`, `user_canvas.tenant_id`, `user_canvas_version.alias`,
  message columns `elapsed_ms`/`prompt`/`reference`/`usage`, `ingestion_task` status/user_id indexes,
  `knowledge_compile_docs` lost `backlog_doc_ids`/`inflight_doc_ids` (0 datasets to copy).
- Idempotent: a second `--migrate` (`migrate_run2.txt`) left schema, counts and every dumped table identical.
- One warning on both runs: `No template directories found, skipping canvas template seeding`. The live rc2 api logs
  the same line, so it predates rc3.

## Integration pins on the same server (`integration_results.txt`)

- `TestConcurrentMigratesRunOneAfterTheOtherOnMySQL` (runs rc3's full `migrateSchema` under the lock on a
  two-connection pool, so the D14 lock-on-pool fix is re-checked against every new rc3 step),
  `TestMigrateStopsWhenItsLockSessionDies` and `TestAddColumnAcceptsAColumnAddedAfterItsCheckOnMySQL`: PASS after a
  fixture fix (`972dab205`). The integration-tagged file did not compile: it still set `Tenant.LLMID/EmbdID/ASRID`,
  which rc3 removed. This is the stale-fixture class R57 predicted; the unit tier never builds that file.
- `internal/forkquery/route` (store MySQL tests) ok; `internal/service/document` (fork apply race, lock order) ok.
- Every integration-tagged package compiles (`-run '^$' ./...`). `test/api` fails only because it needs a live API on
  :9380 (environment).
- The e2e tier does not compile: `internal/ingestion/task/pipeline_e2e_test.go:75,99` call
  `elasticsearch.NewEngine(cfg)`/`infinity.NewEngine(cfg)` without the `ctx` argument. The file is identical at rc3
  `03c124615`, so this is an upstream defect in a tier the lab never runs (ES/Infinity). Not fixed here.

## §5a-2 open items, settled

- No Peewee model exists for `conversation_reference`, `api_4_conversation_reference` or the
  `knowledge_compile_docs` queue columns, so `DROPPED_TABLES` stays unchanged.
- No lab Python mode writes `user_tenant`. The new `(user_id, tenant_id)` unique index cannot refuse a sidecar insert.
- `ensure_model_indexes` / `init_database_tables` are reached only by `vendor/api/ragflow_server.py`,
  `vendor/api/db/init_data.py` and `harness/oracle_run.py`. No lab worker mode reaches them, and the answer user is
  SELECT-only (second guard). The schema snapshot after the answer worker runs equals the one before (`post3` = `post4`),
  `tenant_model_provider` indexes included. The oracle harness is the one caller that would re-create the old pair
  index if it were ever pointed at a migrated lab database.

## §8.7 answer worker on the migrated copy (lab image, worktree sidecar, SELECT-only `golab_answer`)

- `LabDatabaseTests` (A12a conversation query on the narrowed ORM, A20 real `main()` to ready): PASS. This is the first
  run of A20 against a real database since D15. It found a stale `LAB_GAPS` entry that predates rc3:
  `document.artifact_enrichment_version` is a lab column since Go's `entity.Document` gained it (2026-10-31, S1), so
  it is no longer masked. Fixed in the test expectation.
- New `LabTenantDefaultsTests` (the §8.7 scripted reads; until now only `TenantDefaultsTests` with a fake row and
  `NarrowingTests` on the model class covered the adapter). It builds `tenant_defaults` from the owner row with Go's
  rule, then calls the real functions. Observed inside the turn: `TenantService.get_by_id(t).llm_id` = the owner value;
  `get_tenant_default_model_by_type(CHAT)` -> `lab-chat-stub`; `_resolve_dialog_chat_model_types` (empty dialog
  `llm_id`, tenant fallback) -> `["chat"]` = `resolve_model_type` of the owner value; IMAGE2TEXT default ->
  the fork's own `No default image2text model is set.`, so `_resolve_grounder_model` and `expand_vision_hits` return
  None (the lab has no IMAGE2TEXT default; the non-empty grounder branch is covered only by the host adapter tests).
  Another tenant -> `schema_divergent:tenant.tenant_llm_id`; `vision_retrieval_id` (unrelated masked column) ->
  `schema_divergent:tenant.vision_retrieval_id`; after the turn every one of the six reads raises `schema_divergent`
  (the callers' `except Exception` does not catch it). Mutants: adapter returns NULL -> FAIL; other-tenant check
  dropped -> ERROR (the other tenant resolves a config).
- Full `test_canonical_answer` in the lab image, run twice because the two mount sets exclude each other. Without the
  answer secret (the README recipe's mounts): 109 tests OK, 3 skipped (the two DB classes). With the secret: the 3 DB
  tests pass, and only `IsolationTests.test_answer_mode_with{,out}_the_maps` fail; they assert the secret is absent
  (`admitted_missing`). Every test passes in one of the two runs.
- Host: `python3 -B -m unittest test_canonical_answer` 109 tests OK (61 skipped, lab-runtime cells);
  `vendor_tool.py verify` verified true; pyright (`pyrightconfig.lab.json`) on the test file: 0 errors.

## For the §8.9 review and the deploy

- Deploy window: the migrate itself takes seconds on this data. The window is dominated by stopping and starting the
  services (§9).
- The post-migrate expectations in `LAB_GAPS` (tenant columns) and the new `LabTenantDefaultsTests` hold only on a
  migrated database. Against the live rc2 database they fail by design until the deploy migrates it.
