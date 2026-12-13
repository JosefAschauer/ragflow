> Lead note (13s): copied from the explorer's scratchpad. B1 is **READ-MATCH**, not a DIFF: the design (line 409) claims only that `RerunWithDelete: false` skips the clear and that `IngestDocuments` reaches a document without one, and both hold (lead re-read `document_parse.go:160-185`, `:441-470`). `DiscardForkCompile` is absent because X5 adds it. Design clear-site lines are one lower than HEAD.

# RC-650 X5: clear sites of the staged compile event at HEAD ff0e4234e6

Read-only enumeration. Repo file not written: the session rule limits Write to the scratchpad, so this copy is the only one. Copy into docs/develop/audits/ if the lead wants it there.

Method: `grep -rn "clearPendingCompileEvent(" internal --include=*.go | grep -v _test` (5 hits), `grep` for `markStopped(`, `MarkStopped(`, `RequestStop(`, `pendingCompileEvents`, `DiscardForkCompile|discardForkCompile` (none in internal/ or anywhere under /home/jo/rf/ragflow_go, *.go), then Read of each span. CodeGraph was not used for this pass; greps and Reads only. A missed site would be a clear through a different field name; the `pendingCompileEvents` grep covers the only map.

## A. Clear-site table (HEAD)

Line shift: every design line is one lower than HEAD for the clear sites (design 1061 = HEAD 1062, and so on).

| # | Clear (file:line) | Enclosing func | Branch reaching it | Status written on this path | Return / ack-nack | Lease check vs clear | Design row (MATCH/DIFF) |
|---|---|---|---|---|---|---|---|
| A1 | ingestion_service.go:1062 | runTask (:1040) | `if err := e.runDocumentTask(ctx, task); err != nil {` (:1061) | none at the clear; later branch writes (below) | see sub-branches | clear (:1062) BEFORE `forkrun.LeaseLost(ctx, err)` (:1065) | design row "run error" (:1060-1061) and its sub-rows: see below |
| A1a | (same) | | lease lost `if forkrun.LeaseLost(ctx, err)` (:1065) | none | `return false` :1067 (redelivery) | check after clear | design "lost lease, :1064": MATCH (task left for redelivery; no discard at HEAD) |
| A1b | (same) | | `errors.Is(err, context.Canceled)` (:1069), shutdown `if e.ctx.Err() != nil \|\| e.dispatchCtx.Err() != nil` (:1070) | none | `return false` :1072 | after clear | design "ingestor shutdown" row: MATCH on state; HEAD clears the in-memory entry only |
| A1c | (same) | | `context.Canceled` user cancel (:1069-1081) | markStopped :1076 (after the clear) | `return stopped` :1081 | after clear | design "user cancel" row: DIFF (design says `DiscardForkCompile`; not present at HEAD) |
| A1d | (same) | | `errors.Is(err, context.DeadlineExceeded)` (:1083) | markFailed "Task timed out." :1086 | `return ok` :1091 | after clear | design "DeadlineExceeded" row: DIFF (no `DiscardForkCompile`) |
| A1e | (same) | | plain error, fall-through (:1093) | markFailed :1094 | `return ok` :1099 | after clear | design "plain error" row (:1092-1098): DIFF (no `DiscardForkCompile`) |
| A2 | ingestion_service.go:1109 | runTask | `if err != nil {` (:1103), not `ErrVisionGenerationChanged` (:1104), i.e. completeTask error (completeTask call :1102) | none (MarkCompleted failed; nothing written here) | `return false` :1110 (nack via DB truth, see note) | NO lease check on this path | design "completeTask error" (:1101-1109): MATCH (no discard, no lease check) |
| A3 | ingestion_service.go:1120 | runTask | `if settled == entity.TaskStatusDone {` (:1117) else (:1119) | the STOPPED write happened earlier: via markStopped in settleToTerminal (:1274) or a persisted STOPPED from MarkCompletedIfGeneration/MarkCompleted (:1226, :1242) | `return true` :1125 (DB truth decides ack, see note) | NO lease check on this path | design "STOPPED settle" (:1116-1120): DIFF (design says `DiscardForkCompile` at :1119; HEAD has only the in-memory clear) |
| A4 | ingestion_service.go:1139 | failVisionGenerationChanged (:1138), called from runTask :1105 | `if errors.Is(err, servicepkg.ErrVisionGenerationChanged)` (:1104) | none before; markFailed :1147 after | `return false` :1143 (lease lost) or `return ok` :1152 | clear (:1139) BEFORE `forkrun.LeaseLost(ctx, err)` (:1141) | design "DONE-gate refusal" (:1137-1138): DIFF (no `DiscardForkCompile`; design wants discard after :1140 return, not present) |
| A5 | ingestion_service.go:1337 (+1338, 1339) | settleMessage recover closure (:1329-1343), inside `if r := recover(); r != nil {` (:1309) | any panic in body (runTask / body closure) | markFailed "Task panicked" :1341 (AFTER the three clears) | `terminal = false` :1344; then leaseAbandoned (:1346) and DB truth (:1358) | NO LeaseLost check anywhere in the recover block; leaseAbandoned (:1346) is after the clears | design "panic" (:1336, :1340): DIFF (no `DiscardForkCompile`; no nil-task or lease guard at HEAD) |

