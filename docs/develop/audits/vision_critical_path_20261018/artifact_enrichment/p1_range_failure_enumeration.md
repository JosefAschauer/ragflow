# P1 enumeration: a range failure carries the fork's message (2026-11-02)

Slice P1 of `tcm_grouping_plan.md`. Enumeration only, no code. Reviewed by codex r1 (gpt-6-astra, SHIP WITH FIXES,
F1–F10 all verified against the code by the main agent; `review_p1_enumeration_r1.md`) and amended below. The next
step is the design.

The appendix `p1_producers.md` is the explorer's raw sweep of every `progress(-1)` site in the vendor tree. Its reach
marks are **superseded by §4** (r1 F1, F2).

## Hard facts (verified this session)

- **End-to-end check (F4).** A1 evidence `acceptance/run_docling_ocr_refused/`: the stux PDF range 12-24 (Docling,
  `chunk_token_num` 0, OCR auto) FAILED with `parser_failure`. Offline repro: `OCR_REVIEW_REQUIRED: automatic
  language confidence 0.314 is below 0.700` (`acceptance.md` gap 2).
- **Worktree.** `vision_sidecar/` is bind-mounted live into the lab app containers. Implement in a new worktree
  `/home/jo/rf/ragflow_go-<topic>` + `codegraph init`, not `isolation: worktree`.
- **Lab gap, not a production defect.** Production's `set_progress` (ragflow_p1 `rag/svr/task_executor.py:259-292`)
  writes the message to the task row, and the task log is appended to (`task_service.py:500-527`). No register entry.
- **What canonical mode admits** (`canonical.py:160-166`, `LOCAL_LAYOUT_PARSERS` `:28`): only a naive/general PDF
  with layout DeepDOC or Docling, or an EPUB. Every other parser is refused before any work.

## 1. How the message is lost

### The OCR refusal is raised, not called back

1. `deepdoc/parser/ocr_language.py:45` defines `OcrLanguageReviewRequired(RuntimeError)`, with about 20 raise sites.
2. `docling_parser.py:1396` re-raises it.
3. `naive.py` `by_docling` (~322-336) re-raises it bare.
4. The catch-all in `rag/svr/task_executor_refactor/chunk_builder.py:122-128` calls
   `ctx.progress_cb(-1, msg="Internal server error while chunking: %s" % str(e).replace("'", ""))`, then re-raises.

The vendored `chunk_builder.py` is identical to ragflow_p1. Production's own catch-all is ragflow_p1
`rag/svr/task_executor.py:1851`; `:1832` is the vendored copy's line.

**Production shape.** `set_progress` prefixes `[ERROR]` and adds ` [Canceled]` when the task is cancelled. It adds
`Page(from+1~to): ` only when `to_page > 0` and `from_page < to_page`, then the `HH:MM:SS ` timestamp. The line is
appended to the task's log. The result looks like:

```
HH:MM:SS Page(13~24): [ERROR]Internal server error while chunking: OCR_REVIEW_REQUIRED: …
```

### Canonical mode (Docling chunking, where OCR refusals arise)

The callback is bound at `canonical.py:365`, passed to `canonical_bootstrap.py:458` `TaskCallbacks(progress=progress)`,
then `task_context.py:283-289` (a partial binding task_id/from_page/to_page), then `ChunkService.build_chunks`.

- **Drop 1.** `canonical.py:304-307` `progress` raises `SideEffectDenied("parser_failure")` (a `BaseException`,
  `:40`) on `prog < 0` and discards `msg`. It raises inside chunk_builder's `except Exception`, so the OCR exception
  survives only as `__context__`.
- **Drop 2.** `canonical.py:371-393` `failure_code` maps the error to the bare code, and `main` (`:436`, `:467`)
  writes `canonical: parser_failure` as the last stderr line.

### Index mode (`canonical_index.py`)

`:760-768` binds `ProgressRecorder.progress` (`:411-428`). `:788` hands `ctx.progress_cb` to the TOC build, not to
chunking (r1 F1).

- **Drop 1.** The recorder keeps only `failed = True`.
- **Text path** (`:794-806`). A recorded failure is re-raised as `SideEffectDenied("parser_failure") from error`, and
  `recorder.check()` (`:795`, `:818`, `:826`) raises the same code when the fork returned without raising.
- **Vision step** (`:812-818`). `progress_cb(-1, "Vision indexing failed: {error}")`, then the **original** exception
  is re-raised. Its code is whatever `failure_code` gives it: `runtime_failure:<Class>:<module>`, or a BoundaryError,
  SideEffectDenied or missing_dependency code. Pinned at `test_canonical_index_vision.py:595-602`, `:604-617` and
  `:625-641`.
- **Drop 2.** Same as canonical mode.

### Go transport

