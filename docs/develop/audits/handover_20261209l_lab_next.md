# Handover 2026-12-09l (lab session): U3 closed by the merge commit; next is U4 (then U10, U11, U12, U14, U13a, U13, U15)

Supersedes 09k. 09g's facts and constraints still hold where they still apply.
- **Next free register number: RC-609.**
- The operator's instruction (finish U3 through the merge commit, seam tight) is **done**.

## Done this session
- **Freeze 3:** `refs/wp17/u3-end-code-3` = `11afe29b2` on T4 `4578af07d`.
  - A3 on T4: 63 new rows, all lab lines the fix batch rewrote, checked in code. 2 rows were restored by F7.
    0 unexplained. `remap_ids.py` now lists vanished keys (`--vanished-ok`).
  - Phase B round 3 (`u3-work/end/r3/`): green. `refs/wp17/u3-end-2` = `88148c47e`. Commit `cbe1080b4`.
- **Review round 2 (sol, the cap):** ACCEPT-WITH-FIXES, 6 Low (`review_u3diff_fix_sol_r2.md`). I verified all 6 at
  the code. Operator: "fix all 6".
  - Three pins tightened: F6 R2 cell asserts the name; F3 RUNNING cell requires COMPLETED; RC-602 has a 500 ms
    exactly-one window. Each mutant is red on the new test and green with T4's test as the control
    (`u3-work/fix/r2fix/run.out`).
  - Three doc lines fixed: L108 S3-C2 snapshot labels, L32 auto-parse condition, L108 tag citation `:312-327`.
  - Reviewer's out-of-diff SUSPECTED item → **RC-603 (C, provisional)**: a stopped or failed settle still publishes
    the compile and enrichment events. Intent is not established.
- **Freeze 4:** `refs/wp17/u3-end-code-4` = `abf2cff1a` on T5 `848a38697`.
  - A3 identical to T4.
  - Phase B round 4 (`u3-work/end/r4/`): all green; B4 red/skip == round 2 (RC-583 ruling).
  - `refs/wp17/u3-end-3` = `0635e64b1`.
- **Merge commit `4d904b8ed`** on `wp17/merge-v110`: tree T5, parents `72032afa8` and `43ee1ef65`. The
  `web/node_modules` symlink was removed first. **Not pushed.** Not merged back (that is U15).
- **Register:**
  - RC-592/593/594/602 now say FIXED in `4d904b8ed`.
  - RC-603 added.
  - Prod relay RC-604..RC-608 (all D, light check; commit `1227e6c74`); ack sent to prod.
- **Commits (main checkout):** `cbe1080b4`, `d90f45c43`, `1227e6c74`, `5469c7cbb`. Records: `u3_end_a3.md`
  (freeze 3/4 addenda), `u3_end_b.md` (rounds 3, 4, merge), `u3_end_gate_status.md` rev 5.

## Not verified / carried
- **No re-review of the round-2 fixes** (the cap). Their evidence is the lead's mutants and controls, plus Phase B round 4.
- **RC-603:** intent still open. Settle it at U14 or the next unit that writes `runTask`'s completion tail.
- **The web jest setup now lacks `web/node_modules`.** The symlink is gone from the worktree. B6-style runs use an
  archive copy with their own symlink (`b/r3/b6.sh`), so they are unaffected. Any direct `npx` in the worktree's
  `web/` needs the symlink re-created (`/home/jo/rf/ragflow-go-lab/web/deps-e0aeecf4/node_modules`) and removed
  before any commit.
- `AGENTS.md` in the main checkout was already modified before these sessions; it is not ours.

## Next, in order (PLAN.md unit table, `:333-345`)
1. **U4:** D8 `AccessibleE` callers, M3, fork `/retrieval` access (RV-1..RV-3). Read PLAN.md row U4 (`:333`) and its
   first step (a throwaway worktree at the tag) before anything else.
2. U10 (D6 redaction follow-up), U11 (`--port` fix), U12 (title boosts ^2, reindex needs the **operator OK**), U14
   (records; the pin gaps P1, P3, P4, P5, P7 and P2's other mutant are binding there; RC-603).
3. U13a (binary build), then U13 (deploy, §6; one `--migrate` with the old app stopped: the migrate lock name
   changed), then U15 (merge-back). Pushing and the prod-facing steps need the operator.
