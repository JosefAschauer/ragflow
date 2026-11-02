# S6 design: durable "enrichment due" marker (F6 + dataset-level backfill) and the call-cap fix (final after codex review r1+r2, 2026-11-01)

Slice S6 of the artifact-enrichment design (`design.md`). Operator decisions 2026-11-01: F6 is fixed by a marker
slice before the merge ("marker slice first"); the slice covers **both** writers (document PATCH and dataset
update); the merge + deploy restart window is "now" once S6 passes.

## Hard facts (verified 2026-11-01 in this session)

- Worktree `/home/jo/rf/ragflow_go-enrich`, branch `feat/lab-enrichment`, base HEAD `bdc92e8f8` (S1–S5 done,
  codex-reviewed, nothing merged or deployed). `vision_sidecar/` is bind-mounted live into the lab app containers
  from the **main** checkout `/home/jo/rf/ragflow_go`, not from this worktree: editing sidecar files here does not
  touch the lab. The merge is the live switch (design G1). The entrypoint runs `--migrate` at the deploy.
- Unit tier is SQLite (`bash build.sh --test`); no MySQL verification exists for the S4/S5 SQL. Sidecar tests run on
  the host (named files only, never whole-dir pytest over `vision_sidecar/`) and in the lab image.
- The ingestor's sweep goroutine (`startForkPurgeSweep`, `internal/ingestion/service/fork_document.go:288`) runs
  `sweepForkPurges` then `sweepForkEnrichment` every `forkSweepInterval` = 30 s (`:261`), sequentially.
- The ingestor builds `forkrun.Runner` (`newForkRunner`, `fork_document.go:54`) with `Sidecar: *ProcessSidecar`
  (which serves plan mode: the parse plans through it), a `Store` and `e.enrichmentPublisher`.
- The API mode installs `forkrun.EnrichmentBackfills` (`internal/server/api/fork_enrichment.go:22`, called from
  `server.go:229`); the PATCH effect `forkPatchEffects.TriggerEnrichmentBackfill`
  (`internal/service/document/fork_document_update.go:466`) calls `EnrichmentBackfill.Queue` synchronously.
- `forksettings.EnrichmentBackfill` (`internal/forksettings/document.go:238`, golden-pinned port of
  `trigger_enrichment_backfill_on_config_change`) returns nil unless the re-read document is `run == DONE`.
- `EnrichmentBackfill.Queue` (`internal/ingestion/forkrun/enrichment.go:688`) returns `("", nil)` for three
  different outcomes: no ingestion task / not COMPLETED / empty generation, enrichment disabled, and (via `Create`)
  stored version == expected or duplicate id.
- **Dataset-level gap:** no code under `internal/service/dataset/` and nothing in `internal/forksettings/dataset.go`
  reads `artifact_enrichment_enabled`, `artifact_enrichment_vlm_model` or `artifact_heading_prefix_enabled`; the
  dataset update route stores them and enqueues nothing. The fork covers that case only through its settle re-sweep
  (`_resweep_artifact_enrichment` / `get_docs_needing_enrichment_resweep`, ragflow_p1
  `api/db/services/document_service.py:1930-2021`), whose docstring states the dataset settings are the only
  enrichment controls the GUI/API expose. `design.md` §1 made that re-sweep a non-goal; §7 does not record the
  consequence; §5 A2 (set the VLM model on parsed documents) and A3 ("the backfill enqueue for TCM") depend on it.
- The dataset update runs in one transaction (`fork_routes.go:473`); `propagateForkVisionSettings`
  (`fork_vision_settings.go:485`) already writes per-document state inside it (`:468`).
