# Review — plan-before-purge plan v2.1 amendment (2026-10-09)

Reviewer: codex gpt-6.1-sol (profile: default)
Verified and extended by: Claude (codex-code-reviewer agent). Codex raw output: `/tmp/ragflow-go-codex-review-pbp21-7640e619.out` (exit 0, read-only sandbox; `git status --short` afterwards shows only this file and the pre-existing untracked `.codegraph/`, `.serena/`). Codex verdict: DO NOT SHIP (6 findings, all VERIFIED below, two downgraded).

Scope: `docs/develop/audits/go_query_seam_20261008/plan_before_purge_plan_v2_1.md` (committed, `da4068eda`), amending
`plan_before_purge_plan_v2.md` (`c5ec06dea`); prior reviews `review_plan_before_purge.md`, `review_plan_before_purge_v2.md`.
Branch `spike/go-qdrant-rc1`. Read-only review: no code change, no build, no test run, no container touched. The
uncommitted `internal/forkquery/labdata/` edits belong to another agent and are out of scope.

## Findings

| # | Severity | Section / File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|
| 1 | Medium (Codex: High) | A7.1 (v2.1:447-451), v2 §2.5.3 third condition; `internal/storage/oss.go:92-103`, `internal/service/document/file2document.go:238-240`, `document_crud.go:47-63` | The retirement's reference-safety argument ("a copied key resolves in its own dataset's bucket, so retiring it changes nothing") is false on OSS with a configured bucket: `OSSStorage.resolveBucketAndPath` replaces the logical bucket with `o.bucket` and does not put the dataset id into the key (MinIO `minio.go:90-106` and S3 `s3.go:103-121` do; GCS uses the logical bucket), so a `convertFiles` copy in dataset X and the sync document in dataset A name the same physical object. | A synced file is linked into dataset X (`LinkToDatasets` → `convertFiles` copies `file.Location` = K0 into X's document; the sync file row has `source_type = knowledgebase`, so X resolves `(X, K0)`, which OSS maps to `(o.bucket, prefix/K0)`, the same object A uses). The next changed sync publishes K1 and retires K0: X's document loses its source (download and re-parse fail; X's task is outside A's RUNNING/STOPPING check). Upstream today never removes K0, so this is a regression on OSS deployments (not the lab, which runs MinIO). The prior round's "Verified clean" note made the same MinIO/S3-only assumption. Fix: replace the "no other row can name a staged key" shortcut with a reference check across all datasets at retirement time: remove K only if no `document` row and no `file` row has `location = K` (both columns are indexed, `entity/document.go:33`, `entity/file.go:26`, so these are point lookups, not the bucket listing §0.1 rejects); record the remaining race (a fire-and-forget `convertFiles` that read K0 before the file-row update and inserts after the check). Pin: two datasets, a `convertFiles`-style document naming K0, changed sync → K0 kept. | VERIFIED (Codex + Claude) |
| 2 | Low (Codex: Medium) | A1.1 (v2.1:119-125), A1.3 L24 text; `internal/engine/nats/nats.go:279-285`; `internal/ingestion/service/ingestion_service.go:601-609`; `go_lab_rebase_prompt.md:704-712` | "`InProgress` consumes no delivery count" is true for the renewal itself, but every later redelivery is counted (`MaxDeliver: 16`, BackOff 5/15/30/60 s); A1 extends the renew-and-return disposition from RUNNING to CREATED/SCHEDULED, STOPPING and terminal deliveries, so those can now also run out of deliveries while a lease is held. | A crashed owner holds the lease up to `RunLeaseTTL` (5 min), which costs about 8 deliveries of renew-and-return. If a stop arrives late in the budget, the STOPPING delivery that meets the expiring lease renews once and the message is never delivered again, so the task stays STOPPING. Today `TransitionTaskToRunning` (`ingestion_task_service.go:257-272`) finalizes it without the lease. L24 already records MaxDeliver exhaustion for RUNNING as an open deviation with operator recovery; this is the same class, widened. For CREATED/SCHEDULED no realistic holder exists (one task row per document; request guard bounded by `AdmitBudget`; sweep short), and an exhausted queued task is superseded by the next re-parse, which is better than today's RUNNING-with-no-message. Fix: correct the sentence; extend L24's exhaustion deviation to "a CREATED/SCHEDULED/STOPPING task whose deliveries run out while its lease is held stays in that status (re-parse supersedes a queued one; STOPPING needs the recorded operator recovery)". No code change needed for this slice. | VERIFIED (config, L24 text); impact bounded |
| 3 | Low (Codex: Medium) | A4.1 (v2.1:278-286), §0.1 "#4, skip layers"; `internal/service/sync_document_id_resolver.go:65-83`; `internal/syncer/sync_runner.go:406` | The claim "NULL misses all three skip layers" does not hold for the resolver when both candidate ids exist in the dataset: `Resolve` selects the legacy id, takes its fingerprint, and when that is `""` (NULL) falls back to the **new** id's fingerprint. | Legacy and new rows both exist for one source (Go's own resolver never creates the second, since it picks legacy when present; a mixed Python/Go history or a race can). An attempt on the selected legacy row fails after the purge (hash NULL); the source reverts to H0, which the new-id row still carries; `processDocument` skips the purged legacy document: the N1 outcome. Fix: either make `Resolve` return `fingerprints[docID]` (the selected row's own value; an upstream resolver change to record) or record the dual-row edge in L32 beside (d). Pin if fixed: both rows present, selected hash NULL, other hash equal to the incoming fingerprint → not skipped. | VERIFIED (code); reachability needs dual rows |
| 4 | Low (Codex: Low) | A1.1 (v2.1:118-119, "a dataset without a profile reads one more task row and otherwise runs exactly as today"); `fork_document.go:249-261` | `leaseForkRun` reads `fork_dataset_profile` for every dataset; moving it before the transition makes a profile-read error nack every status of a non-fork task (a stale COMPLETED/FAILED/STOPPED message is acked today, a STOPPING one finalized), and adds the profile read to every terminal delivery. | Transient DB error on the profile query for a non-fork dataset: today's terminal ack becomes a nack and redelivery; harmless, but not "exactly as today". L24 already says a profile-read error of a non-fork dataset nacks (`go_lab_rebase_prompt.md:654-655`), so only the status set widens. Fix: state it in A1.1 and L24 ("for every status"); the A1.4 non-fork case may add a failing-profile-read sub-case (nack, status unchanged). | VERIFIED |
| 5 | Low | A6.1 (v2.1:401-410), A4.3 insert row, A6.3 pin `TestSyncInsertFailureAfterPublishKeepsTheSource` ("`content_hash` NULL"); `internal/entity/document.go:41` (`default:''`); gorm v1.25.7 `schema/field.go:259-265`, `callbacks/create.go:308-313` | `doc.ContentHash = nil` before `InsertDocument` does not insert NULL: the column carries `default:''`, so GORM's create callback replaces the nil pointer with `""` and inserts `''` (as `UploadEmptyDocument`'s nil-blob rows already get). | The insert-path pin asserting `content_hash IS NULL` fails against a correct implementation, inviting an `Omit`/`Select` workaround. Functionally `''` behaves like NULL on all skip layers (it never equals a non-empty fingerprint; the resolver yields `""` for both). Fix: either write the NULL explicitly on the insert path (the location write `UpdateByID(location, content_hash: nil)`, matching the update path's 2b), or define the marker as "NULL or `''`" and assert `COALESCE(content_hash, '') = ''`. Also: `newDatasetDocument` has three other callers, not two (`UploadLocalDocuments` `document_upload.go:97` too); the conclusion (unchanged) holds. | VERIFIED |
| 6 | Low | v2 §2.5.2 steps 5–6 (v2:410-411), v2 §2.5.3 last sentence (v2:459), A4.3 crash rows (v2.1:317-319), A4.3 "file row or metadata" / insert sentence (v2.1:312, :322); `sync_document.go:122-131` | Records are not consistent with A7 and the table conflates paths: (a) v2's step list still says "5. Commit, 6. Retire", and §2.5.3 still justifies logging a removal error with "the commit has happened", while A7.1/A4.3 retire before the commit and also on the failure path; (b) the "file row or metadata" row says "purged, no task", which holds only with `auto_parse` (without it the prior output and task stay, and the commit queues nothing); (c) "insert rows equal the update rows from 'file row or metadata' down" contradicts the insert path's `addFileFromKB` rollback (row deleted, staged object re-armed); (d) the crash row "after the publish write, before retirement → prev orphaned" holds only once the file row was updated: before that the file row still names prev, the next attempt's prev set includes it and retires it; (e) an `ensureRunIdentity` rollback failure leaves a CREATED task (`ingestion_task_service.go:648-651`). | An implementer following v2's step list retires after the commit and the A7.3 pin (B0 removed in attempt 1) fails, or follows A7 and contradicts the step list. Fix: amend v2 §2.5.2 steps to "4b. once the publish write was made (success or failure): retire (context without cancel; errors logged)" before "5. commit"; reword §2.5.3's last sentence; split the table rows by `auto_parse` and add the insert rollback and rollback-failure rows; qualify the crash row. | VERIFIED (Codex (b,c,e) + Claude (a,d)) |
| 7 | Low (Codex: Low) | A4.4 (v2.1:329, :332) and v2 §4.3 (v2:653-654) | Two inherited mutation pairings cannot fail their pins: `TestSyncUpsertRefusedReparseChangesNothing` keeps "write the hash in the publish", but a refusal precedes the publish callback, so the mutation never executes on that path; `TestSyncUpsertBusyParseStartChangesNothing` keeps "leave the removal armed after the publish write", but its second step succeeds and today's disarm-at-return also disarms it. | Both mutations pass their pins; only the post-publish failure pins (`…FailureAfterPublishKeepsTheSource`, A4.4's reversion and broker pins) can detect them. Fix: move each mutation to a pin whose path reaches the mutated step (they are already covered there) and drop the ineffective pairings. | VERIFIED (Codex + Claude) |
| 8 | Low | A5.1 (v2.1:345-367) | A5 makes only `BoundaryError`s from the four shape/name checks per-document; an exception raised while judging one document (`admission(...)`/`toc_requested` in fork code on a user-controlled `parser_config` value that passes the shape checks) is left unspecified, so it falls to the fatal path (worker exit, `CodeExceptionError` for the whole batch), the class finding #5 of round 2 removed. | No concrete raising input identified; plan mode raises the same way after the request purges nothing (admission first), so it fails closed. Fix: specify the disposition: answer it per document as `invalid: "<fixed code>"` (as the validate worker answers fork exceptions per request, `canonical_validate.py:331-340`) or state that it is fatal by design; pin either. | SUSPECTED |
| 9 | Low | A8.1 (v2.1:479-484) | The overlay must apply to the configuration the Go run reads (`planConfigs`: `profile.ParserConfig` and `fork_document_config ?? profile`, `runner.go:225-238`), and the persisted merge must write that same record; A8 names neither. The fork persists into `document.parser_config` (`document_api.py:1639-1646`), which the Go run does not read (round-2 "E5"). | F-e persists the merge to `document.parser_config` (the fork's literal slot): admission judged the overlay, the run plans without it. Fix: one sentence: the overlay and the persisted merge both target the record `planConfigs` reads; `TestApplyKBIsNotPersistedOnARefusal` asserts that record. | VERIFIED (plan text, code); F-e not landed |

## Codex claims: verification map

| Codex # | Codex severity | Here | Status |
|---|---|---|---|
| 1 A7.1 OSS aliasing | High | #1, Medium (narrow trigger: OSS with a configured bucket plus a linked sync file; not the lab; a plan amendment closes it) | VERIFIED |
| 2 A1.1 delivery exhaustion before STOPPING finalization | Medium | #2, Low (same class as L24's recorded MaxDeliver deviation; a queued task of the request is superseded by the clear, so its stale message acks on `ErrTaskNotFound`; the widened exposure is STOPPING under a crashed owner's unexpired lease late in the delivery budget) | VERIFIED |
| 3 A4.1 resolver fallback | Medium | #3, Low (needs legacy and new rows for one source, which Go's resolver does not create itself) | VERIFIED |
| 4 A1.1 non-fork profile-read disposition | Low | #4 | VERIFIED |
| 5 A4.3 table conflates paths | Low | #6 (b), (c), (e) | VERIFIED |
| 6 A4.4 ineffective mutation pairings | Low | #7 | VERIFIED |

None rejected. Claude additions: #5, #8, #9 and #6 (a), (d).

## v2 findings: resolution check (against code)

| v2 # | Amendment | Resolved? | Notes |
|---|---|---|---|
| 1 | A1 | Yes in design | `TransitionTaskToRunning`'s only non-test caller is `handleAndExecute` (`ingestion_service.go:503`, codegraph). Leasing before it closes the E2 window: a delivery under the request's guard renews and leaves the task CREATED/SCHEDULED; the clear supersedes it under the same lease (`document_parse.go:160-166`), and its stale message then acks on `ErrTaskNotFound`. No deadlock: deliveries take one key with a 1 s bounded wait (`lease.go:38`, `NewLock(..., time.Second)`), the guard never waits on a delivery, and `RequestStop` takes no lease. `leaseForkRun` needs only `DatasetID`/`DocumentID`, present before the transition; `GetTask` keeps not-found → ack and transient → nack (`ingestion_task_service.go:450-466`). Existing pins (`TestForkRunLeaseDispositions`, `TestForkRunLeaseHeldForTheRunAndReleased`, the `handleAndExecute` tests) keep passing by reading. Residuals: #2, #4. |
| 2 | A2 | Yes | Matches `validatePlanResult` (`plan.go:106-157`): settings exact four keys, `vision` ⇔ non-null, no "absent when refused"; `exactObject`, `validVisionSettings`, `identifier` live in the same package (`json.go:133`, `plan.go:180`, `validate.go:12`). |
| 3 | A3 | Yes | `covers` ends in `g.release != nil` and the nested guard has none (`purge.go:238-242`, `:321-331`); `Holds` on targets fixes it; the token-gap pin distinguishes the mutation. |
| 4 | A4 | Yes, with #3, #5, #6, #7 | Closes the post-publish reversion and N1. Q2 below recommends moving the NULL. |
| 5 | A5 | Yes in design | Fixed codes only (`boundary_code` restricts to `[a-z_]{1,64}`, `canonical_query.py:659-661`); Go's text carries the doc id and the code, no name or parser data; worker keeps serving. Gap: #8. |
| 6 | A6 | Yes, with #5 | `newDatasetDocument` sets the hash (`document_upload.go:354-357`); clearing it on the sync insert leaves the other callers unchanged. |
| 7 | A7 | Partly | Failure-chain leak closed; the doc-row and file-row checks hold on MinIO/S3/GCS; on OSS with a configured bucket a row of another dataset can name the retired object (#1). |
| 8 | A8 | Yes, with #9 | Fork slot verified read-only: `apply_kb` merges after the delete, before `run` (`ragflow_p1 api/apps/restful_apis/document_api.py:1639-1646`). |
| 9 | A9 | Yes | `OSSStorage` wraps `*s3.Client` (`oss.go:38-43`); `ObjectExists` uses `HeadObject` after `resolveBucketAndPath` (`:284-294`). |
| 10 | A10 | Yes | `runner.go:556-562` sends `stringValue(ContentHash)`; the digest goes to the ledger row only (`:272-276`); `ledgerID` excludes it (`:597-600`); `canonical_plan.py:84-86` hashes `""` and None differently, so Go's `""` is the stable value. |
| 11 | A11 | Yes | Validate pool and merge-order recheck added. |

## Open questions: recommendations

1. **A1 scope: keep the lease before the transition for every status.** The narrow variant reopens the race the plan
   names: `TransitionTaskToRunning` re-reads the row (`ingestion_task_service.go:245-256`), so a FAILED read, a retry
   flipping the same task id to CREATED (`:612-638`), and an unleased CREATED → RUNNING are possible. Accept #2 and #4 as
   records (L24 text), no code beyond A1.
2. **A4 invalidation: adopt the pre-purge hook instead of 2b.** Both close N1 and the post-publish reversion (the hook
   runs before `Purge()`, so both sub-cases of `TestSyncUpsertSourceReversionReparses` still hold). They differ only on
   pre-purge failures (address, RUNNING/STOPPING, busy lease, refusal, stat): with 2b the row loses H0 although its
   source and output still match it, so a source that reverts to H0 is re-attempted; in syncer mode (where every
   fork-profile re-parse is refused, §2.6) that is a refusal at every sync forever, and in API mode an admitted reversion
   purges and re-parses content that was current. 2b also writes onto a row whose run is in flight before the
   `document_parse.go:145` refusal. The hook keeps "a refusal changes nothing" exact. Conditions to write down: the hook
   runs in `clearDocumentParseResults` after the RUNNING/STOPPING refusal, the guard and the admission, before
   `forkGuard.Purge()` and `SupersedeUnstartedTask`; a hook error returns before anything is purged; without
   `auto_parse` there is no clear, so the publish write itself sets `content_hash = NULL` (round 2's position, harmless
   on the `auto_parse` path); the insert path follows #5. `TestSyncUpsertRefusedReparseChangesNothing` then asserts H0
   again (which also gives its "drop the invalidation" mutation a replacement: "write the NULL before the parse start").
3. **A7 retirement point: confirm "after the publish write", conditional on #1's reference check.** From the publish
   write on, the document row names the new key, the run reads the row after the publish (`IngestDocuments` follows
   `Publish`), the clear has refused or superseded every task that could read prev, and without `auto_parse` the
   RUNNING/STOPPING check keeps prev; the remaining reader is another row naming the same physical object, which only
   the cross-dataset lookup excludes. Crash orphans stay recorded. Note (not a finding): on MinIO/S3 a `convertFiles`
   copy of a sync document already dangles (its path embeds its own dataset id), so OSS is the only backend where the
   copy was ever readable; do not "fix" that by aliasing paths.

## Verified clean

- Import graph of the A1.4 cross-package pin: `go list -deps ./internal/service/chunk` does not contain
  `internal/ingestion/service`, so a package-internal test of `ingestion/service` importing `service/chunk` has no cycle.
- Skip layers as A4 describes them: `Upsert` equality needs a non-nil hash (`sync_document.go:71`); the store maps NULL
  to `""` with the key present (`sync_document_id_resolver.go:110-147`); `processDocument` compares only a non-empty
  fingerprint (`sync_runner.go:406`). The resolver edge is #3.
- Enqueue end states (N2): `settlePublishFailure` marks FAILED "Task publish failed." (`ingestion_task_service.go:742-753`);
  `ensureRunIdentity` failure rolls back a new row (`:647-652`); `markScheduledAfterPublish` runs after the broker publish
  (`:654-658`, `:681-713`). `ScheduleCreatedTasks` republishes CREATED only (`:716-737`).
- Concurrent `Upsert`s of one document: the syncer locks per connector and dataset (`connector_lock.go`) and the
  document id embeds the connector id, so the stale-skip-path file-row write cannot race a retirement in practice.
- No Go reader of the ledger digest or of `GetChunkingConfig`'s `content_hash` (no callers); `content_hash` otherwise
  only feeds API document views (`handler/document.go:1156`, `chunk.go:1036`), which show `""` while a sync attempt is open.
- `convertFiles` resolution on MinIO/S3/GCS: the linked document resolves `(its kb, K)` because the sync file row has
  `source_type = knowledgebase` (`document_crud.go:47-63`); only OSS aliases (#1).

## Tests touched

None run (plan review). Pins to add or change: cross-dataset reference check on retirement (#1); L24 text only (#2);
dual-row resolver pin if `Resolve` is changed (#3); non-fork failing-profile-read sub-case in
`TestForkDeliveryLeasesBeforeTheTaskRuns` (#4); insert-path marker assertion `COALESCE(content_hash,'') = ''` or an
explicit NULL write (#5); A7.3 pin order consistent with the amended step list (#6); move the two dead mutations (#7);
admission-exception disposition in `AdmitModeTests` (#8); `TestApplyKBIsNotPersistedOnARefusal` asserts the record
`planConfigs` reads (#9). With Q2's hook: `TestSyncUpsertRefusedReparseChangesNothing` back to H0.

## Verdict

SHIP WITH FIXES. This differs from Codex's DO NOT SHIP. Codex's blocker (#1) is a real deletion regression on OSS, but
it is a one-condition plan amendment found before implementation, and #2 widens an exhaustion deviation L24 already
records. Before step 3b: #1 (cross-dataset `document.location`/`file.location` lookup replaces the per-dataset
rationale), #5 (the insert-path pin cannot pass as written) and #6 (v2's step list still retires after the commit, so
the A7.3 pin and the steps contradict). Decide Q2 before step 3b as well, since it changes 2b, the publish write and
three pins. #2, #3, #4, #7, #8, #9 can ride with the implementation as records, pins or one-sentence spec fixes. A1, A2,
A3, A5, A9, A10, A11 are approved as written for steps 1–3.
