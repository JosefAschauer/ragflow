# rc3 migration facts (read-only; worktree /home/jo/rf/ragflow_go-rc3; rc2=ac29b4b29, rc3=v1.0.0-rc3, tip=7030143dd)

## Q1 migrate steps (rc3 internal/dao/database.go migrateSchema path)
- Lock: withMigrateLock wraps migrateSchema at tip 7030143dd database.go:159-162 (fork-only; absent from rc3 tree and from rc2). Not in v1.0.0-rc3 files. All steps below run inside it if the merge keeps that wrapper.
- migrateUserTenantDuplicates (permission_migration.go:84): DELETE user_tenant rows; also UPDATE group_info.owner_id, group_member.member_id, department_member.member_id, permission.member_id (remapUserTenantReferences). Runs before AutoMigrate. Uses scoped.Transaction. CE: not EE-gated.
- migrateBillingSchemaEE: stub no-op in CE (stub.go:40).
- migratePermissions (permission_migration.go:32, target v1.0.0-rc3.dev4): calls migratePermissionDataEE (stub no-op CE). Then, if version marker lower: UPDATE user_tenant role/status for legacy 'invite' rows; AlterColumn user_tenant.invited_by to nullable; UPDATE tenant_model_provider.user_id=tenant_id where empty; UPDATE api_token.user_id=tenant_id where empty; UPDATE user_canvas.tenant_id=user_id where empty. Writes rows; no DDL except AlterColumn invited_by.
- migrateTenantDefaultModels (tenant_default_models_migration.go:81, target dev5): UPDATE user_tenant.<16 *_id cols> from tenant row (owner rows); then DROP COLUMN on tenant for llm_id, tenant_llm_id, embd_id, tenant_embd_id, asr_id, tenant_asr_id, img2txt_id, tenant_img2txt_id, rerank_id, tenant_rerank_id, tts_id, tenant_tts_id, ocr_id, tenant_ocr_id, decision_id, tenant_decision_id. Uses GORM Migrator().DropColumn on the migrator (non-tx) plus raw ALTER fallback. Destructive (drops 16 columns from tenant).
- migrateTenantModelProviderUserUniqueIndex (tenant_model_provider_migration.go:34): creates index idx_tenant_provider_user_unique on (provider_name, tenant_id, user_id) unique if absent; DROPS any unique index on exactly (provider_name, tenant_id) (the legacy one); drops malformed idx_tenant_provider_user_unique. DDL via Migrator (CreateIndex/DropIndex), no separate connection.
- migrateKnowledgeCompileQueues (knowledge_compile_queue_migration.go:25, dev5): for knowledge_compile_docs.backlog_doc_ids / inflight_doc_ids: DELETE+INSERT rows into knowledge_compile backlog/inflight tables per dataset (batched via db.Migrator and tx), then DropColumn on knowledge_compile_docs. Uses db.WithContext, tx.Transaction.
- migrateConversationReferences (conversation_reference_migration.go:19): UPDATE conversation_message / api_4_conversation_message reference & metadata columns; then DROP TABLE conversation_reference and api_4_conversation_reference (DropTable). Note rc3 dataModels no longer includes ConversationReference / API4ConversationReference (rc2 did). Writes rows.
- MigrateDSLVersionColumns (dsl_version_migration.go:23, dev6): ALTER TABLE knowledgebase ADD COLUMN pipeline_version_id varchar(32) NULL; ALTER TABLE document ADD COLUMN pipeline_version_id varchar(32) NULL; ALTER TABLE user_canvas_version ADD COLUMN alias varchar(255) NULL. Raw Exec (db.WithContext), duplicate-column tolerated.
- BackfillDSLVersionBindings (dsl_version_migration.go:75): UPDATE knowledgebase/document SET pipeline_version_id for rows with pipeline_id set (rows written).
- Connection use: all steps use the shared gorm DB passed in (withMigrateLock hands conn to migrateSchema; migrateSchema is passed ctx and conn). None opens a new connection by itself (INFERRED from reading; no sql.Open in these files — not exhaustively grepped).
- Not wrapped in withMigrateLock if the non-migrate path: server mode only runs autoMigrateRuntimeModels plus migrateIngestionLogRunIdentity and the knowledge-compile column check (rc3 database.go else-branch).

## Q2 AutoMigrate: new tables and new columns on existing shared tables (rc2 -> rc3)
- New dataModels entries: entity.AgentWebhookCredential (new file internal/entity/agent_webhook_credential.go, status A). entity.KnowledgeCompileBacklog and entity.KnowledgeCompileInflight are new to the dataModels list (rc2 had them only via runtime path or not at all — rc2 list check: not present in rc2 dataModels per comm output).
- Removed from dataModels: entity.ConversationReference, entity.API4ConversationReference (table dropped by migrateConversationReferences).
- New columns (entity diffs, verified struct lines):
  - document.pipeline_version_id (document.go:28 & 59 in rc3; migration also ADDs it).
  - knowledgebase.pipeline_version_id (dataset.go:120; present in rc3, not in rc2 entity per grep). INFERRED: rc2 dataset.go had no pipeline_version_id (grep returned no match at rc2).
  - user_canvas_version.alias (added by MigrateDSLVersionColumns; entity-side not verified).
  - tenant_model_provider.user_id (tenant_model.go / tenant_model_provider.go: new UserID with unique index idx_tenant_provider_user_unique on provider_name,tenant_id,user_id; rc2 had unique (provider_name, tenant_id)).
  - user_tenant: unique index idx_user_tenant_user_tenant on (user_id, tenant_id) (user_tenant.go:31-32 in rc3); rc2 user_tenant.go has no unique tag (grep empty). Columns: rc3 struct field list shown includes decision_id/tenant_decision_id (user_tenant.go:50-51); rc2 entity list of decision_id NOT verified (diff output partial).
  - tenant: new invite_enabled (bool, not null, default false) and role_id (int32) columns (tenant.go diff); removal of tenant.llm_id/embd_id/... struct fields (columns dropped by migrateTenantDefaultModels, not by AutoMigrate).
  - user: diff +1 line (user.go); exact field NOT verified.
  - search (search.go): struct changes, exact column changes NOT verified.
  - table.go changes are in JSON tags only (not DB).
  - ingestion_task / canvas / chat / conversation_history / memory / api_token / api_for_conversation / base.go changed (exact column deltas NOT fully verified).
