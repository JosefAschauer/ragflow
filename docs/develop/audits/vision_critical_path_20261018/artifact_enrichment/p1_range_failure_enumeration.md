# P1 enumeration: a range failure carries the fork's message (2026-11-02)

Slice P1 of `tcm_grouping_plan.md`. Enumeration only, no code. It goes to review before the design.
Producer sweep (all `progress(-1)` sites in the vendor tree): `p1_producers.md` (explorer, read-only;
reach marked INFERRED where it was not traced).

## Hard facts (verified this session)

- A1 evidence `acceptance/run_docling_ocr_refused/`: the stux PDF range 12-24 (Docling, `chunk_token_num` 0, OCR auto)
  FAILED with `parser_failure`. Offline repro: `OCR_REVIEW_REQUIRED: automatic language confidence 0.314 is below
  0.700`. The document's `progress_msg` stayed NULL. The log said only "processor failed: parser_failure"
  (`acceptance.md` gap 2). This is the end-to-end check for P1 (F4).
- `vision_sidecar/` is bind-mounted live into the lab app containers. Implement in a new worktree
  `/home/jo/rf/ragflow_go-<topic>` + `codegraph init`. Not `isolation: worktree`.
- Classification: a **lab gap, not a production defect**. Production `set_progress` (ragflow_p1
  `rag/svr/task_executor.py:259-292`) writes the message to the task row. No register entry.

## 1. How the message is lost (two drop points per mode)

The OCR refusal is **raised**, not called back:

- `deepdoc/parser/ocr_language.py:45` defines `OcrLanguageReviewRequired(RuntimeError)`, with about 20 raise sites.
- It is called from `docling_parser.py:1396`, which re-raises it.
- `naive.py` `by_docling` (~322-336) re-raises it bare.
- `rag/svr/task_executor_refactor/chunk_builder.py:122-128` is the catch-all. It calls
  `ctx.progress_cb(-1, msg="Internal server error while chunking: %s" % str(e).replace("'", ""))` and then re-raises.
  The text is identical in production (`rag/svr/task_executor.py:1832` in both trees; the vendored file matches
  ragflow_p1).

So production shows `HH:MM:SS Page(13~24): [ERROR]Internal server error while chunking: OCR_REVIEW_REQUIRED: …`. The
format comes from `set_progress`: `[ERROR]` prefix, `Page(from+1~to): ` when `to_page > 0`, then the timestamp.

**Canonical mode** (Docling chunking, where OCR refusals arise). `canonical.py:365` `load_chunk_service(…,
progress)` passes the progress function to `canonical_bootstrap.py:458` `TaskCallbacks(progress=progress)`, and on to
`ChunkService.build_chunks`.

- Drop 1: `canonical.py:304-307` `progress` raises `SideEffectDenied("parser_failure")` on `prog < 0` and discards
  `msg`. It raises inside chunk_builder's `except`, so the OCR exception survives only as `__context__`.
- Drop 2: `canonical.py:371-393` `failure_code` maps the error to the bare code. `main` (`:436`, `:467`) writes
  `canonical: parser_failure` as the last stderr line.

**Index mode** (`canonical_index.py`). `:760-768` binds `ProgressRecorder.progress` (`:411-428`).

- Drop 1: the recorder keeps only `failed = True`.
- Text path (`:794-806`): a recorded failure is re-raised as `SideEffectDenied("parser_failure") from error`.
  `recorder.check()` (`:795`, `:818`, `:826`) raises the same code when the fork returned without raising.
- Vision step (`:812-818`): `progress_cb(-1, "Vision indexing failed: {error}")`, then the **original** exception is
  re-raised. Its code is `runtime_failure:<Class>:<module>`; pinned by
  `test_canonical_index_vision.py::test_handler_progress_message_names_the_error` and the cases at `:625-641`.
- Drop 2: same as canonical mode.

**Go transport** (`internal/visioncanonical/caller.go`):

- `runProcess` (`:62-104`) keeps only `lastLine(stderr)`, which must match `boundaryCode` (`:118-126`). It returns
  `&ProcessError{Code}`, or a bare `ErrProcess` when nothing matches.

**Go range-failure writer:**

- `forkrun/runner.go:321-333` wraps the error as `fork profile: range %d-%d: %w`. It goes through `Runner.Run`, then
  `service/fork_document.go:230` `runForkDocument`, then `ingestion_service.go:1254` `defaultRunDocumentTask`, then
  `runTask`.
