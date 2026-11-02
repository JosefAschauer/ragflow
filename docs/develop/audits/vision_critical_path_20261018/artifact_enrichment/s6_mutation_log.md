# Slice S6 (enrichment-due marker, dataset backfill, call-cap fix): impact, shapes, mutations

Worktree `/home/jo/rf/ragflow_go-enrich`, branch `feat/lab-enrichment` (from `b31b0827c`). Implements
`s6_backfill_marker_design.md` (final after codex r1+r2) §1-§5 and the §7 doc amendments. Go tests:
`LAB_RUNTIME_VISION=/home/jo/rf/ragflow_go/.runtime/vision bash docker/go-lab-test.sh <pkgs>` (the offline builder
running `build.sh --test`, as S4/S5); sidecar host tests `python3 -B -m unittest <named module>` from the worktree's
`vision_sidecar/` (not live-mounted); lab-image tier in a throwaway `docker run --rm` with the worktree mounted
read-only over `/sidecar` (the S3 command; every run printed `MARKER:/sidecar/canonical_enrich.py`). Nothing in the
main checkout, production or the running lab containers was changed or restarted.

## Impact checked (before any edit)

CodeGraph CLI in the worktree (`.codegraph/` present), 2026-11-01:

| Symbol | Callers (CodeGraph) | Change |
|---|---|---|
| `forkPatchEffects.TriggerEnrichmentBackfill` (`fork_document_update.go:466`) | `DocumentPlan.Execute` (`forksettings/document.go:374`) through `DocumentEffects`; the golden recorder `docRecorder.TriggerEnrichmentBackfill` (`golden_test.go:406`) implements the same interface | body removed, no-op |
| `forkPatchEffects.WriteParserConfig` (`:450`) | `Execute` (`document.go:370`) through `DocumentEffects` | marker upsert in the `UpdateDocumentConfig` callback's `tx` |
| `EnrichmentBackfill.Queue` (`enrichment.go:688`) | `TriggerEnrichmentBackfill` (`:490`), the `EnrichmentBackfiller` interface (`:659`), `TestEnrichmentBackfillQueuesTheParsedDocument` | signature → typed outcome; caller → `ResolveMarker` |
| `forkrun.EnrichmentBackfills` (`:664`) | `TriggerEnrichmentBackfill` (`:485`), `startForkEnrichmentBackfill` (literal), `fork_document_update_test.go:600-602` | deleted |
| `EnrichmentBackfiller`, `ErrEnrichmentBackfillNotConfigured` | only `EnrichmentBackfills` and `server/api/fork_enrichment.go` (grep) | deleted |
| `startForkEnrichmentBackfill` (`server/api/fork_enrichment.go:22`) | `startServer` (`server.go:229`) only | file and call deleted; no test of it existed |
| `EnrichmentRows.Create` (`:142`) | non-test: `Queue` (`:734`), `createEnrichmentRow` (`service/fork_enrichment.go:33`); tests: P5/P6, P55, P61a, the publish and supersede pins, `newEnrichFixture` | variadic option `RearmSupersededOrDone`; the parse call site unchanged |
| `forksettings.EnrichmentBackfill` (port, `document.go:238`) | `TestEnrichmentBackfillReadsATypedTaskStatus`, golden `runTrigger` (`golden_test.go:704`), `docRecorder` (`:408`), the effect (`:467`) | predicate factored out as `EnrichmentKeysChanged`; port signature and golden unchanged |
| `applyInTx` (`fork_vision_settings.go:451`) | `updateForkDatasetPass` (`fork_routes.go:513`) only | W-b after `propagateForkVisionSettings` |
| `sweepForkEnrichment` / `startForkPurgeSweep` | `startForkPurgeSweep` ← `Ingestor.start` (`ingestion_service.go:264`) | unchanged; the marker pass is a new goroutine started beside it |
| `forkSweepInterval` (`fork_document.go:261`) | `startForkPurgeSweep` only (grep) | const → var (M25 shortens it) |
| `bounded_adjudicator` (`canonical_enrich.py:493`) | `EnrichRun.install` (`:651`), `test_canonical_enrich.py` `run_wrapper`, signature test | gains `error_prefix`; proxy per call |

