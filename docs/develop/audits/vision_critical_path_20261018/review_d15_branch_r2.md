# D15 branch review r2 (lab/d15-rc3, 5f7d9538e..5cc718aed, 2026-11-03)

Reviewer: codex gpt-6.1-sol (profile: default), each finding re-verified in-model against the worktree.
Tier: regular. Round 2 of 2 (final). Scope: `git diff 5f7d9538e..5cc718aed` (record_manual_test.go,
runner_test.go, vision_replay_manual_test.go in `internal/ingestion/forkrun/`, and the r1 disposition).
Read-only: no file edited except this one, no docker, no DB. `git status` after Codex: tree unchanged.

## Impact checked

| Symbol | Tool | Callers / writers / readers |
|---|---|---|
| `testInput` (runner_test.go:300) | `codegraph callers` (Codex: CodeGraph + Serena) | 34 call sites in 30 functions (admit, enrich, failure_message, settings_fence, toc, vision, runner tests; plan_manual_test.go). Only `plan_manual_test.go:48` calls `planRequest` directly; every other caller goes through `Runner.Run`, which overwrites `in.Defaults` from `Store.TenantDefaults` (runner.go:246) |
| `Store.TenantDefaults` implementers | `codegraph impact TenantDefaults`, literal grep for the method | `SQLStore` (store.go:30, -> `dao.TenantDefaultModels`), unit `fakeStore` (runner_test.go:152), manual `recordingStore` (record_manual_test.go:90); `sourceStore` (manual) embeds `SQLStore`. None missing |
| `recordIn` / `recordIn.Defaults` | read + literal grep `FORKRUN_RECORD_IN`, `FROM tenant` | consumer `TestManualRecordTheIndexedRun` (record_manual_test.go:188, `json.Unmarshal`); only producer `docs/develop/audits/go_applier_20261003/d6_record.sh` (no other D6 script reads tenant model columns) |
| `labModels.EmbeddingConfig` -> `ModelFactory.ResolveForkIndexModel` | `codegraph callers ResolveForkIndexModel` | exactly two callers: production `forkModels.EmbeddingConfig` (service/fork_document.go:183) and the manual `labModels.EmbeddingConfig` (vision_replay_manual_test.go:259) |
| tenant default columns | read `tenant_default_models_migration.go:31,121-147` | rc3 migrate copies `llm_id/tenant_llm_id/img2txt_id/asr_id/...` onto the owner `user_tenant` row and DROPs them from `tenant` |

## Findings

