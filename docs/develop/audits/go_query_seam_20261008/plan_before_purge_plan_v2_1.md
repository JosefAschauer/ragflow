# Plan-before-purge — plan v2.1 amendment (2026-10-09)

Amends `plan_before_purge_plan_v2.md` (v2, `c5ec06dea`). This is not a rewrite: every section of v2 that this
file does not replace stays in force. For each finding of `review_plan_before_purge_v2.md` (SHIP WITH FIXES,
11 findings; Codex DO NOT SHIP) this file quotes the v2 text it replaces, gives the new text, and lists the pins it
adds or changes with the mutation each must fail under.

Branch `spike/go-qdrant-rc1` at `52192f7cf`. No code was changed, no test was run, and nothing was written to the lab
or production for this amendment (a read-only production export ran from this repository at the same time).
Verification at `52192f7cf`: reads of every span cited below; codegraph `callers` for `TransitionTaskToRunning`
(its only non-test caller is `handleAndExecute`), `publishSyncDocument`, `newDatasetDocument` and `Guard.covers`
(only caller `GuardForkDocuments`); Serena `find_referencing_symbols` for `handleAndExecute` (non-test reference:
`workerLoop`, `ingestion_service.go:677`); `go list` for the import graph of the new cross-package pin (A1).

## 0. Finding → section map

| Review # | Topic | Decision | v2 sections replaced or extended (this file) |
|---|---|---|---|
| 1 | A queued task can go RUNNING during batch admission (E2) | **Closed in this slice**: the ingestor takes a fork document's lease before it changes the task's status | §2.3 "Effects" (A1.2), §5.1 L32 batch bullet and L24 run side (A1.3), §4.2 pin `TestForkReparseHoldsOneGuardAcrossAdmissionAndClears` + two new pins (A1.4), §7 step 3 (A1.5) |
| 2 | `CheckAdmitResult` contradicts `admission()` | Adopted: copy plan mode's result check | §2.2.3 (A2.1), §4.5 `TestCheckAdmitResult` (A2.2) |
| 3 | `Guard.Holds` via `covers` is false under `WithGuard` | Adopted: `Holds` on the guard's targets only | §2.4 (A3.1), §2.3 last bullet (A3.2), §4.2 pins (A3.3) |
| 4 | The old hash on a row naming new bytes; missing enqueue end state | Adopted, in a stronger position: the hash is NULL from the attempt's first row write until the commit; new rows for the enqueue end states | §2.5.2 R2, steps, end-state table (A4.1–A4.3), §4.3 (A4.4) |
| 5 | User-controlled name/shape violations kill the frame | Adopted: per-document `invalid` answers inside the result frame; `fatal` only for protocol errors | §2.2.2 (A5.1), §2.2.3/§2.3 mapping (A5.2), §2.8 window text (A5.3), §4.4/§4.5/§4.6/§4.7 (A5.4) |
| 6 | Sync insert stores a hash | Adopted: insert with NULL; pin corrected; syncer case recorded | §2.5.2 insert path (A6.1), §2.6 (A6.2), §4.3 (A6.3), L32 (A12) |
| 7 | Orphans outside §2.5.3's reach; no crash rows | Narrowed and recorded: retirement moves to "after the publish", which closes failure-chain orphans; crash and RUNNING-skip orphans recorded; reconciliation rejected | §2.5.3 (A7.1), end-state table (A4.3), §6 Q7 (A7.2), §4.3 (A7.3), L32 (A12) |
| 8 | `apply_kb` persisted before admission would survive a refusal | Adopted: in-memory overlay into the admission inputs; persisted only after admission, in the fork's slot | §2.8 `apply_kb` paragraph (A8.1), §7 merge order (A8.2) |
| 9 | OSS `GetObjectMeta` does not exist | Adopted: `HeadObject` through `resolveBucketAndPath` | §2.1.4 (A9.1), §4.5 (A9.2) |
| 10 | Hash written after the enqueue changes the run's plan digest input | Recorded as a lab deviation (L32 + CANONICAL.md) | §2.5.2 (A10.1), records (A10.2) |
| 11 | Validate pool missing from the memory sum | Adopted: step 0 measures the validate worker and the sum includes it | §7 step 0 (A11.1) |
| N1 (new) | A clear that fails after the purge keeps the old hash; a source reverted to it is then skipped | Fixed by A4 (same write) | A4.1, A4.4 |
| N2 (new) | v2's end-state table says "no task" after an enqueue error; a broker-publish failure leaves a FAILED task | Corrected | A4.3 |
| N3 (note) | §2.5.3 "no other row can name a staged key" is literally false (review note) | Wording fixed | A7.1 |

## 0.1 Review claims: adopted, refined, rejected

Every finding's substance was confirmed in the code. Refinements:
- **#1.** Confirmed: `handleAndExecute` writes `TransitionTaskToRunning` (`ingestion_service.go:503`) before
  `leaseForkRun` (`:554`); a busy lease only drops the in-process claim (`:556`). E1 is unaffected, as the review
  says: `Ingest` skips documents with an active task (`document_ingest.go:74-99`), so a queued document is never in
  E1's batch. E2 is affected: `AssertIngestionTasksTerminal` passes CREATED/SCHEDULED (`document_parse.go:114-127`).
  The decision is to close it (A1); the review's alternative (record a residual) is not taken.
- **#4.** The review places the NULL in the publish write. A1-independent verification found a second case the
  publish-write position misses (N1): the update path's clear can fail **after** `forkGuard.Purge()` (task-state
  purge, `DeleteIfTerminal`, counters, engine deletes, `document_parse.go:156-221`) with the row still carrying the
  committed hash H0; if the source reverts to H0 before the next sync, every skip layer treats the document as
  current, and it stays without its fork output. One write closes both: the update path writes `content_hash = NULL`
  before `StartParseDocuments`, and the publish write leaves the hash alone (A4.1). The cost is that a refused sync now
  changes one column (the hash marker) instead of none.
