# Review r1: P1 range-failure enumeration (2026-11-02)

Reviewer: codex gpt-6-astra (profile: default), findings verified and extended in-model.
Scope: `p1_range_failure_enumeration.md` + `p1_producers.md` at 75a115df6. Codex ran read-only; tree unchanged after.

## Impact checked

- CodeGraph initialized. Codex ran `codegraph impact/callers/callees/node` for: `runProcess` (callers `Call`,
  `CallIndex`, `CallPlan`, `CallEnrich`), `lastLine` (+`boundaryCode`, pin `TestProcessFailureReportsOnlyABoundaryCode`),
  `FailureCode` (`ClassifyEnrichment` + tests; Serena refs agree), `ProcessError`, `ProgressRecorder` (`index`),
  `failure_code` (five entry modules), `Runner.Run` (runner.go; caller `runForkDocument`), `recordTerminalPipelineLog`
  (`runTask`, `settleMessage`, `handleAndExecute`), `RecordTerminal` (+`recordRunTerminal`; readers: paginated
  ingestion messages, latest-event projection `document_list.go:281`, `dataset/ingestion.go:152`).
- Python callbacks traced by reading: `canonical_bootstrap.py:458`, `task_context.py:283-289` (partial binds task_id,
  from_page, to_page), `canonical_index.py:768`, `canonical_bootstrap.py:498-505` (`executor` = vendored
  `rag/svr/task_executor.py`), `canonical_index.py:812` -> `task_executor.py:1631 run_vision_sidecar`.
- Read in-model: `forkrun/sidecar.go:230-286`, `fork_document.go:198-240` (`forkProgress`/`progressSink`),
  `forkrun/store.go:51`, `forkrun/enrichment.go:229,262`, `ingestion_task_service.go:1112-1140`, ragflow_p1
  `task_executor.py:259-292`, `task_service.py:500-527`.

## Findings

