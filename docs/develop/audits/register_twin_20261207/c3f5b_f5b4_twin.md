# Twin record: prod C3-F5b F5b-4 (compensation class, savepoint masking), 2026-12-07

Read-only. Prod source: `ragflow_p1` branch `c3f5b/compensation` at `2fc8fa5e2`
(`docs/develop/audits/aftermath_cleanup_20261204/spec_c3f5b_effective.md`, `plan_c3f5b_compensation.md`; read with
`git show`, nothing checked out). Lab trees: main checkout `spike/go-qdrant-rc1` at `9745e47c8`, and `prc267/go` at
`c98933be5` (read with `git show` / `git diff HEAD...prc267/go`). Nothing was run against a service; no prod probe was
needed.

Earlier twin work reused, not redone: `audits/register_twin_20261206/c3f5b_e1_e5_twin.md` (E1-E5, including the
lead addendum that the lab `document` table has no `run` column) and `c3f5b_e6_f5b_twin.md` (E6-E9, F5b-1, F5b-2).
The file paths in those records predate the package split: `document_parse.go` is now
`internal/service/document/document_parse.go`, `chunk.go` is `internal/service/chunk/chunk.go`. None of the files
read below differs between the two lab trees, except `internal/ingestion/forkrun/purge.go` (see (a) 3).

## Answer first

| Check | Verdict | Register |
|---|---|---|
| (a) Go re-parse and stop cleanup vs prod's compensation class | **Existing twin RC-493 (lab C), no new entry.** No other Go state of the "stale DONE over half-deleted stores" kind | RC-493 unchanged; its trigger: see (a) 3 |
| (b) a savepoint around an insert masks a 1213 from a retry predicate | **No twin.** GORM returns the callback's 1213 and attaches the 1305 only to the receiver; the one nested savepoint under a predicate-bearing transaction (fork dataset update) feeds no predicate | none |

## (a) Re-parse and stop cleanup

**Prod class (fixed on the branch, not live).** A re-parse or stop route deletes the document's stores; when a store
step raises, the document keeps its prior `run` (DONE) over half-deleted stores. Prod now runs one locked transaction
on the except path (task rows → document → dataset) and ends in B0 gone, B1 no-op, B2 VIRTUAL delete with counters
zeroed, or B3 CANCEL (non-ingestion rows deleted). In every branch the document no longer claims a finished parse.

1. **Re-parse routes** (`Ingest` with `delete=true`, chunk `Parse`, delete-only `clearDocumentParseResults`, the
   sync-document callers of `StartParseDocuments`): all go through `clearParseResults`
   (`internal/service/document/document_parse.go:416-507`).
   - Order: refuse RUNNING/STOPPING (`:430`); fork guard and admission (`:436-457`); `forkGuard.Purge()` (`:459`);
     `resetDocumentTasks` deletes the task rows (`:465`); counters released in one locked transaction (`:468`,
     `releaseDocumentCounters` `:570-609`); then generated chunks, chunk images, source chunks, the deletion event
     (`:488-505`). Every error is returned to the caller; Go writes no document `run` (the derived status comes from
     the newest `ingestion_task` row).
   - **Upstream-kind document, a raise after `:465`:** no task row, so the derived status is UNSTART; counters are
     already 0; stores partly present. This is prod's compensated end state (a status that asks for a re-parse, no
     stale DONE), not the defect. **Ruling on the 12-06 record's OPEN (3): no new entry.** The retry by document id
     re-runs the whole clear; its lost deletion event is RC-511, and the row-before-chunk order is RC-481's residual.
   - **Upstream-kind, a raise at or before `:465`:** nothing destructive has run for an upstream-kind document
     (`Purge()` is a no-op without a fork profile), so the prior state stands intact.
   - **Fork-profile document, a raise between `:459` and the row delete in `:465`:** the newest task row stays
     COMPLETED over an emptied fork index. **This is the Go twin of the class, already registered as RC-493 (lab
     C)**, with the PATCH reset's twin site (`fork_document_update.go`, `Purge` before `resetForkDocument`).
   - Batch parse (`StartIngestionTask`) deletes no store; canvas/agent rerun have no Go route (12-06 record E1).
