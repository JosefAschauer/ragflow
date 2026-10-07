# Gate T slice T-b notes: the TOC step in index mode, gateway admission, result and counts, lifecycle (2026-10-07)

Not committed. Plan: `gate_t_plan_v3.md` (v3 to v3.3 supersede earlier text); review findings 1-3, 5-8, 12, 17, 20, 23, 24,
28-32, 34, 38, 39, 42 of `review_gate_t_plan_v1.md`; `toc_map.md` (+ Corrections); `slice_ta_notes.md` and
`review_slice_ta.md`; rebase prompt L3, L14, L16, L19, L22, L24-L27 (new: L28). No LLM, cloud or Jina call; no lab
ingestion; `vision_sidecar/vendor` untouched; production untouched.

## Outcome

- The plan admits TOC: no `toc` refusal; ranges are exactly the re-vendored `queue_tasks`' (pinned for no `pages`, one
  entry, several, overlapping, past the end); `general` + `toc_extraction` gets the fork's page size and `toc: false`.
- Index mode runs the fork's own `TaskHandler._build_toc` after embedding on the same `chunks` list the text insert
  mutates, awaits it after the text insert and the vision step through `_process_toc_thread`, and inserts the returned
  chunk with the vendored `PostProcessor.insert_toc_chunk` (checkpoint append and `credit_task_chunks` adapters from A1).
  `install_chat_resolver` (T-a) is called by `index()`; `task_handler` and `post_processor` load with the other fork modules.
- The gateway keeps the admitted payload and vectors of the one source row (sorted-last by `(page_num_int[0], top_int[0])`,
  ported), and admits one distinct id-verified TOC point per attempt.
- The result carries `toc {id, chunk_num, token_num}` beside `credit`; Go checks `toc.id` against the admitted point and adds
  +1 chunk, 0 tokens per range that has one; redelivery neither doubles nor loses it.
- Purge, rerun and delete cover the TOC point; the status toggle leaves it at 1 after disable and enable (F-T-1, mirrored).
- Docs: rebase prompt L28 (+ amendments to L14, L16, L19, L25), `CANONICAL.md`, fork defects F-T-1, F-T-2, F-T-3.

## Decisions

1. **`index()` structure.** A first try block (embed, thread start, create_idx, text insert, `recorder.check`) keeps the text
   path's `parser_failure` mapping; a second block (vision, `_process_toc_thread`, `insert_toc_chunk`, `recorder.check`)
   cancels the wrapper task on any `BaseException`. The cancel only abandons the asyncio wrapper: the thread itself cannot be
   stopped, and `asyncio.run` joins the default executor, so a failed insert ends only when the outstanding chat call
   returns (finding 18; pinned with a 3 s delayed batch). The fork's handler always constructs `TaskHandler(ctx)` and
   awaits `_process_toc_thread(None)` for a range without TOC; index mode does the same (event `toc-await` in the stub tests). `TocFlowTests.test_the_toc_step_follows_the_forks_order` is a timing assertion by design: the stub insert yields 5 x 10 ms so the thread can start before the insert returns.
2. **Predicate in index mode.** `ctx.parser_id.lower() == "naive" and ctx.parser_config.get("toc_extraction", False)` is the
   fork's expression, evaluated again on the real `TaskContext`; the boundary check (T-a, `toc_inputs`) already ties the
   presence of `chat_model_config` to the same predicate on the raw task.
3. **Result `toc`.** `{id, chunk_num, token_num}` is built from the `CreditLedger` totals only when `insert_toc_chunk`
   returned True; `credit` keeps reporting the totals; both are validated together on each side (Python
   `serialize_index_result`: `toc` only with a chat model, exact keys, non-negative ints, `credit == {"toc": same totals}`;
   Go `validateTOC`: 16-hex id, exactly 1 and 0, `credit` the same, neither without the other). A `False` return without a
   recorded failure (the fork ignores it) gives no `toc` and a successful range; a recorded negative progress of the TOC
   insert fails the range (`recorder.check()`; fail-closed, see deviation 3).