- **Call-cap defect** (reported by the prod-fixes session, confirmed in code here): `bounded_adjudicator`
  (`vision_sidecar/canonical_enrich.py:493`) increments `stats.calls` before calling `_adjudicate_candidate`
  (`vendor/rag/svr/task_executor_refactor/artifact_enrichment.py:1047`), which returns `abstain` (< 2 members) or
  `no_crop` (crop mismatch / missing crop) without reaching `bundle.async_chat`; `no_crop` is not in
  `_SETTLED_DECISIONS` (`:1092`), so it is re-asked every run. With cap K and ≥ K such candidates ahead of an
  unanswered one, every run spends the cap on non-calls, ends `lane: capped`, never stamps; the cap-raise rule
  re-publishes the same shape. The fork fix (ragflow_p1 `4bc50dfe7`, invariant 212, not deployed) moves the cap check
  to right before `async_chat` via a `take_call` closure. Only matters while the lab cap is > 0 (A2 uses 10).

## 0. Impact checked

CodeGraph `node`/callers in this worktree, plus grep for literals; Serena `find_referencing_symbols` on
`TaskDAO.GetByDocID` / `GetAllTasks` is a reviewer check (grep found no caller outside `ingestionTaskDAO`).

| Symbol | Callers / reach | Change |
|---|---|---|
| `forkPatchEffects.TriggerEnrichmentBackfill` | `forksettings.DocumentPlan.Execute` (`document.go:374`) through the `DocumentEffects` interface; golden recorder `golden_test.go:406` implements the same interface | body removed (no-op with a one-line doc: the marker is written with the config) |
| `forkPatchEffects.WriteParserConfig` | `Execute` step `StepWriteConfig` | writes the marker in `UpdateDocumentConfig`'s transaction when the enrichment keys changed |
| `EnrichmentBackfill.Queue` | `TriggerEnrichmentBackfill` only | caller becomes the sweep; returns a typed outcome |
| `forkrun.EnrichmentBackfills`, `EnrichmentBackfiller`, `ErrEnrichmentBackfillNotConfigured`, `startForkEnrichmentBackfill` | `server.go:229`, the effect | deleted (one path) |
| `sweepForkEnrichment` | `startForkPurgeSweep` | gains the marker pass |
| `PurgeDocument` ledger delete (`purge.go:136`, `task_type IN ('', artifact_enrichment)`) | rerun, sweep purge, eight `Guard.Purge` sites (design §0) | **unchanged** (r1 F1: `Runner.Run` reads the config `runner.go:256` and plans `:259` before it purges `:290`; a widened purge would delete a marker written between the read and the purge) |
| `EnrichmentRows.Create` existing-id branch (`enrichment.go:158`) | parse row create, backfill | re-arms a terminal row (r1 F2, §3a) |
| dataset update tx (`fork_routes.go:473` → `fork_vision_settings.go:468`) | the fork dataset PATCH route | new marker writer |
| `bounded_adjudicator` | `canonical_enrich.py` enrich mode only | cap check moves to the chat call |

### Readers and writers of the `task` table a new `task_type` reaches (enumeration)

| Site | Filter | Effect on a marker row |
|---|---|---|
| `SQLStore.Ledger` `store.go:36` | `task_type = ''` | invisible |
| `forkPurgeCandidates` `fork_document.go:326` | `t.task_type = ''` | invisible (never makes a document a purge candidate) |
| supersede `enrichment.go:189` | `task_type = artifact_enrichment` | invisible: a parse's own row create cannot consume the marker |
| sweep candidates `enrichment.go:480` | `task_type = artifact_enrichment` | invisible |
| `PurgeDocument` `purge.go:136` | IN list | not widened (r1 F1): a marker survives a rerun/reset; the pass resolves it against the new parse (§3) |
| `dao/task.go` `DeleteByDocIDs` `:95`, `admin/user_delete.go:695`, `dataset/crud.go:496`, `dao/connector.go:330` | `doc_id IN` | deleted with the document (correct) |
| `dataset/crud.go:484`, `admin/user_delete.go:692` | `id IN` (memory/dataset task ids) | not reached |
| `dao/task.go` `MarkActiveMemoryTaskFailed` `:77`, `memory.go:1947`, `memory_task.go` | id + `task_type = memory` | not reached |
| `forkindex/sql.go:65-72`, `store.go:52` | by id (ingestion ledger ids) | not reached |
| `TaskDAO.GetByDocID` / `GetAllTasks` | no filter | no non-test caller found by grep; reviewer confirms with Serena |
| `labdata` `statements.go:33` | reads the **production** DB | not reached (lab rows) |

