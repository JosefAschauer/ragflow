# RC-649 U7 remap sweep: test reach of member paths M1-M6

- HEAD: 704f501b8d (branch spike/go-qdrant-rc1, main checkout /home/jo/rf/ragflow_go)
- Date: 2026-12-15
- Scope: read-only enumeration. No production or test file was edited.
- Members: M1 MarkCompletedIfGeneration, M2 MarkCompleted (internal/service/ingestion_task_service.go);
  M3/M4 publishKnowledgeCompileStatusChange, updateDocumentStatusOnly (internal/service/document);
  M5 revertStatusToggle, publishRevertedStatus (document_dataset_update.go);
  M6 deleteDocumentFull, RemoveDocumentKeepFile, deleteDocEngineData, publishDocumentCleanup (document_crud.go, document_parse.go).

## Method

- Direct callers: `codegraph callers <member>` per member (exact file:line).
- Transitive reach: a bounded upward codegraph-callers walk (name-based, production code under internal/service/ and internal/ingestion/ only) was run; it over-approximates because callers are matched by bare name (e.g. `Run`, `Invoke`, `Stream` collide across packages), so its output is NOT used as evidence on its own.
- Per-test reach below is verified by reading each test body and its fixture helper, with the chain cited file:line.
- Known blind spot: codegraph does not resolve callbacks or method values. Any member reached only through a function value would be missed; this was not checked with Serena in this pass.

## Status

Sections are appended per test file as they are completed. Anything marked INFERRED was not read line by line.

## Chain facts used below (codegraph callers/callees, verified by reading the bodies)

- runTask (internal/ingestion/service/ingestion_service.go:1049) → `e.runDocumentTask` error branches (1053-1100: cancel, deadline, generic failure) call markStopped / markFailed only. None reaches M1/M2.
- runTask success branch: `completeTask` at ingestion_service.go:1114 → `completeOrSettle` (1246) → M1 `MarkCompletedIfGeneration` (1248) when a vision stamp is pending, else M2 `MarkCompleted` (1264). Settled STOPPED/FAILED after a rejected transition goes through `settleToTerminal` (M1/M2 still reached as the attempted write).
- runTask → `publishPendingCompileEvent` (ingestion_service.go:1138, body 1693-1708) → `knowledge_compile.PublishCompleted` (1704). This is NOT one of M1-M6 but it is the direct Publish path the design moves into M1/M2 (A1).
- handleAndExecute (ingestion_service.go:595) → executeTask (965) → runTask. Tests calling handleAndExecute reach M1/M2 only when the run succeeds.
- Document delete: `DeleteDocument` (document_crud.go:237) and `deleteDocuments` (:332) → `deleteDocumentFull` (M6, :363) → `deleteDocEngineData` (M6, :630) → `publishDocumentCleanup` (M6, :616, body shared with `deleteCompiledProducts` at document_parse.go:578 — the re-parse path that is NOT a member).
- Status toggle: `BatchUpdateDocumentStatus` (document_dataset_update.go:41) → `revertStatusToggle` (M5, :228) at :134/:144/:165 and `publishKnowledgeCompileStatusChange` (M3/M4, knowledge_compile_status.go:37) at :177. `updateDocumentStatusOnly` (document_parse.go:1165) → `revertStatusToggle` at :1182/:1189 and `publishKnowledgeCompileStatusChange` at :1196.
- Interface dispatch NOT visible to codegraph: `FileService.DeleteFiles` (file/file_delete.go:23) → DocRemover interface → `DocumentService.RemoveDocumentKeepFile` (M6, document_crud.go:439). Tests that reach M6 through DeleteFiles are marked INFERRED until read.

## Publisher install facts (verified)

- `FakeScheduler` (knowledge_compile/scheduler.go:951) has no database; `Publish` (scheduler.go:970) appends to in-memory rows; `PublishedCount()` counts backlog entries.
- Embedded-FakeScheduler fakes: `x5Publisher` (rc650_x5_test.go:53), `failingPublisher` (rc650_x10_test.go:25), `rc653Publisher` (rc653_u5_status_test.go:39). Each overrides `Publish`; the embedded `EnqueueTx` (once FakeScheduler gains it per design B2/P10) would be promoted and would BYPASS the override.
- Non-embedding fakes: `dirtyWikiReconcilePublisher` (task/knowledge_compiler_wiki_reconcile_test.go:105) and `rc649Publisher` (service/document/rc649_cleanup_test.go:190). The `Publisher` interface is `Publish` only (scheduler.go:131-144), so these lack the `txEnqueuer` role; under design B2 a cause write through them fails.

## 1. internal/ingestion/service/run_task_test.go (8 tests, all in package service)

Fixture: `testutil.SetupTestDB` + `ReplaceDBForTest` (task tables on the global `dao.DB`, run line 45/94/...). Publisher: `recordCompilePublishes` (run_task_test.go:17-24) installs a `*knowledge_compile.FakeScheduler` (no DB) in 3 tests; the other 4 install none (default publisher nil, INFERRED: no `SetScheduler` in those bodies).

| Test (file:line) | Reaches M1-M6? | (a) chain | (b) publisher / DB | (c) event assertion |
|---|---|---|---|---|
| TestRunTask_ContextCancelledBeforeCheckpoint (:43) | NO | cancelled ctx → markStopped (ingestion_service.go:1062) and return; completeTask never reached | none installed / task tables on dao.DB | none (asserts log line count 73-79 and STOPPED 85) |
| TestRunTask_RunDocumentTaskFailureMarksFailed (:92) | NO | runDocumentTask error → markFailed (:1106), discardForkCompileDetached; completeTask not reached | none / dao.DB | none (asserts FAILED 118, log 125) |
| TestRunTask_PipelineCancelledMarksStopped (:133) | NO | runDocumentTask returns context.Canceled → markStopped (:1086) | none / dao.DB | none (asserts STOPPED 163) |
| TestRunTask_ComponentTimeoutMarksFailed (:172) | NO | DeadlineExceeded → markFailed (:1097) | none / dao.DB | none (asserts FAILED 196) |
| TestRunTask_AlreadyCompletedAcksNotRedelivers (:206) | YES, M2 | runTask :1114 completeTask → completeOrSettle :1264 MarkCompleted; transition RUNNING→COMPLETED invalid (task pre-set COMPLETED at :214-215), settleToTerminal | none installed (default nil) / dao.DB | none on events; asserts terminal true (229) and status COMPLETED unchanged (239) |
| TestRunTask_PipelineSucceedsConcurrentStopSettlesStopped (:249) | YES, M2 | runDocumentTask calls RequestStop (:260) → task STOPPING; completeTask → MarkCompleted fails terminally → settleToTerminal → STOPPED; no DONE branch | FakeScheduler via recordCompilePublishes (:255) / no scheduler DB; task tables on dao.DB | asserts `compile.PublishedCount() != 0 \|\| compileSlotHolds` → "want none" (:296-297); the staged event is also asserted gone |
| TestRunTask_SuccessfulCompletion (:303) | YES, M2 | completeTask (:1114) → MarkCompleted (:1264) success, DONE → publishPendingCompileEvent (:1138) → PublishCompleted (:1704) | FakeScheduler (:309) / no scheduler DB | asserts `compile.PublishedCount() != 1 \|\| compileSlotHolds` → "want one published, slot empty" (:332-333) |
| TestRunTask_AlreadyTerminalTaskPublishesNoCompileEvent (:340) | YES, M2 (both subtests "stopped","failed") | runDocumentTask sets task STOPPED/FAILED (:360); completeTask → MarkCompleted transition invalid → settleToTerminal → non-DONE → clearPendingCompileEvent (:1140) | FakeScheduler (:356) / no scheduler DB | asserts `compile.PublishedCount() != 0 \|\| compileSlotHolds` → "want none" (:378-379); run status (:385) |

Under the design (A1/B1), the success publish (SuccessfulCompletion :332) and the stopped/failed no-publish assertions (:296, :378) are the ones whose semantics change: the DONE event moves into MarkCompleted's transaction via EnqueueTx on the FakeScheduler. The tests with no publisher (AlreadyCompletedAcks :224) are unaffected by a nil publisher (no-op, design B2).

## 2. internal/ingestion/service/fork_done_gate_test.go (15 test functions)

