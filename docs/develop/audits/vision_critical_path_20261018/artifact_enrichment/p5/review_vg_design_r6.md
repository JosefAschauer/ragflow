# Review r6: vg_followup_design.md §9 v6 (HEAD 07cf810df), TIER complex, operator-authorised sixth round

Reviewer: codex gpt-6-astra (profile: default). The reviewing agent re-checked every Codex claim against the code. Findings the agent added are marked [agent].
Codex raw output: /tmp/claude-1000/-home-jo-rf-ragflow-go/0753e1a5-7311-4683-9a78-278f0fcfa33f/scratchpad/codex_r6.out (report from line 8902; exit 0). Prompt: same directory, `prompt_r6.txt`. The tree was not changed: `git status --short` shows only the untracked files that were already there.
Scope: §9 only (design:305-345), checked against the code it cites and against §8/§7 where §9 changes them (precedence §9 > §8 > §7 > §6 > §1-§3). Closed findings are not re-raised unless §9 reopens them.

## Impact checked
CodeGraph is initialized here. Codex and the agent both used the `codegraph callers` CLI. Interface, func-field and goroutine reach was settled by reading the call sites.
- `HoldGuard` (purge.go:282): `holdConfiguredGuard` :268; admin `guardForkDocuments` user_delete.go:459.
- `GuardForkDocuments` (purge.go:231): `deleteDataset` crud.go:506, `CheckReset` fork_document_update.go:285, `deleteDocumentFull` document_crud.go:287, `RemoveDocumentKeepFile` :344, `clearParseResults` document_parse.go:448, `deleteConnectorDocumentChunks` connector.go:1259.
- `GuardDocumentsByID` (purge.go:359): `deleteSingleFile` file_delete.go:73, `deleteFolderRecursive` :154, `PrepareForkReparseWith` document_reparse.go:39.
- `WithGuard`: file_delete.go (single, folder), document_ingest.go:164, chunk.go:801. `covers` is called only from purge.go:246.
- `HoldRunLease`: `HoldGuard`, `leaseForkRun` fork_document.go:280, `purgeForkDocument` :366, enrichment (`ResolveMarker`, `handleForkEnrichment`, `sweepEnrichmentRow`; none of them purge). `RunLocks` builds `NewLock(..., RunLeaseTTL, time.Second)` (lease.go:38), so an acquisition waits up to 1 s.
- `PurgeDocument`: `Guard.Purge` purge.go:386, `Runner.Run` runner.go:298, `purgeForkDocument` fork_document.go:382 (through the `Purger` interface).
- `CheckReset`: `DocumentPlan.Precheck` forksettings/document.go:360 (through `DocumentEffects`), test recorder golden_test.go:363. `UpdateForkDocument` maps a Precheck error at fork_document_update.go:155-156 through `validate.Failure` (validate/route.go:57-58, HTTP 200, `CodeServerError`).
- `convertFiles`: only `LinkToDatasets` file2document.go:166-174, as a goroutine on `context.Background()` in the API process. Handler route `POST /link-to-datasets` (router.go:448).
- `RemoveDocumentKeepFile`: `convertFiles` :208; `deleteSingleFileRecords` file_delete.go:120 through the `DocRemover` interface (file.go:36).
- `deleteDocumentFull`: `DeleteDocument` document_crud.go:213 (handler/document.go:440; syncer prune sync_prune_service.go:62 through `SyncDocumentDeleter`), `DeleteDocuments` :263.
- `StartParseDocuments`: document_ingest.go:176, chunk.go:806 (func field), sync_document.go:162,248,414 (syncer `Upsert`, sync_runner.go:425). `clearDocumentParseResults`: document_ingest.go:224.
- `FileService.DeleteFiles`: the file handler, and **`SkillSpaceService.asyncDeleteSpace` skill_space.go:528,533** (background, 60 s ctx) [Codex; agent-verified].
- `DeleteStale`: `PruneRunner.Run` prune_runner.go:88.
- `forkPurgeCandidates`: `sweepForkPurges` fork_document.go:338 and `purgeForkDocument` :371 (plus two tests).
- `lockDocumentParse` (in-process mutex, no timeout, document_parse.go:45-55) [agent]: taken **before** the guard in `deleteDocumentFull` :281→287, `RemoveDocumentKeepFile` :334→344 and `StartParseDocuments` :128→158; also at document_ingest.go:223 and sync_document.go:136,257,392.