## 1. Decision: carrier

One row in the ledger `task` table per document, `task_type = "artifact_enrichment_backfill"` (new constant beside
`EnrichmentTaskType`), id derived from the document id alone (`xxh64("<doc_id>:enrichment-backfill")`, the
`enrichmentRowID` style), `from_page = to_page = EnrichmentPage`, `progress 0`, `retry_count` = attempts,
`progress_msg` the last attempt's reason, `chunk_ids` = `{"revision": "<uuid>"}`. Write = upsert (`clause.OnConflict`
on `id`, `DoUpdates` setting `chunk_ids` to a new revision, `retry_count` 0, `progress_msg` and `update_time`/
`update_date` **explicitly**, since the conflict path skips GORM's update hook; r1 F5): two PATCHes → one marker, the
second with a new revision. Every write of the marker pass (attempt `+1`, every delete) is guarded by
`WHERE id = ? AND chunk_ids = <revision read>` (r1 F4/F5: `update_time` is millisecond-grained, `base.go:37`), so a
change that lands during an attempt is never overwritten or deleted. No schema change, no shared-schema concern (the
sidecar never reads `task`).

Rejected: a nullable `document` column. It needs the whole-struct `document` writer enumeration (`Save`,
`Select("*")`, struct `Updates`) S1–S5 never did, and a `--migrate` column; the task row reaches only the sites above.

## 2. Writers of the marker

W-a **Document PATCH**, inside `WriteParserConfig`'s `UpdateDocumentConfig` callback (it already holds the tx):
when `enrichmentKeysOf(stored) != enrichmentKeysOf(result)` (`pyEqual` per key, the port's predicate factored out
as `forksettings.EnrichmentKeysChanged(old, new) bool`, and the port `EnrichmentBackfill` calls it), upsert the
marker with the same `tx`. Atomic with the config write: no lost window, no ordering question.
**No `run == DONE` gate** (deliberate deviation from the port's synchronous gate, taking the fork's re-sweep gate
instead): a PATCH during a parse is F6's fourth case; the running parse planned with the old config and its own row
carries the old expected version, so the marker must survive it.
`TriggerEnrichmentBackfill` (the effect) keeps the port's step but does nothing.
Recommendation on the port: keep `forksettings.EnrichmentBackfill` (it is the golden oracle for the fork's PATCH
step sequence; deleting it means editing a fork-recorded golden). Reviewer may rule otherwise.

W-b **Dataset update**, inside the update transaction next to `propagateForkVisionSettings` (`:468`): when
`EnrichmentKeysChanged(stored, next)` on the dataset's `parser_config`, upsert a marker for **every document of the
dataset** (`INSERT … ON CONFLICT` in batches of 100 inside the same transaction, r1 F11; GORM `clause.OnConflict`
works on SQLite and MySQL). The hook is unconditional on the key change, not inside propagation's unparsed-document
filter (r1 Q3: all three keys are vision keys, `parser_config.go:200`, so only the second pass's `applyInTx` commits
them, inside the update tx; no other writer changes them). No "inheriting"
logic: a document whose own override keeps its expected version is cleared by `stored == expected` at the sweep; a
never-parsed document is cleared by "no COMPLETED parse"; a running one waits. Reach: a dataset of N documents writes
N rows in the update tx (TCM: count to be read at A0).

Both writers also cover the §7 `vlm_model_ref` residual: a model pick that changes while a row is in flight leaves a
marker whose re-plan creates the new-digest row and supersedes the old one (Q1).

## 3. The marker pass (ingestor sweep)

