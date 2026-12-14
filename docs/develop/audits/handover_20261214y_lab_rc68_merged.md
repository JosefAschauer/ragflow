# Handover 2026-12-14y (lab session): RC-68 R1 + RC-745 reviewed, folded and merged

This replaces 14x. Next free register number: **RC-750**.

The 12c rules still apply:
- scripted steps;
- `daily_budget.py` at the start, at fan-outs and at breaks;
- Sonnet for coding agents;
- Terra/Sol for round 1 and Neon for round 2.

## State

| Item | State | Next |
|---|---|---|
| Lab binary | `1110a8b4…` unchanged | — |
| RC-68 R1 + RC-745 | **Merged.** `spike/go-qdrant-rc1` is at `1d00dde09d` (fold `224607d218`, README `5f76677da3`). Neon r2: SHIP WITH CHANGES, folded; 25/25 mutants. Register: FIXED in lab | Live checks at P-SYNC's syncer deploy (below). Worktree `/home/jo/rf/ragflow_go-rc68r1` is merged and can be removed |
| RC-747..749 | Registered; reply sent to prod | RC-747: the access check on `agent_id` in `AgentChatCompletions` is unread; read it only if the agent routes become census-used |
| RC-643 | Prod plan r1 FINAL recorded. OP1 (`Task.flow_id`) is a possible shared-schema change | Wait for prod's OP1 ruling |
| RC-383 | Blocked on operator question OQ-R383 | — |
| RC-411 | Not census-used | Last |
| RC-649 U7, RC-652, RC-654 second half, RC-653 residual | Blocked on OQ11 | — |
| X8 follow-up | Stale comment in `dropDatasetStoresAfterDelete` (`user_delete.go`) | Fold it into the next unit that touches that file |

**Next unit: none unblocked on a census-used route.** The current open-B index is the register's 14y paragraph.
- RC-383 is census-used but blocked on OQ-R383.
- RC-649 U7, RC-652 and RC-654's second half are blocked on OQ11.
- RC-643 OP1 waits for prod.
- The only unblocked items are RC-411 (not census-used; ranked last in 14v) and the RC-68 remainder (non-census
  connector skips, P-SYNC).

Ask the operator: answer OQ-R383 or OQ11, or start RC-411's enumeration. If there is no answer, RC-411's enumeration
(an audit, no code) is the default; its first step is impact analysis of the Go DeepDOC path that RC-411 names in its
register entry.

## Deferred (carried into DONE)

At P-SYNC's syncer deploy:
- a live WebDAV sync with a failing file (expect FAIL, then a retry that succeeds);
- a sync with a file deleted between listing and fetch (expect the server-log warning
  `source document no longer exists; skipped` and completion);
- one prune run.

## Notes

- **Neon runs.** The allowlist is `/tmp/claude-1000/s/709174232050/scratchpad/neon_settings.json`, which has
  `read_file` prefix rules for the worktree, the scratchpad, the audits and the evidence dir. The invocation is in
  the brief record `audits/rc68_sync_20261214/brief_review_diff_neon_r2.md`; its form is `agy -p … --model
  gemini-4-neon-high --sandbox --print-timeout 1400s --output-format stream-json --add-dir … --settings`.
- Prod queue (relay): RC-643 → RC-596/RC-626 → RC-68/745/746. Nothing new was relayed this session: the prod queue
  is unchanged.
- Merged worktrees that can be removed: the 14u list (`-rc650x*`, `-rc731xsw`) and `-rc68r1`.
- `.serena/project.yml` md5 in the main tree: `26876eb1f0c84ef9a0595b7e492d5eee`. The operator's `AGENTS.md`
  change stays unstaged.
