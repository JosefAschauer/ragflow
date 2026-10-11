# Review — Gate F slice F-g (reset internals), uncommitted diff (2026-10-11)

Reviewer: codex gpt-6.1-sol (profile: default)

Findings verified and re-graded in-model.
Scope: working-tree diff `fg.diff` (7 modified files + 3 new tests + `f_g_report.md`). Codex ran `-s read-only`;
`git status --short` unchanged afterwards. Codex raw output: scratchpad `codex-fg/codex.out`.

## Findings

| # | Severity | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|
| 1 | Medium | `internal/service/document/fork_document_update.go:356-377` | `resetForkDocument` decides supersession from one snapshot read (:356) but `DeleteIfTerminal` (:370) deletes every non-RUNNING/STOPPING row, including a CREATED/SCHEDULED row that appeared or changed after the read. A parse request that re-queues a FAILED/STOPPED task (`createAndEnqueueWithKBCache`: transition to CREATED, new run identity, publish, SCHEDULED) or creates a first task (no task at the read) inside the window (:356 → :370, which includes the Redis `purgeTaskStateForCleanup`) has its row deleted without `SupersedeUnstartedTask`; its numbered `pipeline_operation_log` stays SCHEDULE forever (the ingestor skips the missing task, `ingestion_service.go:512/535`; the stated invariant at `ingestion_task_service.go:427-429`). A row queued after :370 and before :373 instead fails the reset after the purge and the config write ("ingestion task is CREATED"), although the lease would have kept it from RUNNING. The comment at :344-348, `f_g_report.md` Behaviour row "race closed" and L31 ("a task queued after CheckReset is superseded") overclaim; deviation 3 accepts supersession, not an uncancelled log. The pin `TestForkPatchResetSupersedesATaskQueuedAfterTheCheck` queues inside `Guard.Purge`, before the read, so it misses both windows. | Never delete an unstarted row that was not superseded: loop { read latest; CREATED/SCHEDULED → `SupersedeUnstartedTask` (conditional; on conflict re-read); delete only COMPLETED/FAILED/STOPPED; re-read } until no row (RUNNING/STOPPING → fail closed). The :373 check stays and can then see only RUNNING/STOPPING, as its comment and `TestForkPatchResetFailsClosedOnARunningTask` claim. Pin by staging the re-queue inside the injectable `svc.purgeTaskState` (`document.go:48`), which lands in the :356→:370 window that `onPurge` cannot reach. Required before commit: the orphaned log happens on the normal path, not only on a lost lease. Same window exists in `clearParseResults` (`document_parse.go` task read → `DeleteIfTerminal`), outside this diff — fix both or record. | VERIFIED |
| 2 | Medium | `internal/service/document/fork_document_update.go:105,301` + `internal/forksettings/document.go:401` | The admission judges `plan.Config`, folded from `storedConfig` read before the lease; a concurrent config-only PATCH on the same document (no reset step → no `CheckReset`, no lease, no admission) can write the row between that read and A's `WriteParserConfig`, which replans over the locked row. A then purges (`Guard.Purge`) a document whose actual post-PATCH config was never admitted. E.g. A changes `ocr_override` (admitted on DeepDOC), B sets `layout_recognize` to a refused layout; A's write keeps B's key and the reset purges the output of a document the next parse refuses. Breaks the operator rule (2026-10-09, L32 PATCH bullet) "admits the would-be document … the configuration the run would use" under concurrency. `TestForkPatchAdmitsTheWouldBeConfiguration` has no intervening writer. | In `Reset`, before `Guard.Purge` (under the lease, after the write), re-read the row's config; if it differs from the judged `Config` (compare in one value model: both read through `forkDocumentConfig`'s `json.Number` model, or both after `AdmitDocumentAs`'s JSON round trip; a `JSONMap` vs `json.Number` `DeepEqual` always differs), admit the row as written (`admitForkReparseAs`) and answer a refusal as an error before the purge (deviation-2 class: config written, nothing purged). Or record as a limit in `f_g_report.md` and L31. | VERIFIED |
| 3 | Medium | `internal/service/document/fork_document_update.go:324-337` (`resetForkDocument(e.ctx, …)`) | `Guard.Purge` runs on the guard's lease context (`purge.go:377-379`), but the task step and the row/counter transaction run on the request context, which a lost lease does not cancel. If the lease is lost (Kvrocks stall past the 5-min TTL) between the fail-closed check (:373) and the transaction, another owner can take the lease and move a task to RUNNING; the PATCH then sets `progress` 0, clears `progress_msg`, may change `parser_id`/`pipeline_id` and releases counters under a live run. Acknowledged in `f_g_report.md` :46-50 but not listed as a deviation or open item. Narrow (needs a lease loss); the same pattern exists in `clearParseResults` (pre-existing). Codex graded High; downgraded: requires a >5-min lease stall at a millisecond window. | Run the task step and the transaction on the guard's context (export a `Guard.Context()`/`Err()` accessor) so a lost lease aborts them; or record it as a limit next to deviation 2. | VERIFIED (code path); scenario SUSPECTED-timing |

