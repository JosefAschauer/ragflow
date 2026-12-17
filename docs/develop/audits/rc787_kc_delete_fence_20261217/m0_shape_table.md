# RC-787 M0: cross-route shape table (17p, 2026-12-17)

Lead design for `merge_plan.md` §2 M0. It gets a Terra review before any code. The code read is
`rc787/u5@aeb3d0f4a7`, which is u3 (`e6e7978e63`) with u2 merged `--no-ff` (clean). The worktree is
`/home/jo/rf/ragflow_go-rc787u5`, with a CodeGraph index.

## 1. Facts the table rests on (lead read, u5)

- **Lease take.** `BeginDeleteLease` → `beginDatasetLease` (`restore_lease.go:159`, `:167-230`).
  - It locks the kc row `FOR UPDATE`. A missing row is created (`OnConflict DoNothing`) and read back.
  - It refuses a live restore or delete lease with `ErrDatasetLeaseBusy` before any write.
  - It **does not check that the knowledgebase row exists**: a gone dataset gets a fresh kc row and a valid token.
- **Commit check.** `CheckDatasetLeaseTx` (`restore_lease.go:276-294`) compares only the token and the expiry of the
  kc row.
- **Release.** `DeleteLeaseKeeper.Release` (`lease_keeper.go:265`) → `EndRestoreLease` (`restore_lease.go:330`).
  - Release ends only the leases this keeper registered, and only while the token still matches.
  - A matching row is not deleted: its claim is cleared and its state becomes idle (or pending, or stays failed).
- **Dataset route** (`internal/service/dataset/crud.go`, u2):
  - `DeleteDatasets:478` loads the kbs with `service.LoadKBsInOrder` (`:544`); a nil kb answers `CodeForbidden`
    (`:549-566`).
  - `deleteDataset:600` runs these steps in order:
    1. `forkprofile.Of`;
    2. `stopDatasetIngestionTasks`, for a non-fork dataset only (`:1429`; with no active task it returns at once);
    3. the documents read (`:628`);
    4. `newDeleteLeaseKeeper`;
    5. `forkrun.GuardForkDocuments` (`:647`);
    6. `BeginDeleteLease` (`:656`);
    7. revoke, purge and the external cleanup;
    8. `keeper.Finish` (`:740`);
    9. the folder-ID pluck (`:747-750`);
    10. `datasetDeleteRowsSeam` (`:753`);
    11. the row transaction (`:770`).
  - The row transaction deletes the knowledgebase with no RowsAffected check. It ends with
    `CheckDatasetLeaseTx`, then deletes the kc, backlog and inflight rows (`:922-930`).
  - A lease error maps to `CodeConflict` (`deleteDatasetErrorCode:66`).
- **User route** (`internal/service/user_delete.go`, u3):
  - `DeleteTx:212` → `loadUserDeletionData:434`, which fixes `data.datasetIDs` at `:456`.
  - Then `preStage:289`:
    1. `refuseBlockedTasks`;
    2. the qdrant memory check;
    3. `newDeleteLeaseKeeper`;
    4. `guardForkDocuments` (`:751`; it holds no lease without a fork profile row);
    5. `BeginDeleteLease` per sorted id (`:319-331`);
    6. `userDeleteLeasedSeam`;
    7. `preStageExternal`.
  - Then `leases.Finish` and the row transaction under `RetryLockConflicts`.
  - The row transaction runs `CheckDatasetLeaseTx` per leased id (`:1519`), then deletes the kc rows of
    `datasetIDs ∪ ownerCompileIDs` (`:1511-1524`).
  - The admin handler maps a lease error to `CodeConflict` through `deleteUserErrorCode` (`internal/admin`).
- **Imports.** `internal/service/dataset` imports `internal/service`, so a cross-route test in package `service`
  would be an import cycle. Neither `service` nor `dataset` imports `internal/service/document`. The RC-172 test
  `document/dataset_delete_late_insert_mysql_integration_test.go:95` already drives `dataset.DeleteDatasets` from
  there, pausing it with a GORM query callback.
- **Pause points.** The unexported seams (`datasetDeleteRowsSeam`, `userDeleteLeasedSeam` and both
  `newDeleteLeaseKeeper` vars) cannot be reached from package `document`. Every pause is a GORM callback with a
  bounded wait, as in the RC-172 precedent.

## 2. Dimensions and exclusions

- **Dataset kind: plain (no fork profile) in every cell.**
  - On a fork-profile dataset with documents, both routes take the fork run guard before the kc lease
    (`crud.go:647`, `user_delete.go:302`). The loser fails there first: a busy run lease answers 500 on both routes.
  - That is RC-804 (C, registered 17o, pre-existing). A fork variant would pin RC-804, not the kc lease. Excluded.
