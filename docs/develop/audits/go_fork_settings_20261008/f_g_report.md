# Gate F slice F-g — the fork PATCH's reset internals (2026-10-11)

Branch `spike/go-qdrant-rc1` (F-a … F-f committed and deployed to the lab). Contract: `gate_f_plan_v2.md` §F6
"Reset in Go terms", Acceptance and Slices; amendments v2.1 … v2.3 (F-SET-10 order, V22-8); hand-offs
`f_e_report.md` (Reset row, deviation 7, F-g open item) and `f_f_report.md` (progress conventions); invariants L18,
L31, L32 (`../../go_lab_rebase_prompt.md`). Fork source of truth (read only): `ragflow_p1`
`api/apps/services/document_api_service.py` `reset_document_for_reparse` (:108-177),
`api/db/services/document_counter_service.py` `release_reparse_counters`, `api/apps/restful_apis/document_api.py`
`update_document` (:330-386).

Status: implemented, unit pins green, every pin mutation-checked (19 mutants, 19 killed). Not committed; no review
yet (route: `codex-code-reviewer`, gpt-6.1-sol); not deployed.

## What was wrong before F-g (F-e's wiring)

`forkPatchEffects.Reset` reused upstream's `resetDocumentForReparse`:
- counters were released only when `TokenNum > 0`, by an optimistic `WHERE token_num = ? AND chunk_num = ?` on the
  PATCH's snapshot (a moved row released nothing, silently);
- `progress_msg` was left as it was;
- the ingestion task row was left, so a parsed document's run still derived DONE (or FAIL/CANCEL) after the reset;
- with a doc engine it ran upstream's `deleteChunkImages`/`deleteSourceChunks` after `Guard.Purge`, a second
  (non-fork) cleanup path;
- the admission judged the stored `fork_document_config` row, not the configuration the PATCH writes (f_e_report
  deviation 7);
- `Reset` could still refuse after the PATCH had written (it re-ran `CheckReset` when no guard was held).

## Behaviour

