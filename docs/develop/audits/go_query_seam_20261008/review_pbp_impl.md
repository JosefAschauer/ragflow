# Review: plan-before-purge implementation (506ca695f..f966790c0)

Reviewer: codex gpt-6.1-sol (profile: default), every claim verified in-model below. Codex output:
`/tmp/ragflow-go-codex-review-pbpimpl-7640e619.out` (exit 0, 1 finding, verdict SHIP WITH FIXES). Codex left the tree
unchanged (`git status --short`: only `.codegraph/`, `.serena/` and this file).

Scope: `git diff 506ca695f f966790c0` (b804096c6 step 2, 369625fe7 steps 0-1, 5575cda07 steps 3-3a, f966790c0 steps 3b-4),
checked against `plan_before_purge_plan_v2.md`, `_v2_1.md`, `_v2_2.md` and the code paths, not the report's word.

## Findings

| # | Severity | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|
| 1 | Medium (Codex: High) | internal/service/document/sync_document.go:235 (`commitSyncDocument`), :184 (`prev` read), :226-231 | The hash commit is an unconditional `UPDATE content_hash WHERE id` issued after the publish write. Two interleaved `Upsert`s of one document can therefore leave the row naming one attempt's object with the other attempt's hash: A publishes KA, B publishes KB and commits HB, then A commits HA, so the row names KB under HA. Before this slice, location and hash were written in one statement and always matched. If A carried the newer version, every later sync of HA is skipped (`Upsert` equality, `SyncRunner.processDocument`), so the document stays on B's stale bytes. The same interleaving also orphans KA: both attempts read `prev` from `existing` before either published, so B retires only K0 and nothing retires KA. It is reachable because the syncer runs the batches of one task concurrently (`JobWorkerCount` default 400, `internal/syncer/config.go:39`; one `processDocuments` per batch job), so a document id that appears in two batches races. | Fence the commit on the attempt's unique staged key: `UPDATE document SET content_hash = ? WHERE id = ? AND location = ?` (`staged.key`). Zero rows means a later attempt superseded this one: log it, do not fail the sync, and return `Skipped` rather than `Updated`. Retire from a row re-read under the same fence, or also retire the key a superseding attempt replaced. Pin it with two interleaved `Upsert`s (a hook between publish and commit) and assert that the row's (location, hash) pair belongs to one attempt and that no unnamed staged key is left. | FIXED (`TestSyncUpsertInterleavedAttemptsCommitOnePair`, `TestSyncUpsertSkipWritesTheFileRowFromTheCurrentRow`; `pbp_implementation_report.md` "Fix round (review_pbp_impl.md) and records"). Was: VERIFIED (code path, executor concurrency). Lowered from High: with `auto_parse`, `lockDocumentParse` serializes clear + publish + enqueue, so A must stall between unlock and commit for all of B's pass. Without `auto_parse` no lock exists, so the window is wider. Reachability needs a connector that emits one id in two concurrently running batches. Codex cites OneDrive delta repeats; I did not re-check that against the connector. 0 lab connectors today. |

## Codex claims

| Claim | Status |
|---|---|
| Finding 1 (hash/location split under interleaving) | VERIFIED, severity Medium (see row 1) |
| E4: `PrepareValidatedRun` resets the counters before the plan, and the sweep later deletes the retained ledger of a refused retry, so "a refusal changes nothing" does not hold literally | VERIFIED but not a defect. Plan v2 §2.7 (plan_v2.md:496-505) accepts this end state, and the sweep's purge of a FAILED/STOPPED task with ledger rows (`fork_document.go:300-317`) predates the slice. Codex did not count it either. |

## Verified clean

