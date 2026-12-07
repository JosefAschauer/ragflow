# P-RC267 U6 diff review, sol r1 (2026-12-07)

Reviewer: codex gpt-6.2-sol (profile: default; Codex app 0.174.0, read-only sandbox; tree left unchanged)

Scope: `git diff d47f7d1d9 c1af5a6f1 -- . ':!docs/develop/audits/prc267_go_plan_20261205/u7_design.md'`
(commits 63e07fb09, 1c4f9bfa3, c1af5a6f1; 30 files, +2112/-320). Every finding below was re-checked against
the code at c1af5a6f1 by the orchestrating reviewer.

## Impact checked

CodeGraph CLI for call paths; `git grep` at c1af5a6f1 for confirmation (index stale after the edits).

| Symbol | Production callers / readers at c1af5a6f1 |
|---|---|
| `qdrant.VisionCollectionNames(t, kb, gen)` | `Client.VisionDocumentImageIDs`, `Client.DeleteVisionDocumentPoints`, `Client.SetVisionDocAvailability` (vision_lifecycle.go:128,163,210); `planForkVisionSteps` (fork_vision_settings.go:372, gen from the `kb.VisionGeneration` row read) |
| `Client.DropVisionCollection(t, kb, gen)` | `forkrun.dropOwnedVisionCollection` (purge.go:390, gen parsed from the listed name); `runForkVisionSteps` (fork_vision_settings.go:489, `steps.generation`) |
| `VisionDocumentImageIDs`, `DeleteVisionDocumentPoints` | `purgeDocumentAt` only (purge.go:141,166) |
| `Client.SetVisionDocAvailability` | `forkrun.SetVisionDocAvailability` only (purge.go:329) |
| `forkrun.SetVisionDocAvailability` | document_dataset_update.go:146,217; document_parse.go:1019 |
| `Client.ListCollections` | `forkrun.DropDatasetVisionCollections` only (purge.go:362) |
| `EnginePurger.PurgeDocument` / `purgeDocumentAt` | Guard.Purge (purge.go:582) via dataset delete, user delete (user_delete.go:582), connector and document delete/reset/parse guards; runner.go:435; sweep fork_document.go:450. `purgeDocumentAt` only from `PurgeDocument` (purge.go:97). All production `EnginePurger` literals set `DB: dao.DB` (user_delete.go:582, purge.go:458, fork_document.go:140). |
| `forkrun.DeleteDatasetLegacyVision` | crud.go:619 (before the row txn); user_delete.go:459,475 (deleteExternalData, before the row txn) |
| `forkrun.DropDatasetVisionCollections` | crud.go:777 (`dropVisionCollectionsAfterDelete`, called at :756 after the txn closes at :753); user_delete.go:617 (`dropDatasetVisionAfterDelete`, called at :175 after the txn) |
| `DatasetService.deleteDataset` | `DeleteDatasets` only (crud.go:515) |
| `forkrun.DropDatasetVision`, `Client.DropDatasetVision` (deleted) | zero Go callers; stale prose only (recorded G8) |

Literal generation 0: the only production `VisionName(..., 0)` left is `internal/forkquery/labdata/selection.go:29` (U10).

## Findings

| # | Severity | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|
| U6-DIFF-01 | Low | internal/service/dataset/crud_vision_delete_test.go:312; internal/admin/user_delete_vision_test.go:276 (vs u6_design.md:217) | Both U6-R2-03 pins cancel the request context inside the first post-commit listing, not "already cancelled when the row transaction commits" as §7 binds; a mutant that returns early from the post-commit drop when `ctx.Err() != nil` at entry (before `WithoutCancel`) passes both pins. M25/M29 (drop under the request context) are killed, so the production code is right; the pin cell is narrower than specified. | Cancel at the commit boundary (e.g. a gorm commit/after-delete callback on the last row statement, or a seam between the txn and the drop) and add the "entry check" mutant; or record the narrower cell as a deviation. | VERIFIED |
| U6-DIFF-02 | Low | docs/develop/audits/prc267_go_plan_20261205/u6_implementation.md:311 | §6 still reads "Deviations (for the lead to rule on)"; the lead's acceptance of D1-D7 (D1 no vision call without a knowledgebase row; D5 uncapped user-delete warning) is not recorded. U6-01 (record-only, :340) and U6-02 (first-failure batch, :60) are recorded. | Add the ruling line to §6 (and the design's §6 rulings line). | VERIFIED |

No Critical/High/Medium finding.

### Narrow questions

