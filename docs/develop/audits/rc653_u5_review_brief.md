# RC-649 U5 / RC-653 diff review brief (lead, 2026-12-13, session 13c)

Reviewer: `codex-code-reviewer`, `TIER: complex`, **model `gpt-6.1-terra`** (operator model rule 2026-12-12: Terra
round 1, Neon round 2). Write findings incrementally to `docs/develop/audits/rc653_u5_diff_review_r1.md`: "Impact
checked" first, then each finding as UNIT / VERDICT / REASON / EVIDENCE (file:line) / SCOPE, then killed or
downgraded findings. Read-only; run no tests.

## Hard facts (verified by the lead this session)

- Worktree `/home/jo/rf/ragflow_go-rc649`, branch `rc649/u5`. Diff range `75a9a9654e..2edfe68419`: two commits,
  8 files, +1035/−15.
  - `9c04d6159f` publisher: `internal/service/document/document_dataset_update.go` (`revertStatusToggle`,
    new `statusInt`, `publishRevertedStatus`, `statusRevertTimeout` becomes a var plus `statusRevertPublishTimeout`),
    `knowledge_compile_status.go` (`publishKnowledgeCompileStatusChange` now delegates to the new
    `publishKnowledgeCompileStatusEvent`), tests `rc653_u5_status_test.go`, `rc653_u5_timeout_test.go`.
  - `2edfe68419` consumer: `internal/ingestion/knowledge_compile/consumer.go` (`isStatusEvent`, `documentStatuses`,
    status-winner classification in `processBatch`), tests `rc653_u5_test.go`, `rc653_u5_qdrant_integration_test.go`
    (`//go:build integration`), and `rc649_terminal_test.go` (O13b fixture seeds a `document` table at "0").
- CodeGraph index of the worktree synced this session. Implementer's impact: `revertStatusToggle` callers are
  `BatchUpdateDocumentStatus` and `updateDocumentStatusOnly` (`document_parse.go`); `publishKnowledgeCompileStatusChange`
  callers `document_dataset_update.go:177`, `document_parse.go:1152`. Serena was not run by the implementer; method-value
  references are unchecked (use Serena `find_referencing_symbols` from the main checkout if needed).
- Lead gate re-run at HEAD (fixed gate, `scripted_steps_20261212/u5_gate.sh`; the original `pins_check` lacked `local id`,
  which voided the mutant step, fixed by the lead): `go` ok (gofmt 8 files, both unit tiers, kc pins 12/12, ds pins 6/6);
  `qdrant` S8 1/1 PASS on qdrant-go; `mutants` 19/19 KILLED, table
  `/home/jo/rf/ragflow-go-lab/build-wp17/rc649u5-evidence/mutants.tsv`.
- Design: `docs/develop/audits/rc649_u5_delta_20261213.md` (§2 mechanism, §4 residuals, §5 lead addendum A1-A4) on top
  of `rc649_fix_design_20261211.md` §2.5. Brief with pin and mutant tables: `rc653_u5_implementer_brief.md`.
- Implementer deviations (lead accepts unless you show harm): S10g and S5/`doc_enabled` are RED on base, not GUARD as
  the brief said; S13 seeds a stored Wiki contribution but no merged Wiki page (doubles cannot hold one); `statusInt`
  now also maps an unparsable *new* status to 1 on the `res.Error` exit; extra mutant `ds-no-publish-warn`.

## Named questions

1. **Delta §4 + A4.** Does C2 (status winner reading non-"0" goes to completion with nil Variants) plus the corrective
   publish close F11 without reopening A0-4? Does the zero-chunk site (RC-708, `pipeline_executor.go:437-449`) reopen
   A0-4 beyond A1's subset argument (`reader.go:188-236`, `:282-324` vs `knowledge_compile_status.go:59-99`)?
2. **U4b consistency.** Are the S12 cells (status winner with a `doc_deleted` in the batch: missing → deleted, "0" →
   disabled, "1"/NULL → completed + replaced + navRetracted) consistent with U4b §1.1 rows 5 and 9
   (`rc672_u4b_design_20261212.md`)? Is `navRetracted` correct when `sawDisabled` but the row reads "1"?
3. **Revert exits.** In `revertStatusToggle`: is the published status right on each exit (res.Error → new status;
   RowsAffected>0 → previous, after store restores; RowsAffected==0 and nil engine → nothing)? Does the publish context
   (WithoutCancel of the caller's ctx, own 15 s timeout) behave when the caller's ctx is already cancelled? Any path that
   publishes twice (the toggle's own event plus the corrective) in a way the consumer mis-orders?
4. **Status read.** `documentStatuses` (`Table("document").Select("id","status").Where("id IN ?", ids).Scan`): correct
   against the real schema's `status` type (MySQL column type in `internal/entity/`), NULL handling, and a batch with many
   status winners (IN-list size bound)? The read is outside the dataset write lock: can a status change between the read
   and the write leave products wrong, and is that covered by the next event?
5. **Pin truth.** Flag any pin that could pass on a wrong implementation, and any nondeterminism (S10e uses a 300 ms
   restore timeout).

## Recorded gaps (do not report as U5 defects)

RC-670, RC-671, RC-673, RC-706, RC-707, RC-708, RC-709; delta §4 R1-R3; the U3/U4/U4b/U6 review gaps already recorded.

## Rules

Read-only. CodeGraph first (`codegraph explore/node/callers/impact`, run in the worktree), Serena for method values,
grep/read for literals. Verify every finding against the code before reporting it. At most two rounds.