- **E1 `Ingest` with delete** (`document_ingest.go:110-131`). `PrepareForkReparse` runs before any clear. It takes one guard on the request ctx, then one `AdmitBudget` deadline across datasets, collects every refusal, and checks `actx.Err()` before any change. A refusal returns `CodeDataError` with nothing written. The loop runs under `WithGuard` with the token.
- **E2 `ChunkService.Parse`** (`chunk.go:788-822`). Order: `AssertIngestionTasksTerminal`, then prepare, then `WithGuard` + token, then the starts.
- **In-clear slot** (`document_parse.go:194-219`). Order: the RUNNING/STOPPING refusal, `GuardForkDocuments`, the admission (`Holds` and not `Admits`), `BeforePurge`, then the first `Purge()` or supersede.
- **Token gaps.** `Holds` reads the targets only (`purge.go:325-332`). Under an enclosing guard, the nested guard's targets are the cleared document, so a document the token does not cover is admitted under the lease before its purge.
- **E3 sync update path.** The admission judges the would-be row (staged location, new size and name; `next.ContentHash = nil`). `BeforePurge` writes the NULL only after every refusal. `Publish` writes the six fields plus NULL in one statement. The staged object is disarmed only when that write succeeds. A refusal leaves the row, H0, the objects and the file row byte-equal: `syncSnapshot` covers rows, files and objects, and the pin asserts H0.
- **E3 insert path.** NULL is written explicitly in the location write. The rollback re-arms only after a successful row delete.
- **Retirement.** Runs only once the publish write succeeded. Each key is checked for staged shape and against `document` and `file` rows of any dataset; both `location` columns are indexed (`entity/document.go:33`, `entity/file.go:26`). Without `auto_parse`, retirement also checks for a RUNNING task.
- **Synced file rows.** They are `source_type = knowledgebase` (`document_upload.go:227`), so `GetDocumentStorageAddress(next)` stats the staged key, not the old object.
- **Upstream (non-fork) connectors** change only by the defect fixes and the new behaviour: a refused or failed start before publish leaves the row unchanged and removes the staged object, the hash is NULL until commit, and superseded staged objects are now retired. `Upsert` has one caller (`sync_runner.go:422`).
- **E4 runner** (`runner.go:189-268`). Order: `refuseCustomPipeline`, profile, source + size, plan, refusal, then (if there are ranges) `runOnlyChecks` and `admitModels`, then the ledger read and purge of the prior run, then zero ranges / `ErrNothingToParse`. `resolvePipelineID` reads only `doc.PipelineID` (`task_context.go:147`), so dropping `runForkDocument`'s check loses nothing.
- **E5 PATCH** (`document_dataset_update.go:213-287`). The would-be document (parser, pipeline, name) is admitted under the PATCH lease before `meta_fields`, `name`, `parser_config`, the purge, the reset or `enabled` are written.
- **A1** (`ingestion_service.go:503-530`). Order for every status: `GetTask`, `leaseForkRun`, then `TransitionTaskToRunning`. A busy lease only renews, with no status write and no claim. A profile or lock error nacks. A non-fork task does one extra row read plus the recorded profile-read nack (v2.2 #4). `IngestionTaskDAO.GetByID` uses `First`, so a missing task errors and never yields a nil task.
- **No deadlock.** In the API process the order is always lease, then the in-process parse lock. The syncer's parse lock, then lease, order is in another process. Guard acquisition fails with `ErrLeaseUnavailable` instead of blocking forever. A queued delivery during a batch admission renews, and its later redelivery finds the task gone and acks. MaxDeliver exhaustion is recorded in v2.2 #2.
- **Admit worker** (`canonical_admit.py`). The fatal set is frame-level only. Per-document `BoundaryError` returns `invalid:<code>`; any other exception from `admission()`/`toc_requested()` returns `invalid:"admission_error"`. No exception text is echoed (`failure_code`, `boundary_code`). Verdicts are self-checked. `LONG_LIVED_MODES` includes admit. `MAX_ADMIT_DOCUMENTS` is 256 = `MaxAdmitDocuments`. `checkAdmitRequest` mirrors the fatal set, so no Go request can kill the worker. Refusal labels go through `_label`, which maps whitespace or bad values to `invalid`. `CheckAdmitAnswer` / `CheckAdmitResult` match v2.1 A2/A5 (six keys, not-judged shape, `vision` iff settings, `refused` allowed beside settings).
- **Sizing** (`fork_sidecar_config.go`). Workers 1, queue 8, startup 81 s, timeout 10 s, RSS bound 2,240 MiB all follow measurements.md M4. The memory sum is 6,514 MiB at the bounds against 12,288 MiB, with the M5 validate pool included.
- **Storage.** `ObjectSize` on all five backends uses the same bucket/path resolution as `ObjectExists`/`Get`. Not-found returns `(0,false,nil)`. A nil or negative S3/OSS `Content-Length` and a -1 MinIO size are errors. Compile-time assertions exist for all five.
- **Config.** An absent `admit` block means zero workers: `startForkAdmission` is a no-op and every fork re-parse is refused with `ErrAdmissionNotConfigured`.
- **cmd wiring.** `startForkAdmission` runs only in `startServer` (API mode). Its stop restores the default and then stops the pool. `runSyncer` keeps the default, which is only a comment change. `build.sh:662` lists `cmd/fork_admission.go`.
- **Other guard sites** (`deleteDocumentFull`, `RemoveDocumentKeepFile`, dataset delete, connector rebuild, file delete) are deletes, out of the re-parse scope (plan v2 E6).

## Tests touched

- `builder-test.sh ./internal/service/document/ ./internal/service/chunk/ ./internal/ingestion/... ./internal/visioncanonical/ ./internal/storage/... ./internal/server/config/ ./cmd/ ./internal/syncer/... -count=1`: exit 0, 32 `ok`, no FAIL (`forkrun 57.7s`, `ingestion/service 4.8s`, `service/document 6.2s`, `service/chunk 0.9s`, `visioncanonical`, `storage`, `server/config`, `cmd`, `syncer`, `syncer/connector`). Log: scratchpad `pbp-review-tests.log`.
- Sidecar: `python -B -m unittest test_canonical_admit` in the isolated container (`/sidecar` binds this worktree's `vision_sidecar/`, checked with `docker inspect`): `Ran 13 tests in 112.001s OK`.
- `admit_integration_test.go` is tagged `//go:build integration`. Not run here (it needs the real worker).
- Pin bodies read: `TestSyncUpsertRefusedReparseChangesNothing` (full snapshot + H0 + the would-be record) and `TestForkDeliveryLeasesBeforeTheTaskRuns` "profile read fails" (nack, status unchanged).
- Mutations were not re-run. The report's mutation tables (F/I/C/D/M ids) were not independently replayed.
- Gaps (not defects):
  - No pin interleaves two `Upsert`s (finding 1).
  - Nothing exercises `startServer` calling `startForkAdmission`, or the stop restoring the default hook. The report says so.
  - M16 survives as an equivalent mutation.
  - `TestForkReparseHoldsOneGuardAcrossAdmissionAndClears` depends on SQLite returning the JOIN's rows in insertion order (no `ORDER BY`; report deviation 18). It proves the lease order only on SQLite, while the lab runs MySQL.
  - Cold-start window (report design note 7): for about 27 s after API start, a fork re-parse fails with `CodeExceptionError` on the 10 s call timeout instead of a refusal. This is recorded only in the report and belongs in L32 at step 6.
  - No MySQL, NATS or real pool: the report's "Not verified here" stands.

## Verdict

**SHIP WITH FIXES.** Fix finding 1 (fenced commit + interleaving pin) before any connector targets a dataset. The lab
has 0 connectors, so it does not block the API-side re-parse paths E1, E2, E4 and E5, which are verified clean.
Step 6 records (L24/L32 text, `CANONICAL.md` A10, the ledger checkpoint, the `build.sh` list invariant) are not in this
range. The verdict assumes they land together with the fix for finding 1.
