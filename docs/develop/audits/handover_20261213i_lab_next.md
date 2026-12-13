# Handover 2026-12-13i (lab session): RC-710 enumeration reviewed; gate and brief ready, launch the implementer

This replaces 13h. The next free register number is still **RC-713**. The 12c rules still apply:
- scripted steps;
- `python3 ~/.claude/tools/daily_budget.py` at start, fan-outs and breaks (on exit 2: commit the handover, no
  handoff tool, tell the operator). At 13i it read day 1, 0.0 of 16.7.
- Sonnet for coding agents when good enough;
- Terra r1 and Neon r2 for reviews.

## Done this session (13i)

- **Terra r1 on the churn enumeration:**
  - Codex said REQUEST CHANGES. After checking each finding against the code, the lead rates it APPROVE WITH
    CHANGES.
  - Three Medium findings, all verified and folded into `rc710_churn_enumeration.md` (see its "Review" section).
  - Record: `res/rc710/review_rc710_enum_terra_r1*.md` (raw log force-added).
  - One round only; the folds are additive corrections.
- **Gate:** `audits/rc649_acceptance_20261212/rc710_gate.sh`.
  - The `qdrant` and `mysql` paths were dry-run on the unchanged base. All green: qdrant 12 PASS, P0 3/3, F1c 1/1.
    Logs: `/home/jo/rf/ragflow-go-lab/build-wp17/rc710-baseline/`.
  - The `go` and `mutants` paths could not be dry-run, because the pins do not exist yet. The brief says a gate defect
    is a STOP.
- **Brief:** `audits/rc649_acceptance_20261212/res/rc710/impl_brief.md`, final, with the advisor's corrections:
  - impact analysis as step 0;
  - the allowed additive test edits;
  - M12 with P13 as its expected killer;
  - the gate-defect STOP.
- **Branch `rc710/fix`** is created in `/home/jo/rf/ragflow_go-rc710` at `4922fafa18`, which has a CodeGraph index.

## Next

1. **Run `daily_budget.py`**, then launch the `implementer` agent.
   - Model: sonnet.
   - The prompt points it at `impl_brief.md`. Read the brief first: it is the full instruction set.
   - Add only the reminder that the CodeGraph/Serena and review rules apply (CLAUDE.md "Code lookup").
   - **Log the stage numbers** for the scripted-steps trial (`scripted_steps_20261212/trial_record.md`, use
     `tx_stats.py`): tokens, calls, wall time, pins, mutants, STOPs, and reviewer findings by origin.
2. **Verify the hand-back:**
   - re-run `bash rc710_gate.sh go` and `mutants` yourself;
   - read `res/rc710/impl_report.md`.
3. **Terra r1 on the diff** (`codex-code-reviewer`, model gpt-6.1-terra stated explicitly). Fold the findings; the
   r2 goes to Neon if needed.
4. **Lab deploy** (`reference_lab_go_binary_deploy`) and the post-deploy smoke. Then re-run A6 S-1 (`a6.sh` steps
   0-2, re-take the references with d5) to close RC-649 A6.
5. U7 stays blocked (OQ11). RC-673 waits on prod's RC-643.

## State notes

- **Main checkout:**
  - `.serena/project.yml` md5 `26876eb1f0c84ef9a0595b7e492d5eee`.
  - `AGENTS.md` is the operator's change: leave it unstaged.
- **Worktree:** `/home/jo/rf/ragflow_go-rc649` is no longer needed; remove it when convenient.
