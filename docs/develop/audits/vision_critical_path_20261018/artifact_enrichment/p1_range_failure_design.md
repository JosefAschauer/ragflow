# P1 design: a range failure carries the fork's message (2026-11-02)

Input: `p1_range_failure_enumeration.md` (codex r1 fixes applied, `f5c47deb0`). Design reviewed by codex r1
(gpt-6-astra, SHIP WITH FIXES, #1–#8 verified by the main agent against the code; `review_p1_design_r1.md`), all
applied below. This design picks option **(b1)**:
exit ≠ 0, the code on stderr as today, and the fork's message in a framed failure document on stdout.

## Hard facts (verified this session)

**Environment**

- `vision_sidecar/` is bind-mounted live into the lab app containers. Implement in a new worktree
  `/home/jo/rf/ragflow_go-p1msg` + `codegraph init`, not `isolation: worktree`.
- No host pytest over `vision_sidecar/`; named test files only, `python3 -B`.

**How the sidecar handles fds**

- `canonical.py` `main` (`:436-470`) dups fd 1 and fd 2 aside first, then points both at `/dev/null` for all fork
  work. Only `main` writes to the saved fds: the result on success, the line `canonical: <code>` on failure.
- So stdout carries nothing but what `main` writes. Fork logs and native output cannot reach it.

**How Go reads a failed processor**

- `runProcess` (`caller.go:62-104`) bounds stdout by `maxResult` and stderr by `maxStderr`, and discards stdout on
  failure.
- The code is accepted only through `boundaryCode`.

**Precedent and limits**

- Enrich mode's `progress_msg` is bounded fail-closed (`canonical_enrich.py:771`; Go `enrich.go:120`, `:210`, 4096
  runes). The precedent is to refuse an oversize message, never to cut it silently.
- The terminal-event writer keeps the start of the text, cut at 4000 runes / 16384 bytes (`ingestion_log_settings.go:20`).

## Decisions

### D1. Channel: a framed failure document on stdout, written only by `main` (option b1)

On a failed canonical or index run that recorded a negative-progress message, `main` first writes the stderr code
line as today. Then, in its own `try/except` that swallows any error, it writes one JSON object to the saved stdout
fd (r1 #2: a failing document write can never cost the code; Go reads both streams only after exit, so the order
does not matter to Go):

```
{"schema":"fork-failure.v1","progress_msg":"<text>"}
```

- It is `json.dumps` with the default `ensure_ascii=True`: ASCII only, with newlines, control characters and lone
  surrogates escaped.
- Nothing else is written to stdout on failure. With no recorded message, stdout stays empty, as today.
- **A failure while writing the result.** `stream.write` raising midway (`canonical.py:462-463`) leaves a partial
  result on stdout. `main` writes the document only when no result byte was written, so in that case stdout holds
  only the partial result; Go's strict decode then drops the message.
- **One holder.** The holder lives in the `canonical` module, which is the single instance through the
  `sys.modules["canonical"]` alias (`:476-477`), so `canonical_index` records into the same object `main` reads. A
  pin covers it (P5).

Why not (a): (a) would put fork text into the stderr line, the one channel L22 keeps code-only.

Why not (b2): (b2) would turn a failure into exit 0. That needs a second failure path in `Call`/`CallIndex` and a
forced non-nil error before `sidecar.go:238-286` (r1 F4), against CANONICAL.md:9.

What (b1) keeps:

- exit ≠ 0, and the code only from stderr;
- every Go branch that keys on a non-nil error, with no change.

### D2. What is recorded: the fork's last negative-progress `msg`, verbatim

- **Canonical mode.** `canonical.py` `progress` stores `msg` in a module-level holder (`FAILURE_MESSAGE`), then raises
  `SideEffectDenied("parser_failure")` as today. The first negative call is the last one, because it raises.
- **Index mode.** `ProgressRecorder.progress` also stores `msg` in that holder, keeping the latest under its lock,
  and still records `failed`.
  - The vision step's chain (`task_executor.py:1716` → `:1737` → `canonical_index.py:816`) wraps each message in the
    next, so the last message contains the earlier ones. This matches enrich mode's "the fork's last progress text".
- **No formatting.** The text is exactly what fork code passed. `[ERROR]`, `Page(…)` and the timestamp come from
  `set_progress` in production, and here from the range and the event (D5).
