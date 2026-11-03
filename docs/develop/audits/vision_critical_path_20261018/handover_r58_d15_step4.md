# Handover R58: D15 (upstream v1.0.0-rc3) from the migrate dry run (written 2026-11-03)

Read first: `handover_r56_d15_after_merge.md` (state, decisions 1-8, commands) and `handover_r57_d15_step3.md`
(throwaway MySQL recipe, remaining steps). Same rules as R56.

## State

- Worktree `/home/jo/rf/ragflow_go-rc3`, branch `lab/d15-rc3`, tip `b592289f3`. Nothing merged into
  `spike/go-qdrant-rc1`, nothing deployed, the lab runs rc2.
- R57 step 1 (R56 step 3, plan §12.2 apply-parser-config support slice) is DONE:
  - Enumeration and design `d15_apply_parser_config_enum.md` (r2; codex gpt-6-astra two rounds, SHIP WITH FIXES
    both, cap reached: `review_d15_apply_parser_config_r1.md`). Option A: the fork row gets the dataset's upload
    snapshot (table-column and vision keys kept exactly as the row has them; replace, not merge);
    `parser_id` = a port of the fork's `get_parser`; a change the fork PATCH would reset (method, OCR override,
    template groups) is applied only to documents without parse output, parsed ones are counted in the new
    response field `reparse_required_documents`; no purge, task, counter or enrichment write; one transaction in
    L18 order. The fork-profile settings page now offers the dialog (fork wording, skipped count).
  - Implementation `57e98c0aa` (implementer; impl record with 46 killed mutants:
    `d15_apply_parser_config_impl.md`), grant re-check fix `2b45fc94e`, pin fix `b592289f3`. Diff review
    `review_d15_apply_parser_config_diff_r1.md` (astra r1 + sol r2, SHIP WITH FIXES both, applied, cap reached).
  - Verified by the main agent: `go-lab-test.sh ./...` 155 packages ok; the new grant pin's mutant killed. By the
    implementer: integration MySQL race pin `TestForkApplyRacingUploadAndPatchDoesNotDeadlockOnMySQL` passed on
    a throwaway MySQL; web jest 180 pass (`setting/index.test.tsx` is rc3's own load failure).
  - Known gaps (record in L38): lock duration of the apply on a large fork dataset unmeasured; the `parser_id`
    write path has no MySQL concurrency pin (locktest cannot express a re-write of a held row); English-only
    strings.
  - Follow-ups (lab, pre-existing, not the production register: the fork is right): uploads into fork datasets
    choose `parser_id` through `resolveDocumentParser`, which diverges from the fork's `get_parser` (images,
    emails, case, `.dps/.dpt`); mislabelled parsed files will show up in `reparse_required_documents`. Fork
    admission runs only naive/general PDF and EPUB.

## Next, in order (unchanged from R57 items 2-4)

1. §8.6 migrate dry run on a copy of the lab DB in a throwaway MySQL (R57 recipe plus the copy; pre/post
   per-tenant checks, marker `v1.0.0-rc3.dev7`, fork tables unchanged, `ingestion_task` duplicates 0 already
   checked) and §8.7 answer worker on the migrated copy. Run `TestConcurrentMigratesRunOneAfterTheOtherOnMySQL`,
   `TestMigrateStopsWhenItsLockSessionDies`, `internal/forkquery/route/store_mysql_integration_test.go` on the
   same DSN; expect the stale owner-`user_tenant` fixture class.
2. §8.9 codex `TIER: complex` review of the whole branch (`7030143dd..lab/d15-rc3` and `03c124615..lab/d15-rc3`,
   including the apply slice), cap 2. Then ASK the operator for the deploy window (§9).
3. Records: ledger checkpoint, L38 (rc3 decisions, the §7a correction from R57, the apply slice: anchors
   `document_apply_parser_config.go`, `fork_apply_parser_config.go`, `forksettings/apply_dataset.go`; pins from
   the impl record; the stale `TestApplyDatasetParserConfigRefusesForkDatasets` mentions in
   `d15_invariant_verification.md` L31/L111 are superseded), memory `project_rebase_history`, register sweep.