## r5 closure
| r5 | Status |
|---|---|
| 1 | Closed. Admin is covered through `HoldGuard`, and run and sweep get `HoldPurgeLock`. The hold span of the run's lock is unspecified (finding 5) |
| 2 | Closed for the request loops. `convertFiles` needs per-file acquisition before its first removal (finding 7) |
| 3 | Partly closed: the static order and the single deadline are right; a nested extension breaks the order (finding 1) |
| 4 | **Open** (finding 2) |
| 5 | Closed |
| 6 | Same-dataset reuse closes it; cross-dataset extension is finding 1 |
| 7 | Closed in principle; the predicate's join shape needs one sentence (finding 8) |
| 8 | The original gap is closed; the replacement rule miscounts (finding 4) |

## Findings

### 1. Medium. Nested extension to a lower-ordered dataset breaks the "one global order" proof
- UNIT: §9 acquisition rule and row 6 (design:313-319, 328)
- VERDICT: FAIL (Medium)
- REASON:
  - §9 sorts only the locks an inner acquisition is **missing**. Locks the outer guard already holds may be higher in the order.
  - An inner acquisition that waits for kb A while its outer guard holds kb B (A < B) waits out of order. The claim "always taken in one global order, so no wait cycle exists" is therefore false.
  - The claim "the doc leases never wait" is also inaccurate: `AcquireWithin` retries for 1 s (lease.go:38). That 1 s is bounded and creates no cycle, but the proof states it wrongly.
- EVIDENCE: file delete re-reads the file's mappings at file_delete.go:108-110, after the guard that `docIDs` (:69) took. Scenario with disjoint documents:
  1. Request R (file delete) holds B.
  2. Request S holds A and waits for B in ascending order.
  3. A concurrent link puts an A-document under R's file.
  4. R's inner guard takes that document's lease, then waits for A while still holding B.
  The 30 s deadline breaks the cycle, but S, an otherwise correctly ordered request, is refused because of R's late extension. The recorded gap covers R's own refusal, not S's.
- SCOPE: design text of the rule and row 6, plus a P25 cell. Fix: an inner acquisition that needs a dataset lock ordered below one its outer guard already holds tries it once, with no wait, and refuses with `ErrDatasetPurgeBusy`. Only locks ordered above the highest held lock may wait. Correct the "doc leases never wait" sentence to "bounded 1 s, never while it holds a purge lock it waits on".
- Regression if wrong. VERIFIED (code path and design text); the race needs a concurrent link (INFERRED timing).

### 2. Medium. Fork PATCH still answers HTTP 200 for a busy lock, and §9 names the wrong function
- UNIT: §9 row 4 (design:326)
- VERDICT: FAIL (Medium); r5 finding 4 stays open
- REASON:
  - The guard error becomes a `CodeDataError` refusal in **`CheckReset`** (fork_document_update.go:285-287), not in `Reset`. `Reset` (:375-393) never acquires: it requires `e.guard` and `e.checked` (:376-377). Under §9, `Reset`'s `Purge` cannot see `ErrDatasetPurgeBusy`, because the lock is held from `CheckReset` on.
  - Even if `CheckReset` returns `RouteError{Status: 409}` through its `error` result, `Precheck` forwards it (document.go:354-360) and `UpdateForkDocument` wraps every Precheck error in `validate.Failure(err)` (:155-156). That builds a new HTTP 200 `CodeServerError` with a string message (route.go:57-58) and loses both the 409 and the sentinel.
- EVIDENCE: fork_document_update.go:155-158, 283-287, 375-386; validate/route.go:57-58.
- Also [agent]: "409" means two things in §9.
  - The PATCH handler writes `RouteError.Status` as the HTTP status (handler/fork_settings.go:47, `ResponseWithHttpCodeData`), so `RouteError{Status: 409}` is an HTTP 409.
  - The other sites answer HTTP 200 with a body code: `DeleteDocuments` uses `ResponseWithCodeData(c, common.CodeDataError, ...)` (handler/document.go:516). The repo's conflict convention is the body code `common.CodeConflict` (= 409, error_code.go:52; `IngestionTaskErrorCode`, handler/error.go:100-107) on HTTP 200.
  - §9 does not say which one P25 asserts.
