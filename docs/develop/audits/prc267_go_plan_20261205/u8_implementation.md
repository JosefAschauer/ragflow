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

## Step 7: U8-c, the route (implementer session 3)

### Impact (before any edit, at `e8f31b95b`)

`codegraph sync`, then `codegraph callers` for every symbol touched:

| Symbol | Callers | Delta |
|---|---|---|
| `UpdateForkDataset` | handler `dataset.go:595` (interface `:59`, fake `fork_settings_test.go:76`); 43 callers in `internal/service/dataset`: 39 tests and the helpers `forkRename`, `putEmbedding`, `updateDataset`, `qdrantVisionRoute.updateErr` | none against the list above |
| `updateForkDatasetPass` | `UpdateForkDataset` `:480`; `updateForkDatasetVision` `:281, :291` | none; both take the new `*forkSave` |
| `updateForkDatasetVision` | `UpdateForkDataset` `:483` | none |
| `submitForkVisionConverge` | `TestForkVisionConvergeWorker` only | the route becomes its first production caller |
| `forkVisionStoreOf` (a function variable) | `planForkVision` (reference); `TestForkVisionStoreProbeFollowsForkMode`; the assignments at `fork_vision_settings_test.go:158, 598, 748, 832` and `fork_vision_settings_integration_test.go:112` (literal grep; CodeGraph lists only the reference) | none |
| `installVisionFakes` | `visionFixture`, `TestUpdateForkDatasetReverifiesTheVisionReference`, `TestIntegrationForkSettingsGoldensWithTheRealValidator` | none |
| `forkDatasetResponse`, `updateDatasetPagerankChunks` | as §0 | not touched in step 7 |

The drain-reach list was checked against `codegraph callers UpdateForkDataset --limit 100` and the four helpers'
callers (`forkRename`: three rename tests on `forkUpdateFixture`, no store; `putEmbedding`: the guard tests, only
`TestForkGuardOnTheVisionPath` and the two rename tests on `visionFixture`; `updateDataset`: the marker tests, all on
`visionFixture`; `updateErr`: the two qdrant integration tests). It holds as written. Serena: not callable in this
session either (no tool in the list); the function-variable references were closed by the literal grep above.

Writers: step 7 adds no guard that can fail a write. The only new write is the converge's PATCH of the committed
generation's vision collection (§0); the route's answer changes after the commit only.

### Lead rulings recorded here

- **L1 (R7 signature deviation accepted).** The route calls exactly `forksettings.ConvergeResponseText(submitted,
  outcome, savedConfig, deadline)` and `forksettings.PostCommitMessage(ok, message, text)`, the functions the golden
  runner calls, in `forkSave.answer` (`fork_routes.go`), with no rule of its own. Pinned: the route cells compare the
  whole text, over a success and over a failure; each step 5 function mutant below fails a route cell as well as the
  golden (m5f, m5g, m5h, m5j, m5l, m5r, m5s).
- **L2 (R1 recover).** `submitForkVisionConverge`'s goroutine: `Done()`, then after the slot is taken the slot
  release, then `close(handle.done)`, then the recover, all deferred, so the recover runs first, sets the outcome and
  `done` closes on every path. The end-state ERROR log moved out of `runForkVisionConverge` into the goroutine
  (`logForkVisionConvergeEnd`), so a panic there is "after the rule". The recovered outcome is UNKNOWN, `unexpected
  error: <value>`, with the rule's mode and read (the rule's own recover keeps them the same way). The recovered end is
  logged through `logForkVisionConvergeRecovered`, which drops a second panic: the motivating panic is the logger's
  own (RC-548), so logging it again unguarded would end the process. Seam: none added; the pin swaps `common.Logger`
  for a zap core that panics on ERROR entries.
- **b17 worker half (first test cell).** Met with the step 6 resume note's shape, not a per-call scripted row read:
  `runForkVisionConverge` has no row-read seam and none was added. The scripted store's write commits a new mode and
  `vision_generation` in its own transaction; pass 2 must read the new row. Unit (SQLite) and MySQL (lab harness,
  `mysqltest.Open`, commit on a separate `*sql.Conn`) cells.

### What changed

- `fork_vision_converge.go`: L2 (above); `forkVisionConvergeDeadline` (package variable, `forksettings.ConvergeDeadline`).
- `fork_vision_settings.go`: `forkVisionStore` embeds `forkVisionConvergeStore`; `updateForkDatasetVision` passes the
  save record to its two passes.
