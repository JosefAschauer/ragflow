# Gate F slice F-c — Go ports of the fork's settings logic (report, 2026-10-09)

Plan: `gate_f_plan_v2.md` §F2 (+ §F4/F5 for the decisions the ports carry), amended by `gate_f_plan_v2_1.md`,
`gate_f_plan_v2_2.md`, `gate_f_plan_v2_3.md`. Oracle: `vision_sidecar/testdata/fork_settings_golden.json` (F-a,
27 helpers, 674 cases, 91 of them under lab rules). New package `internal/forksettings` (root; `validate/` is F-b).
Pure ports only: no storage, backfill, routes, write-time store steps or reset (F-d … F-g). Nothing is wired into a
route. Not committed; not reviewed by gpt-6.1-sol yet.

## Outcome

Every golden case passes against the Go ports: 674/674 subtests of `TestGoldenCases`, each compared with
`lab_output`/`lab_exception` where the golden has one, otherwise with `output`/`exception`. `TestGoldenPiecesMatchThePorts`
records all 52 `header.extracted` piece hashes, each with the Go code that ports it. All 52 equal the golden. 32
mutations were run: 31 were killed, and 1 is an equivalent mutant (M10, explained below).

## Ports per golden piece

Each row is one golden helper. "Cases" counts all of them; "lab" counts those asserted against `lab_output` or
`lab_exception`. The pieces' sha256 values are in `portedPieces` (`golden_test.go`).

| Golden helper (pieces) | Go port | Cases (lab) |
|---|---|---|
| `deep_merge` | `DeepMerge` (copies, never shares state with its arguments) | 8 |
| `get_parser_config` (+`deep_merge`) | `GetParserConfig(method, cfg, env)`, `baseParserDefaults`, `methodDefaults` | 77 (2) |
| `remap_dictionary_keys` | `RemapDictionaryKeys` | 4 |
| `_flatten_parser_config_ext` | `FlattenParserConfigExt` (in place) | 33 |
| `_merge_parser_config` | `MergeParserConfig` | 6 |
| `update_dataset ext + auto_metadata_config block` | `ApplyDatasetExt(req, ext)` | 11 |
| `update_dataset parser_config block` (parent_child + merge) | `DatasetParserConfigBlock` | 35 |
| `update_dataset vision guard block` (+`vision_quantization`; `vision_index_name`/`VISION_COLLECTION_SUFFIX` → existing `qdrant.VisionCollectionNames`) | `PlanVisionGuard` → `{Refusal, WipeSparse, Quantization}` | 22 |
| `update_dataset chunk-method block` | `DatasetChunkMethodBlock` | 32 (1) |
| `VISION_PARSER_CONFIG_KEYS` | `VisionParserConfigKeys`, `IsVisionParserConfigKey` (19 keys) | 1 |
| `_propagate_vision_settings_to_unparsed_documents` | `VisionSettingsWanted`, `PropagateVisionSettings(cfg, prev, hasPrev, list, write)` | 83 (48) |
| `merge_document_parser_config` | `MergeDocumentParserConfig` | 6 |
| `DocumentService.update_parser_config (pure part)` (+ lab F-SET-13 piece) | `ApplyConfigWrite(stored, ConfigWrite)` | 12 (2) |
| `update_metadata_config write` | `MetadataConfigWrite` + `ApplyConfigWrite` | 16 (13) |
| `_run_sync apply_kb block` | `ApplyKB` | 7 |
| `_normalize_legacy_raptor_config` | `NormalizeLegacyRaptorConfig` | 9 |
| `_parser_config_compilation_template_group_ids` | `TemplateGroupIDs` | 8 |
| `_normalize_parser_config_compilation_template_group_ids` | `NormalizeTemplateGroupIDs` | 6 |
| `_compilation_template_group_id_changed` | `TemplateGroupIDsChanged` | 6 |
| `normalize_ocr_config` | `NormalizeOCRConfig` | 5 |
| `document_ocr_override_changed` | `DocumentOCROverrideChanged` | 10 |
| `turn2jsonschema` (+`metadata_schema`, `_is_json_schema`, `_is_metadata_list`) | `Turn2JSONSchema` | 65 |
| `graphrag_effective_limits` (+`_deployment_limit`, `rag/graphrag/config.py`) | `GraphragEffectiveLimits(cfg, GraphragLookups, env)`, `resolveGraphragLimits` | 36 |
| `validate_document_update_fields` (+ the three `validation_utils` checks, `FileType`, `RetCode`, `FILE_NAME_LEN_LIMIT`) | `ValidateDocumentUpdateFields(req, DocumentRow, docsNamed)` | 38 |
| `DocumentService.trigger_enrichment_backfill_on_config_change` (+`_ENRICHMENT_CONFIG_KEYS`) | `EnrichmentBackfill(old, new, reread) *EnrichmentQueue` | 12 |
| `update_chunk_method` | `PlanChunkMethodUpdate` → `DocumentPlan` | 9 (4) |
| `document PATCH config path` (normaliser, validation, parser_config block, reparse block, `apply_enrichment_override_reset`) | `PlanDocumentPatch` → `DocumentPlan{Refusal, OCROverrideChanged, TemplateGroupChanged, Steps}`; `DocumentPlan.Execute(DocumentEffects)` | 117 (21) |

