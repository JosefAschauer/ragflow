# Handover 2026-12-12b (lab session): U3 built and reviewed; trial summarized; WAITING on the operator

Supersedes 12a. The next free register number is still **RC-698**.

## State

- **RC-649 U3.** Worktree `/home/jo/rf/ragflow_go-rc649`, branch `rc649/build`. Not merged or pushed.

  | Stage | Commit | Review |
  |---|---|---|
  | U3a | `128000d5b3` | U3 r1 (Sol), `rc649_u3_diff_review_r1.md`: 1 High (F1, UTF-8 byte cut), folded into U3c and verified. Codex's other 3 findings were killed or downgraded with reasons. |
  | U3b | `227dfcfb12` | same as U3a |
  | U3c | `40c866d6ef` | U3c r1 (Sol), `rc649_u3c_diff_review_r1.md`: **F1 Medium** (`useRunEndEffect` misses Failed → Start/Completed; verified by the lead, brief-origin) and **F2 Low** (the rune-cut pins should assert exactly 4000 runes and a prefix). Both are open. |

  U3c's gates are all green and 13 of 13 mutants were killed. The evidence is in
  `/home/jo/rf/ragflow-go-lab/build-wp17/u3c-evidence/`.
- **Scripted-steps trial.** Files are in `docs/develop/audits/scripted_steps_20261212/`: `wt_setup.sh`, `u3c_gate.sh`
  (go, web, bundle, fmt, mutants), `load_bundle.py`, the anchors file and **`trial_record.md`**, which holds the
  numbers and the verdict.
  - Summary as given to the operator: U3c used 96.9k tokens and 47 calls, against U3a's 278k and 146.
  - Per mutant the cost was flat; per pin it was down about 45 %.
  - Defect yield did not change. The Medium came from the lead's brief.
  - Recommendation: keep both items, and measure next on a stage of U3a's size. Prod adoption waits for the operator.
- tsc baseline is now **69** (base `227dfcfb12` counted 2026-12-12). The 61 figure in memory is out of date.
- `.serena/project.yml` md5 is `26876eb1f0c84ef9a0595b7e492d5eee`, unchanged. `AGENTS.md` is the operator's change
  and stays unstaged.

## Next

1. **Wait for the operator's reading of the trial summary** (binding, `project_scripted_steps_trial.md`). If prod is
   to adopt it, relay to prod by SendMessage naming that memory file, and update the memory.
2. U3c fix round (U3c-f1), regular tier. It can reuse `u3c_gate.sh` with new names.
   - F1: in `use-run-end-effect.ts`, also fire when the previous status is Failed and the new one is neither Running
     nor Failed. Add a jest pin with these rows: Failed → Start fires, Failed → Completed fires, Failed → Failed does
     not, Failed → Running does not. Add a mutant that restores the Running-only check.
   - F2: the rune-cut tests assert exactly 4000 runes and a prefix of the input.
   - Round 2 of the review goes to Neon. Check its quota in `*.err` first; the reset was around 12-12 23:00Z.
3. Merge U3 (a, b, c and the fix). Before a lab deploy: design §4's queue check, and `--migrate` with the app stopped
   (`claim_attempts` column).
4. Then U4 (§2.4), U4b (RC-672), U6 and U5. U7 stays blocked. RC-673 waits on prod's RC-643 fix.
