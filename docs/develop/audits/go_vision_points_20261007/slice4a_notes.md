# Gate V slice 4a (Go run path wiring) - implementation notes

2026-10-07. Plan `gate_v_plan_v3.md` (v3.1), contracts `slice2_notes.md` (gateway) and `slice3_notes.md` (sidecar).
Not committed. Slice 4b owns purge, the vision store, dataset delete and the status toggle (untouched here; its
in-progress `purge_test.go` cases fail in the shared tree and are not mine).

## What changed

Python (live-mounted sidecar, vendor untouched)
- `vision_sidecar/canonical_plan.py`: `vision` no longer refuses. `vision_admission` decides, with the fork's own
  `is_vision_enabled`, `vision_sparse_mode`, `vision_sparse_model_id`, `vision_quantization`, over
  `effective_vision_config` (a copy of `task_executor._effective_vision_parser_config`, pinned equal to it in the lab
  tests; plan mode does not import the executor). Refusals by name: `vision:non_pdf`, `vision:adaptive_scope`,
  `vision:model_ref` (empty ref), `vision:legacy_model` (fewer than two `@`, or tenant_vision_retrieval_id only),
  `vision:sparse_mode` (anything but off / sentence_transformers), `vision:sparse_model` (sentence_transformers without
  SPLADE). The other stages (artifact_enrichment, visual_graph, toc, figure_description, llm_extras, parent_chunks,
  raptor, structure_compile) still refuse and are not absorbed by vision. The plan result gains `vision` (bool) and
  `vision_settings` (`vision_quantization`, `vision_sparse_mode`, `vision_sparse_model_id` ("" while sparse is off),
  `vision_retrieval_id`; null unless the document runs vision and no vision refusal fired). `serialize_plan_result`
  checks flag/settings consistency and the key set.

Go
- `internal/visioncanonical/plan.go`: `PlanResult.Vision`, `VisionSettings` (+ `Map()`), strict envelope (9 keys, only
  `vision_settings` nullable), `validVisionSettings` (quantization none/int8/binary; sparse off with no model id, or
  sentence_transformers + SPLADE; canonical ref).
- `internal/visioncanonical/index.go`: `IndexRequest.Source/ObjectKeys/VisionModelConfig` (all three or none,
  `validVisionFields`), `VisionModelConfig` (credential-free, `profile` and `runtime_model_name` always on the wire).
- `internal/ingestion/forkrun/visionmodel.go`: `VisionModelResolver` (provider-instance tables, the fork's field
  derivation; `ErrVisionLegacyModel`, `ErrVisionAPIKey`, `ErrVisionKeyPayload`). `forkModels.VisionConfig` in
  `internal/ingestion/service/fork_document.go` delegates; the catalog `max_tokens` fallback is the Go provider manager's.
- `internal/ingestion/forkrun/runner.go`: `visionRun` (model resolved before the ledger is written), `visionAttempt`
  (`PutObject` inventory-first then store, `GetObject`, settings `Recorded`/`Record`), `indexRange` takes the source and range.
- `internal/ingestion/forkrun/sidecar.go`: `maxIndexRequest`/`IndexLimits` (254,454,444), `forkindex.MaxObjectBytes`,
  `ProcessSidecar.Index` takes `fork_vision_runtime` then the tenant lock under one cancel context, `newGateway`
  (ChunkFromRow rows, vision attempt, routes), `visionSettingsGate`, `ErrVisionRuntimeBusy`, `VisionWait`.
- `internal/ingestion/forkrun/store.go`: `GetObject`, `VisionSettings`, `RecordVisionSettings`.
- `internal/entity/fork_profile.go` + `internal/dao/fork_profile.go`: column `vision_settings` (JSON, fork-owned table,
  removed with the profile), `GetVisionSettings`, `SetVisionSettings`. Migration is the existing AutoMigrate of
  `ForkDatasetProfile` (both migrate paths list it); pinned with a pre-column table.
- `internal/ingestion/forkindex/visiongateway.go`: `MaxVisionRangePages` (exported alias, nothing else).
- Docs: `go_lab_rebase_prompt.md` L25, L26; `fork_defects_for_production.md` F-V-1.