Pieces with no Go code of their own:
- The five `(validation, F-b)` models belong to the validator worker. They decide which inputs reach the ports
  (`validated: false`).
- `vision_token_pool` has no Go code. The fork only logs a token-pool change (no store step, no decision).
- `TaskStatus` maps to the `Task*` constants.

How the comparison works:
- The golden is decoded with `UseNumber`. Each Go result goes through a JSON round trip, so `reflect.DeepEqual`
  compares number tokens: `2.0` is not `2` (mutation M06 shows this is checked).
- The fork's `calls` are rebuilt by recorders that stand where the generator's stubs stood (`docRecorder`, the
  listing/write callbacks, the lookups) and use the generator's vocabulary.
- Exceptions are compared by class only (`header.case_fields`): KeyError → `ErrUnknownChunkMethod`,
  AttributeError → `ErrNotObject`, LookupError → `ErrDatasetNotFound`, `lab_error: F-SET-11` → `ErrAudioDefaults`.
  A `lab_exception` also carries `calls` and `stored_after`, and both are compared.

Drift evidence:
- SV-b's concurrent re-vendor changed the working-tree golden. `chunk_post_processor.py` has a new file digest, and
  `_parser_config_compilation_template_group_ids` moved from lines 449-474 to 450-475.
- The piece's sha256 is unchanged (`58b4eedf…`), so the per-piece check stays green. Only a moved piece hash would
  name a port to re-check.
- The test reads the working-tree golden, which SV-b had already regenerated by the time it was checked. Its piece hashes equal HEAD's, so the per-piece check stays green while the whole-file digest moved.

## Lab fixes the ports implement (the golden's `lab_output`)

