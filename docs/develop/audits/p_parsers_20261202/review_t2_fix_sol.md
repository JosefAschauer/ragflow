# Review: T2 fix for astra F1 (commit 6715c8d1f)

**Verdict: APPROVE WITH CHANGES.** The code is correct. The changes are two wording corrections in deviation 5 of `T2_PINS.md` and an optional extension of the golden. Neither blocks the code.

Reviewer: codex gpt-6.2-sol (profile: default, Codex 0.173.0, read-only sandbox). The lead agent re-checked each claim against the source. `git status` showed the tree unchanged after the Codex run.

## Impact checked

- `codegraph callers pyIn`: `enforceMetadataSchema` (metadata.go:279 for list items, metadata.go:288 for a scalar value).
- `codegraph callers enforceMetadataSchema`: `enforceDeclaredKeys` (metadata.go:194).
- `enforceDeclaredKeys` has one caller, `ReplayMetadata` (CodeGraph, via Codex). `ReplayMetadata` is reached from `runForkDocument` through `replayForkMetadata` (internal/ingestion/service/doc_state.go:120, fork_document.go:282). It runs after the sidecar run succeeds and before the metadata setter. A replay error is logged, and the document completes without the write.
- Readers of the golden are `TestReplayMetadataMatchesTheFork` and `TestReplayKeepsNumberSpelling`. Both skip or count `fork_error` cases, and the first one requires exactly 3.

## Question 1: Does `pyIn` match Python's `in`? Yes.

I read metadata.go:320-347 against metadata_utils.py:584-614.
- **List enum.** Membership uses `pyvalue.Equal`, so `True == 1 == 1.0` holds and `"1" != 1`. A list value is checked item by item, as in the fork's list comprehension. An empty list keeps nothing and does not raise. That matches the fork, where the comprehension is empty and the key is dropped.
- **String enum.** A string item is tested with `strings.Contains`, so `""` is in `"TCM"`. Any other item is an error. That covers None, bools, numbers, lists and dicts, and Python raises TypeError for all of them.
- **Dict enum.** A string item is tested with `*pyvalue.Dict.Has`. Lists and dicts (`[]any`, `[]string`, `*pyvalue.Dict`, `map[string]any`) are errors, matching Python's unhashable-type TypeError. None, bools and numbers return False. That is correct because JSON object keys are always strings, so `True in {"1": ...}` is False.
- **Number or bool enum.** A truthy number or bool is an error, matching Python's TypeError. A falsy enum (`0`, `False`, `""`, `{}`, `[]`, None) never reaches `pyIn`: the code checks `pyTruthy(allowed)` first and falls back to `items.enum`, as the fork's `prop.get("enum") or items.enum` does.

## Question 2: Is the golden generated from the fork? Yes.

- `gen_metadata_writes.py` calls the vendored `enforce_declared_keys` (line 50). The new `except TypeError` branch writes `fork_error` only when the fork itself raises, and it catches no other exception type. The ten F1 cases are inputs only, with no hand-written expectations.
- Codex ran a read-only probe of the vendored functions. It reproduced all ten cases, including the three TypeErrors:
  - int `5` against the str enum `"TCM"`;
  - a list item `["x"]` against the dict enum `{"a":1}` (unhashable);
  - `"x"` against the int enum `5`.

## Findings

### F1: Deviation 5 names the wrong exception and the wrong set of raising cases
- UNIT: T2 U4 documentation (`T2_PINS.md` deviation 5).
- VERDICT: Low. Verified. A regression: the text was added in 6715c8d1f.
- REASON: The note lists "a property that is no dict" among the places where the fork raises TypeError. For a truthy non-dict property such as `5`, the fork raises AttributeError at `prop.get("items")`. A `null` property takes the undeclared-key branch, and the Go replay does the same. "Any value against a number or bool enum" holds only for a truthy enum and a non-empty value: an empty list value raises nothing, and a falsy enum is skipped. In every one of these cases the Go behaviour matches the fork. Only the prose is wrong.
- EVIDENCE: `docs/develop/audits/p_parsers_20261202/T2_PINS.md:339-342`; `vision_sidecar/vendor/common/metadata_utils.py:584-601`; `internal/ingestion/forkrun/metadata.go:250-268`.
- SCOPE: `T2_PINS.md` deviation 5 wording only. Say "raises (TypeError, or AttributeError for a non-dict property)" and add "for a truthy enum and a non-empty value".

### F2: The fresh-answer line reference is off by one
- UNIT: T2 U4 documentation.
- VERDICT: Low. Verified. A regression.
- REASON: The note cites `chunk_post_processor.py:262` for the fresh answer's `enforce_metadata_schema` call, but the call is at line 261. The other citations are accurate:
  - `doc_metadata_service.py:552-566`: `merge_extracted_metadata`, with `enforce_declared_keys` called unguarded at line 565;
  - `chunk_post_processor.py:279`: the merge call, with no handler;
  - `task_handler.py:966-976`: `_run_standard_chunking` re-raises after `abort_doc_chunking_counter`.
- EVIDENCE: `vision_sidecar/vendor/rag/svr/task_executor_refactor/chunk_post_processor.py:261`.
- SCOPE: `T2_PINS.md`, one line number.

### F3 (optional): Several of the questioned input cells have no golden case
- UNIT: T2 U4 pins (`gen_metadata_writes.py` / `metadata_writes_cases.json`).
- VERDICT: Low. Verified. A coverage gap, not a defect: the code is correct for these cells when read against the source.
- REASON: The ten F1 cases do not cover these cells:
  - `""` against a str enum;
  - None or bool against a str enum (TypeError);
  - None or bool against a dict enum (False);
  - a dict item against a dict enum;
  - a truthy bool enum;
  - an empty list value under a raising enum.

  The rule is one pin per cell of input shape by code path. These cells pass on code reading alone, so a later edit to `pyIn` could break them unnoticed.
- EVIDENCE: `vision_sidecar/harness/gen_metadata_writes.py:164-173` (diff of 6715c8d1f); `internal/ingestion/forkrun/metadata.go:320-347`.
- SCOPE: Add the generator cases, regenerate the golden from the fork, and update the `refusals != 3` count in `metadata_test.go`.

## Question 3: Is deviation 5 accurate? Yes, apart from F1 and F2.

- In the fork, a membership TypeError on a stored value escapes `merge_extracted_metadata` and is re-raised by `_run_standard_chunking`. The task progress becomes -1 and the document ends FAIL (task_executor.py:3607, document_service.py:1725, cited by Codex).
- In the lab, the replay error is logged, the setter is skipped and the document ends DONE without the metadata. This is a real, recorded deviation.

## Verified clean
- `pyIn` and the falsy-enum fallback in `enforceMetadataSchema`.
- The generator's `fork_error` capture.
- The test's handling of `fork_error`, including the skip in `TestReplayKeepsNumberSpelling`.
- The fork call chain cited in deviation 5.

## Tests touched
- `internal/ingestion/forkrun/metadata_test.go`: the `fork_error` field and the refusal count of 3.
- `vision_sidecar/testdata/metadata_writes_cases.json`: ten new cases.
- The reviewer did not rerun any tests.
