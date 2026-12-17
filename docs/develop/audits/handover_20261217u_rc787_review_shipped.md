# Handover 2026-12-17u (lab session): RC-805 and u5 review shipped; next M1-M5

This replaces 17t. **The next free register number is RC-810.** The 12c rules still apply: scripted steps, Sonnet
for coding agents, Terra or Sol for round 1, Neon for round 2. Run `python3 ~/.claude/tools/daily_budget.py`
before every launch (at 17u: weekly 90 %, exit 0).

## Done this session

- **Terra review r1** (Codex `gpt-6.1-terra`, high) over RC-805 u1/u2/u3 and u5. The verdict is **SHIP**. File:
  `rc787_kc_delete_fence_20261217/review_rc805_u5_diff_r1.md`. Raw Codex output: scratchpad, not kept.
  - **Defects:** none.
  - **Risk (Low, pre-existing):** finding 1, registered as **RC-809** (lab C). A panic in the user delete's
    `preStage` after `keeper.Add` leaves the delete leases renewing. The lead verified it at `user_delete.go:222`
    and `:301-346`; the base `c2d47af52d` has the same shape.
  - **Nits (test-only, not fixed):**
    - u2 `crud_delete_batch_test.go:62-64`: the SQLite SQL drops `FOR SHARE`. The lock-order test and the u1
      mutant `kc-u1-take-kb-read-not-locking` cover that.
    - u3 `user_delete_mysql_integration_test.go:138-141`: the `t.Fatal` path does not join the goroutine before
      `t.Cleanup` restores the seam. The race is only on a path that already fails; the lead verified it.
  - **Named questions, all answered "bites":**
    - The u2 assertion updates: the count `== len(ids)` and the full-sequence `DeepEqual`.
    - The u3 arming: it fails at `:140` if never armed, and it requires a lock wait, no 1213 error, and
      `ErrRecordNotFound`.
    - X5's real bite is `assertNoCompileRows(D)` after `DeleteTx`.
  - **Impact-check gap:** the main-tree CodeGraph index is stale against the branch tips, so the reviewer used grep.
    The production callers are `crud.go:658` and `user_delete.go:322`.
- **Trial record:** a section for u2, u3 and u5 plus this review was appended to
  `scripted_steps_20261212/trial_record.md` (handover 17t item 3, done).

## Next

1. M1-M5 per `merge_plan.md`, then the lab deploy (17q Next items 3 and 4). M0 is done.
   - M2 adds a `U=u5 mutants` run beside the u2 and u3 runs.
   - Before the deploy, run the read-only lab orphan count of kc rows with no knowledgebase row (design §7).
   - Push only with the operator's OK.
2. Optional: fix the two test nits during the merge, if the operator wants them fixed. They are not required to
   ship.

## Carried (unchanged from 17t)

- The K3/K4/D10b timing margins are not stress-tested; the populated-table lock plans are not measured; the U11c
  fork-guard release has no pin.
- `codegraph sync` in `-rc787u3`, and refresh the main-tree index. Keep the untracked `.serena/` in the rc787
  worktrees out of staging.
- The 17j carried list: RC-334 (e), RC-68, RC-748/749, RC-771, the U7d D3 mutant, RC-775 and RC-767.
- `Mythos_session` was not checked, and the RC-798 plan request is still unsent.
- `BeginRestoreLease` and `TouchRestoreLease` have no non-test caller. Whether they are dead API is open.
- A deadlock between two first takes in phase 2 is not pinned (the design adds no pin; it maps to busy).
- RC-809's prod twin is not checked, so there is no relay yet.
- The operator's `AGENTS.md` change stays unstaged.
- Session model: this was orchestration-only, and opus/high was not needed. Start M1-M5 at a lower effort unless a
  merge conflict needs reasoning.
