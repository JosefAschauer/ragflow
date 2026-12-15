# Handover 2026-12-15b (lab session): U7 enumeration reviewed and folded; next the U7a brief

This replaces 15a. Next free register number: **RC-762**. The 12c rules still apply (scripted steps, Sonnet for
coding agents, Terra/Sol round 1, Neon round 2). Budget at the break: day 3, weekly 56 % against an allowance of
66.7, headroom +9.2 → ok. Run `python3 ~/.claude/tools/daily_budget.py` before every fan-out; on exit 2, write the
handover and do not auto-hand-off.

## Done this session

- Terra r1 review of the U7 enumeration (`audits/rc649_u7_enumeration_review_terra_r1.md`): 5 findings, all
  verified by the lead against the code and folded (`rc649_u7_enumeration_20261215.md` §5, commit 7e667de71f):
  - F1: M6 has two more entries, single delete (`router.go:328` → `DeleteDocument` → `deleteDocumentFull`,
    `document_crud.go:237`) and the syncer prune (`sync_prune_service.go:62`, interface dispatch).
  - F3: S10e exists (`rc653_u5_timeout_test.go:30`) → U7c re-map. F4: x7 qdrant P72d/P73/P74 → U7d re-maps;
    P78 reaches no member (lead-checked).
  - F5: the serial order is a choice, not a dependency.
  - **Lead addition: the `locktest.rank` entry is no longer in U7a.** User delete removes kc rows at
    `user_delete.go:1226`, before `knowledgebase` (`:1243`) and `task` (`:1308`), so ranking kc would turn
    `user_delete_lockorder_test.go:66` red. New split: **U7a → U7e1 (B5 reorder + rank + L1 user cell) → U7b →
    U7c → U7d → U7e2 (P7b only)**.

## Next

1. **U7a implementer brief** (template `audits/rc736_implementer_brief.md`). U7a scope: design B1 (`EnqueueOptions`,
   `EnqueueTx`, `txEnqueuer` role on `mysqlScheduler` and `FakeScheduler`, `appendLocked` shared with
   `publishEntry`, `EnsureScheduled`, `last_queue_position` counter + allocator, the migration step + start check).
   Pins P7c, P7d, P9 (a-d + MySQL cell), P10. Re-map: `rc649_order_mysql_integration_test.go:157` (allocator).
   No locktest change in U7a.
   - Code facts already read (at d4249544de): `kc/event.go:84-101` (`SetScheduler`), `:154-174` (`failedRetrier`
     precedent for the role assertion); `kc/scheduler.go:237-251` (`appendQueueEntries`, plain MAX), `:313-373`
     (`mysqlScheduler.publishEntry`: FirstOrCreate FOR UPDATE, append, state switch, Save, log, notify),
     `:951-1015` (`FakeScheduler`, `Publish`, `publishEntry`); `dao/fork_steps.go:19-55` (`MigrateForkSteps`,
     `ForkStepsReady` with the `errors.Is` list); `dao/knowledge_compile_claim_attempts_migration.go` (precedent;
     its MySQL test `dao/knowledge_compile_claim_attempts_mysql_integration_test.go`); entity
     `entity/knowledge_compile_doc.go:40` (`KnowledgeCompileDataset`, `ClaimAttempts` at `:62`).
   - Gate `scripted_steps_20261212/u7a_gate.sh` adapted from `rc736_gate.sh` (drop the qdrant parts; keys: kc unit
     `internal/ingestion/knowledge_compile`, dao unit `internal/dao`, kc and dao integration via the wp17run
     `mysql` runner). ALLOW kept separate from CITED. Dry-run on base with `CHECK_NAMES=0`.
   - Anchors file for `wt_setup.sh`; worktree `/home/jo/rf/ragflow_go-u7`, branch `rc649/u7`, `codegraph init`
     first; Serena `find_referencing_symbols` on `Publisher` as implementer step 1.
   - One scoped Terra r1 review of the brief, then the Sonnet implementer; the diff review at TIER complex.
   - Log the scripted-steps trial numbers (`project_scripted_steps_trial.md`).
2. RC-383's stub-oracle design (unchanged).

## Carried

- RC-68's deferred live checks at the P-SYNC syncer deploy.
- RC-748/749: prod classes to come.
- The X8 stale comment in `dropDatasetStoresAfterDelete` (U7e1 touches `user_delete.go`).
- Merged worktrees that can be removed: the 14u list and `-rc68r1`.
- MEMORY.md is 19.6 KB, close to its read limit: compacting it is due.

## Housekeeping

- `.serena/project.yml` md5 in the main tree: `26876eb1f0c84ef9a0595b7e492d5eee` (unchanged).
- The operator's `AGENTS.md` change stays unstaged.
