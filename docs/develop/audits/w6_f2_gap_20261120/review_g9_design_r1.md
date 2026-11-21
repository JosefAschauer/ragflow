# G9 design review — final
Reviewer: codex gpt-6.2-sol (profile: default); findings verified by Claude against code.
Raw Codex output: /tmp/claude-1000/-home-jo-rf-ragflow-go/f2c64a79-5701-4692-95bc-dcab0a45cf45/scratchpad/g9_codex.out

1 Medium U-web card: lab PopoverContent (parsing-card.tsx:23) has no caller (fork too); mounted path is ParsingCard -> ProcessLogModal via useShowLog (hooks.ts:114-136 logInfo, dataset-table.tsx:247). Also lab card uses idx<2 layout (parsing-card.tsx:74) which fork changed to key-based.
2 Medium U-web polling: forever-poll on terminal enrichment (failed/refused/abandoned) with stamp ""; snapshot = full dataset config (dao/fork_profile.go:275-297) so enabled=true is per doc in grouping datasets; has_active_tasks = ingestion_task only (dao/ingestion_task.go:291). Fork parity -> register entry.
3 Low P6 DryRun cannot prove scan; dao/document_test.go:23-36 is in-memory sqlite unit harness.
4 Low P9/P10 cells: null/"" card line; FAILED+true+"" hook; whitespace "  " (fork poller stops, stamp shows not_run).
5 Low (b) typed nil *string marshals null too; doc[k]=versions[id] stores typed nil; P1 comma-ok + JSON round trip.
Clean: (a) fork-only; (e) both routes router.go:313,425 one handler; MCP allowlist; forkeval/abstain/wire.go:55 internal; GET /documents/:id DocumentResponse has no stamp; optimistic cache merges spread ...doc.
Verdict: SHIP WITH FIXES