## Decisions and deviations

1. Page clamp. The plan's ranges are already clamped to the PDF's page count by the fork's `queue_tasks`
   (`e = min(e-1, pages)`, `to_page <= e`; pinned by `test_plan_ranges_stay_inside_the_pages`), so `ToPage` is the range's
   own. There is no separate page count to clamp with. The runner refuses a vision range longer than
   `forkindex.MaxVisionRangePages` before any work (`TestRunnerRefusesVisionBeforeTheLedger`).
2. Settings record, "exists without record". The gateway's callback cannot tell a create from an upsert, so the
   callback asks Qdrant (`GET /collections/<vision>/exists`) under the tenant lock: absent means "about to be created"
   and records (replacing a stale record a failed create left); present means compare, and a missing record is
   `ErrVisionSettingsUnrecorded`. Nothing is inferred from the incoming range.
3. Lease wait bound `VisionWait = IndexBudget` (3 h 1 min): a holder keeps the lease for at most its index call, whose
   own deadline is `IndexBudget`, so a single waiter always outlasts it. With several waiters the lock is unfair
   and one can starve; it then fails before any write with `ErrVisionRuntimeBusy` (no tenant lock, no gateway) and
   the redelivery or a rerun retries. The plain `ErrLeaseUnavailable` is not reused, so it cannot be mistaken for the
   run-lease redelivery case.
4. Index cap boundary. Pinned in Go at small limits (exactly at the cap is sent, one byte more is `ErrLimit`,
   `TestCallIndexRequestCapBoundary`) and the real constant is pinned against Python's 254,454,444
   (`TestIndexRequestCapPairsWithThePythonCap`). A serialized request of 254 MB is not built in a unit test.
5. Plan-mode flag is per document, not per range (all ranges of a document share the effective config).
6. The sparse model id is "" in the settings while sparse is off (it changes neither schema nor vectors); the fork's
   own value is kept in the config, only the recorded key is normalised.
7. `vision:adaptive_scope` is refused for PDFs too (plan Scope; the fork would only drop page units).
8. The model resolver mirrors the fork's `get_model_config_from_provider_instance` including the default-instance
   fallback; the catalog `max_tokens` comes from Go's provider manager, not the fork's `llm_factories.json`
   (parity risk only when neither model extra nor the Go catalog carry `max_tokens`: both then give 8192 unless the
   fork's catalog lists another value; verify against production's row before the live gate).
9. The sidecar endpoint allowlist needs no Go change: `canonical_index.endpoints()` derives the vision pair from the
   request's `vision_model_config.api_base` (slice 3, mutation M24).
10. `IndexRequest.ObjectKeys` and the gateway's `ObjectKeys` are the range's canonical objects (`IndexAttempt.Objects`).

## Tests

Python (lab runtime): `test_canonical_plan` + `test_canonical_index` + `test_canonical_index_vision` + `test_canonical`:
`Ran 104 tests ... OK (skipped=1)` (`docker run ... -m unittest`, 282 s).
Go (offline builder, unit tier, `./internal/ingestion/... ./internal/visioncanonical/... ./internal/dao/... ./internal/entity/`):
final run (exit 0): `ok forkindex 0.481s`, `ok forkrun 0.616s`, `ok ingestion/service 4.571s`, `ok visioncanonical 0.082s`,
`ok dao 0.417s` (plus every other `./internal/ingestion/...` and `./internal/entity` package ok). 3 min 20 s.

