# Handover 2026-12-14zb (lab session): RC-649 U7 design r2, both review rounds closed

This replaces 14za. Next free register number: **RC-753**. The 12c rules still apply: scripted steps,
`daily_budget.py` at start, fan-out and breaks, Sonnet for coding agents, Terra/Sol for round 1, Neon for round 2.

## State

- The design `audits/rc649_u7_design_20261214.md` is at **r2**. Its top sections hold the record:
  - "r1 changes": Sol r1 F1-F10, each lead-verified, with the lab MySQL probe;
  - "r2 fold": Neon r2 R2-1 to R2-6, plus the lead's RC-644 interaction and the remaining risk.
- Reviews: `rc649_u7_design_review_sol_r1.md`, `rc649_u7_design_review_neon_r2.md` (its brief is `…_neon_r2_brief.md`).
  The two-round cap is reached. The r2 text changes were not re-reviewed; that is recorded as residual risk.
- Key r1/r2 mechanism changes vs r0:
  - Backlog positions come from the counter `knowledge_compile_docs.last_queue_position`. Its backfill runs on every
    `--migrate`, idempotent and clamped at 0, and the start check tests the values. Reason: a locking MAX deadlocks
    two datasets' first appends (lab probe).
  - User delete: both kc deletes go to the very end of `deleteDatabaseRows`. The `tenant_id` one deletes by primary
    keys read first, because `tenant_id` has no index.
  - M6 (document delete) uses `OnlyIfScheduled` and no `EnsureScheduled`. Every exit after the sweep runs a
    best-effort D (`deleteRetractTimeout`, 10 s).
  - OQ-U7-1 (b′): an unconditional, non-re-arming `D, C` pair after a successful non-empty stale delete. The notify is
    deferred past the stale delete.
  - Revert: the restore tx, then a fallback autocommit restore, the store restores, and a best-effort event
    (`statusRevertEventTimeout`, 10 s). The toggle's notify runs after the store writes.
  - The pin table was rewritten (labels RED/GUARD/NEW).
- Register (this session): RC-750, RC-751, RC-752 added. The RC-643 prod ruling is recorded (OP1 (a)
  `Task.flow_id`); whether Go adopts the column is **open, the lab's call**, decided at the RC-643 class L or RC-673
  port. Prod was acknowledged by message.

## Waiting for the operator

- **OQ-U7-1:** (b′) recommended. Its lab acceptance needs RC-644's fix first: the `replaced` path fails on the lab's
  Qdrant engine.
- **OQ-U7-2:** (a) recommended (accept the latency of the lock wait).

## Next

1. After the answers: the U7 implementer brief (Sonnet implementer, own worktree `/home/jo/rf/ragflow_go-u7`,
   `codegraph init` first). It needs:
   - a hard-facts block;
   - the design's B7 pin list and the re-map list;
   - an open item: Serena `find_referencing_symbols` on `Publisher` and the new `txEnqueuer` role (method values);
   - the diff review at TIER complex (the counter, the lock order and the revert are cross-boundary or
     concurrency).
2. RC-383's stub-oracle design (unchanged from 14z).

## Carried (unchanged)

- RC-68's deferred live checks at the P-SYNC syncer deploy.
- RC-747's `AgentChatCompletions` access check (only if the agent routes become census-used).
- RC-748/749: prod classes to come.
- The X8 stale comment in `dropDatasetStoresAfterDelete`, for the next `user_delete.go` unit. U7 touches that file.
- Merged worktrees that can be removed: the 14u list and `-rc68r1`.

## Housekeeping

- `.serena/project.yml` md5 in the main tree: `26876eb1f0c84ef9a0595b7e492d5eee` (checked this session).
- The operator's `AGENTS.md` change stays unstaged.
- The lab MySQL probe used a scratch table `zz_u7_probe`, which was dropped.