| Rule | Where | Golden evidence |
|---|---|---|
| F-SET-1: a PATCH with `chunk_method` and no `parser_config` keeps the stored keys (only default keys the row lacks are added) | `ConfigWrite.DefaultsFor` → `ApplyConfigWrite` writes `{**defaults, **stored}` | 15 cases fail without it (M03) |
| F-SET-8: closed `ext` | `ApplyDatasetExt(req, ext)` merges the `ext` map it is given, in the fork's order (mapping first, then `ext` wins). "Closed" is a caller contract: the route (F-e) passes F-b's validated `ext`, and refusing keys is the worker's job. The golden's raw-merge cases (nested `ext`, `ext.auto_metadata_config`) pass because the statement is the fork's | 11 cases |
| F-SET-9: refusals before side effects (enabled, not implemented) | The ports are pure and decide before any effect: `PlanVisionGuard` returns a refusal or the store-step intent, and `PlanDocumentPatch` decides everything (incl. F-SET-11) before `Execute` runs a step. The dataset update's order itself (all refusals, then store steps, then one config transaction) is F-e/F-f's | 22 guard cases |
| F-SET-10: the reparse precondition before any write | `DocumentPlan.Execute` calls `CheckReset(first reset)` before the first step. A refusal writes nothing; then the fork's order runs (write, trigger, reset) | M04 |
| F-SET-11: `audio` without `parser_config` is a named error before any side effect | `GetParserConfig("audio")` → `ErrAudioDefaults`, returned by the planners before `Execute` (calls `[]`, row unchanged) | 5 cases (M05) |
| F-SET-12: the enrichment reset is persisted | `ApplyEnrichmentOverrideReset` returns the removed keys; `ConfigWrite.ResetKeys` also deletes them from the stored row | 4 cases (M02) |
| F-SET-13: `raptor` is never deleted implicitly (v2.3, `:1427-1428` removed) | `ApplyConfigWrite` is the `:1416-1426` merge only. A sent `raptor` (`null`, `{}`) is merged exactly as `:1424` does | 63 cases (M01) |

## Deviations and choices the plan left open

1. **Value model.** The ports work on decoded JSON with `json.Number` (decoders use `UseNumber`; F-b's answers
   already do). Defaults carry float tokens (`num("2.0")`), so a stored config round-trips the way the fork stores
   it. `pyEqual`, `truthy` and `pyInt` port Python's `==`, `bool()` and `int()`.
   - The `int()` port reads ASCII digits only. Python also reads Unicode decimal digits; those are rejected here.
   - Values must fit in int64. Only the GraphRAG limits and the env strings go through `int()`.
   - `pyStr` refuses a `float64`, because its Python repr is unknown without the token.
2. **Lab rules only.** No fork mode exists. Every port implements the lab result; the fork-only behaviour exists
   only in the golden's `output`.
3. **Side effects are plans or callbacks.** These include `DocumentEffects` (`CheckReset`, `Reset`,
   `WriteParserConfig`, `TriggerEnrichmentBackfill`), propagation's `list`/`write`, `GraphragLookups`, `ApplyKB`'s
   dataset read and validation's `docsNamed`. F-d … F-g implement them.
4. **Errors the fork swallows are returned.** `PropagateVisionSettings` goes on past a failed document write as the
   fork does, then returns the errors joined. A failed listing is also returned. The caller decides; plan v2 F5
   puts propagation inside the config transaction. `EnrichmentBackfill` never fails, as in the fork.
5. **Vision guard returns intent, not collection names.** The legacy and per-dataset names come from the existing
   port `qdrant.VisionCollectionNames` (`internal/engine/qdrant/vision_lifecycle.go`), which the golden test uses.
   This avoids a second copy of `vision_index_name`. The fork's `hasattr(set_vision_quantization)` belongs to the
   store; the lab's Qdrant store has the method. The absent-collection and failure rules (v2.2/v2.3) are F-f.
6. **G-N2.** The ports take the fork's parser ids. Translation with `entity.LegacyParserID` happens at the call
   site (F-e). The golden case `stored Go id general, fork UI echoes naive (untranslated)` keeps the fork's raw-id
   behaviour. **The "echo `naive` against stored `general` is no change" pin is F-e's** and is not in F-c.
7. **`Turn2JSONSchema`** is a separate port. `common.Turn2JSONSchema` (the upstream extractor prompt) takes typed
   fields and drops empty descriptions, which is a different contract.
