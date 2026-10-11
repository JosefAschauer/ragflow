# Re-review of the Gate F-f fix round — uncommitted diff on 673b65b5c (2026-10-11)

Reviewer: codex gpt-6.1-sol (profile: default); every finding verified against the code by the codex-code-reviewer
agent (Claude). Codex output:
`/tmp/claude-1000/-home-jo-rf-ragflow-go/7640e619-4c36-492c-8672-7660fe70647e/scratchpad/codex-ff2/codex_ff2_7640e619.out`
(exit 0, read-only sandbox; `git status` unchanged afterwards).

Scope: working-tree diff incl. untracked files (`scratchpad/ff/ff2.diff`, 3390 lines). Inputs: `review_f_f.md`
(8 findings), `f_f_report.md` "Fix round", `gate_f_plan_v2*.md`; fork `document_api.py` `_run_sync` (1569-1650),
`vision_sidecar/canonical_plan.py:306-319` `effective_vision_config`, `vision_rag.py:285` VISION_PARSER_CONFIG_KEYS.

## Status of the first review's findings

| # | Status | Evidence |
|---|---|---|
| 1 (High) | FIXED, pinned | `AdmitDocumentsWith` overlays the request's `enable_vision_rag` on the parser config `admitDocument` judges (admit.go:252-262, `planConfigs` returns the doc row's config, runner.go:601); `Ingest` passes it through `PrepareForkReparseWith` (document_ingest.go:142-146); `StartParseDocuments` writes the toggle after the storage check / apply_kb row check and before `clearParseResults` (document_parse.go:98-111, write at :103), the fork's `update_by_id` → `_delete_document_indexes_for_reparse` order (document_api.py:1627-1636). A refused admission returns before the loop, so no toggle, clear or enqueue. `PrepareForkReparse` keeps its signature for the method-value caller (chunk.go). Pin `TestIngestEnableVisionRAG` asserts the admit record, the row at purge time (`onPurge`) and the refused case. |
| 2 (Low) | FIXED (narrowed), pinned | Pass 1 re-runs under the held context (fork_vision_settings.go:230, second pass :243); the pending pass rolls back (fork_routes.go `return pending` before any commit-side work; publish/pagerank only after commit); a vanished change commits once as an ordinary update; `defer release()` covers every path; a refusal after a step names the steps (`forkVisionSteps.ran`). Remaining window steps → pass 2 is the one plan v2.2 accepts. |
| 3 (Medium) | PARTIALLY FIXED | Explicit null on `vision_quantization` / `vision_sparse_mode` (vision on) and on a changing `enable_vision_rag` is refused (`refuseNullVisionKeys`, :93-107), pinned. The same `effective_vision_config` rule still lets a document value win for other null/absent dataset keys the record or the run-parity refusal depend on: findings N1, N2 below; N3 is the guard's over-reach on unchanged stored nulls. |
| 4 (Medium) | FIXED, pinned | The drop also needs `ScrollPoints(perDataset, Scope{DatasetID: kbID}, Limit 1)` empty under the lock (:316-326); the filter is `kb_id` (storage.go:64-65), the key the gateway and the sparse wipe use; read errors refuse with nothing saved; absent collections skip the read; points + model change → `fork_vision_settings_model`. Unit pin "points with a zero chunk count" (journal lock, exists, points, unlock) and the integration case. |
| 5 (Low) | FIXED, pinned | Completed documents skipped on `run=1, delete=false` get the toggle (document_ingest.go:109-118); see N4 for the ordering nuance. |
| 6 (Low) | FIXED, pinned | `checkSettingsGeneration` under the vision lease before `earlySettingsCheck` (sidecar.go:184, before :187), re-checked under the tenant lock (:198); nil reader fails closed. N5 is the remaining race. |
| 7 (Low) | FIXED | Integration test seeds sparse points for this and another dataset in the per-dataset and legacy collections and asserts 0/1 vs 1/0 (fork_vision_settings_integration_test.go:172-195); also covers points with chunk count 0. Main session ran it against lab Qdrant: PASS. |
| 8 | CLOSED by data | Lab count by the main session: 0 affected datasets (not re-verified here). |

## Findings