Sub-note on ack/nack for all rows: runTask's bool is advisory. settleMessage takes the DB status (`safeGetTerminal`, ingestion_service.go:1358) and acks iff COMPLETED/STOPPED/FAILED (:1371-1380, :1361). Lease abandoned nacks at :1349-1350 before that. So "return false" on A1a, A1b, A2 nacks only if the DB status is not terminal.

Also in-scope but not a clear: runTask ctx.Done branch (ingestion_service.go:1041-1058). It writes STOPPED through markStopped at :1053 and has NO clear before `return stopped` (:1057). The staged entry cannot exist there in this attempt, since runDocumentTask is not reached (:1061). Inference (INFERRED): no clear is needed for this path.

## B. Citation checks

B1. Parse entry `IngestDocuments`. READ-DIFF.
- `IngestDocuments` is internal/service/document/document_ingest.go:37-72. It runs the permission check (:38), the dataset read (:41), per-document checks (:47-65), then `s.ingestionTaskSvc.CreateForDocuments` (:66). It calls neither `clearParseResults` nor any fork check.
- The clear the design cites is in `StartParseDocuments`: internal/service/document/document_parse.go:180-184. The gate is `if opts.RerunWithDelete {` (:180), the call is `s.clearParseResults(...)` (:181). Nothing at :180 tests for a fork document.
- The only fork-related gate before the clear is `if !fork {` at :165, which guards `applyKnowledgebaseParserConfig` only (:165-167), not the clear. The comment at :154-157 says a fork document's apply_kb runs after the clear, where the fork runs it.
- Inside `clearParseResults` (document_parse.go:441) a fork document takes `forkrun.GuardForkDocuments` (:461-465) and proceeds. No skip.
- So the fork document's clear is NOT skipped. Correct fact: the clear is gated only by `RerunWithDelete`. The design's line range is correct for the call site; the "skip" is not in the code.

B2. `IngestionTask` struct. READ-MATCH for fields; NOT the tenant.
- internal/entity/ingestion_task.go:19-40. Fields: ID (:20), UserID (:21), DocumentID (:22), DatasetID (:23), Schema (:24), Status (:25), ComponentTotal (:30), PipelineLogID (:38), and embedded BaseModel (:39: create_time, create_date, update_time, update_date; internal/entity/base.go:31-36).
- The tenant id is NOT a field. The dataset id IS (:23). A caller that needs the tenant must resolve it another way: the runner loads `taskpkg.LoadFromIngestionTask(ctx, e.deps.DB, ingestionTask)` (ingestion_service.go:1521) and uses `docTaskCtx.Tenant.ID` (:1642, fork_document.go:297). The clear helpers take only `task.ID` (the clear funcs take a taskID string, ingestion_service.go:1664-1668, 1174-1178).

B3. STOPPED settle sites in ingestion_service.go. READ-MATCH.
- markStopped definition: ingestion_service.go:1008-1020. It writes via `RequestStop` (:1011) then `MarkStopped` (:1015). This is the only STOPPED writer in this file.
- Call sites:
  - :1053 `stopped := e.markStopped(detachedCtx, task.ID)` in runTask ctx.Done branch (:1042). No clear follows; return at :1057. (See A note.)
  - :1076 `stopped := e.markStopped(ctx, task.ID)` in the context.Canceled branch. Clear at :1062 already ran (before it). No clear after :1076; return at :1081.
  - :1274 `if !e.markStopped(ctx, taskID) {` in settleToTerminal (:1267-1281), case `common.STOPPING` (:1273). Reached from completeOrSettle at :1238 and :1245. Its error (:1275) goes back through completeTask to runTask :1103 → clear at :1109. A successful STOPPED return (:1277) gives settled != DONE → clear at :1120. So :1274 is covered by a clear on both outcomes.