`internal/visioncanonical/caller.go`: `runProcess` (`:62-104`; doc comment `:59-61`) keeps only `lastLine(stderr)`,
matched against `boundaryCode` (`:118-126`). The result is `&ProcessError{Code}`, or a bare `ErrProcess`.

### Go range-failure path

1. `forkrun/runner.go:321-333` wraps the error as `fork profile: range %d-%d: %w`.
2. Up through `Runner.Run`, `internal/ingestion/service/fork_document.go:230` `runForkDocument`, and
   `ingestion_service.go:1254` `defaultRunDocumentTask` to `runTask`.
3. `ingestion_service.go:928-933`: `common.Error("Task %s failed", err)`, `markFailed`, and
   `recordTerminalPipelineLog(…, "Task failed: %v")`.
4. `RecordTerminal` (`service/ingestion_task_service.go:1032`) writes an `EventTypeTerminal` row to `ingestion_task_log`.
   Other callers of `recordTerminalPipelineLog`: `settleMessage`, `handleAndExecute`. `RecordTerminal` is also called by
   `recordRunTerminal`.
5. The terminal event's text is truncated by `truncateIngestionEventMessage` (`ingestion_task_service.go:1115-1140`):
   the start is kept, cut at 4000 runes or 16384 bytes, whichever comes first
   (`ingestion_log_settings.go:20`, `MaxMessageChars` / `MaxMessageBytes`).

### Where run text lives in the lab (corrects the plan's "into `progress_msg`")

Upstream never writes the document's `progress_msg` column for Go runs: `ingestion_service.go:952-955`
`markTerminalProgress`, and `dao/pipeline_operation_log.go:276`. Run text belongs to the run's events.

Candidate writers for the fork's message (the design decides each):

| Writer | Today | Note |
|---|---|---|
| Terminal event (`recordTerminalPipelineLog` "Task failed: %v") | carries the Go error text | `forkrun.ErrNothingToParse` (`runner.go:33-37`) reaches the user this way |
| Per-range progress event: `forkProgress.Step` → `progressSink.OnComponentProgress` (`fork_document.go:208-211`, called at `runner.go:327`/`:336`) | written only on range success | the closest match to production's appended task-log line (r1 F6) |
| Range ledger row (`entity.Task`, `store.go:51` `CompleteRange`) | nothing written on failure | the fork's `set_progress` target is this row kind |
| Enrichment row `task.progress_msg` (`enrich.go:447` → `enrichment.go:460` → `:262`) | already carries the fork's text | precedent only; not a P1 writer |

**Readers** (r1 F7):

- `web/src/pages/dataset/dataset/parsing-card.tsx:60-62` shows `getDocumentProgressMessage`
  (`dataset/utils.ts:83-85`), which is `latest_ingestion_event.message`. That projection comes from
  `service/document/document_list.go:281`.
- The dataset ingestion log dialog (`hooks.ts:88-100` `useIngestionMessages`) reads the paginated messages endpoint
  (`service/dataset/ingestion.go:152`).
- `dataset-overview/overview-table.tsx:366-378` seeds from `progress_msg`, then shows events.
- Tests of these readers are listed in the design's verification matrix.

## 2. Consumers of the failure code (must keep working)

| Consumer | What it reads |
|---|---|
| `forkrun/enrich.go:423` `ClassifyEnrichment` | `FailureCode(call.Err)`: `document_stale` → abandoned; any other code → `sidecar: <code>` retryable; none → `sidecar: <err>` |
| `forkrun/sidecar.go:146/150/158` `Plan`/`Canonical`/`Index` → `visioncanonical.CallPlan`/`Call`/`CallIndex` | the error from `runProcess` |
| `forkrun/sidecar.go:238-286` (`ProcessSidecar.Index`) | decides refusal/backend annotation, lease loss and `Compensate` from a **non-nil** `callErr` |
| `visioncanonical/enrich.go:135` `CallEnrich` | the error from `runProcess` |
| Python `main` of `canonical.py`, `canonical_admit.py:176`, `canonical_answer.py:986`, `canonical_query.py:873`, `canonical_validate.py:366` | all write `failure_code(error)` in one grammar |
| `internal/forkquery/worker/process.go:31-99` | a separate per-worker grammar (QUERY.md "Process"), not shared |

## 3. Contract text, invariant and pins a change hits

**Contract text** (r1 F5). Each option below states what it changes here.

- `vision_sidecar/CANONICAL.md:9`: "Failures return nonzero without a success envelope", and "limits are explicit
  fail-closed limits, never truncation". This bears on how the message is bounded.