| # | Severity | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|
| N1 | Low | internal/service/dataset/fork_vision_settings.go:95-100 (with forksettings/vision.go:27, dataset.go:206) | A stored `enable_vision_rag` that is null (or absent) and unchanged passes the guard; route-side `VisionAdmission(next)` and `PlanVisionGuard` then treat the dataset as vision-off (no quantization/sparse step, record kept, `steps.keep`), while `effective_vision_config` lets a document's own `true` win (canonical_plan.py:313-316). Scenario (Codex): imported profile with `enable_vision_rag:null`, a parsed document with `true` and a record `int8`; a save sets `vision_quantization:"binary"` → no step, record still `int8`; the document's next run asks for `binary` (non-null dataset key wins) and fails `VisionSettingsMismatch`. Needs a dataset-level null/absent enable flag together with a document that carries its own vision config (model ref included, else the run refuses `vision:model_ref` anyway). | Refuse a vision-key change on a dataset whose stored enable flag is null while any document's effective config could enable vision, or refuse any VISION key change while the dataset flag is null (same null rule as finding 3); count such profiles in the lab dump; pin the unchanged-null case. | VERIFIED (code path); reachability depends on lab data |
| N2 | Low | internal/service/dataset/fork_vision_settings.go:98-100 | The null guard omits `vision_adaptive_scope`, which the run-parity refusal reads (`vision:adaptive_scope`, vision.go:30-32): a dataset null lets a document's snapshot `true` win at run time, while the route reads null as false and admits. Scenario: dataset `false`, a parsed document (imported from production, where adaptive scope exists) has `true`; `{"parser_config":{"ext":{"vision_adaptive_scope":null}}}` is admitted, propagation skips the parsed document, its next run is refused `vision:adaptive_scope` — the route admitted what the run refuses by name. | Add `vision_adaptive_scope` (and any other key `VisionAdmission` reads whose null is not already refused by name) to the vision-on null list; pin it. | VERIFIED (code path) |
| N3 | Low | internal/service/dataset/fork_vision_settings.go:98-105 | The guard checks the merged config, not only the changed keys, so an unchanged stored `vision_quantization:null` / `vision_sparse_mode:null` on a vision dataset refuses every later vision-key change, including the F13 `tenant_vision_retrieval_id` rewrite that any parser_config-bearing settings-page save triggers (review_f_f finding 8 mechanism); the fork accepts such saves. The refusal is actionable (send a value) and protects the record (with a stored null the route would record the default while documents may carry another value), so this is a usability regression, not a correctness bug. | Count vision-on profiles with a stored null quantization/sparse mode in the lab dump before deploy (as for finding 8); if any exist, document the remedy or normalise them once by an explicit operator step. | VERIFIED (code path); depends on lab data |
| N4 | Low | internal/service/document/document_ingest.go:109-118 | Completed-document toggles are committed during the filter loop, before any `StartParseDocuments`, so on a multi-document `run=1, delete=false` request that later fails (e.g. a storage-address error on an earlier document A), B's toggle is already stored, whereas the fork processes in request order and stops at A. Partial writes on an error path exist on both sides (the fork's loop is not transactional either); only which documents keep the toggle differs. The pin is single-document. | Optional: write the toggle in request order inside the start loop (skipped documents included), or record the ordering difference with deviation 10. | VERIFIED |
| N5 | Low | internal/ingestion/forkrun/sidecar.go:183-188 | A settings commit between the new pre-lease generation check and `earlySettingsCheck` still surfaces as `VisionSettingsMismatch`, not `ErrSettingsChanged`; no write escapes (the tenant-lock check fences writes). | Optional: on a `VisionSettingsMismatch` from `earlySettingsCheck`, re-read the generation and return `ErrSettingsChanged` when it moved. | VERIFIED |

## Verified clean (this round)

- Overlay semantics: `maps.Copy` of a bool key over the doc config equals what `ApplyConfigWrite`'s `dfsUpdate`
  stores, so the admitted config is the one the run reads after the write.
- No double side effect from the re-run pass: the pending transaction returns before the commit-side work;
  `publishDatasetSyncerTasks` / pagerank run only after a committed pass.
- `applyForkVisionToggle`: profile read then the document row lock in one transaction (L18); the Kvrocks guard is
  taken before it on the re-parse path; a non-fork dataset is untouched.
- Active-task skips on `run=1` still write no toggle (the fork refuses the whole request there; deviation 10).
- `ScrollPoints` validates the scope and refuses a point outside it (`ErrScope`); the per-dataset collection only
  holds its dataset.
- Fence: the pre-lease generation check uses `leaseError(runCtx, ...)`, so a lost vision lease is not misreported.

## Tests touched

Not run by this review (read-only). The implementer reports the unit tier green (59 packages) and G01-G10 killed; the
main session ran `TestIntegrationForkVisionStoreStepsOnQdrant` against lab Qdrant: PASS. N1-N3 have no pins
(unchanged stored null enable flag; null adaptive scope; unchanged stored null quantization on an ordinary save).

## Verdict

SHIP WITH FIXES — findings 1, 2, 4, 5, 6, 7 of the first review are fixed and pinned; finding 3 is fixed for the case
it named. N1-N3 are the remaining edges of the same `effective_vision_config` null rule and depend on imported data
(count them in the lab dump; fix N2 cheaply by adding the key). N4 and N5 are optional. Codex's verdict: SHIP WITH FIXES
(it rated N1-N3 Medium; the verifier rates them Low because each needs a legacy null or a document-level vision value
the lab has not been shown to hold).
