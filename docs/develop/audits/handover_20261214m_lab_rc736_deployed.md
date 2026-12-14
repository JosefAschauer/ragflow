# Handover 2026-12-14m (lab session): RC-736 merged, deployed, FIXED; next unit to choose

This replaces 14l. Ledger 14m has the facts. Next free register number: **RC-744**.

The 12c rules still apply:
- scripted steps;
- `daily_budget.py` at the start, at fan-outs and at breaks;
- Sonnet for coding agents;
- Terra/Sol for round 1 and Neon for round 2.

## State

| Item | State | Next |
|---|---|---|
| RC-736 | FIXED (merge `74dfc53355`, binary `da02057a…` live on api, ingestor and admin); the API smoke passes on all three routes | The operator clicks a fork chunk page and an image in the browser (the API path is verified; the browser render is not) |
| RC-739 | Registered C: keyword search in a fork chunk list is a coded refusal; trigger "U4 lands" | U4 (`rc736_design.md`): record prod's `list_chunks` keyword request first |
| RC-741 / RC-742 / RC-743 | Registered C (`?id=` parity, `sortKnowledgeGraph`, web `display_img_id`) | — |
| RC-740 | A, test-only creator-scan pin | A separate small unit; the fix direction is in its entry |
| RC-738, RC-737, RC-732/734, X10, X8 follow-up | Unchanged from 14i | — |
| Worktrees `ragflow_go-rc736` (branch `rc736/reads`, merged) and `ragflow_go-rc736-gate` (detached) | Done | Remove both (`git worktree remove`; `rc736` holds an untracked `.serena/` and `.codegraph/` from the reviewer) |

## Next steps, in order

1. `daily_budget.py`.
2. Remove the two RC-736 worktrees.
3. Choose the next unit. The candidates by class: RC-740 (A, small), RC-737 (A, provisional), then the 14i list.
   RC-740 is the cheapest A, and it unblocks whole-package `internal/dao` runs. That makes it the default.

## Notes

- `.serena/project.yml` md5 is `26876eb1f0c84ef9a0595b7e492d5eee`. The operator's `AGENTS.md` change stays unstaged.
- The deploy backup is `ragflow-go-lab/backups/ragflow_server.pre-rc736-20261214T060049Z` (`40e04a03…`).
- Reusable post-deploy smoke: `audits/scripted_steps_20261212/rc736_smoke.sh`. It runs the retrieval for 3 datasets,
  the chunk list, both image routes, the graph and the log scan. Its token is read from the file, never printed.
- A gate run in a detached copy of the worktree (`WT=<copy>`) keeps mutants away from a tree under review. The runner
  serialises on `.unit.lock`, so a unit run next to it is safe; give it its own `EV`.
- Neon setup that worked (0 denials): pass the diff as files in the scratchpad, use `read_file` prefix rules for the
  worktree, the scratchpad and the evidence directory, and include the tool-limit line. Run time was about 10 min.
