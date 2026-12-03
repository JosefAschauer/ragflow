# P-PARSERS T2 code review (gpt-6-astra, one narrow pass)

Reviewer: codex gpt-6-astra (profile: default), Codex app 0.173.0, `-s read-only`. The lead's reviewer agent then checked each answer below against the code.
Scope: `git diff 968ca2f75..HEAD` (18 commits, `p-parsers/t2`, HEAD d15da8cdd), questions 1 to 4 of the brief only.

## Verdict: APPROVE WITH CHANGES

Codex (astra) found no defect and returned APPROVE. Checking against the code found one Low finding, F1: a gap in deviation 5's premise. Otherwise the four answers below hold. Two notes follow; neither is a regression, and both are settled by the design.

## Impact checked

| Symbol | Tool | Callers / writers / readers |
|---|---|---|
| `ReplayMetadata` | codex: `codegraph impact/callers`. Reviewer: `codegraph callers` returned "not found" (the index lags HEAD), then a literal grep | one caller, `service/doc_state.go:120` `replayForkMetadata`. Its only caller is `service/fork_document.go:282`, after `runner.Run` returns. Input `Output.MetadataWrites` is appended only at `runner.go:507`, after a range's index and `CompleteRange` succeed |
| `enforceDeclaredKeys` | codegraph (codex); grep | `ReplayMetadata` only (`metadata.go:158`) |
| `pyEqual` / `pyStr` | codegraph (codex) | `pyIn` -> `enforceMetadataSchema`; `splitCombinedValues` dedupe |
| `admitModels` | `codegraph callers` (0: callback/index miss); grep | `runner.go:377` (run, before the purge at :406), `admit.go:332` (API admission), `enrich.go:134`, `visualgraph.go:115` |
| `ValidateRequest` | `codegraph callers` | `visioncanonical/caller.go:57` `Call`; test `source_name_test.go:61` |
| `ModelEndpoint` | `codegraph callers` (lists only the two route callers); grep | `forkquery/route/models.go:159` `buildConfig`, `route.go:910` `EndpointAllowed`, `forkrun/chatmodel.go:544,549` `ChatEndpoint` (every chat-shaped slot of `admitModels`), `abstain.go:136` |
| `AbstainModelEndpoint` | `codegraph callers` (0); grep | `forkeval/abstain/command.go:419`, `abstain.go:275` |

## Answers to the four questions

1. **Metadata write contract: equivalent.**
   - The rule per writer matches the fork. Outline: `update_metadata_to(meta, stored)` (chunk_builder.py:153-154). Extracted: `enforce_declared_keys` (doc_metadata_service.py:565). Built-in: `update_metadata_to(stored, meta)` (chunk_post_processor.py:306). The fork's `update_document_metadata` splits values after every write, and so does the replay.
   - The capture returns `{}` for every read (canonical.py `MetadataView`), so each recorded `meta` is the writer's fresh input.
   - The extracted `fresh` has already been filtered by the fork's schema (cpp.py:255-264) when it is recorded.
   - `enforceMetadataSchema` follows `metadata_utils.py` on four points: null property, `additionalProperties` (`is not False`), `enum or items.enum`, and list subset. The exception is F1.
   - `utility.UpdateMetadataTo` is pre-existing and not in this diff. It matches the rest of `update_metadata_to` (metadata_utils.py:375-450): an all-str list is deduped and extended, a structured list or dict is set only if absent, and a scalar replaces. A `*pyvalue.Dict` value takes the structured branch, as a Python dict does.
   - `pyvalue.Equal` treats bool as an int, and float-to-int comparison is exact over big ints. `pyvalue.Lower` maps U+0130 to "i" plus U+0307. Both are pre-existing.
   - Number and dict handling stays within the registered limits RC-395, RC-397 and RC-398 (design M14).
   - A failed range adds no writes: `canonical()` returns an error before the append. A replay error writes nothing (`doc_state.go:120-123`). Design line 553 settles "a failed run writes nothing".
2. **Request and verdict wire: consistent.**
   - Go `requestFields` (validate.go:175) and Python `read_request` `fields(...)` (canonical.py:150) list the same nine keys, both exact.
   - The slot fields match: Go `slotModelRequired`/`slotModelOptional` (validate.go:197-198) equal Python `CHAT_MODEL_FIELDS`/`CHAT_MODEL_OPTIONAL` (canonical_index.py:54-56).
   - `llm_extras` is computed by the same function on the same configs: the plan's `extras_verdict` (canonical_plan.py:494) and the parse's `read_chat_slot` (canonical_index.py:747). Go passes the same `parserConfig`/`kbParserConfig` to `planRequest` and `forkTask`, and both `llm_id`s are `in.Defaults.LLMID` (runner.go:1067, 1089).
   - The plan reader decodes with `DisallowUnknownFields` behind `planEnvelope`.
   - Go uses the verdict's `chat_llm_id` as its only source (`runner.go:379`, `admit.go:334`). Python computes it as `parser_config.get("llm_id") or llm_id`, which matches `task_handler.py:995` (`TaskContext.parser_config` is `raw_task["parser_config"]`, task_context.py:349-351).
   - Index mode (d73570eac) now overwrites `request["task"]["llm_id"]` in place before it builds the `TaskContext`, as `task_handler.py:996` does.
