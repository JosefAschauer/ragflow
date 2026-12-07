# U9 diff review, astra (codex gpt-6-astra), S2/S3 narrow pass

Scope: is any §3.2 cell reachable with a different outcome, and can the gate deadlock with an L18 writer. 142 s, read-only, tree unchanged. The lead re-read the rollback-before-markFailed claim (`ingestion_task_service.go:616-672`: every refusal returns inside `Transaction`).

# U9 S2/S3 review (gpt-6-astra, profile default) — c98933be5..a90447822

Reviewer: codex gpt-6-astra (profile: default), codex 0.174.0, exit 0, tree untouched (git status: only ?? .codegraph/ .serena/).
Raw output: /tmp/claude-1000/s/475222039385/scratchpad/u9rev/codex_astra.out (report at the tail).

## Impact checked (codex: codegraph callers/impact from the worktree at a90447822; grep for method values)
MarkCompletedIfGeneration <- completeOrSettle; VisionGenerationForShare <- MarkCompletedIfGeneration;
completeTask <- runTask; completeOrSettle <- completeTask; failVisionGenerationChanged / takePendingVisionStamp <- runTask;
setPendingVisionStamp <- runForkDocument; clearPendingVisionStamp <- runTask, settleMessage, runForkDocument;
runTask / settleMessage <- executeTaskWithHeartbeat; runForkDocument <- defaultRunDocumentTask;
createEnrichmentRow / runStamp <- runForkDocument; NewIngestor <- ingestor server Run. No other production completion path.

## Findings
None (no High/Medium/Low).

(a) §3.2 table: every cell matches the committed code.
(b) No deadlock cycle with L18 writers or with the mismatch branch's later writes.

## Lead-side verification (Step 4)
- Gate switch ingestion_task_service.go:616-660; rollback before return, so markTerminalProgress/markFailed (ingestion_service.go:1015-1029) run with no gate locks held.
- backoff v5.0.3 retry.go: MaxTries check precedes the Permanent unwrap; context.Cause returned on a cancelled ctx -> completion-failure branch (table row "any").
- isTerminalTransitionError (ingestion_service.go:1125) does not match ErrTaskNotFound -> row-absent cell retried 3x as stated.
- knowledgebase entity: vision_generation int NOT NULL default 0 (entity/dataset.go:204), no soft delete -> Pluck cannot fail on NULL.
- kb-X holders that might then lock ingestion_task: the K5 "predecessors not read" writers I opened (document_crud.go:544-575, document_parse.go releaseDocumentCounters :570-610, chunk.go ~1874/1909) touch no ingestion_task; upstream update.go has no ingestion_task reference.

## Verdict
SHIP (for the scoped S2/S3 questions).
