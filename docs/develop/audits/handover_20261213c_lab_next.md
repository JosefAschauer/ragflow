# Handover 2026-12-13c (lab session): U5 merged, deploy of U5 and U6 next (operator-approved)

This replaces 13b. The next free register number is **RC-710**. The 12c rules still apply:

- Scripted steps are adopted.
- Daily budget: run `python3 ~/.claude/tools/daily_budget.py` at start, fan-outs and breaks. On exit 2, write and
  commit the handover, do **not** call the handoff tool, and tell the operator.
- Model rule (operator 2026-12-12): coding agents use Sonnet when good enough; reviews are Terra r1 and Neon r2.

## Done this session (13c)

- **U5 (RC-653) merged** into spike as `d155488d10`. Fix commits `9c04d6159f` (publisher) and `2edfe68419` (consumer);
  S8 pin fixes `292e78662a` (r1 F1) and `c2f5e2a90c` (r2 F2). Ledger and register (RC-653) updated.
- **Gate defect fixed** (`e2bcca68a1`): `u5_gate.sh` `pins_check` lacked `local id`, which voided the mutant step. The
  other gates are not affected.
- **Evidence** (lead re-run at `c2f5e2a90c`): `go` ok (kc 12/12, ds 6/6); `qdrant` S8 PASS; mutants 21/21 KILLED
  (`/home/jo/rf/ragflow-go-lab/build-wp17/rc649u5-evidence/mutants.tsv`). New mirror mutants `qd-status0-no-retract` and
  `qd-status1-no-merge`, each killed by its own S8 cell.
- **Reviews:** Terra r1 `audits/rc653_u5_diff_review_r1.md` and Neon r2 `..._r2.md`, plus a lead resolution. The
  findings were test-only; no production defect was found. The F2 fix is unreviewed (round cap).
- **Operator decision (2026-12-13):** "Merge + deploy" for U5 and U6 together.
- **Post-merge check:** `u5_gate.sh go` with `WT` set to the main checkout, at `d155488d10`. Result: gofmt ok, both
  unit tiers ok, kc 12/12 and ds 6/6 (evidence `rc649u5-evidence/merged/`).

## Next

1. **Deploy U5 and U6 together** (spike tip at or after `d155488d10`). Follow the memory recipe
   `reference_lab_go_binary_deploy.md`:
   - Build with `wp17run.sh build --go` into `build-wp17/bin-rc649u5u6`. Check `ld.lld` 20 and run help for
     `--api --ingestor --admin --migrate`.
   - Preflight: count active `ingestion_task` rows **and** `task` rows with progress < 1
     (`feedback_deploy_preflight_task_rows.md`).
   - Dump the DB, stop api/ingestor/admin, back up the binary, install it via `.new` plus a rename, and
     `up -d --no-deps --pull never --force-recreate api ingestor admin`.
   - Check sha256 inside each container and `RestartCount`.
   - No `--migrate` is needed: neither U5 nor U6 changes entity, migration, schema or `internal/agent/templates`.
     Re-check this with `git diff --name-only` over the deployed range.
   - After the swap: retrieval smoke on Psychology, music and TCM, and a log scan for `byte drift|traceback|panic`.
   - Optional live check of RC-653: toggle a test document's status and watch the consumer converge.
2. Then A6 and A8. U7 stays blocked. RC-673 waits on prod's RC-643.

## State notes

- **Main checkout:** `.serena/project.yml` md5 `26876eb1f0c84ef9a0595b7e492d5eee`. `AGENTS.md` is the operator's
  change; leave it unstaged.
- **Worktree** `/home/jo/rf/ragflow_go-rc649` (branch `rc649/u5`, merged): keep it until the deploy is verified.
- **Open, not a finding:** `newSQLTestScheduler` opens SQLite `:memory:` without `SetMaxOpenConns(1)`. It is latent;
  register it only if it flakes (r2 note).
- **Fixture:** unchanged from 12l. Do not re-run `r672.sh`.