- **#4, enqueue end states (N2).** v2's "enqueue … purged, no task" is wrong for two of the three enqueue failures:
  a broker publish error marks the new task FAILED ("Task publish failed.", `settlePublishFailure`,
  `ingestion_task_service.go:742-753`); only an `ensureRunIdentity` error rolls the task row back (`:647-652`). A
  `markScheduledAfterPublish` error comes after the broker has the message (`:654-658`, `:681-713`), so the task is
  CREATED (or already SCHEDULED/RUNNING by a worker) and will run. All three are rows in A4.3.
- **#4, skip layers.** There are three, not two: the connector's own selection (e.g. `s3.go:499-502` re-emits a
  document whose stored fingerprint is `""`), `SyncRunner.processDocument` (`sync_runner.go:406`) and `Upsert`'s
  equality (`sync_document.go:71`). NULL misses all three: `GetFingerprintsByIDs`/`ListFingerprintsBySourceType` map
  NULL to `""` with the key present (`sync_document_id_resolver.go:110-147`), so id resolution (legacy vs new id,
  `:65-83`) does not change, and `""` never equals a non-empty fingerprint. A connector that selects only by time
  window and not by fingerprint re-emits a document only per its own checkpoint; that is upstream behaviour, not
  changed here, and "the next sync retries" means "the next time the connector emits it" (recorded in L32, A12).
- **#5.** Confirmed reachable: `UpdateDocument` → `updateDocumentNameOnly` with no name validation
  (`document_crud.go:117-150`). The "worker kill" part was SUSPECTED by the review because v2 was ambiguous; v2's
  §2.2.2 "Failures: `fatal`" together with "a `BoundaryError` for the whole frame" reads as a kill, and A5 removes the
  ambiguity.
- **#6.** Confirmed: `newDatasetDocument(..., blob)` sets `ContentHash` (`document_upload.go:355-356`). Refinement of
  the fingerprint-less case: whether the skip path then re-parses depends on which enqueue failure happened: after an
  `ensureRunIdentity` error there is no task row and `ensureSyncDocumentPostWrite` parses without delete (recovers);
  after a broker publish error a FAILED task row exists and it returns early (`sync_document.go:215-221`), so the
  document is never parsed. A6 removes the dependency on that distinction.
- **#7.** Confirmed. The fix chosen differs from both of the review's options; see A7 for why.
- **#10.** Confirmed: `chunking_config.content_hash` is a plan input (`runner.go:559`, `canonical_plan.py:24`, `:84`).
  Refinement: the digest is written to the ledger row only (`runner.go:274-276`); `ledgerID` does not include it
  (`:597-600`) and no Go code reads `Digest` (grep of `internal/ingestion`).
- **#11.** Refinement: no measurement of the validate worker's RSS exists in the repository (`f_b_report.md` records
  the protocol, not its memory), so step 0 measures it (A11).

Rejected alternatives (each offered by the review as an option, not a finding):
- **#1 "re-record #5(b) as a residual".** Rejected: the close is a reorder inside one function with no new state
  (A1.1), and the residual would keep a partial-batch outcome in E2.
- **#6 "let a row with no committed hash and no output re-parse without delete".** Rejected: it adds a second
  re-parse mode keyed on an output heuristic (counters, ledger rows, task status) for a path the lab cannot run (no
  connector, no syncer service, §2.6). The syncer case is recorded instead (A6.2) and disappears when the syncer gets
  `Admitters`.
- **#7 "reconciliation (list `sync/<source>/.staged/*/<doc_id>*` keys not named by the row or file row)".** Rejected:
  `storage.Storage` has only `ListObjects(bucket)` over the whole dataset bucket (`internal/storage/types.go:83`), and
  any listing races an in-flight `Upsert` of the same document in another process, whose staged object exists before
  its publish write names it; removing it would delete a source a row is about to name. The parse lock is in-process
  only (`lockDocumentParse`).
- **#10 "pass the incoming hash to the run explicitly".** Rejected: the task message carries only `task_id`/`task_type`
  (`common/task.go:41-44`); a hash on the task row would be a schema change on both ORMs (AGENTS.md shared schema) for
  a value no reachable reader uses (L20).

## A1. Finding 1 — close it: the ingestor leases before it moves a fork task to RUNNING

### A1.1 Decision and why it is sound

`handleAndExecute` (`ingestion_service.go:458-588`) gets a new order for ingestion tasks:
1. `GetTask(taskID)` (read only). `ErrTaskNotFound` → ack, as today; any other error → nack, as today's transition
   error.
2. `leaseForkRun(task)` (unchanged function, `fork_document.go:249-261`): for a dataset with a fork profile it takes
   the run lease, otherwise it is a no-op. It runs for **every status** of an existing fork-profile task, not only
   for CREATED/SCHEDULED: limiting it to the statuses read in step 1 would leave a race (read FAILED, a retry flips it
   to CREATED via `createAndEnqueueWithKBCache` `:613-638`, the transition then moves it to RUNNING without a lease).
   - `ErrLeaseUnavailable` → `renewDuplicateHandle`; no claim was taken, no status written.
   - other error → nack; nothing written.
   - acquired → `defer releaseRun()`; the run context is the lease's, as today.
3. `TransitionTaskToRunning` and the status switch, unchanged; the terminal and STOPPING outcomes ack with the lease
   released by the defer.
4. RUNNING case: `ReloadAndValidateRunIdentity` → `claimTask` (a failed claim now also releases the lease, then
   renews) → `PrepareValidatedRun` → execute, unchanged. The second `leaseForkRun` call in the RUNNING case goes.

Why it closes the finding: every write that moves a fork-profile task to RUNNING now happens under that document's
lease. While `PrepareForkReparse`'s guard holds the leases (v2 §2.3 step 1, until `Ingest`/`Parse` returns), a
delivery of a queued task of the request renews its broker lease and leaves the task CREATED/SCHEDULED; the clear
then supersedes it (`document_parse.go:160-166`) under the same lease. A delivery that took the lease **before** the
guard makes `GuardDocumentsByID` fail with `ErrLeaseUnavailable`, so the request is refused with nothing changed.