2. **Stop routes** (`POST /datasets/:id/documents/stop` → `StopParseDocuments` / `StopParseDocumentsAll`; chunk
   `StopParsing`): `CancelDocParse` (`document_parse.go:895-916`) only calls `RequestStop` (STOPPING). Nothing is
   deleted in the request (`internal/service/chunk/chunk.go:747-749` says so). The worker's `markStopped`
   (`internal/ingestion/service/ingestion_service.go:875-893`) writes STOPPED and clears the cancel flag; it deletes
   nothing.
   - The destructive half is the fork purge sweep (`internal/ingestion/service/fork_document.go:387-451`): fork-profile
     documents with ledger rows and a FAILED or STOPPED task, or a purge-open row. Under the run lease it re-selects
     the document, zeroes counters (`ApplyDocCounts`), then `PurgeDocument`
     (`internal/ingestion/forkrun/purge.go:78-163`), which deletes every store and **deletes the ledger, enrichment
     rows and purge-open row last, in one transaction** (`:147-162`). A mid-purge failure keeps the document a
     candidate; the 30 s sweep retries. The status stays STOPPED/FAILED throughout, never COMPLETED.
   - That is prod's own settle-purge shape (rows deleted last, next tick retries), so **no twin**.
   - Upstream-kind stop deletes nothing (upstream Go behaviour), so there is no cleanup to fail.