## Verified clean

- F6 parts: purge under the lease (`Reset` refuses without `CheckReset`, `errResetUnchecked` before anything changes);
  progress 0 and `progress_msg` "" in one transaction; counters released unconditionally from the `FOR UPDATE` row
  (`releaseDocumentCounters`, body moved unchanged from `clearDocumentAndKBCountersForRerun`; matches the fork's
  `release_reparse_counters` incl. the zero case and process_duration); dataset totals lowered by the locked row's
  counts; a second reset of one PATCH releases nothing (re-read under lock).
- L18 order: document row `FOR UPDATE`, document update, re-lock (same tx), then knowledgebase UPDATE; pinned by
  `TestForkResetFollowsTheL18LockOrder`.
- Admission: `AdmitDocumentAs` replaces (not overlays) the stored row; JSON round trip into `entity.JSONMap`;
  `planConfigs` passes the doc row's config through untouched and `admitResources` reads only the verdict and the
  source object, so replacing the config is complete. `AdmitDocumentsWith` behaviour unchanged (same overlay closure);
  the `PrepareForkReparse` method value (`chunk.go:776`) reaches it through `AdmitDocuments` unchanged.
- `configAfterWrites`: copy of stored; `ApplyConfigWrite`/`dfsUpdate` deep-copy, `w` by value, so the plan's later
  `Execute` writes are not mutated; `TestForkPatchAdmitsTheWouldBeConfiguration` compares the judged record to the
  row the run reads.
- Refusals strictly before side effects: every refusal is in `Precheck` (lease, V22-8, admission) before
  meta_fields/rename/config; `Reset` returns only errors.
- Upstream PATCH: `UpdateDatasetDocument` still calls `resetDocumentForReparse`, untouched.
- Can a task reach RUNNING between `CheckReset` and `Reset`? Not while the lease holds: the ingestor takes
  `forkrun_<doc>` before `TransitionTaskToRunning` (L24). Can supersede+delete lose a running task? No:
  `DeleteIfTerminal` excludes RUNNING/STOPPING and the post-delete check fails closed (only finding 3's lost-lease
  window remains).
- Deviations 2 and 3 are recorded accurately in `f_g_report.md` and L31 (apart from finding 1's overclaim on which
  queued tasks are superseded).

## Tests touched

`fork_reset_test.go` (new), `reset_config_test.go` (new), `admit_as_test.go` (new), `golden_test.go`,
`document_reparse_test.go`. Pins look mutation-backed per the report; gaps: finding 1 (race staged before the read),
finding 2 (no concurrent writer). Tests not re-run by the reviewer.

## Verdict

SHIP WITH FIXES — finding 1 (fix + pin) and finding 2 (fix or record); finding 3 fix or record. Codex's verdict was
DO NOT SHIP on the same three findings graded High/Medium/High; the downgrades rest on the narrow windows (same-document
concurrent PATCH; lease loss) and on the next parse being admitted again before its own purge.
