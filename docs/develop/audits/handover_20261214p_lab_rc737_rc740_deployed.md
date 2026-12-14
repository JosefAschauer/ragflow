# Handover 2026-12-14p (lab session): RC-737 and RC-740 deployed; next unit from the 14i list

This replaces 14o. Ledger 14p has the facts. Next free register number: **RC-745**.

The 12c rules still apply:
- scripted steps;
- `daily_budget.py` at the start, at fan-outs and at breaks;
- Sonnet for coding agents;
- Terra/Sol for round 1 and Neon for round 2.

## State

| Item | State | Next |
|---|---|---|
| Lab binary | `1110a8b4…` (built at `81fd5119fc`) runs in api, ingestor and admin, 0 restarts | Rollback: `backups/ragflow_server.pre-rc737-740-20261214T062842Z` (`da02057a…`) |
| RC-737, RC-740 | FIXED and deployed; the read-route smoke passed | The X5 compile path was not exercised live (integration pins cover it) |
| RC-744 | C (provisional): a partial discard keeps the MAP state; trigger: a `DISCARD-FAILED` log line | Fix direction: delete MAP keys before compiled rows |
| RC-736 | FIXED and deployed | The operator does the browser click check (chunk page, image) |
| RC-739, RC-741-743 | C | — |
| RC-738, RC-732/734, X10, X8 follow-up | Unchanged from 14i | The next candidates, in the 14i order |

## Next steps, in order

1. `daily_budget.py`.
2. Choose the next unit from the 14i list (`handover_20261214i_*.md` and ledger 14i hold the order and the reasons).

## Notes

- The reusable smoke `audits/scripted_steps_20261212/rc736_smoke.sh` hardcodes an old scratchpad in `S=`: run a copy
  with `S` set to your own scratchpad. Its exit 1 comes from the last `grep` finding no admin warn line, not a failure.
- Integration pins that read `U7IT_QDRANT_URL`/`U7IT_RUN` skip under `QDRANT_CONFORMANCE_*`. Run them through the
  wp17run `mysql` runner with those env vars, as `rc736_gate.sh` `it_run` does, and sweep `*u7it<run>*` collections
  afterwards.
- `wp17run.sh build --go` with a warm Go cache takes under 30 s; check the binary's mtime and its hash against the
  live one before copying.
- `.serena/project.yml` md5 is `26876eb1f0c84ef9a0595b7e492d5eee`. The operator's `AGENTS.md` change stays unstaged.
