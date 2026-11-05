# Review r1 — vg_followup_design.md (HEAD cfe7a0ef0), TIER complex
Reviewer: codex gpt-6-astra (profile: default) + main-reviewer verification and additions
Codex raw: /tmp/claude-1000/-home-jo-rf-ragflow-go/5425d45e-6d2e-44de-9f12-9d61aefd5aad/scratchpad/codex_vg_design_r1_4086912.out (report at line 7299)

F1 High  V5/V6 concurrent detach lost update (document_service.py:989-1004 RMW; per-doc leases purge.go:282-296). VERIFIED static. pre-existing fork.
F2 High  V2(a) error -> markFailed, not redelivery (ingestion_service.go:930,959-964; caller only fork_document.go/ingestion_service.go:1282). VERIFIED.
F3 High  V9 delete shape: fork deletes by point-id batches (qdrant_conn.py:1873-1893); gateway checkDelete only ids it wrote (gateway.go:1037-1056). VERIFIED.
F4 High  V9 E1 allow-list misses writer fields (title_tks etc, visual_graph.py:1399-1405; payload=deepcopy(row) qdrant_conn.py:939). VERIFIED.
F5 Med   V9 refuses insert-path schema ensures (qdrant_conn.py:1684-1688). VERIFIED.
M1 High  V4 lock wait inside a gateway request vs sidecar QdrantClient timeout 60s (canonical_index.py:595-598), gateway ReadTimeout 2m (sidecar.go:216), contention up to IndexBudget 3h (sidecar.go:43, fork_document.go:98-101). VERIFIED.
M2 High  token bump position vs input deletes in PurgeDocument (purge.go:107-116); build starting during a document delete (no ingestion_task) snapshots new token and reads A's still-present text/vision rows; doc row still exists (crud.go:503-578 order). VERIFIED (doc-delete API order SUSPECTED).
M3 High  V2(b) conditional on VG-enabled; toggle-off mid build + purge before sweep -> unfenced publication; sweep deleting marker mid build makes Go wipe the graph (state missing). VERIFIED by design text.
M4 Med   dataset delete removes vg1 only via per-doc detach; deleteDatasetEngineData is doc_id-only (crud.go:905), skipped when 0 docs (crud.go:543); P4 has no mechanism. VERIFIED.
M5 Med   V3 stand-in surface: needs .lock.extend/.lock.owned (visual_graph.py:1709,1800), function-local import from rag.utils.redis_conn (:1774); GatewayLease has acquire/renew/release only (canonical_enrich.py:291-312). VERIFIED.
M6 Med   livelock premise wrong: every run purges at start (runner.go:298) -> any upload/parse after the gate aborts a 16h build; gate only checks at start. VERIFIED.
M7 Low   partial graph after first mutation on non-token failures (fork parity) not in state diagram. pre-existing.
M8 Low   V12/P15 silent on backslash (canonical.py:177). VERIFIED.

## Post-advisor updates
- runner.go:293-300: PurgeDocument only when prior ledger rows exist -> fresh uploads do not bump; V2(a) needed; F2 stands. M6 -> Low (re-parses only).
- M1 evidence: ReadTimeout bounds request read, not handler; binding facts = QdrantClient timeout 60s + CollectionLock wait IndexBudget.
- M2 scope: token must change after the last input-removing step too (two bumps or fence held across purge body).
- M3 -> Medium (sweep 30s tick bounds window).
- M9 Med: V9 vision reads omit legacy tenant vision collection; gateway refuses foreign collections (gateway.go:725-736); _load_vision_points probes per-KB then legacy (visual_graph.py:1921-1925). TCM placement SUSPECTED.
- M10 Low: fence lock TTL vs forward duration unspecified.