8. **Unreachable inputs.** These inputs are refused before the ports by `UpdateDocumentReq`, the route's null-name
   check or `ParserConfig`, and the ports do not mirror them exactly:
   - A non-string document name gets the fork's `AttributeError(...)` message without the duplicate-name lookup.
   - Non-list `parser_config_reset_keys` remove nothing.
   - Lone surrogates in a name are counted as U+FFFD; Python raises instead.
   - `strings.ToLower` replaces `str.lower` in the suffix and chunk-method comparisons. They differ only on special
     casings such as `İ`.
   - For F-SET-11 on the PATCH path, the golden records `calls: []` even after a name lookup. The Go planner's lookup
     is a read that happens first. No golden case combines the two.

## Unit pins beyond the golden

Each pin's Python behaviour was checked on production's interpreter (`docker exec ragflow_test …python`,
read-only; Python 3.13.11).

- `pyvalue_test.go`:
  - `True == 1 == 1.0`, exact int/float equality, symmetry.
  - Truthiness of `0.0`/`-0.0`/`1e-300`.
  - `int()` literals: `int('\x1c12\x1f')` is ValueError while `str.strip` removes those characters; ` `/`　`
    are stripped; underscores are allowed.
  - `str.strip`.
  - `PurePosixPath.suffix`.
  - `re.search(...$)` matching before one final newline.
  - `DeepMerge` not sharing state with its arguments.
- `ports_test.go` (added for two mutation survivors of the first run):
  - An empty `parent_child` on a method without defaults sets no `children_delimiter`.
  - Propagation without a previous config writes a `null` vision key, while a previous `{}` does not.

## Tests (exact lines)

```
bash /tmp/claude-1000/-home-jo-rf-ragflow-go/7640e619-4c36-492c-8672-7660fe70647e/scratchpad/builder-test.sh ./internal/forksettings/... -count=1 -v
  → ok ragflow/internal/forksettings 0.194s; ok ragflow/internal/forksettings/validate 0.251s
    (674 × "--- PASS: TestGoldenCases/…"; log fc-run4.log)
builder-fmtvet-fc.sh (gofmt -l internal/forksettings/; go vet ./internal/forksettings/...)
  → gofmt-exit=0, vet-exit=0 (log fc-vet2.log)
```

## Mutation table

Each mutant was a scratch copy of one file, mounted read-only over `/src/internal/forksettings/<file>` in the builder
(`builder-test-mut.sh`, `MUT_MOUNT`). The live tree was never changed. Runner: `scratchpad/fc_mutate.py`; logs:
`fc-mut-M*.log`; results: `fc-mut-results-full.json` plus the M25 re-run.

