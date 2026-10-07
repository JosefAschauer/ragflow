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
- The gateway records a sha256 digest of every admitted canonical text point (payload without the five overrides, all
  vectors) and admits one distinct id-verified TOC point per attempt whose own digest equals one of them (see "Review
  fixes"; the first version ported the fork's sort and kept source copies).
- The result carries `toc {id, chunk_num, token_num}` beside `credit`; Go checks `toc.id` against the admitted point and adds
  +1 chunk, 0 tokens per range that has one; redelivery neither doubles nor loses it.
- Purge, rerun and delete cover the TOC point; the status toggle leaves it at 1 after disable and enable (F-T-1, mirrored).
- Docs: rebase prompt L28 (+ amendments to L14, L16, L19, L25), `CANONICAL.md`, fork defects F-T-1, F-T-2, F-T-3.

## Decisions

1. **`index()` structure.** A first try block (embed, thread start, create_idx, text insert, `recorder.check`) keeps the text
   path's `parser_failure` mapping; a second block (vision, `_process_toc_thread`, `insert_toc_chunk`, `recorder.check`)
   cancels the wrapper task on any `BaseException`. The cancel only abandons the asyncio wrapper: the thread itself cannot be
   stopped, and `asyncio.run` joins the default executor, so a failed insert is reported only when the whole TOC build has
   finished (corrected by review finding 6; pinned with a 3 s delayed batch and the full chat call list). The fork's handler always constructs `TaskHandler(ctx)` and
   awaits `_process_toc_thread(None)` for a range without TOC; index mode does the same (event `toc-await` in the stub tests). `TocFlowTests.test_the_toc_step_follows_the_forks_order` is event-based (review finding 3): the stub insert waits, bounded, for the stub `_build_toc` to set a `threading.Event`.
2. **Predicate in index mode.** `ctx.parser_id.lower() == "naive" and ctx.parser_config.get("toc_extraction", False)` is the
   fork's expression, evaluated again on the real `TaskContext`; the boundary check (T-a, `toc_inputs`) already ties the
   presence of `chat_model_config` to the same predicate on the raw task.
3. **Result `toc`.** `{id, chunk_num, token_num}` is built from the `CreditLedger` totals only when `insert_toc_chunk`
   returned True; `credit` keeps reporting the totals; both are validated together on each side (Python
   `serialize_index_result`: `toc` only with a chat model, exact keys, non-negative ints, `credit == {"toc": same totals}`;
   Go `validateTOC`: 16-hex id, exactly 1 and 0, `credit` the same, neither without the other). A `False` return without a
   recorded failure (the fork ignores it) gives no `toc` and a successful range; a recorded negative progress of the TOC
   insert fails the range (`recorder.check()`; fail-closed, see deviation 3).
4. **Gateway source row (replaced, review findings 1, 2, 7).** The sort port, `Chunk.TOCPage/TOCTop/TOCKeyBad` and the
   source-copy cap are gone; see "Review fixes". The gateway bounds the TOC point to the attempt's own canonical rows.
5. **Admitted evidence.** One 32-byte digest per admitted canonical text point; no copies, no count.
6. **WTF-8 strings.** `strictJSON` re-decodes a string token that contains U+FFFD from its raw bytes (`surrogateString`,
   `decodeWTF8String`), keeping a lone surrogate as the 3-byte form Python's `surrogatepass` hashes. This changes every
   gateway comparison only for strings with such escapes (before: collapsed to U+FFFD). `TOCChunkID` is pinned against ids
   the vendored `_build_toc` computed (ASCII, CJK, accents, an astral character, lone high and low surrogates, quotes,
   control characters, two doc ids).
7. **Payload rule.** Everything but `id`, `toc_kwd`, `content_with_weight`, `available_int`, `page_num_int` and
   `source_region_provenance` must equal an admitted canonical point (digest equality: key sets, values, all vectors). Provenance: absent or present; present means the fork's shape (six exact keys, kind in native/mixed/ocr/unknown,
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
- (`-count=N` with N > 1 failing the purge tests was fixed in the review fixes, finding 4.)

## Recorded deviations

1. An unresolvable chat model fails the document before the ledger (T-a, v3.3), not after insert and vision as the fork does.
2. (Removed by the review fixes: the gateway no longer ports the sort.)
3. A recorded negative progress of the TOC insert (a `False` from `insert_toc_chunk` after `progress_cb(-1, ...)`) fails the range at once through `recorder.check()`; in the fork the -1 is written to the task row and the handler goes on to its tail. Same intent, different mechanism; fail-closed.
4. (Removed by the review fixes: no cap, no source copies.)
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
| rows in reverse canonical order | same | same TOC id: the fork copies the sorted-last row, not the canonical last (the oracle replay proves the choice; the gateway admits any admitted canonical row) |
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
| main insert fails with a 3 s delayed batch | 1 + 1 (batch, levels) | `parser_failure`, reported after the whole TOC build finished (review finding 6) |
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

## Review fixes (review_slice_tb.md, findings 1-7; not committed)

Each finding was checked against the code first (all VERIFIED as the review states). Decisions of the main session.

- **1, 2, 7 (sort port and copy cap replaced).** `toc.go` no longer ports the fork's sort and keeps no source-row copies.
  For every canonical text point the attempt admits (attempt with a chat model only), the gateway records a 32-byte sha256
  digest of a canonical, key-ordered serialisation of the payload without the five overrides (`id`, `toc_kwd`,
  `content_with_weight`, `available_int`, `page_num_int`) and without `source_region_provenance`, plus all vectors (vector
  numbers as exact int64 or float64 bytes; sparse indices and values included). A TOC point is admitted when its own digest
  (same serialisation, same removals) equals one of them, plus the unchanged TOC checks (id derivation, `toc_kwd`,
  `available_int` 0, `page_num_int` `[100000000]`, content entries' ids a subset of canonical ids, one distinct TOC id
  per attempt, byte-identical re-upserts allowed, provenance optional, present: fork shape and equal to every ordinary
  region unit of the same positions). Removed: `maxTOCSourceCopies`, `tocSortValue`, `Chunk.TOCPage/TOCTop/TOCKeyBad`,
  `setTOCKey`, `initTOC`, `recordTOCSource`, `equalExcept`, deviations 2 and 4, `GO_REFUSES` and the `go_refuses` field.
  Also removed (my call, no consumer left): the `sorts` section of `testdata/toc_cases.json` and its generator
  (`SORTS`, `sort_cases`); the file now holds the 20 id cases only, regenerated in the lab image (the `ids` content is
  identical to the old file). The gateway bounds the TOC point to the attempt's own canonical rows; the fork's choice of the
  sorted-last row is proven by Gate T acceptance 2 (the stub oracle replay compares the TOC point exactly) and the sidecar test `test_canonical_index_toc.py` on the vendored `_build_toc`, not by the gateway and not by `fork_toc_upserts.json` (a capture of the lab's own vendored client) (review_slice_tb R2-3), stated in L28. The provenance stamp is
  on the in-memory row only, never on a stored text point, so the digest excludes it on both sides.
  Tests: removed `TestTOCSourceRowFollowsTheForksSort`, `TestChunkFromRowTOCSortKey`,
  `TestTOCPointIsRefusedWhereTheForksSortFails`, `TestTOCPointMatchesAnyAdmittedCopyOfTheSourceID`,
  `TestTOCSourceCopiesAreDeduplicatedAndBounded`, the `another source row` subtest. New: `TestTOCPointMustEqualAnAdmittedCanonicalRow`
  (before any row, a not-yet-admitted row, a non-last row admitted by design, a stranger payload refused),
  `TestTOCPointMatchesAnyOfManyAdmittedCopies` (60 variants of one id, first/middle/last admissible, 63 digests, no cap).
  The existing refusal table (differing field/image/vector, extra/missing field, provenance cases) and the recorded
  fork replays (`TestGatewayAdmitsTheForksOwnTOCUpserts`, 13 edited bodies) pass unchanged in substance (reason text now
  "equals no admitted canonical row").
- **3 (event-based order test).** The stub fork's `_build_toc` sets a `threading.Event`; the stub text insert (when
  `wait_for_toc`, set only by `test_the_toc_step_follows_the_forks_order`) waits for it with `asyncio.to_thread(event.wait, 30)`.
  No fixed 5 x 10 ms. A thread that only starts after the insert now fails deterministically after the 30 s bound.
- **4 (purgeDB).** Unique name per call (`atomic` counter) and `Close` in `t.Cleanup`. Before the fix `-count=2` on
  `forkrun -run Purge` failed with `UNIQUE constraint failed: task.id`; after it `-count=2` on all of `forkrun` is ok.
- **5 (commit after the whole body).** `checkUpsert` and `checkVisionUpsert` collect a `tocEvidence` (digests, region stamps,
  the admitted TOC id) while looping and `commitTOC` stores it only after every point of the body passed. A TOC point sees the
  digests of earlier points of its own body. Two distinct TOC ids in one body are refused; the same point twice is a retry.
  Pins: `TestRefusedBodiesLeaveNoTOCEvidence` (a canonical variant followed by a refused point; a TOC followed by a refused
  point; two TOC ids in one body; canonical + its TOC in one body), `TestRefusedVisionBodyRecordsNoRegionStamp`.
- **6 (records and delayedfail).** L28, these notes (decision 1, the matrix) and `CANONICAL.md` now say the failed range is reported
  only after the whole TOC build finished (`asyncio.run` joins the thread; chat calls and cache writes continue). The
  `delayedfail` case asserts the full call list, which the run showed to be `["batch", "levels"]` (the earlier "1" in the matrix
  was the `[:1]` slice). Deadline check: the sidecar index call runs under Go's `IndexBudget` = 3 h 1 min (`forkrun/sidecar.go:43`, enforced by
  `context.WithTimeout` on the child process, `visioncanonical/caller.go:65`, so a timeout kills the process and its chat
  calls). Fork defaults (`chat_model.py:317-336,443-502,950-974`): `max_retries + 1` = 6 attempts per `async_chat`, each
  at most 600 s (`max_retries=0` in the SDK), back-off `min(60, 2 * 2^attempt) * 1.25` = at most 77.5 s in all, so one call is
  at most 3 677.5 s. `gen_json` makes a second call only after a parse failure and caches an error answer (F-T-3), `gen_toc_from_text`
  batches run concurrently (`asyncio.gather`), the levels call follows (`generator.py:1459-1479,1990-2030`). Bound: one call per
  phase = 7 355 s = 2.04 h, inside 3.02 h (about 57 min left for embedding and the rest, which run before the thread starts or in
  parallel with it). The theoretical worst case (a second call in each phase) is 14 710 s = 4.09 h and exceeds the
  budget: Go's deadline then fails the range with a timeout (compensated) and kills the sidecar's still-running chat calls,
  which the fork would let run on. Not a defect, recorded. The fork's `process_table_parser_metadata` (`task_handler.py:1058-1059`) is omitted
  on purpose: `post_processor.py:57-76` returns at once unless `parser_id.lower() == "table"`, and the TOC is built only for
  `naive` (`task_handler.py:1003`); verified against the vendored sources.

