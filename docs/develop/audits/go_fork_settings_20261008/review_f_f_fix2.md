# Re-review of Gate F-f fix round 2 — uncommitted diff on 673b65b5c (2026-10-11)

Reviewer: codex gpt-6.1-sol (profile: default); every finding verified against the code by the codex-code-reviewer
agent (Claude). Codex output:
`/tmp/claude-1000/-home-jo-rf-ragflow-go/7640e619-4c36-492c-8672-7660fe70647e/scratchpad/codex-ff3/codex_ff3_7640e619.out`
(exit 0, read-only sandbox; `git status` unchanged afterwards apart from this file).

Scope: working-tree diff incl. untracked files (`scratchpad/ff/ff3.diff`, 3659 lines). Inputs: `review_f_f.md`,
`review_f_f_fix.md` (N1-N5), `f_f_report.md` "Fix round 2", `vision_sidecar/canonical_plan.py:306-319`
(`effective_vision_config`), fork `document_api.py:1569-1650` (`_run_sync`, read-only).

## Status of N1-N5

| # | Status | Evidence |
|---|---|---|
| N1 | FIXED for the save-time state, pinned (positive case) | `AnyDocumentVisionEnabled` (dao/fork_profile.go:343-362) = any fork row whose own `enable_vision_rag` is truthy (`forksettings.Truthy`, Python `bool`): an explicit `false` opt-out is not truthy, an absent/null doc key is not, documents without a fork row are skipped (their runs read the dataset config; same rule as propagation, fork_vision_settings.go:494-497). Matches `effective_vision_config` (dataset value wins when not None; doc false opt-out wins over the dataset; with a null dataset flag the doc's own value stays). Called only when the dataset flag is null/absent (fork_vision_settings.go:174), inside `UpdateConfig`'s callback with `tx` (fork_routes.go:396-398), i.e. after the knowledgebase and profile rows are locked; it is a plain SELECT with no row lock, so no L18 inversion against `applyForkVisionToggle` (profile read, then document row) or propagation. Deviation recorded (go_lab_rebase_prompt.md:1484). Pin: "unset dataset flag, a document enables vision" (fork_vision_settings_test.go:225). No pin for the opt-out/absent cases (a mutant treating any non-nil value as on would survive). Residuals: F2, F3. |
| N2 | FIXED, pinned | `vision_adaptive_scope` in `visionRunKeys` (fork_vision_settings.go:90); "null adaptive scope" (test :350). |
| N3 | FIXED as described, pinned; one regression (F1) | `refuseNullVisionKeys` checks only changed keys (:105-114); `inheritedKeys` (:118-127) keeps the record's quantization / sparse mode+model when the dataset value is null/absent (`want`, :349-355), used by the drop decision and the record. A record can disagree with a document's effective config for an inherited key, but only as it already did before the save (the save does not change that key), except in F1. |
| N4 | FIXED, pinned | `ordered` (document_ingest.go:102-131) keeps request order of started documents and toggle-only completed ones; the loop (:164-178) stops at the first failure, as the fork's per-document loop (`update_by_id` with the toggle, then `DocumentService.run`) stops. Delete=true has no toggle-only entries, and `PrepareForkReparseWith` refuses before any write. Pin `TestIngestEnableVisionRAGInRequestOrder`. |
| N5 | FIXED, pinned | sidecar.go:186-196 re-reads the generation on a `VisionSettingsMismatch` and returns `ErrSettingsChanged` when it moved; a failed re-read keeps the mismatch (the pre-N5 result). Pin `TestIndexReportsAMismatchAfterAGenerationChangeAsSuch`. |

Earlier findings 1-7 of `review_f_f.md`: no regression found (Codex and verifier).

## Findings

| # | Severity | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|
| F1 | Medium (data-dependent) | internal/service/dataset/fork_vision_settings.go:90, 105-127, 195 | Regression of the N3 narrowing: on a vision dataset whose stored `vision_sparse_mode` is null, a change of `vision_sparse_model_id` passes the null guard (the model id is not in `visionRunKeys`, and the stored null mode is no longer checked because it is unchanged) and passes `VisionAdmission`, which reads the null mode as `off` and ignores the model; `PlanVisionGuard` then wipes the sparse vectors (`newModel != oldModel`, dataset.go:209-211) and the record keeps `sentence_transformers` + SPLADE (inherit). A parsed document whose own mode is `sentence_transformers` then computes the effective pair `sentence_transformers` + the new model (dataset non-null model wins, mode from the document) and its run refuses `vision:sparse_model` — the route admitted, and ran a store step for, a change the run refuses by name, which is exactly what `decideForkVision` exists to prevent. Before fix round 2 the merged-config guard refused this save. Needs a stored null sparse mode on a vision dataset (lab count 0; the TCM production import is next). | When `vision_sparse_mode` is inherited (unset in `next`), refuse a change of `vision_sparse_model_id` by name (send a sparse mode with it), before any side effect; pin with a document whose own mode is `sentence_transformers`. | VERIFIED (code path; Codex also ran the fork's admission functions on the before/after configs) |
| F2 | Low | internal/dao/fork_profile.go:346-362; internal/service/document/fork_document_update.go:466-484 | N1 is decided only at save time: a document toggle to `enable_vision_rag:true` on a dataset with a null flag (Ingest / StartParse toggle, `applyForkVisionToggle`, which reads the profile without locking it) is never judged against the record. Concurrently (toggle commits after the save's predicate read) or simply later (save with no enabled document keeps the record, e.g. `int8`, and skips the quantization step; a later toggle enables a document), the document's run computes the dataset's new value (`binary`) against the recorded `int8` and fails `VisionSettingsMismatch`. Fail-closed (no wrong write), needs a null dataset flag (lab: 0 of 26). | Optional: record it with the N1 deviation, or refuse a document toggle to true while the dataset flag is null and the record differs from the dataset's effective settings. | VERIFIED (code path); race not executed |
| F3 | Low | internal/service/dataset/fork_vision_settings.go:174-195 | On the N1 path `VisionAdmission(effective)` reads the dataset's `vision_retrieval_id`; when that is null/absent (likely on a dataset whose flag is null) every vision-key change is refused `vision:model_ref`, while the documents' runs use their own reference (null dataset key) and are admitted. Over-refusal only; F13's rewrite does not fire on a null flag (fork_routes.go:116), so ordinary saves are unaffected. | Optional: name the deviation, or refuse with a message telling the operator to set the dataset's flag and reference. | VERIFIED (code path) |

Rejected Codex finding: "N5 discards generation-read failures and the lost-lease mapping" (sidecar.go:193). A failed
re-read returns the `VisionSettingsMismatch` that `earlySettingsCheck` had already determined — the result before N5,
which also returned it without `leaseError`; the mismatch is real and deterministic, so redelivery would meet it again.
No regression, not a defect.

## Tests touched

Not run by this review (read-only; Codex's `build.sh --test` attempt stopped at "office_oxide native library not found"
in its sandbox). Implementer reports the unit tier green (42 packages) and H01-H06 plus re-targeted F/G mutants killed.
Missing pins: F1 (document with its own sparse mode), N1 opt-out/absent document values.

## Verdict

SHIP WITH FIXES — N1-N5 are fixed and pinned; F1 is a regression the N3 narrowing introduced (admitted change the run
refuses, after a sparse wipe) and should be closed before the TCM import brings null-key profiles in; F2 and F3 are
fail-closed residuals of the null-flag rule that can be recorded. Codex's verdict: SHIP WITH FIXES.
