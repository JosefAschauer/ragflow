# RC-649 U4 K5c review, round 1

Scope: /home/jo/rf/ragflow_go-rc649, `dc1762d38d..82a40fd791` (test-only, 2 files, +35/-12).
Tier: regular. Reviewer: codex gpt-6.2-sol (profile: default), findings verified by the reviewer agent. Codex left the tree unchanged (only pre-existing untracked .codegraph/ .serena/).

## Impact checked (reviewer, codegraph CLI + reads)

- `commitWikiContributions` (wiki_contribution.go:442): `codegraph callers` -> only `processBatch`, consumer.go:875 and :1294.
- Contribution store writers (non-test): only wiki_contribution.go:445/:450/:455 (Delete/Put/Delete inside `commitWikiContributions`). So a Put in a completion batch is reachable only via :1294 (:875 requires `len(completed)==0`).
- `withWriteLock` (consumer.go:444) -> `mysqlScheduler.WithDatasetLock` (scheduler.go:388): FOR UPDATE on `knowledge_compile_docs` by dataset_id, fn runs inside the tx.
- `orderRowWaitQuery` (rc649_order_mysql_integration_test.go:106): X waits on PRIMARY of `knowledge_compile_docs` (= `KnowledgeCompileDataset.TableName`, entity/knowledge_compile_doc.go:70), LOCK_DATA = quoted dataset id.
- `recordingStore.Put/onPut` (rc649_fence_test.go:197-204): users of `newRecordingStore` are K4/K5a/K5b/K5c (MySQL file) and five unit pins in rc649_fence_test.go; only claimWaitsForCommit sets onPut, nil elsewhere -> no behaviour change for them.
- `UpdateProgress` (scheduler.go:661) / heartbeat (`WithHeartbeat(time.Hour)`): no lease renewal during the test window (see Q3).
- Codex ran `codegraph callers/impact/node` for claimWaitsForCommit, recordingStore.Put, newFenceWorker, fencePublish, fenceClaim, expireFenceLease, commitWikiContributions, withWriteLock: claimWaitsForCommit used only by K5b/K5c; both commit sites reach the row lock via withWriteLock.

## Findings

### F1 (Low, kept, non-blocking)
- UNIT: K5c (rc649_fence_mysql_integration_test.go:140-141, helper :148-236)
- VERDICT: coverage gap, not a defect in the pin's stated purpose
- REASON: K5c does not observe that ProjectWikiGraph finished before Put entered. A mutant that moves the contribution commit into the graph-projection withWriteLock callback (consumer.go:1284-1286) and drops the :1294 call would still give one `put d1`, a Claim blocked on the row lock, and nil from worker 1, so K5c alone would pass.
- EVIDENCE: consumer.go:1284-1300 (two separate withWriteLock calls); K5c sets no onGraph hook (rc649_fence_mysql_integration_test.go:175, `newFenceWorker(..., nil)`). Reviewer verified K1 (rc649_fence_test.go:332-361) catches that reorder: with no locked step after the graph hold, worker 1 would return nil, not errClaimSuperseded (:356).
- SCOPE: optional hardening in the K5c test only: pass an onGraph hook that sets a flag and assert it inside the onPut block. Not required for SHIP since K1 covers the ordering.

## Killed findings
- None raised by Codex beyond F1. Reviewer checked and dismissed: (a) Put reachable outside :1294 on the completion path: no, the only non-test Put is wiki_contribution.go:450 inside commitWikiContributions, whose callers are :875 (requires `len(completed)==0`) and :1294; (b) Claim waiting on a lock other than the fence: while worker 1 is blocked in Put, the only tx it holds is the :1294 withWriteLock one (earlier locked steps have committed), and the wait query is scoped to the dataset's PRIMARY X lock.

## Out-of-scope observation (pre-existing, upstream a3df588951)
- scheduler.go:661-684 `UpdateProgress` sets `ClaimExpiresAt = now` on every progress write, so a live lease reads as expired until the next heartbeat TouchClaim (scheduler.go:807). For K5c this means worker 1's own reportProgress also expires the lease (no flake: both sources make it expired). Production effect (a second worker may Claim mid-batch) is exactly the window the U4 fence closes; the lead should check whether the register already records it. SUSPECTED, not verified at runtime.

## Answers
1. Yes. EventTypeCompleted + fenceV1 into an empty store takes the completion path; the only Put is :1294's commitWikiContributions; onPut blocks before the inner write while the row FOR UPDATE tx is open. The loop requires a PRIMARY X lock wait before release (fails at :210 if Claim returns first, :212 if it never waits), then asserts waiter < release < claim (:234). Put outside the lock, or check-then-release before Put, lets Claim return while Put is blocked and fails at :210 (matches the lead's killed mutants my-unfenced-1294 and my-check-then-commit-1294). Limit: F1.
2. Yes. K5b still passes EventTypeDeleted, content "" (delete-only, :875 exit), onDelete=block, wantOp "delete d1" with slices.Equal exact match (:222), worker 1 nil (:219), Claim ok with a token != cr1 (:231). Only change: the fixture messages now name wantOp.
3. No nondeterminism or leak found. expireFenceLease completes before w1.start (:172 vs :176); UpdateProgress also leaves the lease expired; heartbeat is 1h. release is closed exactly once via sync.Once, registered with t.Cleanup after openOrderMySQL so it runs before DB teardown (LIFO); done and claimed are buffered (size 1), so goroutines never block on send after a Fatal; t.Context cancels the Claim and worker on teardown. onPut is nil for every other recordingStore user (K4, K5a, unit pins K1-K3 etc.), so their behaviour is unchanged.

## Verdict
SHIP. F1 is an optional Low hardening covered by K1.

## Lead fold (2026-12-12)
- F1: no change. K1 (fake tier) already kills the "commit moved into the graph-projection callback" reorder.
- Out-of-scope observation: KILLED by the lead. `UpdateProgress` (`scheduler.go:661-684` at `82a40fd791`) saves
  only `Progress`, `CurrentPhase` and `ProgressMsg`; the `ClaimExpiresAt = &now` at `:796` is in `ReleaseClaim`
  (the deliberate shutdown/pause refund). No register entry.