| # | File | Mutation | Result (killing test) |
|---|---|---|---|
| M01 | parser_config.go | F-SET-13: fork's raptor deletion restored | KILLED, 63 subtests (update_parser_config, propagation, metadata PUT) |
| M02 | parser_config.go | F-SET-12: reset keys not deleted from the row | KILLED, 4 (PATCH reset cases) |
| M03 | parser_config.go | F-SET-1: defaults merged over the stored config | KILLED, 15 (PATCH / update_chunk_method) |
| M04 | document.go | F-SET-10: no reset precheck | KILLED, 2 (`…reset refuses`) |
| M05 | parser_config.go | F-SET-11: audio → unknown-method error | KILLED, 5 |
| M06 | parser_config.go | float default `2.0` written as `2` | KILLED, 29 |
| M07 | document.go | progress compared exactly | KILLED, 1 (`progress within float tolerance`) |
| M08 | dataset.go | vision model compared with its provider part | KILLED, 1 |
| M09 | dataset.go | propagation skips progress 0 | KILLED, 76 |
| M10 | graphrag.go | `_deployment_limit` without `max(1, …)` | **SURVIVED, equivalent**: its only consumers re-map ≤0 to 1 (`_positive_int(...) or 1`) |
| M11 | metadata.go | `descriptions` fallback dropped | KILLED, 1 |
| M12 | normalise.go | template ids not rewritten in `ext` | KILLED, 3 |
| M13 | parser_config.go | raptor.ext aliases kept | KILLED, 8 |
| M14 | document.go | enrichment queued whatever the run state | KILLED, 3 |
| M15 | document.go | apply_kb `enable_metadata` default true | KILLED, 1 |
| M16 | dataset.go | dataset method change drops vision keys | KILLED, 16 |
| M17 | dataset.go | `ext` does not win over the body | KILLED, 4 |
| M18 | pyvalue.go | bool not numeric (`True != 1`) | KILLED, 93 |
| M19 | pyvalue.go | zero number truthy | KILLED, 77 |
| M20 | pyvalue.go | `int()` strips like `str.strip` | KILLED (`TestPyIntIsPythonInt`) |
| M21 | document.go | leading dot counts as a suffix | KILLED (`TestPathSuffixIsPurePosixPathSuffix`) |
| M22 | document.go | `$` without the final-newline rule | KILLED (`TestFixedParserNameMatchesBeforeAFinalNewline`) |
| M23 | parser_config.go | `DeepMerge` shares custom's values | KILLED (`TestDeepMergeLeavesItsArgumentsUnchanged`) |
| M24 | golden_test.go | a recorded piece hash differs | KILLED (`TestGoldenPiecesMatchThePorts`) |
| M25 | dataset.go | sparse wipe ignores a sparse-model change | KILLED, 1 (`sparse model change`; re-run after a first non-compiling variant) |
| M26 | document.go | config-triggered reset condition inverted | KILLED, 10 |
| M27 | document.go | duplicate name compared case-insensitively | KILLED, 1 |
| M28 | parser_config.go | empty parent_child sets children_delimiter | KILLED (`TestEmptyParentChildSetsNoChildrenDelimiter`; survived the first run, pin added) |
| M29 | graphrag.go | usable context fraction 0.9 | KILLED, 31 |
| M30 | dataset.go | previous None filtered like `{}` | KILLED (`TestPropagationWithoutPreviousWritesNullValues`; survived the first run, pin added) |
| M31 | document.go | PATCH write without the enrichment trigger | KILLED, 95 |
| M32 | dataset.go | propagation write errors swallowed | KILLED, 1 (`document config null`) |

In the first run, M07 and M19 did not compile (unused variable) and were rewritten. Both were then killed.

## Files

New:
- `internal/forksettings/`: `forksettings.go`, `pyvalue.go`, `parser_config.go`, `normalise.go`, `metadata.go`,
  `graphrag.go`, `dataset.go`, `document.go`
- Tests: `golden_test.go`, `pyvalue_test.go`, `ports_test.go`
- This report.

Nothing in `vision_sidecar/`, `internal/ingestion/`, `internal/service/`, `internal/forkquery/` or `cmd/` was edited.
No golden regeneration was needed.

Method note: three edits to the new files were made by Python string replacement run from Bash, not with
Edit/Write: the vision-guard refactor in `dataset.go`, the replacement of `runVisionGuard` and the table rows in
`golden_test.go`, and the removal of an unused import in `document.go`. The tested content is what is on disk;
gofmt and vet are clean.

## Not verified / open for later slices

- The race in which `CheckReset` passes but the actual reset refuses after the config write (the fork's order then
  applies). This belongs to F-g's fence.
- The G-N2 translated "no change" pin (F-e). Wiring of every port (F-d … F-g).
- The F-SET-11 + rename combination (no golden case).
- Unicode-digit `int()` and values beyond int64 (recorded limits).
- The review by gpt-6.1-sol (Acceptance 4) has not been run.
- Next actor: when SV-c/SV-d change `rag/utils/vision_rag.py` and the golden is regenerated,
  `TestGoldenPiecesMatchThePorts` fails by design if the `VISION_PARSER_CONFIG_KEYS` or `vision_quantization` piece
  moved. Re-check `visionParserConfigKeys` / `visionQuantization` against the new source, then re-record the hash
  in `portedPieces`.
