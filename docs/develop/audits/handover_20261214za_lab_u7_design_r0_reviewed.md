# Handover 2026-12-14za (lab session): RC-649 U7 design r0 written, Sol r1 says DO NOT SHIP

This replaces 14z. Next free register number: **RC-750** (reserved by the design as a candidate, not yet in the
register). The 12c rules still apply: scripted steps, `daily_budget.py` at start/fan-out/breaks, Sonnet for coding
agents, Terra/Sol for round 1, Neon for round 2.

## State

- Design r0: `audits/rc649_u7_design_20261214.md` (commit `f09ff00d4b`). Part A enumeration (members M1-M6,
  non-members, impact, kc lock holders), Part B mechanism (`EnqueueTx` role + `EnsureScheduled`, pipeline end, status
  toggle/revert, delete), pins, OQ-U7-1/2, RC-750 candidate (connector rebuild publishes no `doc_deleted`).
- kc lock-holder trace (explorer): `audits/rc649_u7_kc_lock_holders_20261214.md`.
- Sol r1: `audits/rc649_u7_design_review_sol_r1.md` (committed with this handover). **3 BLOCKER, 3 MAJOR, 4 MINOR.**
  This was round 1; round 2 (Neon) is the last.

## Lead-verified so far (this session, against the code)

- **F1 BLOCKER, confirmed.** User delete `DeleteTx` removes `knowledge_compile_dataset` at `user_delete.go:1226`,
  before knowledgebase (`:1243`, counters `:1268`) and fork document configs (`:1287`). A4's claim "kc already last"
  is false, so M1 (task→kb S→kc) and M6 (…→kb X→fork config→kc) can deadlock against it. InnoDB detects it, so the
  cost is a victim, not a hang. Fix options: move the kc delete in `DeleteTx` after the fork rows (and check
  `TestDeleteUserRowsFollowTheLockOrder`), or accept the victim as a named failure state. Moving it is the cleaner fix.
- **F2 BLOCKER, confirmed by reading.** `appendQueueEntries` reads `MAX(queue_position)` plainly (`scheduler.go:242`).
  Inside a cause tx whose RR read view opened before the kc lock (M6 opens with a plain mappings read), MAX is stale.
  That gives duplicate positions, and `claimRow` deletes the backlog by `queue_position IN` (`:481`), so an entry can
  be lost. `appendLocked` needs a locking read (`SELECT … FOR UPDATE` / `FOR SHARE` on the MAX, or a counter column).
  Check that today's `publishEntry` is safe (its tx starts with the lock).

## Not yet lead-verified (verify each before folding)

- F3 MAJOR: after the sweeps, a metadata-delete failure or `DELETE-ENQUEUE-FAILED` leaves no retraction queued
  (today D is out by then). Also say whether `EnsureScheduled` runs before `deleteDocEngineData`.
- F4 BLOCKER: OQ-U7-1 (b)'s position check is unsound. Positions are reused after a drain, and the fold renumbers.
  A crash between the commit and the stale delete leaves StaleIDs with the event already queued, and a terminal
  redelivery acks without a re-run. The pair's `doc_deleted` re-arms a failed dataset (`rearmsFailed`). Rethink
  (b) (e.g. an entry id, not a position, or drop (b) and recommend (a)), and widen B6.
- F5 MAJOR (agent): the revert's restore tx now waits on kc under `statusRevertTimeout` (30 s) < lock wait (50 s
  default, not read on lab). A failed restore leaves partial availability that the equal-status early return never
  repairs.
- F7 MAJOR: pin labels (P6 GUARD, D4 RED) and missing cells (lost response after commit, M6 vs DeleteTx, allocator
  snapshot, P8 fold/reuse/crash, gap-lock race on MySQL, revert under a held kc row, metadata failure). P7's mutant
  can pass, and T6 needs the opposite order.
- F8 MINOR: state the REPEATABLE READ premise of the gate argument (the waiter is `EnsureScheduled`'s autocommit
  insert).
- F6 MINOR, pre-existing: cross-connection cycle between user delete and consumer S6 (`file_commit_item` delete by
  `file_id`, no leading index). Register candidate.
- F9 MINOR, pre-existing: merging a fork attempt's tentative products (base reaches it via
  `knowledge_compile_status.go:38-46`). Register candidate.
- F10 MINOR: an unscoped `doc_deleted` is safe for artifacts (the reviewer read `processBatch` to the end:
  `consumer.go:786-851`, `:890-987`); logs and counters change. If confirmed, B4's SUSPECTED becomes read, and D3
  stays as a guard pin.
- Reviewer gaps: Serena `find_referencing_symbols` not run; no MySQL probe of `innodb_lock_wait_timeout` and the
  isolation level on lab MySQL (`ragflow-go-stack-mysql-go-1`; read-only SELECT @@… is allowed).

## Next

1. Verify F3-F10 against the code (FIX / REJECT each, with evidence).
2. Probe the lab MySQL: `SELECT @@transaction_isolation, @@innodb_lock_wait_timeout` (container IP, golab secret).
3. Fold into r1 of the design: F1 (move the kc delete in `DeleteTx` + lock-order pin), F2 (locking allocator),
   F3, F4 (OQ-U7-1 reworked), F5 (revert restore context), F7 pin table, F8 premise. Register RC-750 and the F6/F9
   candidates (lab is the register writer).
4. Neon r2 on the folded sections only (last round), then operator questions OQ-U7-1/2.
5. After that: RC-383's stub-oracle design (unchanged from 14z).

## Carried (unchanged from 14z)

- RC-68's deferred live checks at the P-SYNC syncer deploy.
- RC-747's `AgentChatCompletions` access check (only if the agent routes become census-used).
- RC-643 OP1 waits for prod.
- The X8 stale comment in `dropDatasetStoresAfterDelete` (next `user_delete.go` unit; F1's fix touches that file).
- Merged worktrees removable: the 14u list and `-rc68r1`.

## Housekeeping

- `.serena/project.yml` md5 in the main tree: `26876eb1f0c84ef9a0595b7e492d5eee` (checked this session).
- The operator's `AGENTS.md` change stays unstaged.