- `fork_routes.go`:
  - `UpdateForkDataset` creates a `forkSave`, runs the former body (now `updateForkDataset`) and returns
    `save.answer(data, err)`: one join site that every exit reaches, outside every lock (the vision path's `defer
    release()` has run).
  - `forkSave.answer`: `wait(forkVisionConvergeDeadline)` once, then the two `forksettings` functions. A success that
    gets a text becomes `forkRefusal(102, text)`; a failure keeps its code (a copy of its `RouteError`) with the joined
    message. A non-route error is returned as it is (no post-commit exit returns one).
  - `updateForkDatasetPass`: the `UpdateConfig` callback keeps the committed `next` (the locked row's config when the
    request has no `parser_config`); right after the transaction returned nil, before the syncer publish,
    `save.config = committed` and, when `forkVisionStoreOf(d.docEngine)` is non-nil, `save.converge =
    submitForkVisionConverge(ctx, store, updated.ID)`.
- Tests:
  - `fork_vision_settings_test.go`: `visionFakes` gains the converge side (R10, Q7): `collections` (state by name, a
    missing name is absent), `writes` (any other write is `t.Errorf` through the fixture's `t`), `stuck`, `readErr`,
    `beforeRead`, `onRelease`, and its own journal `converge` (each entry with the settings generation and kb-f's
    `vision_generation`). `installVisionFakes` registers the drain after the store restore (F3). `rendezvousStore` and
    `blockingStore` embed `countOnlyConverge` (absent; a write fails the test). e1's row asserts the converge journal.
    `TestUpdateForkDatasetWithoutVisionChangeTakesNoLock` asserts the converge's one read. B13 is renamed
    `TestUpdateForkDatasetVisionCountsThenConverges` (its old name claimed "only counts") and inverted (c13); its
    fixture drains.
  - `fork_vision_settings_integration_test.go`: the qdrant fixture drains; c14: in place reads int8 with the strict
    reader and `InspectVisionCollection`; the bump leaves g0 at `none`.
  - `fork_vision_converge_test.go`: b17 unit cell; the L2 pin (`panicOnErrorCore`).
  - `fork_vision_converge_route_test.go` (new): `TestMain` (bounded 30 s backstop drain), the default deadline, c1-c12,
    c15, the drain cell.
  - `fork_vision_converge_mysql_integration_test.go` (new, `integration`): b17 on MySQL.

### Shape table (step 7 cells)

| Cell | Input shape | Path | Pin |
|---|---|---|---|
| L2 | a panic after the rule: the ERROR log panics once; always | goroutine recover, deferred close/slot/Done | `TestForkVisionConvergeRecoversAPanicAfterTheRule` ×2 |
| b17 (worker) | a save commits mode binary and generation 1 between pass 1 and pass 2 | `readRow` on every pass | `TestForkVisionConvergeWorkerReadsTheRowOnEveryPass` (unit); `…OnMySQL` (integration, lab MySQL) |
| default | the route's wait | `forkVisionConvergeDeadline` | `TestForkVisionConvergeDeadlineIsProds` |
| c1, R10 (F2) | in place, int8 over none with points, vision path | (a) every converge entry at settings gen 1; (b) the first converge read waits for `unlock` and the route still answers success within a 2 s wait | `TestForkVisionConvergeC1AfterTheCommitAndTheUnlock` |
| c2 | first-pass refusal; plan refusal under the lock; lost compare-and-set | no submit | `…C2RefusalsSubmitNothing` ×3 |
| c3 | unchanged resend over a `none` collection, direct path | submit on the direct path; write | `…C3C5DirectPath/c3` |
| c4 | no `parser_config`, converge past the wait | the saved (locked) config names the "continues" text | `…C4SaveWithoutParserConfig` |
| c5 | stored vision off; no vision store (fork mode off: `TestForkVisionStoreProbeFollowsForkMode`) | rule stops before the store; no submit | `…C3C5DirectPath/c5` ×2 |
| c6 | reader fails; same request again | 102 "Save again"; row committed; then converges | `…C6C8EndStates/c6` |
| c7 | collection-level | 102 without "Save again" | `…/c7` |
| c8 | write never takes | 102 UNCONVERGED; 2 writes, 3 reads | `…/c8` |
| c9 (Q1) | (a) wait 0.1 s < call timeout; (b) call timeout 50 ms < wait 3 s | (a) "continues … 0.1 s", lock free, converge still running, later UNKNOWN logged; (b) the UNKNOWN text | `…C9PastTheDeadline/a`, `/b` |
| c10 | enable over points, collection on another mode | write the row's mode | `…C10C11Generations/c10` |
| c11 | bump | reads g1 (absent); nothing names g0 | `…/c11` |
| c12 | response read fails; UNCONVERGED; CONVERGED | the failure's code (500 until step 8's A9) and message, one space, the text; the failure alone | `…C12ResponseReadFails` ×2 |
| c13 | B13 on a real client: bump; in place; refused model change | counts then GET g1 (404); counts, GET, PATCH, GET; counts only | `TestUpdateForkDatasetVisionCountsThenConverges` |
| c14 | lab Qdrant: in place with a point; the bump | g0 reads int8 (both readers); g0 stays none, no g1 | `TestIntegrationForkVisionInPlaceOnQdrant`, `…BumpOnQdrant` |
| c15 | a handle finished but submitted an hour ago (over a success, a failure, a saved config on another mode); a running handle; no handle | the route answers what `wait` read once, never the clock | `…C15TheRouteAnswersWhatItRead` |
| e1 (converge half) | ext null over an int8 collection with points | the converge writes `none` | `TestUpdateForkDatasetVisionDecision/e1` |
| F3 drain | a converge released by the test's own cleanup that then needs 300 ms | `installVisionFakes`' drain | `TestForkVisionConvergeFixturesDrain` |

c15's mechanism (one look) is step 6's `TestForkVisionConvergeHandleWait`; the route cell pins that the route answers
from that look and never from the clock. The design §3 c-table is implemented whole (c2-c8, c10, c11 as well as the
cells the brief named): c13 and c14 are forced (the B13 `httptest` server and the in-place integration test went red
once the submit was live), and the rest are cheap on the same fake. Stated assumption, for the lead.

### Mutants (read-only overlays; `-run 'TestForkVisionConverge|TestUpdateForkDatasetVision|TestUpdateForkDatasetWithoutVisionChangeTakesNoLock'`)

| Mutant | Change | Killed by |
|---|---|---|
| m7a | no goroutine recover | process panic (`the logger broke`); the L2 pin |
| m7b | `close(done)` not deferred (after the log) | L2 ×2 (the converge never ends) |
| m7c | slot release not deferred | L2 ×2 (slots held) |
| m7d | the recovered end's log unguarded | process panic (`recovered, repanicked`) on "always panics" |
| m7e | `Done()` not deferred | L2 (the drain does not return), then the package timeout |
| m7f | `readRow` caches the first row | b17 unit; b17 MySQL |
| m7g | submit before the commit check, refused passes too | c1, c2 ×3, c9a, c10/c11, … (12 failing tests or subtests) |
| m7h | submit only on the vision path | c3, c4, c6-c8, c12 |
| m7i | the join inside `updateForkDatasetVision` (under the lock) | c1 |
| m7j | the saved config is the request's `parser_config` | c4 |
| m7k | the join waits `forksettings.ConvergeDeadline`, not the variable | c4, c9a, the drain cell |
| m7l | the answer drops a finished outcome past the deadline (the clock) | c15 |
| m7m | a kept failure loses its code | c12 ×2, c15 |
| m7o | submit with a nil store | c5 no store |
| m7p | `installVisionFakes` without the drain | the drain cell |
| m7r | the converge names generation 0 (route-level m6f) | c11 (with Q7's `t.Errorf`: "a converge write that no row scripted"), b18, b17, c13 |
| m7t | submit before the transaction (`-count=5`) | c1, c2, c9, c10/c11, c13, e1: 5 of 5 runs |
| m5f, m5g, m5h, m5j, m5l, m5r, m5s (L1) | step 5's function mutants of `converge.go` | c7; c12, c15; c2, c5, c15; c15; c4, c6-c9; c1, c3, c5; e1 |

All 24 killed, 0 build errors on the final set (m7j's first copy left `committed` unused and was rebuilt). The L2 and
b17 mutants were rerun on the final pin set (`-timeout=150s` for m7e).

### Commands

| Command | Result |
|---|---|
| `go-lab-test.sh -v -run TestForkVisionConverge ./internal/service/dataset/` (L2, b17 unit) | rc 0 |
| the same with overlays m7a-m7f | 6 × rc 1 (as the table) |
| `go-lab-test.sh -v -run 'TestForkVisionConverge\|TestUpdateForkDatasetVision\|TestUpdateForkDatasetWithoutVisionChangeTakesNoLock' ./internal/service/dataset/` | first rc 1 (c10: the vision guard refuses an enable over chunks; the cell now has no chunks), then rc 0, 130 PASS lines |
| `go-lab-test.sh ./internal/service/dataset/ ./internal/handler/ ./internal/forksettings/...` | rc 0, all `ok` |
| `GO_LAB_TEST_NETWORK=ragflow-go-lab_qdrant-go-private BUILDER_EXTRA="-e QDRANT_CONFORMANCE_ENDPOINT=http://qdrant-go:6333 -e QDRANT_CONFORMANCE_PREFIX=ragflow_conformance_u8s7c1413c44585" go-lab-test.sh -tags integration -v -run TestIntegrationForkVision ./internal/service/dataset/` | rc 0, both PASS on Qdrant 1.19.0; host probe of `172.20.0.2:6333/collections`: no `conformance` collection left |
| `go-lab-mysql-it.sh -v -run TestForkVisionConvergeReadsTheRowOnEveryPassOnMySQL ./internal/service/dataset/` | `ok ragflow/internal/service/dataset`, PASS; the script's rc 1 is `deepdoc/native`'s missing testdata (known); database and user removed |
| the same with the m7f overlay | FAIL (UNCONVERGED on the cached row); database and user removed |
| mutant batches (`mut7/run.sh`) | as the table |
| `gofmt -l internal/service/dataset/` | nothing |

`TestIntegrationForkSettingsGoldensWithTheRealValidator` (installs `visionFakes`, so it drains and converges against
the default "absent") needs the sidecar worker and was not run in step 7; step 8's integration tier covers it.

### Disclosures (step 7)

- Shell text edits to test sources: two `python3 -B` replacements (`fork_vision_converge_test.go` imports;
  `rendezvousStore`/`blockingStore` and four small fixes in the new route test file). Every other change used
  Edit/Write.
- The first mutant runner wrote its six logs into the worktree root (a relative path); they were moved to the
  scratchpad before any commit and are not committed.

### Open risks (step 7)

- The vision path's join waits after the PageRank store call and the response read (R2); the "within 10 s" deadline
  counts from the submit, so it adds nothing once those took 10 s (§6 "Post-commit time").
- c1(a)'s mutant (submit before the transaction) is killed by timing in principle (the goroutine reads before the
  commit, or SQLite refuses the read while the write transaction is open); it died in 5 of 5 runs.
- `TestMain`'s backstop fails the package after 30 s; a converge blocked without a release would show there, not hang.

## Step 8: U8-d, the fork route's strict PageRank step (implementer session 3)

### Impact (from `885d11b75`; the `codegraph callers` run was made after the edits, on the index of `885d11b75`, which still shows the fork route calling `updateDatasetPagerankChunks`; Serena not run, no tool callable)

| Symbol | Callers (`codegraph callers`) | Effect of the change |
|---|---|---|
| `updateDatasetPagerankChunks` (`update.go`) | `UpdateDataset` (upstream route), `updateForkDatasetPass` (fork route) | A3 split: the store call moves to `writeDatasetPagerankChunks` (raw error); `updateDatasetPagerankChunks` keeps the upstream tolerance of `ErrIndexNotFound`. The fork route now calls the strict half; `UpdateDataset` is unchanged (d4, d5) |
| `datasetPagerankUpdate` | instantiated by `UpdateDataset`, `updateForkDatasetPass`; read by `updateDatasetPagerankChunks` | read by the new write-back too; shape unchanged |
| `forkDatasetResponse` | `CreateForkDataset`, `updateForkDatasetPass` | unchanged; A9 changes only the update call site's answer (102 "Database operation failed"); `CreateForkDataset`'s handling is untouched |
| `UpdateForkDataset` | `handler` (the fork PUT), `TestLinkRacingDatasetRenameHasOneVictimOnMySQL` (`service/document`, integration) | the PageRank failure and the response failure answer 102; the document cell rerun (below) |

Writers of `knowledgebase.pagerank` the write-back can meet: `UpdateDataset` (`update.go`), the fork route itself,
and the create and importer paths (a new row, never the locked one). The write-back is a compare-and-set
(`WHERE id = ? AND pagerank = <n>`), so it can only lose to a newer value, never overwrite one; it fails no write
of another writer.

### What changed

- `update.go`: A3 split, behaviour unchanged. `writeDatasetPagerankChunks(ctx, update) error` carries the 30 s bound
  and the two `UpdateChunks` calls; `updateDatasetPagerankChunks` calls it and swallows `types.ErrIndexNotFound`.
  m2a-m2c (step 2) rerun on the split: all killed.
- `fork_routes.go`:
  - the route keeps the locked row's PageRank (`pagerankOld`) where it builds the update; after the commit it calls
    `writeDatasetPagerankChunks` (strict: a missing text index fails too, d3).
  - a failure goes to `forkPagerankNotApplied`: on `context.WithTimeout(context.WithoutCancel(ctx), 5 s)` it runs
    `writeBackForkPagerank`, `UPDATE knowledgebase SET pagerank=<old> WHERE id=? AND pagerank=<n>`, every value
    bound. Error: one ERROR log (`dataset`, `pagerank`, `old`) and 102 "Database operation failed". 0 rows: a WARN,
    the newer value stays, and the PageRank text. Otherwise 102 with `forksettings.PageRankNotAppliedText(n, reason)`.
  - A9: a failed response read on the update route answers 102 `route.MessageDatabaseFailed` ("Database operation
    failed"), prod's handler answer; `CreateForkDataset` unchanged.
  - Both answers go through step 7's `forkSave.answer`, so the converge text follows after the one join (d7, d10).
- DryRun probe of the write-back (`TestForkPagerankWriteBackStatement`): ``UPDATE `knowledgebase` SET `pagerank`=?
  WHERE id = ? AND pagerank = ?`` with vars `[3 kb-f 5]` (old, id, saved). GORM adds no `updated_at`
  (`UpdateColumn`).

### Shape table (step 8 cells)

| Cell | Input shape | Path | Pin |
|---|---|---|---|
| d1 | store fails; value 5 over 3; value 0 over 3 | strict call, write-back lands, PageRank text | `TestForkPagerankFailureWritesBack/d1_*` ×2 |
| d2 | the same request again after d1 / d3 | store called again, success, row holds `n` | the second half of every `TestForkPagerankFailureWritesBack` subtest |
| d3 | `ErrIndexNotFound` (bare; wrapped, value 0) | strict: as d1 | `…/d3_*` ×2 |
| d4, d5 | upstream `UpdateDataset` | unchanged (step 2) | `TestUpdateDatasetPagerankStoreAnswers` |
| d6 | the request is cancelled inside `UpdateChunks` | the detached write-back still lands; d2 repairs | `TestForkPagerankWriteBackSurvivesACancelledRequest` |
| d7 | PageRank fails + converge UNCONVERGED; still running (wait 0.1 s); CONVERGED | PageRank text + " " + converge text; + "continues"; alone | `TestForkPagerankAnswerCarriesTheConvergeText/d7_*` ×3 |
| d8 | the write-back fails (armed GORM Update callback) | 102 "Database operation failed", one ERROR log with dataset, both values; row keeps `n`; the same request again builds no PageRank update and calls no store (the Q6 gap, pinned as it is) | `TestForkPagerankWriteBackFails` |
| bound | the write-back's bound spent before the statement (`forkPagerankWriteBackTimeout` = 1 ns) | the write-back fails: d8's answer, row keeps `n` | `TestForkPagerankWriteBackUsesItsBound` |
| d9 | a save commits 7 between the failed store call and the write-back | the compare-and-set affects 0 rows, WARN, row keeps 7, PageRank text | `TestForkPagerankWriteBackKeepsAConcurrentSave` (SQLite); `…OnMySQL` (lab MySQL, with a control that writes back) |
| d10 | the write-back fails + converge UNCONVERGED | "Database operation failed" + " " + converge text | `…AnswerCarriesTheConvergeText/d10_*` |
| A9 | the response read fails (c12) | 102 "Database operation failed"[ + converge text] | `TestForkVisionConvergeC12ResponseReadFails` ×2 (updated) |
| R9 statement | the write-back's SQL and bound | DryRun form; 5 s | `TestForkPagerankWriteBackStatement` |

d7/d10 gate the store call until the converge's journal reaches its expected length (or the converge read has
started, for "still running"), so the write-back never meets a converge read on the shared-cache SQLite ("table is
locked"); the gate is test-side only.

### Mutants (read-only overlays of `fork_routes.go`; `-run 'TestForkPagerank|TestForkVisionConverge|TestUpdateDatasetPagerank|TestUpdateForkDatasetVision'`)

| Mutant | Change | Killed by |
|---|---|---|
| m8a | the fork route calls the tolerant `updateDatasetPagerankChunks` | d3 ×2 |
| m8b | unconditional write-back (`WHERE id = ? AND ? = ?`) | d9 (SQLite), the statement pin; d9 on MySQL (separate run) |
| m8c | the write-back on the request ctx | d6 |
| m8d | no write-back (DryRun session) | d1 ×2, d3 ×2, d7 ×3 |
| m8e | the old value is the saved value | d1, d3, d7 (7 subtests) |
| m8f | a lost compare-and-set answers "Database operation failed" | d9 |
| m8g | a failed write-back answers the PageRank text | d10 |
| m8h | no ERROR log on a failed write-back | d8 |
| m8h2 | the ERROR log keeps only `dataset` | d8 |
| m8i | no WARN on a lost compare-and-set | d9 |
| m8i2 | the WARN keeps only `dataset` | d9 (fields asserted) |
| m8o | the write-back's bound a literal 5 s at the use site | the bound cell |
| m8j | A9 reverted (500 "database operation failed") | c12 ×2 |
| m8k | the PageRank answer code 500 | d1, d3, d7 (7 subtests) |
| m8l | the PageRank text drops the store's reason | d1, d3, d7 (7 subtests) |
| m8n | a PageRank failure drops the converge handle | d7 UNCONVERGED, d7 still running, d10 |
| m7m (rerun) | a kept failure loses its code | c15 |
| m5g (rerun, `converge.go`) | step 5's text mutant | d7 ×2, d10, c12 |

All 18 killed, 0 build errors, on the final pin set (the whole battery rerun after the lead-side review added m8h2,
m8i2, m8o, the bound cell, d9's WARN fields and d8's retry half). The wrong-timeout mutant of the brief is covered
twice: the statement pin checks the value (`forkPagerankWriteBackTimeout == 5 s`), the bound cell (m8o) that the
write-back uses it. A wrong literal value at the use site is m8o's shape.

### Commands

| Command | Result |
|---|---|
| `go-lab-test.sh -v -run 'TestUpdateDatasetPagerank' ./internal/service/dataset/` after the A3 split; m2a-m2c overlays | rc 0; 3 × killed |
| `go-lab-test.sh -v -run 'TestForkPagerank\|TestForkVisionConvergeC12\|TestUpdateDatasetPagerank' ./internal/service/dataset/` | rc 0, every cell PASS |
| `go-lab-mysql-it.sh -v -run 'TestForkPagerankWriteBackKeepsAConcurrentSaveOnMySQL\|TestForkVisionConvergeReadsTheRowOnEveryPassOnMySQL' ./internal/service/dataset/` | both PASS, `ok`; rc 1 is `deepdoc/native`'s missing testdata (known); database and user removed |
| the d9 MySQL cell with the m8b overlay | FAIL "row pagerank 0; want the concurrent save's 7"; database and user removed |
| mutant batch (`mut8/run.sh`) | as the table |
| `go-lab-test.sh ./internal/service/dataset/ ./internal/handler/ ./internal/forksettings/... ./internal/dao/ ./internal/engine/qdrant/` | rc 0, all `ok` |
| `GO_LAB_TEST_NETWORK=ragflow-go-lab_qdrant-go-private BUILDER_EXTRA="… QDRANT_CONFORMANCE_PREFIX=ragflow_conformance_u8s8it19723d48" go-lab-test.sh -tags integration -v ./internal/service/dataset/` | rc 0, 341 top-level PASS; skips: the MySQL cells (own runner), the two real-validator tests (own runner), three tests skipped by their own conditions; no `conformance` collection left on `172.20.0.2:6333` |
| `go-lab-mysql-it.sh -v ./internal/service/dataset/` | `ok ragflow/internal/service/dataset`; every `…OnMySQL` PASS; the rc 1 and FAIL lines are `deepdoc/native` testdata (known); database and user removed |
| `go-lab-mysql-it.sh -v -run TestLinkRacingDatasetRenameHasOneVictimOnMySQL ./internal/service/document/` (the other `UpdateForkDataset` caller) | PASS, `ok` |
| `go-lab-test.sh -tags cgo,static,integration -c -o /build/tmp/u8s8_dataset.test ./internal/service/dataset` | rc 0 |
| real-validator tests (below) | see "Real validator" |
| offline `bash build.sh --go` (README recipe, source = this worktree read-only, `bin` = `build-u2adm/bin-prc267u8`) | rc 0; `ragflow_server` sha256 `be5f39a0d979fc41…`, `ragflow-cli` built |
| `readelf -p .comment ragflow_server` | `Linker: Ubuntu LLD 20.1.8` |
| `--entrypoint /b/ragflow_server ragflow-go-lab-app:local --{api,admin,ingestor,syncer} --help` | each rc 1 (the intended help exit) with `Usage: /b/ragflow_server --<mode> [OPTIONS]` |
| `gofmt -l internal/` | nothing |
| after the review round: `go-lab-test.sh -v -run 'TestForkPagerank\|TestForkVisionConverge\|TestUpdateDatasetPagerank\|TestUpdateForkDatasetVision' ./internal/service/dataset/` | first rc 1 (d8's retry met the still-armed callback), then rc 0, 148 PASS lines |
| the 18-mutant battery rerun on those pins | 18 × rc 1, 0 build errors (table above) |
| `go-lab-test.sh ./internal/service/dataset/` | rc 0 |

### Real validator

The `-c` binary ran in `ragflow-go-lab-app:local` with `--volumes-from ragflow-go-app-ingestor-1 --user 0:1000
--network none --cap-drop ALL`, `FORK_VALIDATE_PYTHON=/lab-python/bin/python FORK_VALIDATE_SIDECAR=/sidecar`,
`PYTHONDONTWRITEBYTECODE=1`, the worker started with `-B`; SQLite in memory, no lab database.

| Sidecar at `/sidecar` | `…SettingsGoldensWithTheRealValidator` | `…DatasetRoutesWithTheRealValidator` |
|---|---|---|
| the main checkout's (live mount; older: `canonical_validate.py` at `19b9e93bc`) | PASS ×3 | FAIL at `fork_routes_integration_test.go:68`: `create = 'ext' may only set similarity_threshold, vector_similarity_weight; refused: description` |
| this worktree's (`-v <worktree>/vision_sidecar:/sidecar:ro`) | PASS ×3 | the same FAIL |

The goldens test installs `visionFakes`, so it drains and converges (step 7's F3) against the real validator: green.
The routes failure is pre-existing, not U8's. Baseline: a `git archive 5e32962f4` copy in the session scratchpad,
its own `-c` binary (`docker/go-lab-test.sh -tags cgo,static,integration -c`) and its own `vision_sidecar` at
`/sidecar`, same recipe: the same FAIL at `:68`, goldens PASS ×3. It is `CreateForkDataset` with
`"ext":{"description":…}`; the refusal is the sidecar's `ext` allowlist (in place since `5f9b2af99`, 2026-10-26).
Reported to the lead, not fixed. The scratch test binaries under `build-u2adm/tmp/` were removed after the runs.

Two earlier attempts did not reach a result and are disclosed: the lab interpreter without the ingestor's mounts and
the worktree sidecar at `/src/vision_sidecar` both ended in "no worker has started" after the 120 s startup budget
(cause not diagnosed; a direct `python -B canonical_validate.py` from `/src/vision_sidecar` reached its start frame,
so the import is not it; the documented `/sidecar` path works).

### Disclosures (step 8)

- One `python3 -B` text edit to the new test file (imports and two unused-variable fixes); every other change used
  Edit/Write.
- The brief's "wrong timeout" mutant is pinned by value and by use (above).
- A first fix round after the lead-side review: d8's retry half first failed because the armed callback also failed
  the retry's save; the helper now disarms after one failure. Then green.
- Outside the worktree: `build-u2adm/bin-prc267u8/` rebuilt (overwrites step 6's binaries); two scratch test
  binaries in `build-u2adm/tmp/` (about 244 MB each) were created and removed.

### Open risks (step 8)

- d8's state is unrepairable by the route itself (§6 Q6, accepted as a recorded gap, to U11): the row keeps `n` while
  the store did not take it; 102 "Database operation failed" and one ERROR log with both values. The same request
  again builds no PageRank update (the row already holds `n`) and never calls the store; pinned as it is. What repairs
  it: a save of another PageRank value, then `n` again (each calls the store), or an operator store-side fix from the
  ERROR log.
- The compare-and-set compares the value only (A8): a save that writes `n` again between the failed call and the
  write-back is undone to the old value (A-B-A, RC-545's residual).
- `RowsAffected == 0` reads as "lost the race". The update exists only when `n != old`, so a matched row always
  changes and reports 1 with or without `clientFoundRows`; the MySQL d9 cell (lab DSN) pins both outcomes.
- The step 6 binaries in `build-u2adm/bin-prc267u8` were overwritten by step 8's build (now the full U8 route);
  nothing was deployed.

## U8 complete: summary (after step 8)

Commits on `prc267/go` from `5e32962f4`: `cb900f9d0` (1), `8202c9939` (2), `160775091` (3), `b0d15bb44` (4),
`de696b2eb` (5), `1ade0eb07` (6), `e8f31b95b` (record 5-6), `885d11b75` (7), `85e6d1eba` (8), and this summary.

### Cell → pin → mutant map

| Step | Unit | Cells | Pins (file) | Mutants (all killed on the final pin set) |
|---|---|---|---|---|
| 1 | U8-G control | control equal; one case per helper family (4) | scratch generator, no commit of code | none (no source change) |
| 2 | U8-d upstream | d4, d5 | `TestUpdateDatasetPagerankStoreAnswers` (`update_pagerank_test.go`) | m2a-m2c (3); rerun after step 8's A3 split: 3 killed |
| 3 | U8-e Binding 5 | e1-e6 | `TestUpdateForkDatasetVisionDecision`, `…RefusesBeforeAnySideEffect`, the e5 rows, sidecar `test_canonical_plan` | m3a, m3b, m3c, m3e (4) |
| 4 | U8-a reader/writer | a1-a15, names, R6 inversion | `TestVisionQuantizationStateReadsProdsRule`, `…Errors`, `TestSetVisionQuantizationIsOnePatch`, `TestVisionStoreQdrant119`, `TestExistingVisionSchemaAndQuantization` | m4a-m4r (17) |
| 5 | U8-G rule and texts | b1-b15, carry, panic, D3 text, response, PageRank | `TestGoldenCases` (regenerated golden), `TestConvergeVisionQuantizationUnexpectedErrors` | m5a-m5t (19) |
| 6 | U8-b worker | b16, b17 (DAO), b18-b22, R10, wait | `TestForkProfileVisionConvergeRow`, `TestForkVisionConvergeWorker`, `…HandleWait` | m6a-m6q (15) |
| 7 | U8-c route | L2, b17 (worker, unit + MySQL), default, c1-c15, e1 converge half, F3 drain | `fork_vision_converge_route_test.go`, `fork_vision_converge_test.go`, `…_mysql_integration_test.go`, B13 test, c14 integration | m7a-m7t + 7 step 5 reruns (24) |
| 8 | U8-d fork route | d1-d3, d6-d10, A9 (c12), R9 statement | `fork_pagerank_route_test.go`, `fork_pagerank_mysql_integration_test.go`, c12 | m8a-m8o + m7m, m5g reruns (18); m8b also on MySQL |

Total: 100 mutants across steps 2-8, all killed; survivors of first batteries (step 4: 3, step 5: 1) were closed by a
new pin or a fixed mutant and the whole battery rerun.

### Lead rulings

- **L1:** the route calls exactly `forksettings.ConvergeResponseText` and `PostCommitMessage` (`forkSave.answer`),
  pinned by m5f-m5s reruns at route level (step 7) and m5g on the PageRank answers (step 8).
- **L2:** the goroutine's deferred recover with deferred `close(done)`, slot release and `Done()`, pinned by
  `TestForkVisionConvergeRecoversAPanicAfterTheRule` ×2 and m7a-m7e. Closes the R1 deviation of step 6.

### Deviations

- c15 is pinned on `forkSave.answer` with a constructed handle (no production hook).
- The c-table was implemented whole (c2-c8, c10, c11 beyond the named cells); c13, c14 were forced by the submit.
- The brief's "wrong timeout" mutant (step 8) is pinned by value (`forkPagerankWriteBackTimeout == 5 s`) and by use
  (m8o, the bound cell).
- Shell text edits to test sources (steps 5-8) and one `sed -i` rename in step 5, disclosed per step.

### Open risks

- A8's compare-and-set compares the value only: A-B-A (a save of `n` again between the failed store call and the
  write-back) is undone to the old value (RC-545's residual).
- d8 (§6 Q6, accepted gap): a failed write-back leaves `n` in the row with the store not updated; 102 and one ERROR
  log; the same request again does not repair (no store call, pinned); a save of another value and then `n` does.
- The vision path's join waits after the PageRank call and the response read; the 10 s deadline counts from the
  submit (§6 "Post-commit time").
- c1(a)'s mutant is killed by timing (5 of 5 runs).
- Pre-existing, reported, not fixed: `TestIntegrationForkDatasetRoutesWithTheRealValidator` fails at `:68` (create
  with `ext.description`, refused by the sidecar's `ext` allowlist) on the live and the branch sidecar and at the
  baseline `5e32962f4`; the
  `e2e`-tag compile of `pipeline_e2e_test.go`; RC-548 (`common.Error` without `InitLogger`).
- A deploy needs the step 8 binary (`be5f39a0d979fc41…`), the vendored digests are unchanged by U8 steps 7-8, and
  the converge runs only where `forkVisionStoreOf` finds a vision store.

## U8 diff review (2026-12-07, lead session after handover 07k)

Range `5e32962f4..098477b58`, code and tests (docs and the regenerated golden were context). Reviewers: agy Neon
(`gemini-4-neon-high`, default reviewer) on the whole diff, then ONE narrow `gpt-6-astra` pass on the converge
goroutine, the route join and the PageRank write-back. Records: `u8_diff_neon_r1.md`, `u8_diff_astra.md`,
`u8_diff_neon_r2.md` (this directory).

### Neon r1 (553 s, 62 tool calls, no denials, tree unchanged): SHIP WITH CHANGES

Each finding checked by the lead in code; the two mutant claims run by the lead (overlays in the session scratchpad).

| # | Finding | Lead verdict | Action |
|---|---|---|---|
| 1 | e4 pins 4 shapes, §6 requires prod pin 17's six | Valid (count); its example mutant ("binary" dataset value) is not one of prod's shapes. Prod's six: 3 dataset shapes + absent/None/`{}`; for `effective_vision_config` absent and None are one argument, so one shape was missing | P4: `kb=None` added |
| 2 | Row-read call timeout and its 10 s default unpinned | Valid: lead mutant n3 (row read with `WithCancel`) survived at `098477b58` | P2a/P2b |
| 3 | `forkDatasetResponse` failure not logged | True, but pre-existing: before U8 the same error already answered a fixed text with no log; A9 does not ask for one | None (note) |
| 4 | e6 cannot tell an absent key from explicit null | Valid (`storedKey` returns nil for both) | P3 |
| 5 | Stale comments | Half valid: the route-test header range `c1-c13` was wrong; `fork_vision_settings.go:40` ("No vision store request writes") describes the plan and transaction, where it holds | P5 (test comment only) |
| 11(b) | `&forkSave{}` on the lock pass (`fork_vision_settings.go:283`) survives every pin | Valid: lead mutant n1 survived; the same at `:293` (n2) was killed by 10 tests | P1 (cell c16) |

The other 16 mutant notes of its item 7 were not run by the lead; none is a production defect claim.

### astra (146 s): SHIP WITH FIXES, one Medium

Questions 1-4 and 6 passed (goroutine publication and cleanup order, the single post-wait read, no self-deadlock:
the submit is after the transaction returns and the converge takes no tenant lock, one converge per request,
timeout orders within §7). The unbounded converge lifetime is R1's accepted design.

Finding 5 (valid, checked by the lead in code; read from code, not run): two overlapping saves A (0 → 5) and B
(pre-reads 5, commits 7) whose store calls both fail. If A's write-back runs first it matches nothing; B's then
writes 5. The row holds 5, which no store call applied, and a resend of 5 skips the store call
(`fork_routes.go:749`). In the other order both end at 0. Prod's unconditional write-back ends the same way in the
same order, so this is not a regression and not specific to A8. The premise of A8 ("a lost compare-and-set means
another save made its own store call") is corrected: that call may have failed too. The baseline answered every
failed store call with no write-back at all, so U8 narrows the class. Also the WARN text "the newer value stays" is
not literal when the row was deleted.

**Ruling (lead, with the advisor):** recorded, not fixed in U8. A commit token does not exclude it (B's old value
is itself unapplied); excluding it needs the store call serialised per dataset or an applied-value record, which is
a design unit (U9 carries the lock survey). Register: RC-545 amended (main checkout `2ac772a9f`). The relay of the
amendment to prod waits for the operator's OK.

### Pin round (implementer, `f5fcabe39`, tests and one test comment only)

| Cell | Pin | Mutant | Result |
|---|---|---|---|
| P1 / c16 (id assigned in this round; the design numbers to c15) | `TestForkVisionConvergeC16TheLockPassCommits` | n1 | killed (lead rerun); n2 still killed |
| P2a | `TestForkVisionConvergeWorker/b21 a row read past the call timeout ends UNKNOWN` | n3; n3b (drop `.WithContext` in `visionConvergeRow`) | n3 killed (lead rerun); n3b killed (implementer) |
| P2b | `TestForkVisionConvergeCallTimeoutIsProds` | n4 (5 s) | killed (implementer) |
| P3 | e6 `after` = `absentKey`; the `after` check tells absent from null | p3 (null into absent), p3b (null deleted) | killed; both passed the old pins (implementer) |
| P4 | sidecar e4 `kb=None` | p4 | killed in the lab runtime (implementer; the test is skipped on the host) |

Lead rerun at `f5fcabe39`: `-run 'TestForkVisionConverge|TestUpdateForkDataset|TestForkPagerank|TestForkSettings'
./internal/service/dataset/` rc 0, 216 PASS lines; n1 rc 1 (1 fail); n3 rc 1 (2 fails). Implementer regression:
`service/dataset`, `forksettings/...`, `dao` all `ok`; `gofmt -l` empty; `vendor_tool.py verify` true. Production
code is unchanged since `098477b58`, so the step 8 binary still matches the production source.

### Neon r2 on the pin diff `098477b58..f5fcabe39` (415 s, 56 tool calls, no denials, tree unchanged): SHIP

All five r1 items resolved. Two Low hygiene notes, not acted on (round cap reached; recorded as gaps binding on the
next change to these tests):
- `hangConvergeRowRead` removes its GORM callback before the converge drain (cleanup is LIFO) and reads `dao.DB`
  again in cleanup; harmless while `finished` blocks on done, a race only if a run aborts early (INFERRED).
- The `after` check compares through `fmt.Sprint`, so a stored string `"<nil>"` equals JSON null.
Its per-pin survivor list (e.g. a literal 2 s row-read timeout; C16 not gating the converge read on the unlock)
was not run; none is a production defect claim. Review closed at two rounds.

### Open risks (replaces the "U8 complete" list where they differ)

- RC-545 amendment: two overlapping failed PageRank store calls can leave an unapplied value (above).
- A8 A-B-A residual (three saves), Q6/d8, the join after the PageRank call, c1(a)'s timing kill: unchanged.
- The handover 07k item "a panic inside `logForkVisionConvergeRecovered` would escape" is wrong: the function has
  its own deferred recover (`fork_vision_converge.go:102-105`), pinned by m7d.
- The WARN text on 0 rows says "the newer value stays", also logged when the row was deleted (wording; no pin).
- A vector config that is not a JSON object reads `mismatch` where prod ends UNKNOWN: unpinned, unchanged.
- Serena was not run by any implementer.

### Deploy: deferred to U12 (2026-12-07, lead)

Handover 07l asked for a U8 merge, deploy and smoke now. That contradicts PLAN D4 (`PLAN.md:239`, no mixed window)
and the U12 row (`PLAN.md:437`, U12 needs U0-U10). U7 deploys with U8 (`u7_design.md:593`), and both go live only
in U12. Facts at `d1416abd8`: `u0/revendor` is an ancestor of `prc267/go`; neither branch is in
`spike/go-qdrant-rc1`. A merge now would change 220 `vision_sidecar/` files, which are bind-mounted live, under the
old binary. So: not merged, not deployed. U8's live path is UNVERIFIED until U12.

Added to the U12 smoke (after U11b), so these items stay on the list:
- a dataset settings save with a vision-quantization change, on a dataset where `forkVisionStoreOf` finds a vision
  store, with the converge outcome in the API log;
- one retrieval per test dataset (as in U12's row already);
- a scan of the API and ingestor logs for `byte drift|traceback|panic` and `RC-357`;
- the binary used is a fresh build of the U12 head, not `bin-prc267u8` (built from `098477b58` for U8 alone).
