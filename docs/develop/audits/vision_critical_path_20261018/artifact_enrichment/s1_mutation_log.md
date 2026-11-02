# Slice S1 (schema + plan): shape table, mutation log, design deviations

Worktree `/home/jo/rf/ragflow_go-enrich`, branch `feat/lab-enrichment`. Implements design r2 §2 Q5 (version column,
clear on reparse, copier, `PlanResult.enrichment`), Q10 (heading-prefix refusal), §4.1 cells P1–P3, P35, P36. The
`artifact_enrichment` plan refusal stays (its removal is S5, single-merge rule).

Files: `internal/entity/document.go`, `internal/service/ingestion_task_service.go` (+ test),
`internal/forkquery/labdata/columns.go` (+ test), `internal/visioncanonical/plan.go` (+ test),
`vision_sidecar/canonical_plan.py`, `vision_sidecar/test_canonical_plan.py`,
`vision_sidecar/testdata/plan_enrichment_golden.json` (new, cross-boundary golden), `vision_sidecar/CANONICAL.md`.
No vendored file changed (`vendor_tool.py verify`: `verified: true`, manifest unchanged).

## Impact checked (before any edit)

CodeGraph `callers`/`impact` 2026-10-30/31 in the worktree:

- `PlanResult` (`plan.go:65`): 54 affected symbols — `CallPlan`, `validatePlanResult`, the forkrun fakes
  (`runner_test.go:293` `twoRanges`, `toc_test.go:61` `tocPlan`, `vision_test.go:99`), `ingestion/service`
  `fork_document_test.go:82`, `fork_redelivery_test.go:35`. Every fake builds a Go struct literal, so the new field
  (zero value) compiles unchanged; no Go test carries a plan JSON besides `plan_test.go` (grepped `fork-plan.v1`:
  `plan.go`, `plan_test.go` only). The JSON contract has two producers/consumers: `canonical_plan.serialize_plan_result`
  and `validatePlanResult`, both changed here; `admit_integration_test.go:91` (integration tag) runs the real pair.
- `CallPlan` ← `ProcessSidecar.Plan` (`forkrun/sidecar.go:146`) ← `Runner.Run` ← `runForkDocument`: every fork parse.
  The new result checks can fail a plan (`ErrResult`); that reach is the design's fail-closed rule (see guard reach).
- `validatePlanResult` ← `CallPlan`, `TestValidatePlanResult`; `planEnvelope` ← `validatePlanResult` only.
- `resetDocumentForRun` ← `PrepareValidatedRun` (`ingestion_task_service.go:311`) only (CodeGraph; no method-value
  use, grepped). Tests: `TestPrepareValidatedRun*` (service), `redelivery_counter_test.go:129`.
- `mapDocument` ← `importer.go:631` (`plan`), `TestMapDocument`, `TestFinishedParseMirrorsTheRunner`; `ColumnMaps` has
  no CodeGraph callers: it is copied into the export manifest (`export.go:169/290`), grepped.
- `entity.Document`: 1182 symbols by CodeGraph; the column is additive and nullable, no reader changes. `dao/database.go:236`
  AutoMigrates it. Not marshaled directly to a client (handlers use `DocumentListItem`; `dify_retrieval_handler.go`
  reads fields), so the JSON tag keeps the siblings' `,omitempty`.
- Python (grepped `canonical_plan|admission(` over `vision_sidecar/*.py`): `plan()` and `serialize_plan_result` ←
  `canonical.run_plan_mode:419` only; `enrichment_verdict` ← `plan()` only; `admission()` ← `plan()` **and**
  `canonical_admit.py:20/95` (admit mode answers the same per-document functions by design, so the admit verdict now
  carries `artifact_heading_prefix` too; Go reads refusal labels as opaque strings, no closed list). The three
  plan refusal-list tests that assert one refusal per case (`test_refusal_predicates`,
  `test_epub_other_stages_still_refuse`, `test_other_stages_still_refuse_beside_vision`) and the admit parity
  corpus (`test_canonical_admit.corpus`, each case through `plan()` and through the worker) each gained the
  `artifact_heading_prefix` case; `test_canonical_admit` was run on the host and in the lab runtime (below).

## Guard reach

- `resetDocumentForRun` writes `artifact_enrichment_version = ""` for every run start (fork and non-fork documents):
  the fork's `begin2parse` does the same; a non-fork document never reads the column. One writer, in scope.