- **Type.** A non-`str` `msg` is recorded as `str(msg)`. `None` or empty records nothing.
- **`record_failure_message` is total (r1 #7).** It wraps `str()` and the cut in `try/except Exception`; on any error
  it records nothing. So recording can never replace `parser_failure` with a `runtime_failure` code.
- **Lone surrogates (r1 #4).** Python escapes them (`\ud800`). Go's `inspectJSON` (`validUnicodeEscapes`,
  `json.go:33-60`) refuses a lone surrogate escape, so that message is dropped and the code kept (implementation
  finding, accepted 2026-11-02: stricter than U+FFFD and no second decoder for one field). A valid pair decodes.
  The pins check the wire bytes and the Go output separately.
- **Scope.** Plan, enrich, admit, query, answer and validate modes write no failure document. Plan has no -1 path,
  enrich keeps its own Result field, and the others are separate processes.

### D3. Code and message are independent (r1 F3, F9)

- The code stays `failure_code(error)`: `parser_failure` on the text path, the original exception's code on the
  vision step.
- Go reads the code only from the last stderr line (`lastLine`/`boundaryCode`, unchanged). It reads the message only
  from stdout. Neither channel is ever parsed for the other's content, so a message containing
  `canonical: document_stale` stays text.

### D4. Bound: 2000 characters, cut in Python with a marker, validated fail-closed in Go

**Python.** If the message is longer than 2000 code points, keep the first 1999 and add `…`.

- This is a stated cut of a diagnostic text at its source, not a transport truncation. The CANONICAL.md wording is
  amended to say so for this field (D6).
- 2000 code points is at most 8000 UTF-8 bytes. The ASCII-escaped JSON is at most about 12 bytes per code point
  (a surrogate pair `\udxxx\udxxx` for a 4-byte character). So the document stays under 24 KiB, inside `maxResult`.

**Go.** `runProcess` reads the document only on a failure with a matched code. It accepts it only if all of these hold:

- stdout is at most 32 KiB;
- the JSON decodes strictly through the package's existing helpers (r1 #3): `inspectJSON` (`json.go:13`: valid
  UTF-8, valid JSON, valid escapes, no duplicate key), then `exactKeys(data, "schema", "progress_msg")`
  (`enrich.go:106`), with an exact-case check of both keys, because `encoding/json` matches keys
  case-insensitively. The schema must be `"fork-failure.v1"` and there must be no trailing data;
- `progress_msg` is a string of 1 to 2000 runes and at most 8000 bytes after decoding.

Anything else drops the message and keeps the code: fail-closed on the message, never on the code.

