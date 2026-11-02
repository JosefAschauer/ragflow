# P1 diff review r1 (2026-11-02)

Reviewer: codex gpt-6-astra (profile: default)

Scope: `git diff 0c20d2c1b..f15475789` (d55391760 code+tests+docs, 8feb7f56e mutation log, f15475789 design text on
lone surrogates), worktree `/home/jo/rf/ragflow_go-p1msg`, branch `lab/p1-failure-message`. Contract:
`p1_range_failure_design.md` (D1-D6, pin table). Codex ran read-only (exit 0); every finding below was re-checked
against the code by the Claude reviewer. No tests were re-run (reading sufficed per the brief); test results are
implementer-reported.

## Impact checked

CodeGraph initialized in the worktree (Codex: `impact`/`callers`/`callees` on all nine symbols; Claude: `callers`).

- `runProcess` (`caller.go:66`): callers `Call` (`caller.go:46`), `CallIndex` (`index.go:194`), `CallPlan`
  (`plan.go:128`), `CallEnrich` (`enrich.go:135`), test `reportProcess`. Plan and enrich now also run
  `failureMessage` on a coded failure; neither mode writes a document (plan has no -1 path, enrich uses its own
  recorder in `canonical_enrich.py`, not `record_failure_message`), and any other stdout decodes to "". Benign.
- `ProcessError` / `FailureCode`: production reader `ClassifyEnrichment` (`forkrun/enrich.go:423`), reads `Code`
  only; G4 pins that `Message` is ignored.
- `FailureMessage` (`caller.go:129`): sole production reader `rangeError` (`runner.go:515`). The other CodeGraph hit,
  `RetryFailureReporter.FailureMessage` (knowledge_compiler/common), is an unrelated method.
- `rangeError`: `Runner.Run` `runner.go:325` (canonical) and `:332` (index). `Runner.Run` -> `runForkDocument`
  (`service/fork_document.go:230`) -> `ingestion_service.go:930-934` `common.Error` and
  `recordTerminalPipelineLog("Task failed: %v")`. No reader classifies on the error text: `LeaseLost` and the
  cancel/deadline branches use `errors.Is`.
- `failureMessage`: only `runProcess`, inside the `reason != ""` branch.
- Python writers of the holder: `canonical.progress` (`canonical.py:342`) and `ProgressRecorder.progress`
  (`canonical_index.py:426`, under its lock). Sole reader: `main` via `failure_document()`.
- `record_failure_message` / `failure_document`: no other callers in non-test code.

## Findings

| # | Severity | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|
| 1 | Low | `vision_sidecar/test_canonical.py` (`CANONICAL_FAILURE_MAIN`, `document_raises` mode; test `test_a_failing_document_write_keeps_the_code` ~:850) | P14 replaces `canonical.failure_document` with a raising function, so it proves a failing document *construction* keeps the code, not a failing document *write* (`os.fdopen`/`stream.write`/close). A regression that keeps construction inside the `try` but moves the write out of it passes this pin. The recorded P14 mutation goes red only because it moves construction too. | Add a mode that fails the second `os.fdopen` stream's `write` (reuse the `partial` mode's `fdopen` injection) and assert `(1, b"" or partial, b"canonical: parser_failure\n")`. | VERIFIED |
| 2 | Low | `internal/ingestion/forkrun/failure_message_test.go:262-307` (`TestIndexCompensatesAMessageBearingFailure`) | Design row G8 names the refusal *and backend* annotations; the test covers `message` and `refuse-message` only, and the refusal case asserts the text prefix but not compensation. The backend branch (`sidecar.go:258-265`) wraps `callErr` with `%w`, so the message does survive today, but no pin holds it. | Add a `backend-message` helper mode that trips `gateway.BackendFailure()`, asserting `FailureCode`/`FailureMessage`, the `(after gateway backend failure: ...)` suffix and the compensating deletes. | VERIFIED |

No production-code defect found.

## Verified clean

- D1/P11/P14 ordering (`canonical.py` `main`): stderr code first; document only when `result_started` is False, in
  its own `try/except BaseException`. `result_started` is set inside the `with` before `stream.write`, so a partial
  result never gets a document after it.
- Single holder: `if __name__ == "__main__": sys.modules["canonical"] = sys.modules[__name__]` before `main()`;
  `canonical_index` imports `record_failure_message` from `canonical`, which resolves to the `__main__` module (P12,
  mutation recorded red).
- D2: `SideEffectDenied` is a `BaseException` (`canonical.py:40`), so `chunk_builder.py:122` `except Exception`
  cannot catch the canonical-mode raise and overwrite the message: the first negative call is the last.
  `record_failure_message` is total under `except Exception` (P13), `str(msg)` for non-str, None/empty ignored, cut
  `text[:1999] + "…"`.
- D3/security: Go reads the message only inside `if reason := lastLine(stderr) ; reason != ""`; G2 shows bare
  `ErrProcess` when no code matched; the code never comes from stdout (G4); stderr content never reaches `Message`
  (G9/G10 cells); fork fds 1/2 point at /dev/null, `os.dup` fds are non-inheritable.
- D4 strict decode (`failureMessage`): size <= 32 KiB; `inspectJSON` (valid UTF-8, `json.Valid` rejects trailing data
  and two objects, `validUnicodeEscapes` rejects lone surrogates, duplicate keys refused, depth 1, number bytes 64;
  zero-valued `Limits` fields are not consulted by `inspectValue`); `exactKeys` decodes into a map, so keys are
  exact-case (no struct case-folding); schema equality; 1..2000 runes and <= 8000 bytes. `ErrLimit`/ctx errors are
  returned before the failure branch (G11).
- Golden: every `go_message` equals `m` or `m[:1999]+"…"`; `lone_surrogate` is "" (accepted deviation); all
  `document_bytes` ASCII, newline-terminated; astral-at-bound document 24047 bytes < 32 KiB.
- D5: `Error()` unchanged (`caller.go`, pinned by G1 and G7); `rangeError` on both branches; `errors.Is/As` through
  `%w` annotations and `errors.Join` (G12); `leaseError` keeps `%v` as D5 specifies.
- D6 docs: CANONICAL.md transport paragraph + two "Failure document" paragraphs, README stdout/stderr text, L22
  (`go_lab_rebase_prompt.md:1030-1035`) and the design's lone-surrogate amendment agree with the code.
- No existing pin deleted or weakened (the range removes only the replaced lines in `runner.go`, `caller.go` and
  doc text). Changed Go files are gofmt-clean. No `.pyc` or stray files in the range.

## Notes (not findings on this diff)

- `gofmt -l internal/visioncanonical` lists `enrich_test.go`; the file is not in this range (last touched
  `dd309670d`), so it is pre-existing.
- After the Codex run, `git status` shows a new untracked `.serena/` beside `.codegraph/` (tool state); no tracked
  file changed.

## Tests touched

New: `internal/visioncanonical/failure_test.go`, `internal/ingestion/forkrun/failure_message_test.go`,
`FailureDocumentTests` (test_canonical.py), `FailureMessageTests` (test_canonical_index_vision.py), golden
`vision_sidecar/testdata/fork_failure_document.json`. Extended: `TestProcessorHelper` (`report`, `report-wait`),
`fakeSidecar.canonicalErr`.

## Verdict

SHIP WITH FIXES: two Low pin-coverage gaps (P14 write path, G8 backend annotation). Neither blocks; no production
defect.
