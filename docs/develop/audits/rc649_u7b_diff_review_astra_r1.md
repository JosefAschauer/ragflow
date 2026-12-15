# RC-649 U7b diff review, astra round 1

Reviewer: codex gpt-6-astra (profile: default; Codex 0.177.4, read-only, exit 0; tracked files unchanged, see the last section), plus an independent in-model trace that checked each claim against the code. Codex reported no defects; F1 and F2 come from the in-model trace.
Scope: `/home/jo/rf/ragflow_go-u7`, `git diff 9fbe41cb2f..3231e9398e` (U7b, 16 files, +1298 -114). Source review only: no build, tests, containers or MySQL probes were run.

## Overall verdict: ACCEPT

There is no correctness defect in the retry, commit or lock-order semantics. F1 is a lock-hold consequence of the in-tx hook that the design does not list among its accepted costs; the lead should record it or bound it. F2 is an optional pin tightening.

## Findings

### F1: the gate holds the kb row FOR SHARE for as long as the hook waits on the kc row, which stalls kb-row writers of the same dataset (Medium)
- UNIT: U7b, `MarkCompletedIfGeneration` with the completion hook (`internal/service/ingestion_task_service.go`)
- VERDICT: PLAUSIBLE. The lock holds and waits are read from the code. The InnoDB queueing (a new S request waits behind a waiting X) and the durations were not probed on lab MySQL.
- REASON: the gate's tx takes task `FOR UPDATE` and kb `FOR SHARE`, then the hook's `EnqueueTx` locks the kc row `FOR UPDATE`. Consumer closures hold that kc row during external engine writes (`withWriteLock` → `WithDatasetLock`: `WriteMerged`, `ProjectWikiGraph`, nav upserts, structure strips). For that whole wait (up to the 50 s lock wait per try, and 3 tries) the completion keeps the kb row S-locked. In base the gate held kb S for milliseconds, and `PublishCompleted` waited on kc in its own tx with no kb lock. Any kb-row X writer of the same dataset now waits behind it:
  - `ApplyDocCounts` (document FOR UPDATE, then a kb `UPDATE chunk_num/token_num`), which runs in every other document's finalizer;
  - `BumpVisionGeneration` (settings change);
  - other kb updates.
  Under standard InnoDB queueing, further completions' kb S requests then queue behind that waiting X, so one long consumer closure stalls ingestion of the whole dataset. If the wait reaches 1205, `ApplyDocCounts`'s error is only logged (`doc_state.go:107-109`): that run's document and kb chunk/token counts are silently not applied. There is no deadlock. The design's trace (A4, `rc649_u7_design_20261214.md:121-125`) finds no kc holder that waits on a ranked row on any connection. Design B5 (`rc649_u7_design_20261214.md:392-409`) names M1's order (task → kb(S) → kc) and accepts the cause transaction's own wait ("each cause waits up to 50 s per try"); B6 (`:421`) repeats that for the API paths. Neither names the third-party kb-row writers that the held kb S blocks for that wait. Both forms also hold the task row X lock across the wait, which delays any other write to that one task row (the cause's own latency, already accepted).
- EVIDENCE: `internal/service/ingestion_task_service.go:838` (kb FOR SHARE via `VisionGenerationForShare`, `internal/dao/kb.go:433`), `:849` (CAS), `:859-863` (hook after the CAS, same tx); `internal/ingestion/knowledge_compile/scheduler.go:417` (kc FOR UPDATE in `EnqueueTx`), `:473-488` (`WithDatasetLock` holds the kc row for fn); `consumer.go:443-450`, `:1358-1404`, `:2117-2142` (engine writes under the lock); `internal/service/document/document_crud.go:161-195` (`ApplyDocCounts`: document X then kb X); `internal/ingestion/service/doc_state.go:107-109` (error only warned).
- SCOPE: decision first (lead/operator). Either (i) record it in design B5/B6 as an accepted residual, naming the kb-writer stall and the `ApplyDocCounts` count loss on 1205, or (ii) bound the gate's kc wait, for example a short session `innodb_lock_wait_timeout` for the completion tx or `NOWAIT` on the hook's kc read, with the existing backoff retry. Option (ii) touches `ingestion_task_service.go` and/or `knowledge_compile/scheduler.go` plus a MySQL pin. Making `ApplyDocCounts` retry on 1205 is a separate, pre-existing hardening (`doc_state.go`). `MarkCompleted` (the unstamped form) takes no kb lock, so the kb-writer stall does not apply to it; it holds only the task row across the wait.

### F2: L1g does not pin "hook after the CAS" in the gate; that placement has no killing cell or mutant (Low, optional)
- UNIT: U7b tests, `TestRC649U7bL1g_CompletionLocksTheKcRowLast/gate`
- VERDICT: CONFIRMED (traced by hand; Codex reached the same result independently)
- REASON: `AssertFirstTouches` collapses re-touches. A hook placed after the kb `FOR SHARE` but before the CAS records first touches `[ingestion_task, knowledgebase, knowledge_compile_docs]`, the same as the current code, so L1g passes. The listed mutants do not reach it either: `si-u7b-kc-before-task` puts the hook before the task FOR UPDATE, and P4c covers `transitionTx`, not the gate. The placement is lock-neutral, because the task row is already X-locked by `GetByIDForUpdate`. It only changes behaviour on the `!updated` branch, which is unreachable under the row lock (`:853-857`). The other placements are caught: before the task lock (P7, mutant), between the task lock and kb (L1g: first touches task, kc, kb), and outside the tx (P2, mutants).
- EVIDENCE: `internal/dao/locktest/locktest.go:188-203`; `internal/service/rc649_u7b_completion_test.go:240-249`; `internal/service/ingestion_task_service.go:838-863`; mutant list `docs/develop/audits/rc649_u7b_implementer_brief.md:285-310`.
- SCOPE (optional): one test file. In the gate cell's hook, read the task's status on `tx` and require COMPLETED. That pins "after the CAS" directly. `AssertSequence` cannot express it, because the CAS re-touch after kb is rank-inverted by design.

## Answers

- **Q1 Retry and commit.** No double enqueue and no lost enqueue.
  - A failed try rolls back the CAS and the backlog insert together (`ingestion_task_service.go:775-786`, gate `:822-868`). The staged event is only peeked (`ingestion_service.go:1115`, `peekPendingCompileEvent`), so the retry re-runs the same hook.
  - A try that committed but returned an error (lost response): the retry reads COMPLETED. `MarkCompleted` returns at `:747` via `GetTask`, the gate at `:830-832` under FOR UPDATE. Both return `noCompletionAfter` and do not call the hook.
  - **"Committed while runTask reports failure" is reachable**, but only if every later try also fails (DB unreachable, or ctx done so `backoff.Retry` exits). `runTask` then takes the error exit (`ingestion_service.go:1131-1138`). That exit writes no FAILED and does not call `discardForkCompileDetached`; the handler's slot close only removes the map entry (`fork_document.go:379-385`), so the attempt's rows stay. The panic form of the same window is RC-764 (pre-existing, `production_bug_register.md:13510`): `settleMessage`'s recover discards a COMPLETED attempt's rows (`ingestion_service.go:1408-1418`); P6c deliberately runs without a slot for that reason (`rc649_u7b_run_test.go:313-318`). Settlement reads the DB status and acks the terminal task (`ingestion_service.go:1435-1440`, `safeGetTerminal`). The event and status are consistent. The stale delete and the pair are skipped: the same residual as (e′), the crash after commit, in design B2/B6. Not a regression: base skipped the stale delete on that exit too.
  - **Risk (a)** is a latency-only gap, accepted by the design (B2, `rc649_u7_design_20261214.md:272-273`). The backlog row is durable. `Consumer.Run` polls every `pollInterval = 2 * time.Second` (`consumer.go:122`, ticker `:169`, poll case `:186-187` → `tryClaimAndProcess`). Each poll claims one dataset (`TryClaim` → `findClaimableID`, `scheduler.go:916-956`), so with many busy datasets the wake-up can take more than 2 s. No work is lost.
- **Q2 Lock order.** kc is last in both forms.
  - Gate: task FOR UPDATE (`:823`), kb FOR SHARE (`:838`), CAS (`:849`), hook (`:859`) → kc FOR UPDATE (`scheduler.go:417`), then backlog insert and counter save on tx.
  - `MarkCompleted`: CAS (`:777`), then the hook (`:781`). Its pre-read `GetTask` is a plain read and takes no lock.
  - No cycle with U7e1: `DeleteTx` touches ingestion_task (`user_delete.go:1176`), then knowledgebase (`:1245`), and removes the kc row by PK last (`:1412`); pinned by `rc649_u7e1_user_delete_test.go:191` (`AssertSequence` … `task`, `knowledge_compile_docs`). With the scheduler: claim/ack/cancel/progress/release lock kc first and touch only queue tables. Consumer closures, per the design's trace (`:121-125`), take no lock on a ranked table on any connection. The re-check found only plain reads of `knowledgebase` in the kc package (`wiki_map_store.go:164`).
  - The real cost is waiting, not deadlock: see F1 for the gate's kb S held during that wait.
- **Q3 Stale repair pair.**
  - The pair's tx contains only `EnqueueTx`. On a present kc row it takes the row X lock and commits at once. On a missing row (`OnlyIfScheduled`) it takes the PK gap lock and commits at once (no-op). U7a F1's "held until the caller's tx ends" is therefore microseconds here, and nothing else is held, so it cannot block anything material.
  - `OnlyIfScheduled` is not always satisfied: the only kc-row deleter in the tree is U7e1's `DeleteTx` (`user_delete.go:1412`; no other `Delete` of `KnowledgeCompileDataset` exists). It can remove the row between the completion's commit and the pair. The pair is then a deliberate no-op, which is correct (the dataset is gone).
  - The 60 s `staleRepairTimeout` (`fork_document.go:458`) is detached from cancellation (`context.WithoutCancel`). If a consumer closure holds the kc row, the pair waits up to the 50 s lock wait on the run goroutine. That delays the completion's notify, the pair's notify, `publishPendingEnrichment`, the ack and an ingestor shutdown. A pair failure is logged only (`STALE-REPAIR-FAILED`) and never fails the run. This is a latency note, not a defect.
  - Risk (b) is harmless: the `after` captures `rctx` (`scheduler.go:432`), but `notify` ignores its ctx (`scheduler.go:965-977`).
  - Risk (c) is harmless: an empty kc row has no backlog or inflight and fails `findClaimableID` (`scheduler.go:948-956`). Its only effect is that `OnlyIfScheduled` enqueuers (U7c toggles) treat the dataset as scheduled. That is the intended state for a dataset with compile variants.
- **Q4 Test strength.** L1g still pins kc-last for the gate against every lock-relevant placement. It misses only "hook between the kb FOR SHARE and the CAS", which is lock-neutral and uncovered by any cell or mutant (F2).

## Impact checked

| Symbol | Tool | Callers / readers / writers found |
|---|---|---|
| `MarkCompleted`, `MarkCompletedIfGeneration`, `CompletionHook`, `transitionTx` | Codex: CodeGraph callers/explore, Serena `find_referencing_symbols` | `completeOrSettle` only; service, gate and integration tests |
| `completeTask`, `completeOrSettle`, `completionEnqueueHook`, `peekPendingCompileEvent`, `runTask` | Codex: CodeGraph explore/callers | `runTask` ← `executeTaskWithHeartbeat`; run fixtures |
| `deleteForkCompileStale`, `enqueueStaleRepair` | Codex: CodeGraph explore/callers | `runTask`; stale-delete tests |
| `WithDatasetLock` (kc holders) | `codegraph callers WithDatasetLock` | `withWriteLock` (consumer S1-S11), `RebuildDataset`, `WithDatasetRewriteLock` |
| `WithDatasetRewriteLock` | `codegraph callers` | tests only (no production caller) |
| `ApplyDocCounts` (kb X writer) | `codegraph callers ApplyDocCounts` | `docStateUpdater.apply` (`doc_state.go:107`) |
| kc row deleters | grep (literal) for `KnowledgeCompileDataset` deletes | `user_delete.go:1412` only |
| kb-row writers | grep (literal) for kb counter / `vision_generation` updates | `document_crud.go:192,539,756`, `chunk.go:2577,2591`, `kb.go:446`, `connector.go:374`, `document_parse.go:716,733` |
| Scheduler kc txs, U7e1 `deleteDatabaseRows` | Codex: CodeGraph explore; in-model read of `scheduler.go:395-520`, `:916-977` | as in Q2 |

Caveat: the kc-holder closure trace for writes to ranked tables on a second connection relies on the design's trace (A4) plus a kc-package grep. No full `codegraph callees` walk of `c.writer.*`, `nav` and `contributions` was done in this round.

## Side effect of the review
None in tracked files: `git status --short` in `/home/jo/rf/ragflow_go-u7` shows only the pre-existing `?? .codegraph/` and `?? .serena/` before and after the Codex run. `.serena/project.yml` mtime is 2026-12-15 09:51 UTC, older than this review's start (11:09 UTC), so this run did not rewrite it.

## Lead disposition (2026-12-15)

- **F1: registered as RC-767** (lab C, reach SUSPECTED; prod D). No production change. Lead checks:
  - `withWriteLock` holds the kc row across the engine writes (`consumer.go:443-449`, `:1358-1404`).
  - `ApplyDocCounts` X-locks the kb row after the document row (`document_crud.go:161-195`).
  - Its caller only warns (`doc_state.go:107-109`).
  - A4's closure trace is confirmed for the `WriteMerged` and contribution paths: plain `knowledgebase`/`document`
    reads only (`writer.go:155`, `reader.go:88`). This closes the caveat above for those paths.
  - Option (ii) is not folded: a bounded kc wait turns routine consumer writes into completion failures and whole
    re-runs, and it sits in the shared `EnqueueTx` seam.
  - The trigger, binding on the U7 merge and deploy checklist: measure the consumer's hold durations.
- **F2: folded** in `39d1fa0c27` (test-only, lead). P1's hook reads the task on tx and must see COMPLETED. The new
  mutant `su-u7b-gate-hook-before-cas` (hook moved between the kb read and the CAS) is listed against P1 in
  `u7b_gate.sh`. The lead's U7b-challenge-1 note had claimed that `su-u7b-hook-without-cas` covered this placement.
  It does not: that mutant changes `transitionTx`, which is the `MarkCompleted` form.
- **Lead re-gate** (`build-wp17/u7b-lead/`):
  - on `3231e9398e`: `go`, `unit` su/isu/kcu and `it si` ok;
  - on `39d1fa0c27`: `go` and `unit su` ok; the mutant set is in `mutants.out`.