| # | Sev | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|
| 1 | Medium | p1_producers.md:48, :35-38 | `task_executor.py` marked "neither / not imported", but `canonical_bootstrap.py:498-505` imports it and `canonical_index.py:812` calls `executor.run_vision_sidecar`, which emits `progress(-1)` at `task_executor.py:1716` ("Insert vision point error: {doc_store_result}") and `:1737` ("Vision indexing failed: {e}"). Conversely rows 35-36 (`task_handler.py:417, 996, 1021, 1061, 1077`) are not reached: they sit in `_bind_embedding_model` and `_run_standard_chunking_impl`; index mode uses `TaskHandler` only for `_build_toc` (no negative progress) and `_process_toc_thread` (none). `chunk_service.py:419-492` (row 38, "unclear") are reached in index mode via `insert_chunks` (`canonical_index.py:792`) and interpolate the gateway's doc-store result; `chunk_service.py:161` (row 37) is reached in canonical mode (`build_chunks`). Line 9 of the appendix: `:788` passes the callback to TOC building, not chunking. | Re-mark rows by traced call path; add 1716/1737 and 431/482/492 as I; drop task_handler 417/996/1021/1061/1077 as I; mark 161 C. | VERIFIED |
| 2 | Medium | p1_producers.md:19-31 | Rows marked C for SoMark, Mistral, TCADP, PaddleOCR, OpenDataLoader, audio, picture, resume are not admissible: `canonical.py:160-166` admits only naive/general PDF with `LOCAL_LAYOUT_PARSERS`, or EPUB. `LOCAL_LAYOUT_PARSERS = {"DeepDOC", "Docling"}` (`canonical.py:28`). The §4 "what the message can contain" list inherits these. Gap `p1_producers.md:88` closes on reading: DeepDOC (`deepdoc/parser/pdf_parser.py`) and EPUB (`naive.py:1432-1439` `EpubParser`) have no `callback(-1)` site; their raises reach the chunk_builder catch-all. Admissible canonical producers are only `naive.py:308` ("Docling not found."), `chunk_service.py:161` and `chunk_builder.py:127`. | Re-mark admission-aware; §4 lists only those three + index sites (finding 1). | VERIFIED |
| 3 | Medium | enumeration.md:140, :47-49, :134-136 | "The code still comes from the flag (`parser_failure`)" is false for the vision step: `canonical_index.py:815-817` records -1 then re-raises the original, pinned as `runtime_failure:RuntimeError:…` (`test_canonical_index_vision.py:595-602`); the original can also be a `BoundaryError`/`SideEffectDenied`/missing_dependency. | State message and machine code as independent: code stays `failure_code(error)`; message attaches whenever the recorder holds one. For b2 say how the code travels. | VERIFIED |
| 4 | Medium | enumeration.md:137-138 (b2) | b2's touch list omits that a decoded failure Result must become a non-nil error before `ProcessSidecar.Index` returns: `sidecar.go:238-286` keys gateway refusal/backend annotation, lease-loss and `Compensate` on `callErr`. A nil-error failure Result would skip compensation after partial index writes. | Add this conversion + the refusal/backend/lease/compensation branches to b2; pin "valid failure envelope still compensates". | VERIFIED |
| 5 | Medium | enumeration.md:104-107 | Contract inventory misses `CANONICAL.md:9` ("Failures return nonzero without a success envelope"), `README.md:29` ("failure exits nonzero with empty stdout and a sanitized stderr code") and `README.md:40-46` ("never exception messages, paths…"). b1 (stdout JSON on nonzero exit) and b2 (stdout failure Result) both contradict them; `runProcess` also discards stdout on failure by contract (caller.go:59-61 doc). CANONICAL.md has a `**Result.**` section for index mode (`:170`) but a "Failure codes" section only for enrich (`:429`); canonical mode has neither, so the enumeration must name what text it adds rather than "update" sections. | List these texts per option; name `runProcess` doc comment. | VERIFIED |
| 6 | Medium | enumeration.md:74-78, :145-151 | Re-target to run events is right, but the enumeration lists only the terminal event. An existing per-range event writer exists: `forkProgress.Step` -> `progressSink.OnComponentProgress` (`fork_document.go:208-211`, `runner.go:327`), already emitting `Page(%d~%d): …` per range. Production appends every `set_progress` line to the task log (`task_service.py:500-527`: append + trim 3000 lines), so a failed-range progress event is the closer analogue. Also the "only precedent" claim misses enrichment, which writes the fork's `progress_msg` into the `task.progress_msg` row (`enrich.go:447` `Message: result.ProgressMsg` -> `enrichment.go:460` -> `writeTerminal` `:262`); range ledger rows are `task` rows too (`store.go:51`) and get nothing on failure. | Add the Step channel and the ledger `task.progress_msg` as candidate writers, each with a decision. | VERIFIED |
| 7 | Medium | enumeration.md:83-84 | `parsing-card.tsx:62` does not read `progress_msg`; it calls `getDocumentProgressMessage` = `latest_ingestion_event.message` (`utils.ts:83-85`), so it does show Go terminal text. Dataset log dialog (`hooks.ts:88-100`, `useIngestionMessages`) is a second omitted reader. | Correct the reader list; include latest-event and paginated paths and their tests. | VERIFIED |
| 8 | Low | enumeration.md:147, :163 | 4096-char bound vs terminal storage: `truncateIngestionEventMessage` caps at 4000 runes / 16384 bytes (`ingestion_log_settings.go:20`, `ingestion_task_service.go:1115-1140`, head-preserving). With the `Task failed: fork profile: range a-b: …` prefix a 4096 text is truncated. Bound unit (runes vs bytes) unspecified. | Pick a bound below 4000 minus the prefix, in runes and bytes; or accept truncation explicitly. | VERIFIED |
| 9 | Low | enumeration.md:124-128 (a), :134-136 (b1) | Security/framing gaps: message may contain newlines/control chars; under a line-framed stderr an embedded `canonical: document_stale` line must never be parsed as the code (`ClassifyEnrichment` maps it to abandoned). Exception text can carry gateway/doc-store responses (row 1) and paths (`docling_parser.py:1182`). | Name newline/control-char handling, byte bound, and "code never parsed from message region" in the verification matrix. | VERIFIED (reasoning on cited code) |
| 10 | Low | enumeration.md:27-28, :30-31 | ragflow_p1's catch-all is `rag/svr/task_executor.py:1851`, not `:1832` (vendored is 1832). Prod shape: `set_progress` also appends ` [Canceled]` when canceled and adds `Page(…)` only when `from_page < to_page`; the task row log is appended, not replaced. Path `service/fork_document.go` is `internal/ingestion/service/fork_document.go`. | Fix refs. | VERIFIED |

## Verified clean

- Canonical drop 1: `progress` raises `SideEffectDenied` (a `BaseException`, canonical.py:40) inside chunk_builder's
  `except Exception`, so the OCR error survives only as `__context__`. Correct.
- chunk_builder.py identical to ragflow_p1; message text identical.
- Index text path `raise SideEffectDenied("parser_failure") from error` (:804), `recorder.check()` at :795/:818/:826.
- Go chain: `runProcess` -> `ProcessError{Code}` -> `canonical: %w` -> `fork profile: range %d-%d: %w` -> `runTask`
  `Task failed: %v` -> `RecordTerminal`. Upstream never writes document `progress_msg` (ingestion_service.go:952-955).
- L22 text (`go_lab_rebase_prompt.md:1030-1031`) and pin at caller_test.go:230 as cited.
- `forkquery/worker` grammar is separate.

## Tests touched

None. Enumeration review; no code, no tests run, no builds.

## Verdict

SHIP WITH FIXES. Fix 1-7 before the design. `p1_producers.md` needs a targeted re-sweep of reach marks (findings 1-2 flip marks both ways; its own Impact-checked line says CodeGraph was not used), limited to the admitted paths: canonical chunk path (DeepDOC/Docling PDF, EPUB) and index mode (`embed_chunks`, `insert_chunks`, `run_vision_sidecar`, TOC). The rest of the table can be dropped as unreachable rather than re-traced.
