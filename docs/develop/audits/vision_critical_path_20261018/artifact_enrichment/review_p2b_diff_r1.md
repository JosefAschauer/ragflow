# P2b diff review r1 (44bd5ea15..7055cd01c) -- in progress

## Impact checked (codegraph callers + grep for executor.X / thread_pool_exec)
- _load_region_vision_units: build_vision_points:1408 + tests (907, 938, P10a, P10b). No runtime caller elsewhere (grep).
- build_vision_points: run_vision_sidecar:1737 + 6 vendored tests + inv208 _build + lab C15 harness (positional, 6 args).
- run_vision_sidecar: do_handle_task:3379, task_handler:1050 (both ignore return), lab canonical_index:816 (executor.X, grep).
- vision_sidecar_required: do_handle_task:3339, task_handler:1042, canonical_index:439 (executor.X), merge_vision_indexes_parser_config:1136.
- merge_vision_indexes_parser_config: build_chunks:1861 (after merge_ocr copy), run_chunking chunk_builder:99 (after merge_ocr copy).
- merge_ocr_parser_config_from_kb always returns dict(...) copy (ocr_config.py:126) -> task["parser_config"] never written.
- serialize_index_result: canonical.run_index_mode:451 only runtime writer; tests.
- validateIndexResult: CallIndex index.go:202 only (distinct = len(chunkIDs(request.Chunks))). Python chunk_count = len({c["id"]}) -> same quantity.
- regionSkipReport: Runner.Run:346 only.
- epub_vision_indexes readers: naive.chunk:1278 only. No parser_config key iteration/dumps/hash in vendor (grep .items/.keys/json.dumps/str()/sorted/**parser_config). table.py:600 persists only field_map/table_column_names. Recordings parser_config_after_merge: legacy+refactored both carry key; lab NullRecordingContext.

## Findings (incremental)
F1 Medium VERIFIED canonical_index.py:818-819 -- (d) lab re-emits "Vision indexing failed: {error}" after the fork's count-bearing -1 text; record_failure_message (canonical.py:313-325) keeps the LAST message, so encode/insert failure after a skip loses the count in fork-failure.v1. Contradicts design P10f (lab half). No pin covers the lab wrapper. Fix: `if not recorder.failed:` guard before the re-emit (recorder.failed is False on entry: recorder.check() ran after insert; every Exception inside run_vision_sidecar's try already emitted -1); add a P2bLabTests pin: encode failure after one zero-length object -> failure text contains "1 of 2 region images skipped". Cancellation sub-case: unreachable in lab (has_canceled = lambda: False, canonical_bootstrap.py:504); fork keeps the positive message in progress_msg.
F2 Low VERIFIED task_executor.py:893-929 -- report/WARNING published only after the loop; an exception escaping a later iteration (lab: SideEffectDenied on a missing object after a zero-length one; fork: e.g. positions[0][0] IndexError) drops earlier skips from report and failure text. Design 3b says filled in place. Fix: update report counters inside the `if image is None` branch.
Notes: I created vision_sidecar/vendor/ragflow_deps/nltk_data in the worktree by a host pytest attempt (vendored conftest); removed it; vendor verify true again.
Mutants (mine): Go P10d-val inequality dropped -> RED (4 cases); lab P10c report replaced by constant zeros -> RED.
Mutants (mine, cont.): P8f attach-before-OCR-merge at legacy site -> RED (2 failed, 1 passed; {} case as logged); P10f handler prefix dropped -> RED (2 failed).
Manifest: fork_sha256 of task_executor/chunk_builder/task_handler/test_task_executor == base bytes == ragflow_p1 @ source_head 9b5b7478 (read-only); LAB_CHANGES has all 6 vendored files; L1 bullet matches.
Codex (gpt-6-astra, default profile): SHIP WITH FIXES; its #1 == F1, its #2 == F2 (I downgrade to Low); its cancellation sub-point killed (lab never cancels).
Verdict: SHIP WITH FIXES.
