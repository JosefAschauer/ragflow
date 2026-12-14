# Handover 2026-12-14o (lab session): RC-737 FIXED; next unit to choose

This replaces 14n. Ledger 14o has the facts. Next free register number: **RC-745**.

The 12c rules still apply:
- scripted steps;
- `daily_budget.py` at the start, at fan-outs and at breaks;
- Sonnet for coding agents;
- Terra/Sol for round 1 and Neon for round 2.

## State

| Item | State | Next |
|---|---|---|
| RC-737 | FIXED (merge `e4fb8a86c8`) | It ships with the next lab binary (no deploy of its own) |
| RC-744 | C (provisional): a partial discard keeps the MAP state; trigger: a `DISCARD-FAILED` log line | Fix direction: delete MAP keys before compiled rows |
| RC-740 | FIXED, not yet in a lab binary | Ships with the next lab binary |
| RC-736 | FIXED and deployed | The operator does the browser click check (chunk page, image) |
| RC-739, RC-741-743 | C | — |
| RC-738, RC-732/734, X10, X8 follow-up | Unchanged from 14i | The next candidates, in the 14i order |
| Worktree `ragflow_go-rc737` (branch `rc737/mapkey`, merged) | Done | Remove it (`git worktree remove --force`; it holds untracked `.codegraph/`, `.serena/`, `.cache/`, `bin/` and the build mount points) |

## Next steps, in order

1. `daily_budget.py`.
2. Remove the `ragflow_go-rc737` worktree.
3. Consider a lab binary build and deploy: RC-740 and RC-737 are merged and not yet deployed. Use the reusable smoke
   `audits/scripted_steps_20261212/rc736_smoke.sh`.
4. Choose the next unit from the 14i list.

## Notes

- Integration pins that read `U7IT_QDRANT_URL`/`U7IT_RUN` skip under `QDRANT_CONFORMANCE_*`. Run them through the
  wp17run `mysql` runner with those env vars, as `rc736_gate.sh` `it_run` does, and sweep `*u7it<run>*` collections
  afterwards.
- Run a mutant against the committed fixture, after every test edit; Terra caught a mutant run that predated a fixture
  change.
- `.serena/project.yml` md5 is `26876eb1f0c84ef9a0595b7e492d5eee`. The operator's `AGENTS.md` change stays unstaged.
