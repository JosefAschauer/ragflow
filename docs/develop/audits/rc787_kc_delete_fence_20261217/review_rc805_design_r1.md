# RC-805 design review, round 1 (2026-12-17)

Reviewer: codex gpt-6-astra (profile: default), findings verified against code by the codex-code-reviewer agent.
Scope: `rc805_design.md` at b69fdd0445; code at `rc787/u5@aeb3d0f4a7` (`/home/jo/rf/ragflow_go-rc787u5`). Design only, static review; no concurrency test was run.

## Impact checked

| Symbol | Tool | Callers / writers / readers |
|---|---|---|
| `beginDatasetLease` | codegraph explore | The shared body of `BeginDeleteLease` and `BeginRestoreLease` (`restore_lease.go:167-231`). |
| `BeginDeleteLease` | codegraph explore | `crud.go:656` (dataset route), `user_delete.go:322` (user route). |
| `BeginRestoreLease` | codegraph explore | No non-test caller (matches the lead's fact). |
| `knowledgebaseExistsShared` | codegraph explore | Publish phase 2 (`scheduler.go:418`), `EnsureScheduled` (`:530`). |
| `leasedDatasetIDs` | codegraph explore + read | **Two** row-tx consumers: `LockWikiDirtyForDeleteTx` (`user_delete.go:1331-1335`) and `CheckDatasetLeaseTx` (`:1519-1523`). |
| `publishEntry` | codegraph explore | Phase 1: kc only. Phase 2: kb S, then kc insert/X. |
| `EnqueueTx` | codegraph callers | `completionEnqueueHook` (`ingestion_service.go:1270`), run last in `transitionTx` / `MarkCompletedIfGeneration` (`ingestion_task_service.go:773, 815`); the latter takes kb S before the hook (kb, then kc). Never creates kc; never takes kb itself. |
| `EnsureScheduled` | codegraph explore | kb S, then kc insert. |
| `WithDatasetLock` / `Claim` | codegraph callers, Serena refs | `withWriteLock` (`consumer.go:443`, 11 sites), `RebuildDataset` (`:506`), `WithDatasetRewriteLock` (`restore_state.go:58,63`). Lock an existing kc row; no kb row lock inside the tx. `claimRow` never creates kc. |
| Delete row transactions | read | kb delete before kc check/delete: `crud.go:883` then kc; `user_delete.go:1350` then `:1519`. |

## Answers

**Q1, lock order.** No new cycle found. Phase 2 runs only when phase 1 saw no kc row, so its only kc contenders are kc creators (publish phase 2, `EnsureScheduled`, other takes) and the deleters; all of these take kb before kc. Writers that lock kc without kb (`EnqueueTx`, `WithDatasetLock`, `Claim`) act on an existing row, which sends the take down phase 1. No writer was found that locks kc and then kb on the same dataset. Phase 1's gap lock on the missing PK ends with its commit. Phase 2 never upgrades its kb S to X. Concurrent first inserts can still deadlock (the G6 shape), as the design states, and map to `ErrDatasetLeaseBusy`.

**Q2, the gone answer.** Sound. A locking read sees the latest committed row and waits on an uncommitted delete, so a delete that rolls back is never reported as gone. Phase 2 returns gone before any kc write, and the only kb deleters also delete the kc row in the same transaction. A kc row created between the phases is caught by phase 2's locked read-back and takeover check, but no cell pins that (F2).

**Q3, consumers.** One consumer is missing from §3 (F1). Treating gone as success leaves no write unfenced that the lease fenced before: after gone, publish phase 2 and `EnsureScheduled` create no kc row; the row tx still deletes by `data.datasetIDs`; `preStageExternal` behaves as in X3 today.

**Q4, cells.** L6, L6m and X5 cover "phase 2 skips the knowledgebase check". The phase-2 takeover re-check is not pinned (F2). X5 can be reached as written: `refuseBlockedTasks` runs before the sorted lease loop (`user_delete.go:290`, defined at `:976`). Under the `kc-u1` mutant, D's take writes a kc row, E refuses, and the release keeps the row (`EndRestoreLease` clears the claim and does not delete the row), so X5's "no kc row for D" fails. The mutant is killed.

## Findings

### F1
- UNIT: Q3, design §3 (consumer table) and §2.3
- SEVERITY: Low
- VERDICT: FIX (design text)
- REASON: `leasedDatasetIDs` has a second row-tx consumer that §3 omits: `LockWikiDirtyForDeleteTx` refuses on a live running wiki-dirty claim only in leased datasets. With the fix, a gone id drops out of that check. Today's X3 path leases it and checks it. The id's dirty rows are still deleted by `dataset_id` through `data.datasetIDs`. No unsafe write was established, but the change of behaviour is not stated.
- EVIDENCE: `internal/service/user_delete.go:1328-1339`; `internal/ingestion/knowledge_compile/wiki_dirty.go:275-299`; `rc805_design.md:85-94`.
- SCOPE: Add a row to the §3 table: `leasedDatasetIDs` → `LockWikiDirtyForDeleteTx`, gone id absent and not checked. State why that is safe: the other route's row transaction removed the dataset's wiki-dirty rows, and this transaction deletes any that are left by `dataset_id`. No code change.

### F2
- UNIT: Q4, design §2.1 step 3 and §4
- SEVERITY: Medium
- VERDICT: FIX (cells)
- REASON: No cell or mutant exercises the phase-2 takeover re-check. A mutant that removes it would pass L6, L6m, X5, X3 and X4, because X5 refuses E through phase 1. Scenario: phase 1 misses, another take creates D's kc row with a live `restore:`/`delete:` lease and commits, then phase 2's `DoNothing` insert and read-back overwrite the winner's token. Two deletes would then both believe they hold the lease, and the first one's commit-time check fails late.
- EVIDENCE: `rc805_design.md:49-51` (requires the re-check), `:98-111` (no cell); `internal/ingestion/knowledge_compile/restore_lease.go:203-205` (today's single check). `restore_lease.go` has no test seam between the phases (no hook like `publishPhase2Hook`, `scheduler.go:363`).
- SCOPE: U1 only. Add a test seam between phase 1 and phase 2 (nil in production, like `publishPhase2Hook`). Add a cell (unit, sqlite, enough for the ordering) where the seam creates and leases D's kc row with a live `delete:other` lease. The take must then return `ErrDatasetLeaseBusy`, and the winner's token must survive. Add a mutant `kc-u1-phase2-no-takeover-check` that this cell kills.

### F3 (Low, lead reviewer addition, verified)
- UNIT: Q4, design §4 mutants
- SEVERITY: Low
- VERDICT: FIX (mutant list)
- REASON: L6m is the only cell that separates a locking kb read from a non-locking one, but no mutant proves it. The listed `kc-u1` mutant removes the check entirely, and L6 alone would kill that. Scenario: a later refactor replaces `knowledgebaseExistsShared` with a plain read. Under REPEATABLE READ the take's snapshot still sees the kb row that the uncommitted delete removed, so it creates a kc row. Only L6m catches this, and nothing proves that L6m bites.
- EVIDENCE: `rc805_design.md:101,109`; `scheduler.go:371-378` (the `SHARE` clause).
- SCOPE: Add the mutant `kc-u1-take-kb-read-not-locking` (drop the `Locking{SHARE}` clause), which must fail L6m. Cells only.

## Verdict

**SHIP WITH FIXES.** Fix F1 (design text) and F2 (a cell, a seam and a mutant in U1) before code. F3 is a one-line mutant addition. No lock-order or correctness defect was found in the two-phase take itself.
