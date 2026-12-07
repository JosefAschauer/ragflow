# P-RC267 U8 implementation record (2026-12-07)

Implements `u8_design.md` r1c (§7 over §6 over §1-§5) on `prc267/go`, from tip `5e32962f4`, one commit per step of
§6 "Order". This record grows with each commit. Nothing was deployed. No lab data was written, the lab DB was not
migrated, no lab container was restarted, and the main checkout and production were not touched.

## Impact (before any edit, at `5e32962f4`)

`codegraph sync` then `codegraph callers <symbol>` in the worktree, for every symbol of design §0 "Changed":

| Symbol | Callers found | Delta against §0 |
|---|---|---|
| `updateForkDatasetPass` | `UpdateForkDataset` `fork_routes.go:480`; `updateForkDatasetVision` `fork_vision_settings.go:278, 288` | none |
| `updateForkDatasetVision` | `UpdateForkDataset` `fork_routes.go:483` | none |
| `UpdateForkDataset` | handler `dataset.go:595` (interface `:59`, fake `fork_settings_test.go:76`); 42 test sites in `internal/service/dataset` | none (the full test list is the drain-reach list, written before U8-c) |
| `forkVisionStoreOf` | `planForkVision` `:315` (reference); `forkmode_off_test.go:203, 207` | none |
| `visionRunKeys` | `refuseUnsetVisionKeys` (reference, `:126`) | none |
| `SetVisionQuantization` | interface `vision.go:18` ← `TestVisionStoreQdrant119` `conformance_integration_test.go:115`; `*Client` ← `storage_test.go:84, 87, 90` | none; no production caller |
| `updateDatasetPagerankChunks` | `UpdateDataset` `update.go:519`; `updateForkDatasetPass` `fork_routes.go:746` | none |
| `visionQuantization` | `VisionAdmission` `vision.go:57`; `VisionSchemaInputsOf` `vision.go:156` | none |
| `forkDatasetResponse` | `CreateForkDataset` `:370`; `updateForkDatasetPass` `:750` | none |
| `installVisionFakes` | `visionFixture`; `TestUpdateForkDatasetReverifiesTheVisionReference` `fork_routes_test.go:652`; `TestIntegrationForkSettingsGoldensWithTheRealValidator` `fork_routes_integration_test.go:184` | none (§7 F3) |

Serena `find_referencing_symbols`: **not run**. No Serena tool is exposed in this implementer session (the tool list
has none, and no deferred-tool loader is available). Method values and callbacks are closed by the literal sweeps
named in each step.

## Step 1: U8-G control run plus one case per helper family (no source change)

Commit: this record and `u8g/step1_*` only. `TestGoldenCases` is strict both ways and the sidecar `GeneratorTests`
regenerate and diff, so the generator change, the regenerated golden and the Go runners land together in step 5.
Step 1 runs on a scratch copy only.

### Control

`git archive HEAD vision_sidecar` (HEAD `5e32962f4`) in the session scratchpad, the unchanged generator through
`u7_c2_discriminator/gen.sh` (lab image `ragflow-go-lab-app:local`, `--network none`, read-only mount, `python -B`,
`PYTHONDONTWRITEBYTECODE=1`): rc 0, empty stderr, `cmp` against the committed `fork_settings_golden.json`: **equal**,
sha256 `e5c12dd0…1ac32` (`u8g/step1.sha256`).

### One case per family

The scratch generator (`u8g/step1_generator.patch`, a diff against the control copy) adds:

- extraction: `VISION_GENERATION_MAX`, `_checked_generation` (the converge names the current generation, so
  `vision_index_name` is now called with a generation and needs them; `vision_index_name` joins `IMPORTS`);
  `CONVERGED`, `UNCONVERGED`, `UNKNOWN`, `COLLECTION_LEVEL`, `ConvergeOutcome`, `_converge` from
  `vision_quantization_converge.py`; `_VISION_CONVERGE_DEADLINE_S`, `_VISION_COLLECTION_LEVEL`, `_ConvergeHandle`,
  `_converge_failure_text`, `_converge_response_text`, `_post_commit_result` from `dataset_api_service.py`; the PageRank
  failure f-string, cut out of `update_dataset`'s `if pagerank_changed:` / `if error:` block by `ast` (the write-back
  statement before it is a `cut` asserted by its text; the return's shape `_post_commit_result((False, f"..."), …)` is
  asserted) and wrapped as `pagerank_not_applied_text(req, error)`;
- plumbing (not a crossing): `define_decorated` (a piece that starts at its first decorator; `define` takes the
  `class` line only); `sys.modules[NS.__name__]` registered, because `dataclasses` reads the class's module for
  string annotations; `NS["dataclass"]`, `NS["asyncio"]` (real), `NS["time"]` (a fixed `monotonic`, so a step that
  has not finished is past its deadline and never waited for);
- drivers: `call_converge` (scripted `rows`, `reads`, `writes`; the calls journal and the outcome; a script that runs
  out is a harness fault, because `_converge`'s own `except` would turn a stub error into a reason text; a script
  left over stops generation), `call_converge_response` (a real `concurrent.futures.Future`, done with an outcome or
  never done), the PageRank lambda.

Run: rc 0, empty stderr, sha256 `0844a07f…4822`. Against the control: the four new helpers only; no existing helper
changed; `header.cuts` adds `_converge` and `update_dataset PageRank failure text`; `header.extracted` adds the 15
pieces above, none changed; `header.sources` adds `vision_quantization_converge.py`. The four cases
(`u8g/step1_family_cases.json`):

| Family (design Q5) | Case | Result |
|---|---|---|
| `ConvergeFailureText` (`_converge_failure_text`) | int8, mismatch | the text with " Save again to apply it." |
| `ConvergeResponseText`, `PostCommitMessage` (`_converge_response_text, _post_commit_result`) | not finished, over a success | the "within 10 s and continues in the background" text; the result `[false, text]` |
| `ConvergeVisionQuantization` (`_converge`) | differing mode: one write, then the read confirms | `read_row, read, write int8, read_row, read`; CONVERGED |
| `PageRankNotAppliedText` (the f-string) | a positive value, a store error | "PageRank 5 was not applied … (index not found); the other settings were saved. Retry." |

**Family fallbacks: none.** Every family is cut and driven from prod's code.

### Commands

