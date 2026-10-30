# Review: adaptive scope Leg A diff (r1, Grok grok-4.7, TIER regular, 2026-10-30)

Verdict: no runtime finding; 1 Low (ledger deferred-refusals line) fixed. (A first attempt stopped on a chained command in an unindexed worktree; this is the complete rerun.)

I'll review commit `311551bef` against the Leg A design, starting with impact on every consumer of the adaptive-scope flag. No files will be edited.**SHIP WITH FIXES.** The runtime change matches Leg A: Go save, plan, and the admit worker all admit `vision_adaptive_scope` on a PDF, and a non-PDF stays `vision:non_pdf`. One live operator list still says the flag is refused today.

## Impact checked

CodeGraph could not be queried. `codegraph status` failed with `SQLITE_READONLY` on `.codegraph/codegraph.db`, and `codegraph_explore` failed with `EACCES` creating `.codegraph/writer.pid.*.tmp`. Callers below are from `rg`.

`vision:adaptive_scope` is gone from code, tests, and docs outside `docs/develop/audits/` and `spikes/`. Remaining readers of the flag:

| Site | Role after this commit |
|---|---|
| `vision_sidecar/canonical_plan.py:322` `vision_admission`, called only from `admission` at `:379` | Settings refusal removed. `vision:non_pdf` stays at `:340-341`. |
| `vision_sidecar/canonical_plan.py` `plan` and `vision_sidecar/canonical_admit.py:95` `judge` | Both call that same `admission`. The admit worker has no second predicate. |
| `internal/forksettings/vision.go:25` `VisionAdmission`, called from `internal/service/dataset/fork_vision_settings.go:173` `decideForkVision` | Same settings refusal removed. Document-level `vision:non_pdf` is left to the run (`vision.go:22`). |
| `internal/ingestion/forkrun/runner.go:239-240` and `internal/ingestion/forkrun/admit.go:286-287` | Forward `plan.Refused` / `verdict.Refused` unchanged. No denylist of this token. |
| `internal/service/dataset/fork_vision_settings.go:89` `visionRunKeys` | Unchanged. A change of the flag still takes the vision write path. |
| Null rule, same file, and `fork_vision_settings_test.go:353` and `:394` | A null or absent flag is still `fork_vision_settings_null`. |
| `internal/forksettings/parser_config.go:199` | The key stays in `visionParserConfigKeys`, so a save can store it. |
| `vision_sidecar/vendor/rag/svr/task_executor.py:1079`, `:1368`, `:1691` and `vision_rag.py:372` | Fork behavior, unread by admission. `canonical_index.py` does not mention the flag. |
| `web/src/pages/dataset/setting/fork-profile/form-defaults.ts:131`, `form-schema.ts:266` | Default `false`, nullish boolean. No frontend refusal. |

PDF no-op, re-read on the vendored executor. At `:1368` the branch is `if native_pages or vision_adaptive_scope(...)`. The body sets `proven_native_prose_pages = _native_prose_context_pages(chunks, source_pages, native_pages)` and `skip_pages = proven_native_prose_pages - region_pages`, then filters `rendered_units` only when `skip_pages` is non-empty (`:1373-1389`). The helper returns `(native - unresolved) & <third argument>` (`:1203`), and the call passes `native_pages`. An empty `native_pages` makes `skip_pages` empty, so the flag enters the branch and drops nothing. A non-empty `native_pages` takes the branch with the flag off. `_supports_vision_sidecar_indexing` (`:1074-1079`) returns true for PDF and VISUAL without reading the flag. The zero-point accept (`:1691`) requires a type other than PDF or VISUAL. On a PDF the flag changes no unit.

## Findings

| Severity | File:line | Issue | Fix | Status |
|---|---|---|---|---|
| Low | `docs/develop/go_migration_execution.md:776` and `:782` | The deferred-refusals section says each entry "is refused by name today" and still lists "adaptive scope" with the run-time and `fork_vision_settings_unsupported` refusals. Go save and `vision_admission` no longer emit that token. `go_lab_rebase_prompt.md:1204`, `:1251`, and `:1804` were updated and match the code. Lines `:219` and `:534` of the migration doc are past null-rule narrative and still hold. | Remove "adaptive scope" from that bullet. State that the flag was admitted for PDFs on 2026-10-30 (a no-op there) and that the non-PDF leg stays `vision:non_pdf`. | VERIFIED |