- The plan result checks (Python `BoundaryError("plan_result")`, Go `ErrResult`) reach every fork parse through
  `Runner.Run`. They fail a parse only when the sidecar emits a verdict outside the contract; with the fork's functions
  the only reachable case is a dataset whose `artifact_enrichment_vlm_model` is not a 32-hex `tenant_model` id (the
  fork's validator accepts any string; the fork settings corpus carries `vlm-model@inst@Provider`). Lab data read
  2026-10-31 (`fork_dataset_profile`, read-only): the three enrichment-enabled datasets all carry
  `62812a38b00c11f1b27127838a5dd4f4`; heading prefix unset everywhere. See deviations/constraints.

## Shape table (input shape × code path; one pin per cell)

| Cell | Code path | Input shape | Expected | Pin |
|---|---|---|---|---|
| P1 | `enrichment_verdict` → `serialize_plan_result` → `validatePlanResult` | TCM dataset (enabled, VLM `62812a38…`, vision on), document inherits | `{enabled true, expected "7.vlm1.928686bbc4", vlm_model id, vision_for_doc true}`; equals the fork's four functions; Go decodes it | `ForkPlanTests.test_enrichment_verdict_equals_the_forks_functions` (11 golden cases, fork-direct + `plan()` + serializer), `TestPlanEnrichmentGolden`, `TestValidatePlanResult` (tcm) |
| P2 | same | document `artifact_enrichment_enabled: false`, dataset on + model | `enabled false`, `"7"` (no VLM suffix while disabled), model still reported, no refusal | golden case 2 + the explicit opt-out assertion in the same test |
| P2b | same | document true, dataset unset; dataset off; stale document model copy | `true/"7"/""`; `false/"7"/""`; the dataset's pick wins (`""`) | golden cases 3–5 |
| P3 | `admission` | `artifact_heading_prefix_enabled` on the dataset (with/without enrichment on); on the document; document opt-out | refused `artifact_heading_prefix` in fixed order after `artifact_enrichment`; version `7.hp1`; opt-out: no refusal, `"7"` | `test_heading_prefix_is_refused_by_name`, the three refusal-list tests, golden cases 6–9 |
| vision_for_doc | `enrichment_verdict` | document `enable_vision_rag: false` under a vision dataset; vision dataset + EPUB without `vision_adaptive_scope` | `false` with `vision` false; `true` with `vision` false (design Q5's writer case) | golden cases 10–11 |
| serializer shape | `serialize_plan_result` | missing / not a dict / empty / extra key / missing key / non-bool / None / version "" / None / number / 33 chars / dash / newline / model 31 hex / uppercase / `model@inst@provider` / None | `BoundaryError("plan_result")` each; off, tcm, hp, 32-char, lane-off+vision pass | `PlanBoundaryTests.test_result_enrichment_shape`, `test_result_shape` |
| golden digest | host test | the golden's `sources` digests vs the vendored files; `case_fields`; every case's shape | equal; a re-vendor fails until regenerated | `test_enrichment_golden_sources_are_the_vendored_files` |
| Go envelope | `planEnvelope` + `exactObject` | enrichment missing / null / array / extra key / missing key / case-variant key | `ErrResult` each | `TestValidatePlanResult` |
| Go bools | decoder | `enabled` null / 0 / "false"; `vision_for_doc` null / 1 | `ErrResult` (null is not silently false) | `TestValidatePlanResult` |
| Go version | `enrichmentVersionPattern` | "" / null / 7 / 33 chars / `7-hp1` / `7 ` / `7é`; 32 chars admitted; `7.hp1` admitted | refused / admitted | `TestValidatePlanResult` |
| Go model | `vlmModelPattern` | 31 hex / 33 hex / uppercase / `vlm-model@inst@Provider` / null / 1; "" admitted | refused / admitted | `TestValidatePlanResult`, `TestPlanEnrichmentGolden` (lane-off cases) |
| P35 | `resetDocumentForRun` | document stamped `7.vlm1.928686bbc4` | `""` after `PrepareValidatedRun` (non-nil, empty), counters reset in the same UPDATE | `TestPrepareValidatedRunClearsTheEnrichmentStamp` |
| P36 | `mapDocument`, `ColumnMaps["document"]` | production row with `artifact_enrichment_version "2"` | `ArtifactEnrichmentVersion nil`; manifest text names the dropped column and the reason | `TestMapDocument` |

## Test runs

- Go, lab builder (`LAB_RUNTIME_VISION=… bash docker/go-lab-test.sh ./internal/entity/... ./internal/visioncanonical/...
  ./internal/ingestion/... ./internal/forkquery/... ./internal/service/... ./internal/dao/...`): 44 packages `ok`, exit 0
  (log: session scratchpad `go_s1_run1.log`).
- Python host: `python3 -B -m unittest test_canonical_plan` → `Ran 45, OK (skipped=31)` (no pytest on the host).
- Python lab runtime (`ragflow-go-lab-app:local`, `--volumes-from` the ingestor **plus**
  `-v /home/jo/rf/ragflow_go-enrich/vision_sidecar:/sidecar:ro` so the worktree, not the main checkout, is under test;
  marker line printed from the mounted file): `Ran 45 tests in 68 s, OK`.
- `pyright --project vision_sidecar/pyrightconfig.lab.json`: 6 errors, 9 warnings, all pre-existing import-resolution
  diagnostics (`pypdf`, `reportlab`, `docling`, `minio`, `peewee`, `pymysql`, `probe.py:_body`); none on changed lines.
- `python3 -B vision_sidecar/vendor_tool.py verify`: `verified: true` (1297 files).
- `test_canonical_admit` (admit mode shares `admission()`): host `Ran 13, OK (skipped=6)`; lab runtime with the
  `/sidecar` override (marker printed from the mounted file): `Ran 13 tests in 97 s, OK`.
- Not run: `admit_integration_test.go:91` (integration tier, `CallPlan` through the real worker). The two halves of
  the plan contract were verified against the shared golden separately, not end to end.

## Mutation log

One exact-string mutant at a time; Go mutants overlaid read-only into the builder (`BUILDER_EXTRA` bind mount, driver
`mut/gomut.sh` in the session scratchpad), lab Python mutants overlaid at `/sidecar/canonical_plan.py`, host Python
mutants on a scratch copy. 11 Go mutants: 10 killed, 1 equivalent; 12 Python mutants: 12 killed.

| Mutant (cell) | Edit | Result |
|---|---|---|
| G1 (P35) | drop `artifact_enrichment_version` from the reset map | killed: `TestPrepareValidatedRunClearsTheEnrichmentStamp` |
| G2 (P35) | write `NULL` instead of `""` | killed: same |
| G3 (P36) | map the column (`c.ptr`) instead of dropping | killed: `TestMapDocument` |
| G4 (P36) | manifest text back to the bare `drop … artifact_enrichment_version` | killed: `TestMapDocument` |
| G5 (envelope) | accept 10 or 11 keys and drop `enrichment` from the required list | **equivalent**: `exactObject(envelope.Enrichment, …)` refuses a missing/null object on its own; no observable change (G6 shows that line bites) |
| G6 (envelope) | drop the `exactObject` sub-object check | killed: `TestValidatePlanResult` (`enabled null`, `vision_for_doc null`, `enrichment null`, missing key) |
| G7 (version) | drop the version pattern | killed: `TestValidatePlanResult` |
| G8 (model) | drop the model pattern | killed: `TestValidatePlanResult` |
| G9 (version) | `{1,64}` | killed: `version 33 chars` |
| G10 (model) | case-insensitive hex | killed: `model uppercase` |
| G11 (model) | require a model (`\|^$` dropped) | killed: `TestValidatePlanResult`, `TestPlanEnrichmentGolden` (lane-off cases) |
| PH1 (serializer) | `_enrichment_shape` always true | killed: `test_result_enrichment_shape` (every refusal cell) |
| PH2 | version regex `{1,64}` | killed: `version 33 chars` |
| PH3 | model regex case-insensitive | killed: `model uppercase` |
| PH4 | model required | killed: `test_enrichment_golden_sources_are_the_vendored_files` (lane-off golden cases) |
| PH5 | drop the bool type checks | killed: `enabled not a bool`, `enabled none`, `vision_for_doc not a bool` |
| PH6 | serializer does not emit `enrichment` | killed: `test_result_shape`, `test_result_enrichment_shape` |
| PH7 (golden) | tamper a source digest in the golden header | killed: `test_enrichment_golden_sources_are_the_vendored_files` |
| PL1 (P2) | `is_artifact_enrichment_enabled_for_doc(kb, kb)` (the dataset clobbers the document opt-out) | killed: golden cases `document opt-out…`, `document on, dataset unset` |
| PL2 (P1) | `expected_version` hard-coded `"7"` (the lab-side equivalent of a wrong hash) | killed: `tcm dataset…` and five more cases, `test_heading_prefix_is_refused_by_name` |
| PL3 (P3) | remove the heading-prefix refusal | killed: `test_heading_prefix_is_refused_by_name`, `test_refusal_predicates[artifact_heading_prefix]`, three golden cases |
| PL4 (vision_for_doc) | `is_vision_enabled(pc)` (document-only) | killed: `tcm…`, `document opt-out…`, EPUB case |
| PL5 (P2/P3) | pass the effective (merged) config to the fork functions | killed: `document opt-out…`, `document heading-prefix opt-out wins`, `test_heading_prefix_is_refused_by_name` |

The vendored `vision_rag.py` was not mutated (P1's `[:10]` mutant is in vendor code; PL2 is its lab-side equivalent:
any divergence of the plan's version from the fork's function fails the golden equality, which also calls the fork
function directly in the same test).

## Design deviations and observations

- None in behaviour. The result field is required in the envelope (always emitted), which is what the serializer does;
  §0's "optional" reads as optional for consumers.
- The version pattern `^[0-9A-Za-z.]{1,32}$` is defined twice (`visioncanonical.enrichmentVersionPattern`,
  `forkindex.versionText` from S2); `visioncanonical` must not import `forkindex`. Merge-time observation, no action.
- Golden header digests are the files' sha256 (equal to `manifest.json` entries `rag/utils/vision_rag.py`,
  `common/constants.py`); a re-vendor of either fails the host test until the golden is regenerated.

## Review round 1 (Grok, `s1_review_r1.md`; verdict approve with findings)

Each finding verified against the code before acting:

- **F1 (medium, confirmed)**: `artifact_enrichment_vlm_model_for_doc` returns the dataset string unchecked
  (`vision_rag.py:195-204`); the fork's validator accepts any string (`validation_utils.py:572`); the web picker falls
  back to `model@instance@provider` (`model-tree-select.tsx:84-90`). The r0 gate `^[0-9a-f]{32}$|^$` failed the whole
  plan of a document whose enrichment is off. Fix on both sides: `vlm_model` is bounded text (Go `identifier`, Python
  `[^\x00-\x1f\x7f]{0,255}` and trimmed); when `enabled` and non-empty it is a 32-hex id or the plan carries the new
  refusal `artifact_enrichment_vlm_model` (`visioncanonical.RefusalEnrichmentVLMModel`, emitted by `admission()` after
  `artifact_enrichment`); a result with `enabled`, such a model and no such refusal is `plan_result`/`ErrResult`.
- **F2 (confirmed)**: the re-embed runs only inside `_run_artifact_enrichment` (`task_handler.py:865-867`), which the
  fork queues only while `is_artifact_enrichment_enabled_for_doc` (`document_service.py:1806`; the resweep eligibility
  at `:1912` feeds the same queue). `admission()` now refuses `artifact_heading_prefix` only when enrichment is enabled
  for the document and the flag is on; the fork's version still carries `.hp1` whenever the flag is on (unchanged
  fork function). The heading-prefix-alone case left the three one-refusal-per-case tests (it refuses nothing now).