3. **Admission before the purge: holds.**
   - `admitModels` resolves the TOC and extras chat models with `needs.chatLLMID` and fails with "fork profile: (extras) chat model ..." before the ledger read and purge (`runner.go:377` vs `:395-409`).
   - In cloud mode `runOnlyChecks` requires the chat key for `TOC || LLMExtras` (`runner.go:653`).
   - `enrich.go:134` and `visualgraph.go:115` never set `toc` or `extras`, so dropping `llmID` changes nothing for them. `admit.go:332` returns the error text as the document's refusal reason.
4. **`ModelEndpoint` matches CPython 3.13 `urlsplit`.**
   - It follows `urlsplit` step by step (lstrip C0/space, removing `\t\r\n`, scheme chars, `_splitnetloc`, the bracket checks, `_checknetloc` NFKC, `_hostinfo`, the `port` property and the 4300-digit `int` limit).
   - On top of that it applies the sidecar's `_model_endpoint` rules: `fullmatch [A-Za-z0-9.-]{1,253}`, and `port or 443/80`.
   - Non-ASCII lowering (Kelvin sign) is in the golden.
   - `enrichmentRulesVersion` 3 -> 4 is the only change in `enrich_failure.go`. It re-arms coded failures under the stricter endpoint rule, which is correct.

## Findings

- F1. UNIT U4 (replay, deviation 5). Severity Low. VERDICT fix or narrow the deviation. Regression from this diff (new code). VERIFIED.
  - REASON: `enforceMetadataSchema` returns an error when an `enum` (or `items.enum`) is truthy but not a list (`metadata.go:272-275`). The fork's `enforce_metadata_schema` does not raise there. Python's `value in allowed` is a substring test on a `str` enum and a key test on a `dict` enum, so the fork filters and writes. The fork's own `generate_metadata` has already applied the same test to `fresh` (cpp.py:255-264).
  - Failure scenario: a dataset's metadata config (list form) or raw JSON schema carries `"enum": "TCM"`. `turn2jsonschema` passes it through (metadata_utils.py:517-518, 465-466; a raw schema is returned verbatim at :507-508). The parse succeeds in the sidecar. `ReplayMetadata` then errors, `replayForkMetadata` writes nothing, and `fork_document.go:282-284` only logs a warning. The document ends DONE without its outline, built-in fields and extracted metadata. The fork writes all three.
  - Deviation 5 in T2_PINS.md says "where the fork's functions would raise". That premise holds for a property that is not a dict, and for a non-str item tested against a str enum. It does not hold for a str or dict enum with a str value.
  - EVIDENCE: `internal/ingestion/forkrun/metadata.go:261-275`; `vision_sidecar/vendor/common/metadata_utils.py:596-614` (`allowed = prop.get("enum") or ...`; `item in allowed`; `value in allowed`).
  - SCOPE: `enforceMetadataSchema` / `pyIn` in `metadata.go` (one option: Python `in` over a `str` enum as a substring test and over a `*pyvalue.Dict` enum as a key test; raise only where Python raises), plus a `metadata_writes_cases.json` cell. The alternative is to record the narrower premise in deviation 5 and register it.

## Notes (not defects; settled; not regressions)

- N1. UNIT U4. VERDICT note. REASON: a replay error (deviation 5: a schema property or enum the fork would raise on) is only logged (`fork_document.go:282-284`); the document ends DONE with its metadata unchanged. EVIDENCE: design §5 U4 row ("A write error is logged and the run's counts are still applied"); T2_PINS.md deviations. SCOPE: none. Settled by the design.
- N2. UNIT runner (pre-existing). VERDICT note. REASON: the document's lifecycle and count reset and its lease writes happen before admission, so "nothing written before the verdict" covers fork output (purge, ledger, objects, metadata), not the document row. EVIDENCE: `internal/service/ingestion_task_service.go:330` `resetDocumentForRun` (run start, before `runner.Run`); `runner.go:362-409`. SCOPE: none. Pre-existing T1 behaviour.

## Gap

The reviewer's own `codegraph callers ReplayMetadata` call returned "not found": the worktree index lags HEAD. Codex ran `codegraph impact/callers/callees` on all eight symbols (transcript lines 115-129, 460-474, 707-715) without noting the lag. Callers were confirmed by a literal grep. Run `codegraph sync` (or `init`) on the worktree before the next review.
