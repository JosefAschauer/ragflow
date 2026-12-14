# Handover 2026-12-14g (lab session): X6 brief ready; implementer next

Replaces 14f. Next free register number: **RC-737**. The 12c rules still apply:
- scripted steps;
- `daily_budget.py` at the start, at fan-outs and at breaks;
- Sonnet for coding agents;
- Terra/Sol for round 1, Neon for round 2.

Ledger 14g has the facts.

## State

| Unit | State | Next |
|---|---|---|
| X6 (RC-650 + RC-735) | Brief `audits/rc650_x6_implementer_brief.md` and gate `scripted_steps_20261212/x6_gate.sh` are committed. The base dry run is green. Terra brief r1 was folded (`86596164ce`). Worktree `/home/jo/rf/ragflow_go-rc650x6` (branch `rc650/x6` at `3fe6c9f38e`) is CodeGraph-indexed | Launch **one Sonnet `implementer`** (background) on the brief. Its prompt names the brief, the worktree, the gate, the code lookup rules and the fixed command list. When it reports: rerun the gate's `unit`, `qdrant`, `go` and `mutants`, then read the diff. The diff review goes to a **strong reviewer, concurrency pass**, with the binding narrow question (step 3.2: does the MAP base compare close (a), including X5's partial puts, and do P6.11a-c bite?). Then merge, deploy, and the smoke from the brief's "Lead DONE list" (lab chat stub; operator OK before any paid LLM) |
| RC-736 (B provisional) | Unchanged: the fork chunk list answers 500 | Rank it after X6. First check whether the web chunk page reaches it |
| RC-732/734/735, X10, X8 follow-up | Unchanged from 14d. RC-735 rides X6 | — |

## Notes

- `.serena/project.yml` md5 `26876eb1f0c84ef9a0595b7e492d5eee`. The operator's `AGENTS.md` change stays unstaged.
- The evidence directory is `/home/jo/rf/ragflow-go-lab/build-wp17/rc650x6-evidence/` (the dry run is in `dryrun/`).
- Merged worktrees that can be removed: `-rc650x1`, `-rc650x1b`, `-rc650x2`, `-rc650x2b`, `-rc650x3`, `-rc650x4`,
  `-rc650x5`, `-rc650x7`, `-rc650x8`, `-rc650x9`, `-rc731xsw`.