### Review-fix outputs

- Go, `builder-test.sh ./internal/ingestion/... ./internal/visioncanonical/... ./internal/service/document/... ./internal/engine/qdrant/...`:
  every package `ok`. `forkrun` with `-count=2`: ok.
- Sidecar suite in the lab image (test_canonical test_canonical_index test_canonical_plan test_vendor test_canonical_index_vision test_canonical_index_chat test_canonical_index_toc): `Ran 235 tests in 613s, OK (skipped=1)`; `TocOracleFixtureTests` compares the regenerated `toc_cases.json`.

### Review-fix mutation table

Applied one at a time to `internal/ingestion/forkindex` and the builder run; each restored (script `mut.py` in the scratchpad).

| Pin | Mutation | Result (first failing tests) |
|---|---|---|
| digest excludes the provenance stamp | stamp kept in the digest | killed: TestGatewayAdmitsTheForksOwnTOCUpserts/stamped, TestTOCPointRefusals (provenance cases), TestRefusedVisionBodyRecordsNoRegionStamp |
| overrides excluded | `page_num_int` kept in the digest; `content_with_weight` kept | killed: TestGatewayAdmitsTheForksOwnTOCUpserts (all runs) |
| vectors in the digest | vectors ignored | killed: TestTOCPointRefusals (vector cases, another row's payload), TestGatewayRefusesEditedForkTOCUpserts (vector edits) |
| payload in the digest | payload ignored | killed: TestGatewayRefusesEditedForkTOCUpserts (position, image, title tokens, extra field) |
| digest match required | match skipped | killed: TestGatewayRefusesEditedForkTOCUpserts, TestTOCPointRefusals, TestTOCPointMustEqualAnAdmittedCanonicalRow |
| no cap | digests capped at 16 | killed: TestTOCPointMatchesAnyOfManyAdmittedCopies |
| same-body evidence | digests of the same body ignored | killed: TestRefusedBodiesLeaveNoTOCEvidence |
| commit after the body | digests committed per point; regions committed per point (vision); admitted id set before the body is judged | killed: TestRefusedBodiesLeaveNoTOCEvidence; TestRefusedVisionBodyRecordsNoRegionStamp; TestRefusedBodiesLeaveNoTOCEvidence |
| commit stores | admitted id not stored; regions not stored | killed: TestGatewayAdmitsTheForksOwnTOCUpserts, TestTOCPointIsAdmittedOnceAndReUpsertsAreIdentical; TestTOCProvenanceEqualsTheSourceChunksRegionUnit |
| one TOC id per body | in-body admitted id ignored | first run SURVIVED; pin added (two TOC ids in one body, same point twice); then killed: TestRefusedBodiesLeaveNoTOCEvidence |
| chat guard | removed | killed: TestTOCPointIsRefusedWithoutAChatModel |
| vector numbers as exact bytes | numbers written as text | SURVIVED, equivalent: the fork's copy spells every number as the canonical point does, so text and bytes agree on every input it can produce |
| purgeDB isolation | fix reverted (observed before the fix) | `-count=2` on `forkrun -run Purge`: UNIQUE constraint failed on 5 tests; fixed: ok |
| event-based order test (Python) | TOC thread created after the insert instead of before | killed after the 30 s bound: `toc_started_during_insert` False |
| full chat-call list (Python) | the delayed batch answers `[]`, so no levels call is made | killed: `['batch'] != ['batch', 'levels']` (the old `[:1]` assertion would have passed) |

## Review round 2 fixes (main session; review_slice_tb.md "Round 2 (fixes)")
- R2-1: `commitTOC` refuses a different point under the already admitted TOC id (the check ran
  outside the lock; a concurrent body could overwrite the stored point). Pin
  `TestCommitRefusesADifferentPointUnderTheAdmittedTOCID`; removing the equality check fails it.
- R2-2: vision upserts run the settings check before the body check (`settingsBeforeBody`; the
  upsert's settings check only compares, the collection exists), so a 403 or 502 settings result
  leaves no region stamp; creates keep the body check first, so a refused create records no
  settings. Pin `TestSettingsRefusedVisionBodyRecordsNoRegionStamp` (403 and 502); turning the flag
  off fails both.
- R2-3: L28, these notes, the plan and CANONICAL.md name Gate T acceptance 2 and the sidecar test
  as the proof of the sorted-last choice; acceptance 4 reads "differs from every admitted canonical
  row".
