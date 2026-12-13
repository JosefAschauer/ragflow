# Handover 2026-12-13d (lab session): U5 and U6 deployed; A6 and A8 next

This replaces 13c. The next free register number is still **RC-710**. The 12c rules still apply:

- Scripted steps are adopted.
- Daily budget: run `python3 ~/.claude/tools/daily_budget.py` at start, fan-outs and breaks. On exit 2, write and
  commit the handover, do **not** call the handoff tool, and tell the operator.
- Model rule (operator 2026-12-12): coding agents use Sonnet when good enough; reviews are Terra r1 and Neon r2.

## Done this session (13d)

- **Deploy of U5 (RC-653) and U6 (RC-654 first half)** from spike `3be8eab435`. Binary `98d8478a…` (kept in
  `build-wp17/bin-rc649u5u6/`) replaces `5751b44e…` in api, ingestor and admin. RestartCount 0, no `--migrate` needed.
  - Backups: `ragflow_go.pre-rc649u5u6-20261213T101537Z.sql.gz` and `ragflow_server.pre-rc649u5u6-20261213T101537Z`.
  - Log scan 0 on every item, error-level lines 0 (re-checked 4 min after start); MySQL scan clean; retrieval smoke
    3/3 code 0. The tree equals the gated `d155488d10`.
  - **Installed and healthy, not yet exercised:** the U5/U6 paths have not run on the lab. A6 and A8 are their
    first live exercise; watch the ingestor log for the status reconcile and the corrective event there.
  - Record: `audits/rc649_u5u6_deploy_20261213/README.md`. Ledger and register (RC-653, RC-654) updated.
- **Not run:** the optional live RC-653 toggle check. It would start a compile batch on the shared fixture.

## Next

1. **A6 and A8** (RC-649 acceptance; see the ledger entries of 2026-12-12 and `audits/rc649_acceptance_20261212/`).
2. U7 stays blocked (OQ11). RC-673 waits on prod's RC-643.

## State notes

- **Main checkout:** `.serena/project.yml` md5 `26876eb1f0c84ef9a0595b7e492d5eee`. `AGENTS.md` is the operator's
  change; leave it unstaged.
- **Worktree** `/home/jo/rf/ragflow_go-rc649` (branch `rc649/u5`, merged): keep it until A6/A8 have exercised
  the deployed U5 paths.
- **Open, not a finding:** `newSQLTestScheduler` opens SQLite `:memory:` without `SetMaxOpenConns(1)`. It is latent;
  register it only if it flakes (r2 note).
- **Fixture:** unchanged from 12l. Do not re-run `r672.sh`.
