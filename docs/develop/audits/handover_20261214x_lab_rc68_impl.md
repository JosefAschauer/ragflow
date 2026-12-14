# Handover 2026-12-14x (lab session): RC-68 R1 + RC-745 implemented; next is Neon r2 on the diff

This replaces 14w. Next free register number: **RC-750**.

The 12c rules still apply:
- scripted steps;
- `daily_budget.py` at the start, at fan-outs and at breaks;
- Sonnet for coding agents;
- Terra/Sol for round 1 and Neon for round 2.

## State

| Item | State | Next |
|---|---|---|
| Lab binary | `1110a8b4…` unchanged | — |
| RC-68 R1 + RC-745 | Commit `5237374e07` on `rc68/r1` (worktree `/home/jo/rf/ragflow_go-rc68r1`, base `a1b0d83c5c`). Gate all ok, 22/22 mutants KILLED (lead-verified: logs, `rc68-evidence/mutants.tsv`, clean tree). Report `audits/rc68_sync_20261214/impl_report.md` | **Neon r2 on the diff** `a1b0d83c5c..5237374e07` (round 1 was Terra on the design). Then merge (ff onto `spike/go-qdrant-rc1` after merging main into the branch), then RC-68 / RC-745 register entries (fixed in lab, prod queue unchanged), then the trial-record line |
| RC-747..749 | Registered (`6d25dc39cd`), reply sent to prod | RC-747: the access check on `agent_id` in `AgentChatCompletions` is unread; read it only if the agent routes become census-used |
| RC-643 | Prod plan r1 FINAL recorded. OP1 (`Task.flow_id`) is a possible shared-schema change | Wait for prod's OP1 ruling |
| RC-383 | Blocked on operator question OQ-R383 | — |
| RC-411 | Not census-used | Last |
| RC-649 U7, RC-652, RC-654 second half, RC-653 residual | Blocked on OQ11 | — |
| X8 follow-up | Stale comment in `dropDatasetStoresAfterDelete` (`user_delete.go`) | Fold it into the next unit that touches that file |

## Neon r2 brief inputs

- Diff: `git -C /home/jo/rf/ragflow_go-rc68r1 diff a1b0d83c5c 5237374e07`.
- Design: `audits/rc68_sync_20261214/DESIGN.md`, the "Brief-time amendments" section included.
- Named questions:
  1. Should the gone-skip also log through `common.Warn` (`sync_runner.go` already uses it), given that
     `recordTaskEvent` is a no-op in `!ee`?
  2. Does the D3 listing filter, together with an unchanged prune filter, keep the prune set a superset of the sync
     set?
  3. Is the `[ERROR]` defer still silent on the gone mapping (explicit `return …, nil` against the shadowed `err`)?
  4. Do the IT cells really run on MySQL (`rc68MySQLFixture`)? The gate's IT line checks only test names.
- Hard facts for the brief: the unit tier runs without network; IT uses the mysql runner (throwaway database); the
  syncer is not deployed in the lab; live checks are deferred to P-SYNC.

## Trial record (scripted steps)

RC-68 R1 implementer, to go into `scripted_steps_20261212/trial_record.md`:
- 191,940 subagent tokens, 65 tool calls, 818 s;
- 29 cells, 22 mutants, 0 first-run survivors;
- 2 STOPs:
  - cited WebDAV tests still asserted GETs at open;
  - the IT first draft had a wrong column and a SQLite fixture.
- Challenged facts: `.serena/project.yml` is absent in the worktree, so the brief's md5 step did not apply.
- Run `tx_stats.py` on the subagent transcript for the weighted cost, if it is still on disk.

## Deferred (carried into DONE)

At P-SYNC's syncer deploy:
- a live WebDAV sync with a failing file;
- a sync with a file deleted between listing and fetch;
- one prune run.

## Notes

- Prod queue (relay): RC-643 → RC-596/RC-626 → RC-68/745/746.
- Merged worktrees that can still be removed: the 14u list (`-rc650x*`, `-rc731xsw`).
- `.serena/project.yml` md5 in the main tree: `26876eb1f0c84ef9a0595b7e492d5eee`. The operator's `AGENTS.md`
  change stays unstaged.
