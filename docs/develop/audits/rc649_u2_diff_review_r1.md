# RC-649 U2 (+ r1 fold) diff review r1

Reviewer: codex gpt-6.2-sol (profile: default), findings verified in-model by the codex-code-reviewer agent.
Scope: `git -C /home/jo/rf/ragflow_go-rc649 diff 8cbcbbd398..35a4b9dc77` (93853ee221, 35a4b9dc77). Read-only; no tests run.

## Impact checked

CodeGraph (worktree index, Codex run) plus direct source reads:
- `foldInflightToHead`: callers claimRow (scheduler.go:380), CancelInflight (:631), BeginRestoreLease (restore_lease.go:123); all three discard the returned count.
- `claimRow`: Claim, TryClaim. `findClaimableID`: TryClaim + integration tests.
- `Ack` / `ErrAckIncomplete`: production caller processClaim (consumer.go:312) only; returned at scheduler.go:487 (mysql), fake Ack.
- Queue-row writers: appendQueueEntries (publishEntry, claimRow), claimRow backlog delete, Ack inflight delete, fold, offline migration. All runtime writers take the dataset row FOR UPDATE first. Readers: compilation_status.go:76/80 (counts only).
- `SetScheduler`: InitializePublisher (service.go:127), Provision (service.go:163), tests. `defaultClaimer` readers: restore_state.go:50, DefaultClaimer() -> ingestion_service.go:571; Provision runs at :543 before the consumer is built at :547.

## Findings

### F1 (MINOR, regression): crash recovery no longer logs
- UNIT: U2
- VERDICT: FIX
- REASON: reclaimOne's Warn "reclaimed expired inflight lease" (dataset, tenant, reclaimed_entries) was removed with it; the fold returns the moved count but all three callers drop it, so an expired-lease takeover, a cancel and a restore takeover of a leftover batch leave no record that unacked entries were folded and retried. claimRow's Info logs only the new batch.
- EVIDENCE: scheduler.go:380, :631, restore_lease.go:123 (`_, err := foldInflightToHead`); removed hunk scheduler.go old :1128-1131.
- SCOPE: log the folded count (at Warn when the claim took over an expired lease) in claimRow/CancelInflight/BeginRestoreLease, or drop the unused return value.

### F2 (NIT, process): O13b omission is not recorded
- UNIT: U2
- VERDICT: NOTE
- REASON: the commit message and rc649_order_test.go list the pins built (O14 is honestly realised as the both-implementation subtests of O1/O2/O5/O8/O13), but nothing records that O13b (design §2.2, waits for U3) was not built.
- EVIDENCE: `git log -1 93853ee221`; rc649_order_test.go:165.
- SCOPE: one line in the ledger / U3 unit brief.

### F3 (NIT, regression in a test hardening): N1c's notify assertion cannot see an in-transaction notify
- UNIT: U8 fold (35a4b9dc77)
- VERDICT: NOTE
- REASON: the pool is closed before Publish, so the transaction fails at Begin and the append is never attempted; `queue.calls == 0` kills the r1 F4 mutant (notify after the transaction on the error path) but not a notify placed inside the closure after a failed append.
- EVIDENCE: rc649_notify_test.go:72-80; scheduler.go:285-325.
- SCOPE: optional; a failing append (e.g. a create callback error) instead of a closed pool.

### Killed / downgraded Codex findings
- Typed-nil publisher in SetScheduler (Codex MINOR): pre-existing (old code also stored a typed-nil Claimer) and unreachable: both production writers pass `newScheduler(...)`, never nil. No finding.
- "O14 claimed but ^TestRC649O14 matches nothing": no test named O14 is claimed; the design's O14 is the table-driven run over both implementations, which the subtests are. Killed.
- TryClaim comment "cannot claim the same row out from under us": accurate (the lock prevents a duplicate claim); losing the race yields ok=false for one tick, not a spin. Killed.

## Verified clean (answers to the brief)
1. Lock/retry: every fold runs after the dataset row FOR UPDATE; claimRow folds after the live-lease refusal, CancelInflight only under a live lease, BeginRestoreLease by design over any lease. Fold and all later writes share the closure's transaction; any error returns from the closure and rolls everything back (FOLD-ABORT asserts both queues and the old token after an injected inflight-delete failure following the INSERT). No automatic retry wraps these transactions; a caller retry re-reads state, and a second fold in one transaction finds no inflight and is a no-op. Positions: folded max = m-1 < every backlog row; appends are MAX+1 under the same row lock (publishEntry locks first), claimRow deletes backlog by captured positions; no collision.
2. findClaimableID: excludes live leases (incl. restore leases) by claim_expires_at; starts from scheduling rows, so orphan inflight is never a candidate (pre-existing, no spin). Any candidate with inflight yields a non-empty batch after the fold. Equal-priority starvation is broken by updated_at (claim/ack bump B). Strict priority DESC can still starve lower priority: pre-existing.
3. Ack: ErrAckIncomplete is returned inside the closure before any row update, so the pair delete rolls back; common.Error line written (O13 asserts once). Fake computes removeEntries into a new slice and returns before assigning. processClaim passes cr.Entries unmodified; on any Ack error it logs Warn, finalizes the compile log FAILED and returns; the lease expires and the batch is refolded at the head. Unreachable in-tree for the sentinel.
4. SetScheduler: nil and non-Claimer publishers now clear defaultClaimer; production writers are non-nil; DefaultClaimer is read after Provision.
5. O9: worker's candidate read is a non-locking RC read, it blocks on the holder's PRIMARY X lock (dataset_id is the PK), the poll requires an observed wait before the append+commit and fails if TryClaim returns early. Base takes the same window inside reclaimOne and yields [comp, del]; a tail fold mutant yields the same: red. O10 red on base (step 1 always picks B). O2/O8 are declared GUARDs. Tags: order_mysql and scheduler_integration are `integration`; rc649_order_test.go is unit tier (sqlite + fake).
6. No code references to reclaimOne, requeueInflight, fakeReclaimExpired or mysqlScheduler.publish remain; remaining "reclaim" wording describes lease takeover generically and stays accurate.

## Verdict
SHIP WITH FIXES (F1; F2/F3 optional). No MAJOR finding; lock, rollback and ordering behaviour verified.
