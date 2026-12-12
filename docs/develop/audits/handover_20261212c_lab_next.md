# Handover 2026-12-12c (lab session): U3 merged; scripted steps adopted; daily budget rule

Supersedes 12b. The next free register number is still **RC-698**.

## Operator decisions this session (binding)

- **Scripted steps adopted** in both lab and prod (`project_scripted_steps_trial.md`, updated; prod notified and
  acked). The operator still wants **proof of time and credit savings at no quality cost**. The proof design with
  pass thresholds is in `scripted_steps_20261212/trial_record.md` → "Proof design". **U4 is the proof stage**: build
  it scripted and measure it with `scripted_steps_20261212/tx_stats.py` on the implementer transcript. Compare against
  U3a (148k weighted per pin, 65k per mutant, 1.38 min per pin).
- **Daily budget (new, both sessions):** at most 1/6 of the weekly limit per budget day
  (`feedback_daily_weekly_share.md`). Run `python3 ~/.claude/tools/daily_budget.py`:
  - at session start, before each fan-out, and at each break before the handoff;
  - on **exit 2**, write and commit the handover, do **not** call the handoff tool, and tell the operator.
  - Last reading: budget day 0, 6.0 of 16.7 points. The day ends about 01:40Z.

## State

- **RC-649 U3 merged** into `spike/go-qdrant-rc1` at `88da33ce4c`: U3a `128000d5b3`, U3b `227dfcfb12`, U3c
  `40c866d6ef`, U3c-f1 `0ae737558e`. The merged non-docs tree is byte-identical to the gated `0ae737558e`. Not pushed.
  **Not deployed to the lab yet.**
- Reviews:
  - U3 r1 (Sol): F1 High, fixed in U3c.
  - U3c r1 (Sol): F1 Medium and F2 Low, fixed in U3c-f1.
  - U3c r2 (Sol; Neon quota was out until about 23:00Z): **SHIP**.
  - Recorded gaps (Low, round cap reached):
    - R2-1: a kind switch away from a Failed view causes one redundant refetch. The Running path already does the
      same; an optional fix is `key={kind}` on `DatasetStructureView`.
    - R2-2: Running → Start has no jest row of its own.
- Trial data so far:
  - U3c: 0.55M weighted, 2 brief-origin defects.
  - U3c-f1: 171k weighted, 0 STOPs, 7/7 mutants killed on the first run, 1 brief error challenged by the implementer.
  - The lesson is recorded: brief facts need the same care as code, and every brief now carries a "challenge the
    brief" section.
- Prod relay recorded in the register (`0e4358de34`): IMG-alt chosen over rule IMG for inv 329.
- `.serena/project.yml` md5 is `26876eb1f0c84ef9a0595b7e492d5eee`, unchanged. `AGENTS.md` is the operator's change
  and stays unstaged. The tsc baseline is 69.

## Next

1. **Lab deploy of U3** (`reference_lab_go_binary_deploy.md`):
   - Run design §4's queue check first: the preflight counts `task` rows (`feedback_deploy_preflight_task_rows.md`).
   - Build with `wp17run.sh`.
   - The `claim_attempts` column needs `--migrate` with the app stopped (`feedback_rc3_server_start_does_not_migrate.md`).
   - The web bundle changed, so follow the bundle recipe and the 0-page-error load check.
   - Then a smoke retrieval per test dataset, and a log scan for `byte drift|traceback|panic`.
2. **U4 (§2.4)**, scripted, as the trial's proof stage. Copy `u3cf1_gate.sh` with new names, and write an anchors
   file. The brief carries the "Challenge the brief" section (template: `rc649_u3cf1_implementer_brief.md`).
3. Then U4b (RC-672), U6 and U5. U7 stays blocked. RC-673 waits on prod's RC-643 fix.
4. Neon takes round-2 reviews again once its quota is back (check `*.err`).
