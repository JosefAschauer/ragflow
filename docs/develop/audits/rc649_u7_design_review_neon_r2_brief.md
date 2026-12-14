ROLE: read-only reviewer, round 2 (the LAST round) of a design document. Do not edit any file. Do NOT read any `.git` file or directory.

TOOL LIMITS: you may not execute bash, sh, python or any script or `-c` snippet (a denied command ends your run with no output); reason from the source; mark behavioural claims as INFERRED. Web search only for public third-party documentation (MySQL/InnoDB, GORM, the Go standard library). Queries contain no repository identifiers, paths or code. Never search for RAGFlow or this project's code; the repository is the only source for it. Cite the URL and mark the claim EXTERNAL; where it conflicts with the repo, the repo wins. Prefer your own file-read tools; shell calls may fail in the sandbox.

## Hard facts (verified by the lead in this session)
- Repository: /home/jo/rf/ragflow_go (Go server; branch spike/go-qdrant-rc1, HEAD 2611e3cb9e). CodeGraph indexes this tree (MCP `codegraph/codegraph_explore`, or CLI `codegraph explore|callers|node|impact`). Use it first for symbols and callers.
- Target: `docs/develop/audits/rc649_u7_design_20261214.md` (r1). The r0→r1 diff is in `/tmp/claude-1000/s/565806345910/scratchpad/u7_r1_design.diff`. Round 1 review (Sol): `docs/develop/audits/rc649_u7_design_review_sol_r1.md` (findings F1-F10).
- Lab MySQL (probed 2026-12-14, 8.4.5): REPEATABLE-READ global and session, innodb_lock_wait_timeout 50, innodb_deadlock_detect ON; no DSN or config override in internal/dao, conf/, docker/*.yml.
- Probe on a scratch table with index (dataset_id, queue_position): `SELECT MAX(queue_position) … WHERE dataset_id=? FOR UPDATE` on two different datasets' empty ranges, then INSERT, deadlocks (1213) both with an empty table and with a neighbour row above both; a row between the two ranges avoids the deadlock; a plain MAX after a plain read opened the read view returns a stale value while the FOR UPDATE MAX returns the latest.
- Consumer poll interval 2 s (internal/ingestion/knowledge_compile/consumer.go:122); fork stale delete bounded by 5 s (internal/ingestion/service/fork_document.go:357).
- The kc table `knowledge_compile_docs` is Go-only (no sidecar model). Lab DB is versioned: a new column needs a MigrateForkSteps step and `ragflow_server --migrate` with the app stopped (precedent: internal/dao/knowledge_compile_claim_attempts_migration.go).
- Nothing is implemented yet; this is a design. No tests were run.

## Scope (review ONLY these; everything else was accepted in round 1)
The r1 changes table and the sections it names: A3 (kc row writer list), A4 (lock-order conclusion, DeleteTx move), B1 (EnqueueTx options, re-arm, position counter + migration, OnlyIfScheduled premise), B2 (OQ-U7-1 (b′): unconditional non-re-arming D,C pair, notify deferred past the stale delete; crash residual), B3 (gate premise; revert restore tx / fallback / store restores), B4 (M6 without EnsureScheduled; best-effort retraction on every exit after the sweep; forkmode restructure), B5, B6, B7 (pin table), B8, the operator questions.

## Impact first
Before judging, run CodeGraph impact/callers for: appendQueueEntries, publishEntry, claimRow, foldInflightToHead, deleteDocRecordWithCounters, deleteDocEngineData, revertStatusToggle, deleteForkCompileStale, runTask (ingestion service), and the DeleteTx kc removal in internal/service/user_delete.go. Report them in an "Impact checked" section.

## Narrow questions
1. F2 fold: is a `last_queue_position` counter on the kc row, read under the caller's FOR UPDATE, sufficient for unique backlog positions across every backlog writer (publishEntry, EnqueueTx, claimRow, the fold, the cancel/retry/release paths, the restore lease, the offline queue migration)? Any writer that saves the row from an unlocked read, or inserts backlog rows without the counter?
2. F1 fold: with the kc removal moved to the end of DeleteTx, does any transaction that holds a kc row lock wait for a lock on any table DeleteTx touches after today's position (wiki_document_dirty, pipeline logs, knowledgebase, fork tables, task)?
3. F3 fold: does every exit of document delete after the first sweep now leave a doc_deleted queued or a named failure state, at least as good as base (base publishes D after the final sweep, before the metadata delete and the row delete)? Is the OnlyIfScheduled premise ("no kc row ⇒ no dataset-level product") true for every dataset-level product writer?
4. F4 fold: does the D,C pair (doc_deleted with no variants, then doc_completed with the staged variants, appended after a successful non-empty stale delete, NoRearm) repair a consumer that merged stale rows, through the consumer's reconcile/replaced path (consumer.go ~720-870, ~886-975)? Any batch shape where it does not? Does deferring the notify past the stale delete break anything?
5. F5 fold: is the revert's fallback (autocommit restore without the kc lock, then best-effort event) safe against the U5 reconcile? Any state left worse than base?
6. Pins (B7): label errors (RED/GUARD/NEW against base), mutants a listed pin would not kill, missing cells for the new mechanisms.

## Output
Write the review as markdown. For each finding use exactly: UNIT (design section), VERDICT (BLOCKER/MAJOR/MINOR/NIT), REASON, EVIDENCE (file:line or command output), SCOPE (what a fix may touch). Mark each finding VERIFIED (you read the code) or INFERRED. End with a resolution line for each Sol r1 finding F1-F10 (RESOLVED / PARTLY / NOT RESOLVED) and an overall verdict: APPROVE, APPROVE WITH CHANGES, or REVISE.
