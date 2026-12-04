# Lab handover 2026-12-04 (r) → next lab session

Supersedes `handover_20261204q_lab_next.md`. Its carried-forward open items still apply, except those settled
below. The runtime was **not** touched: the lab still runs T3a with `image_model: stub`. No forwarder was started and
nothing has been paid.

## Done since (q)
- **Operator answers** (`9b7d39490`, `p_parsers_20261202/t3_enum/ENUMERATION.md` 6.2):
  - Q-B option 1: one paid smoke parse of one fixture.
  - Q-D (i): per-run `chat-cloud-egress`.
  - Q-E yes. Phase 8 and the cap raise are NOT approved.
  - Q-C is still open: ask it with the Phase 8 cost estimate.
  - The operator approved the L28 amendment text as written (RUNBOOK §1). The lead reads usage with a free
    `GET https://openrouter.ai/api/v1/key` before and after the run (RUNBOOK §4).
- **Smoke runbook:** `p_parsers_20261202/t3_smoke/RUNBOOK.md` (final `b2b360850`), plus `t3lab.sh` and
  `t3_smoke_lab.py`.
  - Model `qwen/qwen3-vl-235b-a22b-instruct` (production's figure default) through OpenAI-API-Compatible instance
    `t3-cloud`, with base `https://openrouter.ai/api/v1` and no key. The key is the ingestor's image key file.
  - Fixture `oracle_t1/t1-figures.pdf`: 2 figures, at most 6 SDK attempts, well under $0.01.
  - Reviews:
    - round 1, sol: do not ship (`review_sol_r1.md`);
    - round 1, Neon: reject (`review_neon_r1.md`);
    - round 2, Neon: APPROVE WITH CHANGES (`review_neon_r2.md`), changes applied in `b2b360850`.
  - The review cap is reached. The remaining risk is recorded at the end of RUNBOOK's R section (pre-existing).
- **Operator trial:** use agy `gemini-4-neon-high` for the next code reviews; the operator wants to know how well it
  performs. Invocation: memory `reference_agy_neon_headless_review.md`.
  - So far: round 1 matched sol on both blockers and found 3 true extras. It missed one sol finding and made one
    harmless false claim.
  - Round 2 resolved the r1 findings cleanly and found 3 valid new issues.
- **Register:**
  - `7524f6ea4`: RC-442 (D, a cancel lost through the flag TTL) and RC-443 (D, the skill generator swallows the
    max_errors abort).
  - `24613e13b`: RC-439 fixed in prod `46fdb3775` (invariant 306); RC-444 (D, multi-file `bash -n`); RC-445 (D, the
    word-split PYTEST override).
  - Tally: D 100, all records 453. Prod was told each RC id.

## Next (lab)
1. **Run the paid smoke exactly as `t3_smoke/RUNBOOK.md` says** (operator-approved; one parse, never re-run).
   - Environment: `T3_WORK` is a fresh scratch directory. `T1_PASSWORD_FILE` is
     `/tmp/claude-1000/-home-jo-rf-ragflow-go/b53be991-fd56-429b-9c47-573cf0cd3725/scratchpad/t1sec/t1-password`
     (present on 2026-12-04; if gone, stop and ask: re-registering creates another user that needs the admin login
     to delete).
   - Preflight state read on 2026-12-04:
     - `ingestion_task`: only COMPLETED (194), FAILED (16) and STOPPED (4);
     - `memory_task`: 0 rows;
     - knowledge-compile backlog and inflight: 0;
     - the oracle owner row's defaults are empty.
   - Record the run in `t3_smoke/README.md` with the logs and the usage before and after. Add the L28 amendment to
     `docs/develop/go_lab_rebase_prompt.md` after the Gate T paragraph, in the same commit. Add a ledger checkpoint.
   - After the run, give the operator the Phase 8 cost estimate together with Q-C.
2. **Reviews:** the next code or diff review goes to agy Neon (operator trial). Keep comparing it with sol where both
   run.
3. Still waiting: the re-vendor waits on RC-417. The operator still has to decide the P-PARSERS text-layer unit, the
   RC-430/432 unit, the oracle user and the migrator question.

Foreign: the 4-line `AGENTS.md` change from another session, never staged.
