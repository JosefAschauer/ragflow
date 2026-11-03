# D15 branch review r1 (lab/d15-rc3 @ 5f7d9538e, 2026-11-03)

Reviewer: codex gpt-6-astra (profile: default), each finding re-verified in-model against the worktree.
Scope: merge resolution `git show --remerge-diff 0aef34f67`, post-merge commits `0aef34f67..5f7d9538e`, both-parent
checks (`7030143dd..5f7d9538e`, `03c124615..5f7d9538e`). Read-only: no file edited except this one, no docker, no DB.

## Impact checked

CodeGraph initialized in the worktree (index at 5f7d9538e); Codex used `explore/node/callers/callees/impact` plus
Serena `find_referencing_symbols` (Go only; frontend callbacks CodeGraph only, a stated gap). Codex could not run
`git show --remerge-diff` itself (read-only sandbox, temp objects); it read the same remerge diff from the supplied
patch `/tmp/ragflow-go-review.patch`.

| Symbol | Tool | Callers / writers / readers |
|---|---|---|
| `dao.TenantDefaultModels` | CodeGraph callers | `startForkAnswer` (server/api/fork_answer.go:51), `backfillForkDataset` (dao/migration.go:1481), `CreateForkDataset` (service/dataset/fork_routes.go:227), `forkrun.SQLStore.TenantDefaults` (store.go:31); reads `GetOwnerByTenantID` (owner+joined, then user_id=tenant_id), the same rule rc3's `migrateTenantDefaultModels` writes |
| `forkrun.Store.TenantDefaults`, `Input.Defaults` | CodeGraph + Serena | set in `Runner.Run` (runner.go:246), `admitDocuments` (admit.go:241), `Runner.Enrich` (enrich.go:109), `EnrichmentBackfill.input` (enrichment.go:831); read by `admitModels`, `planRecords` (runner.go:684), `forkTask` (runner.go:707). Store implementers: `SQLStore`, unit `fakeStore`, manual `recordingStore` (missing, F1) |
| `forkanswer.TenantDefaultsOf`, `AnswerFrame.TenantDefaults`, `Service.TenantDefaults` | CodeGraph + Serena | `forkTurn` (service/chat_fork.go:205-234) for `in.dialog.TenantID`; callback installed by `startForkAnswer` |
| `TenantDefaultColumn`, `narrow_models`, `read_tenant_defaults`, `turn_tenant_defaults` | CodeGraph + read | installed for the 14 `TENANT_DEFAULT_COLUMNS` (canonical_answer.py:191); scoped in `run_turn_sync` (:700) and the stream turn (:366); readers checked: `get_model_config`, `_resolve_dialog_chat_model_types`, grounder IMAGE2TEXT fallback, `get_tenant_default_model_by_type`, `expand_vision_hits`. Class-access readers (`TenantService.get_info_by`, `get_joined_tenants_by_user_id`) already raised before D15 on the masked vision columns: unchanged |
| `forkHistory`, `forkPersist` | CodeGraph + Serena | `forkTurn` -> `GetByID(IncludeReference)`; `forkRelay` -> `UpdateByID`; sidecar drops falsy references before `prior_reference` (canonical_answer.py:608), so a turn stored without a reference does not misalign |
| `ModelTypeDecision` (1<<9) | CodeGraph + Serena | model registration/listing, tenant defaults (service/tenant.go:395,473), chat (service/chat.go:953), agent credentials, categorize, decision config; all symbolic, catalog maps by name; no numeric 128/512 literal found |
| `resetDocumentTasks`, `PrepareDocumentTaskForCleanup`, `DeleteIfTerminal`, `purgeDeletedTaskState`, `cleanupDocumentTask` | CodeGraph | `clearParseResults`, `resetForkDocument`, `deleteDocumentFull`, `RemoveDocumentKeepFile` |
| `StartParseDocuments`, `checkForkKB`, `applyForkKB`, `applyKnowledgebaseParserConfig` | CodeGraph | ingest, sync, chunk Parse callers; upstream apply_kb only without a fork profile |
| `UpdateDatasetDocument` + `ErrForkDocumentPatch`; `ApplyDatasetParserConfig` -> `applyParserConfigRoute` | CodeGraph + Serena | handler only; guard after rc3 permission/validation, before any write |
| `NewForkGuard`/`SetForkGuard`/`AsyncChat`/`GuardForkDocuments`, `deleteDatasetEngineData` (`{"id": docIDs}`), `refuseForkMetadataConfig`, `s3Base.ObjectSize`, `NewIngestor`, `migrateSchema` | CodeGraph + Serena | guard order and Qdrant metadata ids preserved |
| admin writers `createOwnerTenant`, `withConfiguredDefaultModels`, `addTenantForAdmin`; importer `mapTenant`/`mapUserTenant` | CodeGraph | all write defaults onto the owner `user_tenant` row the reader finds |

Additional in-model check: `CGO_ENABLED=0 go vet -tags {manual,integration,e2e} ./...` (typecheck of tagged test tiers,
cgo-only files excluded; the remaining errors outside forkrun are cgo-only symbols, not defects).

## Findings

