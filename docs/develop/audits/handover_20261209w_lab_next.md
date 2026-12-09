# Handover 2026-12-09w (lab session): U14-D done; next is U14-R, then U14-V

Supersedes 09t, 09u and 09v. This file stands alone.
- **PLAN dir:** `docs/develop/audits/wp17_merge_plan_v110_20261207`.
- **wp17 worktree:** `/home/jo/rf/ragflow_go-wp17`, branch `wp17/merge-v110`.

## Done this session (U14-D)
- **wp17:** six doc-only commits.
  - The tip is **`0e2a67c02`**. They are `2a8f41087`, `c4374933e`, `1e460aeab`, `c7ad78c3c` and `0e2a67c02`, on top
    of U14-C's `3bc93af1a`.
  - The non-docs diff from `3bc93af1a` is empty.
  - The commits are not squashed, because the records cite their SHAs.
- **Record:** `PLAN dir/inputs/u14/report_docs.md`.
  - The checklist holds worklist items 1-21 plus every disposition and cite-check item, each with its evidence at
    the code.
  - The agent tables are `scratch_anchor_{a,b}.md` and `scratch_records.md`.
- **L77 locale jest pin:** 74/74 green, log `u14d_l77_jest.txt`.
  - It ran with a temporary `web/node_modules` symlink to `/home/jo/rf/ragflow-go-lab/web/deps-e0aeecf4/node_modules`,
    removed afterwards.
  - The worktree still has no symlink. Re-create it only for a run.
- **Sol r1:** `review_u14d_sol_r1.md` and `review_u14d_sol_r1_dispositions.md`.
  - Verdict APPROVE WITH CHANGES. All nine findings were accepted; U14-C was approved.
  - The doc fixes are in `1e460aeab` and `c7ad78c3c`. An advisor check added `0e2a67c02`: L30 now says a new fork
    column goes through the lab migrate hook, not a numbered ID.
- **`cite_check.py` was patched** (bounds check, AMBIG, L24 in the default sections, a changed filter from the blame
  revision). The U14-V baseline is `cite_check_{scoped,all,leftovers}_0e2a67c02.md`.

## Carried (binding)
- **Next free register numbers:**
  - **RC-617** is reserved for the L30 gap (the versioned-database fork column);
  - **RC-618** is reserved for sol #9 (the `DeleteTx` outer-transaction test);
  - the next free number is **RC-619**.
- **`AGENTS.md` in the main checkout is modified and not ours.** Leave it unstaged.
- **The operator still has not answered U10:** merge with amendment §11's gaps (F1, F3, F4), or continue.
  - F4 binds the next unit that touches `connectionClass`.
  - A "continue" changes code, so U14-V re-runs before U13a.
- **09o carried:** the U13 preflight queries and the F2 option. (The L29 items and the RV-2 MySQL cell are done.)
- **Reviewers:** Codex sol works. Neon is out until about 2026-12-12 23:00Z.
- **Tooling:** run wp17 tests and builds only through `PLAN dir/inputs/u3/wp17run.sh test|build`.
- **md5 of `.serena/project.yml`:** main `26876eb1f0c84ef9a0595b7e492d5eee`; wp17
  `d6814b433ff906ebda80e2aa1a5791a7`. Both are unchanged this session.
- **Worktree `ragflow_go-u14t`** (merged `wp17/u14-tests`) may be removed with `git worktree remove`.

## Next, in order
1. **U14-R** (main checkout, `spike/go-qdrant-rc1`; run `git diff` on the register before staging):
   - **Register:**
     - RC-614: add the reach paragraph (sol r1 C1: both reach changes, as L96 now states).
     - RC-617: the L30 gap. The class is open. Discriminator: is the lab database versioned when U13 runs
       `--migrate`, and does the merged tree declare a fork column the database lacks (check
       `knowledgebase.structure_published` first)? Both yes: B, gating U13a. Otherwise C.
     - RC-618: C, test-only, pre-existing. `TestDeleteUserTxDefersExternalCleanupUntilCommit`
       (`internal/service/user_delete_postcommit_test.go:53-60`) drives `DeleteTx` inside an outer transaction.
     - RC-68 and RC-494, narrowed.
     - The seven U6 rows (PLAN.md:369-376: RC-129, RC-397, RC-418, RC-458, RC-499, RC-501, RC-503), each answered
       "defect at the merged tree: yes/no".
   - **PLAN:**
     - the §8 F1 wording (W12): L23/L24 follow the code, both nil-engine branches;
     - the U14 row DONE line: U14-T `71a56c403`, `c2aabebc2`; U14-C `b69712df5`, `3bc93af1a`; U14-D through
       `0e2a67c02`.
   - **Ledger checkpoint.** Name the pre-existing vendored-cite drift from the U0 re-vendor (dispositions "All
     sections") as the next re-vendor's cite pass.
2. **U14-V** (read-only, on the final tip; `report_cite_check.md` "For U14-V" and its amendment):
   - **The six SUSPECTED engine-delete sites** against L23/L24's engine-delete rule:
     - `internal/ingestion/knowledge_compile/writer.go:1150,1967,1979,2006`;
     - `internal/ingestion/task/knowledge_compiler_wiring.go:635`;
     - `internal/ingestion/task/pipeline_executor.go:967`.
     - A gap gets a register entry, and its class decides any gate.
   - **The gap binding on U14-V:** no reviewer saw the post-review edits (`1e460aeab`, `c7ad78c3c`, `0e2a67c02`, the
     `cite_check.py` patch). Re-read those hunks at the code.
   - **The final verifier diff check** on the sections U14-C and U14-D changed.
   - **Record the final SHA for U13a.**
3. **Gate:** U13a waits for the operator's U10 answer.
4. **U13 (deploy).** Its DONE also names:
   - the Save-path runtime proof;
   - L68 `pipeline_replay.mjs`;
   - the R32 red-set gate;
   - the RC-617 preflight;
   - updating memory `feedback_rc3_server_start_does_not_migrate.md`. Its "new column needs one `--migrate`" is
     incomplete on the merged tree: a fork column needs a lab-hook step (L30).
5. **Then U15.**