- `vision_sidecar/README.md:29`: on failure, empty stdout and a sanitized stderr code.
- `vision_sidecar/README.md:40-46`: "never exception messages, paths, source lines, locals or configuration".
- The `caller.go:59-61` `runProcess` doc comment, and the `boundaryCode` comment `:118-124`.
- `canonical.py:372` `failure_code` docstring.
- Per-mode sections: CANONICAL.md has an index-mode Result section (`:170`); a "Failure codes" section exists only for
  enrich (`:429`). Canonical mode has neither, and the design adds what it needs.

**Rebase invariant L22** (`docs/develop/go_lab_rebase_prompt.md:1030-1031`): "A failed sidecar reports only its
boundary code … never other output". This changes. The L22 text, the contract text and the pins ship in the same
commit.

**Pins:**

- `visioncanonical/caller_test.go:230` `TestProcessFailureReportsOnlyABoundaryCode` (arbitrary stderr rejected).
  It must stay green in substance.
- Python code pins: `test_canonical_index_vision.py:349-641`, `test_canonical_index_toc.py:265-298, 422, 815`,
  `test_canonical_enrich.py:1242`.
- `ProgressRecorder.progress` monkeypatches: `test_canonical_index_toc.py:265-269`,
  `test_canonical_index_vision.py:609-614`.

## 4. Admitted producers and what the message can contain (r1 F1, F2)

Only these paths can emit a negative progress in the lab.

**Canonical mode** (naive PDF via DeepDOC or Docling, or EPUB):

- `naive.py:308` "Docling not found." (fixed).
- `chunk_service.py:161` "File size exceeds( <= %dMb )" (a config value).
- `chunk_builder.py:127`, the catch-all: `str(e)` of **any** exception raised under chunking, quotes removed.
  - DeepDOC `pdf_parser.py` and the EPUB branch (`naive.py:1432-1439`) have no `callback(-1)` of their own; what they
    raise reaches the catch-all.
  - So do the OCR refusals (`ocr_language.py`; they interpolate `script`, `detected`, Tesseract `exc` at `:306`,
    `:329`, `:383`) and the Docling raises: `docling_parser.py:99` (Docling's error text up to 500 characters),
    `:594`, `:1171`, `:1182` (`PDF not found: {src_path}`, a path) and `:1286`.

**Index mode** (`embed_chunks`, `insert_chunks`, `run_vision_sidecar`, TOC):

- `chunk_service.py:419-492` via `insert_chunks` (`canonical_index.py:792`): cancel text, `error_message` (which
  carries the doc-store/gateway response) and `Chunk updates failed since task {id} …`.
- Vendored `rag/svr/task_executor.py:1716` "Insert vision point error: {doc_store_result}" and `:1737` "Vision
  indexing failed: {e}", via `run_vision_sidecar` (`canonical_bootstrap.py:498-505` imports the vendored executor;
  `canonical_index.py:812`).
- `canonical_index.py:816` "Vision indexing failed: {error}".
- Not reached: `task_handler.py:417/996/1021/1061/1077` (`_bind_embedding_model`, `_run_standard_chunking_impl`,
  which index mode never runs). `_build_toc` and `_process_toc_thread` have no -1 site.

Every other row in `p1_producers.md` is outside the admitted paths.

**Content.** Messages can carry exception text, paths, Docling/gateway/doc-store response text, and newlines or
control characters. Production shows all of these to the tenant verbatim.

The lab boundary keeps **arbitrary stderr** (logs, tracebacks, native-library output) away from Go. The fork's
progress text is a narrower channel: only what fork code passes to `progress(-1, msg)`.

## 5. Design options (decided in the design, not here)

### Common to every option

- **Message and code are independent (r1 F3).** The code stays `failure_code(error)` as today: `parser_failure` on the
  text path, the original exception's code on the vision step. The message is the last negative `msg` recorded in
  either mode. Canonical `progress` still raises; `ProgressRecorder` still records.
- **The code is never parsed from the message (r1 F9).** An embedded `canonical: document_stale` line in a message
  must never become the code, because `ClassifyEnrichment` maps it to abandoned.
- **Framing (r1 F9).** The design states the framing and how newlines and control characters are handled.
- **Bound (r1 F8).** The design states the bound in both runes and bytes. With the `Task failed: fork profile: range
  …:` prefix, it must fit inside 4000 runes / 16384 bytes, or truncation by the terminal-event writer is accepted
  explicitly. It must also reconcile with CANONICAL.md:9 "never truncation": a fail-closed refusal of an oversize
  message would lose it, so the design either cuts the fork's text with a stated rule or changes that sentence for this
  field.
- **Go error text.** Go builds `fork profile: range %d-%d: <fork text>` or the fork's `Page(%d~%d): [ERROR]<msg>`
  shape; the design picks one. It reaches `recordTerminalPipelineLog` unchanged, plus whichever writers from §1's
  table the design picks.

### (a) Widen the stderr grammar with a framed message line