- SCOPE: design text of row 4.
  - `CheckReset` returns the wrapped sentinel as its `error` (the interface signature can stay).
  - `UpdateForkDocument:155` checks `errors.Is(err, forkrun.ErrDatasetPurgeBusy)` before `validate.Failure`.
  - Pick one contract for every site: either body code `CodeConflict` on HTTP 200, as the repo's convention (for PATCH, `RouteError{Status: 200, Code: CodeConflict}`), or HTTP 409 everywhere, which changes each handler's response call.
  - The golden recorder (golden_test.go:363) is unaffected.
  - The P25 PATCH cell asserts the chosen status and code, and that no meta_fields, rename or config write happened.
- Regression if wrong (the 409 contract). VERIFIED.

### 3. Low [agent]. A 10-minute wait holding `lockDocumentParse` stalls HTTP writers of the same document past 30 s
- UNIT: §9 wait classes (design:332-334: `convertFiles` moves to 10 min)
- VERDICT: FAIL (Low)
- REASON:
  - `RemoveDocumentKeepFile` takes the in-process, untimed `lockDocumentParse(docID)` (document_crud.go:334) **before** its guard (:344).
  - Under §9, `convertFiles` reaches it with the 10-minute class, in the API process (file2document.go:166-168, 208). While that guard waits up to 10 min for a busy `forkvg_purge_<kb>`, it holds the document's mutex.
  - An HTTP `DELETE /documents/:id` of the same document blocks on the mutex in `deleteDocumentFull` (:281), before its own 30 s acquisition, and so does a re-parse in `StartParseDocuments` (:128). Either can stall up to 10 min, past `WriteTimeout` 180 s (server.go:447). §9's "a busy refusal ... within 30 s" fails for these requests. Under §8 (30 s for `convertFiles`) the stall was bounded by 30 s.
  - The same shape holds for syncer prune and connector sync (10 min, mutex first). They stall HTTP writers only when the syncer runs in the API process (SUSPECTED, not checked).