| # | Severity | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|
| F1 | Medium | internal/ingestion/forkrun/record_manual_test.go:79, :205 | `recordingStore` does not implement the `Store` method `TenantDefaults` this branch added (runner.go:112), so the forkrun package's `manual` tier no longer compiles (`*recordingStore does not implement Store (missing method TenantDefaults)`). Scenario: `bash build.sh --test-manual ./internal/ingestion/forkrun/` fails to build; every forkrun manual pin, incl. `TestManualRecordTheIndexedRun` and the L20 pin `TestManualPlanThroughTheRealSidecar`, cannot run. Regression of this branch (the unit-tier claim "155 packages ok" does not cover tagged tiers). | add `TenantDefaults` to `recordingStore` (return the record's owner row or an empty `entity.UserTenant`); compile all tagged tiers before merge | VERIFIED (go vet -tags manual). Typecheck caveat: the external `forkrun_test` package (vision_replay_manual_test.go) is only checked once the internal package compiles; it hands `forkrun.SQLStore` to its Runner (:403), so no second fake is expected, but re-run the tagged typecheck after the fix |
| F2 | Low | internal/ingestion/forkrun/plan_manual_test.go:35, :48 -> runner.go:684 | `testInput()` (runner_test.go:300) leaves `Input.Defaults` nil and the test calls `planRequest` directly, bypassing `Runner.Run`, so `planRecords` dereferences `in.Defaults.Img2TxtID` and panics before the real sidecar is invoked. Scenario: once F1 compiles, the L20 acceptance pin `TestManualPlanThroughTheRealSidecar` (go_lab_rebase_prompt.md:980) panics with a nil pointer. Regression of this branch; manual tier only (never CI), production callers all set Defaults. | set `Defaults: &entity.UserTenant{TenantID: "trial-tenant"}` in `testInput()` (or in the manual test) | VERIFIED (Codex; re-read) |

No production-path defect was found. Checked and clean (below).

## Verified clean

- Option A readers/writers: every lab reader of the dropped tenant fields reads `dao.TenantDefaultModels`; every
  production path that builds a fork task/plan sets `Input.Defaults` first (Run, admitDocuments, Enrich, backfill).
  Admin/importer writers target the owner row; `GetOwnerByTenantID` and rc3's migrate use the same owner rule.
- Sidecar `TenantDefaultColumn`: answers only instance reads for the frame's tenant, raises for class access, other
  tenants, outside a turn and on writes; frame validated (`read_tenant_defaults`), cleared per turn.
- §5a-4 reference move: `forkHistory` rebuilds one entry per answered assistant message; `forkPersist` stores the
  turn's reference on the assistant message; the sidecar's falsy-reference filter keeps `prior_reference` aligned.
- ModelTypeDecision at 512; fork bits 128/256 kept; no numeric decision literal in Go or the migration.
- `resetDocumentTasks`: bounded rounds, settles via `PrepareDocumentTaskForCleanup`, deletes via `DeleteIfTerminal`,
  purges after delete.
- Fork guards: upstream PATCH and bulk apply-parser-config route fork datasets after rc3's permission checks and
  before writes; dataset delete keeps `{"id": docIDs}` for Qdrant metadata.
- Admin: rc3's generated-password-file path dropped in favour of the L33 bootstrap, as planned (§5b).
- Wire null-ness: `TenantDefaultsOf` sends `""` for an empty `llm_id/embd_id/asr_id/img2txt_id/rerank_id`; the fork
  declares all five `EmptyStringCharField(null=False)` (db_models.py Tenant), so `""` is the fork's own empty value.
- Shared golden: `vision_sidecar/testdata/answer_tenant_defaults.json` is read by both `forkanswer/contract_test.go:270`
  and `test_canonical_answer.py:886`.
- Importer writer `mapUserTenant` (forkquery/labdata/columns.go:316) writes the defaults onto the owner row and refuses a
  non-owner role; `mapTenant` drops the 22 tenant model columns (re-read in-model).
- Codex-verified, not re-read in-model: S3/OSS `ObjectSize` in `s3base`, ingestor injected deps, web dialogs/hooks.
- Pre-existing items recorded by the hunt (admin-role joined-ness, `repairDuplicateIngestionTasks` skipping the purge,
  `toc_enhance` unsettable) are upstream-equal or pre-existing; not re-litigated here.

## Tests touched / run

None run by the review except the typecheck above. Not reproduced: the unit tier, MySQL pins, migrate dry run and
sidecar suite (reported passing by the invoker).

## Verdict

SHIP WITH FIXES: F1 (manual tier does not compile) and F2 (manual L20 pin panics) are test-only regressions of this
branch; fix both and typecheck the manual/integration/e2e tiers before merge. No production-path regression found.

## Disposition (main session, 2026-11-03)

Both findings were re-checked against the code and accepted.

- F1: `recordIn` gains `Defaults` (the owner `user_tenant` row, as `dao.TenantDefaultModels` reads it), and
  `recordingStore.TenantDefaults` returns it. Before this change, a recorded scope's tenant `llm_id`/`img2txt_id`/
  `asr_id` was dropped silently, because rc3's `entity.Tenant` no longer has those fields.
- F2: `testInput()` sets `Defaults` (`Runner.Run` overwrites it from the store; tests that call `planRequest`
  directly now get an empty owner row).
- F3 (new, found once F1 compiled; pre-existing at the lab tip): `vision_replay_manual_test.go:259` called
  `servicepkg.NewModelSolver`, which upstream removed on 2026-10-08 (#20457). F1 hid this break. It now mirrors
  production `forkModels.EmbeddingConfig` (`NewModelFactory().ResolveForkIndexModel`, `ContextLength`).
- Typecheck through `build.sh` (cgo), `-run '^$' ./...`: manual 156 packages ok; integration ok except `test/api`
  (needs a live API, environment); e2e fails only on rc3's own `pipeline_e2e_test.go` (upstream, file unchanged since
  `03c124615`). forkrun unit tier ok.
- `TestManualPlanThroughTheRealSidecar` was run in the offline builder with the worktree sidecar mounted. It passes
  `planRequest` (no nil panic) and then fails at sidecar start, because the lab Python is a symlink into the app
  image's uv store and cannot start in the builder image. The end-to-end run needs the Gate D2/D3 sidecar container:
  UNVERIFIED here.