Serena `find_referencing_symbols` was not available in this agent's toolset (no Serena MCP tool surfaced). The
interface and method-value sites were covered by CodeGraph (`DocumentEffects` callers) plus a literal grep for
`TriggerEnrichmentBackfill|EnrichmentBackfills|EnrichmentBackfiller|ErrEnrichmentBackfillNotConfigured|startForkEnrichmentBackfill`
over `*.go`: the interface (`document.go:341`), `Execute` (`:374`), the golden recorder (`golden_test.go:406`), the
effect and its removed test; nothing else. The `task`-table reader enumeration of the design (§0) was re-read against
the code: `SQLStore.Ledger` (`task_type = ''`), `forkPurgeCandidates` (`t.task_type = ''`), `supersede` and
`SweepCandidates` (`task_type = artifact_enrichment`), `PurgeDocument` (`IN ('', artifact_enrichment)`, not widened).
`decideForkVision` (`fork_vision_settings.go:166`) returns a change whenever `VisionKeysChanged` (same `pyEqual` over
`visionParserConfigKeys`, which lists the three enrichment keys) does, so `applyInTx` is reached for every enrichment
key change that is not refused: no design contradiction.

### Writers the new guards reach (method rule 3)

The revision guard (`WHERE id = ? AND chunk_ids = ?`) can fail only the marker pass's own writes (the retry `+1` and
the deletes in `ResolveMarker`); it reaches no other writer. The marker's writers: `MarkEnrichmentDue` from W-a
(`WriteParserConfig`) and W-b (`markDatasetEnrichmentDue`), and the pass. Other writers of `task` rows reach a marker
only by `doc_id` delete (`TaskDAO.DeleteByDocIDs`, `admin/user_delete.go:695`, `dataset/crud.go:496`,
`dao/connector.go:330`), which is the intended removal (M16). W-b's marker write can fail the dataset update
(refused "the enrichment backfill could not be marked", nothing saved): it reaches only the fork dataset update
route (`applyInTx` has one caller).

## Shape table → pins