- Other STOPPED literal references in this file (reads, not writes): :700 (switch, ack already-terminal), :1290 (terminalRunStatus maps STOPPED to Cancel), :1378 (safeGetTerminal), :1486 (docRunFromTasks). Comments :1001-1003, :1112, :1263-1264, :1304, :1368, :1772 are prose.
- Persisted STOPPED returned by completeTask with no markStopped: `terminalRunStatus(taskID, persisted)` at :1228 and :1249 (persisted from MarkCompletedIfGeneration/MarkCompleted). A persisted STOPPED there becomes settled == Cancel → clear at :1120. Covered.
- Outside this file (not in the brief's scope, listed for completeness): internal/service/ingestion_task_service.go:515-537 (stopActiveTask CREATED/SCHEDULED → STOPPED, no worker, no clear possible); :686-724 stopUnstartedTask (writes STOPPED at :716 via UpdateStatusIfCurrent :708); :856-868 MarkStopped (`s.transition(ctx, taskID, common.STOPPED)` at :864); FinalizeStoppingTask at :1755. Callers: internal/service/dataset/crud.go:1310, internal/service/document/document_parse.go:1029 (RequestStop). None touches `pendingCompileEvents` (grep: only ingestion_service.go). Those paths run in the API process; the in-memory map is in the ingestor, so no clear is possible from there (INFERRED from the grep, which is file-scoped).

B4. settleMessage recover block. READ-MATCH.
- The `recover()` check: ingestion_service.go:1309-1345 (`if r := recover(); r != nil {` :1309, closing brace :1345). Nested recover closure :1329-1343 with its own recover at :1330-1334.
- The three clears: :1337 `e.clearPendingCompileEvent(taskID)`, :1338 `e.clearPendingEnrichment(taskID)`, :1339 `e.clearPendingVisionStamp(taskID)`.
- `markFailed` is at :1341 (`e.markFailed(ctx, taskID, ...)`), i.e. AFTER all three clears. The log at :1340 sits between. recordTerminalPipelineLog at :1342.
- taskID is "" when taskCtx or its IngestionTask is nil (:1322-1328); clears on "" are harmless deletes.

## C. Removals of a staged compile event not through clearPendingCompileEvent

grep `pendingCompileEvents` across the repo *.go (non-vendor): only ingestion_service.go, plus two test files (fork_done_gate_test.go, run_task_test.go). Map occurrences in ingestion_service.go:
- :88 field declaration; :258 `make(...)` init. No reassignment.
- :1654 `delete(e.pendingCompileEvents, taskID)` inside stagePendingCompileEvent (:1647-1662), on `result == nil || len(result.CompiledVariants) == 0`. Direct delete, NOT via clear. Reached from runDocumentTask upstream at :1613 and from the fork path at fork_document.go:297.
- :1666 `delete(...)` inside clearPendingCompileEvent (:1664-1668). This is the clear itself.
- :1676 `delete(e.pendingCompileEvents, task.ID)` inside publishPendingCompileEvent (:1670-1684), after a read at :1675. Removal on the DONE publish path (called at :1118). Direct delete, NOT via clear.

Fork-path fact (READ-MATCH to the design's "stages nothing"): fork_document.go:296-297 calls `forkPipelineResult` (:309-320), which sets no CompiledVariants/CompiledTaskTypes (grep for CompiledVariants in fork_document.go: no hits). So at HEAD a fork run's stagePendingCompileEvent (:297) takes the delete at :1654: it removes any entry and stages nothing. This is the design's "delta F5" baseline (INFERRED from the grep and the struct literal at :318-319).

## Items to flag to the lead
- The design's line numbers are one lower than HEAD on every clear site (design 1061/1108/1119/1138/1336 → HEAD 1062/1109/1120/1139/1337). Lease-check lines also shift: LeaseLost at :1065 (design :1064), :1141 (design :1140).
- `DiscardForkCompile` and `discardForkCompile` do not exist anywhere in the repo's *.go files at HEAD (grep). Every "Remover" in the design table that names them describes a function that is not yet written.
- No lease check exists in the completeTask error path (A2), the STOPPED settle path (A3), or the panic recover block (A5) at HEAD. The design's "skipped when the lease is lost" guard for the panic path (design :1336 row) is not in code.
- Unverified: the "backstop X7" named in the design; not searched. NOT VERIFIED.
- No tests were run; this pass is read-only.

## Terra r1 fold (lead-verified 13t; review `rc650_x5_clear_sites_review_terra_r1.md`, ACCEPT-WITH-EDITS)

These corrections win over the rows above where they differ. Each was re-read at HEAD 3041499684.

- **A6 (F1, new row).** `handleAndExecute` → `TransitionTaskToRunning` (`:679`): a STOPPING task is finalized to
  STOPPED (`ingestion_task_service.go:421-427`) and the delivery acks at `:700-702` with no clear. For a fork
  document the run lease is taken first (`leaseForkRun`, `:667`), and a held lease only renews the broker handle
  (`:668-670`), so this path cannot overlap a fork run of the same document; it runs only after the owner released
  the lease, and the owner clears on every exit. For other datasets it can overlap (Terra F1); the owner still clears.
- **A7 (F2, new row).** `recoverStoppingTasks` (`:1779-1793`) and `sweepForkStoppingTasks`
  (`fork_document.go:395-417`) both go through `finalizeStoppingTask` (`:1803-1818`), which takes the same run lease
  (`:1804`) and skips when it is held. STOPPED written, no clear, no discard. This is the design's residual (b): rows
  of an earlier lost-lease attempt stay.
- **B3 last bullet (F3), corrected.** `FinalizeStoppingTask` and `TransitionTaskToRunning` are also called by the
  ingestor (`:679`, `:1813`), not only by the API. The true fact is narrower: no service method touches
  `pendingCompileEvents` (the map is private to `Ingestor`).
- **A3 (F4), corrected.** The else branch at `:1119-1120` is every settled status other than DONE: STOPPED (`Cancel`)
  and FAILED (`Fail`, `terminalRunStatus` `:1292-1293`, reached from `:1228`, `:1249`, `:1279`). A discard at this site
  covers both.
- **Ack sub-note (F5), corrected.** The DB status decides only when `safeGetTerminal` reads it (`:1358-1360`); on a
  read failure runTask's bool decides.
- **C `:1676` (F6), added.** `publishPendingCompileEvent` deletes the entry before `PublishCompleted` (`:1680`); a
  publish failure is only logged (`:1681`) and the entry is not restored.
- **A2 (F7), widened.** The completeTask errors reaching `:1109` also include the CREATED/SCHEDULED permanent error
  (`:1233-1236`, this run lost its task to a reset) and a failed `markStopped` in `settleToTerminal` (`:1274-1275`).
- **Settled INFERRED.** ctx.Done branch needs no clear (CORRECT: `claimTask` `:1500` excludes a second in-process
  attempt). No method-value uses of `clearPendingCompileEvent`.

## Context reaching a discard at each site (lead READ 13t, advisor point)

`forkrun.LeaseLost(ctx, nil)` reads `context.Cause(ctx)` (`forkrun/lease.go:60-62`). `context.WithCancel` and
`WithValue` children keep the parent's cause, but a `context.WithoutCancel` copy reports none (stdlib: `value()` returns
nil for `cancelCtxKey` on a `withoutCancelCtx`). So the fence check must run on a lease-derived context **before**
detaching, as the design's `discardForkCompileDetached(leaseCtx, task)` says.

Derivation (production path only; `Ingestor.executeTask` at `:956` is called from tests only, grep):
`leaseForkRun` → `leaseCtx` (`:667`) → `runCtx = WithAttempt(leaseCtx, …)` (`:740`) → `taskCtx` from
`NewTaskContextForScheduling(runCtx, task)` (`:760`, then `WithIdentity`/`WithWorkerName` values `:768`, `:775`) →
`perTaskCtx = WithCancel(taskCtx.Ctx)`, stored back as `taskCtx.Ctx` (`:975-976`) → `body(taskCtx.Ctx)` (`:1363`) →
`runTask(ctx, …)` (`:997`). A user stop cancels `perTaskCtx` with no cause, so `LeaseLost` stays false for it.

| Site | Context in scope | Lease-derived? | Use for the fence |
|---|---|---|---|
| A1 `:1062` (all sub-branches) | runTask `ctx` | YES | `ctx`; detach after the check (A1c already detaches for `markStopped`) |
| A2 `:1109` | runTask `ctx` | YES | design: no discard here |
| A3 `:1120` | runTask `ctx` | YES | `ctx` |
| A4 `:1139` | `failVisionGenerationChanged(ctx, …)`, passed runTask's `ctx` (`:1105`) | YES | `ctx`, after the `LeaseLost` return at `:1141` |
| A5 `:1337` | settleMessage's own `ctx` is `taskRootCtx` (`:777`), **not** lease-derived; `taskCtx.Ctx` is (`perTaskCtx`, still live: `perTaskCancel` is deferred in the caller, `:983-987`, and runs after settleMessage returns) | `ctx`: NO; `taskCtx.Ctx`: YES | `taskCtx.Ctx`, guarded for nil `taskCtx`; never settleMessage's `ctx` |
| A6 / A7 | no staged entry in this process; run lease held by the finalizer itself | n/a | design: no discard (residual b) |

## Impact checked
Grep-based (no CodeGraph callers query, no Serena). The five clear call sites and the one map are the whole surface in non-test internal/ code. Callback or method-value uses of clearPendingCompileEvent would show as a bare identifier; grep for `clearPendingCompileEvent` without `(` was not run. INFERRED: none, since the function is a method called directly.
