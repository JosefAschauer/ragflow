# Handover 2026-12-12k (lab session): U4b and RC-699 merged and deployed; RC-672 lab acceptance next

This handover replaces 12j. The next free register number is **RC-707**. The 12c rules still apply:

- Scripted steps are adopted.
- Daily budget: run `python3 ~/.claude/tools/daily_budget.py` at start, at fan-outs and at breaks. On exit 2, write
  and commit the handover, do **not** call the handoff tool, and tell the operator. Last reading: day 0, 14.0 of 16.7,
  stop line 15.2.

## Done this session

- **Merged** `rc672/u4b` (`79d64bd454`) into spike as `ec2f045219` (`--no-ff`). The Go tree equals the gated commit, so
  the branch gates carry over.
- **Deployed** binary `5751b44e…` (U4b with RC-705, and RC-699) to api, ingestor and admin. Record:
  `audits/rc672_u4b_deploy_20261212/README.md`.
  - LLD 20.1.8; the help of all four modes prints usage.
  - No `--migrate`: the delta is `knowledge_compile` only.
  - Backups: DB `ragflow_go.pre-rc672u4b-20261212T154932Z.sql.gz`; binary `ragflow_server.pre-rc672u4b-…`
    (`2956b9f6…`).
- **A2 re-run on the fixed binary: PASS**, including the corrected (ii): 0 old-literal lines and exactly one fold
  line, with `claim_attempts` 1. The pre-fix run moved to `res/a2_prefix_2956b9f6/`.
- **Log, data and smoke checks:** the §4 log scan is all zero (apart from the one expected fold line), the MySQL scan
  is clean, and the retrieval smoke gives 3/3 code 0.
- **Register:** RC-672, RC-699, RC-700 and RC-705 now record merge and deploy.
- **Design:** §2.5 pin **S12** added to the fix design (`rc649_fix_design_20261211.md`), from U4b design §3.3.
- **Trial record:** the U4b fix rounds are logged (3 cycles, all caught by review).

## Next

1. **RC-672 lab acceptance on S** (`c6bad93d…`, `doc_struct.txt`, group [knowledge_graph]), using the `a2.sh` hold
   technique.
   - Enable S's document first; it is disabled.
   - Design the scenario first: a `doc_deleted` then a `doc_completed` of the same document in one batch (re-parse
     while the ingestor is held or down). Then check that stale structure rows and markers are stripped
     (U4b design §1.1).
   - Write a short scenario note before the script.
2. **Then U6 and U5.** U5 implements S12; consider RC-706 alongside U5/U6. Then A6 and A8. U7 stays blocked, and
   RC-673 waits on prod's RC-643.

## State notes

- **Anchors:** `scripted_steps_20261212/rc672u4b_anchors.txt` is still anchored to base `3d9366de73`. The
  `consumer.go:951 completedDocsWithoutNavInput\(completed, navIn\)` line does not match HEAD, and the new pin's line
  is anchored to HEAD. Fix both before any re-run of `wt_setup.sh`.
- **U4b design §4 DONE:** items 1-4, 6 and 7 are done. Item 5 (acceptance on S) is Next 1.
- **Worktree** `/home/jo/rf/ragflow_go-rc649` is on `rc672/u4b` (merged); fast-forward or reset it to spike before the
  next unit.
- **Main checkout:** `.serena/project.yml` md5 `26876eb1f0c84ef9a0595b7e492d5eee`. `AGENTS.md` is the operator's
  change; leave it unstaged.
- **Fixture:** W `completed`/0, with d1-d4 enabled. S is kept, with its document disabled. No stub run is open.
