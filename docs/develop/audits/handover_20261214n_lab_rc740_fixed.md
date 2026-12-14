# Handover 2026-12-14n (lab session): RC-740 FIXED; next unit to choose

This replaces 14m. Ledger 14n has the facts. Next free register number: **RC-744**.

The 12c rules still apply:
- scripted steps;
- `daily_budget.py` at the start, at fan-outs and at breaks;
- Sonnet for coding agents;
- Terra/Sol for round 1 and Neon for round 2.

## State

| Item | State | Next |
|---|---|---|
| RC-740 | FIXED (merge `1380f203e0`); whole-package `internal/dao` is green | It ships with the next lab binary (no runtime change, no deploy of its own) |
| RC-736 | FIXED and deployed (14m) | The operator clicks a fork chunk page and an image in the browser (the API path is verified; the browser render is not) |
| RC-739 | C: keyword search in a fork chunk list is a coded refusal; trigger "U4 lands" | U4 (`rc736_design.md`): record prod's `list_chunks` keyword request first |
| RC-741 / RC-742 / RC-743 | C | — |
| RC-737 | A, provisional | The next unit by default |
| RC-738, RC-732/734, X10, X8 follow-up | Unchanged from 14i | — |
| Worktree `ragflow_go-rc740` (branch `rc740/scan`, merged) | Done | Remove it (`git worktree remove --force`; it holds untracked `.codegraph/` and `.serena/`) |

## Next steps, in order

1. `daily_budget.py`.
2. Remove the `ragflow_go-rc740` worktree.
3. Choose the next unit. RC-737 (A, provisional) is the default, then the 14i list.

## Notes

- A new gate script must not copy `rc736_gate.sh`'s RC-740 `KNOWN_FAIL` tolerance. That script is frozen evidence.
- `.serena/project.yml` md5 is `26876eb1f0c84ef9a0595b7e492d5eee`. The operator's `AGENTS.md` change stays unstaged.
- Reusable post-deploy smoke: `audits/scripted_steps_20261212/rc736_smoke.sh`.