No runtime finding. `docs/develop/fork_parity_inventory.md:226` still says default OFF, which the form default still is. Its `_textual_only_pages` name is older inventory text and is outside this diff.

## Design match

Leg A in `enumeration.md` (the "Decision and Leg A design" section) is what landed:

1. `vision_admission` drops the `vision:adaptive_scope` append. The docstring at `canonical_plan.py:329` records the PDF no-op. `vision:non_pdf` stays, and it is appended for every non-PDF before the model and sparse checks (`:340-341`). The PDF predicate in `admission` is task type plus a `.pdf` suffix. It does not read the flag.
2. `VisionAdmission` drops the same `truthy(vision_adaptive_scope)` append. The doc comment lists the remaining settings refusals and leaves `vision:non_pdf` to the run.
3. Pins moved from "refused" to "admitted":
   - `vision_test.go:37` "every refusal in order" still sends the flag and expects `vision:model_ref`, then `vision:sparse_mode`.
   - `vision_test.go:41` "adaptive scope admitted" expects vision on, no refusal, and the four recorded settings.
   - `fork_vision_settings_test.go:264` replaces "adaptive scope the run refuses". The body is wrapped as `{"parser_config":{"vision_adaptive_scope":true}}` on a stored `false`. The PUT must succeed, the collection journal is lock / exists / unlock (chunks 5, so no drop), the vision record is unchanged, and the stored key is `true`.
   - `test_canonical_plan.py` drops the sole-reason `vision:adaptive_scope` case. The combined case at `:542` expects `["vision:legacy_model", "vision:sparse_mode"]`.
4. `test_vision_admits_adaptive_scope_on_pdf` (`:545`) admits a PDF with the flag, requires the same `vision` flag and `vision_settings` as the flag-off plan, and requires a `.docx` with the flag to refuse `["parser:naive/DeepDOC", "vision:non_pdf"]`. That is the same list as `test_vision_refuses_non_pdf` for a docx.
5. Rebase prompt `:1204` admits the key and takes it out of the named refusal list. `:1251` records the no-op, the open non-PDF item, and the three pins. `:1804` takes adaptive scope out of the save-time "refuses by name" sentence. The null rule at `:1808` still names the key.

`visionRunKeys` still includes the flag, so a false-to-true change is a vision-key change. The four recorded settings omit the flag, so `planForkVisionSteps` (`fork_vision_settings.go:360-385`) does not drop, wipe, or requantize when those four are unchanged. With chunks present, existing documents are not the propagation set. That is the "keeps the collection" result the new test pins.

The admit corpus case "vision refusals" (`test_canonical_admit.py:185`) still sends the flag together with a legacy ref and `bm25`, and `AdmitModeTests` requires the worker verdict to equal `plan()` (`:243`). Because `judge` calls `admission`, the worker cannot keep a private copy of the old refusal.

Deploy item 5 of the design (sidecar and Go binary together, then the TCM save) is an operator step. This commit changes both sides. Shipping only one would make save and run disagree.

## Test adequacy

The pins cover the accidents Leg A named: the token coming back on a clean PDF, the token coming back in the combined refusal order, a non-PDF with the flag losing `vision:non_pdf`, and a save of `parser_config.vision_adaptive_scope: true` still returning `fork_vision_settings_unsupported` or dropping the collection. The null and absent cases are still in `TestUpdateForkDatasetVisionRefusesBeforeAnySideEffect`.

The main agent reported `bash docker/go-lab-test.sh ./internal/forksettings/... ./internal/service/dataset/...` ok, `test_canonical_plan` 35 ok, `test_canonical_admit` 13 ok, and the five mutation cells. This review did not re-run them. The no-op is from the executor source above. There is no new test that executes the page-skip branch.

`fork_vision_settings_unsupported` on a dataset that already has the flag, while some other vision key changes, goes through the same `VisionAdmission(next)` as the new save pin.
