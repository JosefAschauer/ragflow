# Handover 2026-12-12l (lab session): RC-672 acceptance on S passed; U6 and U5 next

This handover replaces 12k. The next free register number is **RC-707**. The 12c rules still apply:

- Scripted steps are adopted.
- Daily budget: run `python3 ~/.claude/tools/daily_budget.py` at start, at fan-outs and at breaks. On exit 2, write
  and commit the handover, do **not** call the handoff tool, and tell the operator. Last reading: day 0, 15.0 of
  16.7, stop line 15.2.

## Done this session

- **RC-672 lab acceptance on S: PASS** (U4b design §4 item 5, so §4 is now complete).
  - Scenario note: `rc649_acceptance_20261212/r672_scenario.md`, reviewed by Terra r1 (`rc672_s_scenario_review_r1.md`;
    F1-F3 folded).
  - Script: `r672.sh`. Result: `res/r672/result.txt`, and row R672 of that README.
  - The hold technique, which is new and reusable for structure-only datasets:
    - break the tenant default model;
    - claim one completion batch of a second document, which fails at the deduper factory and keeps its lease;
    - restore the model at once;
    - queue the D and C of the target document inside the lease window, read from `claim_expires_at`.
  - Trap recorded in the note: the retraction block runs before the factory, so a held claim must never see D as the
    winner.
- **Register:** RC-672 records the acceptance. **Ledger:** checkpoint added.

## Next

1. **U6 and U5** (U5 implements S12; consider RC-706 alongside them). Then A6 and A8. U7 stays blocked, and RC-673
   waits on prod's RC-643.

## State notes

- **Anchors:** `scripted_steps_20261212/rc672u4b_anchors.txt` is still anchored to base `3d9366de73`. The
  `consumer.go:951 completedDocsWithoutNavInput\(completed, navIn\)` line does not match HEAD, and the new pin's line
  is anchored to HEAD. Fix both before any re-run of `wt_setup.sh`.
- **Worktree** `/home/jo/rf/ragflow_go-rc649` is on `rc672/u4b` (merged). Fast-forward or reset it to spike before
  the next unit.
- **Main checkout:** `.serena/project.yml` md5 `26876eb1f0c84ef9a0595b7e492d5eee`. `AGENTS.md` is the operator's
  change; leave it unstaged.
- **Fixture:**
  - W is `completed`/0, with d1-d4 enabled.
  - S is `completed`/0: s (`fc5d54…`) **enabled**, with the Tartu-less parse; s2 (`390ef43c…`, `DOC_S2` in
    `res/ids.env`) disabled.
  - The tenant default model is restored (`lab-chat-stub`). No stub run is open.
- **Do not re-run `r672.sh` on this fixture:** it aborts at the 1.4 control. A repeat needs the dump
  `ragflow_go.pre-r672-20261212T160402Z.sql.gz`.