Fixture `newDoneGateFixture` (:96-115): `testutil.SetupTestDB` + `ReplaceDBForTest` (task tables on dao.DB); publisher `compile := knowledge_compile.NewFakeScheduler()` installed via `SetScheduler` at :104-106 (FakeScheduler, no scheduler DB). Enrichment publisher `recordingTaskPublisher` (not the compile publisher). `f.run` (:119-140) always stages a compile event (:131) and sets the vision stamp when `i < len(stamps)` (:133-135). Stamped runs reach M1; unstamped reach M2.

| Test (file:line) | Reaches M1-M6? | (a) chain | (b) publisher / DB | (c) event assertion |
|---|---|---|---|---|
| TestStampedRunCompletesAndPublishes (:296) | YES, M1 | runTask → completeTask :1114 → completeOrSettle :1248 MarkCompletedIfGeneration succeeds → publishPendingCompileEvent | FakeScheduler `compile` (:104) / no scheduler DB | `if f.compile.PublishedCount() != 1 \|\| len(f.enrich.sent()) != 1` (:305) |
| TestStampedRunRecordsThePersistedStatus (:315) | YES, M1 (4 subtests STOPPED/FAILED/COMPLETED/RUNNING) | `f.after` sets the task to `tc.before` (:327-330), then M1 gate reads the persisted status and writes nothing (terminalRunStatus) | FakeScheduler / no scheduler DB | none on events; asserts task status (:338), run log (:341), snapshot (:344) |
| TestUnstampedTaskCompletesWithoutTheGate (:353) | YES, M2 | no stamp → completeOrSettle :1264 MarkCompleted | FakeScheduler / no scheduler DB | none on events; asserts COMPLETED and `locking() != 0` (:356) |
| TestMismatchFailsTheTaskOnce (:365) | YES, M1 (stamp 3 vs dataset 4) | M1 gate refused once (ErrVisionGenerationChanged → Permanent, ingestion_service.go:1252-1256) → failVisionGenerationChanged (:1159) | FakeScheduler / no scheduler DB | `if f.compile.PublishedCount() != 0 \|\| len(f.enrich.sent()) != 0` (:398) |
| TestMismatchOnTheLastTryFailsTheTask (:407) | YES, M1 (3 tries) | gate raises transient errors twice (:411-413) then refusal | FakeScheduler / no scheduler DB | none (asserts gate calls 3 at :415; FAILED + mismatch log :418) |
| TestMismatchAfterALostLeaseLeavesTheTask (:433) | YES, M1 (lease lapses inside the gate's KB read, :456-468) | M1 returns lease-lost; runTask returns false (:471-473) | FakeScheduler / no scheduler DB | `if f.compile.PublishedCount() != 0 \|\| len(f.enrich.sent()) != 0` → "a run with a lost lease published" (:481-482) |
| TestMismatchWithAFailedWriteIsRedelivered (:489) | YES, M1 (both deliveries via handleAndExecute :506, :513) | first: stamp 3 refused, FAILED write injected to fail → Nack; second: stamp 4 completes through M1 | FakeScheduler / no scheduler DB | none on events; asserts acks/nacks/status (:507-508, :514-515) |
| TestMismatchWithAFailedWriteLeavesTheSnapshotRunning (:521) | YES, M1 (mismatch) | M1 refused → failVisionGenerationChanged; FAILED write fails → runTask false | FakeScheduler / no scheduler DB | none on events; asserts runTask false (:535), RUNNING (:538), snapshot (:541) |
| TestRunSlotsAreEmptyAfterEveryEnd (:547) | YES in subtests "completion failure" (:554-564, M1 x3 via onTaskReads injection :556) and "mismatch" (:565-569, M1); NO in "run failure" (:548-553, runDocumentTask error → markFailed) and "panic" (:570-579, panic inside runDocumentTask) | as stated | FakeScheduler / no scheduler DB | "completion failure": `if f.compile.PublishedCount() != 0 \|\| len(f.enrich.sent()) != 0` → "a failed completion published" (:561-562); "mismatch" and "panic" assert slots only |
| TestStampedCompletionOfAMissingTaskRetries (:584) | YES, M1 (direct `completeTask` call, not runTask) | completeTask :1225 → backoff over completeOrSettle :1248, three gate reads on a missing row | FakeScheduler / no scheduler DB | none on events; asserts ErrTaskNotFound and locking 3 (:588) |
| TestUnstartedRowAtCompletionIsLeftAlone (:596) | YES, M1 (subtests CREATED, SCHEDULED) | run sets the row to CREATED/SCHEDULED (:602-604); gate refuses once, Permanent (ingestion_service.go:1255) | FakeScheduler / no scheduler DB | `if f.compile.PublishedCount() != 0 \|\| len(f.enrich.sent()) != 0` → "a reset task's run published" (:616-617) |
| TestMismatchMarksTheDocumentFailedFirst (:625) | YES, M1 (stamp 3) | M1 refused; FAILED write (progress read inside the write, :632-639) | FakeScheduler / no scheduler DB | none on events; asserts progress -1 at the FAILED write (:647-648) |
| TestMismatchedRunIsSwept (:704) | YES, M1 (stamp 3, mismatch); the sweep after it is not a member | runTask → M1 refused → FAILED; `sweepNow` (:693-699) is not M1-M6 | FakeScheduler / no scheduler DB | none on events; asserts FAILED (:708), counts (:711), vision deletes (:714), ledger (:717) |
| TestStoppingRunSettlesStoppedAndIsSwept (:725) | YES, M1 (both "equal" and "different" subtests; STOPPING set at :731) | M1 finds task terminal/STOPPING → settleToTerminal (ingestion_service.go:1259-1260) → STOPPED | FakeScheduler / no scheduler DB | `if f.compile.PublishedCount() != 0` → "a STOPPED task publishes none" (:740-741) |
| TestForkRunThroughTheGate (:759) | YES, M1 (via handleAndExecute :778 → executeTask → runTask; "equal" and "bumped during the run" subtests) | fork run path (`redeliverySidecar`, `newRedeliveryFixture`) → completeTask → M1 | NO compile publisher installed in this test: `newRedeliveryFixture` is outside the SetScheduler list (INFERRED default nil); enrichment publisher `recordingTaskPublisher` (:775-776) / task tables on the redelivery fixture DB | enrichment publishes only: `len(publisher.sent()) != wantPublished` (:793), messages (:792) |

Named labels: `G1`-`G4` do not appear in this file or anywhere under internal/ (grep for `G[1-4]` finds only docs/develop/audits/rc649_u7_design_20261214.md:439 and :484, which call them "G1, G4 cells" and "G1-G4's recording publisher" without defining them). Not found as test names.

## 3. internal/ingestion/service/rc650_x10_test.go (1 test)

| Test (file:line) | Reaches M1-M6? | (a) chain | (b) publisher / DB | (c) event assertion |
|---|---|---|---|---|
| TestRC650X10P105_PublishFailureIsLoggedNotRetried (:51) | YES, M2 (unstamped `completeTask` → `MarkCompleted` at completeOrSettle :1264), and the publish is the direct `publishPendingCompileEvent` (:1138 → PublishCompleted :1704), not an M-member | runTask :1114 → M2; runTask :1138 → publishPendingCompileEvent → `failingPublisher.Publish` | `failingPublisher` (:25, embeds *FakeScheduler, overrides Publish :34) installed at :57-59 / no scheduler DB; task tables on dao.DB | `if got := pub.attemptCount(); got != 1` (:88-89); `pub.events[0] != want` (:91-92); compile slot gone (:94-95); warning line naming `publish doc_completed for <doc>` (:97-100); second pass still 1 attempt (:103-106) |

U7 effect (INFERRED from design A1, to be confirmed by the implementer): if doc_completed moves into MarkCompleted's transaction through `EnqueueTx`, the promoted FakeScheduler method bypasses `failingPublisher.Publish`, so `attemptCount()` (:88) and the warning at :97 would no longer be produced by the same path. This test asserts the old direct-publish path.


## 4. internal/ingestion/service/rc650_x5_test.go (4 top-level tests; P59 has sub-tests)

Fixture `x5NewRun` (:90-127): `newRedeliveryFixture` (task and dataset tables on the fixture DB, dao.DB). Publisher `x5Publisher` (:53-69) embeds `*FakeScheduler`, overrides `Publish` to record variants and call `FakeScheduler.Publish`; installed by `SetScheduler(r.pub)` at :114 (no scheduler DB). Runs go through `handleAndExecute` (:144) → executeTask → runTask. A DONE run reaches M1 through completeTask (ingestion_service.go:1114) when the run is stamped (INFERRED: the redelivery fork run stamps the pending vision stamp, as TestForkRunThroughTheGate does).

| Test (file:line) | Reaches M1-M6? | (a) chain | (b) publisher / DB | (c) event assertion |
|---|---|---|---|---|
| TestRC650X5P55_CompileAfterTheRun (:180) | YES, M1 in subtests "success" (:181), "a compile failure ... completes without variants" (:202), "no slot" (:228); NO in "an error that stops the run" (:217, FAILED) | runTask :1114 → completeTask → M1 (completeOrSettle :1248) on COMPLETED | x5Publisher (:114) / no scheduler DB; task tables on fixture DB | success: `r.published() != 1` and variants/task types DeepEqual (:193-195); compile failure: `r.published() != 0` (:211-212); no slot: `r.published() != 0` (:241-242); FAILED subtest: `r.published() != 0` (:223) |
| TestRC650X5P59_DiscardAndStaleDelete (:259) | sub-tests: YES (M1) in A3 (site "A3 settled to another terminal status", :284-286, reached through completeTask settle) and A4 (:287-293, vision generation changed → M1 refusal); YES in D11 (:347), D13 (:358), F4 (:370), F1 (:400); NO in A1c/A1d/A1e (:281-283, failures → markStopped/markFailed), A5 (:294, panic), D7 (:310), D9 (:322), D8 (:474), discard status-write (:484), lost lease (:419, INFERRED: LeaseLost returns before completeTask) | as stated; the M1 sub-tests end STOPPED/FAILED/COMPLETED per the row | x5Publisher / no scheduler DB | per-subtest: `x5OneDelete` (:303) and `r.published() != 0` → "a discarded attempt published" (:304-305) for the site table; D11 asserts `deletesAtPublish` order (:354); F4/F1 assert delete order and slot context (:389, :415) |
| TestRC650X5P59_SlotAndRecord (:511) | NO | slot and record unit checks: `openForkCompileSlot`, closeSlot, `deleteForkCompileStale`/discard called directly; no runTask or handleAndExecute in :511-631 | no publisher installed for these checks (INFERRED, the x5Publisher is installed only by x5NewRun) | none on events; deletes via forkCompileDeleter (:554-624) |
| TestRC650X5P511_ClearSiteInventory (:647) | NO (source inventory) | counts call sites in source text via x5FuncBody (:632-645); no runtime path | none | none (counts at :660-682) |

Note for U7: the DONE publish assertions in P55 success (:193) and D11 (:354) read `r.pub.variants`, which the override records in `Publish`. After U7 the DONE event goes through `EnqueueTx`, which (on the embedded FakeScheduler) bypasses this override, so these counters would not move (INFERRED from design B2; confirm when the fake gains EnqueueTx).


## 5. internal/ingestion/task/rc650_x6_test.go (28 test functions) and rc650_x6_qdrant_integration_test.go (2)

Fixture `x6Setup` (rc650_x6_test.go:351-480): publisher `dirtyWikiReconcilePublisher` (:334 field, :418 construction, :435 `SetScheduler(f.pub)`; the type is defined at knowledge_compiler_wiki_reconcile_test.go:105 and implements `Publish` only). DB: the x6 fixture's own store (INFERRED: sqlite/test DB). Qdrant variant (rc650_x6_qdrant_integration_test.go:152-161) installs the same type.

Entry point of every test: `f.run()` (:490) = `compileDirtyWikiDocument(f.t.Context(), f.req)`. The dirty-wiki compile publishes only through `replaceDirtyWikiProducts` (knowledge_compiler_wiring.go:448-484, PublishCompleted at :484), which the design excludes from M1-M6. codegraph: the direct callers of `replaceDirtyWikiProducts` are `writeForkDirtyWindow` (wiki_dirty_fork.go:249-268) and the wiki reconcile tests; none of the six member functions is a direct callee of `compileDirtyWikiDocument` (codegraph callees list, INFERRED for transitive reach).

Result: **no test in rc650_x6_test.go or rc650_x6_qdrant_integration_test.go reaches M1-M6.** Each test's assertion on `f.pub.calls` (for example :505, :513, :751, :787, :832, qdrant :217, :255, :284) counts dirty-wiki `Publish` calls, which are not in the U7 scope. Their publisher lacks the `txEnqueuer` role, but that matters only for member paths, so none of these tests is affected by the change as designed (INFERRED: the dirty-wiki path stays on `Publish`).

## 6. internal/ingestion/task/knowledge_compiler_wiki_reconcile_test.go (15 test functions) and preview_lab_test.go (8)

- knowledge_compiler_wiki_reconcile_test.go: fixture `dirtyWikiReconcileSetup` (:118-156) installs `dirtyWikiReconcilePublisher` (:155). Every test calls `replaceDirtyWikiProducts` (:224-238 etc. per the caller list) or `compileDirtyWikiDocument` (:239). Reach of M1-M6: **NO** (non-member dirty-wiki publish path). The publisher lacks the role, which does not matter on this path.
- preview_lab_test.go: only `TestExecute_DebugViaEntry_NoKnowledgeCompilePublish` (:327) installs a publisher (:330, FakeScheduler-type `fake`); it runs the debug executor and asserts no compile publish. Reach of M1-M6: NO (debug path does not reach runTask completion; INFERRED from the test name and the fact that no M-member is in its caller set). The other 7 tests in preview_lab_test.go (:31, :58, :101, :152, :288, :372, :403) install no publisher and do not reach M1-M6 (INFERRED).

## 7. internal/service/document/rc650_x7_test.go (15 test functions)

Fixture `wrapX7` (:260-279): publisher `pub *rc649Publisher` (:255, :263) installed by `SetScheduler(env.pub)` at :266. `rc649Publisher` implements `Publish` only (rc649_cleanup_test.go:190-196), so it lacks the `txEnqueuer` role. Its `events` are asserted through `wantEvents` (:339-343, `e.pub.events`). DB: `newReparseFixture` / `forkPatchFixture` (setup bodies not read; INFERRED: document and task tables on dao.DB); the scheduler is in-memory (no scheduler DB). Engines `R` and `C` are `x7Engine` fakes (:40).

Re-parse path note: `clearParseResults` (document_parse.go:539) → `deleteCompiledProducts` (:571) → `publishDocumentCleanup` (:578, body at :616-624 which calls `knowledge_compile.PublishDeleted`). So publishDocumentCleanup, a named M6 member, is also reached by the re-parse path that the design excludes (deleteCompiledProducts). Tests that reach it through `clearParseResults` or `Reset` are marked "M6 function via non-member caller".

| Test (file:line) | Reaches M1-M6? | (a) chain | (b) publisher / DB | (c) event assertion |
|---|---|---|---|---|
| TestRC650X7P72u_CompileGateSkipsTheCompiledPasses (:365) | M6 function only via the re-parse caller, conditional on non-empty variants (INFERRED: test asserts no event) | `env.clear(nil)` (:378) → clearParseResults → deleteCompiledProducts → publishDocumentCleanup (only if variants) | rc649Publisher (:266) / no scheduler DB | `env.wantEvents()` (:392) expects no events |
| TestRC650X7P74o_RouterSweepsFirst (:398) | YES, M6: `deleteDocumentFull` (document_crud.go:363) at :409 and :418 | deleteDocumentFull → router sweep, compile sweep; retry | rc649Publisher / no scheduler DB | `env.wantEvents()` (:416) then `env.wantEvents("doc-1/doc_deleted/tree,wiki")` (:421) |
| TestRC650X7P74p_CompileSweepFailureKeepsTheVariants (:430) | YES, M6: `deleteDocumentFull` at :441 and :450 | as above | rc649Publisher / no scheduler DB | `wantEvents()` (:445), `wantEvents("doc-1/doc_deleted/tree,wiki")` (:453) |
| TestRC650X7P74s_FinalSweepCoversTheCompileStore (:458) | YES, M6: `deleteDocumentFull` at :468 | as above | rc649Publisher / no scheduler DB | `wantEvents("doc-1/doc_deleted/tree,wiki")` (:478); order `slices.Equal(got, want)` (:472) |
| TestRC650X7P75o_ResetOrder (:524) | M6 function via re-parse caller: `Reset` (fork_document_update.go:430) → deleteCompiledProducts → publishDocumentCleanup | Reset, passes as recorded | rc649Publisher / no scheduler DB | `env.wantEvents("doc-1/doc_deleted/tree,wiki")` (:561) — a doc_deleted that comes from the re-parse path |
| TestRC650X7P76_ResetStopsAtAFailedCompiledPass (:567) | M6 function via re-parse caller (Reset / PATCH) | Reset/PATCH with a failing compiled delete (:582-584, :594) | rc649Publisher / no scheduler DB | no `wantEvents` call; asserts Reset error (:584), document state (:587, :600, :606), row (:597, :609) |
| TestRC650X7P76r_RefusedPurgeLeavesTheCompileStore (:616) | NO: the fence refuses the PATCH before any purge (:621-622); `engine or publish calls ... want none` (:624-625) | forkPatch refused | rc649Publisher / no scheduler DB | `env.wantEvents()` (:630): no events expected |
| TestRC650X7P76b_TwoResetsPublishOnce (:638) | M6 function via re-parse caller, two Reset passes (:643-646) | PATCH with two resets; one doc_deleted covers both | rc649Publisher / no scheduler DB | `env.wantEvents("doc-1/doc_deleted/tree,wiki")` (:648) |
| TestRC650X7P78f_RevertRestoresBothStores (:659) | YES, M5/M3: `BatchUpdateDocumentStatus` (:669) → status write → compile-store update fails → revertStatusToggle (document_dataset_update.go:228); the revert path is M5 | BatchUpdate → revert | rc649Publisher / no scheduler DB | no event assertion; asserts store updates order (:673) and status 1 (:677) |
| TestRC650X7P79u_RenameProbeStaysOnTheRouter (:688) | NO (checkRename only, :696, :700) | — | rc649Publisher installed (inherits from wrapX7) / no scheduler DB | none |
| TestRC650X7P710e_OneEngineKeepsTheSingleGate (:707) | NO member: `clearParseResults` (re-parse) with no compiled rows (no env.compiled call); asserts gate calls (:713-714) | clearParseResults, variants empty (INFERRED) | rc649Publisher / no scheduler DB | none on events |
| TestRC650X7P710p_OneStorePerPassOnASingleEngine (:720) | YES, M6: `deleteDocEngineData` (document_crud.go:630) at :743; YES, M3/M5: `BatchUpdateDocumentStatus` at :756 | clear (:730, re-parse), deleteDocEngineData (:743), toggles (:756) | rc649Publisher / no scheduler DB | none on events; asserts R.delete counts (:749), sweeps (:750), R.update counts (:760) |
| TestRC650X7P711t_ToggleReportsAFailedStoreSet (:768) | YES, M3/M5 in subtest "revert" (:796-807, store restore fails after the status write); subtest "forward" (:782-793) fails before any status write, so publish/revert NOT reached (INFERRED) | BatchUpdateDocumentStatus (:776) | rc649Publisher / no scheduler DB | none on events; asserts updates (:789-790) and status (:793, :807) |
| TestRC650X7P711_StoreSetFailsBeforeBump1 (:815) | YES in subtest "deleteDocEngineData" (:832-846, M6 at :837); subtest "clearParseResults" (:816-831) re-parse only | as stated | rc649Publisher / no scheduler DB | none on events; asserts no calls before the store set (:828-829, :841-842) |
| TestRC650X7P714c_NonComparableHandles (:849) | NO (sameEngine, documentRowStores only) | — | rc649Publisher installed by wrapX7 only in subtests using newX7Env: subtests use newX7Env (:868, :881), no scheduler DB | none |


## 8. internal/service/document/rc649_cleanup_test.go (12 test functions)

Fixture `rc649Setup` (:251-263): `env.pub` is `*rc649Publisher` (:190-203, `Publish` only, records `docID/eventType/variants` into `env.pub.events` and the shared `env.log`), installed by `SetScheduler(env.pub)` at :261. Task and document tables: the `rc649Setup` fixture DB (setup body not read; INFERRED: the test DB on dao.DB). No scheduler DB. `env.clear` (:274-276) calls `clearParseResults` with a nil reparse (non-member entry). `TestRC649R7` and `TestRC649F1*` call `deleteDocEngineData` / `deleteDocumentFull` directly.

| Test (file:line) | Reaches M1-M6? | (a) chain | (b) publisher / DB | (c) event assertion |
|---|---|---|---|---|
| TestRC649R8dCleanupOrder (:301) | M6 fn via NON-member re-parse caller: clearParseResults → deleteCompiledProducts → publishDocumentCleanup (document_parse.go:578) | `env.clear` (:320) | rc649Publisher (:261) / no scheduler DB | ordered log `*env.log` vs `want` incl. "publish doc_deleted" (:322-338) |
| TestRC649R1bSourceOnlyDocumentLosesItsChunks (:348) | re-parse path; publishDocumentCleanup NOT reached (no variants, INFERRED from the test's own no-publish assertion) | `env.clear` (:350) | rc649Publisher / no scheduler DB | `len(env.pub.events) != 0 \|\| slices.Contains(*env.log, "publish doc_deleted")` → "want none and no publish" (:353-354) |
| TestRC649R3CompiledDeleteFailureAfterPublishThenRetry (:361) | M6 fn via re-parse caller (publish happens, then delete fails; retry publishes again) | `env.clear` (:370, :378) | rc649Publisher / no scheduler DB | `slices.Equal(env.pub.events, []string{"doc-1/doc_deleted/tree"})` (:374); two events after retry (:381) |
| TestRC649R5CompiledVerifyFails (:388) | re-parse path (verify fails after the cleanup); M6 fn reached INFERRED (compiled rows present) | `env.clear` (:391) | rc649Publisher / no scheduler DB | none on events; asserts ROWS-REMAIN error (:393) |
| TestRC649R8cFirstBumpFailureChangesNothing (:401) | re-parse path; first bump fails before publish (INFERRED: publish not reached) | `env.clear` (:405) | rc649Publisher / no scheduler DB | none on events; asserts error (:406) |
| TestRC649R8fFinalBumpFailure (:419) | M6 fn via re-parse caller (events enqueued before the final bump fails) | `env.clear` (:430, :441) | rc649Publisher / no scheduler DB | `len(env.pub.events) == 0` → "doc_deleted enqueued" (:433-435) |
| TestRC649R8iSourceVerify (:452) | re-parse path; subtests "i one pass skipped" (:453-462) and "ii every pass" (:463-471); M6 fn INFERRED | `env.clear` (:456, :466) | rc649Publisher / no scheduler DB | none on events; asserts errors and order (:457, :468) |
| TestRC649R9LegacyRowsDeletedWithoutEvent (:480) | re-parse path; publishDocumentCleanup NOT reached for legacy-only variants (INFERRED from the no-event assertion) | `env.clear` (:482) | rc649Publisher / no scheduler DB | `len(env.pub.events) != 0` → "want none and no event" (:485-486) |
| TestRC649R7DocumentDeleteKeepsItsDocIDDelete (:492) | YES, M6: `deleteDocEngineData` (document_crud.go:630) at :496; publishDocumentCleanup at :663 | deleteDocEngineData → engine delete → publish | rc649Publisher (set in rc649Setup :261) / no scheduler DB | ordered log includes "publish doc_deleted" (:499-502) |
| TestRC649F1aDocumentDeleteOrder (:573) | YES, M6: `deleteDocumentFull` (document_crud.go:363) at :581 | deleteDocumentFull | rc649Publisher (via rc649DocDeleteSetup :551-572) / no scheduler DB | `slices.Equal(env.pub.events, []string{"doc-1/doc_deleted/tree,wiki"})` (:596) |
| TestRC649F1bDocumentDeleteFailureStates (:613) | YES, M6: `deleteDocumentFull` at :618 (sweep), :629 (publish subtest: failed doc_deleted is a Warn), :645 (bump 1), :678 (table rows) | deleteDocumentFull | rc649Publisher / no scheduler DB | subtest "v publish": deleteDocumentFull returns nil (:629-630); table subtests: `len(env.pub.events) != 1` → "want doc_deleted attempted once and no metadata delete" (:683-684) |
| TestRC649F1dFenceRunsDetachedAfterTheSweep (:699) | YES, M6: `deleteDocEngineData` at :712 | deleteDocEngineData with a detached fence | rc649Publisher / no scheduler DB | `len(env.pub.events) != 1` → "want %q and one event" (:716-717) |

## 9. Remaining listed integration and fixture files

| Test (file:line) | Reaches M1-M6? | (a) chain | (b) publisher / DB | (c) event assertion |
|---|---|---|---|---|
| TestRC649R1CleanupOnTheUpstreamChunkStore (service/document/rc649_cleanup_qdrant_integration_test.go:83) | re-parse path: `svc.clearParseResults` (:143) → publishDocumentCleanup (M6 fn, non-member caller) | clearParseResults | rc649Publisher `pub` (fixture :61-71, `SetScheduler` at :70) / no scheduler DB; Qdrant store | `slices.Equal(pub.events, []string{"doc-1/doc_deleted/tree,wiki"})` (:152-153) |
| TestRC649R2CleanupOnTheBoundedEngine (:163) | re-parse path (:235) → publishDocumentCleanup (M6 fn) | clearParseResults | rc649Publisher `pub` / no scheduler DB | `slices.Equal(pub.events, []string{"doc-1/doc_deleted/tree"})` (:244-245) |
| TestRC649R8bCleanupWaitsForTheHeldProductWrite (service/document/rc649_bump_lock_mysql_integration_test.go:26) | re-parse path (:64) → publishDocumentCleanup (M6 fn; INFERRED: variants present) | clearParseResults | `&rc649Publisher{log: log}` (:44-45) / no scheduler DB; MySQL task tables | no event assertion; asserts the cleanup waited and made no store/publish calls while held (:78-79), rows left (:85-86) |
| TestRC649F1cDocumentDeleteFenceOnTheRealConsumer (service/document/rc649_delete_fence_integration_test.go:44) | YES, M6: `deleteDocumentFull` at :213 → deleteDocEngineData → publishDocumentCleanup → PublishDeleted; also `PublishCompleted` direct at :203, :225 (test-side, not members) | deleteDocumentFull | REAL `mysqlScheduler` via `InitializePublisher(db, nil)` (:73-74), SAME MySQL `db` as the service (:58, :74) | no direct event assertion; drains backlog (:147), asserts rows gone (:174-181), dirty row revision 5 (:221), bumps 2 (:217) |
| TestRC649N1bClearParseResultsSucceedsWhenOnlyNotifyFails (service/document/rc649_notify_test.go:34) | re-parse path → publishDocumentCleanup (M6 fn) → PublishDeleted → real scheduler | clearParseResults | REAL `mysqlScheduler` via `InitializePublisher(schedDB, queue)` (:67); scheduling DB is a separate sqlite DB (:31 comment); task DB separate | backlog row asserted: `queue.calls != 1 \|\| len(backlog) != 1 \|\| backlog[0].EventType != EventTypeDeleted` → fixture check (:84-86); clear returns nil (:88) |
| TestRetryDatasetCompilationGateAndRearm (service/dataset/compilation_retry_test.go:16) | NO (dataset compile re-arm; no M1-M6 caller) | RetryDatasetCompilation (:44-62) | REAL `mysqlScheduler` via `InitializePublisher(db, nil)` (:20) / same db | none on events; state and attempts (:48, :57, :65) |
| TestRC649O9PublishDuringTheClaimWindowOnMySQL, TestRC649O4..., TestRC649O10... (knowledge_compile/rc649_order_mysql_integration_test.go:49, :113, :177) | NO for all three | direct backlog writes and scheduler `Publish` only; no runTask or document path | `s` is a scheduler instance, not installed globally (INFERRED: no SetScheduler in this file) / MySQL | ordering assertions (:92, :96, :171) |

**Premise check, rc649_order_mysql_integration_test.go:157.** The line does not reach M1-M6. It is `appendQueueEntries(holder, ..., []entity.KnowledgeCompileEntry{{DocID: "d1", EventType: string(EventTypeCompleted), ...}})` (:157-158), a direct write of backlog rows through the table helper `appendQueueEntries` (knowledge_compile/scheduler.go:237), which does not call `Publish`. The test is in package `knowledge_compile`, so it does not call the cause paths at all. Result: **REFUTED** (no member reached).

## 10. internal/service/document/rc653_u5_status_test.go (5 test functions, all reach M3/M4/M5)

Fixture `installRC653Publisher` (:62-69): `rc653Publisher` embeds `*FakeScheduler` and overrides `Publish` (:47-60) with a `fail` flag, an attempts log and an `appended` log. Installed by `SetScheduler(p)` at :66. DB: `seedVisionStatusDoc` (task and document on dao.DB); no scheduler DB.

Entry paths: batch toggle → `BatchUpdateDocumentStatus` (document_dataset_update.go:41) → `revertStatusToggle` (M5, :134/:144/:165) → `publishRevertedStatus` (M5, :239/:264 → :283). Single toggle → `updateDocumentStatusOnly` (document_parse.go:1165) → `revertStatusToggle` (:1182/:1189) → M5. The status-event publish on success is M3/M4 (`publishKnowledgeCompileStatusChange`, knowledge_compile_status.go:37, called at :177 and :1196).

| Test (file:line) | Reaches M1-M6? | (a) chain | (b) publisher / DB | (c) event assertion |
|---|---|---|---|---|
| TestRC653S10_RevertPublishesCorrectiveEvent (:155) | YES, M5 (`revertStatusToggle`, `publishRevertedStatus`) in text/vision/concurrent/nil-engine subtests; M3/M4 on the toggle's own status write (INFERRED for the success path before the revert) | rc653Toggle (:99-125) → batch or single → revert | rc653Publisher installed at :160, :171, :185, :202 / no scheduler DB | `rc653WantOne` (:167, :178): exactly one append of the restored type with nil variants and task types (:129-140, quoting `if len(p.appended) != 1 \|\| len(p.attempts) != 1`); `rc653WantNone` (:197, :208) on concurrent and nil-engine cases |
| TestRC653S10c_EngineFailsAfterCommit (:227) | YES, M5 | rc653Toggle → revert with `rc653FailAllEngine` | rc653Publisher (:232) / no scheduler DB | `rc653WantOne(t, p, d.restored)` (:239) |
| TestRC653S10d_RestoreFailsToo (:248) | YES, M5 | text write and restore both fail; publish still runs | rc653Publisher (:253) | `strings.Contains(text, "text availability restore failed")` (:257); `rc653WantOne(t, p, d.restored)` (:260) |
| TestRC653S10f_StatusRestoreFails (:281) | YES, M5 (SQL restore fails: `DROP TABLE document` in `rc653DropEngine`, :268-277) | rc653Toggle → revert → SQL restore error | rc653Publisher (:286) | `strings.Contains(text, "status restore failed")` (:290); `rc653WantOne(t, p, d.wasNew)` (:293) |
| TestRC653S10g_PublishFailsToo (:302) | YES, M5 with the publisher failing (`installRC653Publisher(t, true)`, :307) | as S10f, plus a publish failure | rc653Publisher with fail=true (:307) / no scheduler DB | `len(p.attempts) != 1 \|\| len(p.appended) != 0` → "want exactly one failed attempt" (:320-322); warning message `document mutation: failed to publish knowledge compile status change` naming doc-1 (:324-330) |

U7 effect (INFERRED from design B3, B2): the toggle and revert move the status event into their transaction via `EnqueueTx`. `rc653Publisher` embeds `FakeScheduler`, so the promoted `EnqueueTx` would bypass its `Publish` override: the `fail` flag, the `attempts` and `appended` logs and the warning at :324 would no longer be produced by the same path. All five S10 tests assert through those fields.


## 11. Other test files that reach M1-M6 (depth-1 callers of the chain functions, outside the 17 listed files)

No file in this list calls SetScheduler or InitializePublisher (the repo-wide grep finds installs only in the 17 listed files plus publisher_init_test.go, see section 12). Their publisher is therefore the package default (nil, INFERRED from the Cleanup-restore pattern), under which design B2 makes `EnqueueTx` a no-op. They are not broken by the role requirement, but any event assertion in them would be lost. Reach is the depth-1 caller only; a run that reaches M1/M2 only on success is marked "success path".

| File | Tests (line, chain entry) | Reach |
|---|---|---|
| internal/service/document/document_test.go | TestDeleteDocumentFull_Basic (:934), _KeepsDocumentWhenChunkDeletionFails (:1001), _DeletesTaskBeforePurgingState (:978), _NotFound (:1162), _CleansUpFile2Document (:1190), _SharedFilePreserved (:1243), _KeepsDocumentWhenMetadataDeletionFails (:6377) — deleteDocumentFull | M6 |
| same | TestRemoveDocumentKeepFileDeletesTaskBeforePurgingState (:1020), _CleansUpEngineData (:6223), _PreservesFileRecord (:6298), _KeepsRowOnEngineFailure (:6326), _KeepsRowOnMetadataFailure (:6353), _RetriesEngineFailure (:6404) — RemoveDocumentKeepFile | M6 |
| same | TestDocumentCleanupRejectsActiveTask (:1113, :1117, :1122), TestDocumentCleanupRecordsCallerSpecificTaskCancellationReason (:1042, :1049, :1056) — deleteDocumentFull / RemoveDocumentKeepFile / clearDocumentParseResults | M6 (the clear call is re-parse only) |
| same | TestDeleteDocument_DeligatesToFullCleanup (:2802), TestDeleteDocumentFenceRefusalKeepsTheDocument (:6076) — DeleteDocument | M6 |
| same | TestDeleteDocuments_ByIDs (:1766), _DeleteAll (:1736), _WrongDataset (:1794), _NotAccessible (:1810), _EmptyIDs (:1826), _Deduplicate (:1847) — DeleteDocuments → deleteDocuments → deleteDocumentFull | M6 |
| same | TestFileDeleteRemovesLinkedDocument (:5784), TestFileDeleteRefusesALiveForkRunBeforeTheSourceGoes (:5867), TestFileAndFolderDeleteRemoveForkDocumentsUnderOneGuard (:5975), TestFileDeleteFenceRefusalKeepsTheObjectThenTheRetryConverges (:6133, :6153) — DeleteFiles → DocRemover (interface, INFERRED) → RemoveDocumentKeepFile | M6 (interface path, INFERRED) |
| same | TestClearDocumentParseResults* (:3796, :3838, :3871, :3894, :4020, :4023, :4056, :4099, :4149) — clearDocumentParseResults | re-parse path only (M6 fn if variants) |
| same | TestDocumentStatusToggle* via BatchUpdateDocumentStatus (none of these file-level names install a publisher): document_vision_status_test.go :100, :134, :175, :203, :210, :239, :322, :353, :395, :418, :453, :470, :479; document_toc_status_test.go :75; forkmode_off_test.go :180 | M3/M4/M5 (the revert path only in the failure cases) |
| internal/service/document/document_vision_status_test.go | TestUpdateDocumentStatusOnly (:261, :283, :295), TestDocumentStatusToggleRestoresOnTextFailure (:501), TestDocumentStatusToggleRevertSurvivesACancelledRequest (:363) — updateDocumentStatusOnly | M3/M4/M5 |
| internal/service/document/document_dataset_update_test.go | TestBatchUpdateDocumentStatusReturnsPermissionErrorWhenAllDenied (:502) | NO (denied before the write; INFERRED) |
| internal/service/document/fork_bounded_engine_test.go | TestDeleteDocumentFullOnTheBoundedEngine (:75), TestRemoveDocumentKeepFileOnTheBoundedEngine (:91) — M6; TestClearParseResultsOnTheBoundedEngine (:114) re-parse | M6 / re-parse |
| internal/service/document/fork_reset_test.go | TestClearParseResultsStopsWithALostLease (:491) — re-parse | re-parse only |
| internal/service/document/rc650_x7_qdrant_integration_test.go | TestRC650X7P72d_NoCompileStoreIsCreated (:542), TestRC650X7P73_DeleteClearsBothStores (:586) — deleteDocumentFull; TestRC650X7P74_RemoveKeepFileClearsBothStores (:610) — RemoveDocumentKeepFile | M6 |
| internal/service/document/reparse_rc65_test.go | TestReparseClearOfAnActiveOrSettlingTask (:41) — clearDocumentParseResults | re-parse only |
| internal/service/document/linked_file_repair_owner_gone_test.go | TestRepairLinkedFilesReleasesAnOwnerGoneFile (:124) — DeleteDocuments | M6 |
| internal/service/file/file_delete_test.go | TestDeleteFilesAuthorizesEveryDescendantBeforeDeleting (:147) — DeleteFiles; the file-service fake DocRemover is INFERRED | M6 only if the real DocRemover is used (INFERRED: no) |
| internal/service/document/forkmode_off_test.go | TestFileAndFolderDeleteOffForkModeTakeNoLease (:252) — DeleteFiles | M6 (fork mode off) |
| internal/service/file/file_object_mysql_integration_test.go | TestMoveIntoAFolderDuringItsDeleteOnMySQL (:430) — DeleteFiles | INFERRED M6 |
| internal/service/ingestion_task_gate_test.go | TestGateCompletesAtTheRunsGeneration (:132), TestGateRefusesANonRunningTask (:207), TestGateRefusesAnotherGenerationOrNoDataset (:171), TestGateLeavesATerminalTask (:189), TestGateWithoutTheTaskRow (:224), TestGateToleratesANilDatabase (:233), TestGateLockOrder (:257) — MarkCompletedIfGeneration | M1 |
| internal/service/ingestion_task_service_test.go | TestIngestionTaskServiceMarkCompletedUpdatesTaskStatus (:674), _RejectsNonRunningTask (:652), _ReturnsTaskIDInTransitionError (:739), _IdempotentOnAlreadyTerminal (:1950) — MarkCompleted | M2 |
| internal/ingestion/task/pipeline_e2e_test.go | TestPipelineE2E_PipelineExecutor (:322) — MarkCompleted | M2 |
| internal/ingestion/service/complete_task_not_found_test.go | TestCompleteTaskRetriesThenReturnsNotFound (:51) — completeTask (no stamp) | M2 (task missing; INFERRED no write) |
| internal/ingestion/service/nil_database_guard_test.go | TestRunTaskToleratesNilDatabase (:51), TestRunTaskToleratesNilDatabaseWithAStamp (:67) — runTask | M1/M2 only on success path |
| internal/ingestion/service/redelivery_counter_test.go | TestRunTask_RedeliveryAfterIncompleteRunCountsOnce (:130), TestRunTask_RedeliveryOfCompletedTaskCountsOnce (:99, :103) — runTask | success path only |
| internal/ingestion/service/fork_document_test.go | TestLostForkLeaseLeavesTheTaskForRedelivery (:350) — runTask | NO (lease lost, INFERRED) |
| internal/ingestion/service/execute_task_test.go | TestExecuteTask_RunsDocumentTask (:119), TestExecuteTask_CancelBeforePipeline (:172) — executeTask | M2 on success only (:119 INFERRED) |
| internal/ingestion/service/execute_task_ack_test.go | TestExecuteTask_AcksMessageOnCompletion (:110), _AcksMessageOnFailure (:144), _AcksMessageOnContextCancel (:183), _HeartbeatsInProgressDuringLongTask (:220), _ReleasesTaskFromCurrentTasks (:302) — executeTask | success path only |
| internal/ingestion/service/ingestor_lifecycle_test.go | TestExecuteTask_MarkFailedAfterCtxCancelAcks (:380) — executeTask | NO (cancel path, INFERRED) |
| internal/ingestion/service/real_consumer_pipeline_test.go | TestRealConsumer_PipelineMessageRoutesToExecuteTask (:113) — executeTask | success path only (INFERRED) |
| internal/ingestion/service/handle_and_execute_test.go | TestHandleAndExecute_* (17 functions at :113, :134, :152, :169, :189, :218, :246, :285, :335, :377, :408, :462, :496, :517, :553, :655) — handleAndExecute | success path only (INFERRED per test) |
| internal/ingestion/service/queue_identity_test.go | TestHandleAndExecute_EventSubjectComesFromMessage (:78), _EmptySubjectPreservesRootContext (:128), _PipelineContextCarriesMessageSubject (:108), _TerminalEventCarriesMessageSubject (:167), _CancelPathEventCarriesMessageSubject (:214) — handleAndExecute | success path only (INFERRED) |
| internal/ingestion/service/fork_admission_test.go | TestForkDeliveryLeasesBeforeTheTaskRuns (:58), TestForkBatchReparseKeepsAQueuedDeliveryWaiting (:317) — handleAndExecute | success path only (INFERRED) |
| internal/ingestion/service/fork_document_test.go | TestForkRunLeaseDispositions (:278), TestForkRunLeaseHeldForTheRunAndReleased (:516) — handleAndExecute | success path only (INFERRED) |
| internal/ingestion/service/fork_enrichment_test.go | TestForkParseQueuesAndPublishesTheEnrichmentRow (:126), TestForkParseSkipsADisabledDocument (:161), TestForkParseWhoseCompletionFailsLeavesTheRowUnpublished (:182) — handleAndExecute | success path only (INFERRED) |
| internal/ingestion/service/fork_enrichment_marker_test.go | TestEnrichmentMarkerBeforeTheParseConfigRead (:70), TestEnrichmentMarkerSurvivesTheRerunPurge (:98, :113) — handleAndExecute | success path only (INFERRED) |
| internal/ingestion/service/fork_vision_generation_test.go | TestForkParseStampsTheEnrichmentRowWithTheRunsVisionGeneration (:28) — handleAndExecute | M1 on success (INFERRED) |
| internal/ingestion/service/fork_purge_open_test.go | TestParseAfterAFailedPurgeLeavesNothingToSweep (:379) — handleAndExecute | INFERRED NO (failed purge) |
| internal/ingestion/service/fork_redelivery_test.go | TestForkRunWithNoParseTaskFailsLikeTheFork (:353) — handleAndExecute | NO (no parse task, INFERRED) |
| internal/ingestion/service/fork_run_lease_context_test.go | TestLostRunLeaseCancelsTheRunningAttempt (:197) — handleAndExecute | NO (lease lost, INFERRED) |
| internal/ingestion/service/execute_memory_task_panic_test.go | TestHandleAndExecute_SurvivesMemoryPanicAndKeepsServing (:87, :90) — handleAndExecute | NO (panic, INFERRED) |

Files that reach no member through their own calls and are excluded here: internal/engine/opengauss/integration_test.go:268 and internal/engine/qdrant/docengine_test.go:862 (they call the DocEngine interface method `DeleteDocument`, which is not a member); internal/handler/document_test.go (all DeleteDocument/DeleteDocuments entries, :672-1155, use `fakeDocumentService`, so no service code runs). internal/service/document/publisher_init_test.go is covered in section 12.

## 12. Publisher installs outside the listed set and confirmations

- internal/service/document/publisher_init_test.go:19 `TestNewDocumentServiceInstallsNoPublisher` — calls `SetScheduler(nil)` (:22) and asserts `DefaultPublisher()` is nil (:32). Reach of M1-M6: NO (constructor test). Installs no publisher.
- Production installs: cmd/ragflow_server.go:616 `knowledge_compile.InitializePublisher(dao.DB, ...)`; ingestion/knowledge_compile/service.go:127 (InitializePublisher body) and :163 (Provision). Every server mode installs one (design B2), so the nil branch is test-only.

Named-test confirmations (each verified by reading the file and the chain above):

| Named test | Exists at | Reaches | Verdict |
|---|---|---|---|
| TestRC650X10P105_PublishFailureIsLoggedNotRetried | internal/ingestion/service/rc650_x10_test.go:51 | M2 via runTask :1114 → completeOrSettle :1264; the publish is publishPendingCompileEvent (:1138, :1704), not M1-M6 | CONFIRMED (M2) |
| TestRC649R7DocumentDeleteKeepsItsDocIDDelete | internal/service/document/rc649_cleanup_test.go:492 | M6 `deleteDocEngineData` at :496 | CONFIRMED (M6) |
| TestRC649F1dFenceRunsDetachedAfterTheSweep | internal/service/document/rc649_cleanup_test.go:699 | M6 `deleteDocEngineData` at :712 | CONFIRMED (M6) |
| TestRC649F1cDocumentDeleteFenceOnTheRealConsumer | internal/service/document/rc649_delete_fence_integration_test.go:44 | M6 `deleteDocumentFull` at :213 (real mysqlScheduler, same MySQL DB, :58, :74) | CONFIRMED (M6) |
| S10 | the S10 test is TestRC653S10_RevertPublishesCorrectiveEvent (internal/service/document/rc653_u5_status_test.go:155) | M5 | CONFIRMED (name found) |
| S10c | TestRC653S10c_EngineFailsAfterCommit (:227) | M5 | CONFIRMED |
| S10d | TestRC653S10d_RestoreFailsToo (:248) | M5 | CONFIRMED |
| S10e | no function (grep for `S10e` and `S10b` in the file finds nothing) | — | NOT FOUND |
| S10f | TestRC653S10f_StatusRestoreFails (:281) | M5 | CONFIRMED |
| S10g | TestRC653S10g_PublishFailsToo (:302) | M5 | CONFIRMED |
| G1-G4 | no labelled tests. `G[1-4]` appears only in docs/develop/audits/rc649_u7_design_20261214.md:439, :484 ("G1, G4 cells", "G1-G4's recording publisher"). The labels are not defined in internal/ingestion/service/fork_done_gate_test.go or anywhere else. | — | NOT FOUND (cannot map; the candidates are the subtests of TestStampedRunRecordsThePersistedStatus, TestRunSlotsAreEmptyAfterEveryEnd, TestStoppingRunSettlesStoppedAndIsSwept, INFERRED only) |
| N1b | TestRC649N1bClearParseResultsSucceedsWhenOnlyNotifyFails (internal/service/document/rc649_notify_test.go:34) | M6 function publishDocumentCleanup, via the re-parse caller clearParseResults → deleteCompiledProducts (document_parse.go:539, :571, :578), not via M6 `deleteDocumentFull` or `deleteDocEngineData` | CONFIRMED as reaching the M6-named function, but only through the path the design excludes |
| rc649_order_mysql_integration_test.go:157 | internal/ingestion/knowledge_compile/rc649_order_mysql_integration_test.go:157 is `appendQueueEntries(...)` (a direct backlog write, scheduler.go:237), not a member call | — | REFUTED (reaches no M1-M6) |

## 13. Tests in the listed files that do NOT reach M1-M6 (names only)

- internal/ingestion/service/rc650_x5_test.go: TestRC650X5P59_SlotAndRecord, TestRC650X5P511_ClearSiteInventory
- internal/ingestion/service/run_task_test.go: TestRunTask_ContextCancelledBeforeCheckpoint, TestRunTask_RunDocumentTaskFailureMarksFailed, TestRunTask_PipelineCancelledMarksStopped, TestRunTask_ComponentTimeoutMarksFailed
- internal/ingestion/service/fork_done_gate_test.go: none
- internal/ingestion/service/rc650_x10_test.go: none
- internal/ingestion/task/rc650_x6_test.go (all 28; M1-M6 not reached, the dirty-wiki publish is out of scope): TestRC650X6P1_ForkLoaderSelectionReachesTheCompile, TestRC650X6P3_NonForkDocumentTakesNoLease, TestRC650X6P3w_ForkParamsAndInputsFollowTheBinding, TestRC650X6P4_RevisionBumpedDuringTheCompileWritesNothing, TestRC650X6P5_LeaseHeldAtThePreCheckSpendsNoCompile, TestRC650X6P6_LeaseTakenDuringTheCompileRefusesTheWrite, TestRC650X6P7_SourcesChangedDuringTheCompileAreRefused, TestRC650X6P7b_RowRemovedAtTheWindowIsRefused, TestRC650X6P7c_ContentChangedAtTheWindowIsRefused, TestRC650X6P7d_OrderSwappedAtTheWindowIsRefused, TestRC650X6P7e_LeaseContextCancelledDuringTheReloadFails, TestRC650X6P7f_NoLeaseIsHeldWhileTheCompileRuns, TestRC650X6P8_LeaseIsHeldThroughThePublish, TestRC650X6P9_WindowDeadlineAndLeaseContextBoundTheWrite, TestRC650X6P10a_UnboundForkDocumentDeletesUnderTheLease, TestRC650X6P10b_DisabledForkDocumentDeletesUnderTheLease, TestRC650X6P10c_BindingGainedAtTheWindowIsRefused, TestRC650X6P11a_StateReplacedAfterTheCompileReadItIsRefused, TestRC650X6P11b_StateReplacedAtTheWindowIsRefused, TestRC650X6P11e_DecoderReadsTheBaseHash, TestRC650X6P12_DocumentDeletedAtTheWindowWritesNothing, TestRC650X6P15_LLMChangedAtTheWindowIsRefused, TestRC650X6P16_DocumentMovedAtTheWindowIsDeletedUnderTheLease, TestRC650X6P17_StatusChangedAtTheWindowIsRefused, TestRC650X6P18_EmbeddingModelChangedAtTheWindowIsRefused, TestRC650X6P11f_StateStoredAfterAnAbsentReadIsRefused, TestRC650X6P11g_StateDeletedAtTheWindowIsRefused, TestRC650X6P11h_SecondTemplateStateChangedAtTheWindowIsRefused
- internal/ingestion/task/rc650_x6_qdrant_integration_test.go (both): TestRC650X6P1q_DirtyCompileOfAForkDocumentOnQdrant, TestRC650X6P2q_AllSourcesOffDeletesTheProductsOnTheCompileStore
- internal/ingestion/task/knowledge_compiler_wiki_reconcile_test.go (all 15): TestDirtyWikiStoredSourceTextReachesMAPRequest, TestDirtyWikiRetryRemovesOrphanSectionsAfterPartialDelete, TestDirtyWikiRecreatedParentReplacesOnlyOldSections, TestDirtyWikiIncompleteProductSearchFailsClosed, TestDirtyWikiFullReplaceClearsCompleteProductsAndActiveState, TestDirtyWikiReconcilesCompleteTemplatePlans, TestDirtyWikiEmptyPlanRetractsProducts, TestDirtyWikiSharedSlugRemainsInOtherTemplate, TestDirtyWikiNoChangePublishesPendingCompletion, TestDirtyWikiReconciliationFailsClosedBeforeWrites, TestDirtyWikiBarePlanSlugUsesStoredPageIdentity, TestDirtyWikiBareRegeneratedPageRetractsOldSections, TestDirtyWikiRetriesCompletionAfterProductDeletion, TestDirtyWikiSerializesRevisionDuringProductReconciliation, TestDirtyWikiPublishesAfterReleasingReconciliationLock
- internal/ingestion/task/preview_lab_test.go (all 8): TestNewDebugTaskContext_InjectsDebugID, TestExecute_DebugViaEntry, TestExecute_DebugViaEntryPurgesRunState, TestInjectDebugPageCap, TestInjectDebugChunkCap, TestExecute_DebugViaEntry_NoKnowledgeCompilePublish, TestWarnUnknownComponentParamsDetectsUnknownCPNFromEnvelope, TestBuildDebugResultDSL_Envelope
- internal/service/document/rc650_x7_test.go: TestRC650X7P76r_RefusedPurgeLeavesTheCompileStore, TestRC650X7P79u_RenameProbeStaysOnTheRouter, TestRC650X7P714c_NonComparableHandles; re-parse path only, M6 function not reached (INFERRED): TestRC650X7P72u_CompileGateSkipsTheCompiledPasses, TestRC650X7P710e_OneEngineKeepsTheSingleGate
- internal/service/document/rc653_u5_status_test.go: none
- internal/service/document/rc649_cleanup_qdrant_integration_test.go: none
- internal/service/document/rc649_bump_lock_mysql_integration_test.go: none (re-parse reach, INFERRED)
- internal/service/document/rc649_cleanup_test.go: re-parse path only, M6 function not reached (INFERRED): TestRC649R1bSourceOnlyDocumentLosesItsChunks, TestRC649R8cFirstBumpFailureChangesNothing, TestRC649R9LegacyRowsDeletedWithoutEvent
- internal/service/dataset/compilation_retry_test.go: TestRetryDatasetCompilationGateAndRearm
- internal/service/document/rc649_delete_fence_integration_test.go: none
- internal/service/document/rc649_notify_test.go: none
- internal/ingestion/knowledge_compile/rc649_order_mysql_integration_test.go (not in the list; checked for line 157): TestRC649O4FoldPositionsBelowZeroOnMySQL, TestRC649O9PublishDuringTheClaimWindowOnMySQL, TestRC649O10LeftoverDatasetNotStarvedOnMySQL → use exact name TestRC649O10LeftoverDatasetNotStarvedOnMySQL

## 14. Method, completeness and blind spots

- Direct callers: `codegraph callers <member>` (exact file:line), and `codegraph callers --limit 500` for the chain functions (runTask, completeTask, completeOrSettle, handleAndExecute, executeTask, BatchUpdateDocumentStatus, DeleteDocument(s), DeleteFiles, clearDocumentParseResults, clearParseResults, deleteCompiledProducts, Reset) in the scratch script (outside the repo).
- Enumeration over all `*_test.go` for publisher installs: `grep -rln --include=*_test.go -E 'SetScheduler\(|InitializePublisher\('` (17 listed files + publisher_init_test.go).
- Name-based transitive BFS was run and rejected as evidence: generic names (Run, Invoke, Stream) collide across packages and produced about 1,100 false hits.
- Blind spots: (1) codegraph does not resolve callbacks, method values or interface dispatch. The DocRemover path (file/file_delete.go → RemoveDocumentKeepFile) is the known case; the file-service tests are marked INFERRED. (2) The `handleAndExecute` / `executeTask` / `runTask` entries reach M1/M2 only on the success branch; per-test success was INFERRED for tests not read. (3) Serena `find_referencing_symbols` was not run in this pass; it should be run for the interface-dispatch and method-value sites before the U7 implementation.

## 15. Risks for the U7 implementation (from the reach map)

1. Tests whose publisher is `rc649Publisher` or `dirtyWikiReconcilePublisher` (no `Publish`-only role) and that reach M1-M6 will fail the cause write under design B2: rc650_x7_test.go (wrapX7, every M6/M3-M5 test), rc649_cleanup_test.go (setup at :261), rc649_cleanup_qdrant_integration_test.go (:70), rc649_bump_lock_mysql_integration_test.go (:44), rc649_notify_test.go (real scheduler, so OK).
2. Tests whose publisher embeds FakeScheduler and overrides Publish will see the promoted EnqueueTx bypass the override (INFERRED from the design text): x5Publisher (rc650_x5_test.go:53, P55 :193 and P59 D11 :354), failingPublisher (rc650_x10_test.go:25, P105 :88, :91, :97), rc653Publisher (rc653_u5_status_test.go:39, all S10 tests, S10g :320-330).
3. `publishDocumentCleanup` (document_parse.go:616) is an M6 name but is also reached by the re-parse path `deleteCompiledProducts` (:571-578) through clearParseResults (:539) and Reset (fork_document_update.go:430). Design A2 keeps `deleteCompiledProducts` as a non-member that publishes first and returns the error (a Publish-based path). If the shared helper is rewritten to EnqueueTx for M6 (design B4 changes the M6 event path), the re-parse callers would need the Publish form. Decision needed: keep two helpers, or keep the shared one on Publish. Affected tests: rc650_x7 P75o, P76, P76b; rc649_cleanup R8d, R3, R8f, R8i, R5; rc649_cleanup_qdrant R1, R2; rc649_notify N1b. This needs a decision.
4. Real-scheduler tests (rc649_delete_fence F1c, rc649_notify N1b, compilation_retry) depend on the mysqlScheduler gaining the role; they are the only ones that exercise the real tx.
5. The DONE event moves from publishPendingCompileEvent (ingestion_service.go:1138, :1704, design A1 table: 'published after the commit today') into the MarkCompleted transaction (design A1/B1). Read from the design table, not run. TestRC650X10P105's warning and attempt assertions (:88, :97) follow that path.

