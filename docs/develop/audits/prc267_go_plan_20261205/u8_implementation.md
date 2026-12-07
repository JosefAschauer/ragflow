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