- **Unleased rows: out.** The user delete's documents in datasets it does not lease are not fenced, by design
  (`plan.md:310` and `:320`, R8).
- **Two takes at once with no pause:** already pinned at the lease level. L5 is the takeover matrix and covers delete
  over a live delete; L4/L4m cover the missing row. The kc row lock serializes the two takes, and the order rows
  below cover both results. No cell.

## 3. Shape table

Cell names follow `TestRC787<cell>_…`. Key `di` (`internal/service/document`, tag `integration`, MySQL runner).
Every cell uses one plain dataset D, owned by user O, with one document and no active ingestion task. Every wait is
bounded at 30 s and fails the test with `t.Fatal`.

| Cell | Order | Pause (GORM callback; the implementer confirms the exact statement from a statement log) | Expected outcome (lead read) | Adds over existing pins |
|---|---|---|---|---|
| **X1** | Dataset route holds; user delete of O arrives | Dataset route: after the folder-ID pluck (`crud.go:747-750`). That is after `Finish` and before the row transaction, so no row lock is held. | 1. `DeleteTx` returns an error where `errors.Is(err, ErrDatasetLeaseBusy)` holds, and nothing is committed (O's user row and D's kb row are intact).<br>2. Release the pause: the dataset route answers `CodeSuccess` with `success_count` 1.<br>3. No kc, backlog or inflight row for D.<br>4. A user-delete retry succeeds, and O is gone. | D9 and U9 seed a synthetic `delete:other` row. X1 uses the real winner. The loser's failure path (`Release` of its own keeper) must not clear the winner's token, so the winner's commit check still passes afterwards. |
| **X2** | User delete holds; dataset delete of D arrives | User route: on the first statement after the lease loop (`preStageExternal`). That is before the row transaction, so no row lock is held. | 1. `DeleteDatasets` answers `CodeConflict`, `errors.Is(err, ErrDatasetLeaseBusy)` holds, and D's kb row is intact.<br>2. Release the pause: `DeleteTx` succeeds.<br>3. No kc, backlog or inflight row for D.<br>4. A dataset-route retry answers `CodeForbidden`: the dataset is gone, because `LoadKBsInOrder` returns nil (`crud.go:549-566`). The cell asserts the observed code and records it. | The mirror of X1, with the same addition over U9 and D9. |
| **X3** | User route's stale snapshot: the dataset route deletes D after `loadUserDeletionData` and before the user's `BeginDeleteLease` | User route: on `refuseBlockedTasks`' first query, which comes after the load and before the lease. The callback runs the dataset route to completion synchronously. The user route holds no row lock at that point. | 1. The dataset route answers `CodeSuccess`.<br>2. The user route **also succeeds**: it leases the gone id (a fresh kc row), the knowledgebase delete removes 0 rows, the commit check passes on its own token, and the kc row is deleted through `datasetIDs`.<br>3. No kc, backlog or inflight row for D. O is gone. | Characterization, no mutant. D1 and U1 pin a missing kc row with the kb row present; X3 pins the case where the kb row is gone. |
| **X4** | Dataset route's stale snapshot: the user delete of O completes after `LoadKBsInOrder` and before the dataset's `BeginDeleteLease` | Dataset route: on the `forkprofile.Of` query, which is the first after the load and before the lease. The callback runs `DeleteTx` (and its post-commit external cleanup, as the admin route does) synchronously. | 1. `DeleteTx` succeeds.<br>2. The dataset route **also answers `CodeSuccess`, with `success_count` 1, for a dataset already gone**: the stop phase finds no task, the documents read is empty, the lease is fresh, the bucket check sees no bucket, and every row delete matches 0 rows.<br>3. No kc, backlog or inflight row for D. | Characterization, no mutant. The mirror of X3. |

**Accepted outcome in X3 and X4 (for the reviewer to confirm or refuse).** Both routes succeed. Each route's goal is
met: the user's data is gone, and the dataset is gone. Nothing is restored, and no row is left. The late route's
answer overstates its own work: the dataset route reports `success_count` 1, and the user route's details omit D.
That is not a correctness defect, so the lead proposes to accept it, not register it.

### 3.1 Leftover row found while reading (not one of the four orders): decision needed

- **The path.** A stale late route can fail after taking its lease on the gone dataset. For example, the user
  delete's snapshot holds D (gone) and E (under a live restore lease). It leases D (creating a fresh kc row), is
  refused on E, and `Release` calls `EndRestoreLease` on D.