1. **Production code vs L1-L5 + §7: PASS.**
   - Single generation read: `PurgeDocument` (purge.go:88-98) reads once via `datasetVisionGeneration` (purge.go:102-113, `Pluck` with bound `id = ?`, `Limit(1)`), only when `visionLifecycle() != nil`, and passes the same value to `VisionDocumentImageIDs` (:141) and `DeleteVisionDocumentPoints` (:166). No row -> error before any change (E8 asserts no vision/text/metadata/object change, no token, no purge-open row).
   - List-and-drop after the commit: crud.go:756 (after `dao.DB.Transaction` returns nil) and user_delete.go:175 (after `RetryLockConflicts`), each under `context.WithTimeout(context.WithoutCancel(ctx), 5*time.Minute)` (crud.go:774, user_delete.go:613); gated on `engineVision` only (purge.go:358-361), not on the pre-commit `forkProfile`.
   - Legacy points before the txn, profile-gated, error fails the delete: crud.go:619; user_delete.go:459,475; purge.go:337-347.
   - Reporting: `cleanupErrors` capped at 5 (crud.go:523-527, `maxDeleteCleanupErrors`), non-nil empty list on success; user delete one `"- Warning: "+strings.Join(...)` line (user_delete.go:175-177).
   - L3: `forkrun.SetVisionDocAvailability` uses `GetWithVisionGeneration` (purge.go:317-330). L5: settings plan/drop at `kb.VisionGeneration` (fork_vision_settings.go:371-384, :489).
   - Prod reference (dataset_api_service.py:577-610, :700-727) drops after the row delete and returns `errors[:5]`; Go's legacy-before-txn ordering is the design's D7 choice (Go stricter), not re-litigated.
2. **Wrong generation / before the commit: none found.** Every lifecycle write takes an explicit generation from a row read or a listed name; no drop of a per-dataset collection precedes a row commit outside the settings route (L5, U7's scope).
3. **Pins and migrations: PASS, with U6-DIFF-01.**
   - Spot-checks: E7 (vision_lifecycle_generation_test.go:59-89) bumps the row to 18 inside the first read callback and asserts both calls at 17 and one read -> kills M02-M04; E11/E12 exact sorted own-name set incl. other dataset/tenant/legacy decoys -> M08-M11; E14 (crud_vision_delete_test.go:220-244) asserts exact post-commit drops ("gone" tag), legacy delete tagged "row", one legacy points/delete with kb_id filter and scrolled point -> M22; E21 (:290-306) asserts listing "gone", both drops, no legacy delete -> M24/M33; cancelled-context pins -> M25/M29. Codex inspected the saved mutant logs and confirmed assertion-line failures (no panics); not rerun.
   - Not weakened: old `TestDeleteUserDropsOwnedDatasetVision` (user_delete_test.go, -88) moved to user_delete_vision_test.go with the same legacy-body and never-drop-shared assertions, now exact-set and ordered; old `TestDeleteDatasetDropsVisionData` migrated to 32-hex ids with a real listing and stronger ordering; `TestDeleteDatasetWithoutForkProfileNeverReachesVision` replaced by E21 as §7 binds; both forkmode_off tests still assert zero vision calls and now cover both new functions; purge_test.go only adds `seedVisionKB(..., 0)` fixtures and keeps the gate test's error-propagation cases for `DeleteDatasetLegacyVision`.

## Verified clean

- Deleted `DropDatasetVision` (client and forkrun): no remaining Go caller.
- `ListCollections` treats a missing/null `collections` array and non-2xx as errors (vision.go:42-59).
- Encode errors (negative / above max generation) return before any request in all four client methods (E1b).
- `engineVision` keeps the fork-mode gate for both new forkrun functions (M32 killed).
- The run guard is still held (deferred release) during both post-commit drops.

## Tests touched

New: qdrant `vision_generation_lifecycle_test.go`; forkrun `vision_lifecycle_generation_test.go`, `vision_lifecycle_integration_test.go` (integration); admin `user_delete_vision_test.go`; dataset `fork_vision_settings_generation_test.go`. Migrated: `crud_vision_delete_test.go`, `purge_test.go`, both `forkmode_off_test.go`, `vision_lifecycle_test.go`, plus signature-only edits in eight other test files. Not rerun by this review (record §5: unit 168 ok, narrow 41 ok, E19 PASS on lab qdrant-go).

## Verdict

SHIP WITH FIXES (two Low items: one pin cell narrower than §7, one missing ruling line in the record). No production defect found.

Remaining risk:
- Pre-existing (recorded): U6-01 user-delete late-document residual; U6-02 first-failure batch drops earlier datasets' cleanup messages from the answer; prod returns no `errors` key on full success where Go returns `[]`.
- Regression-class, gated by process: G6 — every purge on a vision store now fails closed without `knowledgebase.vision_generation`; this binary must not reach the lab before U1's `--migrate`.
- Coverage: the generation read is pinned on SQLite only (G2); dataset/user delete wiring is pinned on fake HTTP, real Qdrant covers only the helper (G3).