What else changes, all for fork-profile documents only (a dataset without a profile reads one more task row and
otherwise runs exactly as today):
- A redelivered STOPPING task whose document lease is held (the owning run, a purge or a request guard) is renewed
  instead of being finalized STOPPED by the transition (`ingestion_task_service.go:255-269`); the owner or a later
  redelivery finalizes it. Under a live owner this is the better order: today the transition finalizes STOPPED while
  the owner may still write.
- A stale message for a terminal task of a leased document is renewed and acked on a later delivery instead of at
  once. `InProgress` consumes no delivery count (review, "Verified clean").
- The sweep (`fork_document.go:343`) holds the same lease, so a retry's delivery during a sweep purge now waits
  instead of flipping the task to RUNNING and then meeting the lease.
- L24's guarantee "a duplicate delivery never resets the document under a running owner" holds: the lease still
  precedes `PrepareValidatedRun`, and a running owner holds it.

Existing tests that keep passing unmodified (read, not run): `TestForkRunLeaseDispositions`
(`fork_document_test.go:203-238`: SCHEDULED task, busy → 0/0/1, unreachable → 0/1/0, claim free afterwards),
`TestHandleAndExecute_TaskNotFoundAcks`, `…StartRunningTransientErrorNacks` (the closed DB fails the new
`GetTask` first: still one nack), `…DocumentDuplicateClaimRenewsLease` (no profile, unchanged path), the redelivery
tests (`fork_redelivery_test.go`, acquirable fake lock).

### A1.2 Replaces v2 §2.3 "Effects", first bullet

> Each clear's `GuardForkDocuments` finds the enclosing guard in the context and reuses its leases (`covers`,
> `purge.go:238-242`); only the request's guard releases them. No fork run can start between the verdict and the
> purge of any document of the request, and a CREATED/SCHEDULED task cannot go RUNNING during the admission (#5 (b)):
> a delivery that meets a held lease releases its claim and renews its broker lease (`ingestion_service.go:554-558`).

New text:

> Each clear's `GuardForkDocuments` finds the enclosing guard in the context and reuses its leases (`covers`,
> `purge.go:238-242`); only the request's guard releases them. No fork run can start between the verdict and the
> purge of any document of the request, and no task of a guarded document changes status: the ingestor takes a
> fork-profile document's lease before `TransitionTaskToRunning` (A1.1, L24), so a delivery that meets the request's
> lease renews its broker lease and leaves the task CREATED/SCHEDULED, and the clear supersedes it after admission. A
> delivery that took a lease before the request makes the guard fail with `ErrLeaseUnavailable`; the request is
> refused with nothing changed.

### A1.3 Records

**L32 batch bullet** (v2 §5.1). Replaces:

> Batch routes (E1 `Ingest` with delete, E2 `ChunkService.Parse`) take one guard for all their fork documents
> (`GuardDocumentsByID`) **before** admitting, admit every document under it within one absolute deadline, and pass
> the guard to the loop with `WithGuard`; each clear reuses its leases.

with:

> Batch routes (E1 `Ingest` with delete, E2 `ChunkService.Parse`) take one guard for all their fork documents
> (`GuardDocumentsByID`) **before** admitting, admit every document under it within one absolute deadline, and pass
> the guard to the loop with `WithGuard`; each clear reuses its leases. Because the ingestor leases a fork document
> before it moves the task to RUNNING (L24), no queued task of the request starts or changes status while the request
> holds the guard, so a batch is either refused whole or started whole.

**L24 run side** (`docs/develop/go_lab_rebase_prompt.md:649-651`). Replaces:

> Run side. A fork-profile delivery takes the lease in `handleAndExecute`'s RUNNING case, after
> `claimTask` and before `PrepareValidatedRun`, so a duplicate delivery never resets the document
> under a running owner. Each delivery uses a unique owner token.

with:

> Run side. A fork-profile delivery reads its task and takes the lease before
> `TransitionTaskToRunning`, for every status, so no task of a fork-profile document moves to RUNNING
> (or is finalized from STOPPING) while a run, a purge or a re-parse request holds the document. The
> claim (`claimTask`) and `PrepareValidatedRun` follow under the lease, so a duplicate delivery never
> resets the document under a running owner. Each delivery uses a unique owner token.

and, in the first sub-bullet, "the delivery releases its claim and renews its broker lease" becomes "the delivery
renews its broker lease; it has written no status and taken no claim". The second sub-bullet ("Any other lease error
… nacked, as upstream does for a failed `TransitionTaskToRunning`") becomes "Any other lease error (task read,
profile read, no Kvrocks, acquire error): the message is nacked with nothing written". Anchors: `handleAndExecute`.

### A1.4 Pins

| Pin | Package | Asserts | Mutation that must fail it |
|---|---|---|---|
| `TestForkDeliveryLeasesBeforeTheTaskRuns` (new) | `internal/ingestion/service` | Fork-profile dataset, task CREATED and (sub-case) SCHEDULED. Busy lease → task status in the DB unchanged, `inProgress` 1, no ack/nack, `runDocumentTask` not called, claim free. Acquirable lease: the fake lock's `AcquireWithin` reads the task row and records its status, which is CREATED/SCHEDULED (the lease precedes the transition); the run then sees RUNNING. A COMPLETED task under a busy lease is renewed, under a free lease acked with the lease released once. Non-fork dataset: no lock call, today's outcome. | restore `TransitionTaskToRunning` before `leaseForkRun` (busy case leaves RUNNING; acquire records RUNNING) |
| `TestForkBatchReparseKeepsAQueuedDeliveryWaiting` (new, the review's scenario) | `internal/ingestion/service` (package-internal test, so it can call `handleAndExecute`; it imports `internal/service/chunk`, whose dependencies do not include `ingestion/service`, `go list`, so no cycle) | E2 through the exported `ChunkService.Parse` with the real `PrepareForkReparse`: fork dataset with documents A (COMPLETED) and B (COMPLETED output plus a SCHEDULED task). An exclusive in-memory `RunLocks` fake (one holder per document key), fake `Purgers`, fake task publisher. The fake `Admitters`' `Admit` calls `ingestor.handleAndExecute` on B's queued task message, then admits both. Asserts: B's task was still SCHEDULED after that delivery (`inProgress` 1, no run); `Parse` succeeds; both documents purged and enqueued once; B's old task superseded then deleted and a new one created. | restore the transition-before-lease order (B goes RUNNING, B's clear refuses at `document_parse.go:145` after A was purged: `Parse` fails) |
| `TestForkReparseHoldsOneGuardAcrossAdmissionAndClears` (v2 §4.2, changed) | `internal/service/document` | v2's lease assertions unchanged. Its last sentence "A fake delivery attempted during the loop meets `ErrLeaseUnavailable`" is **removed** here: a delivery that only calls `HoldRunLease` cannot show the status transition (review #1); the two pins above carry it through the real `handleAndExecute`. | unchanged from v2 |