- Touches `lastLine`/`boundaryCode`, `ProcessError`, every `main` in §2, and `TestProcessFailureReportsOnlyABoundaryCode`.
- Contract: README.md:29, :40-46, L22.
- Mixes fork text into the channel L22 keeps code-only.

### (b1) Keep exit ≠ 0 and the stderr code; add a separate bounded, framed message channel

For example, a size-capped JSON object on stdout, read by `runProcess` only on failure.

- Touches `runProcess` and its doc comment; the code still comes from stderr.
- Contract: CANONICAL.md:9 and README.md:29 (empty stdout on failure), L22.

### (b2) End the range as a stdout Result with a failure outcome, code and message

This mirrors enrich mode (`CANONICAL.md:415-423`), decoded by `Call`/`CallIndex` (`transport.go:67` `Result`,
`index.go:149`/`:275` `IndexResult`/`validateIndexResult`).

- **The decoded failure must become a non-nil error inside `ProcessSidecar.Index` before `sidecar.go:238-286` (r1
  F4).** Otherwise refusal/backend annotation, lease-loss handling and `Compensate` are skipped after partial index
  writes. Needs its own pin.
- Contract: CANONICAL.md:9 (no success envelope), README.md:29, the per-mode Result sections, L22.

`ClassifyEnrichment` is unaffected by every option unless enrich mode adopts it (not in scope).

## 6. Readers a new failure field reaches

Each is in scope:

- `runProcess` and its callers `Call`, `CallIndex`, `CallPlan`, `CallEnrich`.
  - Plan mode has no `progress(-1)` failure path: its fork failure, "Nothing to parse", is a Result already.
- `forkrun` `Canonical`/`Index`, including the `sidecar.go:238-286` error handling.
- The `runner.go:321-333` wrapping.
- The writers chosen from §1's table.

No new database table or column. The terminal and progress events go to the existing `ingestion_task_log`.

## 7. Verification to name in the implement brief

**Python pins** (named test files only, never a whole-directory pytest):

- canonical-mode catch-all message, plus `naive.py:308`;
- index text path; check-without-raise; vision step, keeping its original code;
- an `insert_chunks` error_message case;
- over-bound message (the stated rule);
- a newline/control-character message;
- an embedded `canonical: <code>` line inside a message, which is never the code;
- no message on success.

**Go pins:**

- framed message accepted and bounded; garbage, oversize or mis-framed channel ignored;
- code taken only from the code channel;
- `ProcessSidecar.Index` still compensates when the failure arrives with a message (b2);
- `TestProcessFailureReportsOnlyABoundaryCode` updated, with arbitrary stderr still rejected.

**Shared golden.** One cross-boundary golden used by both sides (memory `feedback_cross_boundary_golden`).

**Frontend readers.** The reader tests for `getDocumentProgressMessage` and `useIngestionMessages` if their contract
changes (none expected: the text reaches them through existing events).

**Mutation checks and suites:**

- mutation checks on the pins;
- `bash build.sh --test ./internal/visioncanonical/... ./internal/ingestion/...`;
- the sidecar suites per `vision_sidecar/README.md`;
- `vendor_tool.py verify` (no vendored file is expected to change).

**Live.** Re-run the A1 OCR-refusal case on a throwaway dataset. Expect the parsing card's latest event, the
ingestion log dialog and the ingestor log to show `… Internal server error while chunking: OCR_REVIEW_REQUIRED:
automatic language confidence … below 0.700 …`.

## Impact checked

**`codegraph impact`:**

- `runProcess`: 19 symbols. `Call`, `CallIndex`, `CallPlan`, `CallEnrich`; forkrun `Index`/`Plan`/`Canonical`/
  `Enrich`.
- `lastLine`: 7 symbols, plus `TestProcessFailureReportsOnlyABoundaryCode`.
- `FailureCode`: 9 symbols. `ClassifyEnrichment` → `runForkEnrichment`.
- `ProgressRecorder`: 10 symbols. `index`, `run_index_mode`, and three tests.
- `failure_code`: 16 symbols, the five entry modules' `main`.

**Callers:**

- `codegraph callers runForkDocument`: only `defaultRunDocumentTask`; `runTask` was read (`ingestion_service.go:870-946`).
- r1 added `recordTerminalPipelineLog` (`runTask`, `settleMessage`, `handleAndExecute`) and `RecordTerminal`
  (`recordRunTerminal`).

**Serena.** Covers Go only in this repo. r1 cross-checked `FailureCode` references with it.

**Python callbacks.** These are values, traced by reading:

- `canonical_bootstrap.py:458` → `task_context.py:283-289`;
- `canonical_index.py:768`;
- `canonical_bootstrap.py:498-505` (vendored executor);
- `canonical_index.py:812` → `task_executor.py:1631` `run_vision_sidecar`.
