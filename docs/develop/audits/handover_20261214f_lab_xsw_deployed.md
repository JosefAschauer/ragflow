# Handover 2026-12-14f (lab session): X-SW deployed; X6 brief next

Replaces 14e. Next free register number: **RC-737** (RC-736, the fork chunk list's 500, was registered this session). The 12c rules still apply: scripted steps, `daily_budget.py`
at start, fan-outs and breaks, Sonnet for coding agents, Terra/Sol for round 1, Neon for round 2. Ledger 14f has the
facts.

## State

| Unit | State | Next |
|---|---|---|
| X-SW (RC-731 + RC-733) | **FIXED and deployed** (`3d88a3bb8f`, binary `9275ecf0…`). Gate rerun by the lead, Terra r1 SHIP, smoke green. Register entries updated | none. Worktree `/home/jo/rf/ragflow_go-rc731xsw` (branch `rc731/xsw`, merged) can be removed |
| X6 | Page revision 3 (`249ee0caf0`). Unblocked: the fork switch now works on the lab, so P6.1/P6.2 can go through a real switch | Write the X6 implementer brief and gate the way X-SW's were (scripted steps, cells, mutants, ALLOW list), give it a Terra review, then launch one Sonnet implementer in a new worktree (`/home/jo/rf/ragflow_go-rc650x6`, `codegraph init` right after creating it). Step 3.2 (the MAP base compare) is the binding narrow question of X6's diff review: a strong reviewer, concurrency |
| RC-732/733/734/735, X10, X8 follow-up | RC-733 is closed with X-SW; the others are unchanged from 14d | — |
| RC-736 (new, B provisional) | The chunk list of a fork document answers HTTP 500, because the bounded engine refuses an ordered or matched search | Rank it against X6. Not designed yet: first check whether the web chunk page reaches it |

## Notes

- The smoke scripts are kept in `/home/jo/rf/ragflow-go-lab/build-wp17/rc731-evidence/`: `repro_switch.sh` and
  `vision_switch_smoke.sh`. The chunk-list API refuses fork datasets, so the vision smoke reads text rows from
  qdrant-go at `172.20.0.2`.
- `.serena/project.yml` md5 `26876eb1f0c84ef9a0595b7e492d5eee`. The operator's `AGENTS.md` change stays unstaged.
- Unchanged: the orphan collection `…_d1dedb1d…` on qdrant-go (the operator's call). Merged worktrees that can be
  removed: `-rc650x1`, `-rc650x1b`, `-rc650x2`, `-rc650x2b`, `-rc650x3`, `-rc650x4`, `-rc650x5`, `-rc650x7`,
  `-rc650x8`, `-rc650x9`, `-rc731xsw`.