4. **Gateway source row.** `Chunk` gained `TOCPage`/`TOCTop` (exact rationals from `RatString`, set by `ChunkFromRow` from the
   canonical row via the vendored Python grammar port `pyJSONLoads`) and `TOCKeyBad` (`empty_list`, `unsupported`). Missing key
   is 0; a list gives its first entry; bool is 0/1; an empty list is the fork's `IndexError` (no source, no TOC point); `null`,
   strings, objects and nested lists are unorderable here (the fork may sort strings: recorded deviation, fail-closed). The
   source is the maximum key, the last of equal keys in canonical order (stable sort, `docs[-1]`). Pinned against 25
   fork-computed cases (`testdata/toc_cases.json`).
5. **Admitted copies.** The gateway keeps the distinct admitted upsert points of the source id (bound 16, deduplicated) so a
   repeated id with different payloads (equal content, different position) still lets the fork's own copy match. Memory is
   one point, not every point (finding 29), pinned.
6. **WTF-8 strings.** `strictJSON` re-decodes a string token that contains U+FFFD from its raw bytes (`surrogateString`,
   `decodeWTF8String`), keeping a lone surrogate as the 3-byte form Python's `surrogatepass` hashes. This changes every
   gateway comparison only for strings with such escapes (before: collapsed to U+FFFD). `TOCChunkID` is pinned against ids
   the vendored `_build_toc` computed (ASCII, CJK, accents, an astral character, lone high and low surrogates, quotes,
   control characters, two doc ids).
7. **Payload rule.** Everything but `id`, `toc_kwd`, `content_with_weight`, `available_int`, `page_num_int` and
   `source_region_provenance` must equal an admitted copy of the source row, key sets included; `vector` must be deeply
   equal. Provenance: absent or present; present means the fork's shape (six exact keys, kind in native/mixed/ocr/unknown,
   non-negative integer counts, bool `unresolved`, version 1) and equal to the stamp of every admitted ordinary region unit
   with the same positions (a stamp is a function of the positions: `task_executor.py:1241` against `:1336`). Positions are
   compared in `_region_position_int` form (first five values through `int()`, other entries dropped). Units are recorded
   when `checkRegionUnit` admits them; page and structural units are never recorded.
8. **Content rule.** A nonempty strict JSON list; each entry an object with `level` and `title` (any JSON) and optionally
   `ids`, a nonempty list of strings that are all canonical ids of the attempt; no other key (`chunk_id` is popped by the fork).
9. **Distinct id.** One admitted id per attempt; the same id with a byte-identical (deeply equal) point is admitted again;
   a different id or a different payload under the same id is refused. A refused point never becomes the admitted one and
   is not journalled.
10. **Cross-language fixtures.** `testdata/fork_toc_upserts.json` holds the bodies the fork's own `_make_point` and
    `qdrant_client` send for the text rows and the TOC chunk (three runs: plain, vision stamp before the TOC thread copied the
    row, stamp after), captured by the lab test against a capture server inside the test process; Go replays them through
    the real gateway (`TestGatewayAdmitsTheForksOwnTOCUpserts`) and edits them 13 ways (`TestGatewayRefusesEditedForkTOCUpserts`).
    `testdata/go_toc_index_result.json` is the sidecar's real result for the happy run; Go validates it
    (`TestValidateIndexResultAcceptsTheSidecarsTOCResult`). Both are regenerated and compared by the lab test.
11. **Lifecycle pins.** Purge keys every delete by `doc_id` alone (`TestPurgeDocumentCoversTheTOCPoint` on the purger,
    `TestDeleteChunksByDocumentCoversTheUnavailableTOCPoint` on the Qdrant doc engine's wire filter: no availability or TOC
    clause), rerun is a purge (L23); a dataset delete removes the dataset's text points by `kb_id`, which the TOC point carries (the existing scope test, no TOC-specific pin). Toggle: Go's
    `loadAvailabilityToggleChunkIDs` selects every non-compiled row, so the stateful fake engine goes 0, 0, 1 for the TOC row
    (`TestDocumentStatusToggleLeavesTheTOCRowAvailableAfterDisableAndEnable`).

## Observations (not changed)