- EVIDENCE: document_parse.go:45-55 (`lock.mu.Lock()`, no timeout); document_crud.go:281/287, 334/344; document_parse.go:128/158; file2document.go:208.
- SCOPE: design text. Either a 10-minute acquisition never waits while it holds `lockDocumentParse` (acquire the guard first, or take the mutex after the purge lock on the 10-minute paths), or `convertFiles` keeps the 30 s class (busy ⇒ skip, as row 2 already specifies). P25 cell: `convertFiles` waiting on a busy lock, plus a concurrent HTTP delete of the same document ⇒ answer within 30 s.
- Regression if wrong (introduced by §9's class change). VERIFIED (code order); timing INFERRED.

### 4. Low. Arm-time counting counts "contended" and may count a failure twice
- UNIT: §9 row 8 (design:330), against V4 (design:135) and the state machine (design:107-111)
- VERDICT: FAIL (Low)
- REASON:
  - §9's exception list is "shutdown, succeeded, superseded". V4 makes an `acquire()` timeout "-1 contended, DUE, not a retry", so under §9 every re-arm after contention counts retry + 1. Repeated tenant `CollectionLock` contention (another dataset parsing) then exhausts a healthy dataset [Codex].
  - The state machine counts "other failure ⇒ retry+1" at the terminal write (design:109). §9 does not say whether arm-time counting **replaces** that terminal count or adds to it. Read as an addition, a terminal failure counts twice and the dataset is exhausted after two failures, not three [agent; a reading of the text, not a contradiction].
- EVIDENCE: design:107-111, 135, 279, 297, 330.
- SCOPE: design text of row 8. At arm time, count only attempts with **no** terminal verdict (crash, stale reclaim, lease expiry without `ended`). Attempts with a terminal verdict were counted (failure) or are not counted (success, superseded, contended, shutdown) when they ended. P21 cells: contended, then re-arm ⇒ count unchanged; one failure, then re-arm ⇒ +1 once.
- Regression if wrong. VERIFIED against the design text.

### 5. Low [agent]. The release point of the run's and the sweep's purge lock is unspecified
- UNIT: §9 row 1 (design:323)
- VERDICT: PARTIAL (Low)
- REASON:
  - Row 1 places the acquisition in `Runner.Run`'s purge branch (runner.go:293-301) and gives the order: the lease, then the lock. It does not say when the lock is released.
  - The run lease from `leaseForkRun` (fork_document.go:280) lasts the whole run. If the purge lock follows the lease's lifetime instead of the purge's, every HTTP writer of the dataset answers busy for the rest of the parse. Other runs' purge branches then wait 10 min and fail, and builds cannot snapshot.
  - r5's SCOPE asked for "a brief hold around `PurgeDocument`".
- EVIDENCE: fork_document.go:270-280; runner.go:290-301; design:323.
- SCOPE: one sentence in row 1. `Runner.Run` releases the lock when `PurgeDocument` returns. The sweep holds it from before the recheck (:371) through the purge (:382) and releases it there. P25 cell: a delete in the same dataset after a run's purge returned, while the run still parses ⇒ succeeds.
- Regression if wrong. VERIFIED (code); the gap is in the design text.

### 6. Low. Per-item reuse and per-call-site wait classes are not buildable on the current API without stated changes
- UNIT: §9 acquisition rule (design:316-318) and wait classes (:332)
- VERDICT: PARTIAL (Low, spec gap)
- REASON:
  - `covers` is all-or-nothing over document ids only (purge.go:341-352).
  - The reuse guard has `release == nil`, so `WithGuard` drops it (:322) and a further nested call sees only the outermost guard.
  - `GuardDocumentsByID` never reads ctx (:359-381).
  - `Guard` has no field for the purge locks it holds (:221-226).
  - An inner guard built by `HoldGuard(ctx, ...)` derives its context from the caller's ctx, not from `outer.ctx` (:283). The outer guard's lease loss would therefore not cancel the inner purge.
  - Classes "named at the call site" must cross shared functions: `deleteDocumentFull` (HTTP and prune through `SyncDocumentDeleter`), `RemoveDocumentKeepFile` (file delete and `convertFiles`), `clearParseResults` (HTTP and connector sync). Those signatures carry no class today.
- EVIDENCE: purge.go:221-226, 246-252, 283, 321-326, 341-352, 359-381; sync_prune_service.go:28-31; file.go:36.
- SCOPE: design text (one paragraph):
  - the guard records its held locks;
  - the inner guard records inherited and owned items separately and releases only what it owns;
  - its context derives from `outer.ctx`;
  - `GuardDocumentsByID` reads the ctx guard;
  - the class travels on ctx, set by the outermost caller.
- Regression if wrong. VERIFIED (code).

### 7. Low. `convertFiles`'s "skip the whole re-link" needs one acquisition per file before its first removal
- UNIT: §9 row 2, `convertFiles` sentence (design:324)
- VERDICT: PARTIAL (Low)
- REASON: replace mode removes each old link in its own `RemoveDocumentKeepFile` call (file2document.go:195-215). Example: a file is linked into old datasets A and B and B is busy. A's link is removed first, then B refuses. The file stays in B, has lost A, and gets none of its new links, which is not the "whole re-link skipped" of §9 [Codex; agent-verified].
- EVIDENCE: file2document.go:195-216.
- SCOPE: design text. Per file, take one guard over every document the replace will remove (under `WithGuard`) before the mapping loop; on busy, skip the file. P25 cell: one file in two old datasets, the second busy ⇒ the file's links are unchanged.
- Regression if wrong. VERIFIED.

### 8. Low [agent]. The purge-open predicate must not inherit `forkPurgeCandidates`' joins
- UNIT: §9 row 7 (design:329)
- VERDICT: PARTIAL (Low)
- REASON:
  - The current query inner-joins `task t` with `t.task_type = ''` and `ingestion_task it` with `it.status IN (FAILED, STOPPED)` (fork_document.go:319-326).
  - A document left with a `visual_graph_purging` row by a failed **request** purge (for example a delete or reset of a COMPLETED document) can have a COMPLETED task, or no ledger rows if the purge got past the ledger.
  - If the new predicate is ANDed into that query, those documents are never candidates and the dataset stays blocked (R2-3/R3-6).
  - The intended union reads "(ledger ∧ FAILED/STOPPED) ∨ purge-open row". The ingestion-task join must be scoped to the first branch.
  - `TestEnrichmentRowNeverMakesAPurgeCandidate` must still pass: the second branch matches `task_type = 'visual_graph_purging'` only.
- EVIDENCE: fork_document.go:317-332, 366-382; design:248, 278.
- SCOPE: one sentence in row 7, plus a P23 cell: a failed delete-purge of a COMPLETED document, then the sweep ⇒ the purge-open row is gone.
- Regression if wrong. VERIFIED (query shape); the failure case is INFERRED from R2-3's write order.

### 9. Low. Writer enumeration: skill-space delete reaches `FileService.DeleteFiles` without an HTTP request
- UNIT: §9 wait classes and P25 (design:332-341)
- VERDICT: PARTIAL (Low)
- REASON:
  - `asyncDeleteSpace` calls `DeleteFiles` on a 60 s ctx and retries once after 5 s (skill_space.go:526-535). It gets no class and no P25 cell.
  - With 30 s plus a retry inside the same 60 s, a busy lock leaves the space marked deleted with its folder orphaned (:534-535). The same already happens for a busy run lease today.
  - It reaches the fork only if a skill-space file is linked into a fork-profile dataset (SUSPECTED, not checked).
- EVIDENCE: skill_space.go:451,474,481,526-535.
- SCOPE: design text: name the caller and its class (or state that skill-space folders cannot hold fork documents, with reach evidence).
- Pre-existing behaviour on busy leases; new for the purge lock. SUSPECTED reach.

## Checked and sound
- `convertFiles` is background work (`context.Background()`, file2document.go:166-168), so its long class is not a `WriteTimeout` matter (apart from finding 3).
- Syncer prune stops in a consistent state: `DeleteStale` returns the error after complete per-document deletes (sync_prune_service.go:55-66), and the next prune re-enumerates `ListIDs` (:50).
- Request guard against `Runner.Run`/sweep (lease, then `HoldPurgeLock`): a request takes every lease before any purge lock, so it never holds a purge lock while it waits on a lease of a running document. The only cross-wait is the bounded 1 s lease retry. No cycle.
- Dataset delete enumerated up front: `deleteDataset` re-reads documents (crud.go:496). A document added since takes only its own lease, and its dataset's lock is already held. A run that started on it fails the delete fast (pre-existing class).
- Folder delete already enumerates recursively (`folderDocumentIDs`, file_delete.go:150) before its guard.
- Scale: one renewal goroutine per lease (lease.go:74-95), and acquisition is linear in the document count. Today one dataset's documents are already leased at once (crud.go:506); §9 sums several datasets. No measured count shows a defect; recorded as unverified load.
- `CheckReset` returning an `error` breaks no other caller: the only production caller is `Precheck`.
- The 409 site list has no missing synchronous HTTP writer: the r5 table was re-run, and the extra caller found (skill space) is background (finding 9). Which response contract "409" means is open (finding 2).
- Codex wrote two drafts (raw lines 8780 and 8902). Both carry the same three findings, so nothing was dropped between them.

## P25 / P21 cells missing
- Nested inner acquisition of a lower-ordered dataset ⇒ immediate refusal, the other request finishes (finding 1).
- The opposite-order pair {A, B} must use **disjoint** documents. With shared documents the try-once lease refuses first [Codex].
- PATCH busy ⇒ HTTP 409 and no PATCH write (finding 2).
- `convertFiles` waiting, plus a concurrent HTTP delete of the same document ⇒ answer within 30 s (finding 3).
- `convertFiles` with two old datasets, the second busy (finding 7).
- Delete-only ingest and batch re-parse spanning two datasets, the later one busy.
- P21: contended, then re-arm ⇒ count unchanged; failure, then re-arm ⇒ +1 once (finding 4).
- A run's purge lock is released after its purge, before the parse ends (finding 5).
- P23: a failed request purge of a COMPLETED document, then the sweep (finding 8).
- Skill-space delete, if reach is confirmed (finding 9).

## Remaining risk
- Regressions if §9 ships as is:
  - findings 1 and 2 (Medium);
  - findings 3 to 8 (Low).
  All are design-text fixes with P25/P21/P23 cells. No change of approach.
- SUSPECTED, to settle in the implementation's impact pass:
  - finding 9's reach;
  - the syncer-in-API-process case of finding 3.
- Still needing §4 runtime evidence (unchanged): the Qdrant write that lands after `verify 0`; the ≤ 1 h `CollectionLock` claim.
- Pre-existing (not reopened):
  - non-busy partial progress;
  - the 5-min `cleanupCtx`;
  - the membership race of uploads during deletes;
  - RC-116, RC-117, N2/N4/N5;
  - R3-1;
  - the skill-space orphan on a busy run lease.

## Verdict
NEEDS FIXES. Two Medium findings: the nested extension order (1) and the PATCH 409 path (2). Seven Low findings (3 to 9) tighten the text of rows 1, 2, 7 and 8, the wait classes and the writer list. Rows 3 and 5 and the r5 closures of findings 1, 5 and 7 are accepted.