| # | Severity | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|
| R2-1 | Medium (manual/audit tooling only) | docs/develop/audits/go_applier_20261003/d6_record.sh:23, :31 | The only producer of the `recordIn` JSON still selects `t.llm_id, t.tenant_llm_id, t.img2txt_id, t.asr_id` FROM `tenant` (columns rc3's migrate drops) and emits them under `"Tenant"`, never `"Defaults"`. Scenario: on an rc3-migrated lab DB the SELECT fails (1054 unknown column) and Gate D6 recording aborts before the test runs; if only the SQL is patched, `json.Unmarshal` silently drops the keys under `"Tenant"` (`entity.Tenant` lost those fields), `recordIn.Defaults` stays zero, the recording plans with empty `llm_id/img2txt_id/asr_id` while the indexed run it mirrors had the owner row's values, and both recordings still compare identical, so the oracle would not notice. The F1 disposition ("dropped silently ... fixed") is therefore incomplete: the Go side carries `Defaults`, nothing fills it. | In d6_record.sh read the owner membership as `dao.GetOwnerByTenantID` does (`tenant_id=<kb tenant> AND role='owner' AND status='1'`, else `user_id=tenant_id AND status='1'`) and emit it as `"Defaults"` (keys `llm_id`, `tenant_llm_id`, `img2txt_id`, `asr_id`, matching `entity.UserTenant` json tags); drop the model columns from the `tenant` query | VERIFIED (source + migration read; no DB executed). Regression of this branch's rc3 adoption, present at 5f7d9538e, not introduced by 5cc718aed; left unfixed by its F1 disposition |

No defect found in the three Go test files.

## Verified clean

- F3: `labModels.EmbeddingConfig` is now textually identical to production `forkModels.EmbeddingConfig`
  (service/fork_document.go:182-195): `NewModelFactory().ResolveForkIndexModel`, same base-URL / API-key refusals,
  `MaxTokens: target.ContextLength` (`ForkIndexModel.ContextLength` is the persisted max_tokens, fork_index_model.go:26-34).
- F1: `recordingStore.TenantDefaults` copies and returns `s.in.Defaults` exactly like `fakeStore.TenantDefaults`;
  `recordIn.Defaults` is an `entity.UserTenant`, the type `dao.TenantDefaultModels` returns (owner-row semantics).
- F2: `testInput().Defaults = &entity.UserTenant{TenantID: "trial-tenant"}` changes no unit test's meaning. Runner
  tests overwrite it via runner.go:246; no test asserts a nil `Defaults`. The tests that pin store-sourced defaults
  set them on `fakeStore.defaults` (admit_test.go:90, toc_test.go:69, :292) and still bite: if runner.go:246 were
  removed, `TestAdmissionRequestMatchesThePlanRequest` would see the plan request without the store's
  `llm_id/img2txt_id/asr_id` and diverge from the admission request. `tenant_id` in the plan comes from `in.Tenant.ID`,
  not `Defaults`, so the added `TenantID` is inert.
- `vision_replay_manual_test.go:425` passes no `Defaults` but runs through `Runner.Run` with `SQLStore`: correct.
- No other `Store` implementer or tagged-tier forkrun file is out of date (consistent with the invoker's manual-tier
  typecheck, 156 packages ok).

## Tests touched / run

None run by this review. Typecheck results (manual 156 ok; integration ok except `test/api`; e2e only rc3's own
`pipeline_e2e_test.go`) are the invoker's. `TestManualPlanThroughTheRealSidecar` end to end remains UNVERIFIED
(recorded by the invoker, not re-reported).

## Remaining risk (round 2 close)

- R2-1: Gate D6 self-consistency recording cannot be re-run on an rc3 database until d6_record.sh is updated;
  regression of the rc3 adoption (pre-existing relative to 5cc718aed). Manual/audit tier only, no production path.
- `TestManualPlanThroughTheRealSidecar` end-to-end: unverified, environment-bound (needs the Gate D2/D3 sidecar
  container); not a code defect.

## Verdict

SHIP WITH FIXES: the Go test fixes are correct and can merge; fix R2-1 (one query plus a `"Defaults"` key in
d6_record.sh) before the next Gate D6 recording, or record it as a known gap. No production-path defect.

## Disposition (main session, 2026-11-03; review cap reached)

- R2-1 was re-checked against `d6_record.sh` and accepted. `Tenant` now carries only the id. `Defaults` is the owner
  `user_tenant` row read with `GetOwnerByTenantID`'s rule (role owner first, else `user_id = tenant_id`; status
  `1`), with `{}` when no row matches.
- Verified on a freshly migrated throwaway copy (same dump, rc3 `--migrate` rc 0). The script's own `kb`/`tenant`/
  `defaults` lines, executed against it, return the owner row (`llm_id = lab-chat-stub@…`, empty `img2txt_id`/
  `asr_id`). The keys match `entity.UserTenant`'s JSON tags (`tenant_id`, `llm_id`, `tenant_llm_id`, `img2txt_id`,
  `asr_id`). A full Gate D6 recording was not run (it needs the sidecar container and a designated lab document).
- Remaining risk at the close of round 2:
  - the end-to-end run of `TestManualPlanThroughTheRealSidecar` and a full D6 recording are UNVERIFIED (environment:
    the lab Python runs only in the app image). These are manual-tier gaps of this branch, not production paths;
  - the e2e tier breaks on rc3's own `pipeline_e2e_test.go` (upstream, pre-existing).
