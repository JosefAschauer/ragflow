# Handover 2026-12-12j (lab session): U4b (RC-672) reviewed and fixed, ready to merge; merge and deploy next

This handover replaces 12i. The next free register number is **RC-707**. The 12c rules still apply:

- Scripted steps are adopted.
- Daily budget: run `python3 ~/.claude/tools/daily_budget.py` at start, at fan-outs and at breaks. On exit 2, write
  and commit the handover, do **not** call the handoff tool, and tell the operator. Last reading: day 0, 14.0 of 16.7,
  stop line 15.2.

## Done this session

- **Diff review of U4b**, all rounds in `audits/rc672_u4b_diff_review_r1.md`:
  - **r1, Codex Sol: APPROVE-WITH-FIXES.**
    - F1: a wiki-only completion of an unrelated document lost its nav once a replaced document made the batch skip
      the early return. A regression of `497351a772`.
    - F2: accepted; U3 pins it.
  - **F1 fix, `86c15cf5c5`.** Brief `audits/rc672_u4b_f1_fix_brief.md`. Pin `TestRC672U4WikiOnlyBystanderKeepsNav`.
  - **r2, Codex Terra: REJECT on R2-F1**, lead-confirmed. The F1 exemption kept the nav of a document disabled in the
    same batch, `[X(d), C[wiki](d)]`. A disabled doc's dirty Wiki replace publishes `["wiki"]`
    (`knowledge_compiler_wiring.go:211-212`, `:456`). Round cap reached.
  - **Operator decision: scoped fix, round 3.**
  - **Round-3 fix, `79d64bd454`:** a sorted `navRetracted` set (D or X seen in the batch) feeds the nav exemption;
    `replaced` stays D-only. Pin cell `disabled_then_wiki`.
  - **r3, Codex Terra: APPROVE.**
- **Branch `rc672/u4b`** in worktree `/home/jo/rf/ragflow_go-rc649`: `497351a772` → `86c15cf5c5` → `79d64bd454`,
  clean. Gates on `79d64bd454`:
  - `go`: lead re-run ok, 4/4 pins.
  - `qdrant`: 25/25 PASS, 0 SKIP.
  - `mutants`: 22/22 KILLED (`mutants.tsv`; the pre-r2 patches are backed up in `mutants_pre_r2/`).
  - Evidence: `/home/jo/rf/ragflow-go-lab/build-wp17/rc672u4b-evidence/`.
- **Registered:**
  - **RC-705:** wiki-only nav removal, pre-existing reach. Fixed on the branch, not merged.
  - **RC-706:** `[X(d), C[wiki](d)]` is not retracted (structure side, pre-existing, SUSPECTED effect). Its
    unchanged-Wiki nav variant takes the early return and is RED on every commit. Open.
- **Docs commits:** `f3ed2d0f8d`, plus this handover's commit (review r3, register updates).

## Next

1. **Merge `rc672/u4b` (`79d64bd454`) to spike and deploy it together with RC-699** (`543c08ae8e`). DONE §4 items 3-7:
   - check the ingestor help and `ld.lld`;
   - the **required** `a2.sh` re-run and the §4 log scan on the fixed binary: zero old-literal lines, exactly one
     `claim folded unacked inflight entries to the backlog head` line with `claim_attempts` 1;
   - retrieval smoke and the log scan.
   Deploy recipe: memory `reference_lab_go_binary_deploy`.
2. **RC-672 lab acceptance:** S (`c6bad93d…`, `doc_struct.txt`), using the `a2.sh` hold technique. Enable the document
   first.
3. **Register:** RC-672, RC-700 and RC-705 entries (merge and deploy commits). Add S12 to the U5 binding note.
4. **Then U6 and U5** (U5 adds pin S12; consider RC-706 alongside U5/U6), then A6 and A8. U7 stays blocked, and
   RC-673 waits on prod's RC-643.

## State notes

- **Anchors:** `scripted_steps_20261212/rc672u4b_anchors.txt` is anchored to base `3d9366de73`. The line
  `consumer.go:951 completedDocsWithoutNavInput\(completed, navIn\)` no longer matches HEAD, and the new pin's line is
  anchored to HEAD. Fix both before any re-run of `wt_setup.sh`.
- **Scripted-steps trial:** the U4b fix rounds are not yet logged in `trial_record.md`. Record them as 3 fix cycles,
  all caught by review and none by the gates. The prod session updated `project_scripted_steps_trial.md` with its
  inv329 result.
- **Main checkout:** `.serena/project.yml` md5 `26876eb1f0c84ef9a0595b7e492d5eee`. `AGENTS.md` is the operator's
  change; leave it unstaged. Worktree `.serena/project.yml` md5 `56e15ee7985e21f78940983d68935e8f`.
- **Fixture:** W and S are kept, and no stub run is open. DB dump from 12g:
  `ragflow-go-lab/backups/ragflow_go.pre-rc649a7a2-20261212T132246Z.sql.gz`.
