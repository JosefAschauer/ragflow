# Lab handover 2026-12-07t → next lab session

Supersedes `handover_20261207s_lab_next.md`. The following stay binding in full:
- 07s's "Waiting on the operator" and "Next" item 1, with RC-553 now done (below);
- 07n's "Open risks carried";
- the facts of 07s back to 07i;
- the binding facts of 07h back to 06m, as listed in 07s.

## Done this session

- **Upstream GA `v1.1.0` = `43ee1ef65`** (tagged 2026-12-07). It was fetched as a single tag; local `origin/main` is
  unmoved (`f038ee3be`). The next lab package is therefore **WP17**, the merge to this tag. Step 1 is a read-only
  delta rerun; step 2 is the merge plan with an astra review before any hunk.
- **Delta rerun design** `audits/upstream_delta_v110_20261207/DESIGN.md`, r3. Its hard facts:
  - 716 and 161 commits;
  - 117 conflicts, 13 of them new;
  - RC-555 closes at the merge;
  - `dao/sync_task.go` is identical at the tag. The rest of RC-68's path is not checked; U6 checks it.
  - The conflict counts are 104 in both, 2 gone and 13 new.

  Approach: every package row is fully re-explored at `HEAD`. The 12-01 `merged.tsv` is used only as the
  `rescore_diff` control, and every `replaces` flip is adjudicated by the lead.
- **Reviews:**
  - Neon r1 (`review_design_neon_r1.md`, 484 s): REVISE, 6 of 7 valid. The `%h` drift is not live.
  - Neon r2 (`review_design_neon_r2.md`, about 7 min): APPROVE WITH CHANGES, 5 of 5 valid, all applied in r3.
  - The design review cap is reached; the next round is on the report.
- **Register:** RC-553 production status set to fixed (`4fa452081`, relayed by prod; commit and branch checked
  read-only). Commit `359b2587c`. Prod was acked.

## Next (lab)

1. **Implement the r3 tooling list** (DESIGN §Tooling changes) in the copied scripts in
   `audits/upstream_delta_v110_20261207/`. Only the `DELTA_TIP` swap is done so far, and `map_units.py` still reads
   it at import time, which r3 says to move into `main()`. Then rewrite `BRIEF.md` and `BRIEF_U6.md` for
   `43ee1ef65`.
2. Run D1. Its stop conditions: residual 0, merges 0, 117 conflicts.
3. Run the D2 explorer batches (12-01: 463 rows, 9 batches, `explorer` agents; prefer CodeGraph) and U6 in parallel.
   Then D2b R-del, D3 with the `rescore_diff` adjudication, D4 and D5.
4. One Neon round on the report, then WP17 step 2 (the merge plan, astra).
5. Prod pendings unchanged: RC-535, RC-534's rename half, RC-543, RC-545.
6. Register: RC-410's entry says "Lab: FIXED and deployed 2026-12-06 (R1)" (register ~line 7069), but the triage A
   list (line ~233) still lists it as A. Settle A → DONE the way RC-417 was, after reading the entry for a deferred
   check, and commit the register on its own.

## Process notes

- Neon runs this session: 2. The total count since 2026-12-07 is not verified: the earlier 07 handovers give no `n/3`.
  This session's two runs were both reported to the operator.
- The Neon settings for the report round are in `/tmp/claude-1000/s/649270977674/scratchpad/neon_settings.json`.
  They include the `git merge-tree`, `rev-list`, `merge-base` and `ls-tree` allow rules, plus a `read_file` rule for
  the repository.
- Register sweep: this session found no fork-side defect (design-only work).
- Memory: the `& echo` trap is item 5 of `feedback_shell_wait_traps.md`. A notice went to prod.
  - Design r1: 484 s, 6 of 7 valid, no false claims. Its unique finds were the stale briefs, the unmapped
    `datasetartifact/`, and `merge.py` exiting 0 on UNSETTLED.
  - Design r2: about 7 min, 5 of 5 valid. Its unique finds were the `write_sets.py` `[1:]` drop, the `merge-tree`
    exit 1, and the `replaces` column name.
- Trap: do not use `cmd & echo` inside a `run_in_background` Bash call. The task "completes" at once, and the real
  process runs detached; this session waited on its pid instead.
- One `sed -i` was used on the audit script copy `write_sets.py` (an import line), against the Edit/Write rule.
