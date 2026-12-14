# Handover 2026-12-14r (lab session): RC-650 X10 complete (P10.5 pinned); next is a register pick

This replaces 14q. Ledger 14r has the facts. Next free register number: **RC-745**.

The 12c rules still apply:
- scripted steps;
- `daily_budget.py` at the start, at fan-outs and at breaks;
- Sonnet for coding agents;
- Terra/Sol for round 1 and Neon for round 2.

## State

| Item | State | Next |
|---|---|---|
| Lab binary | `1110a8b4…` unchanged (api, ingestor, admin) | Rollback: `backups/ragflow_server.pre-rc737-740-20261214T062842Z` |
| RC-650 X10 | All cells pinned. P10.5 = `TestRC650X10P105_PublishFailureIsLoggedNotRetried` (`internal/ingestion/service/rc650_x10_test.go`), 4/4 mutants killed, Terra SHIP | — |
| RC-732, RC-734, RC-737, RC-738-744 | C / FIXED as in 14q | Trigger only |
| X8 follow-up | The stale comment in `dropDatasetStoresAfterDelete` (`user_delete.go`) | Fold it into the next unit that touches that file |
| Test-fixture note | The X5/X10 logger cleanups do not restore `common.atomicLevel`/`Sugar` (`logger.go:162`, `:255`). Nothing in the package reads them | Fix only if a shared logger-capture helper is ever written |

## Next steps, in order

1. `daily_budget.py`.
2. Pick the next unit from `docs/develop/production_bug_register.md` by class. The 14i list has no open A/B items,
   so start with a sweep of the open entries (an `explorer` agent can do it):
   - list each open entry's class, its trigger state, and whether it sits on a census-used go-live route;
   - rank A, then B, then C items on the vision critical path.

   Choose one unit and design it before any code.
3. Any unit that touches `user_delete.go` carries the X8 comment fix.

## Notes

- Test runner: `WT=/home/jo/rf/ragflow_go bash docs/develop/audits/wp17_merge_plan_v110_20261207/inputs/u3/wp17run.sh
  test ./internal/<pkg>/ -run '^Name$' -v`. Pass the package path directly; `--test` before it fails with "no Go
  files in /src". Mutants: overlay a scratchpad copy with
  `BUILDER_EXTRA="--mount type=bind,src=<copy>,dst=/src/<path>,readonly"`.
- `.serena/project.yml` md5 is `26876eb1f0c84ef9a0595b7e492d5eee`. The operator's `AGENTS.md` change stays unstaged.