| Cell | Pin | Package |
|---|---|---|
| carrier (§1) | `TestEnrichmentMarkerUpsertKeepsOneMarker` (shape, revision, retry 0, update time on conflict), `TestEnrichmentMarkerUpsertBatches` (205 markers, statements of 100, distinct revisions) | forkrun |
| M1 | `TestForkPatchMarksTheEnrichmentDue` (COMPLETED and RUNNING: no DONE gate; injected `fork_document_config` update failure → neither) | service/document |
| M2 | `TestForkPatchWithoutAnEnrichmentChangeMarksNothing` | service/document |
| M3 | `TestForkPatchTwiceKeepsOneMarker` (+ carrier pin) | service/document |
| M4 | `TestUpdateForkDatasetMarksEveryDocumentsEnrichmentDue` (each of the three keys; parsed, unparsed, with/without fork row; other dataset none) | service/dataset |
| M4 reach | `TestUpdateForkDatasetMarksTheEnrichmentDueOnEveryDatasetShape` (vision off with chunks over an unrecorded collection, vision never configured, vision on with chunks and a recorded collection: the A1 and TCM shapes; the held pass's `applyInTx` is reached for each) | service/dataset |
| M5 | `TestUpdateForkDatasetWithoutAnEnrichmentChangeMarksNothing` | service/dataset |
| M6 | `TestEnrichmentMarkerQueuesTheParsedDocument` | forkrun |
| M7 | `TestEnrichmentMarkerWaitsForTheParse` (each active status: not selected; flipped after the read: left by the lease re-read) | forkrun |
| M8 | `TestEnrichmentMarkerLeavesAHeldLease` | forkrun |
| M9, M22 | `TestEnrichmentMarkerClearsWhenNothingWasParsed` (FAILED, STOPPED, no task, empty generation, document row deleted) | forkrun |
| M10, M11 | `TestEnrichmentMarkerClearsADisabledOrCurrentDocument` | forkrun |
| M12 | `TestEnrichmentMarkerRefusedPlanIsDeleted` | forkrun |
| M13 | `TestEnrichmentMarkerCountsTransientFailures` | forkrun |
| M14a | `TestEnrichmentMarkerBeforeTheParseConfigRead` | ingestion/service |
| M14b | `TestEnrichmentMarkerSurvivesTheRerunPurge` (real `EnginePurger`; parse row live → superseded, done → left) | ingestion/service |
| M15 | `TestEnrichmentMarkerKeepsAChangeDuringTheAttempt` (success delete, attempt `+1`, refusal delete; refresh restores the read `update_time`) | forkrun |
| M16 | `TestEnrichmentMarkerGoesWithTheDocument` | forkrun |
| M17 | `TestEnrichmentMarkerIsNoRowKind` (row create/supersede, row-sweep candidates incl. the stale kind, document purge) | forkrun |
| M18 | `TestEnrichmentMarkerCursorReachesTheEligibleMarker` (100 lease-held + 100 RUNNING ahead in id order) | forkrun |
| M19 | `TestEnrichmentRearmCompletedRow` | forkrun |
| M20 | `TestEnrichmentRearmSupersededRow` | forkrun |
| M20a | `TestEnrichmentMarkerLeavesAFailedRow` (capped, lane error, exhausted, refused, retryable, abandoned) | forkrun |
| M20b | `TestEnrichmentParseCreateNeverRearms` (done, superseded) | forkrun |
| M20c | `TestUpdateForkDatasetTwiceBeforeThePassPlansOnce` | service/dataset |
| M21 | `TestEnrichmentMarkerDeletedWhenThePublishFails` | forkrun |
| M23 | `TestEnrichmentMarkerShutdownIsNoAttempt` | forkrun |
| M24 | `TestUpdateForkDatasetMarkerPassClearsTheUnreachedDocuments` (inherits → queued, opt-out → cleared, current → cleared; every plan carries the dataset's new model) | service/dataset |
| M25 | `TestEnrichmentMarkerPassNeverDelaysThePurgeSweep` | ingestion/service |
| C1a-c | lab `LabCallCapTests.test_decisions_before_the_call_spend_no_cap`; host half `BoundedAdjudicatorTests.test_decisions_before_the_call_spend_no_cap` | sidecar |
| C1d | lab `test_an_unreadable_crop_is_an_error_without_a_call`; host half `test_an_error_before_the_call_stops_without_spending_the_cap`; Go half `TestClassifyEnrichmentFollowsTheResultOrder/S6_C1d…` (lane error) | sidecar, forkrun |
| C2 | lab `test_the_cap_on_real_calls_is_no_error`; host P41 `test_cap_stops_real_calls_and_returns_error_without_a_call`; Go half `TestClassifyEnrichmentFollowsTheResultOrder/S6_C2…` (lane capped); the cap-raise re-publish is P61 (`TestEnrichmentCapRaiseCannotLoop`, unchanged) | sidecar, forkrun |
| C3 | lab `test_the_first_real_error_stops_the_lane`; host P42 `test_first_error_stops_the_lane` | sidecar |
| P6, P61a kept | `TestEnrichmentCreateSkipsAndKeepsExistingRows`, `TestEnrichmentCapRaiseCannotLoop` run unmodified | forkrun |

The lab cells drive the real vendored `adjudicate_abstain_candidates` loop and its `_adjudicate_candidate` under
the wrapper; only `_resolve_adjudication_bundle` (returns the recording bundle), `settings.STORAGE_IMPL` (a crop store)
and the decision store (none, `doc_id=None`) are stand-ins.

Tests deleted (they only protected removed code): `TestEnrichmentBackfillQueuesTheParsedDocument` (synchronous
`Queue`, its cells are now M6/M7/M10-M12), `TestForkPatchQueuesTheEnrichmentBackfill` with `recordingBackfill`
(replaced by M1-M3). The host `BoundedAdjudicatorTests` fake now calls `bundle.async_chat` (the counting moved
into the proxy); P41/P42 keep their expectations, the cap-0 cell now counts one real call for `split` and none for
`no_crop`/`abstain`.

## Mutants

Go mutants: each a replacement in one file, overlaid read-only on `/src` in the builder (`BUILDER_EXTRA=-v
<mutant>:/src/<file>:ro`), run with the cell pins' `-run` filter; harness and spec in the session scratchpad
(`gomut.py`, `gomut_spec.py`). Sidecar mutants: a mutant `canonical_enrich.py` first on `sys.path` (host) and
overlaid on `/sidecar/canonical_enrich.py` (lab, `MARKER` checked) (`pymut.py`).

| Mutant | Edit | Result (failing pins) |
|---|---|---|
| W1 | W-a writes no marker | KILLED: M1, M3 |
| W2 | W-a writes the marker on `dao.DB`, outside the config tx | KILLED: M1, M3 |
| W3 | W-a marks on every write (`EnrichmentKeysChanged` ignored) | KILLED: M2 |
| W4 | W-a with the port's DONE gate (only a COMPLETED ingestion task) | KILLED: M1 (RUNNING cell) |
| U1 | upsert keeps `retry_count` | KILLED: carrier, M3 |
| U2 | upsert keeps the old revision | KILLED: carrier, M15, M3, M20c |
| U3 | upsert keeps `update_time` | KILLED: carrier |
| U4 | only the first batch of 100 written | KILLED: batches |
| D1 | W-b writes no marker | KILLED: M4, M20c, M24 |
| D2 | W-b marks unparsed documents only (`progress <= 0`) | KILLED: M4, M20c, M24 |
| D3 | W-b marks without a key change | KILLED: M5 |
| D1b, D2b | D1 and D2 against the dataset-shape pin alone | KILLED: M4 reach (all three shapes) |
| S1 | selection without `NOT EXISTS` | KILLED: M7, M18 |
| S2 | selection inner-joins `document` | KILLED: M9/M22 (document deleted), M18 |
| S3 | cursor never kept | KILLED: M18 |
| Q1 | non-terminal parse → nothing parsed (delete) | KILLED: M7 |
| Q2 | no document-gone check (an attempt instead) | KILLED: M22 |
| Q3 | FAILED/STOPPED/no generation → wait | KILLED: M9 |
| R1 | disabled plan leaves the marker | KILLED: M10 |
| R2 | refusal counted as an attempt | KILLED: M12 |
| R3 | exhausted one attempt late | KILLED: M13 |
| R4 | delete without the revision guard | KILLED: M15 |
| R5 | attempt `+1` without the revision guard | KILLED: M15 |
| R6 | guard by `update_time` instead of the revision (revision read = `update_time`) | KILLED: M15 |
| R7 | shutdown counted as an attempt | KILLED: M23 |
| R8 | created-but-unpublished counted as an attempt | KILLED: M21 |
| R9 | marker kept after a queued row | KILLED: M6, M15, M18, M21, M24 |
| C1 | re-arm option ignored | KILLED: M19, M20, M20a |
| C2 | re-arm every existing row (done/superseded condition dropped; first form did not compile, `old` unused, re-specified) | KILLED: M20a, M14a |
| C3 | parse-path create re-arms (option always on) | KILLED: M20b, P6, P61a |
| C4 | re-arm without superseding the generation | KILLED: M20 |
| C5 | re-arm keeps `retry_count` | KILLED: M19 |
| C6 | create skips the stored == expected check | KILLED: M11, P5, M20c, M24 |
| P1 | `PurgeDocument` IN list widened to the marker | KILLED: M17, M14b |
| G1 | the purge goroutine runs the marker pass first | KILLED: M25 |
| T1 | `DeleteByDocIDs` skips the marker type | KILLED: M16 |
| T2 | marker type = `artifact_enrichment` | KILLED: M6, M15, M17, M18, M20a, M21 |
| SA | the old wrapper: cap check and count around the fork's function | KILLED: lab C1a-c, C1d; host C1, C1d, cap-0 |
| SB | a blocked call counted as an error | KILLED: lab C2; host P41, cap-0 |
| SC | no stop-on-error after a counted error | KILLED: lab C3, C1d; host P42, C1d |
| SD | cap check `>` instead of `>=` | KILLED: lab C2; host P41, cap-0 |
| SE | the blocked proxy raises instead of answering `**ERROR**` | host KILLED (P41, cap-0: the host fake has no `except`); lab SURVIVED, **equivalent** against the real vendored code: `_adjudicate_candidate`'s `except Exception` (`artifact_enrichment.py:1085`) turns the raise into `("error", None)`, the proxy is already `blocked`, so stats and decisions are identical; the only difference is one warning with a traceback. The design's "returns, never raises" is kept for that log line |
| SF | one proxy shared by every candidate instead of a fresh one per call | SURVIVED host and lab, **equivalent**: the lane resolves one bundle per run, so a shared proxy wraps the same bundle; once it blocks, `stats.stopped` is set and every later candidate returns at the stopped check before reaching the proxy. "Fresh per call" is robustness, not behaviour |

## Test runs

- Baseline before any edit (`b31b0827c`): `go-lab-test.sh ./internal/ingestion/... ./internal/service/...
  ./internal/forksettings/... ./internal/server/...` → rc 0, 43 `ok`, 0 FAIL.
- Final, same command with `-count=1` at the last code commit: rc 0, 43 `ok`, 0 FAIL (4 packages without tests).
  The S6 pins alone (`-run` over the cells above plus P6, P61a and the classify table, `-v`): 32 top-level tests PASS,
  0 FAIL; the M4-reach pin added after them: PASS (3 subtests), `service/dataset` package ok.
- Build (`build.sh --go` in the builder, output to a scratch `bin` and a scratch copy of the native cache, so the
  lab's `build/bin` and native cache were not touched): ok; `.comment` shows clang 20.1.8 and **LLD 20.1.8**;
  `ragflow_server --api --help` and `--ingestor --help` print their usage, exit 1 (as designed).
- Sidecar host: `python3 -B -m unittest test_canonical_enrich test_chat_stub` → Ran 86, OK (skipped=27, the lab
  cells). `python3 -B vendor_tool.py verify` → `verified: true` (1297 files). `pyright --project
  pyrightconfig.lab.json canonical_enrich.py test_canonical_enrich.py` → 0 errors, 0 warnings. No `__pycache__`.
- Sidecar lab image (`ragflow-go-lab-app:local`, throwaway `docker run --rm --network none`, worktree over
  `/sidecar` read-only, the README's mounts): `test_canonical_enrich` Ran 73, OK (210 s; includes `LabStubLaneTests`
  P41-P43 through the chat stub under the new wrapper and the four `LabCallCapTests`); `test_chat_stub` Ran 13, OK;
  `test_vendor` Ran 22, OK. Modules run: these three (the change touches `canonical_enrich.py` and its test only).

## Deviations, interpretations, not verified

- No deviation from the design. Two cells the design leaves open were decided and are stated in `design.md` §7: a
  run lease that cannot be checked (infrastructure error) or is lost during an attempt is no attempt (the marker stays,
  like a shutdown); `MarkerChanged` (the guarded write found a newer revision, or the document delete took the
  marker) keeps whatever is there for the next pass.
- `vision_sidecar/CANONICAL.md` (the seam's override list) records the wrapper change; no vendored file changed
  (`vendor_tool.py verify`: `verified: true`). The register's RC-46 "Lab" line lives in the main checkout's
  `production_bug_register.md` (the worktree copy predates RC-46) and was not edited from the worktree.
- Not verified: the upsert (`ON CONFLICT … DO UPDATE`, `excluded.` columns), the `NOT EXISTS` selection and the keyset
  paging on MySQL (SQLite unit tier only, as S4/S5). Plan cost of a dataset-wide marker set not measured.
- `forkSweepInterval` became a package variable so M25 can run the purge ticker at 20 ms; no test in
  `internal/ingestion/service` calls `t.Parallel()` (grep: 0), so the write cannot race another test.

## Diff review r1 (codex gpt-6-astra, 2026-11-02) and fix (main agent)

Verdict SHIP WITH FIXES, no High (`review_s6_diff_r1.md`).
- F1 Medium (S6 regression, verified): `ResolveMarker` counted `m.Attempts+1` from the pass's pre-lease snapshot;
  two ingestors on one revision counted 1,1,2,2 and exhausted at the fifth failure. Fix: re-read the marker by
  (id, task_type, revision) under the run lease and count from the stored `retry_count`; a marker gone or changed
  since the snapshot is `MarkerChanged` without a plan.
- F2 Low (pin gap): M13 reloads the marker before each attempt. New pin M13a
  `TestEnrichmentMarkerCountsFromTheStoredAttempts` reuses one snapshot across three failures, then once more after
  the delete.
- Mutant: the re-read's assignment dropped (`_ = stored[0].RetryCount`) → M13a FAIL, M13 PASS: killed.
- Runs: `TestEnrichmentMarker*` -v all PASS; full set `./internal/ingestion/... ./internal/service/...
  ./internal/forksettings/... ./internal/server/...` via `docker/go-lab-test.sh`: rc 0, 43 ok, 0 FAIL.

## Diff review r2 (codex gpt-6.1-sol, 2026-11-02)

Verdict SHIP; F1/F2 of r1 closed. Two Lows fixed by the main agent: the `MarkerChanged` comment names the deleted-marker case; the unused `EnrichmentMarker.Attempts` field removed (ResolveMarker counts from the row re-read under the lease). Full set rc 0, 43 ok, 0 FAIL. Remaining risk: MySQL statements unexecuted (A1 exercises them); multi-ingestor concurrency only simulated (lab runs one ingestor); lost-lease overlap pre-existing.