- Other shared tables listed by the brief (file, dialog, conversation, task, api_token, user): only api_token/ingestion_task/conversation_history struct changes were in the changed-file list; exact column deltas NOT verified.
- EE permissionDataModelsEE / billingDataModelsEE return nil in CE (stub.go:34,37); migratePermissionDataEE, initializeSystemSettingsEE no-op (stub.go:43,46).

## Q3 canonical_answer.py schema comparison
- canonical_answer.py:253: masked = narrow_models(fork_models(db_models), lab_schema(db, database["name"])). lab_schema reads information_schema.columns (SCHEMA_SQL line 46) into table->set(columns) (canonical_answer.py:158-163). No index or unique-constraint introspection in this module (grep for unique/index in canonical_answer.py: none in the schema path).
- narrow_models (canonical_answer.py:128-155):
  (a) DB column the Peewee model lacks: not inspected (loop iterates model fields only; extra DB columns ignored). Tolerated.
  (b) DB table no model declares: not inspected (loop iterates by_table = models only). Tolerated.
  (c) Model table missing in DB: raises BoundaryError("schema_unclassified") (line 141-142: `if any(table not in lab_columns and table not in DROPPED_TABLES ...)`). DROPPED_TABLES tables are exempt from this check but must still exist as models (line 139-140: raises if a DROPPED table has no model).
  (d) Model column missing in DB: masked (line 147-152, hidden = model columns - present -> MaskedColumn), tolerated, reported in masked dict. Not a raise.
  (e) RELOCATED_COLUMNS (knowledgebase.parser_config, document.parser_config) must exist as fields (line 135-137) else raise.
- Unique indexes (d): NOT checked by canonical_answer.py at all. Peewee declares tenant_model_provider unique (tenant_id, provider_name) (db_models.py:1876-1877); user_tenant declares no unique (db_models.py:1183-1186, only plain indexes); tenant_llm declares unique (tenant_id, llm_factory, llm_name, model_type) (db_models.py:1249).
- Sidecar Peewee ensure_model_indexes (db_models.py:2077-2118) is the only index reconciler; it creates missing indexes and logs errors on failure, never raises (except-branches at 2100-2101 and 2117-2118). It is called at db_models.py:2735 inside a Python migration routine (caller of that routine NOT verified as on the lab start path).
- Consequence (INFERRED from the code, not run): after rc3 drops the (provider_name, tenant_id) unique index, ensure_model_indexes would recreate unique (tenant_id, provider_name) if it runs; if the table holds rows duplicated on that pair (legitimate under rc3's per-user scope), the add fails and is only logged. Not verified at runtime.
- DROPPED_TABLES = tenant_model_group, tenant_model_group_mapping (canonical_answer.py:43): the rc2 drop referenced in the brief; rc3 does not add them. Nothing in rc3 dataModels re-adds them (verified by list diff).
- conversation_reference / api_4_conversation_reference: no Peewee model in db_models.py (grep empty). So rc3's DROP TABLE of them does not hit a model-missing-table raise in narrow_models (INFERRED: fork_models only covers Peewee classes).

## Q4 migrateUserTenantDuplicates
- Runs only if no unique index with exactly columns {user_id, tenant_id} exists on user_tenant (permission_migration.go:86-93, hasUserTenantUniqueIndex at 132-150). If the index exists: returns, no change.
- Otherwise: finds (user_id, tenant_id) groups with COUNT(*)>1 (permission_migration.go:~100-105).
- Keeps the first row by ordering: status '1' first, then role owner>admin>normal>invite>other, update_time DESC, create_time ASC, id ASC (lines ~112-118).
- For each duplicate: remapUserTenantReferences moves references from the duplicate id to keeper in group_info.owner_id, group_member.member_id, department_member.member_id, permission.member_id (only if table/column exists), then DELETE the duplicate user_tenant row (by id).
- Runs in a Transaction on scoped DB. Runs before AutoMigrate (database.go, rc3 migrate branch). Note: it deletes rows only in the migrate branch, not server mode.
- Caveat: this function's remap uses hasUserTenantUniqueIndex which returns false on a DB without the unique index, so a fresh DB (no table) returns early; a DB with the table but no unique index runs the dedupe.

## Not verified
- Exact per-table column deltas for user, search, ingestion_task, conversation_history, api_token, chat, canvas, memory (only diffs of struct lines were read).
- Whether any step's DDL runs on a separate connection; checked by reading, not exhaustively grepped for sql.Open.
- The merged worktree database.go (conflicted) was not used as truth; rc3 and tip used instead.
- Runtime behavior of canonical_answer.py and ensure_model_indexes was not executed.
