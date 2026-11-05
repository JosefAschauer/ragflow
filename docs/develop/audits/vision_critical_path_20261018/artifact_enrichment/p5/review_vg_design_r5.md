# Review r5 — vg_followup_design.md §8 v5 (HEAD 6b794ad1c + uncommitted "Operator answers" edit), TIER complex, operator-authorised fifth round

Reviewer: codex gpt-6-astra (profile: default). Every claim was re-checked against the code by the reviewing agent; agent findings are marked [agent].
Codex raw output: /tmp/claude-1000/-home-jo-rf-ragflow-go/0753e1a5-7311-4683-9a78-278f0fcfa33f/scratchpad/codex_r5.out (report from line 5870; exit 0). The tree was not changed (git status shows only the design edit and the untracked files that were already there).
Scope: §8 only (design:284-300), against the code and §7/§6/§1-§3 where §8 changes them (precedence §8 > §7 > §6 > §1-§3).

## Impact checked
CodeGraph is initialized in this directory; the `codegraph` CLI (callers, impact, node) was used by Codex and again by the agent. Interface and func-field reach (CodeGraph misses) was settled by reading the call sites.
- `GuardForkDocuments` (purge.go:231): `deleteDataset` crud.go:506, `CheckReset` fork_document_update.go:285, `deleteDocumentFull` document_crud.go:287, `RemoveDocumentKeepFile` :344, `clearParseResults` document_parse.go:448, `deleteConnectorDocumentChunks` connector.go:1259.
- `GuardDocumentsByID` (purge.go:359): `deleteSingleFile` file_delete.go:73, `deleteFolderRecursive` :154, `PrepareForkReparseWith` document_reparse.go:39 (batch ingest document_ingest.go:156, chunk parse chunk.go:793 via the `prepareForkReparseFunc` field).
- `HoldGuard` (purge.go:282): `holdConfiguredGuard` :268 and **admin `guardForkDocuments` user_delete.go:459 directly** (not through either wrapper).
- `WithGuard` (purge.go:321): file_delete.go:78,159; document_ingest.go:164; chunk.go:801. Reuse is a context value read at purge.go:246, only when `covers()` holds; `GuardDocumentsByID` never reads it.
- `HoldRunLease` (lease.go:43): `HoldGuard` :298, `leaseForkRun` fork_document.go:280 (the run), `purgeForkDocument` :366 (the sweep), enrichment (`ResolveMarker`, fork_enrichment.go:104,212; none of them purge).
- `Purger.PurgeDocument` (runner.go:144): `Guard.Purge` purge.go:386, `Runner.Run` runner.go:298, `purgeForkDocument` fork_document.go:382.
- `StartParseDocuments`: document_ingest.go:176, sync_document.go:162,248,414, chunk.go:806/813 (`startParseDocumentsFunc`). `clearParseResults`: document_parse.go:158 and `clearDocumentParseResults` :383 (delete-only ingest, document_ingest.go:222).
- `DeleteDocument` (single): handler/document.go:440 and **syncer prune** `SyncPruneService.DeleteStale` sync_prune_service.go:62 through the `SyncDocumentDeleter` interface (syncer.go:61) [agent; CodeGraph does not show it].
- `DeleteDocuments`: handler/document.go:511 (single dataset: `validateDocsInDataset`, document_parse.go:737).
- `deleteDataset`: `DeleteDatasets` loop crud.go:473-479. `deleteExternalData`/`deleteDatabaseRows`: `deleteUserData` user_delete.go:85,93-95.
- `RemoveDocumentKeepFile`: file_delete.go:120, `convertFiles` file2document.go:208 (warn and continue).
- `RebuildConnector` (HTTP) → `deleteConnectorDocumentChunks` connector.go:1121.
- `hold` (lease.go:62): `HoldRunLease`, `HoldLease`, sidecar Index sidecar.go:171,201, enrichment enrich.go:278. `CollectionLock` field sidecar.go:136, configured fork_document.go:98.
- 409 today: no API path maps a busy lease to `CodeConflict`; `ErrLeaseUnavailable` is handled only in the ingestor (grep).