- `ingestion_service.go:928-933` `common.Error("Task %s failed", err)` + `markFailed` +
  `recordTerminalPipelineLog(…, "Task failed: %v")`.
- `RecordTerminal` (`service/ingestion_task_service.go:1032`) writes a run-scoped `EventTypeTerminal` row in
  `ingestion_task_log`, truncated by `truncateIngestionEventMessage`.

**Where run text lives in the lab (correction to the plan's wording).** Upstream never writes the document's
`progress_msg` column for Go runs:

- `ingestion_service.go:953` `markTerminalProgress` says so.
- `dao/pipeline_operation_log.go:276` "legacy progress_msg column is intentionally not updated; run text belongs" to
  the run's events.

The lab's only precedent for carrying a fork message follows that rule. `forkrun.ErrNothingToParse`
(`runner.go:33-37`) holds the fork's `progress_msg` without its timestamp, and it reaches the user through the same
"Task failed: …" terminal event. So P1's target is **the terminal event and the ingestor log**, not the `progress_msg`
column. The plan's "into `progress_msg`" (F4) should be read as that.

Readers:

- `web/src/pages/dataset/dataset-overview/overview-table.tsx:366-378` shows the run's events. It seeds from
  `progress_msg` until events arrive.
- `web/src/pages/dataset/dataset/parsing-card.tsx:60` reads `progress_msg`, which is NULL for Go runs; that holds for
  every Go-run document, not only fork ones.
- The design decides whether the user-facing check is the overview's event text (recommended) or something else.

## 2. Consumers of the failure code (must keep working)

| Consumer | What it reads |
|---|---|
| `forkrun/enrich.go:423` `ClassifyEnrichment` | `FailureCode(call.Err)`: `document_stale` → abandoned; other code → `sidecar: <code>` retryable; none → `sidecar: <err>` |
| `forkrun/sidecar.go:146/150/158` `Plan`/`Canonical`/`Index` → `visioncanonical.CallPlan`/`Call`/`CallIndex` | the error from `runProcess` |
| `visioncanonical/enrich.go:135` `CallEnrich` | same |
| Python `main` of `canonical.py`, `canonical_admit.py:176`, `canonical_answer.py:986`, `canonical_query.py:873`, `canonical_validate.py:366` | all write `failure_code(error)` with the same grammar |
| `internal/forkquery/worker/process.go:31-99` | a **separate** stderr grammar per worker (QUERY.md "Process"); not shared, out of reach unless the design touches it |

## 3. Pins that encode the security property (the design may not weaken them)

- `visioncanonical/caller_test.go:230` `TestProcessFailureReportsOnlyABoundaryCode`: `canonical: SECRET leaked`,
  tracebacks and paths are rejected.
- `canonical.py:372` `failure_code` docstring: "never exception messages".
- Python code pins: `test_canonical_index_vision.py:349-641` (parser_failure / runtime_failure codes), plus
  `test_canonical_index_toc.py:265-298, 422, 815` and `test_canonical_enrich.py:1242`.
- Rebase invariant **L22** (`docs/develop/go_lab_rebase_prompt.md:1030-1031`): "A failed sidecar reports only its
  boundary code (`canonical.py` `failure_code`) in the Go error, never other output". P1 changes this invariant,
  so the L22 text, `CANONICAL.md` (canonical and index "Result"/"Failure codes") and the pin update ship in the
  same commit.

## 4. What the message can contain

From `p1_producers.md`:

- The chunk catch-all interpolates **any exception's `str(e)`**.
- OCR messages interpolate `script`, `detected` language and Tesseract `exc` (`ocr_language.py:306, 329, 383`).
- Other reachable sites interpolate exceptions and model names (`naive.py:516, 575`), file paths (MinerU/SoMark/TCADP,
  reach unclear) and `Vision indexing failed: {e}` (`canonical_index.py:816`).

Production shows all of these to the tenant verbatim. The lab boundary was built so that **arbitrary stderr** (logs,
tracebacks, credentials in native-library output) never reaches Go. The fork's progress text is a different channel:
only what fork code passes to `progress(-1, msg)`.

## 5. Design options (to be decided in the design, not here)

**(a) Widen the stderr grammar** with a bounded message line (e.g. `canonical: parser_failure` preceded by a framed
`progress:` line).

- Touches `lastLine`/`boundaryCode`, `ProcessError`, every `main` above, and `TestProcessFailureReportsOnlyABoundaryCode`.
- Mixes fork text into the channel that L22 keeps code-only.

**(b) Carry it as data on the failure path, mirroring enrich mode.** Enrich mode already does this:
`CANONICAL.md:415-423`, `progress_msg` "the fork's last progress text verbatim (at most 4096 characters)", with
`outcome` decided from adapter flags, never from the text. Two variants:

- (b1) Keep exit ≠ 0 with `canonical: parser_failure`, and write the recorded last negative message to a separate
  bounded, framed channel (e.g. a size-capped JSON object on stdout, read by `runProcess` only when the exit code
  matches).
- (b2) End the range as a stdout Result with a failure outcome + `progress_msg`, decoded by `Call`/`CallIndex`
  (`transport.go:67` `Result`, `index.go:149`/`:275` `IndexResult`/`validateIndexResult`).

In both variants the code still comes from the flag (`parser_failure`), never from the text. `ClassifyEnrichment` is
unaffected unless enrich mode adopts it.

Common to all options:

- Python records the **last** negative `msg` in both modes. Canonical `progress` must still raise; index
  `ProgressRecorder` still records.
- Bound the text: 4096 characters, like enrich. Apply no other filtering (fork parity).
- Go builds the error text `fork profile: range %d-%d: <fork text>`, or the fork's `Page(%d~%d): [ERROR]<msg>` shape;
  the design picks one.
- The text then reaches `recordTerminalPipelineLog` unchanged.
- The vision-step case (original exception re-raised after a recorded message) must also carry the message.

## 6. Writers reached by a new failure field (guard rule)

Option (b) adds a value Go must validate. Each of these readers is in scope:

- `runProcess` and its four callers `Call`, `CallIndex`, `CallPlan`, `CallEnrich`. Plan mode has no `progress(-1)`
  failure path: its only fork failure, "Nothing to parse", is a Result already.
- `forkrun` `Canonical`/`Index`.
- `runner.go:321-333` wrapping.
- The terminal-event writer, which needs no change.

No new database writer. The `ingestion_task_log` row already exists and is truncated by `truncateIngestionEventMessage`.

## 7. Verification to name in the implement brief

- Python pins per mode: canonical-mode catch-all message, index text path, index vision path, check-without-raise,
  over-bound truncation, and no message on success.
- Go pins: framed message accepted and bounded; garbage or oversize channel ignored; code still from stderr.
- Updated `TestProcessFailureReportsOnlyABoundaryCode` (arbitrary stderr still rejected).
- One cross-boundary golden shared by both sides (memory `feedback_cross_boundary_golden`).
- Mutation checks.
- `bash build.sh --test ./internal/visioncanonical/... ./internal/ingestion/...`; the sidecar suites per
  `vision_sidecar/README.md`; `vendor_tool.py verify` if a vendored file changes (none expected: all changes are in
  `canonical*.py`).
- Live: re-run the A1 OCR-refusal case on a throwaway dataset. Expect the overview's terminal event and the ingestor
  log to show `… Internal server error while chunking: OCR_REVIEW_REQUIRED: automatic language confidence … below
  0.700 …`.

## Impact checked

- `codegraph impact`:
  - `runProcess`: 19 symbols. `Call`, `CallIndex`, `CallPlan`, `CallEnrich`; forkrun `Index`/`Plan`/`Canonical`/
    `Enrich`.
  - `lastLine`: 7 symbols, the same callers plus `TestProcessFailureReportsOnlyABoundaryCode`.
  - `FailureCode`: 9 symbols. `ClassifyEnrichment` → `runForkEnrichment`; its tests.
  - `ProgressRecorder`: 10 symbols. `index`, `run_index_mode`; three tests in `test_canonical_index_vision.py`.
  - `failure_code`: 16 symbols, the `main` of all five sidecar entry modules.
- `codegraph callers runForkDocument`: only `defaultRunDocumentTask`. Its caller `runTask` was read
  (`ingestion_service.go:870-946`).
- Serena `find_referencing_symbols`: not applicable. Serena covers Go only in this repo, and the callbacks are
  Python values (`TaskCallbacks(progress=…)`). They were traced by reading, and the two binding sites are cited
  above (`canonical_bootstrap.py:458`, `canonical_index.py:768`). Test monkeypatches of `ProgressRecorder.progress`:
  `test_canonical_index_toc.py:265-269` and `test_canonical_index_vision.py:609-614`.
