# D15 rc3 merge — resolution log (worktree /home/jo/rf/ragflow_go-rc3, branch lab/d15-rc3)

Target: v1.0.0-rc3 (03c124615, 2026-10-30). Base ac29b4b29 (rc2, merge base). Lab tip 7030143dd.
`git merge --no-ff v1.0.0-rc3`: 52 conflicted files (~121 hunks); 115 files changed on both sides, so 63
merged silently (list below; hunted in "Silent-blend checks"). Tooling actually present: zdiff3 + rerere;
no `merge=` attributes in this repository (mergiraf not wired, as D14 recorded). rc3 changes no native pin in
go.mod (office_oxide/pdf_oxide/pdfium/onnxruntime) and renames or deletes no lab-edited file.

| file | hunk | resolution | attribution / note |
|---|---|---|---|
| internal/service/document/document_parse.go | 1-2 (StartParseDocuments) | lab order kept (apply_kb refusal, vision toggle, clear under the lease, publish, fork apply_kb after the clear); rc3's new upstream apply_kb (`applyKnowledgebaseParserConfig`, before the clear) runs only for a document of a dataset without a fork profile (`checkForkKB` now reports the profile) | rc3 made apply_kb real for upstream documents; fork documents keep the fork row as their only config (L18/L31), no second writer of `document.parser_config` |
| internal/service/document/document_parse.go | 3-5 (clear) | lab `clearParseResults` (running check, fork guard + lease, L32 admission, beforePurge, Purge, reset on the lease context, counters) + rc3's terminal message threaded through (`clearParseResults(…, terminalMessage, reparse)`; `clearDocumentParseResults(…, terminalMessage)`) | |
| internal/service/document/document_parse.go | non-conflict | `resetDocumentTasks(ctx, docID, terminalMessage)` keeps the lab loop (bounded rounds, conflict re-read, delete only while the status is the one settled; pins in fork_reset_supersede_test.go) but settles through rc3's `PrepareDocumentTaskForCleanup` (terminal rows get their run log closed too) and purges the task cache after the delete (rc3 order; the lab purged first). The purge is one helper `purgeDeletedTaskState`, shared with rc3's `cleanupDocumentTask` | rc3 removed `purgeTaskStateForCleanup` in a non-conflict region; lab callers moved to the helper |
| internal/service/document/document_ingest.go | 1 | lab order (results first, L24) + rc3's per-document parse lock around the clear, message `taskTerminalMessageParseResultsDeleted`; the progress reset and the fork vision toggle stay after it (rc3's `continue` would have skipped the toggle) | |
| internal/service/document/document_ingest.go | 2 | ours (fork stores enable_vision_rag whatever `run` is) | rc3 moved the clear into hunk 1 |
| internal/service/ingestion_task_service.go | 1 | rc3 `settleTaskRun` with the terminal message and the returned row, on the lab's detached `supersedeLogTimeout` context (a stop that committed settles its log even when the lease is lost) | rc3 made the settle return errors |
| internal/service/ingestion_task_service_test.go | 1 | both tests | |