## Writer inventory (§8 row 1, item 1 of the brief)
| Writer | Outermost acquisition today | First write | §8 status |
|---|---|---|---|
| Document delete, 1 id | `deleteDocumentFull` guard document_crud.go:287 | after it | ok |
| `DeleteDocuments`, 2 ids | per-doc guards in loop :261-266 | doc 1 purge | fixed by (b); single KB only |
| File delete, 1 file | file_delete.go:73 | blob :80 | ok |
| File delete, several selected files/folders | one guard per file, loop :46-57 | file 1 fully deleted | **finding 2** |
| Folder delete | file_delete.go:154 | objects :160 | ok |
| Fork PATCH | `CheckReset` :285 (Precheck before route writes, forksettings/document.go:354) | after it | ok; error type erased (**finding 4**) |
| Batch re-parse (delete) | document_ingest.go:156 | after it | ok; may span KBs (kbs map :145) |
| Delete-only ingest (`Run:0, Delete:true`) | per-doc clear :222-228 | doc 1 clear | **finding 2** |
| Chunk re-parse | outer guard chunk.go:793,801 | after it | ok (§8's "no outer guard" parenthetical is inaccurate for this path, harmless) |
| Connector sync update | `clearParseResults` :448, after toggle | none before (no toggle on this path); `BeforePurge` after guard | (a) ok |
| Connector rebuild (HTTP) | connector.go:1259 | after it | ok; not in P25 |
| Syncer prune | `deleteDocumentFull` per doc, loop sync_prune_service.go:55-66 | doc 1 | **finding 5** |
| Dataset delete, several datasets | one guard per KB, loop crud.go:473 | KB 1 fully deleted | **finding 2** |
| Admin user delete | `HoldGuard` user_delete.go:459 | after it | **finding 1** (bypasses the wrappers) |
| `convertFiles` | per-doc via `RemoveDocumentKeepFile` | busy swallowed, link created anyway | **finding 2** |
| `Runner.Run` | run lease, no Guard | purge runner.go:298 | **finding 1** |
| Purge sweep | run lease :366, no Guard | `ApplyDocCounts` :379 before purge :382 | **finding 1** |

## Findings

### 1. Medium. Admin delete, `Runner.Run` and the sweep have no path to the purge lock
- UNIT: §8 row "1, 2"
- VERDICT: FAIL (spec gap that breaks three writers)
- REASON: §8 takes `forkvg_purge_<kb>` only inside `GuardForkDocuments`/`GuardDocumentsByID` and makes `PurgeDocument` assert it is held and never take it. Three writers reach `PurgeDocument` without either wrapper.
- EVIDENCE:
  - Admin builds its own targets and calls `forkrun.HoldGuard` directly (user_delete.go:447-459).
  - `Runner.Run` calls `r.Purger.PurgeDocument` under the run lease taken by `leaseForkRun` (fork_document.go:280; runner.go:293-301); there is no Guard.
  - The sweep takes `HoldRunLease` (fork_document.go:366), writes `ApplyDocCounts(0,0)` (:379), then calls `PurgeDocument` (:382).
  - Calling `GuardForkDocuments` from the run or the sweep would try to take their own `forkrun_<doc>` again (owner differs, lease.go:38; refused after 1 s).
  - §8 names `Runner.Run` and the sweep as 10-min "guard" callers, but neither acquires a guard.
- Scenario: as specified, admin delete of a user with fork-profile documents fails the assertion on every call (or, with a soft assertion, purges unserialised); the run's prior-run purge and every sweep purge fail.
- SCOPE: design text for row 1. Put the lock in `HoldGuard` (the one function all guards reach), and specify how the run and the sweep take it under the run lease they already hold (a brief hold around `PurgeDocument`, order kept). The sweep takes it before its count write. P25 cells for admin, `Runner.Run`, sweep.
- Regression if wrong. VERIFIED.

### 2. Medium. "Busy ⇒ no change at all" still fails at outer request loops
- UNIT: §8 row "1, 2"
- VERDICT: FAIL
- REASON: (b) fixes only `DeleteDocuments`. Other requests acquire one guard per item inside a loop, so a busy lock on item k refuses after items 1..k-1 changed. This is busy-induced partial progress, a new failure mode, not the recorded non-busy gap.
- EVIDENCE:
  - `DeleteDatasets` loops `deleteDataset` per KB and returns `CodeServerError` on the first error (crud.go:472-479).
  - `DeleteFiles` loops `deleteSingleFile`/`deleteFolderRecursive` per selected id (file_delete.go:46-57); each takes its own guard (:73, :154).
  - Delete-only ingest clears each document with its own guard (document_ingest.go:221-228 → `clearDocumentParseResults` document_parse.go:383).
  - `convertFiles` swallows `RemoveDocumentKeepFile`'s error and goes on to create the new link (file2document.go:208-211), so a busy old KB leaves the file linked twice.
- SCOPE: design text and P25. Either one request-level guard over the full mutation set before these loops (as (b)), or state the per-item contract for each. Cells: 2 datasets with the second busy, 2 selected files, delete-only ingest with 2 docs, `convertFiles` with a busy old KB.
- Regression if wrong. VERIFIED.

### 3. Medium. No order among several dataset purge locks; the wait bound is per lock
- UNIT: §8 row "1, 2"
- VERDICT: FAIL (spec gap)
- REASON: §8 orders lock classes (`forkrun_<doc>` then `forkvg_purge_<kb>`), not several purge locks in one guard. Multi-KB guards exist: `GuardDocumentsByID` (a file linked into several KBs; batch re-parse with a `kbs` map, document_ingest.go:145; ordered by document id, purge.go:370) and admin's target list (user_delete.go:447-450).
- EVIDENCE: two folder deletes with disjoint documents in KBs X and Y take X then Y, and Y then X. Both hold all their document leases, each holds one purge lock and waits for the other. The bounded wait breaks the cycle, but both refuse after 30 s (10 min each under the long wait).
  - The bound is per lock: k KBs × 30 s plus up to 1 s per contended document lease (lease.go:38) is not a request bound. Five or more busy KBs exceed the API `WriteTimeout` of 180 s (server.go:447).
- SCOPE: design text. Deduplicated purge locks in one global order (sorted `kb_id`), after all document leases, all-or-none with release on failure; one deadline for the whole acquisition. P25 cell with opposite KB orders.
- Regression if wrong. VERIFIED.

### 4. Medium. Fork PATCH erases the busy error before any 409 mapping
- UNIT: §8 row "1, 2" (the 409 contract)
- VERDICT: FAIL
- REASON: `CheckReset` turns every guard error into `Refusal{Code: CodeDataError, Message: err.Error()}` (fork_document_update.go:285-287); `UpdateForkDocument` returns it as `RouteError{Status: 200, Code: refusal.Code}` (:155-157). A typed `ErrDatasetPurgeBusy` cannot be recognised downstream.
- Also: no 409 mapping exists anywhere for a busy guard. Today each path returns its own code: `DeleteDocuments` handler `CodeDataError` (handler/document.go:512-516), batch ingest `CodeExceptionError` (document_ingest.go:161), chunk parse `CodeServerError` (chunk.go:798), dataset delete `CodeServerError` (crud.go:476), connector rebuild `CodeServerError` (connector.go:1123). §8's "the handler maps it to 409" is new work at each of these sites, and the design does not list them.
- SCOPE: design text: list the mapping sites; keep the busy identity through `CheckReset` (a conflict code on the Refusal). P25 asserts the response code per writer.
- Regression if wrong. VERIFIED.

### 5. Low [agent]. Syncer prune and connector rebuild are missing from the writer list, the wait class and P25
- UNIT: §8 row "1, 2"
- VERDICT: FAIL (enumeration gap)
- REASON:
  - Syncer prune reaches `deleteDocumentFull` through the `SyncDocumentDeleter` interface (sync_prune_service.go:62, wired at syncer.go:61). It has no HTTP request behind it but is not named for 10 min. It loops per document and returns on the first error, so a busy lock leaves a partial prune (retried next sync).
  - Connector rebuild (HTTP, connector.go:1121) gets 30 s, which is right, but it is not in P25.
  - "Connector sync" in §8 does not say whether prune is included.
- SCOPE: design text (wait class of prune, named in code), P25 cells for prune and rebuild.
- Regression if wrong (prune partial progress on busy is new). VERIFIED.

### 6. Low [agent]. An uncovered nested guard blocks on its own outer purge lock
- UNIT: §8 row "1, 2" ("the outermost guard only")
- VERDICT: FAIL (spec gap)
- REASON: an inner `GuardForkDocuments` reuses the outer guard only when `covers()` holds (purge.go:246). Otherwise it calls `holdConfiguredGuard` as a new outermost guard and, under §8, waits for `forkvg_purge_<kb>`. That lock is held by its own outer guard and is not reentrant (a distinct owner value, purge.go:284). `GuardDocumentsByID` never consults the outer guard.
- EVIDENCE: file delete computes `docIDs` at file_delete.go:69 and re-reads the links at :110. A document linked in between (a concurrent `convertFiles`) is uncovered. Its `RemoveDocumentKeepFile` waits 30 s on its own request's lock, then refuses after the blob is gone (:80). Before §8 it succeeds.
- SCOPE: design text: an inner guard under an outer one that holds `forkvg_purge_<kb>` takes only the new leases and reuses the lock, or refuses immediately with a distinct error. Make "outermost" mean "no guard in ctx", for both wrappers.
- Regression if wrong (race window only). VERIFIED (code path); the race itself is INFERRED.

### 7. Low [agent]. The sweep's recheck under the lease must test the purge-open row
- UNIT: §8 row 4
- VERDICT: PARTIAL
- REASON: §8 row 4 closes the hole at selection time: the run's own purge deletes the row, so a later sweep finds no candidate. But the sweep selects candidates before it takes the lease. The only recheck under the lease today is `forkPurgeCandidates`, which tests the ledger + FAILED/STOPPED predicate only (fork_document.go:319-331, :370-377).
- EVIDENCE: Scenario. The sweep selects X (purging row present). A re-parse of X takes `forkrun_X` first, purges (row deleted), writes and completes. The sweep then takes the lease.
  - If the recheck does not include the purging-row predicate, the sweep zeroes counts (:379) and purges the good parse.
  - If it reuses `forkPurgeCandidates` unchanged, second-set documents are never purged.
- SCOPE: design text: the recheck under the lease evaluates the same union of predicates as the selection. Extend the row-4 pin with this interleaving.
- Regression if wrong. VERIFIED (code); otherwise row 4 is sound. Codex found no bypass: profile-present parses all go through `Runner.Run`, whose purge precedes ledger creation (runner.go:290-308).

### 8. Low [agent]. The shutdown mark's lifetime is unspecified
- UNIT: §8 row 3
- VERDICT: PARTIAL (spec gap)
- REASON:
  - §8 says where `ended: shutdown` is checked (a stale reclaim), not where it lives or when it is cleared. If it survives the re-arm, the next attempt's crash is read as a shutdown and never counted, which defeats R3-5's "deterministic crash ⇒ exhausted after 3".
  - The accounting is stated only for a "stale reclaim". A build whose lease expired (5 min TTL) is also re-armed by the gate once its lease is free (design:113-121). The rule must cover every re-arm of a non-terminal row.
- SCOPE: design text: the mark lives in the per-attempt verdict and is cleared at re-arm, and the count applies at any re-arm of a non-terminal row. P21 cell: shutdown, then a crash of the next attempt ⇒ retry + 1.
- Regression if wrong. VERIFIED against design text (lines 107, 139, 276, 294).

## Checked and sound
- Guard reuse exists: `WithGuard` context value + `covers()` (purge.go:246,321-341), used by file/folder delete, batch ingest and chunk parse. (b) works for `DeleteDocuments`: it is single-dataset (`validateDocsInDataset`), so it takes one purge lock.
- Lock order: within one KB it is deadlock-free. Purge-lock holders never wait for a `forkrun_` lease. Run and sweep hold `forkrun_<doc>` before the purge lock. The build only try-acquires the purge lock. `lockDocumentParse` (in-process) against (b)'s request guard is bounded: an overlapping document fails its 1 s lease wait.
- (a): `StartParseDocuments` toggles at document_parse.go:150-154 before the clear's guard :448. Taking the guard at entry under `WithGuard` is correct. The `BeforePurge` hook runs after acquisition (:465-466).
- 30 s vs 10 min: sound for a single lock (30 s + purge < 180 s). Exceptions are the multi-lock case (finding 3) and the existing 5-min `cleanupCtx` (recorded).
- Row 5: a new helper with separate wait and hold contexts can be built next to `hold()`, and existing callers (`HoldRunLease`, `HoldLease`, sidecar.go:171,201, enrich.go:278) keep `hold(ctx, ...)` unchanged. The gateway's refusal already reads `held.Err()` (sidecar.go:212). One implementation note: if the hold context is already done when the wait succeeds, release at once.
- Notes (admin marker in `deleteDatabaseRows`): the transaction is user_delete.go:93-95. Member-run ingestion tasks are selected by `user_id` (:576-586) and deleted at :686. Surviving KBs are disjoint from `data.datasetIDs`, so the marker is not removed by the same transaction's `task` deletes (:692-695).
- P16 and P21 cells cover their rows, apart from the finding 8 cell.

## Remaining risk
- Regressions if §8 ships as is: findings 1-4 (Medium), 5-8 (Low). All are design-text fixes plus P25/P21 cells; no change of approach.
- Still needing §4 runtime evidence (unchanged): a Qdrant write that lands after the wipe's `verify 0`; the ≤ 1 h CollectionLock claim.
- Pre-existing (not reopened): non-busy partial progress of multi-document deletes; the 5-min dataset-delete `cleanupCtx`; RC-116; RC-117; N2/N4/N5; R3-1 clock skew; `convertFiles` swallowing removal errors on non-busy failures.

## Verdict
NEEDS FIXES. Row 1 needs: the lock in `HoldGuard` with run and sweep acquisition; request-level guards or explicit per-item contracts for the remaining loops; sorted KB locks under one deadline; the 409 mapping sites including PATCH. Rows 3 and 4 need one clarifying sentence each. Rows 5 and Notes are accepted.
