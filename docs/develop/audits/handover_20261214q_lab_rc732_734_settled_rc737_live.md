# Handover 2026-12-14q (lab session): RC-732/734 settled as C; RC-737 first-compile regression smoke; X10 next

This replaces 14p. Ledger 14q has the facts. Next free register number: **RC-745**.

The 12c rules still apply:
- scripted steps;
- `daily_budget.py` at the start, at fan-outs and at breaks;
- Sonnet for coding agents;
- Terra/Sol for round 1 and Neon for round 2.

## State

| Item | State | Next |
|---|---|---|
| Lab binary | `1110a8b4…` unchanged (api, ingestor, admin) | Rollback: `backups/ragflow_server.pre-rc737-740-20261214T062842Z` |
| RC-732, RC-734 | C settled (`40756acba9`). RC-734 claim check done, RC-732 trigger added, RC-734 leak confirmed live | Trigger only |
| RC-737 | FIXED, deployed. A first X5 compile on `1110a8b4` shows no regression (`audits/rc737_live_compile_smoke_20261214.txt`). The overwrite case and the discard were not reached live; pins and mutants cover them | — |
| RC-744, RC-738, RC-739, RC-741-743 | C | — |
| **X10** | `audits/rc650_x10_pin_map.md`: every cell is pinned except P10.5 | **Next unit:** one unit pin in `internal/ingestion/service` (below) |
| X8 follow-up | The stale comment in `dropDatasetStoresAfterDelete` (`user_delete.go`) | Fold it into the next unit that touches that file |

## Next steps, in order

1. `daily_budget.py`.
2. **X10 / P10.5:** "publish failure after DONE: logged, nothing retried". `publishPendingCompileEvent`
   (`internal/ingestion/service/ingestion_service.go`, around 1693-1706 at 14b) deletes the staged event before it
   publishes and only warns on error. No test drives a failing `PublishCompleted`.
   - Steps: impact (CodeGraph callers of `publishPendingCompileEvent`) first; then a pin that drives a failing
     publish and asserts the staged event is gone, the warning is logged and nothing is retried; then a killed mutant
     (e.g. a retry or a re-stage).
   - Run it with `wp17run.sh` `--test ./internal/ingestion/service/...`. The review is regular tier (test only).
3. Then pick from the register by class. There are no open A/B items in the 14i list after X10.

## Notes

- The X6 compile smoke can be reused: copy `ragflow-go-lab/build-wp17/rc650x6-evidence/lead/smoke/x6_smoke.sh` and
  `mkpdf.py`, then set `O=` to your scratchpad. `setup` is enough for a compile; `switch` is X6's dirty check. End
  the stub run (`STUB end $RUN`) and delete the dataset afterwards.
- `.serena/project.yml` md5 is `26876eb1f0c84ef9a0595b7e492d5eee`. The operator's `AGENTS.md` change stays unstaged.
