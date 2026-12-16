# Handover 2026-12-16f (lab session): V6 harness hardening done; operator decisions 1 and 3

This replaces 16e. The next free register number is **RC-777**. The 12c rules still apply:
- scripted steps;
- Sonnet for coding agents;
- Terra or Sol for round 1, Neon for round 2.

Run `daily_budget.py` before every launch. In 16f it said ok: weekly 69 %, headroom +12.8.

## Done this session

- **Operator decisions:**
  - Decision 1: the deploy-plan review gap is accepted.
  - Decision 3: RC-767 is not measured on `music` now. Its trigger stays armed.
  - Pick: the V6 script hardening.
- **V6 harness hardening** (`9fa0572be7`): review findings F5, F6, F8 and F10 are folded into
  `audits/rc649_u7_deploy_20261216/v6_*.sh`.
  - A run now refuses an evidence directory whose `result.txt` exists. Pass `EVD=<fresh dir>` for any new run.
  - Live stub runs: A-T 15/15, A-D 11/11, A-F 10/10 (`u7deploy-evidence/v6_hardening_20261216/`).
  - Terra r1: SHIP WITH FIXES. Both findings are folded. Details are in `results.md` and the 16f ledger checkpoint.
- **RC-383 prod status** recorded in the register (`38339c3f8f`): the qwen-vl instances are removed, MinerU is kept,
  and the symptom is open in prod. Prod was told.
- The 16f ledger checkpoint is written.

## Waiting

- Prod may relay a candidate: 91 documents stamped `artifact_enrichment_version 7.vlm1` while the VLM host is dead.
  Register it as RC-777 when it arrives with a class and its reach.

## Next (ask the operator)

No open A. Open B: RC-68's remainder (P-SYNC) and RC-411; neither is actionable. Candidates:
1. Worktree cleanup (the 14u list, `-rc68r1`, `-u7`, all merged) and MEMORY.md compaction.
2. F3's `scan` gap (a failed `docker logs` read counts as 0 markers). It is a small script fix.

## Carried

- RC-68's deferred live checks at P-SYNC.
- RC-748 and RC-749: their prod classes.
- RC-771's lab residual.
- The optional U7d D3 mutant.
- RC-775's RC-644 marker scan and variant snapshots, at its trigger.
- RC-767's real-dataset measurement, which needs the operator's OK.
- The operator's `AGENTS.md` change stays unstaged.
