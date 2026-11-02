# P1 mutation log (2026-11-02)

Implementation `d55391760` (branch `lab/p1-failure-message`), design `p1_range_failure_design.md` "Mutation
checks". Each mutation was applied to the committed file, the pins were run, the failing tests were read from the
runner's output, and the file was restored with `git checkout` (asserted byte-equal to the original).

- Python: host `python -B -m pytest -q` over `test_canonical.py`, `test_canonical_index_vision.py`,
  `test_canonical_index_toc.py` (driver: a scratch script that applies one textual replacement).
- Go: `build.sh --test ./internal/visioncanonical/... ./internal/ingestion/forkrun/... -run
  'FailureDocument|ProcessFailure|RangeFailure|ClassifyEnrichment|MessageBearing|TestCall' -v` in the offline lab
  builder (`ragflow-go-lab-builder:local`, network none), the worktree mounted read-only.

Every mutation turned its design pin red. Test names are as the runners printed them (`SUBFAILED(...)` cells are
pytest subtests of `test_the_golden_documents`).

## Design mutations

| Mutation | Pin | Observed red |
|---|---|---|
| skip the record in `progress` (`canonical.py`) | P1/P2 | `FailureDocumentTests::test_a_raised_ocr_refusal_reaches_the_document`, `::test_a_negative_callback_reaches_the_document`, `::test_a_code_like_message_line_never_reaches_stderr`, golden subtests (all 8 cases, path `canonical`); 11 failed |
| record the first message instead of the last (`record_failure_message` keeps a set holder) | P8 | `FailureMessageTests::test_the_last_negative_message_wins`; 1 failed |
| drop the cut | P9 | golden subtests `one_over_the_bound` and `astral_at_the_cut`, paths `canonical` and `index`; 4 failed |
| `ensure_ascii=False` (UTF-8 with `surrogatepass`) | P10 | golden subtests `one_over_the_bound`, `astral_at_the_cut`, `astral_at_the_bound`, `non_ascii`, `lone_surrogate`, both paths; 10 failed |
| write the document before the code line, without its own `try` | P14 | `test_a_failing_document_write_keeps_the_code`, also `test_a_raised_ocr_refusal_reaches_the_document`, `test_a_negative_callback_reaches_the_document`, `test_a_code_like_message_line_never_reaches_stderr`, `test_index_mode_records_into_the_main_modules_holder`, `test_no_document_after_a_partial_result`; 6 failed |
| read the code from the document (`runProcess` takes `lastLine(message)` as the code) | G4 | `TestFailureDocumentNeverCarriesTheCode`, `TestFailureDocumentGolden/controls_and_a_code_line` |
| `FailureCode` reads a code line from `Message` | G4 (enrichment half) | `TestClassifyEnrichmentIgnoresTheMessage`, `TestFailureDocumentNeverCarriesTheCode`, `TestFailureDocumentGolden/controls_and_a_code_line` |
| accept unknown keys (`exactKeys` check removed) | G3 | `TestFailureDocumentInvalidShapesDropOnlyTheMessage/extra_key` |
| do not wrap in the canonical branch (`runner.go` first `rangeError` → old `fmt.Errorf`) | G6a | `TestRangeFailureCarriesTheForksMessage/canonical` |
| do not wrap in the index branch (second `rangeError` → old `fmt.Errorf`) | G6b | `TestRangeFailureCarriesTheForksMessage/index`, `TestRangeFailureMessageSurvivesCompensationErrors` |
| decode without `inspectJSON` (plain `json.Unmarshal` through `exactKeys` only) | G3 duplicate key | `TestFailureDocumentInvalidShapesDropOnlyTheMessage/duplicate_key`, `/invalid_UTF-8`, `TestFailureDocumentSurrogateEscape`, `TestFailureDocumentGolden/lone_surrogate` |
| read the document even when no code matched (bare-`ErrProcess` branch returns `ProcessError{Message}`) | G2/G10 | `TestFailureDocumentNeedsAReportedCode` (G2). G10's cells keep stdout empty, so they cannot see this mutation; G2 is the pin. |

## Additional mutations (pins outside the design list)

| Mutation | Pin | Observed red |
|---|---|---|
| no partial-result guard (`if not result_started` → `if True`) | P11 | `test_no_document_after_a_partial_result`; 1 failed |
| remove the `sys.modules["canonical"]` alias in `__main__` | P12 | `test_index_mode_records_into_the_main_modules_holder`, also `BoundaryTests::test_cli_fails_without_approved_runtime_and_empty_stdout`; 2 failed |
| recording not total (`except Exception` → `except ZeroDivisionError`) | P13 | `test_an_unprintable_message_records_nothing`; 1 failed |
| `ProgressRecorder.progress` skips the record | P5-P8, P12 | `FailureMessageTests::test_insert_reports_then_raises`, `::test_insert_reports_then_returns`, `::test_vision_failure_keeps_its_code_and_carries_the_message`, `::test_the_last_negative_message_wins`, `test_index_mode_records_into_the_main_modules_holder`, golden subtests (path `index`); 13 failed |

All files were restored after each run; `git status` showed only the untracked `.codegraph/` index afterwards.

## Review r1 follow-up (main agent, 2026-11-02)

Codex diff review r1 (`review_p1_diff_r1.md`, SHIP WITH FIXES) found two Low pin gaps; both closed.

| Mutation | Pin | Observed |
|---|---|---|
| `main`: build the document guarded, but write it unguarded **before** the code line | `FailureDocumentTests::test_a_failing_document_write_keeps_the_code` (new `write_raises` case) | red: `(1, b'', b'') != (1, b'', b'canonical: parser_failure\n')`. The `document_raises` case alone stays green under this mutation, so the new case is the one that bites. |
| `sidecar.go` backend annotation `%w` → `%v` | `TestIndexBackendFailureKeepsTheForksMessage` (new, G8 backend cell) | red: `Index error = canonical transport: processor failed: parser_failure (after gateway backend failure: vision settings check failed: …); want the code and the fork's message` |

Both files were restored from copies; `git diff --stat` was empty for each afterwards.
Re-run after restore: `visioncanonical` ok, `ingestion/forkrun` ok (offline builder wrapper), `test_canonical.py -k FailureDocument` 10 passed.
