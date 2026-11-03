# D15 apply-parser-config on fork datasets: diff review r1

Reviewer: codex gpt-6-astra (profile: default), findings verified by the codex-code-reviewer agent.
Scope: `git diff 6e2c50117..57e98c0aa` (57e98c0aa, 19 files), worktree `/home/jo/rf/ragflow_go-rc3`, read-only.
Raw Codex output: `/tmp/ragflow-go-codex-review.out` (not retained in the repo).

## Impact checked

CodeGraph initialized in the worktree.

| Symbol | Tool | Callers / writers / readers |
|---|---|---|
| `ApplyDatasetParserConfig` | CodeGraph impact/callees | router -> handler `ApplyDatasetParserConfig` -> service; routes to fork or rc3 tx; response read by handler and web dialog |
| `applyForkDatasetParserConfig` | CodeGraph | only from `ApplyDatasetParserConfig`; locks document -> ingestion_task -> knowledgebase -> profile -> fork_document_config; writes fork rows and `document.parser_id` |
| `applyParserConfigRoute` | CodeGraph | only from `ApplyDatasetParserConfig`; unlocked kb read, `CheckResource(Update)`, unlocked `ProfileConfig` |
| `DocumentParserID` | CodeGraph | fork apply + selector tests |
| `DatasetConfigForDocument` | CodeGraph | fork apply callback + tests; `UploadSnapshot`, OCR normalisation, ordered template groups |
| `LockProfileConfig` | CodeGraph | fork apply only (`readProfileConfig` lock=true) |
| `UpdateDocumentConfig` | CodeGraph + Serena | writers: fork apply, PATCH `WriteParserConfig` (via `DocumentPlan.Execute`, Serena), `applyForkKB`, `applyForkVisionToggle`, dataset vision propagation |
| `afterForkApplyPreflight` | Serena (CodeGraph does not index the field) | one invocation (fork apply), one assignment (`TestForkApplyPlansFromTheLockedRow`) |
| profile writers (routing assumption) | grep for literal `ForkDatasetProfile{` | create: `dataset/fork_routes.go:314` (dataset create), `forkquery/labdata/importer.go:653`; delete: `admin/user_delete.go`, `DeleteByDataset`; no runtime path adds a profile to a live dataset |
| row creators | CodeGraph | `SnapshotDocumentConfig` (InsertDocument), importer; the diff adds none |

## Findings

| # | Severity | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|
| 1 | Medium | internal/service/document/fork_apply_parser_config.go:74 (kb lock), document_apply_parser_config.go:188-209 (route) | The fork branch authorizes only in `applyParserConfigRoute` on an unlocked read and never re-checks `CheckResource(...OperationUpdate)` once it holds the knowledgebase lock; rc3's path re-checks under the lock (document_apply_parser_config.go:61-67). Scenario: a team member passes the route check, the owner switches the dataset to `me` (fork_routes.go:571) or removes the member and commits, the apply then locks and writes every document row of a dataset the caller can no longer update. Window is narrow and the effect is a settings rewrite, not data exposure; the design (§3.1) sanctions the unlocked pre-check but not the missing in-tx re-check. | Pass `userID` into `applyForkDatasetParserConfig` and repeat `CheckResource` on `tx` right after the kb `FOR UPDATE`, before the profile lock, normalised as in rc3; add a pin that revokes between routing and the tx (the `afterForkApplyPreflight`-style seam or a fake checker). | VERIFIED |

Codex rated #1 High; downgraded to Medium on verification (sub-request window, settings-only effect, design-accepted pre-check).

## Verified clean

- `DocumentParserID` ports `file_service.py:736-745`: type precedence (visual, aural), case-sensitive `$` with optional trailing newline (`\n?\z`), dataset method as default; fork `FileType` is a `StrEnum`, so string comparison matches.
- `DatasetConfigForDocument`: replace (UploadSnapshot of dataset config), table-column keys and every vision key kept as stored, absent vision keys deleted; OCR removal counts as a reset; template groups compared in order (matches fork `document_api.py:135-140`).
- Plan made inside the `UpdateDocumentConfig` callback from the locked row; parse predicate `chunk_num != 0 || progress > 0`; `parser_id` written only when the row decision is "update"; counts sum to total; no enrichment marker, no row creation, no task/counter write.
- Refusals (active task, missing kb, missing profile, missing fork row) all precede the first write; DAO `ErrNoDocumentConfig` would also roll back the whole tx.
- Lock order document -> task -> kb -> profile -> fork_document_config; `InsertDocument` takes document -> kb -> profile -> config, same direction; the `parser_id` update re-touches already-held rows. MySQL race pin (upload + config-only PATCH) passes per implementer.
- Routing staleness: no runtime path adds a profile to a live dataset; removal (user delete / dataset delete) yields not-found or `CodeDataError` under the lock.
- Non-fork path unchanged apart from the extra (redundant, harmless) pre-tx permission check and the zero-valued new field.
- Web: fork variant title/toast, offer only on `code === 0`, changed chunk_method/parser_config through the save transform, `document_count > 0`; `form.reset` on load keeps `defaultValues` current; English-only keys rely on the configured en fallback.
- `afterForkApplyPreflight`: unexported, nil by default, one test assignment; no runtime effect.