New Go tests: `TestValidatePlanResult` (extended), `TestIndexVisionFieldsAreAllOrNone`, `TestCallIndexRequestCapBoundary`
(visioncanonical); `TestRunnerVisionRangesCarryTheVisionInputs`, `TestRunnerNonVisionRangeCarriesNoVisionFields`,
`TestRunnerRefusesVisionBeforeTheLedger`, `TestVisionAttemptRoutes`, `TestIndexRequestCapPairsWithThePythonCap`,
`TestVisionModelResolver{MirrorsTheForksConfig,Defaults,ProfilePrecedence,Refusals,DefaultInstanceFallback,RightAnchoredSplit}`,
`TestVisionLeaseOrderIsRunVisionTenant`, `TestLostVisionLeaseStopsTheRange`, `TestVisionRuntimeExcludesTwoTenants`,
`TestIndexRefusesWhatItCannotRunSafely`, `TestVisionSettingsGate`, `TestNewGatewayWiresTheVisionRoutes` (forkrun);
`TestForkProfileVisionSettingsRecord`, `TestForkProfileMigrationAddsTheVisionSettingsColumn` (dao).
New Python tests (`test_canonical_plan.py`): `test_result_shape` (extended), `test_vision_admitted_scope`,
`test_vision_refusals_name_the_reason`, `test_vision_refuses_non_pdf`, `test_other_stages_still_refuse_beside_vision`,
`test_plan_ranges_stay_inside_the_pages`, `test_effective_config_equals_the_forks`, `test_plan_flag_equals_index_mode_decision`.

## Mutation checks

Harnesses (session scratchpad `mut4a/`): each row is one edit, the listed test(s) fail, the file is restored. Go rows
ran `CGO_ENABLED=0 go test -run <pins>` for speed; the builder run is the evidence run. Python rows run in a copy of the
sidecar inside the lab image. (`test_cli_isolated_round_trip` also fails in the copy for an environment reason; every
row below names a real test as well.) First pass: 86 Go mutants; 8 rows were compile errors or weak, the tests were
strengthened or the mutants rewritten and re-run; the final status is in the table.

Python (`canonical_plan.py`), 19 of 19 caught:

| id | mutation | caught by |
|---|---|---|
| P01 | non_pdf refusal dropped | test_vision_refuses_non_pdf |
| P02 | adaptive_scope refusal dropped | test_vision_refusals_name_the_reason |
| P03 | tenant-only ref reported as model_ref | test_vision_refusals_name_the_reason |
| P04 | two-part ref admitted | test_vision_refusals_name_the_reason |
| P05 | sparse mode refusal dropped | test_vision_refusals_name_the_reason |
| P06 | sparse model check dropped | test_vision_refusals_name_the_reason |
| P07 | sparse model id kept while off | test_vision_admitted_scope |
| P08 | document opt-out ignored | test_effective_config_equals_the_forks, test_plan_flag_equals_index_mode_decision, test_refusal_predicates, test_vision_admitted_scope |
| P09 | dataset values dropped | test_effective_config_equals_the_forks, test_vision_admitted_scope, test_vision_refuses_non_pdf, others |
| P10 | flag never true | test_vision_admitted_scope, test_plan_flag_equals_index_mode_decision, others |
| P11 | refusal still returns settings | test_vision_refusals_name_the_reason, test_vision_refuses_non_pdf, test_refusal_predicates |
| P12 | quantization not normalised | test_vision_admitted_scope |
| P13 | enable read from the document alone | test_vision_admitted_scope, test_vision_refusals_name_the_reason, test_plan_flag_equals_index_mode_decision, others |
| P14 | serializer skips flag/settings consistency | test_result_shape |
| P15 | serializer skips settings shape | test_result_shape |
| P16 | result omits the vision keys | test_result_shape |
| P17 | artifact_enrichment refusal dropped | test_other_stages_still_refuse_beside_vision, test_refusal_predicates |
| P18 | vision admission short-circuits the other stages | test_other_stages_still_refuse_beside_vision |
| P19 | retrieval id not recorded | test_vision_admitted_scope |

Go, 86 mutants, 85 caught, 1 equivalent:

| id | mutation | caught by |
|---|---|---|
| G01 | plan envelope key count `!= 9` -> `< 9` | EQUIVALENT: `DisallowUnknownFields` rejects the extra key anyway (defence in depth) |
| G02-G03 | plan: flag/settings consistency, settings validated | TestValidatePlanResult |
| G04-G08 | plan: quantization any, sparse-off model id, SPLADE only, other sparse modes, canonical ref | TestValidatePlanResult |
| G09-G11 | plan: settings nullable, exact keys, `vision` required | TestValidatePlanResult |
| G12-G19 | index: all-or-none, model type, ref, bucket, duplicates, source cap (+1), object-count cap | TestIndexVisionFieldsAreAllOrNone |
| G20-G21 | index: validation not called, size cap off by one | TestCallIndexRequestCapBoundary |
| G22-G23 | index: empty source, `profile` omitted when nil | TestIndexVisionFieldsAreAllOrNone |
| G24-G26 | cap: result part, index limits unused, object size literal | TestIndexRequestCapPairsWithThePythonCap |
| G27 | busy lease not named | TestVisionRuntimeExcludesTwoTenants |
| G28-G29 | no lease configured, request/attempt disagreement | TestIndexRefusesWhatItCannotRunSafely |
| G30-G31 | vision lease not taken / taken for text ranges | TestVisionLeaseOrderIsRunVisionTenant (+ TwoTenants) |
| G32 | tenant lock not under the vision lease's context | TestLostVisionLeaseStopsTheRange |
| G33 | vision lease never released | TestVisionLeaseOrderIsRunVisionTenant, TestVisionRuntimeExcludesTwoTenants |
| G34-G40 | gate: record on create, unrecorded refused, key skipped, unrecorded recorded, key named, status/exists parsing | TestVisionSettingsGate |
| G41-G47 | gateway: get/put/gate not wired, object keys, pages, settings, chunk blocks | TestNewGatewayWiresTheVisionRoutes |
| G48-G51 | runner: source / keys / model not sent, vision attempt dropped | TestRunnerVisionRangesCarryTheVisionInputs |
| G52-G55 | runner: ref unchecked, type unchecked, range bound, nil settings | TestRunnerRefusesVisionBeforeTheLedger |
| G56 | vision resolved for every document | TestRunnerNonVisionRangeCarriesNoVisionFields |
| G57 | vision resolved after the ledger | TestRunnerRefusesVisionBeforeTheLedger |
| G58 | object stored before it is inventoried | TestVisionAttemptRoutes |
| G59-G63 | runner: collection name, settings, get/record routing, pages | TestRunnerVisionRangesCarryTheVisionInputs, TestVisionAttemptRoutes |
| G64-G81 | resolver: legacy, bit 128, payload, plain key, disabled, unsupported, profile precedence, token default, catalog, runtime-name order, default-instance fallback (3 mutants), split, http endpoint, ref echoed, tenant scope, bitmask | TestVisionModelResolver* |
| G82-G86 | dao/entity: set/get on a missing profile, dataset scope, non-string value, column dropped | TestForkProfileVisionSettingsRecord, TestForkProfileMigrationAddsTheVisionSettingsColumn |

## Not verified here

- No live run: the lab stack was not touched; acceptance 2-6 (text readback after the engine flag, oracle replay,
  lifecycle) belong to later slices. The vision step of the real sidecar through the Go run path is covered only
  by the unit seams (fake sidecar, helper process, stub Qdrant).
- Slice 4b's purge tests (`TestPurgeDocument*`, `TestPurgerTakesTheVisionStoreFromTheEngine`) failed in the shared tree
  during my first builder run (4b was mid-edit) and passed in the final run.
- `go vet -tags manual ./internal/ingestion/forkrun/ ./internal/visioncanonical/` exits 0 (the `manual` files compile
  against the widened `Store`/`Models` interfaces and the new request/plan types; they were not run).
- Live-gate risk: Python's vision input check refuses an empty `task.language` (`task_language`); `forkTask` sends
  `stringValue(KB.Language)`. Dataset create defaults the column to 'English' and refuses an explicit empty value, so
  only a legacy row with NULL language would fail at the sidecar boundary on its first vision range.
- Deviation 9 holds because, in the lab, the vision `api_base` equals the embedding egress (L14 forwarder is single-destination);
  a different vision `api_base` needs its own forwarder, not only the Python endpoint pair.
- L26 records "a lost vision lease skips compensation" as a choice (conservative: the run lease still keeps other
  writers off the document; the sweep covers the attempt's points), not a necessity.
- `internal/ingestion/forkindex/visiongateway.go` (exported alias `MaxVisionRangePages`) is outside both ownership lists.
- `go vet`/`gofmt -l` clean on the touched packages (local `CGO_ENABLED=0` for the packages that build without cgo).
