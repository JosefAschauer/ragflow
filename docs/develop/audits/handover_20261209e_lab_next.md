# Handover 2026-12-09e (lab session): U3-end Phase B passed on T2 (freeze 2); next is C1

Supersedes the "Next" section of 09d. The 09a-09d facts and operator decisions still hold (U3 reviewer = sol plus one
astra pass; this line is the only lab writer and the only register writer; ragflow-go-88 is closed). **Next free
register number: RC-584.**

## Operator instruction (2026-12-09, still binding)
- "Continue when the review is back and merge": finish U3 through the merge commit on `wp17/merge-v110`. U15 (merge
  back into `spike/go-qdrant-rc1`) waits for U4, U10-U14 and the deploy (PLAN §7).
- "Keep the seam tight": the U3 diff review checks every changed file in `internal/forkquery` and
  `internal/forksettings` (6 files, +10/−9 against `72032afa8`) and that `vision_sidecar/` is unchanged against
  `72032afa8` (0 files). Plan §3 coverage table.

## Done this session (Phase B, plan `inputs/u3/u3_end_plan.md` rev 3)
- **Round 1 on T1 `8d12085b8`:** B2 red, `TestEnrichmentRulesDigest`. Layer 5 r3e reworded a comment in
  `forkindex/enrichment.go`, a digest input, and its gate ran `forkrun` filtered. Everything else matched round 2.
- **Fix, Phase A:** digest re-recorded at version 5, no raise (`internal/ingestion/forkrun/enrichment_recovery_test.go:96-104`,
  staged). A3 re-run: one new row, explained. Verdict ids are positional, so they were remapped by key with
  `inputs/u3/a3/remap_ids.py`; 3,898 rows, 0 unexplained. Record in `u3_end_a3.md`, "Freeze 2 addendum". A5 carries.
- **Freeze 2:** **T2 = `01ed56d39b7334e0af01766ef542df646d8234e2`**, `refs/wp17/u3-end-code-2` = `dc649dae5`
  (`u3-work/end/b0_2.txt`). T2 differs from T1 by that one test file.
- **Round 2 on T2, every unit green** (record `inputs/u3/u3_end_b.md`; logs `build-wp17/u3-work/end/`, round 1 in
  `r1/`): B1 (LLD 20.1.8), B2 (189 ok, 0 FAIL, row 15 wire tests quoted), B3 (3 tiers rc 0), B5 (11 cells and 2
  standalone-command cells; negative control rc 1), B6 (jest == the 32 known, tsc == Q-4, vite rc 0, oxfmt baseline
  only, oxlint rc 0), B7 (three validator tests PASS). B4 passes **under a lead ruling that deviates from the plan's
  literal criterion**: 40 reds in 6 packages, all an absent service, fixture or font, with the same guards as at HEAD,
  checked mechanically. Registered as **RC-583 (C)**.
- Commits: `0f5bdf7e2`, `00120ec99` (the record, RC-583, the scripts in `inputs/u3/b/`).

## Facts for the next steps
- **Every carry is now against T2.** C1's carry is `git diff --name-only T2 <final>` ⊆ the named doc paths.
  `u3-work/end/bcheck.sh` defaults to T2; pass `T=<tree>` to override.
- **Lock-review fact (astra pass):** the three moved lab MySQL lock pins skip in the MySQL tier, as they did at HEAD
  (CREATE DATABASE): `TestAddColumnAcceptsAColumnAddedAfterItsCheckOnMySQL` (`internal/dao/add_column_mysql_integration_test.go`),
  `TestRunCreationRacingUserDeleteDoesNotDeadlockOnMySQL` and `TestConcurrentUserDeletesRetryAGapDeadlockOnMySQL`
  (`internal/service/user_delete_mysql_integration_test.go`). They have no run on the merged tree.
- **For C1's L-section and U15:** the enrichment digest pin hashes a `forkindex` file from a `forkrun` test; at the
  merge-back, recompute the digest from the merged files. Record the r3e gate gap (a filtered run missed a pin).
- **For U13's DONE:** the merged `deepdoc/native` code (`dla.go` session cache, `ModelInput`) is not exercised by any
  gate run here; the post-deploy PDF parse smoke covers it. Gate row 3b status for C2: "PASS under lead ruling,
  deviates from the plan criterion", and the operator report leads with it.
- Lesson repeated this session: the lead edited `b6.sh` while it ran and voided part of B6 round 1 (memory
  `feedback_no_edit_during_gate.md` already holds the rule).

## Next, in order
1. **C1** rebase-doc text (one implementer, opus; brief per plan row C1 and §0; disposition list R01-R43 in
   `inputs/u3/u3_end_c1_dispositions.md`). Into the new L-section: the A3 overrides, lost-pin notes, wiki-dirty unpinned
   cells, removed CLI flags, the digest re-record and its merge-back rule, and RC-583's tier gap. Sol review, cap two.
2. **C2:** `refs/wp17/u3-end` (create-only), with B0's two conditions re-checked; `u3_end_gate_status.md` rev 3.
3. **U3 diff review:** sol on `--remerge-diff`, one astra pass on the lock and transaction files (with the lock-pin
   fact above), the seam check.
4. **Remove the `web/node_modules` symlink** in `/home/jo/rf/ragflow_go-wp17/web`, then the merge commit.

## Not committed here
- `AGENTS.md` in the main checkout was already modified before these sessions; it is not ours.
