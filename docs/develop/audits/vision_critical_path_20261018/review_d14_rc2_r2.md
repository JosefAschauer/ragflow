# D14 rc2 review r2 (scratch, incremental)
Codex gpt-6-astra running (default profile), output codex_r2.out.

## Own verification so far
- withMigrateLock (migration.go:1148-1190): only caller database.go:161 (migrateSchema). migrateSchema session state: SET @ragflow_tenant_llm_row (migration.go:185) runs on tx inside Transaction (migration.go:154) -> same session, OK on pool. dropModelGroupTables (migration.go:114) called with db (not tx) from RunMigrations:95. FindInBatches/conversation split load batches fully before tx -> max 2 conns (lock + 1). No goroutines. Pool check Stats().MaxOpenConnections ==1 correct (0 unlimited; SetMaxOpenConns(<=0)->0).
- UploadEmptyDocument (document_upload.go:122): sole caller handler/document.go:1124. Fork document_api.py:718-719 message "Duplicated document name in the same dataset." code DATA_ERROR; Go returns "duplicated document name in the same dataset" (lowercase, no period) -> Low message-text drift. Lab forksettings/document.go:103 uses the fork text.
- Template api: rename: loader reads api.* (api_server_config.go:74-83). Live rendered /home/jo/rf/config_go/service_conf.go-lab.yaml still has `ragflow:`; golabinfra refuses regeneration (main_test.go:143) -> live lab keeps loopback-default trusted proxies until hand-edited. Host unused (server.go:399 binds ":port"), port default 9380 same. Low.
- Deleted files: no code references remain; docs references are historical log entries.

## Codex result (gpt-6-astra, default profile, exit 0, tree clean)
- High (Codex) migration.go:1174 lock-session loss mid-migrate releases GET_LOCK while fn continues on pool. Verified in code; regression from ae169a4b8; exposure needs KILL/wait_timeout(default 8h)/network drop on the idle lock conn during a seconds-long migrate -> downgraded to Medium.
- Low: go_lab_rebase_prompt.md:2188-2190 says the sync lock helper file "stays unused" — file deleted in 73473a870.
## Final: SHIP WITH FIXES