| Command | Result |
|---|---|
| `git archive HEAD vision_sidecar \| tar -x` (scratch `ctl/`), `bash gen.sh ctl/vision_sidecar ctl.json` | rc 0, stderr empty |
| `cmp ctl.json vision_sidecar/testdata/fork_settings_golden.json` | equal |
| `cp -a ctl work`, edits to `work/…/gen_fork_settings_golden.py`, `bash gen.sh work/vision_sidecar step1.json` | rc 0, stderr empty |
| `python3 -B` diff of `step1.json` against `ctl.json` (helpers, header) | four new helpers, nothing changed |
| `git check-ignore -v u8g/*` | nothing ignored |

## Step 2: U8-d's upstream PageRank tolerance pins d4, d5 on today's code (A3)

### What changed

- New `internal/service/dataset/update_pagerank_test.go`: `pagerankEngine` (embeds `fakeChatDocEngine`,
  `SupportsPageRank` true, `UpdateChunks` answers a scripted error and counts calls) and
  `TestUpdateDatasetPagerankStoreAnswers` with two subtests on the SQLite test DB (`setupDatasetUpdateTestDB`):
  - d4: `types.ErrIndexNotFound` → `CodeSuccess`, no error, one store call, the row keeps the saved 7;
  - d5: another store error → `CodeServerError` with the store error, one store call, the row keeps 7.
- No production code changed. The pins are green on `update.go` as it is, before the helper split.

### Impact re-check

`codegraph callers updateDatasetPagerankChunks`: `UpdateDataset` `update.go:519`, `updateForkDatasetPass`
`fork_routes.go:746`, as §0. `codegraph callers UpdateDataset` (`update.go`): 58 callers, all tests plus the handler;
no existing test reaches the PageRank store call with a page-rank capable engine (`fakeChatDocEngine.SupportsPageRank`
is false; `TestUpdateDatasetPagerankUnchangedIsANoOpOnInfinity` pins the pre-commit refusal only).

### Shape table (step 2 cells)

| Cell | Input shape | Code path | Pin |
|---|---|---|---|
| d4 | upstream `UpdateDataset`, positive PageRank change, store answers `ErrIndexNotFound` | `updateDatasetPagerankChunks` swallow | `…StoreAnswers/d4` |
| d5 | same, store answers another error | `UpdateDataset` `:519-521`, 500 | `…StoreAnswers/d5` |

### Mutants (each a read-only overlay of `update.go`, `-run TestUpdateDatasetPagerankStoreAnswers`)

| Mutant | Change | d4 | d5 |
|---|---|---|---|
| m2a | the `ErrIndexNotFound` swallow dropped | **killed** (`code = 500 … want 0`) | pass |
| m2b | every error swallowed | pass | **killed** (`code = 0 … want 500`) |
| m2c | the upstream route writes `pagerank = 0` back before the store call | **killed** (`pagerank = 0, want the saved 7`) | **killed** |

### Commands

| Command | Result |
|---|---|
| `GO_LAB_BUILD=…/build-u2adm LAB_RUNTIME_VISION=… flock …/.unit.lock docker/go-lab-test.sh -v -run TestUpdateDatasetPagerankStoreAnswers ./internal/service/dataset/` | rc 0, both subtests PASS, `ok ragflow/internal/service/dataset` |
| the same with `BUILDER_EXTRA` overlay m2a / m2b / m2c | rc 1 each, failures as in the table |
| `… docker/go-lab-test.sh ./internal/service/dataset/` | rc 0, `ok ragflow/internal/service/dataset 11.850s` |

## Step 3: U8-e, Binding 5

### What changed

- `fork_vision_settings.go`: `visionRunKeys` is `enable_vision_rag`, `vision_sparse_mode`, `vision_adaptive_scope`;
  the comment says why (`vision_quantization` is a vendored `VISION_DATASET_DEFAULTED_KEYS` key). Go writes no default.
- `fork_vision_settings_test.go`:
  - `TestUpdateForkDatasetVisionRefusesBeforeAnySideEffect`: the rows "null quantization through ext" and "stored null
    quantization and tenant id, a vision-key save" are gone (inverted below); new row e3 "null enable flag over a
    null quantization" answers exactly `refusalVisionUnset` with `enable_vision_rag` alone.
  - `TestUpdateForkDatasetVisionDecision`: new rows e1 (null through ext over int8 with 3 current points: in place,
    the record's quantization `none`, the stored key null), e2 (stored null quantization and tenant id, a
    `vision_topk` save: step 0, record kept), e6 (quantization absent stored and sent, a stages 3→2 change with
    points: in place, record `none`, nothing written for the key). Two optional row fields: `after` (the stored keys
    to check instead of the body's) and `quant` (the in-place record's quantization).
- `internal/forksettings/vision_test.go` (e5): `TestVisionAdmission` "null quantization records none",
  `TestVisionSchemaInputsOf` "null quantization". The absent cells exist already ("falsy mode is off", "absent keys").