- The fork's `queue_tasks` turns `pages` entries `[a, b]` into `(a-1, b-1)`: `[[1,10]]` is `(0, 9)` (pinned as observed).
- A denied side effect inside the chat HTTP call reaches the TOC thread as `BaseExceptionGroup` (the HTTP client's task group
  wraps the `BaseException`); it still escapes `gen_toc_from_text`'s `except Exception` and fails the range
  (`runtime_failure:BaseExceptionGroup:anyio._backends._asyncio`).
- The Write/Edit tools of this session turn printable `\uXXXX` escapes in the text they are given into the characters
  (lone surrogates survive). Go tests spell such escapes as `~u` and replace them at run time.
- `-count=N` with N > 1 fails the existing purge tests (shared in-memory SQLite names per test name), unrelated to this slice.

## Recorded deviations

1. An unresolvable chat model fails the document before the ledger (T-a, v3.3), not after insert and vision as the fork does.
2. Unorderable sort keys (strings, `null`, nested lists) leave no source row; the fork may succeed with them. Fail-closed.
3. A recorded negative progress of the TOC insert (a `False` from `insert_toc_chunk` after `progress_cb(-1, ...)`) fails the range at once through `recorder.check()`; in the fork the -1 is written to the task row and the handler goes on to its tail. Same intent, different mechanism; fail-closed.
4. The gateway keeps at most 16 distinct admitted copies of the source id.
5. Not part of this slice (still open, listed in `gate_t_plan_v3.md`): the local chat stub service and `chat_stub_url` in the
   lab config template, the https forwarder (compose profile, not started), the stub oracle and acceptance runs, equal
   `LLM_TIMEOUT_SECONDS`/`LLM_MAX_RETRIES`/`LLM_BASE_DELAY` on the lab and the oracle (the sidecar clears its environment, so
   it runs the fork's defaults 600 s, 5 retries, 2 s), `toc_enhance` (read side), the execution ledger entry.

## Files

Python (`vision_sidecar/`): `canonical_index.py` (TOC step, `toc` result), `canonical_bootstrap.py` (two modules),
`canonical_plan.py` (refusal removed), `CANONICAL.md`, `harness/gen_toc_cases.py` (new), `test_canonical_index_toc.py` (new),
`test_canonical_index_vision.py` (stub fork gains the handler and post-processor), `test_canonical_plan.py`,
`testdata/{toc_cases,fork_toc_upserts,go_toc_index_result}.json` (new).
Go: `internal/ingestion/forkindex/{toc.go (new), toc_test.go (new), strict.go, gateway.go, visiongateway.go,
visiongateway_test.go}`, `internal/visioncanonical/{index.go, index_test.go}`, `internal/ingestion/forkrun/{sidecar.go,
runner.go, sidecar_test.go, runner_test.go, toc_test.go, purge_test.go, plan_manual_test.go}`,
`internal/ingestion/service/fork_redelivery_test.go`, `internal/service/document/document_toc_status_test.go` (new),
`internal/engine/qdrant/docengine_test.go`.
Docs: `docs/develop/go_lab_rebase_prompt.md` (L28, L14/L16/L19/L25 amendments), `docs/develop/audits/fork_defects_for_production.md`.

## Outputs

- Go, `builder-test.sh ./internal/ingestion/... ./internal/visioncanonical/... ./internal/service/document/... ./internal/server/config/...`:
  every package `ok` (forkindex, forkrun, service, visioncanonical, service/document, server/config included). Also
  `./tools/... ./internal/engine/qdrant/...`: ok. Manual tier compiles: `build.sh --test-manual ./internal/ingestion/forkrun/
  ./internal/visioncanonical/ -run '^$'` ok (no tests run).
- Sidecar suite in the lab image (`test_canonical test_canonical_index test_canonical_plan test_vendor
  test_canonical_index_vision test_canonical_index_chat test_canonical_index_toc`): `Ran 235 tests in 606s, OK
  (skipped=1)` (the skip predates the slice). A first full run had one failure, a hard-coded probe-process list in the new
  module (`fc-list` ran in one image state and not in another); it became a subset pin and the full suite was run again.
  The host runtime runs the unit tier of the new module in 2 s (the lab tier skips there).
- The new lab tests run the real `TaskHandler._build_toc`, `LLMBundle`, `gen_json`, `PostProcessor.insert_toc_chunk` and
  `ChunkService.insert_chunks` in an isolated process; only the Qdrant connection, the gateway, the embedding model and the
  chat HTTP peer (served by the test process on loopback) are stand-ins. 18 index runs share one process (each
  `import` of the fork costs about 40 s).

## Failure matrix as run (real fork, stub chat peer)

| Case | Chat calls | Result |
|---|---|---|
| happy (6 rows, 3 headings) | 1 batch + 1 levels | TOC id `a9aed32582c7b506`, entries Introduction / Method / Results with the fork's `ids` ranges, `toc` 1/0, checkpoint main ids then main ids + TOC id, cache GET/PUT/GET/PUT, `cache_errors` 0 |
| rows in reverse canonical order | same | same TOC id: the source row is the sorted-last row, not the canonical last |
| equal sort keys (no page/top) | 1 + 1 | source is the canonical last row |
| one batch HTTP 500 of 6 | 6 + 1 | partial TOC (Introduction, Results), success |
| every batch HTTP 500 | 1 | no TOC, no `toc`/`credit`, success |
| levels call HTTP 500 (`**ERROR**` text) | 1 + 1 | no TOC, success |
| same, rerun with a working peer | 0 | no TOC: the error answers are cached (F-T-3) |
| noisy titles (`-1`, numeric, 40-word title) | 1 + 1 | filtered by the fork's tokenizer under `isolate()` |
| empty `page_num_int` on one row | 0 | `IndexError` after both inserts, range fails |
| llm_id differs from the request's ref (resolver denies) | 0 | `SideEffectDenied chat_model_ref` after both inserts |
| chat endpoint outside the allowlist | 0 | `BaseExceptionGroup` (denied side effect) after both inserts |
| TOC insert fails (store error) | 1 + 1 | `Insert chunk error`, range fails |
| main insert fails with a 3 s delayed batch | 1 | `parser_failure`, reported after the delayed call returned |
| rerun with the same cache | 0 | same TOC id, GET only, `cache_errors` 0 |
| vision stamp before the TOC thread copies / after | 1 + 1 | TOC carries the fork's real `region_provenance` stamp / carries none |

## Mutation checks

Each row: one mutation applied, the owning package's tests (or the lab modules) run, the file restored (no `.mutbak` left).
"killed" names the first failing tests. The scripts are in the session scratchpad (`mut_*.py`, `pmut_*.py`).

| Pin | Mutations (all killed unless noted) | Failing tests |
|---|---|---|
| WTF-8 strings | default decoding kept; lone surrogate written as U+FFFD; pairs not combined; escaped-quote parity ignored | TestStrictJSONKeepsLoneSurrogates..., TestTOCChunkIDMatchesTheFork (lone cases) |
| TOC id | doc id left out; doc id first; not zero padded | TestTOCChunkIDMatchesTheFork, TestGatewayAdmitsTheForksOwnTOCUpserts |
| sort key | empty list as 0; last list entry; missing key unsortable; float rounded; bool unsupported; top ignored; page ignored | TestTOCSourceRowFollowsTheForksSort (per case), TestChunkFromRowTOCSortKey |
| source row | first of equal keys; canonical last row; minimum key; unorderable row skipped; initTOC not called; ChunkFromRow without key | TestTOCSourceRowFollowsTheForksSort, TestGatewayRefusesEditedForkTOCUpserts/another_source_row, TestGatewayAdmitsTheForksOwnTOCUpserts |
| five overrides and scope | id not recomputed; point id not the payload id; toc_kwd / available_int / page / page length / kb / doc unchecked; an override missing from the skip list (page, content) | TestTOCPointRefusals, TestGatewayRefusesEditedForkTOCUpserts, TestGatewayAdmitsTheForksOwnTOCUpserts |
| copy equality | vectors unchecked; payload unchecked; extra keys; missing keys; source copies not recorded; not deduplicated; unbounded; every row kept; no source guard; no chat guard | TestTOCPointRefusals (differing / extra / missing field, vectors), TestTOCSourceCopiesAreDeduplicatedAndBounded, TestTOCPointIsRefusedWithoutAChatModel, TestTOCPointIsRefusedWhereTheForksSortFails |
| provenance | compared like a field; shape / kind / counts / version unchecked; region not recorded; not compared; positions ignored; units without positions recorded; short or junk position entries; float positions; extra values | TestTOCPointRefusals (provenance cases), TestTOCProvenanceEqualsTheSourceChunksRegionUnit (subtests), TestGatewayAdmitsTheForksOwnTOCUpserts/stamped |
| content | shape unchecked; empty list; ids outside the attempt; entry keys open; level / title optional; empty ids | TestTOCPointRefusals (content / entry / ids cases) |
| distinct id | second distinct id; differing re-upsert; identical re-upsert refused; admitted point not remembered | TestTOCPointIsAdmittedOnceAndReUpsertsAreIdentical |
| result (Go) | toc for a request without chat; keys open; 2 chunks; tokens; id not hex; credit totals not compared; credit without toc; validateTOC not called | TestValidateIndexResultTOC, TestValidateIndexResultCredit |
| result vs gateway | check removed; only reported ids compared; only admitted ids compared | TestIndexChecksTheResultsTOCAgainstTheAdmittedPoint |
| counts | TOC chunk not counted; tokens counted; counted once for all ranges; progress text dropped; +1 on every range; counted twice (redelivery); `chunk_credit` column added | TestRunnerCountsTheTOCChunkOfEachRangeThatHasOne, TestForkRedeliveryAfterCountsDoesNotDoubleCount, TestGoTaskTableHasNoChunkCredit |
| lifecycle | toggle skips TOC rows; toggle writes 1 only; purge keyed by availability; Qdrant delete excludes TOC points | TestDocumentStatusToggleLeavesTheTOCRow..., TestPurgeDocumentCoversTheTOCPoint, TestDeleteChunksByDocumentCoversTheUnavailableTOCPoint |
| plan | `toc` refused again; queue_tasks sees no toc_extraction; flag true for `general`; refused only for `general` | ForkPlanTests.test_toc_is_admitted_and_ranges_are_what_queue_tasks_queues, test_toc_flag_is_the_forks_predicate, test_cli_isolated_round_trip |
| index() order and wiring (host unit tier) | thread after the insert; thread on a copy; predicate without lower() / ignoring toc_extraction / always; resolver not installed or on the wrong module; await before vision; not awaited; awaited without the fork helper; TOC inserted by another chunk service; TOC insert not checked; toc reported though not inserted or not at all or another id; chunk_count including the TOC | TocFlowTests (`toc_started_during_insert`, identity of the chunks, the case-insensitive predicate, event order, same chunk service), IndexFlowChatTests |
| result (Python) | toc allowed without a chat model; keys open; id, numbers, credit comparison unchecked | TocResultTests.test_malformed_toc_results_are_refused |
| real fork step (lab) | resolver not installed / on the source module; cache adapters not installed; credit adapter not patched; checkpoint read not patched; TOC never inserted; TOC awaited before vision; TOC thread exception swallowed; post_processor not loaded; loading records a process | LabTocTests (happy path, rerun, stamp, escaping-exception, no-new-process cases) |

Survivors, all equivalent and removed or explained: the `len(stamp) != 6` check of the provenance shape (each of the six keys
is required by its own check; removed), the `len(result.Credit) != 1` check of `validateTOC` (`validCredit` admits only the
`toc` phase; removed), cancelling the wrapper task on failure (`asyncio.run` cancels leftover tasks at shutdown; kept
as hygiene, unobservable), the `KeyError` guard on `credits.totals["toc"]` (a missing phase fails either way).
First-pass survivors fixed by tests: a provenance row with a missing key, a differing re-upsert that passes the source check,
a region unit of another chunk, the same chunk service for the TOC insert, a TOC credited 2 chunks or tokens with a matching
credit, units with empty positions.