## Remaining risk

- Regression: #1 (unpinned). The parser_id-write path has no MySQL concurrency pin (both lock fixtures are config-only, deviation 3); reasoning finds no cycle. Lock duration on large datasets (all document rows held for the whole request) is unmeasured.
- Pre-existing: rc3 non-fork path locks kb before documents (upstream order, out of scope); `setting/index.test.tsx` load failure (rc3 upstream).

## Tests touched

Go: forksettings/apply_dataset_test.go, service/document/fork_apply_parser_config_test.go, document_apply_parser_config_test.go, fork_apply_mysql_integration_test.go (`integration` tag), handler/document_apply_parser_config_test.go. Web: apply-parser-config-dialog.test.tsx, fork-profile saving-button.test.tsx. Not re-run by this reviewer.

## Verdict

SHIP WITH FIXES (fix #1 and pin it).

## Round 2 (final)

Reviewer: codex gpt-6.1-sol (profile: default), findings verified by the codex-code-reviewer agent.
Scope: `git diff 57e98c0aa..2b45fc94e` (fix for #1). Raw output: `/tmp/ragflow-go-codex-review-r2.out`.

### Impact checked
CodeGraph: handler -> `ApplyDatasetParserConfig` -> `applyForkDatasetParserConfig(ctx, userID, datasetID)` (sole caller, signature updated); `CheckResource` -> policy delegation. Serena: `afterForkApplyPreflight` has one production invocation and two test assignments.

### Findings

| # | Severity | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|
| R2-1 | Low (test only) | internal/service/document/fork_apply_parser_config_test.go:434-442 | The pin deletes `user-1`'s `user_tenant` row, but `insertTestKB` makes `user-1` the tenant owner (`ensureTestTenantOwner`, document_test.go:663). With no active owner, `loadDatasets` returns `ErrInvalidPermission` (permission/database_source.go:1043), which `NormalizeHidden` maps to `CodeServerError` "Permission check failed", not the hidden not-found the comment claims; the assertion only checks `code != CodeSuccess`, so it accepts either. The pin still bites (without the re-check the apply succeeds and the test fails), but it exercises the "tenant has no owner" path, not member revocation, and would not catch a normalisation regression. | Add a non-owner team member as the caller, delete only that member's row (or switch the dataset to `me` via the seam), keep the owner, and assert `CodeNotFound` with "Resource not found". | VERIFIED |

### Verified clean
- Placement: every production step before the re-check is a locking read, a non-locking read, decoding or validation; the first writes (`UpdateDocumentConfig`, `parser_id` update) follow it. Nothing is written before the check.
- Normalisation: identical to rc3's in-tx check (`NormalizeHidden`); a membership or visibility denial returns `CodeNotFound`, an unexpected checker error `CodeServerError`; `code` is set before return.
- MySQL REPEATABLE READ: every query before the kb lock is a locking read; the first consistent read (preflight `DocumentConfigs`, or the checker itself on an empty dataset) comes after the kb lock, so a revocation committed between routing and the lock is visible to the re-check. Source ordering only, no live repro.
- A revocation committed after the re-check orders after the apply; that is not a defect.

### Remaining risk
- Regression: none in production code. R2-1 leaves the member-revocation and `permission -> me` cells unpinned; the implementation covers them by the same checker call.
- Pre-existing: as listed in round 1 (rc3 kb-first lock order on the non-fork path; `setting/index.test.tsx` load failure).

### Verdict
SHIP WITH FIXES: production code is correct; R2-1 is a test-only tightening that can land with the merge or be recorded as a gap (re-review cap reached).