- **F3 (low, does not reproduce)**: Go's RE2 `$` without the `m` flag is end of text (`regexp/syntax`: "$ at end of
  text (like \z not \Z)"); checked empirically on this host (`go run`: `"7\n"`, hex+`"\n"` and `"\n"` all refused by
  the r0 patterns). No pattern change in `plan.go`, and S2's `forkindex.versionText` was left untouched (a `\z` edit
  would be a no-op). The newline cells were added to `TestValidatePlanResult` as evidence (`version trailing newline`,
  `model trailing newline`), and pass against `$`.
- **F4 (confirmed)**: `entity.Document` is in `migrateModels` (`database.go:236`, the `--migrate` action) and not in
  `autoMigrateRuntimeModels` (`:375-387`); `docker/entrypoint.sh:159-162` runs `--migrate` before any server mode.
  Recorded as a deploy constraint below.
- Review's missing cells, all added: heading prefix + document enrichment opt-out (golden case 10); non-hex model with
  document opt-out / with enrichment on / with the dataset off / the settings pin's plain `qwen2.5-vl-3b-instruct-AWQ`
  (golden cases 13–16); `TestPlanEnrichmentGolden` now embeds each case's full `refused` list, so Go is shown to admit
  `artifact_heading_prefix` and `artifact_enrichment_vlm_model`; Go newline cells.