### A1.5 Order of work

v2 §7 step 3 gains: "`internal/ingestion/service`: `handleAndExecute` reorder (A1.1) + A1.4's two pins". L24's text
(A1.3) ships in the same commit.

## A2. Finding 2 — `CheckAdmitResult` copies plan mode's check

### A2.1 Replaces v2 §2.2.3, first bullet, the clause

> `vision` ⇔ `vision_settings` present with exactly the four
> `VISION_SETTING_KEYS`; `vision_settings` absent when `refused` is non-empty; unknown fields refused.

with:

> each verdict has exactly the keys `doc_id`, `invalid`, `refused`, `vision`, `vision_settings`, `toc` (A5.1);
> `vision_settings` is always present and either `null` or an object with exactly the four
> `vision_quantization`, `vision_sparse_mode`, `vision_sparse_model_id`, `vision_retrieval_id` keys whose values pass
> the same `validVisionSettings` check as plan mode (`plan.go:121-124`, `:146`); `vision` ⇔ `vision_settings` non-null,
> as `serialize_plan_result` (`canonical_plan.py:436-439`) and `CheckPlanResult` require; `refused` may be non-empty
> beside non-null settings (`admission()` keeps `vision_admission`'s settings when another stage refuses,
> `canonical_plan.py:351-417`); unknown fields refused. Go reads `vision_settings` only for a document that is admitted
> (`invalid` null and `refused` empty).

The validation helpers `exactObject`, `validVisionSettings` and `identifier` are shared with `plan.go`, not copied.

### A2.2 Pins

`TestCheckAdmitResult` (v2 §4.5) replaces "`vision` ⇔ `vision_settings` with exactly the four keys, absent when
refused" with: accepts `refused: ["visual_graph"]` with `vision: true` and four-key settings (the labdata §7.1 case);
rejects `vision: true` with `null` settings, `vision: false` with settings, a missing `vision_settings` key, settings
with a fifth key or a non-string value. Mutations: add v2's "absent when refused" clause (the visual_graph case
fails); accept `vision` without settings; accept a fifth key. `AdmitModeTests` (v2 §4.6) already asserts admit
equals `plan()` over the corpus, which includes a vision document with `visual_graph_enabled`; v2.1 names that case
explicitly. `TestAdmitPoolThroughTheRealWorker` (v2 §4.7) already sends the 30-page PDF with `visual_graph_enabled`
true; it now also asserts `vision` and the four settings on that refused verdict.

## A3. Finding 3 — `Guard.Holds` on the targets only

### A3.1 Replaces in v2 §2.4

> (`Guard.Holds(docID)` = non-empty targets and `covers([]string{docID})`; the empty `&Guard{}` of a
> non-fork dataset answers false without another read)

with:

> (`Guard.Holds(docID)` = `docID` is one of the guard's targets. It does not look at `release`: the nested guard
> `GuardForkDocuments` returns under `WithGuard` has the targets and no `release` (`purge.go:238-242`), and it holds the
> document through the enclosing guard. The empty `&Guard{}` of a non-fork dataset has no targets and answers false
> without another read. `covers` keeps its meaning, "an enclosing guard that can lend these leases", and is not used by
> `Holds`.)

### A3.2 Replaces v2 §2.3 "Effects", last bullet

> A clear of a document the token does not admit (the token covers only its documents) runs the per-document check
> (§2.4); in these routes that never happens because the token covers every guarded document.

with:

> A clear of a fork document the token does not admit runs the per-document check (§2.4), whether the document is held
> by the clear's own guard or by an enclosing one (`Holds` reads the targets only). In E1 and E2 the token admits
> every guarded document, so the check is a safety net for a token gap (a caller passing `WithGuard` without an
> `Admission`, or a `Merge` defect), which then admits or refuses before the purge.

### A3.3 Pins

| Pin | Asserts | Mutation |
|---|---|---|
| `TestGuardHoldsItsTargetsUnderAnEnclosingGuard` (new, `internal/ingestion/forkrun`) | `GuardDocumentsByID` over A, B; inside `WithGuard`, `GuardForkDocuments(B)` returns a guard with `Holds(B)` true and `Holds(C)` false; `&Guard{}` holds nothing. | define `Holds` as `covers([]string{id})` |
| `TestAdmissionTokenGapUnderTheBatchGuardAdmitsOrRefuses` (new, `internal/service/document`) | Batch guard over A and B with `WithGuard`, a token that admits A only; `StartParseDocuments(B, {RerunWithDelete, Admission: token})` → the fake admitter is called for B while the fake lease is held; a refusing verdict → `ErrNotAdmitted` naming B, `purger.docs` without B, B unchanged. | define `Holds` via `covers` (no admission call, B purged); `Admits` true for any id |
| `TestAdmissionTokenCoversOnlyItsDocuments` (v2 §4.2) | Unchanged (B outside the outer guard, own lease). | unchanged |

## A4. Finding 4 (and N1, N2) — the hash is NULL while an attempt is open

### A4.1 Replaces v2 §2.5.2 R2

> - **R2 — `content_hash` is the commit marker, written last**, after the parse start succeeded (or after the publish,
>   without `auto_parse`). Until then the row's hash differs from the source's fingerprint, so the next sync calls
>   `Upsert` again (both skip layers key on the hash).

with:

> - **R2 — `content_hash` is the commit marker: NULL from the attempt's first row write until the commit, which writes
>   the new hash last**, after the parse start succeeded (or after the publish, without `auto_parse`). The update path
>   writes the NULL before `StartParseDocuments` (step 2b), so it is already NULL when the clear purges and when the
>   publish names the new object; the insert path inserts the row with NULL (A6). While NULL, all three skip layers
>   miss: `Upsert`'s equality needs a non-nil hash (`sync_document.go:71`), the resolver maps NULL to `""`
>   (`sync_document_id_resolver.go:110-147`, key present, so id resolution is unchanged) and `""` never equals a
>   fingerprint (`sync_runner.go:406`), and fingerprint-selecting connectors re-emit a `""` document (e.g.
>   `s3.go:499-502`). So the next sync calls `Upsert` again, **also when the source has reverted to the last committed
>   content**: a row that names new bytes, or whose output was purged, is never taken as current.

### A4.2 v2 §2.5.2 update-path steps

Insert after step 2 ("Build `next` … Nothing is written yet."):

> 2b. **Invalidate:** `UpdateByID(content_hash = NULL)` (R2). This is the only write before the parse start.

Step 4 ("`publish(ctx)`: one `UpdateByID` of `name`, `size`, `type`, `suffix`, `source_type` and `location` …")
stays as written: the publish write does not touch `content_hash` (it is NULL since 2b). Step 5 ("Commit:
`UpdateByID(content_hash)` (R2).") stays. v2's sentence after the table "A refused sync therefore changes nothing"
becomes "A refused sync therefore changes nothing but the hash marker (NULL)"; the sentence "The cost: a refusal
that does not change … repeats at every sync" gains "including after the source reverts to the committed content".

### A4.3 Replaces the v2 §2.5.2 end-state table (update path)

v2's table (plan:419-428) is replaced whole. Columns as in v2; "hash" is the row's `content_hash`. Retirement is the
A7 position (after the publish).

| Fails at | Row | Objects | Prior output | Next sync |
|---|---|---|---|---|
| staging (`Put`) | unchanged, old hash | none staged | kept | skipped if the source reverted, else retries |
| the invalidation write (2b) | unchanged, old hash | staged object removed | kept | as above |
| address check, RUNNING/STOPPING, busy lease, admission refusal, stat (before the purge) | unchanged, hash NULL | staged object removed | **kept** | retries (also after a reversion) |
| clear after the purge (task state, `DeleteIfTerminal`, counters, engine) | unchanged, hash NULL | staged object removed | partly or fully purged | retries; the clear is idempotent (N1: v2 kept H0 here, and a reversion to H0 left the document purged and skipped) |
| the publish write | unchanged, hash NULL | staged object removed | purged | retries |
| file row or metadata (after the publish write) | new fields and location, hash NULL | new object kept (the row names it); prev retired unless the file row still names it (A7) | purged, no task | retries with a fresh object |
| enqueue: `ensureRunIdentity` error | as above | as above | purged, no task (the created row is rolled back, `ingestion_task_service.go:647-652`) | retries |
| enqueue: broker publish error | as above | as above | purged; task FAILED "Task publish failed." (`settlePublishFailure`, `:742-753`); no ledger rows, so the sweep does nothing | retries: the clear deletes the FAILED task |
| enqueue: `markScheduledAfterPublish` error **after** the broker publish (`:654-658`, `:681-713`) | as above | as above | purged; task CREATED (or SCHEDULED/RUNNING if a worker already took it), message in the broker, so the run reads the new object and may complete | retries: the clear supersedes a CREATED/SCHEDULED task, refuses a RUNNING one (next sync again), or re-parses after COMPLETED (one redundant run) |
| the hash write (commit) | as above, task queued | as above | new run queued | retries once more, as the previous row |
| crash after `Put`, before the publish write | unchanged; hash NULL if 2b ran | **staged object orphaned** (the deferred `Remove` never runs) | kept, or purged if the crash followed the purge | retries; orphan recorded (A7) |
| crash after the publish write, before retirement | new location, hash NULL | **prev orphaned** (the next attempt's prev is the new key) | purged | retries; orphan recorded |
| crash after retirement, before the commit | new location, hash NULL | none orphaned | purged, task per the enqueue rows | retries |
| crash after the commit | committed | none orphaned (A7 retires before the commit) | new run queued | none needed |

Insert path: as v2 (plan:413-417) with A6's NULL; its failure rows equal the update rows from "file row or metadata"
down, without a prior output and without prev.

### A4.4 Pins (v2 §4.3)

| Pin | Asserts | Mutation that must fail it |
|---|---|---|
| `TestSyncUpsertRefusedReparseChangesNothing` (changed) | v2's assertions, except `content_hash`: NULL instead of H0. | v2's mutations; and drop the invalidation (hash stays H0) |
| `TestSyncUpsertSourceReversionReparses` (new; review #4 and N1) | Two sub-cases on a committed B0/H0 document with `auto_parse`: (a) a metadata write error after the publish (row names B1); (b) an engine `DeleteChunks` error after the purge (row names B0, output purged). Each: `Upsert` fails, row hash NULL, and `GetFingerprintsByIDs` returns `""` for it. Then the source reverts to B0 (fingerprinted: `Fingerprint = H0`; fingerprint-less: blob B0): the next `Upsert` is not skipped, re-parses with delete, names an object whose bytes are B0, enqueues, commits H0. | drop the invalidation (both sub-cases are skipped); in (a) write the old hash back in the publish |
| `TestSyncUpsertEnqueueErrorAfterBrokerPublish` (new; review #4) | Fake publisher accepts the message; a GORM callback fails the CREATED→SCHEDULED update of `ingestion_task`. `Upsert` returns the error; the task row is CREATED; one message published; the row names the new object, which exists; hash NULL. Second `Upsert`: supersedes the CREATED task, enqueues once more, commits H1. | write the hash in the publish (the second `Upsert` is skipped) |
| `TestSyncUpsertBusyParseStartChangesNothing`, `TestSyncUpsertFailureAfterPublishKeepsTheSource` (v2) | Unchanged, except the row's hash after the failure is NULL. | unchanged |

## A5. Finding 5 — per-document `invalid` answers; `fatal` only for protocol errors

### A5.1 Replaces in v2 §2.2.2

The sentence

> Any violation is a `BoundaryError` for the whole frame (a caller bug), not a
> refusal.

is replaced by:

> **Per-document violations are answered, not fatal.** A `BoundaryError` raised while checking one `documents[i]`
> entry (its `scope` against the frame, `check_doc`, `check_chunking`, `check_source_name(doc["name"])`) is answered
> for that document as `invalid: "<code>"` (the error's fixed code, e.g. `source_name`, `doc_type`, `doc_config`),
> and the other documents get their verdicts. The document name and parser fields are user data
> (`PUT /api/v1/documents/:id` renames without validation, `document_crud.go:117-150`), so a violation there is a
> property of the document, like a refusal, not of the caller. The worker stays alive, as the validate worker answers
> request-level boundary errors (`canonical_validate.py:319-336`).

The bullet "Result frame: …" becomes:

> Result frame: `{"type":"result","request_id","verdicts":[{"doc_id","invalid":null|"<code>","refused":[…],
> "vision":bool,"vision_settings":{4 keys}|null,"toc":bool}]}`, one verdict per requested document, in request order.
> With `invalid` non-null the document was not judged: `refused` is `[]`, `vision` false, `vision_settings` null,
> `toc` false.

The bullet "Failures: `{"type":"fatal","code"}` with a fixed code, never exception text (as the validate worker)."
becomes:

> Failures: `{"type":"fatal","code"}` with a fixed code, never exception text, **only for frame-level protocol errors**,
> which only a Go caller defect can produce: a frame that is not `admit`, a bad `request_id` or `profile`, unknown or
> missing frame keys, a `source` key, `documents` not a non-empty list of at most `MAX_ADMIT_DOCUMENTS` objects with
> exactly `scope`, `doc`, `kb_parser_config`, `chunking_config`, mixed `tenant_id`/`kb_id`, or a duplicate `doc_id`.
> The worker writes `fatal` and exits; the pool restarts it (pool contract).

### A5.2 Go mapping (extends v2 §2.2.3 and §2.3)

`CheckAdmitResult` accepts `invalid` as `null` or an `identifier` and enforces the not-judged shape (A5.1).
`AdmitDocuments` turns a non-null `invalid` into a refusal of that document, collected with the stage refusals:
`document <id>: fork profile: request not admissible: <code>`, wrapping `ErrNotAdmitted`, so the request answers
`CodeDataError` naming the document and the code, and the whole batch is refused with nothing changed (v2 §6 Q2). The
run, which sends the same document to plan mode, would fail on the same check after its purge; admitting first keeps
the output.

### A5.3 Window text (v2 §2.8, rename bullet)

In "**the document's name, through `PUT /api/v1/documents/:id` (`UpdateDocument` → `updateDocumentNameOnly`,
`document_crud.go:118-152`), which takes no guard, …**" insert after "which takes no guard": ", and validates
nothing (any bytes, any length, any extension, so it can change the `.pdf` predicate and produce a name the shared
name rule rejects)". The PATCH rename (`validateDocumentName`, `document_dataset_update.go:463-488`) checks length,
extension and duplicates only, not `/`, `\` or control characters. A name made invalid after an admitted request is a
run-only failure (v2 §2.8 list).

### A5.4 Pins

| Pin | Asserts | Mutation |
|---|---|---|
| `AdmitModeTests` invalid-name case (sidecar, v2 §4.6) | One frame with three documents: `a/b.pdf`, `x\u0001.pdf`, and a valid one → verdicts `invalid: "source_name"` twice (not judged shape) and a judged verdict; the same worker then answers a second frame. A frame with a duplicate `doc_id` → `fatal`, exit. | raise the per-document error for the frame (the worker exits; no second answer) |
| `TestCheckAdmitResult` (A2.2, extended) | Accepts `invalid: "source_name"` in the not-judged shape; rejects `invalid` with a non-empty `refused`, with `vision: true`, or with a non-identifier code. | accept a judged field beside `invalid` |
| `TestAdmitDocumentsRefusesAnInvalidDocumentByName` (new, `internal/ingestion/forkrun`) | Fake admitter returns `invalid: "source_name"` for B → error wraps `ErrNotAdmitted`, contains `document B` and `source_name`; A's verdict does not make the batch pass. | treat `invalid` as admitted; return it as a non-refusal error (the route would answer `CodeExceptionError`) |
| `TestForkReparseRenamedDocumentIsRefusedByName` (new, `internal/service/document`) | E1 on a fork document renamed through `UpdateDocument` to `a/b.pdf`, fake admitter answering `invalid` → `CodeDataError` naming it and `source_name`; nothing purged. | same as above |
| `TestAdmitPoolThroughTheRealWorker` (v2 §4.7, extended) | A document named `a/b.pdf` → `invalid: source_name`; a following call on the same pool succeeds with zero worker restarts. | as the sidecar pin |

## A6. Finding 6 — the sync insert stores no hash

### A6.1 Replaces in v2 §2.5.2 insert path

> Insert path (a new row): `InsertDocument` (no location, no hash) →

with:

> Insert path (a new row): `newDatasetDocument` sets `ContentHash` from the blob (`document_upload.go:355-356`), so
> `insertSyncDocument` sets `doc.ContentHash = nil` before `InsertDocument` (no location, hash NULL, R2) →

and the last sentence "the row has no hash, so the next sync takes the update path and re-parses with delete" stays,
now true for both connector kinds. The other two callers of `newDatasetDocument` (`UploadEmptyDocument`,
`UploadWebDocument`, codegraph) are unchanged.

### A6.2 Extends v2 §2.6 (after "A new document synced into a fork-profile dataset is inserted and, with
`auto_parse`, queued without delete: …")

> If that first enqueue fails (§2.5.2 enqueue rows), the row has no committed hash, so every later sync takes the
> update path with delete, meets `ErrAdmissionNotConfigured`, and uploads and removes one staged object: in syncer
> mode such a document is never parsed until a syncer service with `Admitters` exists or a user re-parses it from the
> API (which admits it). Recorded in L32 (A12); no lab connector exists.

### A6.3 Pins (v2 §4.3)

| Pin | Asserts | Mutation |
|---|---|---|
| `TestSyncInsertFailureAfterPublishKeepsTheSource` (corrected) | Insert path with a broker publish error → the row exists, names an existing object, `content_hash` NULL, task FAILED. The next `Upsert` with the same blob and no fingerprint takes the **update path** (not the skip path), clears the FAILED task and enqueues; for a non-fork dataset it succeeds and commits the hash. | keep `newDatasetDocument`'s hash (the next `Upsert` takes the skip path and, the FAILED task existing, never parses) |
| `TestSyncerModeRefusesAnUnparsedInsertedForkDocument` (new, records A6.2) | Fork dataset, `Admitters` at its default, insert with a publish error, then a second `Upsert` → error wraps `ErrNotAdmitted` ("not configured"), row unchanged, no staged key left. | default `Admitters` to admit-all |

## A7. Finding 7 — retire after the publish; record the rest

### A7.1 Replaces in v2 §2.5.3

> After the commit, `retireSyncObjects(ctx, kbID, prev)` where `prev` is the set {the row's location before this
> `Upsert`, the linked file row's location before it}.

with:

> After the publish write succeeded, whether or not the rest of the attempt succeeds (`Upsert` calls it once
> `StartParseDocuments`, or the direct `publish` without `auto_parse`, has returned, when the publish write was made),
> `retireSyncObjects(ctx, kbID, prev)` where `prev` is the set {the row's location before this `Upsert`, the linked
> file row's location before it}.

Why after the publish and not after the commit: from the publish write on, the row names the new object and nothing
reads prev any more. With `auto_parse`, the clear deleted the old task before the publish and the new task is created
after it, so no run reads prev; a UI re-parse reads the row. Without `auto_parse`, the existing RUNNING/STOPPING
condition keeps prev. Retiring at the commit (v2) leaked prev for every attempt that published and then failed (the
review's B0 chain); retiring at the publish removes it in that same attempt.

The third condition, "(no other row can name a staged key: each key embeds a fresh `GenerateToken()` and the `doc_id`,
`:295-302`, so no table scan is needed)", becomes "(no other row **of this dataset** can name a staged key: each key
embeds a fresh `GenerateToken()` and the `doc_id`, `:295-302`; `convertFiles` can copy the key into a document of
another dataset (`file2document.go:238-240`), which resolves it in its own dataset's bucket (`document_crud.go:63-66`),
so retiring it here changes nothing for that document)".

What remains (recorded, not fixed; L32 and Q7): a crash between `Put` and the publish write orphans the staged object;
a crash between the publish write and the retirement orphans prev; without `auto_parse`, a prev kept for a RUNNING
task is never revisited. Each is one object per crash or per skip, never data loss.

### A7.2 v2 §6 Q7

Append: "v2.1: retirement runs after the publish (closing the failure-chain leak); crash and RUNNING-skip orphans are
recorded; a bucket reconciliation is rejected (it races in-flight staged objects, see §0.1)."

### A7.3 Pins

`TestSyncUpsertRetiresTheSupersededStagedObject` (v2 §4.3) gains the failure chain: committed B0 (staged-shaped key);
attempt 1 publishes B1, then the metadata write fails → B0 removed in attempt 1; attempt 2 commits B2 → B1 removed;
no key but B2 left. Its mutation list replaces "retire before the commit" (now the design) with "retire only after the
commit" (B0 stays). The other mutations (drop the file-row check; remove the RUNNING check) stay.

## A8. Finding 8 — `apply_kb` is an overlay until admission

### A8.1 Replaces v2 §2.8, last sentence of the `apply_kb` paragraph

> When Gate F-e
> wires it, the merge must happen before `PrepareForkReparse` (or be applied to the admission's inputs), or the verdict
> judges the configuration the run will not use. Recorded in §7's merge order.

with:

> When Gate F-e wires it, the merge is first an **in-memory overlay**: `PrepareForkReparse` (and the clear's
> per-document admission) apply the dataset's `llm_id`, `enable_metadata` and `metadata` to the configuration the
> admission sends, so the verdict judges what the run will use. The persisted merge is written only for an admitted
> document, in the fork's slot: after the clear's purge and before `IngestDocuments` (`StartParseDocuments`, beside
> `Publish`), as the fork writes it after its delete and before `run` (`document_api.py:1639-1646`). A refused request
> writes nothing. Recorded in §7's merge order.

### A8.2 Replaces in v2 §7 merge order

> When F-e wires `apply_kb`, it applies before `PrepareForkReparse` so the verdict
> sees the configuration the run will use (§2.8).

with:

> When F-e wires `apply_kb`, it feeds the merge into the admission's inputs as an overlay and persists it only after
> admission, between the clear and the enqueue (§2.8, A8.1).

Pin, for F-e (named here so F-e cannot land without it): `TestApplyKBIsNotPersistedOnARefusal`, a refused E1 with
`apply_kb` leaves every document's `parser_config` byte-equal, and the admitter's input carries the merged keys.
Mutation: persist the merge before `PrepareForkReparse`.

## A9. Finding 9 — OSS uses `HeadObject`

### A9.1 Replaces in v2 §2.1.4

> OSS `GetObjectMeta`;

with:

> OSS `HeadObject` after `resolveBucketAndPath`, as its `ObjectExists` does (`oss.go:284-294`; `OSSStorage` wraps an
> S3 client, `:38`), size from `ContentLength` (nil-safe: a nil length is a storage error, not size 0), not-found by
> `isS3NotFound`;

and "S3 `HeadObject`" gains the same nil-safe `ContentLength` rule.

### A9.2 Pins (v2 §4.5)

`TestObjectSizeMemoryStorage` stays; add compile-time assertions `var _ storage.ObjectSizer = (*X)(nil)` for the five
backends in `internal/storage` (mutation: remove one backend's method; the package does not compile), and a unit
`TestObjectSizeTreatsANilContentLengthAsAnError` on the S3/OSS helper (mutation: return 0 for nil).

## A10. Finding 10 — the run's `content_hash` input is recorded as a deviation

### A10.1 Extends v2 §2.5.2 (after R2)

> With R2 the row's `content_hash` is NULL from 2b until the commit, which follows the enqueue. A fork run that plans
> before the commit sends `chunking_config.content_hash = ""` (`runner.go:559`, `stringValue`), one that plans after it
> sends the new hash; the fork's own sync stores the hash before it queues. The range digests therefore depend on that
> race for synced documents. No output differs: the digest is written to the ledger row only (`runner.go:274-276`),
> `ledgerID` excludes it (`:597-600`), no Go code reads it, and `reuse_prev_task_chunks` is unreachable (L20).
> Uploaded documents keep the hash from the upload and are unaffected.

### A10.2 Records

L32 open deviations gain: "synced documents: the run's plan input `chunking_config.content_hash` is `""` or the new
hash depending on whether the ingestor plans before the sync's commit; the fork stores the hash before queueing.
Ledger digests differ between such runs; nothing reads them (L20)." `vision_sidecar/CANONICAL.md`, under "Plan mode
`fork-plan.v1`" (`:179`), beside v2's admit-worker line: "Lab deviation: for a connector-synced document Go may send
`chunking_config.content_hash` as `""` (the sync commits its hash after the enqueue, L32); the range digest then
differs from the fork's. No lab reader uses the digest."

## A11. Finding 11 — the validate pool in the memory sum

### A11.1 Replaces in v2 §7 step 0

> Memory: `query.workers` × the query worker's RSS (M1,
> 1.5 GiB) + `admit.workers` × M4's RSS + the Go process must fit the api container's 12 GiB; record the sum.

with:

> Memory: `query.workers` × the query worker's RSS (M1, 1.5 GiB) + `admit.workers` × M4's RSS + `validate.workers` ×
> M5's RSS (Gate F wires `internal/forksettings/validate` into the same api process; no RSS measurement of it exists)
> + the Go process must fit the api container's 12 GiB (`docker/compose.go-app.yml:19`); record the sum. **M5**, in the
> same read-only container runs as M4: start `canonical_validate.py`, send `{"type":"start"}`, record the ready frame's
> `import_seconds`, `rss_bytes`, `max_rss_bytes` (it reports them, `canonical_validate.py:370-375`); two runs. If the sum
> does not fit, stop before step 1 and ask the operator which pool shrinks.

The §7 merge-order paragraph gains: "Whichever of this slice and Gate F's validate wiring lands second re-checks the
step-0 sum with both pools configured."

## A12. Records summary (v2 §5 deltas)

- **L32**, "Open deviations": add (a) the syncer-mode unparsed inserted document (A6.2); (b) the remaining sync orphans:
  a crash after `Put` before the publish write, a crash after the publish write before the retirement, a key kept for
  a RUNNING task without `auto_parse` (A7.1); (c) the `content_hash` digest input (A10.2); (d) "retry" means the next
  time the connector emits the document; fingerprint-selecting connectors re-emit a NULL-hash document, window-only
  selection follows its own checkpoint (§0.1).
- **L32**, `Upsert` bullet. Replaces "`content_hash` is written last; a replaced staged object is retired after the
  commit when nothing names it. A refused or failed sync changes nothing, or leaves a row whose source exists and whose
  hash differs, so the next sync retries." with "`content_hash` is NULL from the attempt's first row write until it is
  committed last; a replaced staged object is retired once the publish write succeeded, when nothing names it. A
  refused or failed sync changes nothing but the hash marker, or leaves a row whose source exists and whose hash is
  NULL, so the next sync retries, also after the source reverts."
- **L32**, batch bullet: A1.3. **L24**: A1.3. Anchors gain `ingestion_service.go` `handleAndExecute`.
- **`ADMIT.md`**: the result frame, the `invalid` field and the fatal set of A5.1.
- **`CANONICAL.md`**: A10.2.
- **Ledger checkpoint** (v2 §5.2): "Plan `…/plan_before_purge_plan_v2.md`" becomes "Plans `…_v2.md` and
  `…_v2_1.md` (review: `review_plan_before_purge_v2.md`)", and the sentence gains "the ingestor leases a fork
  document before moving its task to RUNNING".

## A13. Order of work delta (v2 §7)

- Step 0: M5 (A11).
- Step 1: the per-document `invalid` answer and the protocol-error set (A5) in `canonical_admit.py`, `ADMIT.md`, and
  `CheckAdmitResult` (A2, A5).
- Step 2: OSS/S3 `HeadObject` size (A9).
- Step 3: `Guard.Holds` on targets (A3); `handleAndExecute` reorder (A1); `AdmitDocuments` maps `invalid` (A5).
- Step 3b: invalidation write 2b, NULL on insert, retirement after the publish (A4, A6, A7).
- Step 5: the review of this amendment by `codex-code-reviewer` before step 1, then of the diff.

## Open questions

1. **A1 scope (operator default — reversible).** The lease now precedes the status read for every status of a
   fork-profile task, which also defers STOPPING finalization and terminal acks while a lease is held (A1.1). Narrower
   variant: lease only when the read status is CREATED/SCHEDULED/RUNNING and keep a second lease point in the RUNNING
   case; rejected here because a FAILED→CREATED retry between the read and the transition would bypass the first point.
2. **A4 invalidation (operator default — reversible).** The NULL is written before the parse start, so a refused sync
   changes the hash marker and is re-attempted even after a source reversion (one admission and one staged upload per
   sync). The alternative is a pre-purge hook in the clear (`StartParseOptions`) that writes the NULL only when the
   purge is about to run; it keeps "a refusal changes nothing" exact but adds a second sync-specific hook to the clear.
3. **A7 retirement point.** Moving retirement from "after the commit" to "after the publish" goes beyond the review's
   two options (record, or reconcile); confirm, or keep v2's point and record the failure-chain leak instead.