| Part (plan v2 F6) | Implementation | Pin |
|---|---|---|
| Run lease | `CheckReset` takes `forkrun.GuardForkDocuments` before any write (unchanged); `Reset` refuses to run without it (`errResetUnchecked`, before anything changes) | `TestForkResetWithoutItsCheckChangesNothing` |
| `forkGuard.Purge()` (text, vision, objects, metadata, ledger) | `Reset` → `Guard.Purge` under the held lease (L23); upstream's extra chunk/image delete is gone from the fork path | `TestForkPatchConfigTriggeredReset`, `TestForkPatchChunkMethodSwitch` (order log) |
| run = UNSTART | Go has no `document.run`; `forkRunStatus`/`docRunFromTasks` derive it from the latest ingestion task. `resetForkDocument` → `resetDocumentTasks` (fix round): read the latest row until none is left; CREATED/SCHEDULED → `SupersedeUnstartedTask` (conflict re-reads); COMPLETED/FAILED/STOPPED → cached state purged, deleted only while it still has that status; RUNNING/STOPPING fails closed | `TestForkPatchResetClearsTheRunFields` (COMPLETED, FAILED, STOPPED), `TestForkPatchResetFailsClosedOnARunningTask` |
| progress 0, progress_msg cleared | one transaction: document row `FOR UPDATE`, `progress` 0, `progress_msg` "" (the fork's value), parser (Go's id) and pipeline when the step carries them | `TestForkPatchResetClearsTheRunFields`, `TestForkPatchChunkMethodSwitch` |
| counters released unconditionally | in the same transaction, `releaseDocumentCounters` (extracted from `clearDocumentAndKBCountersForRerun`, which now wraps it): the locked row's committed token, chunk and duration counts, whatever `token_num` is; the knowledgebase lowered by the row's tokens and chunks; nothing when all are zero (the fork's `release_reparse_counters`, row lock and all) | `TestForkPatchResetReleasesCountersUnconditionally` (0 tokens, 4 chunks), `TestForkPatchTwoResetsReleaseOnce` |
| L18 lock order | document row, then knowledgebase row | `TestForkResetFollowsTheL18LockOrder` (`locktest`) |
| Admission against the would-be configuration | `DocumentPlan.Config` (new): `ApplyConfigWrite` folded over the stored row for every write step of the plan (the merge with the validated ext and the enrichment-key reset; F-SET-1's defaults under the stored keys); `Precheck` passes it to `CheckReset(r, config)`; `CheckReset` admits through `admitForkReparseAs` → `forkrun.AdmitDocumentAs`, which judges it **in place of** the stored row (not an overlay: a removed key is judged absent), after a JSON round trip into `entity.JSONMap`, the value model the run reads (a written `2.0` reads `2`) | `TestForkPatchAdmitsTheWouldBeConfiguration` (refused write writes nothing; repairing write admitted; judged record == the row the run reads, byte check on `2`), `TestPlanConfigIsTheConfigAfterEveryWrite`, `TestAdmitDocumentAsNeedsAConfiguration` |
| CheckReset-passes-then-reset-refuses race | closed: `Reset` answers no refusal. What can change between `CheckReset` and `Reset` under the lease is a task queued by a parse request without delete (`IngestDocuments`/`CreateForDocuments` take no lease; a FAILED/STOPPED task is moved back to CREATED). The lease keeps it from RUNNING (L24). A task queued before the task step's last read is superseded and deleted: the PATCH completes, the run derives UNSTART and the queued run's log is cancelled (as corrected in the fix round: the first version decided supersession from one read and could delete a row re-queued after it with its log left open, review_f_g finding 1). A task queued after the last read keeps its row and runs once the lease is released. A RUNNING/STOPPING row (a lost lease, or a writer that bypasses it) fails the reset before the row or counters change | `TestForkPatchResetSupersedesATaskQueuedAfterTheCheck` (queued during the purge), `TestForkPatchResetSupersedesATaskRequeuedInsideTheTaskStep` (re-queued between the step's read and its delete), `TestForkPatchResetFailsClosedOnARunningTask` |

The post-delete check guards what the lease does not: the lease is the Kvrocks key `forkrun_<doc>` (`RunLocks`), which
the ingestor (a separate process) must hold before a fork task goes RUNNING, so a RUNNING row after the delete means
a lost lease or a writer that bypasses the lease. (Since the fix round the task step runs on the guard's lease
context, so a lease lost before it also stops it.) It runs after the purge, the one side effect before it; moving it before the purge would make it
a refusal after the PATCH's writes (F-SET-10 again).

Order inside `Reset`: (fix round) `recheckWritten` → `Guard.Purge` → task (supersede, state purge, delete, fail-closed check) → one transaction
(document fields + counters). The fork's order is fields, counters, store deletes; the lab keeps L23/L32's
purge-first order (as `clearParseResults`), so a failed purge leaves the document row and counters as they were.

## Deviations and choices

1. **The prior-parse refusal stays V22-8's set** (latest task CREATED/SCHEDULED/RUNNING/STOPPING). The fork also
   refuses `FAIL`/`CANCEL` "with tasks" (`document_api_service.py:124-131`): in the fork that is the window before
   its failed-document cleanup deletes the task rows (`document_service.py:1503-1513`, "being cleaned"). Go keeps a
   terminal task row by design and the lab's purge plus task reset run synchronously under the lease, so a failed or
   stopped document is reset. Not a fork defect.
2. **A failure inside `Reset` after the PATCH's writes** (purge I/O, task state, database) is answered as an error
   (code 102 through the route, as before) with `meta_fields`, the name and the config already written. Every step is
   idempotent. When the purge fails the document keeps its output, row and counters (partly purged output is
   possible: the purge's steps are not one transaction). When the task step or the row transaction fails, the purge
   has already succeeded: the document's points, objects, metadata and ledger are gone while its row still shows its
   run (e.g. DONE) with `chunk_num`/`token_num` > 0, the dataset totals still include them, and the config is written.
   A retry of the same PATCH finds no change and does not reset; the remedy is a re-parse with delete, which works in
   every one of these states because `clearParseResults` purges again and releases the counters from the locked row
   whatever they are. Recorded; not closed (reordering the reset before the config write would change the fork's step
   order and the enrichment decision's input).
3. **A task queued after `CheckReset` is superseded**, so that parse request's run does not happen (its log is
   cancelled; the request had answered success). The fork's reset reads `doc.run` from the row loaded at the start
   of the PATCH and then writes UNSTART unconditionally; what happens there to a task queued in between was not
   probed. The alternative (keep the queued task) contradicts plan F6's "status derives UNSTART".
4. **Two resets in one PATCH** (same method on a pipeline document plus an ocr/template change) purge twice, as the
   fork deletes twice; the second release finds zero counters on the locked row.
5. **`Reset` without `CheckReset`** is a programming error (`errResetUnchecked`) instead of F-e's silent re-check.
6. **`process_begin_at`** is not touched (the fork does not reset it either).
7. **Edit method** (disclosed): the `forksettings/document.go` and `golden_test.go` edits were applied by one Python
   exact-string replacement from Bash (each asserted to match once) and three identifier renames in `admit.go` by
   line-addressed `sed`; everything else with Edit/Write.

## Files

- `internal/forksettings/document.go`: `DocumentPlan.Config`, `configAfterWrites`, `PlanDocumentPatch` wraps
  `planDocumentPatch`; `DocumentEffects.CheckReset(r, config)`; `Precheck` passes `p.Config`.
- `internal/ingestion/forkrun/admit.go`: `AdmitDocumentAs`; `AdmitDocumentsWith` and it share `admitDocuments`
  (config chosen per document from `planConfigs`); `admitDocument` takes the judged configs.
- `internal/service/document/fork_document_update.go`: `CheckReset(r, config)` → `admitForkReparseAs`; `Reset`
  (no refusal; `errResetUnchecked`); `resetForkDocument`.
- `internal/service/document/document_parse.go`: `admitForkReparseAs`, `admitForkDocument` (shared deadline, dataset
  and tenant lookup); `releaseDocumentCounters` extracted, `clearDocumentAndKBCountersForRerun` wraps it.
- Tests: `internal/service/document/fork_reset_test.go` (new), `document_reparse_test.go` (fake admitter keeps the
  raw frame), `internal/forksettings/reset_config_test.go` (new), `golden_test.go` (recorder signature, keeps the
  configs it is given), `internal/ingestion/forkrun/admit_as_test.go` (new).
- Docs: `go_lab_rebase_prompt.md` L31 (reset bullet replaces "Not served by F-f: the reset internals"), L32 (E5 bullet
  names the mechanism). Ledger deferred list unchanged (the reset refuses nothing new). No new fork defect.

## Tests (builder scripts only)

| Command | Result |
|---|---|
| `builder-vet.sh ./internal/forksettings/... ./internal/ingestion/forkrun/... ./internal/service/document/...` | exit 0 |
| `builder-test.sh ./internal/forksettings/... ./internal/ingestion/... ./internal/service/... ./internal/handler/... -count=1` | exit 0, 38 `ok`, no FAIL (`fg-final.log`) |
| `builder-vet.sh -tags integration ./internal/forksettings/... ./internal/ingestion/forkrun/... ./internal/service/document/...` | exit 0 (integration tier compiles) |
| `builder-vet.sh ./internal/forksettings/... ./internal/ingestion/... ./internal/service/... ./internal/handler/...` | exit 1: `internal/service/nlp/synonym_test.go:261:17: assignment copies lock value` — pre-existing, file untouched by F-g |
| `gofmt -l` on the three packages | empty |

No new integration test: the reset's statements are the ones `clearDocumentAndKBCountersForRerun` already runs on
MySQL in the lab's clear path (row `FOR UPDATE`, counter updates), the admit worker's frame shape is unchanged (only
the source of `parser_config` changes; `TestAdmitPoolThroughTheRealWorker` covers the frame), and the existing
`TestIntegrationForkPatchWithTheRealValidator` compiles with the change (not run: no stack, per brief).

## Mutations (`fg-mut.sh`: each mutant on a copy mounted read-only over the file in the builder; the live tree was never written)

| Id | File | Mutation | Result |
|---|---|---|---|
| M01 | fork_document_update.go | release counters only when `TokenNum > 0` | KILLED (TestForkPatchResetReleasesCountersUnconditionally) |
| M02 | fork_document_update.go | `progress_msg` not cleared | KILLED (TestForkPatchResetClearsTheRunFields) |
| M03 | fork_document_update.go | `progress` not reset | KILLED (ClearsTheRunFields, ChunkMethodSwitch) |
| M04 | fork_document_update.go | task rows not deleted | KILLED (ClearsTheRunFields and 4 more) |
| M05 | fork_document_update.go | no fail-closed check of a surviving task row | KILLED (TestForkPatchResetFailsClosedOnARunningTask) |
| M06 | fork_document_update.go | queued task not superseded | KILLED (TestForkPatchResetSupersedesATaskQueuedAfterTheCheck) |
| M07 | fork_document_update.go | no `Guard.Purge` | KILLED (ConfigTriggeredReset, ChunkMethodSwitch, TwoResets, …) |
| M08 | fork_document_update.go | `Reset` runs without its `CheckReset` | KILLED (TestForkResetWithoutItsCheckChangesNothing) |
| M09 | fork_document_update.go | admission judges the stored row (`admitForkReparse`) | KILLED (TestForkPatchAdmitsTheWouldBeConfiguration, 3 subtests) |
| M10 | admit.go | would-be config overlaid on the stored row | KILLED (AdmitsTheWouldBeConfiguration: removed key kept) |
| M11 | admit.go | no JSON round trip (judged `2.0`) | KILLED (AdmitsTheWouldBeConfiguration: raw frame) |
| M12 | admit.go | nil config not refused | KILLED (TestAdmitDocumentAsNeedsAConfiguration) |
| M13 | forksettings/document.go | `Precheck` passes nil to `CheckReset` | KILLED (TestPlanConfigIsTheConfigAfterEveryWrite; service pins) |
| M14 | forksettings/document.go | `configAfterWrites` ignores the writes | KILLED (TestPlanConfigIsTheConfigAfterEveryWrite; AdmitsTheWouldBe…) |
| M15 | forksettings/document.go | `Config` aliases the stored map | survived the first run (every write copies); pin added ("Config aliases stored"); KILLED on re-run |
| M16 | fork_document_update.go | counters not released | KILLED (6 pins incl. the L18 order) |
| M17 | fork_document_update.go | KB released from the PATCH's snapshot (upstream `clearKBChunkNumWhenRerun`) as well | KILLED (ReleasesCountersUnconditionally, TwoResetsReleaseOnce, FailsClosed) |
| M17b | fork_document_update.go | document counters zeroed, knowledgebase untouched | KILLED (ReleasesCountersUnconditionally, TwoResets, L18 order) |
| M18 | fork_document_update.go | knowledgebase written before the document fields (lock order) | KILLED (TestForkResetFollowsTheL18LockOrder) |

Logs: scratchpad `fg-mut-<id>.log`, summary `fg-mut-summary.log`; mutants `fg-mutx/*.pl`.

## CodeGraph impact of the changed symbols

- `PlanDocumentPatch` (9): `UpdateForkDocument` (service, handler), golden runners, ports tests.
- `Precheck` / `DocumentEffects` (32): `Execute`, `UpdateForkDocument`, the golden `docRecorder` (updated);
  `CheckReset`'s only implementations are `forkPatchEffects` and `docRecorder`.
- `AdmitDocumentsWith` (10): `AdmitDocuments`, `admitForkReparse` (clear path, upstream `UpdateDatasetDocument`),
  `PrepareForkReparseWith`/`admitGuarded`; behaviour unchanged (same overlay), pinned by the forkrun admit tests and
  the `TestForkReparse*` / `TestIngestEnableVisionRAG` pins (green).
- `admitDocument` (4): only the three admission entry points.
- `clearDocumentAndKBCountersForRerun` (4): `clearParseResults` ← `StartParseDocuments`, `clearDocumentParseResults`;
  body moved into `releaseDocumentCounters` unchanged.
- `admitForkReparse` (11): unchanged behaviour (now through `admitForkDocument`).
- `resetDocumentForReparse`: no longer called by the fork path; remaining callers `UpdateDatasetDocument` (upstream
  PATCH) and `TestResetDocumentForReparseSkipsSecondCounterDecrement`.

## Lab deploy notes (not done; main session)

No schema or configuration change. Rebuild and restart the API (the PATCH runs there); the ingestor is unchanged by
F-g but restarting all modes together keeps one build. Smoke (on a parsed lab test document, not a production one):
PATCH `{"parser_config":{"ocr_override":{"scan_policy":"force"}}}` → answer 0; the document's `progress` 0,
`progress_msg` "", `chunk_num`/`token_num` 0, the dataset's totals lowered by the document's, no `ingestion_task`
row, no points of the document in the tenant text and vision collections, `fork_document_config` carries the
override. A PATCH whose would-be config the admission refuses (e.g. an unsupported layout) answers 102 and writes
nothing.

## Open items

- Deviations 2 and 3 accepted by the main session as recorded limits (2026-10-11).
- F-h acceptance (an `ocr_override` change refused during a run, reset after) through the API.

## Fix round (review_f_g.md, gpt-6.1-sol: SHIP WITH FIXES, 3 Medium, all verified; 2026-10-11)

| Finding | Fix | Pin |
|---|---|---|
| 1 — the task step decided supersession from one read and `DeleteIfTerminal` deleted any non-running row, so a task re-queued (FAILED/STOPPED → CREATED → SCHEDULED) or first created between that read and the delete lost its row with its numbered run log left SCHEDULE; one queued after the delete failed the reset after the writes | `resetDocumentTasks` (`document_parse.go`): loop (bounded, 8 rounds, then a named "keeps changing; retry" error) reading the latest row; CREATED/SCHEDULED → `SupersedeUnstartedTask` (on error, a re-read that shows another row or status goes round again); COMPLETED/FAILED/STOPPED → cached state purged, then `DELETE … WHERE id = ? AND status = ?` (a row that changed is read again); RUNNING/STOPPING → "ingestion task started running (<status>)"; none left → done. Shared by `resetForkDocument` and `clearParseResults` (its supersede/purge-state/`DeleteIfTerminal` block replaced; same message family "started running", existing pins green). Comments, the race row above and L31 corrected | `TestForkPatchResetSupersedesATaskRequeuedInsideTheTaskStep` (the re-queue staged in `svc.purgeTaskState`, inside the read→delete window); `TestStartParseDocumentsSupersedesQueuedRun`, `TestClearDocumentParseResultsDoesNotClearResultsWhenTaskStartsRunning` (existing) |
| 2 — the admission judged the config folded from a read before the lease; a concurrent config-only PATCH (no reset → no lease) writing in between is merged under this PATCH's write and was purged unadmitted | `forkPatchEffects.recheckWritten`, first in `Reset` (under the lease, before `Guard.Purge`): the row re-read (`forkDocumentConfig`) with the PATCH's **remaining** writes folded over it (`writes`/`written`: a method switch resets before its defaults write) is compared with the admitted config, both through `forkrun.RunConfig` (new; the JSON round trip `AdmitDocumentAs` uses, so `json.Number` vs `JSONMap` never differs spuriously); on a difference the document is admitted again with that config; a refusal is answered as an error before the purge ("the document's configuration changed concurrently and is not admitted; nothing was purged: …"; deviation 2's class: configs written, nothing purged) | `TestForkPatchReadmitsAConcurrentlyWrittenConfiguration` (the second writer staged in the admitter between `CheckReset` and the write; refused → nothing purged or reset, both writes on the row; admitted → second admission, reset) |
| 3 — the task step and the row/counter transaction ran on the request context, which a lost lease does not cancel | `forkrun.Guard.Context(ctx)` (new accessor: the guard's lease context, `ctx` for a lease-less guard); `Reset` runs `recheckWritten` and `resetForkDocument` on it; `clearParseResults` runs `resetDocumentTasks` and `clearDocumentAndKBCountersForRerun` (now ctx-taking, `dao.DB.WithContext`) on it. Not moved: `clearParseResults`' engine deletes and the knowledge-compile publish after the counters (unchanged; they delete only) | `TestForkResetStopsWithALostLease`, `TestClearParseResultsStopsWithALostLease` (guard built with `forkrun.HoldGuard` on a context cancelled during the purge; nothing after the purge changes) |

Edit method (disclosed): the four new pins were appended to `fork_reset_test.go` by a Bash heredoc; everything else
with Edit.

### Fix-round tests

| Command | Result |
|---|---|
| `gofmt -l` forksettings, forkrun, document | empty |
| `builder-vet.sh ./internal/forksettings/... ./internal/ingestion/forkrun/... ./internal/service/document/...` | exit 0 |
| `builder-vet.sh -tags integration` (same packages) | exit 0 |
| `builder-test.sh ./internal/forksettings/... ./internal/ingestion/... ./internal/service/... ./internal/handler/... -count=1` | exit 0, 38 `ok`, no FAIL (`fgfix-final.log`) |

### Fix-round mutations (`fg-mut-fix.sh`, same overlay runner; run regex `TestForkPatch|TestForkReset|TestClear|TestForkReparse|TestStartParse`)

| Id | File | Mutation | Result |
|---|---|---|---|
| N1 | document_parse.go | conditional delete → `DeleteIfTerminal` (the reviewed version) | KILLED (SupersedesATaskRequeuedInsideTheTaskStep) |
| N2 | document_parse.go | queued row deleted without superseding | KILLED (4 pins incl. the existing StartParseDocumentsSupersedesQueuedRun) |
| N3 | fork_document_update.go | no re-admission | KILLED (ReadmitsAConcurrentlyWrittenConfiguration) |
| N4 | fork_document_update.go | compare `json.Number` row with the round-tripped judged config | KILLED (4 pins: spurious re-admission) |
| N5 | fork_document_update.go | remaining writes not folded | KILLED (ChunkMethodSwitch: spurious re-admission before the defaults write) |
| N6 | fork_document_update.go | reset on the request context | KILLED (TestForkResetStopsWithALostLease) |
| N7 | fork_document_update.go | re-admission after the purge | KILLED (ReadmitsAConcurrentlyWrittenConfiguration: purged) |
| N8 | document_parse.go | `clearParseResults` on the request context | survived the first run (no pin); `TestClearParseResultsStopsWithALostLease` added; KILLED on re-run |
| N9 | purge.go | `Guard.Context` returns the request context | KILLED (TestForkResetStopsWithALostLease) |

Logs: `fg-mut-<id>.log`, `fg-mut-fix-summary.log`; mutants `fg-mutx/N*.pl`.

### Fix-round CodeGraph impact

- `resetDocumentTasks` (5): `clearParseResults` ← `StartParseDocuments`, `clearDocumentParseResults`; `resetForkDocument`.
- `clearParseResults` (20): `StartParseDocuments`, `clearDocumentParseResults` and their pins (all green).
- `Guard.Context` (`--file purge.go`, 4): `clearParseResults` and its callers; `Reset` (new call).
- `forkrun.RunConfig` (8): `AdmitDocumentAs`, `admitForkReparseAs`, `CheckReset`, `recheckWritten`, `Reset`.
- `recheckWritten` (5): `Reset` and its pins. `WriteParserConfig` (`forkPatchEffects`) now counts writes; interface
  callers unchanged (`Execute`).
- `clearDocumentAndKBCountersForRerun` gained a context parameter; its only caller is `clearParseResults`.

## Fix round 2 (review_f_g_fix.md, gpt-6.1-sol: SHIP WITH FIXES; 2026-10-11)

| Finding | Fix | Pin |
|---|---|---|
| 1 (Medium) — `SupersedeUnstartedTask` cancelled the log of its first read's snapshot, not the log bound to the row it stopped (a retry binding a new log between snapshot and update left that log open for good) | `stopUnstartedTask` (`internal/service/ingestion_task_service.go`): one transaction, task row `FOR UPDATE` (the lock `ensureRunIdentity` binds under; it refuses a terminal row), status still the one read → `UpdateStatusIfCurrent` to STOPPED; the locked row (with its bound `pipeline_log_id`) is what the log writes use. A changed status is a `TaskStatusConflictError` built after the transaction. Reaches every caller of `SupersedeUnstartedTask` (`resetDocumentTasks`, `Remove`/`RemoveMany`, document deletes); their tests are green | `TestSupersedeCancelsTheLogBoundToTheStoppedRow` (a new log bound right before the deciding statement: the locked read, or in the old code the status update) |
| 4 (Low) — a lease lost between the committed stop and the log write left a STOPPED row with an open log | once the stop committed, the log advance and the terminal-event insert run on `context.WithTimeout(context.WithoutCancel(ctx), 15 s)`; the 15 s bounds those two writes only (`RecordTerminal`'s fold and trim detach on their own) | `TestSupersedeCancelsTheLogWhenTheLeaseEnds` (context cancelled right before the log update) |
| 3 (Low) — `IngestionTaskDAO.DeleteIfTerminal` dead | deleted with its DAO test (`TestIngestionTaskDAODeleteIfTerminal_RemovesOnlyTerminal`); CodeGraph and grep: no other caller | — |
| 5 (Low) — conflict branch and round bound unpinned | — | `TestResetTasksReReadsAfterASupersedeConflict` (row settles to FAILED inside the stop; the step reads again and deletes it), `TestResetTasksStopsAfterItsRoundBound` (row changes before every delete; exactly `maxTaskResetRounds` rounds, named error, row kept) |
| 2 (Low) — residual `recheckWritten` window | recorded: the re-read takes no lock against a config-only PATCH (no lease), so one landing between the re-read and `Guard.Purge` is still purged unadmitted; the next parse admits the document again before its own purge (L32). Also in L31 | — |

The fix-round row 1 claim "never deleted with its run log left open" now holds through `stopUnstartedTask` (the log
cancelled is the stopped row's) and the detached log context.

### Fix-round-2 tests

| Command | Result |
|---|---|
| `gofmt -l` dao, service, forksettings, forkrun | empty |
| `builder-vet.sh ./internal/dao/ ./internal/service/ ./internal/service/document/... ./internal/forksettings/... ./internal/ingestion/forkrun/...` | exit 0 |
| `builder-vet.sh -tags integration` (same packages) | exit 0 |
| `builder-test.sh ./internal/dao/... ./internal/service/... ./internal/forksettings/... ./internal/ingestion/... ./internal/handler/... -count=1` | exit 0, 39 `ok`, no FAIL (`fg2-final.log`) |

### Fix-round-2 mutations (`fg-mut-fix2.sh`)

| Id | File | Mutation | Result |
|---|---|---|---|
| R1 | ingestion_task_service.go | stop through the snapshot `transition` (the reviewed code) | KILLED (TestSupersedeCancelsTheLogBoundToTheStoppedRow) |
| R2 | ingestion_task_service.go | log writes on the request context | KILLED (TestSupersedeCancelsTheLogWhenTheLeaseEnds) |
| R3 | document_parse.go | every supersede error returned (no conflict re-read) | KILLED (TestResetTasksReReadsAfterASupersedeConflict) |
| R4 | document_parse.go | bound exhausted returns nil | KILLED (TestResetTasksStopsAfterItsRoundBound) |
| R5 | document_parse.go | `maxTaskResetRounds` 8 → 9 | survived: equivalent (the pin asserts the loop stops at its own constant) |
| R5b | document_parse.go | off-by-one (`<=`) | KILLED (StopsAfterItsRoundBound: 9 rounds) |
| R6 | document_parse.go | effectively unbounded (1<<20) | KILLED (StopsAfterItsRoundBound) |

### Fix-round-2 CodeGraph impact

- `stopUnstartedTask` (6) and `SupersedeUnstartedTask` (11): `resetDocumentTasks` ← `clearParseResults`,
  `resetForkDocument`; `IngestionTaskService.Remove`/`RemoveMany`; `RemoveDocumentKeepFile`, `deleteDocumentFull`;
  `TestIngestionTaskServiceRemoveSettlesNumberedQueuedRun` (green).
- `IngestionTaskDAO.DeleteIfTerminal`: removed; no caller.

## Fix round 3 (review_f_g_fix2.md: SHIP WITH FIXES, three Lows; 2026-10-11)

- `stopUnstartedTask` accepts CREATED or SCHEDULED under the row lock and updates from the locked status, so a
  CREATED task published (SCHEDULED) between the caller's read and the lock is stopped, not a conflict; a row gone
  by then (`gorm.ErrRecordNotFound` on the locked read) is `common.ErrTaskNotFound`.
  Pin: `TestSupersedeStopsATaskPublishedBeforeTheLock` (published / gone, staged right before the locked read).
- `supersedeLogTimeout` comment and Fix round 2 row 4 narrowed: the 15 s bounds the log advance and the
  terminal-event insert; `RecordTerminal`'s fold and trim detach separately.
- Mutations (`fg-mut-fix3-summary.log`): T1 strict `locked.Status != status` check — KILLED; T2 no not-found
  mapping — KILLED; T3 update from the caller's status instead of the locked one — KILLED (all by the new pin).
- Edit method (disclosed): the service edits by one Python exact-string replace, the pin appended by a heredoc.