Golden regenerated (16 cases; `heading_prefix_refused` replaced by the full `refused` list per case; same source
digests). Admit parity corpus: `artifact_heading_prefix beside enrichment`, `heading prefix alone plans`,
`vlm model ref beside enrichment`. CANONICAL.md: `vlm_model` text and the two refusal rows (own section only; S3 edits
other sections of the same file in parallel).

Runs after the fixes: Go lab builder, same six package trees (forkindex included): 44 packages ok, exit 0
(`go_s1_run2.log`). Host: `test_canonical_plan` + `test_canonical_admit` → Ran 59, OK (skipped=38). Lab runtime with
the `/sidecar` override (marker printed): `test_canonical_plan` Ran 46, OK; `test_canonical_admit` Ran 13, OK.

Mutants for the new cells (one at a time, same drivers):

| Mutant | Edit | Result |
|---|---|---|
| G12 | drop the "refusal required beside a non-hex model" rule | killed: `model ref, enrichment on, no refusal` / `other refusal`, `model 31 hex, enrichment on`, `model uppercase, enrichment on` |
| G13 | apply the hex gate regardless of `enabled` | killed: `enrichment off`, `plain model name, enrichment off`, `TestPlanEnrichmentGolden` (cases 13, 15) |
| G14 | any refusal satisfies (`len(refused) == 0`) | invalid mutant (unused import, build failed); re-run as G14b |
| G14b | a sibling refusal (`artifact_enrichment`) satisfies | killed: `model ref, enrichment on, other refusal` |
| G15 | drop the identifier bound on the model | killed: `model control character`, `model leading space`, `model over the identifier bound`, `model trailing newline` |
| G16 | `tenantModelID` without `$` | killed: `model 33 hex, enrichment on` |
| PH8 | serializer: refusal not required | killed: the four `enrichment on` cells |
| PH9 | serializer: hex gate regardless of `enabled` | killed: the three `enrichment off` cells, golden cases 13 and 15 |
| PH10 | model bound 1024 | killed: `model 256 chars` |
| PH11 | drop the trim check | killed: `model with a leading space` |
| PH12 | allow control characters | killed: `model with a control character` |
| PL6 (lab) | refuse heading prefix regardless of enrichment | killed: golden cases 9–10, `test_heading_prefix_is_refused_by_name` ×4 |
| PL7 (lab) | drop the VLM-model refusal | killed: golden cases 14, 16, `test_vlm_model_shape_…` |
| PL8 (lab) | refuse the model regardless of enrichment | killed: golden cases 13, 15, `test_vlm_model_shape_…` ×3 |