A marker pass in **its own goroutine and ticker** (`forkSweepInterval`, started beside `startForkPurgeSweep`, same
`forkSweepWg`), so plans never delay `sweepForkPurges` (r1 F7: L24 needs the purge of a failed run's partial index
on time). Selection: markers whose document's ingestion task is not in a non-terminal status (`NOT EXISTS` an
`ingestion_task` of the document in a non-terminal status; no join to `document`, so a deleted document's marker is
still selected and cleared, M22; `document_id` is unique on `ingestion_task`, `entity/ingestion_task.go:22`; r2 N3), keyset pages in `id` order from a per-process cursor kept
across passes, restarting when the scan reached the last row (the row kinds' cursor rule, design Q8), at most 100
attempted per pass (the fork's `ARTIFACT_ENRICHMENT_RESWEEP_BATCH`) — r1 F6: a RUNNING or lease-held document can
never starve the rest. Each marker under `HoldRunLease(doc)`; the ingestor builds one `EnrichmentBackfill{Planner:
runner.Sidecar, Store: runner.Store, Rows, Publisher: e.enrichmentPublisher, Owner: e.id}`. `Queue` returns a typed
outcome:

| Queue outcome | Marker |
|---|---|
| `ErrLeaseUnavailable` (taken by `HoldRunLease`) | untouched, not an attempt |
| ingestion task RUNNING / queued / any non-terminal status (incl. a crashed RUNNING row with no lease holder; re-read under the lease) | untouched, not an attempt |
| document gone, no ingestion task, FAILED, STOPPED, COMPLETED with an empty generation (r1 F10) | deleted (nothing parsed to enrich; the next parse plans with the current config) |
| plan `Enrichment.Enabled == false` | deleted (DISABLE = RETAIN, the fork's semantics) |
| `Create` skipped: stored == expected, or the id is a live row (`0 <= progress < 1`) | deleted |
| row created or re-armed (§3a), whether or not the publish then succeeded (r1 F9: an unpublished row is the row sweep's) | deleted in the same lease hold, after `Create` committed |
| `ErrNotAdmitted` (plan refused) | deleted + warning naming the document and refusals; a later config change writes a new marker |
| any other error (store, source read, plan process) | `retry_count + 1`, `progress_msg` = reason; at `MaxEnrichmentRetries` (3) deleted + the exhausted warning |

Cancellation: an ingestor shutdown (ctx cancelled, including during a plan) is not an attempt. Every write is
revision-guarded (§1): a change during the attempt keeps the marker with its new revision and `retry_count` 0, and
the next pass plans the newer config.

### 3a. Re-arm a terminal row (r1 F2; fixes S4's `Create`)

The row id is derived from (ingestion task, generation, digest) (`enrichment.go:85`); a config A→B→A within one parse
generation (heading prefix off and on, a VLM model away and back) meets the A row already terminal (1, or -1
superseded/other). Today `Create` returns it unchanged (`:158`), the publish skips it (`:245`), and the document
keeps B's state. The fork creates a fresh task (`get_uuid()`, `document_service.py:1848`). Fix (amended after r2
R2-1): `Create` gains an option `RearmSupersededOrDone` that **only the marker pass's `Queue` passes**; the parse
path (`service/fork_enrichment.go:33`) keeps today's no-op for every existing id, so S4 pins P6
(`enrichment_test.go:120-143`, existing rows at 0/0.01/1/-1 untouched) and P61a (`TestEnrichmentCapRaiseCannotLoop`)
stay as they are. With the option, when the id exists and the stored version ≠ expected (checked above it), the row
is re-armed **only** if it is `progress == 1` (a completed A run, then B stamped over it) or `-1` with `cause ==
superseded` (A was replaced by B before it finished): in the same transaction supersede the generation's other live
rows (a completed B row at 1 is not touched: `supersede` takes rows below 1, `enrichment.go:189`) and set progress
0, `retry_count` 0, `published false`, verdict refreshed from the call, `progress_msg` "re-armed". Every other
terminal row — capped, lane error/unresolvable, exhausted, refused, retryable, abandoned — stays the no-op (its own
recovery rules apply: the cap-raise rule, a re-parse, a model change), so a marker whose effective expected version
did not change (a dataset-wide marker, a marker that outlived a reparse) never re-runs a failed row or spends VLM
calls. A live row stays the no-op. Amends `design.md` Q5 ("neither the sweep nor the claim ever re-plans") and Q8
("the sweep never calls plan mode") to: the marker pass plans pending markers only; rows are never re-planned.

Stated residual: A→B→A where the A row had failed (e.g. capped) leaves the document with B's groups and stamp while
the config says A; the fork would re-run A and, at the same cap, fail the same way. Recovery as for any failed row
(cap raise, re-parse).

Cost: one plan (source read up to 128 MiB, `PlanBudget` 170 s) per marker, sequential in the marker goroutine. A
dataset-wide change of N documents drains over ⌈N/100⌉ passes; the purge sweep runs on its own goroutine and is not
delayed (M25). Not measured; stated risk (§6).

F9 drops out: no plan runs inside the PATCH request any more.

## 4. Call-cap fix (sidecar)

Lab-side, no vendored change: `bounded_adjudicator` stops counting around `_adjudicate_candidate`; per call it
first returns `("error", None)` when `stats.stopped` (as today), else builds a **fresh** bundle proxy (candidates run
one at a time, the loop at `artifact_enrichment.py:1173`) and passes it as `bundle`. The proxy's `async_chat`, under
`stats._lock`: when `calls >= cap` it sets `stopped`, `stopped_at_cap` and its own `blocked` flag and **returns** an
`ERROR_PREFIX` string (never raises: the vendored `except Exception` at `:1085` would turn any exception into an
`error` decision anyway); else `calls += 1` and delegates. After `original` returns, the wrapper counts `errors += 1`
and sets `stopped` only when the decision is `error` **and the proxy was not blocked** (r1 F3: Go classifies errors
before the cap flag, `enrich.go:454`, so a counted cap block would end the row `lane: error`, which the cap-raise rule
never re-queues). A candidate that returns `abstain`/`no_crop` before the chat call, or `error` for an unreadable
crop, never spends the cap. Stop-on-error on a real error stays. When the fork fix
`4bc50dfe7` (invariant 212) is re-vendored, the wrapper collapses into the fork's `take_call` path (register RC-46
"Lab" line); recorded in the vendored-change record, no vendor edit in S6.
Alternative for the reviewer: re-vendor `4bc50dfe7` now. Rejected for S6: it is undeployed in production and widens
the slice into a re-vendor (CANONICAL/provenance/verify).

## 5. Shape table (one pin per cell; each mutation-tested)

| # | Input shape | Path | Expected |
|---|---|---|---|
| M1 | PATCH changes an enrichment key on a DONE doc | W-a | marker in the config tx; config and marker both or neither (inject a callback error → neither) |
| M2 | PATCH changes no enrichment key | W-a | no marker |
| M3 | two PATCHes | W-a | one marker, `retry_count` 0 after the second |
| M4 | dataset update changes a key | W-b | markers for every document of the dataset, none for another dataset |
| M5 | dataset update, no key change | W-b | none |
| M6 | marker, COMPLETED parse, enabled, stored ≠ expected | pass | row created + published, marker deleted |
| M7 | marker, parse RUNNING (lease free) | pass | marker untouched, `retry_count` 0 |
| M8 | marker, lease held | pass | untouched, not an attempt |
| M9 | marker, FAILED/STOPPED/no task | pass | deleted, no row |
| M10 | marker, plan says disabled | pass | deleted, no row |
| M11 | marker, stored == expected | pass | deleted, no row |
| M12 | marker, `ErrNotAdmitted` | pass | deleted + warning |
| M13 | marker, transient error ×3 | pass | `retry_count` 1,2 then deleted + exhausted warning |
| M14a | PATCH before the run's config read → parse → pass | W-a + parse + pass | the parse's row has the new version; the pass's create is a live-row no-op; marker deleted |
| M14b | PATCH between the run's config read and its purge → parse completes with the old-version row → pass | W-a + parse + pass | marker survived the purge; new-digest row, the parse's row superseded (or left terminal if it already finished) |
| M15 | change lands between the pass's read and its write: during a success delete, an attempt `+1`, a NotAdmitted delete; same-millisecond refresh | pass | marker kept with the new revision, `retry_count` 0 |
| M16 | document delete | `DeleteByDocIDs` and the delete paths | marker gone |
| M17 | marker present, row kinds | supersede + sweep candidates + `PurgeDocument` | marker never selected, superseded or purged |
| M18 | 100 markers left alone (RUNNING / lease held) ahead of one eligible | pass | the eligible one is planned within the cursor's cycle |
| M19 | A→B→A, the A row completed (1), B completed (1) | marker pass `Create` re-arm | A row back to 0, unpublished, retry 0; B row stays 1 (r2 N2) |
| M20 | A→B→A, the A row superseded (-1), B live | marker pass `Create` re-arm | A row back to 0; B row superseded |
| M20a | marker whose expected version equals an existing capped / lane-error / exhausted / refused / retryable / abandoned row (one cell each) | marker pass `Create` | row untouched (progress, cause, retry_count, published), marker deleted, no publish |
| M20b | parse-path `Create` on an existing row at 1 and at -1 superseded | parse path, no option | row untouched (P6 kept) |
| M20c | the same marker written twice (dataset update twice, nothing changed) | W-b ×2 + pass | one plan, no row changes, marker deleted |
| M21 | Create commits, publish fails | pass | marker deleted; row unpublished, the row sweep publishes it |
| M22 | document deleted / COMPLETED with empty generation | pass | marker deleted, no attempt counted |
| M23 | shutdown during a plan | pass | marker untouched, not an attempt |
| M24 | dataset change with a document-level opt-out; a dataset-owned VLM model; an unchanged effective version | W-b + pass | markers written; opt-out and unchanged documents cleared by `stored == expected` / disabled |
| M25 | marker pass slow (plan stub blocks) | goroutines | the purge pass still runs on its ticker |
| C1a–c | cap K with K candidates of < 2 members / crop-count mismatch / missing crop, then one unanswered | sidecar, the **real** vendored `_adjudicate_candidate` | the unanswered one is asked (calls == 1), errors 0 |
| C1d | an unreadable (existing) crop first, then one unanswered | sidecar, real vendored code | calls 0, errors 1, the later candidate not called (stop-on-error), row `lane: error` (r2 R2-2) |
| C2 | cap reached on real calls, more candidates | sidecar + Go classify | errors == 0, `stopped_at_cap`, row `lane: capped`; a cap raise re-publishes it (P61 shape) |
| C3 | first real `error` | sidecar | stop-on-error unchanged, `lane: error` |

API: the existing PATCH tests that assert the synchronous `Queue` (S4) are replaced by M1–M3; the
`startForkEnrichmentBackfill` test (if any) is deleted with the function.

## 6. Risks

- REGRESSION class (new machinery): dataset-wide markers plan N documents sequentially in the marker goroutine
  (100 per pass); plan cost per document not measured. The purge pass is not delayed (own goroutine, M25).
- REGRESSION class: the marker deletion after `Create`, the revision guard and the `Create` re-arm are new
  invariants; pins M6, M15, M19–M21.
- PRE-EXISTING vs the fork, recorded (r1 F8): the fork's re-sweep also re-enriches every DONE document after a
  vendored enrichment-version constant bump (`vision_rag.py:219-233`); markers are written only by config changes, so
  in the lab a re-vendor that bumps the version needs a re-parse (or a dataset config round-trip) of the affected
  documents. The re-vendor checklist gets that line.
- Not verified: the upsert and keyset SQL on MySQL (SQLite unit tier only), as for S4.
- PRE-EXISTING/stated: DISABLE retains existing groups (the fork's choice).

## 7. Changes to `design.md` in the same slice

- §1 non-goal "the fork's resweep loop" gets the qualification: config-change backfills are covered by the
  event-driven marker (S6); a version-constant bump is not (§6, r1 F8).
- Q5 / Q8 amendments of §3 above; §3.1 step 2 "the backfill … re-plans once" → "the marker pass plans".
- §7: the F6, `vlm_model_ref` residual and F9 rows → closed by S6 (pins named); new rows for the §6 risks.
- §5 A2/A3: the backfill is the dataset update's marker; A3's "backfill enqueue" = the dataset update with the model.
- `docs/develop/go_lab_rebase_prompt.md:1793` (stale "no lab queue") fixed in the merge.