**Fit with the event writer (r1 #5).** "Task failed: fork profile: range N-M: " + 2000 runes + ": canonical:
canonical transport: processor failed: <code>" stays well under 4000 runes / 16384 bytes. Compensation errors
joined after it (`forkindex/state.go:255-262`, `sidecar.go:284`, one per failed object delete) can push the text
past the limit. The writer keeps the start, so the message and the code always survive and only the cleanup tail
can be cut.

### D5. Go surface: `ProcessError.Message` and the range wrap; terminal event and log only

- `ProcessError` gains `Message string`. `Error()` keeps its current text, so every other consumer stays unchanged.
- `visioncanonical.FailureMessage(err) string`, by `errors.As`, is the message reader, next to `FailureCode`.
- `forkrun/runner.go:321-333`, **both** range-error branches (`:323` canonical, `:331` index): when
  `FailureMessage(err) != ""`, the range error becomes `fork profile: range %d-%d: <message>: %w` (pages as in the
  current text). Otherwise it is unchanged. The full chain is `fork profile: range 12-24: <message>: canonical:
  canonical transport: processor failed: parser_failure`, or `…: index: …` (inner prefixes `runner.go:370`, `:592`;
  r1 #1).
- **Lease loss.** `leaseError` (`sidecar.go:470-475`) re-wraps with `%v`, so the `ProcessError` is not reachable and
  no message is attached. That is correct: the task is left for redelivery, and the next run reports its own
  failure.

The text then reaches the existing writers unchanged:

- `common.Error("Task %s failed", err)`;
- `recordTerminalPipelineLog(…, "Task failed: %v")`;
- the terminal event, which is the `latest_ingestion_event` shown on the parsing card and the ingestion log dialog.

**Writers not chosen** (§1 table):

- **Per-range progress event.** It would duplicate the terminal event's text one row earlier.
- **Range ledger row.** `entity.Task` ledger rows are bookkeeping that no user-facing reader shows.
- **`progress_msg` column.** Upstream never writes it.

**Annotations.** `sidecar.go:238-286` annotations ("after gateway refusal", "after gateway backend failure") wrap
`callErr` with `%w`, so `FailureMessage` still finds the `ProcessError` through them. The wrap in the runner happens
outside them.

### D6. Contract, invariant and docs, all in the implementing commit

- `vision_sidecar/CANONICAL.md`: in the transport paragraph (`:9`), replace "Failures return nonzero without a
  success envelope" with "Failures return nonzero without a success envelope; a canonical or index failure may
  write one `fork-failure.v1` document (the fork's last negative-progress text, at most 2000 characters, cut at the
  source with `…`)".
  - In the same paragraph, amend "Input/output/resource limits are explicit fail-closed limits, never truncation" so
    that it exempts only this field's marked source cut (r1 #6).
  - Add a short "Failure document" paragraph under the canonical and index sections.
- `vision_sidecar/README.md:29` and `:40-46`: stdout on failure is empty or the failure document. The stderr code
  rule is unchanged ("never exception messages" stays true for stderr). The failure document carries fork progress
  text, which can include exception text, as production shows it.
- `caller.go:59-61` `runProcess` doc comment, `ProcessError` doc, the `boundaryCode` comment (unchanged content
  rule, plus a pointer to the document).
- `canonical.py:372` docstring: unchanged for codes, plus one line naming the separate document.
- **L22** (`go_lab_rebase_prompt.md:1030-1031`): "A failed sidecar reports its boundary code from stderr only
  (`canonical.py` `failure_code`), never other stderr output (`TestProcessFailureReportsOnlyABoundaryCode`). A
  canonical or index failure may add the fork's last negative-progress text through a strict `fork-failure.v1`
  stdout document (≤ 2000 runes); Go carries it into the range error and never reads a code from it
  (`TestFailureDocument…`). Cancellation is re-checked after result validation." The last sentence is the existing
  clause at `:1031`, kept (r1 #6).

## Change list (implementer)

**Python** (`vision_sidecar/`, no vendored file):

- `canonical.py`: the `FAILURE_MESSAGE` holder plus `record_failure_message(msg)` (cut rule D4); `progress` records
  before raising; `main` writes the document on failure when a message was recorded.
- `canonical_index.py`: `ProgressRecorder.progress` records through `record_failure_message`.

**Go:**

- `internal/visioncanonical/caller.go`: `ProcessError.Message`, `FailureMessage`, and the strict `failureDocument`
  decode in `runProcess`.
- `internal/ingestion/forkrun/runner.go`: the wrap (D5).

**Tests, contract and invariant:** the pins below, the shared golden, the D6 texts, and L22.

## Pins (one per input shape × code path)

### Python (named files: `test_canonical.py`, `test_canonical_index_vision.py`, `test_canonical_index_toc.py`)

| # | Shape | Path | Expect |
|---|---|---|---|
| P1 | chunk raises an OCR refusal (`OcrLanguageReviewRequired`) | canonical | document `progress_msg` = `Internal server error while chunking: OCR_REVIEW_REQUIRED: …`; stderr `canonical: parser_failure` |
| P2 | `naive.py:308` style callback(-1, fixed) then return | canonical | message = that text; code `parser_failure` |
| P3 | success | canonical and index | stdout is the result only; no failure document |
| P4 | failure without any negative progress (e.g. `unsupported_parser`) | canonical | stdout empty; code unchanged |
| P5 | insert path: progress(-1, error_message) then raise | index text | message = error_message; code `parser_failure` |
| P6 | progress(-1) then return normally (check) | index text | message recorded; code `parser_failure` |
| P7 | vision raises `RuntimeError("render failed")` | index vision | message `Vision indexing failed: render failed`; code `runtime_failure:RuntimeError:…` (existing pin kept) |
| P8 | two negative messages | index | the last one wins |
| P9 | message of 2001 / 2000 code points, and a 4-byte character at the cut | either | cut to 1999 + `…` / unchanged; valid JSON |
| P10 | message with `\n`, `\r`, `\x00`, a lone surrogate, and an embedded line `canonical: document_stale` | either | ASCII JSON; stderr code still `parser_failure` |
| P11 | the result write fails part-way | `main` | no document written after a partial result |
| P12 | `python3 -B canonical.py` subprocess, index request whose fork reports -1 (pattern of `test_canonical.py:390`) | index via `main` | stdout is the document: single holder through `sys.modules["canonical"]` |
| P13 | `msg` whose `str()` raises | either | nothing recorded; code `parser_failure` |
| P14 | the document write raises | `main` | stderr code line still written; exit 1 |

### Go (`internal/visioncanonical`, `internal/ingestion/forkrun`)

| # | Shape | Expect |
|---|---|---|
| G1 | exit 1, stdout = valid document, stderr code | `ProcessError{Code, Message}` |
| G2 | valid document, but stderr has no matching code | bare `ErrProcess`, no message |
| G3 | stdout: extra key / wrong schema / trailing data / two objects / not JSON / > 32 KiB / message > 2000 runes / > 8000 bytes / empty string / non-string / duplicate key / case-variant key (`Progress_Msg`) | code kept, message "" |
| G3b | lone-surrogate escape in the document (high, low) / a valid pair | message "" and code kept / pair decoded |
| G10 | the document on stderr, stdout empty (`runProcess` level) | code from the last line if it matches; message "" |
| G11 | valid document plus timeout / parent cancel / stdout or stderr over the limit | `ctx.Err()` / `ErrLimit`; no message |
| G12 | message-bearing failure plus failed compensation deletes (`errors.Join`) | terminal text starts with the range, message and code; `FailureMessage` still found |
| G4 | a message containing `canonical: document_stale` | `FailureCode` = stderr code; `ClassifyEnrichment` path unchanged |
| G5 | success with stdout result | unchanged (existing pins) |
| G6a | `Runner.Run`, canonical range failure with a message | `fork profile: range 12-24: <msg>: canonical: canonical transport: processor failed: parser_failure`; `errors.Is(err, ErrProcess)`, `FailureCode`, `FailureMessage` |
| G6b | `Runner.Run`, index range failure with a message | the same with `index: `; same three checks |
| G7 | runner range failure without a message | today's text exactly |
| G8 | `ProcessSidecar.Index` with a message-bearing failure | refusal/backend annotation and `Compensate` as today (existing compensation pin, now with a message) |
| G9 | `TestProcessFailureReportsOnlyABoundaryCode` | unchanged cases still pass; arbitrary stderr still never reaches `Code` or `Message` |

### Shared golden

`vision_sidecar/testdata/fork_failure_document.json`, used by P9/P10 and G1/G3: a list of
`{message_code_points, document_bytes, go_message}` cases, read by both sides (memory `feedback_cross_boundary_golden`).
`message_code_points` is a list of integers, so lone surrogates and control characters are stored losslessly
(r1 #4). `document_bytes` is the exact ASCII wire text; `go_message` is Go's decoded result (`""` for a lone
surrogate).

### Mutation checks

Each must turn its pin red:

- skip the record in `progress` → P1/P2;
- record the first message instead of the last → P8;
- drop the cut → P9;
- `ensure_ascii=False` → P10;
- read the code from the document → G4;
- accept unknown keys → G3;
- do not wrap in the canonical branch → G6a; do not wrap in the index branch → G6b (separately);
- write the document before the code line, without its own `try` → P14;
- decode with plain `json.Unmarshal` (no `inspectJSON`) → the G3 duplicate-key cell;
- read the document even when no code matched → G2/G10.

## Verification

- `bash build.sh --test ./internal/visioncanonical/... ./internal/ingestion/...`.
- The sidecar steps, exactly as in `vision_sidecar/README.md` ("Offline boundary checks", "Lab-runtime test suite"):
  host pytest on the named files, `pyright --project vision_sidecar/pyrightconfig.lab.json`, the full unittest suite
  in the lab image, and `vendor_tool.py verify`, which is expected clean because no vendored file changes.
- After the build, the binary's `--help` for `--ingestor`.
- Live, after the operator's deploy window:
  - re-run the A1 OCR case on a throwaway Docling/0 dataset: stux pages 13-24, OCR auto;
  - expect the parsing card's latest event and the ingestor log to show `Task failed: fork profile: range 12-24:
    Internal server error while chunking: OCR_REVIEW_REQUIRED: automatic language confidence 0.31… below 0.700…:
    canonical: canonical transport: processor failed: parser_failure`;
  - delete the throwaway;
  - log scan `byte drift|traceback|panic`.

## Impact checked

From the enumeration (codex r1 re-ran it):

- `runProcess`: 19 symbols. `lastLine`: 7. `FailureCode`: 9. `ProgressRecorder`: 10. `failure_code`: 16.
- `recordTerminalPipelineLog` callers: `runTask`, `settleMessage`, `handleAndExecute`.

Who this change reaches:

- **New `ProcessError.Message`.** Read only by `FailureMessage`, whose one caller is `runner.go`. `Error()` does not
  change, so no other reader sees a difference.
- **New stdout-on-failure.** It reaches `runProcess`'s four callers (`Call`, `CallIndex`, `CallPlan`, `CallEnrich`)
  only as a field on the existing error. Plan and enrich processes never write a document.
- **No new guard can fail a write.** A bad document only drops the message.

## Risks

- **Tenant-visible text.** Exception text, paths, and Docling or doc-store response text become visible to the
  tenant, as in production. This is accepted for parity. No stderr content is ever forwarded.
- **The cut.** It loses the tail of very long doc-store errors. 2000 characters keeps the start, which names the
  failing stage.