Totals after the round: Go 17 mutants (15 killed, 1 equivalent G5, 1 invalid G14 replaced by G14b), Python 20 mutants
(20 killed).

## Constraints for later slices

- S5: with `artifact_enrichment` removed, an enrichment-enabled document whose dataset model is not a 32-hex
  `tenant_model` id stays refused by name (`artifact_enrichment_vlm_model`, both sides); a document whose enrichment is
  off plans with the fork's string in `enrichment.vlm_model`. S4's `Image2TextConfig` resolves only the 32-hex shape.
- Deploy: the lab `document` table has no `artifact_enrichment_version` column (checked read-only 2026-10-31; the
  copier never wrote it). It is created only by `bin/ragflow_server --migrate` (`migrateModels`, `database.go:236`);
  server modes' `autoMigrateRuntimeModels` do not add it. The deploy must go through `docker/entrypoint.sh`, which
  runs `--migrate` before any server mode (`entrypoint.sh:159-162`); a process started without it fails every
  `resetDocumentForRun` UPDATE (unknown column), and `PrepareValidatedRun` only warns, so the counts would not be
  taken out of the dataset aggregate.
- `expected_version` is the fork's, never computed in Go (Q5): S4's enqueue compares `document.artifact_enrichment_version`
  with the verdict recorded on the row, and `vision_for_doc` (not `plan.Vision`) decides whether Go resolves the vision
  model for the enrich request (P32a).
- Lab-runtime Python tests of this worktree must mount the worktree's `vision_sidecar` over `/sidecar`
  (`--volumes-from` alone tests the main checkout).
- S5 (removal of the `artifact_enrichment` refusal) flips pins written here: every golden case's `refused` list
  (`plan_enrichment_golden.json`, read by both sides' tests) starts with `artifact_enrichment` where `enabled` is
  true; `test_heading_prefix_is_refused_by_name` and `test_vlm_model_shape_…` expect it first; the
  `artifact_enrichment` cases of the three plan refusal-list tests and the admit corpus expect one refusal. S5
  regenerates the golden's `refused` lists and these assertions.