3. **RC-493's trigger.** It names "the next change to the fork reset (the P-RC267 lifecycle purge touches
   `Purge`)". On `prc267/go` `PurgeDocument` now reads the dataset's vision generation first and runs
   `purgeDocumentAt` (`purge.go`, branch), and U9's design (C1) widens `purgeDocumentAt` again. Neither changes the
   purge-before-row-reset order at `document_parse.go:459/465` or the PATCH site; the ledger-last order inside the
   purge is kept (branch `purge.go:184-188`). No `prc267/go` plan record names RC-493 (`git grep RC-493 prc267/go --
   docs` finds only the U0 ruling "does not fire", written before the purge change). **The trigger fires with
   P-RC267's purge change; the disposition is the lab's, recorded in the handover for the U9 brief** (take it in U9,
   or put it on U11's list).
4. **Other prod pieces of F5b-4, already checked on 12-06:** the F5 CANCEL guard on the pre-swap FAIL stamp
   (F5b-2: none, `settlePublishFailure` ends in a CAS), the enrichment insert under the document lock (E6: none,
   enrichment rows never gate a re-parse and the purge deletes them), the retry-exhaustion FAIL over CANCEL (E9:
   none). Nothing in `2fc8fa5e2` changes those answers.

## (b) Savepoint around an insert, 1213 masked

**Prod class (D1).** Peewee's per-batch `DB.atomic()` inside an open transaction is a savepoint. After a 1213, InnoDB
has rolled the whole transaction back, so `ROLLBACK TO SAVEPOINT` raised 1305, and the 1213 survived only as
`__context__`; the retry predicate saw 1305 and did not retry. Prod proved it on real MySQL.

**Verdict: no Go twin.** Source-read from GORM v1.25.7 (`/home/jo/go/pkg/mod/gorm.io/gorm@v1.25.7`) and the lab
call sites. Not exercised on MySQL (prod's claim was).

1. **GORM does not mask by construction.**
   - A nested `Transaction` on a receiver that is already a transaction opens a savepoint
     (`finisher_api.go:620-637`). On a callback error the deferred `RollbackTo` (`:630-634`) sends its 1305 only to
     the receiver's `db.Error` through `AddError`. The function returns the callback's own error, the 1213.
   - `CreateInBatches` nests only when rows > `batchSize` and `SkipDefaultTransaction` is false. It then calls
     `tx.AddError(tx.Transaction(callFc))`: the 1305 arrives first, the 1213 second, and `AddError` (`gorm.go:358-372`)
     builds `fmt.Errorf("%v; %w", 1305, 1213)`. `errors.As` finds the 1213.
   - A per-statement default transaction never nests: `Begin` on a transaction returns `ErrInvalidTransaction`, which
     `callbacks/transaction.go:9-13` swallows.
   - `TranslateError: true` (`internal/dao/database.go:359`) maps only 1062 and 1452 (`gorm.io/driver/mysql@v1.5.2`
     `error_translator.go`). 1213 and 1205 pass through.
2. **The retry predicates** are `dao.IsLockConflict` (`internal/dao/lock_conflict.go:35`, `errors.As` on 1213/1205)
   and `dao.RetryLockConflicts` (`:49`). There are 14 sites, including the method value
   `retryLockConflicts = dao.RetryLockConflicts` (`internal/ingestion/forkrun/enrichment_run.go:23`), which codegraph
   misses. `prc267/go` adds none, and adds no `.Transaction(` or `CreateInBatches(`; the per-file counts are equal on
   both trees.
3. **Nested savepoints under those sites** (enumeration: `git grep` of every non-test `.Transaction(` and
   `CreateInBatches(` on both trees, then every caller of a function that calls one on a `*gorm.DB` parameter):
   - At 13 of the 14 sites, no savepoint is reached inside the transaction whose error reaches the predicate.
   - The one nested site is the fork dataset update (`internal/service/dataset/fork_routes.go:523`). It calls
     `ForkProfileDAO.UpdateConfig(ctx, tx, …)` (`:543`), which opens a savepoint
     (`internal/dao/fork_profile.go:247`). A vision change goes one level deeper (`UpdateDocumentConfig`,
     `fork_profile.go:317`).
     - That error never reaches a predicate. `:576-581` turns any `configErr` into a `CodeServerError` refusal.
     - The `IsLockConflict` at `:603` classifies only the folder rename's own error.
     - So nothing is masked. A lock conflict inside `UpdateConfig` is reported as a server error carrying the
       driver text, where the rename branch answers `CodeConflict` ("dataset changed"). The transaction has rolled
       back, so no data is wrong. This is a classification gap, not this class; it is noted, not registered.
4. **The Go form of the same failure, a re-wrap that drops the MySQL error before a predicate:** none on any
   predicate path.
   - `fmt.Errorf("delete dataset error for %s", kb.ID)` (`crud.go:531`) drops a pre-transaction read error that no
     predicate needs.
   - `CreateCommit`'s parent-id backfill (`internal/service/file/file_commit.go:273-281`) ignores the error of a plain
     consistent-read `SELECT`. InnoDB raises neither 1213 nor 1205 on one, so a lock conflict cannot be swallowed
     there.
5. **`CreateInBatches` (both trees):**
   - `dao/conversation_history.go:333`: a savepoint only above 100 rows, inside the DAO's own transaction, never
     inside a request transaction with a predicate.
   - `conversation_history_migration.go:208,220`: migration only.
   - `knowledge_compile/scheduler.go:218`: at most 32 rows (the claim batch), so no savepoint.
   - `CreateBatchSize` is set nowhere, so a slice `Create` opens no savepoint.

Enumeration notes (explorer, sonnet, read-only): session scratchpad `900549045865/b_savepoint_enum.md`. A miss would be
a `Transaction` reached through an interface or a function value that was not followed.

## Impact checked

- Read: prod spec and plan at `2fc8fa5e2`; lab `document_parse.go:414-620, 665-916`, `chunk.go:700-760`,
  `ingestion_service.go:855-940`, `fork_document.go:370-451`, `purge.go:78-170` (main) and the `purge.go` diff on
  `prc267/go`; register RC-491, RC-493, RC-494.
- `git diff --stat HEAD...prc267/go -- internal` (non-test list): `document_parse.go`, `chunk.go`,
  `document_ingest.go`, `handler/document.go`, `ingestion_service.go` and `fork_document.go` are not in it.
