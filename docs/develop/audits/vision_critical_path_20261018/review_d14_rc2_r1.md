# D14 rc2 merge review r1 (in progress)

Codex gpt-6-astra running -> /tmp/claude-1000/-home-jo-rf-ragflow-go/508e61fe-c46f-4398-a164-1b4b667cdb8e/scratchpad/codex_review_r1.out

## Own checks
- CANDIDATE (own): document_upload.go:122-129 UploadEmptyDocument now auto-renames a duplicate name (upstream UniqueFileName); fork _upload_empty_document (ragflow_p1 api/apps/restful_apis/document_api.py:718) refuses "Duplicated document name in the same dataset." Silent upstream blend, not in merge log.
- Clean (own): api/server.go fork start/stop order (defers run after shutdownHTTPServer); admin Bootstrap after SetLogger; syncer L32 note; chat_pipeline fork guard before agentic branch.
- Clean (own): rename on qdrant: checkRename refuses indexed docs, so tokenizer.New(kb.Language) never reaches qdrant chunks.
- Codex r1 finished: SHIP, no findings (output codex_review_r1.out). Codex's Serena MCP created untracked .serena/ in the worktree at 08:54:28; tracked tree clean.
- CANDIDATE (own, Low): ingestion_task_service.go:303-304 PrepareValidatedRun doc comment (upstream af753b4e4 blend) says counts survive redelivery; L16 zeroes them. Same in redelivery_counter_test.go:126.
- CANDIDATE (own, Low): sync_document_lock.go acquireSyncDocumentLock now uncalled (dead after 080249e96).
- CANDIDATE (own, Low): docker/config_go/service_conf.go-lab.yaml.tmpl:12 still `ragflow:`; rc2 reads api.* only -> fresh golabinfra render loses trusted_proxies: [] (defaults to loopback).
- Test weakenings 080249e96: chat channel + dataset update pins loosened from exact code to any non-success (still catch invited access).
- Deploy risk: rc2 migrateIngestionParserConfigs errors (fail-closed) on unknown layout_recognize etc. in imported docs' document.parser_config (labdata mapDocument copies production flat config) -> dry-run on backup.
- ContextLength check: resolveConfig has no ResolveModelContentLength override; embedding ContextLength = extra.max_tokens > catalog context_length > catalog max_tokens. jina embeddings have no context_length -> equal to pre-merge MaxTokens. Only catalog divergence: nvidia/embed-qa-4 (context_length 131072, no max_tokens; old 0).
- GetByNameAndKBID uses `name = ?` (collation decides case), matching fork query(name=).
- FINAL VERDICT: SHIP WITH FIXES (finding 1 Medium; rest Low).