- `vision_sidecar/test_canonical_plan.py` (e4): the asserted set is the vendored three keys; four quantization
  cells over a document with int8 (dataset without the key: no key; null: null; `none`: `none`; empty dataset config:
  the document's int8).
- `docs/develop/go_lab_rebase_prompt.md:2228-2234`: the null rule names the three keys and says why quantization is
  not in it.
- e1's second half ("the converge writes `none`") needs the converge and lands with U8-c (step 7).

### Impact re-check

`codegraph callers visionRunKeys`: `refuseUnsetVisionKeys` only (caller `decideForkVision`). Writers this narrows: the
null rule can only refuse the settings PUT (`UpdateForkDataset`); it now refuses less, so no writer is newly refused.
`git grep -n "vision_quantization is null"` over `internal/`: no hit left.

### Shape table (step 3 cells)

| Cell | Input shape | Code path | Pin |
|---|---|---|---|
| e1 | ext null over stored int8, points | `refuseUnsetVisionKeys` admits; plan in place | `…VisionDecision/e1` |
| e2 | stored null quantization and tenant id, retrieval-only key | admits; step 0 | `…VisionDecision/e2` |
| e3 | null enable flag and null quantization | refusal names the run key only | `…RefusesBeforeAnySideEffect/null enable flag over a null quantization` |
| e4 | sidecar `effective_vision_config`, four dataset shapes | `canonical_plan.py:321-341` with the vendored set | `test_canonical_plan.ForkPlanTests.test_effective_config_mirrors_the_datasets_defaulted_keys` |
| e5 | null quantization into `VisionAdmission`, `VisionSchemaInputsOf` | `visionQuantization` | the two new rows |
| e6 | quantization absent stored and sent, a V7 change with points | admits; in place; no default written | `…VisionDecision/e6` |

### Mutants

| Mutant | Change | Killed by |
|---|---|---|
| m3a | `vision_quantization` back in `visionRunKeys` | e1, e2, e6, e3 |
| m3b | the route writes `"none"` into an unset quantization | e1, e6 (e2 checks only its own key: it pins admission) |
| m3c | `visionQuantization` answers `""` for null | e5 (both rows) |
| m3e (sidecar) | `effective_vision_config` skips the defaulted handling for `vision_quantization` (scratch copy, `canonical_plan.py` is outside the manifest) | e4 (2 sub-cells: dataset without the key, dataset null) |

### Commands

| Command | Result |
|---|---|
| `go-lab-test.sh -v -run 'TestUpdateForkDatasetVisionDecision\|TestUpdateForkDatasetVisionRefusesBeforeAnySideEffect' ./internal/service/dataset/` | rc 0, e1, e2, e6, e3 PASS |
| `go-lab-test.sh -v -run 'TestVisionSchemaInputsOf\|TestVisionAdmission' ./internal/forksettings/` | rc 0, both new rows PASS |
| the two runs with overlays m3a, m3b (`fork_vision_settings.go`), m3c (`forksettings/dataset.go`) | rc 1 each, as in the table |
| lab image, `git archive HEAD vision_sidecar` + the edited `test_canonical_plan.py`, `python -B -m unittest -v test_canonical_plan.ForkPlanTests.test_effective_config_mirrors_the_datasets_defaulted_keys` | `Ran 1 test`, OK |
| the same, control (`HEAD` as is) | FAILED (the known red: the two-key set) |
| the same on the m3e copy | FAILED (failures=2) |
| lab image, `-m unittest test_canonical_plan`, edited copy / control | `Ran 61 tests` OK / FAILED (failures=1, the known red) |
| `python3 -B vendor_tool.py verify` on the edited copy | `"verified": true`, 1452 files |
| `go-lab-test.sh ./internal/service/dataset/ ./internal/forksettings/...` | rc 0, `ok` for dataset, forksettings, forksettings/validate |
| `gofmt -l internal/service/dataset/ internal/forksettings/` (after `gofmt -w vision_test.go`) | nothing |

## Step 4: U8-a, the strict reader and the one-PATCH writer

### What changed

- `internal/engine/qdrant/vision.go`:
  - `VisionStore` gains `VisionQuantizationState`.
  - `SetVisionQuantization` (R6): the `InspectVisionCollection` pre-check, the `ErrScope` on an absent collection and the
    equal-mode early return are gone. It refuses an invalid mode and a non-`_vision` name (F4: `IsVisionCollection`,
    no `ParseVisionName`) before any request, then sends one PATCH (body unchanged); every error, a 404 included,
    is returned.
  - New `VisionQuantizationState(ctx, collection) (state, exists, err)` (R5 as amended by F4 and §6): the same name
    refusal; one GET; only a `*StatusError` 404 is absent; prod's rule in prod's order (vectors not an object,
    per vector missing or collection-level, then per vector the mode and `on_disk`, then agreement) via
    `vectorQuantizationMode` (prod's `_vision_quantization_mode`). The two non-mode answers are unexported
    literals (`visionStateMismatch`, `visionStateCollectionLevel`). A named vector that is not a JSON object reads
    `mismatch` (prod's client would fail to parse it; not pinned).
- `internal/forksettings/converge.go` (new): `VisionStateMismatch`, `VisionStateUnknownCollectionLevel` (design §6
  "Home of the state strings"); step 5 adds the converge functions to this file.
- Tests: new `vision_quantization_test.go` (`package qdrant`: a1-a13, a15); new `vision_state_names_test.go`
  (`package qdrant_test`, imports `forksettings`: the reader's two non-mode answers equal the exported constants);
  `storage_test.go` `TestExistingVisionSchemaAndQuantization` inverted (three sets are three PATCHes, no read,
  `patched == [binary binary none]`); `conformance_integration_test.go` `TestVisionStoreQdrant119` (a14): the reader
  after the create (`none`), on an absent name (absent), and after each PATCH int8, binary, none.
- `COVERAGE.md:39`: the row names the converge, the one PATCH and the reader.

### Impact re-check

- `codegraph callers SetVisionQuantization`: `TestVisionStoreQdrant119` (interface), `storage_test.go:84-90`; no
  production caller (the converge is the first, step 6). `git grep 'qdrant\.VisionStore\b\|VisionStore interface\|VisionStore = '`:
  the interface's only implementer is `*Client` (`vision.go:37`) and its only other use is
  `conformance_integration_test.go:73`, so the widening breaks no fake.
- `InspectVisionCollection` keeps its callers except the removed one in `SetVisionQuantization`.
- `forksettings` imports neither `engine/qdrant` nor anything that does (`git grep '"ragflow/'` over its files:
  `common`, `entity`, `pyvalue`), so `qdrant_test` importing it makes no cycle.
- Compile-only check of every tag (`-tags cgo,static,integration,manual,e2e,linux -run XXX_none` over
  `./internal/engine/... ./internal/service/... ./internal/forksettings/... ./internal/ingestion/... ./internal/handler/...`):
  50 packages `ok`; one build failure, **pre-existing and unrelated**: `internal/ingestion/task/pipeline_e2e_test.go:75,99`
  calls `elasticsearch.NewEngine` / `infinity.NewEngine` without the `context.Context` argument they now take (the
  file is not touched by U8). Reported to the lead.

### Shape table (step 4 cells; final pins)

| Cell | Input shape | Pin (subtest of `TestVisionQuantizationStateReadsProdsRule` unless named) |
|---|---|---|
| a1 | none (no config, no `on_disk`), int8, binary on both vectors | `a1 none…`, `a1 int8`, `a1 binary` |
| a2 | none with `on_disk` null / false; config null | `a2 …` (absent is a1's none) |
| a3 | the vectors disagree | `a3 the vectors disagree` |
| a4 | product; a non-int8 scalar; a multi-bit binary | `a4 …` ×3 |
| a5 | `always_ram` false and a `quantile`; binary `one_bit`; binary null encoding | `a5 …` ×3 |
| a6 | int8 not on disk; none on disk; on disk on one vector only | `a6 …` ×3 |
| a7 | a missing vision vector; an unnamed vector; `vectors` not an object | `a7 …` ×3 |
| a8 | collection-level only; own config over one; dense collection-level with late missing | `a8 …` ×3 |
| a9 | 404 | `a9 404 is absent` |
| a10 | 500; undecodable body; transport error | `TestVisionQuantizationStateErrors` ×3 |
| a11 | request count | every row of the reader table asserts exactly `GET /collections/<c>` |
| a12 | writer, each mode | `TestSetVisionQuantizationIsOnePatch/a12 {none,int8,binary}` |
| a13 | writer 404; invalid mode; a non-vision name and a chunk collection (writer and reader) | `…IsOnePatch/a13 …` |
| a14 | lab Qdrant 1.19.0: create none, absent name, PATCH int8/binary/none each read back | `TestVisionStoreQdrant119` (integration) |
| a15 | dense int8 not on disk, late on the collection level | `a15 …` |
| names | the two non-mode answers | `TestVisionQuantizationStateNamesAreForksettingsConstants` |
| R6 inversion | three sets, an equal mode included | `TestExistingVisionSchemaAndQuantization` |

### Mutants (final pin set; each a read-only overlay of `vision.go`; all 17 killed, 0 compile errors)

A first battery found three survivors, which were bad mutants or a gap: m4a did not compile (unused `status`); m4d
left the first-loop check in place; m4h survived because every product row was on disk (none + on disk is
`mismatch` anyway). The pin set gained "a4 product, not on disk"; the mutants were fixed, and all were rerun on the
final pins.

| Mutant | Change | Killed by |
|---|---|---|
| m4a | 404 not absent | a9 |
| m4b | every error absent | a10 ×3 |
| m4c | no collection-level check | a8 ×2, a15 |
| m4d | collection-level check after the mode check | a8 ×2, a15 |
| m4e | `on_disk` ignored | a6 ×3 |
| m4f | any binary encoding | a4 multi-bit |
| m4g | any scalar | a4 non-int8 scalar |
| m4h | an unknown config reads none | a4 product, not on disk |
| m4i | the vectors may disagree | a3 |
| m4j | a missing vector reads unquantized | a7 unnamed vector |
| m4k | the writer inspects before the PATCH | a12 none (and the R6 inversion in run 1) |
| m4l | the writer takes any name | a13 non-vision, chunk collection |
| m4m | the reader calls `/exists` first | a11 (25 rows) |
| m4n | `always_ram` compared | a5 |
| m4o | null `on_disk` reads true | a1 none, a2 null |
| m4q | the mismatch literal changed | 11 mismatch rows and the names test |
| m4r | the reader takes any name | a13 (the reader half) |

### Commands

| Command | Result |
|---|---|
| `go-lab-test.sh -v -run 'TestVisionQuantizationState\|TestSetVisionQuantizationIsOnePatch\|TestExistingVisionSchemaAndQuantization\|TestVisionQuantizationStateNamesAreForksettingsConstants' ./internal/engine/qdrant/` | rc 0, all PASS |
| `GO_LAB_TEST_NETWORK=ragflow-go-lab_qdrant-go-private BUILDER_EXTRA="-e QDRANT_CONFORMANCE_ENDPOINT=http://qdrant-go:6333 -e QDRANT_CONFORMANCE_PREFIX=ragflow_conformance_78apra0kr7b1ra76" go-lab-test.sh -tags integration -v -run TestVisionStoreQdrant119 ./internal/engine/qdrant/` | rc 0, PASS on Qdrant 1.19.0 (a first try with a too-short random prefix was refused by the test's own guard before any request) |
| `curl http://172.20.0.2:6333/collections` (host probe of `qdrant-go`) | no `conformance` collection left |
| compile-only, all tags (above) | 50 `ok`; `internal/ingestion/task` fails to build, pre-existing |
| `go-lab-test.sh ./internal/engine/qdrant/ ./internal/forksettings/... ./internal/service/dataset/` | rc 0, all `ok` |
| `mut/run.sh` (17 overlays, the four tests above) | 17 × rc 1, each with failing subtests, 0 compile errors |
| `gofmt -l internal/engine/qdrant internal/forksettings` (after `gofmt -w vision_quantization_test.go`) | nothing |

### Additional mutant checks (after the battery)

- The top-level kills, read from the final logs (`^--- FAIL`): m4k also fails `TestExistingVisionSchemaAndQuantization` (the
  R6 inversion); m4q also fails `TestVisionQuantizationStateNamesAreForksettingsConstants`.
- m4s, the collection-level literal changed: `TestVisionQuantizationStateNamesAreForksettingsConstants` FAIL.
- a14 (integration, each run under a fresh prefix, with the overlay):
  - m4a (404 not absent): FAIL at the absent-name read.
  - m4t (the PATCH sends `on_disk: false` always): FAIL, `state … = "mismatch" … want "int8"`.
  - m4e (`on_disk` ignored in the reader): PASS. This is expected: real Qdrant never returns an inconsistent
    `on_disk`, so a14 cannot see the reader's `on_disk` check. a6 pins that check at the unit tier.
  - After the three runs, a host probe of `172.20.0.2:6333/collections` shows no `conformance` collection left.

### Pre-existing failure (reported, not fixed)

| UNIT | VERDICT | REASON | EVIDENCE | SCOPE |
|---|---|---|---|---|
| compile-only check of the `e2e` tag | FAIL, pre-existing | `elasticsearch.NewEngine` and `infinity.NewEngine` now take a `context.Context`; the e2e test was not updated | `internal/ingestion/task/pipeline_e2e_test.go:75:44`, `:99:39` ("not enough arguments"); `git diff 5e32962f4 -- internal/ingestion/task internal/engine/elasticsearch internal/engine/infinity` is empty; the file was last changed in `b4b850f6f` (2026-10-20) | that test file only; outside U8 |

### Disclosures (steps 1-4)

- The step 2 record was appended with a shell heredoc, not the Edit tool. Every later record change used Edit.
- The step 4 commit was amended twice to add this record (`5f9567968` → `ca1cb5af6` → the final hash in the hand-back).
- Serena was not run (no tool in this session).
- Not yet run: `bash build.sh --go`, the binary help per mode, and the `ld.lld` check. No production binary changed
  behaviour at a mode boundary so far; this is due with step 6.
- Not run since step 3: the `service/dataset` integration tier. Only the compile-only all-tags check covers it.

## Step 5: the rest of U8-G (the four helper families, the Go functions, the regenerated golden)

Implementer session 2 (this and later steps). Serena: the server's instructions are in the session, but no Serena
tool is callable (none in the tool list); not run. Method values and callbacks are closed by literal sweeps.

### Impact

- `codegraph callers visionQuantization`: `VisionAdmission` `vision.go:57`, `VisionSchemaInputsOf` `vision.go:156`, as
  §0. Exported as `VisionQuantization`, body unchanged; `git grep 'isionQuantization('` over `internal/forksettings`:
  the two callers and the definition, nothing else.
- New symbols only otherwise (no caller yet): `ConvergeVisionQuantization`, `ConvergeFailureText`,
  `ConvergeResponseText`, `PostCommitMessage`, `PageRankNotAppliedText`, `ConvergeOutcome`, `ConvergeRow`,
  `ConvergeDeadline`, `ConvergeConverged/Unconverged/Unknown`.
- Readers of the golden (`git grep -l fork_settings_golden` outside `docs/`): `internal/forksettings/golden_test.go`,
  `internal/service/dataset/fork_guard_golden_test.go` (`TestForkGuardSettingsGolden`),
  `vision_sidecar/test_fork_settings_golden.py`, `vision_sidecar/test_canonical_validate.py`; `forksettings.go` and
  `README.md` are prose. All four were run. Fixed helper lists outside the generator (`git grep _vision_change_decision`):
  only `test_fork_settings_golden.py` holds one; no helper-name list in `ports_test.go`.
- `golden_test.go` now imports `internal/engine/qdrant` for the collection-name closure; qdrant imports only `common`
  and `engine/types`, and the package compiles (no cycle). §5's open item "the golden runner's imports" is closed.

### What changed

- Generator (`vision_sidecar/harness/gen_fork_settings_golden.py`): the step 1 patch plus the full case lists of the
  four families (`converge_cases`). `header.sources` adds `vision_quantization_converge.py`; `header.extracted` adds the
  15 step 1 pieces; `header.cuts` adds `_converge` and the PageRank write-back. No existing helper and no existing
  piece changed (checked by a `python3 -B` diff of the regenerated golden against the control).
- Golden: regenerated, sha256 `6264639e…70ff`.
- `internal/forksettings/converge.go`: the end states, `ConvergeDeadline` (10 s), `ConvergeOutcome` (prod's None is
  `""` in `Mode` and `Read`), `ConvergeRow`, `ConvergeVisionQuantization` (with prod's `except Exception` branch as a
  `recover`: UNKNOWN, `unexpected error: <value>`, the seen mode and read), `ConvergeFailureText`,
  `ConvergeResponseText`, `PostCommitMessage`, `PageRankNotAppliedText`. `visionQuantization` is exported.
- **Deviation from R7's signature (binding of step 4's resume notes):** `ConvergeResponseText(submitted bool, outcome
  *ConvergeOutcome, savedConfig map[string]any, deadline time.Duration)`. R7's form (a nil outcome is "not finished")
  cannot say "no handle", so the "no handle" rule would have lived in the route and the runner. It takes the saved
  config, not a mode, so `vision_quantization(saved_parser_config)` is inside the function too. `PostCommitMessage(ok,
  message, text) (bool, string)` decides "success becomes refusal" and the join with one space. The route (step 7)
  calls exactly these two; the code of a kept failure stays the route's.
- Runners (`golden_test.go`): `_converge_failure_text`, `_converge_response_text, _post_commit_result`
  (`runConvergeResponse`: JSON decoding, `""`/null mapping, and the two calls; no rule), `_converge` (`runConverge`:
  scripted closures, the collection closure is `qdrant.VisionName` as the service will name it, a script that runs
  out or is left over fails the case), `update_dataset PageRank failure text`. 15 `portedPieces` rows.
- `converge_test.go` (new, unit): b15 (the name cannot be built, first pass and a later pass) and a step that panics
  (the earlier read kept); prod's `except Exception` exits, which the golden cannot drive.
- `test_fork_settings_golden.py`: `test_converge_cases`, the fixed case lists of the four families plus the stall
  case's two writes.

### Shape table (step 5 cells; one golden case or unit pin per cell)

| Cell | Input shape | Path | Pin |
|---|---|---|---|
| b1 | collection absent | `!exists` | `_converge/collection absent` |
| b2 | equal (generation 0, generation 1) | `state == mode` | `collection equal`, `generation 1, collection equal` |
| b3 | the reader fails | read error | `the reader fails` |
| b4 | the row read fails | row error, no store call | `the row read fails` |
| b5 | row gone | `!found`, mode null | `row gone` |
| b6 | vision off: false, null, absent, 0, empty config; on: 1, the string "false" | `truthy` | `vision off: …` ×5, `vision on: …` ×2 |
| b7 | collection level (first pass, a later pass, the third pass) | the check before the stall rule | `collection level`, `… on a later pass`, `… on the third pass: UNKNOWN before the stall rule` |
| b8 | differing mode; `mismatch`; null and absent and unknown mode read `none` | write, next pass reads | `differing mode …`, `mismatch …`, `null mode …`, `absent mode …`, `an unknown mode …` |
| b9 | the write does not take | two writes, then UNCONVERGED | `the write does not take …` |
| b10 | the mode changes; the generation moves with the same mode | `is_new` resets the count | the two `… the stall count starts again` |
| b11 | the write fails but applied; fails and not applied | write error ignored, read again | `the write fails but was applied`, `the write fails and did not apply …` |
| b12 | a bump before the write (404); a row delete before the write | next pass | `a bump before the write …`, `a row delete before the write …` |
| b13 | a stale overwrite | repaired on the newest row | `a stale overwrite …` |
| b14 | seven new passes | no cap | `many new passes in a row: no cap` |
| carry | vision off, row read failure, reader failure on a later pass | the seen mode and read | the three `… on a later pass` cases |
| b15 | the name cannot be built (first, later pass) | `unexpected error` | `TestConvergeVisionQuantizationUnexpectedErrors/b15 …` ×2 |
| panic | a step panics on a later pass | the `recover` | `…/the reader panics on a later pass …` |
| D3 text | none, int8, binary × not read, `mismatch`, collection level | "Save again" except collection level | `_converge_failure_text` ×9 |
| response | no handle; CONVERGED; UNCONVERGED; UNCONVERGED on another mode; UNKNOWN reader, first row read (null mode), collection level; not finished; not finished without the key — each over a success and a failure | `ConvergeResponseText`, `PostCommitMessage` | `_converge_response_text, _post_commit_result` ×18 |
| PageRank | positive, 0 × a store error, "the store refused the update" | `PageRankNotAppliedText` | ×4 |

Not pinned, no Go path: prod's "not a Qdrant store" exit of `_converge` (Go submits nothing without a store, R3) and
"submit raised" / a future that raises (`_converge_response_text`'s `outcome is None` branch).

### Mutants (read-only overlays of `converge.go`; `-run 'TestGoldenCases|TestConvergeVisionQuantizationUnexpectedErrors'`)

A first battery had one survivor, m5e (the collection-level check moved after the stall rule): no case reached a
collection-level read at a stall count of 2. The case "collection level on the third pass" was added to the generator,
the golden regenerated, and all 19 mutants rerun on the final pin set: 19 killed, 0 compile errors.

| Mutant | Change | Killed by |
|---|---|---|
| m5a | stall threshold 1 | 5 `_converge` cases (stall, both resets, write not applied, third-pass collection level) |
| m5b | stall threshold 3 | the stall case, both resets |
| m5c | `is_new` ignores the generation | `the generation moved with the same mode …` |
| m5d | a write error ends the loop | the 2 write-failure cases, bump, row delete |
| m5e | collection-level check after the stall rule | `collection level on the third pass …` |
| m5f | "Save again" on collection level | `_converge_failure_text` ×3 collection level, 2 response cases |
| m5g | the failure join without the space | 7 "over a failure" response cases |
| m5h | no handle yields a text | `no handle` ×2 |
| m5i | a row-read failure drops the seen mode and read | `the row read fails on a later pass …` |
| m5j | the text ignores the outcome's mode | `UNCONVERGED on a mode the saved config does not hold` ×2 |
| m5k | `enable_vision_rag == true` | `vision on: 1`, `vision on: the string false` |
| m5l | a success with a text stays a success | 7 "over a success" response cases |
| m5n | row gone keeps the seen mode | `a row delete before the write …` |
| m5o | absent keeps the earlier read | `a bump before the write …` |
| m5p | no `recover` | the panic pin |
| m5q | the PageRank text without "Retry." | PageRank ×4 |
| m5r | CONVERGED yields a text | `CONVERGED` ×2 |
| m5s | the mode read raw (no `VisionQuantization`) | empty config, null, absent, unknown mode |
| m5t | the name error without "unexpected error: " | b15 ×2 |

### Commands

| Command | Result |
|---|---|
| `git archive HEAD vision_sidecar` (HEAD `b0d15bb44`) → `ctl/`; `gen.sh ctl/vision_sidecar ctl.json` | rc 0; sha256 `e5c12dd0…`, `cmp` equal to the committed golden (control) |
| `patch -p2 < u8g/step1_generator.patch` on a copy, `gen.sh` | rc 0; sha256 `0844a07f…`, equal to `u8g/step1.sha256` |
| the full case lists, `gen.sh` (first try) | rc 1: the harness's "writes script ran out" (a case scripted the wrong final read); case fixed |
| `gen.sh` with the final lists | rc 0, stderr empty, sha256 `6264639e…70ff` |
| `python3 -B` diff of the golden against the control | 4 new helpers, 15 new pieces, 1 new source, 2 new cuts; nothing else changed |
| `git apply` of the scratch diff to the worktree generator, then `cmp` with the scratch generator | equal |
| `go-lab-test.sh -v -run TestGolden ./internal/forksettings/` | rc 0; new cases PASS: 9 + 18 + 33 + 4 |
| `go-lab-test.sh -v -run TestConvergeVisionQuantizationUnexpectedErrors ./internal/forksettings/` | rc 0, 3 PASS |
| `mut/run.sh` (19 overlays) | first battery 18 killed, m5e survived; final battery 19 × rc 1 |
| lab image, scratch copy of the worktree `vision_sidecar`, `-m unittest test_fork_settings_golden` / `test_canonical_validate` | `Ran 32` OK / `Ran 31` OK |
| `python3 -B vendor_tool.py verify` (scratch copy) | `"verified": true`, 1452 files |
| `go-lab-test.sh ./internal/forksettings/... ./internal/engine/qdrant/ ./internal/service/dataset/` | rc 0, all `ok` (`TestForkGuardSettingsGolden` included) |
| `gofmt -l internal/forksettings` | nothing |

Post-commit check (step 5's commit `de696b2eb`): `git archive de696b2eb vision_sidecar`, `gen.sh` on it: rc 0, stderr
empty, `cmp` equal to the committed golden.

## Step 6: U8-b, the worker and the row read

### Impact

- New symbols only: `ForkProfileDAO.VisionConvergeRow` (and its unexported `visionConvergeRow`, which takes the
  `*gorm.DB` so the test can log the statement; the exported method has no `*gorm.DB` parameter and passes `dao.DB`,
  §6 "R4 wording"), `forkVisionConvergeStore`, `submitForkVisionConverge`, `forkVisionConvergeHandle.wait`,
  `runForkVisionConverge`, `forkVisionConvergeSlots`, `forkVisionConvergeCallTimeout`, `forkVisionConverges`. No
  production caller yet: the route submits in step 7. Run after the commit (`codegraph sync`, then `callers`):
  `ConvergeVisionQuantization` ← `runForkVisionConverge`, `runConverge` (golden runner),
  `TestConvergeVisionQuantizationUnexpectedErrors`; `VisionConvergeRow` ← `runForkVisionConverge`,
  `checkVisionConvergeRow`; `submitForkVisionConverge` ← `TestForkVisionConvergeWorker` only.
- `forkVisionStore` is **not** widened in this step. The worker takes its own two-method interface
  (`forkVisionConvergeStore`, `*qdrant.Client` asserted), so `visionFakes`, `rendezvousStore` and `blockingStore` do not
  change until step 7, which embeds it in `forkVisionStore`.
- Writers: the worker writes only the Qdrant collection's quantization (§0 writer list); it writes no database row and
  adds no guard that can fail a write.

### What changed

- `internal/dao/fork_profile.go`: `VisionConvergeRow(ctx, kbID) (tenantID, generation int32, config, found, err)`: one
  SELECT of `knowledgebase.tenant_id`, `knowledgebase.vision_generation`, `fork_dataset_profile.parser_config` over
  the `GetWithVisionGeneration` join, decoded with `forksettings.DecodeConfig`; a NULL config is `{}`; an undecodable
  config is `errStoredForkConfig`; no row is not found.
- `internal/service/dataset/fork_vision_converge.go` (new): the submit (detached `context.WithoutCancel`, the wait
  group, a slot of 4 taken without a bound), the per-call timeout (10 s, a package variable) on the row read, the
  state read and the write, a WARN log per failed write, one ERROR log (`common.Error`, fields dataset, state, mode,
  read, reason) per end state other than CONVERGED, the collection named only by `qdrant.VisionName(row tenant, kbID,
  row generation)`. The handle's `wait(deadline)` counts from the submit and reads "finished" once (c15's mechanism;
  the route cell is step 7's).
- The panic recovery is the rule's (step 5); the goroutine adds none.

### Shape table (step 6 cells)

| Cell | Input shape | Path | Pin |
|---|---|---|---|
| b16 | a row; a missing dataset; a profile without a knowledgebase row; NULL config; undecodable config; the statement (run and DryRun) | `visionConvergeRow` | `TestForkProfileVisionConvergeRow` (SQLite) |
| b17 (**DAO half only**) | a save commits on another connection between two row reads | the read on `DB`, no transaction | the same check, last block; `TestForkProfileVisionConvergeRowOnMySQL` (lab MySQL). **Open:** the design's b17 is a commit between two *passes* of the converge; no worker cell changes the row between passes and no mutant caches the row in the `readRow` closure. Bound as step 7's first item (below) |
| b18 | CONVERGED; UNCONVERGED | the ERROR log; the row's generation names the collection | `TestForkVisionConvergeWorker/b18 …` ×2 |
| b19 | the reader panics | UNKNOWN on the handle, one ERROR log | `…/b19 …` |
| b20 | five submits, four blocked in the reader | the slot | `…/b20 …` |
| b21 | the reader, then the writer, past a 50 ms call timeout | UNKNOWN; WARN and a further read | `…/b21 …` ×2 |
| b22 | the request context cancelled after the submit | the detached context | `…/b22 …` (every store call sees a live context) |
| R10 | a converge still running | the wait group | `…/R10 the drain waits for a running converge` |
| wait | finished; submitted a minute ago and running; finishing inside the deadline | `wait` | `TestForkVisionConvergeHandleWait` |

### Mutants (15; read-only overlays; all killed, 0 build errors)

| Mutant | Change | Killed by |
|---|---|---|
| m6a | no slot | b20 |
| m6q | a full slot channel ends the converge at once | b20 |
| m6b | the converge on the request context | b22 |
| m6c | no call timeout on the read | b21 read |
| m6c2 | no call timeout on the write | b21 write |
| m6d | no ERROR log | b18 UNCONVERGED, b19 |
| m6e | an ERROR log on CONVERGED too | b18 CONVERGED |
| m6f | generation 0 always | b18 CONVERGED (`_g3_` name) |
| m6g | no WARN on a failed write | b21 write |
| m6h | the deadline counts from the wait, not the submit | `TestForkVisionConvergeHandleWait` |
| m6i | a running converge reads as finished | `TestForkVisionConvergeHandleWait` |
| m6p | no wait group | R10 |
| m6j | no join (tenant and generation not read) | `TestForkProfileVisionConvergeRow` |
| m6k | a missing row is found | `TestForkProfileVisionConvergeRow` |
| m6l | an undecodable config reads empty | `TestForkProfileVisionConvergeRow` |

### Commands

| Command | Result |
|---|---|
| `go-lab-test.sh -v -run 'TestForkProfileVisionConvergeRow\|TestForkProfileGetWithVisionGeneration\|TestForkProfileGenerations' ./internal/dao/` | rc 0, PASS |
| `go-lab-test.sh -v -run TestForkVisionConverge ./internal/service/dataset/` (first try) | rc 1: `common.Error` dereferences the unset `atomicLevel` when a test swaps `common.Logger` without `InitLogger`. The test helper now calls `common.InitLogger("info", …)` once; production always initialises it |
| the same, final | rc 0, 8 + 1 PASS |
| `mut6/run.sh` (15 overlays) | 15 × rc 1, 0 build errors |
| `GO_LAB_BUILD=… go-lab-mysql-it.sh -v -run 'TestForkProfileVisionConvergeRowOnMySQL\|TestForkProfileGetWithVisionGenerationOnMySQL' ./internal/dao/` | `ok ragflow/internal/dao`, both PASS; the script's rc 1 is `deepdoc/native`'s missing gitignored testdata (known) |
| the offline builder (`docker/README.go-lab-build.md` mounts, `bin` → `build-u2adm/bin-prc267u8`, this worktree read-only), `bash build.sh --go` | rc 0; `ragflow_server` sha256 `8a4585d7…c8d4`, `ragflow-cli` built |
| `readelf -p .comment ragflow_server` | `Ubuntu LLD 20.1.8` |
| `ragflow_server --api/--admin/--ingestor/--syncer --help` (app image, `--entrypoint`, read-only bind of the new binary) | each prints its usage (`Usage: /b/ragflow_server --<mode> [OPTIONS]`) |
| `go-lab-test.sh ./internal/dao/ ./internal/service/dataset/ ./internal/forksettings/... ./internal/engine/qdrant/` | rc 0, all `ok` |
| `gofmt -l internal/dao internal/service/dataset` | nothing |

### Disclosures (steps 5-6)

- Shell edits to source: the `visionQuantization` → `VisionQuantization` rename (`sed -i` over `dataset.go`,
  `vision.go` and one `golden_test.go` comment string); two `python3 -B` text replacements (the count fields of
  `converge_test.go`, the `errors` import of `fork_profile_vision_generation_test.go` and the appended MySQL test);
  the generator change applied with `git apply` of the scratch diff (then `cmp` equal to the scratch generator); the
  regenerated golden copied with `cp` from the generator's output. Every other change used Edit/Write.
- Outside the worktree: `build-u2adm/bin-prc267u8/` (the step 6 binaries, about 470 MB) was created by the build.
- The step 6 binary predates the route wiring: steps 7 and 8 change `--api` behaviour, and the brief schedules the
  build, the help and the `ld.lld` check for step 6 only. A rebuild after step 8 is needed before any deploy.
- Serena not run (no tool callable).

### Pre-existing defect found (reported, not fixed)

| UNIT | VERDICT | REASON | EVIDENCE | SCOPE |
|---|---|---|---|---|
| `common.Error` with a substituted `common.Logger` | FAIL, pre-existing | `Error` calls `IsDebugEnabled`, which dereferences the package's `atomicLevel`; it is set only by `InitLogger`, so a test that sets `common.Logger` without `InitLogger` panics on the first `common.Error` (production always calls `InitLogger`) | `internal/common/logger.go:300`, `:426`; step 6's first worker run: `nil pointer dereference` in `zap.AtomicLevel.Level` from `common.Error` | `internal/common`; outside U8. U8's tests call `InitLogger` once (`observeLogs`) |

## Resume point and open risks (after step 6)

Next: step 7, U8-c (the route). Then step 8.

Step 7's first item (binding; the b17 gap above): a worker cell where the scripted store's write commits a new mode
and `vision_generation` through `dao.DB`, so the next pass must read the new row and name the new generation's
collection; mutant: the `readRow` closure caches the first row. The MySQL half of that cell runs through
`go-lab-mysql-it.sh` if the `service/dataset` MySQL harness (`fork_rename_folder_mysql_integration_test.go`) can host
it; otherwise the DAO half above stands and the gap is recorded.

Open risk for the lead (R1 deviation): R1 says the goroutine recovers a panic. Here only the rule recovers (a panic
in a store call or the row read ends UNKNOWN, pinned by b19). A panic in the worker's own code after the rule (the
`common.Error` call, as seen above under a test logger) is not recovered, and an unrecovered panic in a detached
goroutine ends the API process. Fix shape if ruled: a deferred `recover` in the goroutine that sets UNKNOWN and closes
`done`, with a pin.

Bindings for step 7 and later:
- The route calls `forksettings.ConvergeResponseText` and `PostCommitMessage`, nothing else, for the text and the
  result; it keeps only the code of a failure that already has one.
- `forkVisionStore` embeds `forkVisionConvergeStore`; the submit is `submitForkVisionConverge(ctx,
  forkVisionStoreOf(d.docEngine), kbID)` only when that store is non-nil; the join is `handle.wait(forkVisionConvergeDeadline)`.
- `drainForkVisionConverges(t)` (in `fork_vision_converge_test.go`) is the drain the fakes and fixtures register; a
  test that swaps `common.Logger` uses `observeLogs`.
- Step 8 reruns m2a-m2c after the A3 split.

Open risks:
- The step 1 generator registers `sys.modules[NS.__name__]` for `dataclasses`. This is plumbing, but a reviewer should see it.
- The reader reads a named vector that is not a JSON object as `mismatch`. Prod's client would fail to parse it,
  which ends in UNKNOWN. This is not pinned and not reachable from a Qdrant answer.
- Pre-existing, unrelated: `internal/ingestion/task/pipeline_e2e_test.go:75,99` does not compile under the `e2e`
  tag (`NewEngine` now takes a context).
- e1's converge half is open until step 7.

## Prepared for step 7 (U8-c): the drain-reach list (design §6 "Drain reach", §7 F3), written before any drain code

Method: `codegraph callers UpdateForkDataset --file internal/service/dataset/fork_routes.go --limit 100` (42 test
callers), crossed with `git grep -n 'forkVisionStoreOf = \|VisionStore() \*qdrant.Client' -- 'internal/service/dataset/*_test.go'`
and `codegraph callers visionFixture` / `installVisionFakes`. A test reaches a converge only when its service exposes a
vision store and a save commits.

| Store source | Tests (all reach a committed `UpdateForkDataset` unless noted) | Drain registered by |
|---|---|---|
| `visionFakes` through `visionFixture` (`fork_vision_settings_test.go:158`) | `TestForkDatasetUpdateMarksTheVisualGraphAfterTheConfigRows`, `TestForkGuardOnTheVisionPath`, `TestUpdateForkDatasetFolderRefusalAnswersBeforeTheVisionPlan`, `TestUpdateForkDatasetMarkerPassClearsTheUnreachedDocuments`, `TestUpdateForkDatasetMarksEveryDocumentsEnrichmentDue`, `TestUpdateForkDatasetMarksTheEnrichmentDueOnEveryDatasetShape`, `TestUpdateForkDatasetRenamesTheFolderOnTheRerunPasses`, `TestUpdateForkDatasetSixKeysTakeTheVisionPath`, `TestUpdateForkDatasetTwiceBeforeThePassPlansOnce`, `TestUpdateForkDatasetVisionBumpRollsBackWithTheSave`, `TestUpdateForkDatasetVisionCountsTheRowsGeneration`, `TestUpdateForkDatasetVisionDecision`, `TestUpdateForkDatasetVisionPropagatesToUnparsedDocuments`, `TestUpdateForkDatasetVisionPropagationFailureRefuses`, `TestUpdateForkDatasetVisionRefusesBeforeAnySideEffect` (refusals: no submit), `TestUpdateForkDatasetVisionReplansUnderTheLock`, `TestUpdateForkDatasetVisionStageRule`, `TestUpdateForkDatasetVisionStageRuleCountsTheOwnersCollection`, `TestUpdateForkDatasetVisionStagesLoweringIsReplanned`, `TestUpdateForkDatasetVisionStagesOverflowRefuses`, `TestUpdateForkDatasetVisionStagesRaiseIsReplanned`, `TestUpdateForkDatasetVisionStagesReplanUnderTheLock`, `TestUpdateForkDatasetWithoutAnEnrichmentChangeMarksNothing`, `TestUpdateForkDatasetWithoutVisionChangeTakesNoLock` (files: `fork_embedding_guard_test.go`, `fork_enrichment_marker_test.go`, `fork_rename_folder_test.go`, `fork_routes_lockorder_test.go`, `fork_vision_settings_generation_test.go`, `fork_vision_settings_test.go`, `fork_vision_stage_test.go`) | `installVisionFakes` |
| `visionFakes` through `installVisionFakes` directly | `TestUpdateForkDatasetReverifiesTheVisionReference` (`fork_routes_test.go:652`), `TestIntegrationForkSettingsGoldensWithTheRealValidator` (`fork_routes_integration_test.go:184`, integration tag) | `installVisionFakes` |
| nil store (`fork_vision_settings_test.go:598`) | `TestUpdateForkDatasetVisionRefusesWithoutAVisionStore` | none needed (no submit), `visionFixture`'s drain still runs |
| `rendezvousStore` / `blockingStore` (`:748`) | `TestUpdateForkDatasetVisionCountsUnderOneDeadline` | the test's own cleanup, registered before the fake's release cleanup (F3, LIFO) |
| real `*qdrant.Client` on `httptest` (`:832`) | B13 `TestUpdateForkDatasetVisionSendsOnlyCounts` | its fixture |
| real `*qdrant.Client` on the lab Qdrant (`fork_vision_settings_integration_test.go:112`) | `TestIntegrationForkVisionBumpOnQdrant`, `TestIntegrationForkVisionInPlaceOnQdrant` (integration tag) | their fixture |
| an engine with `VisionStore()` (`crud_vision_delete_test.go:30`, `visionDatasetEngine`) | none: no file using it calls `UpdateForkDataset` (as §0) | – |
| every other `UpdateForkDataset` test | default probe, no engine with `VisionStore()`: no converge | `TestMain` backstop only |