- **The result.** That clears the claim and leaves **an idle kc row for a dataset with no knowledgebase row**. The
  same happens when the dataset route fails in its external cleanup after a stale take.
- **Lead read.** The row has no claim and no backlog, so the scheduler does not claim it. The user route's own
  comment already accepts this kind of orphan, "an orphan that nothing reads" (`user_delete.go:1506-1508`), for a
  late publish.
- **What is new.** Before RC-787, neither route created a kc row. Now `BeginDeleteLease` can create one for a gone
  dataset.
- **Options:**
  - (a) Accept it as that orphan class and add one characterization cell, **X5**: user route, D gone + E restore-held.
    Assert the busy refusal, then that D's kc row is idle with no claim and no backlog, and that the claim query
    (`mysqlScheduler.Claim`, `scheduler.go:688`) does not return it.
  - (b) Register it as C, a lab-only RC-805 with the fix deferred.
  - (c) Fix it in U1's lease API: release deletes a row that the take created and that never had a knowledgebase.
    This changes the lease API that U1, U2 and U3 share, and needs a design and an Astra pass.
- **Lead proposal: (a).** The row is unreachable, and the class is already accepted. Option (c) is more design than
  the row is worth.

## 4. Mutants

| Mutant (key `di`, U `u5`) | Patch | Must fail |
|---|---|---|
| `di-u5-delete-ignores-live-delete` | `leaseRefused` (knowledge_compile) returns false for a `delete:` owner over a live `delete:` lease: "BeginDeleteLease ignores a live delete lease". | X1, X2. In X1, the user route takes D over and the dataset route later fails its commit check. In X2, the dataset route takes D over. |
| `au-u5-handler-server-error` | `handler.go:349`: `deleteUserErrorCode(err)` → `common.CodeServerError` (admin review F2). | A1 |

X3, X4 and X5 are characterization cells with no mutant, as G4u and W5 are in U2/U3.

## 5. Admin handler pin (review F2 of the admin 409 follow-up)

- **A1, key `au` (unit).** `Handler.DeleteUser` answers `CodeConflict` when the service returns a lease-busy error.
- `Handler.service` is a concrete `*Service`, not an interface (`handler.go:43-46`), so the pin drives the real
  `Service.DeleteUser` → `DeleteTx`.
- Fixture: an inactive user who owns one dataset with no documents, whose kc row carries a live `delete:other` lease.
  `DeleteTx` refuses in the lease loop, before any external step, so no engine or storage is needed.
- The cell asserts the HTTP body's code is `CodeConflict` through the gin test context, as the other
  `handler_*_test.go` do.
- The implementer confirms the admin package's unit DB fixture first. If none fits, they report it, and do not
  build a new harness.

## 6. Gate changes (lead, before the implementer launches)

`docs/develop/audits/scripted_steps_20261212/rc787u23_gate.sh`:

- **Accept `U=u5`.**
  - `WT` defaults to `/home/jo/rf/ragflow_go-rc787u5`; `BASE` = `12b7d425a4` (U1).
  - `ALLOW` = the u2 list ∪ the u3 list ∪ `internal/service/document/rc787_cross_route_mysql_integration_test.go`.
    `internal/admin/*_test.go` is already in u3's list.
- **CELLS.**
  - For u5, the union of the u2 and u3 cells (`dsu`, `dsi`, `su`, `si`).
  - `CELLS[di]="X1 X2 X3 X4"`, plus `X5` if option (a) is taken.
  - `CELLS[au]="A1"`.
- **CITED[au]="TestDeleteUserErrorCode"** for u3 and u5 only: the test does not exist on u2.
- **ALL_MUT:** the two u5 mutants above.
  - The `-$U-` filter selects them only under `U=u5`.
  - M2 therefore adds a `U=u5 mutants` run beside the u2 and u3 runs, with its own EV/MUT pair.
- **Base dry run.** It cannot run on `BASE` (the cells do not exist there). The u5 control step (`mutants-control`)
  plus `unit au`, `it di` and `it dsi` on u5 HEAD is the baseline.
  - `KNOWN_FAIL` stays empty unless `it di` shows a pre-existing failure. The lead then fills it from a
    `CHECK_NAMES=0` run on `aeb3d0f4a7` before launch.

## 7. Failure states

- **A cell contradicts the "expected" column.** For example, X1's loser clears the winner's lease, or X3/X4 leave a
  kc row or fail. That is a cross-route defect: register it (RC-805 and up), fix it on the owning unit's branch
  (u2 for the dataset route, u3 for the user route, U1 for the lease API), re-merge into u5, and re-run.
- **A pause point cannot be reached by a GORM callback without holding a row lock.** Stop and report the statement
  log. Do not add an exported seam without the lead.
