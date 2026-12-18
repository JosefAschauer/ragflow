# RC-805 fix design: no kc row for a gone dataset at lease take (17q, 2026-12-17)

**Astra r1 (`review_rc805_design_r1.md`): SHIP WITH FIXES.** The lead verified F1-F3 against u5 and folded them
into §3 (the `LockWikiDirtyForDeleteTx` row) and §4 (L7m, two mutants). The review found no lock cycle and judged
the gone answer sound. It is closed at r1; the implementer review is next.

Lead design. It got one Astra pass before any code (shared lease API, both delete routes, lock order). The code
read is `rc787/u5@aeb3d0f4a7` (worktree `/home/jo/rf/ragflow_go-rc787u5`). The defect is the register entry
RC-805. The table context is `m0_shape_table.md` §3.1.

## 1. Facts (lead read, u5)

- **Take.** `beginDatasetLease` (`restore_lease.go:167-231`) runs in one transaction:
  1. a kc `SELECT … FOR UPDATE`;
  2. on a miss, `Create` with `OnConflict DoNothing`, then a read-back `FOR UPDATE`;
  3. the takeover check (`leaseRefused`), `foldInflightToHead` and `Save`.

  It reads no knowledgebase row. A lock conflict maps to `ErrDatasetLeaseBusy` (`:220-221`). There is no retry.
- **Callers in this tree** (non-test): `BeginDeleteLease` from `crud.go:656` (u2) and `user_delete.go:322` (u3).
  `BeginRestoreLease` has no non-test caller in this tree. Its test callers are the RC-649 O/T/fold pins,
  `restore_lease_test.go` and the L1-L5 pins. An enterprise caller was not checked.
- **Precedent for creating a row.** Publish phase 2 (`scheduler.go:418-448`) and `EnsureScheduled` (`:530-543`)
  first read the knowledgebase row with `knowledgebaseExistsShared` (`:371-378`, `SELECT id … FOR SHARE` by
  primary key) and create no row when it is gone. Only then do they insert and lock the kc row. Publish phase 1
  takes no knowledgebase lock (`:384-389`).
- **Lock order of the deleters.** Both row transactions delete the knowledgebase row first (`crud.go:883`,
  `user_delete.go:1350`), and the kc row is "the last lock of every transaction that takes it with other rows"
  (`user_delete.go:1503-1504`). These two are the only knowledgebase-row deleters in `internal/` (grep of
  `Delete(&entity.Knowledgebase` and `removeIDs(…Knowledgebase…)`).
- **Consumers of a take's answer.**
  - The user route (`user_delete.go:319-331`): `keeper.Add`, `data.leaseTokens`, `RevokeWikiDirtyClaims`. Then
    `leasedDatasetIDs` (`:132-140`) feeds `CheckDatasetLeaseTx` in the row transaction (`:1519-1523`).
  - The dataset route (`crud.go:656-664`): `keeper.Add`, revoke, purge, then `Finish` and
    `CheckDatasetLeaseTx` in the row transaction.
  - An empty token reaching `CheckDatasetLeaseTx` answers `ErrDatasetLeaseLost` (`restore_lease.go:298`), which
    both mappers turn into `CodeConflict`. So `("", nil)` cannot mean "gone". It already means "no DB or empty
    id" (`:169-171`).

## 2. Change

### 2.1 Lease API (U1: `restore_lease.go`)

- **New sentinel** `ErrDatasetGone`: "the dataset has no knowledgebase row". It is returned only by a take on a
  missing kc row whose knowledgebase row is gone, and the take writes nothing.
- **Two phases, mirroring `publishEntry`:**
  - **Phase 1** (unchanged body, its own transaction): kc `FOR UPDATE`. A found row goes through today's path
    (refuse, fold, save) and commits. It takes no knowledgebase lock, so the found-row path keeps today's lock
    set.
  - **On a miss**, phase 1 commits with nothing written, and **phase 2** opens a new transaction:
    1. `knowledgebaseExistsShared`. Gone → return `ErrDatasetGone`. Nothing is written, and the transaction
       rolls back.
    2. `Create` with `OnConflict DoNothing`, then the read-back `FOR UPDATE`. A miss is the existing "the
       scheduling row disappeared" error.
    3. The takeover check on the row as read. Another take or a publish may have created and leased it between
       the phases, so the check is required here, not only in phase 1.
    4. `foldInflightToHead`, then `Save`.
- **Lock order.** Phase 2 locks the knowledgebase row shared, then the kc row. That is the order of publish
  phase 2, `EnsureScheduled` and both delete row transactions (knowledgebase X, then kc). A deleter holding the
  knowledgebase X makes phase 2 wait on the shared lock before it holds any kc lock. No cycle with those writers.
  Phase 1 is today's single kc lock.
- **Conflict handling is unchanged.** A deadlock between two first takes in phase 2 (the G6 shape) still maps to
  `ErrDatasetLeaseBusy` through `isLeaseConflict`. The route answers `CodeConflict`, and the caller retries. No
  retry loop is added. Today's single transaction has the same exposure on concurrent first inserts.
- **Doc comments.** `BeginDeleteLease`, `BeginRestoreLease` and `beginDatasetLease` say what a gone dataset
  answers.

### 2.2 Dataset route (U2: `crud.go`)

- At `:656`: `errors.Is(err, knowledge_compile.ErrDatasetGone)` → `return nil, nil`. The dataset is already
  deleted, and the batch counts it as a success.
- Nothing is registered with the keeper. The deferred `keeper.Release` and `forkGuard.Release` run as on any other
  return.
- Nothing destructive ran before the take. The stop phase, the documents read and the fork guard only read or
  lock.
- The other route committed the rows and ran its own external cleanup.
- The mapper (`deleteDatasetErrorCode`) is unchanged: `ErrDatasetGone` never leaves `deleteDataset`.

### 2.3 User route (U3: `user_delete.go`)

- In the lease loop (`:321-331`): `errors.Is(err, knowledge_compile.ErrDatasetGone)` → log at info, then
  `continue`. There is no `keeper.Add`, no `leaseTokens` entry and no revoke for that id.
- It follows that `leasedDatasetIDs` omits it, `CheckDatasetLeaseTx` is not called for it, and `Finish` and
  `Release` never see it.
- `data.datasetIDs` is unchanged. The row transaction's deletes by those ids match 0 rows for the gone id, as in
  X3 today. `preStageExternal` still runs over `data.datasets`, as it does today in X3 (the bucket check sees no
  bucket).
- `deleteUserErrorCode` is unchanged: the sentinel never leaves the pre-stage.

## 3. Consumer table (every reader of the take's answer)

| Consumer | Token | `ErrDatasetGone` | Busy, lost or other error |
|---|---|---|---|
| `crud.go:656` take | `keeper.Add`, proceed | `return nil, nil` (success) | `leaseStepError` → mapper |
| `crud.go` revoke, purge, `Finish`, row-tx `CheckDatasetLeaseTx` | run | not reached | not reached |
| `user_delete.go:322` take | `keeper.Add`, `leaseTokens[id]`, revoke | `continue` (id unleased) | `fail(…)` → `Release` |
| `leasedDatasetIDs` → row-tx `CheckDatasetLeaseTx` (`:1519`) | checked | id absent, not checked | n/a |
| `leasedDatasetIDs` → row-tx `LockWikiDirtyForDeleteTx` (`user_delete.go:1331-1335`; r1 F1) | checked for a live dirty claim | id absent, not checked. Safe: the gone dataset's dirty rows are still deleted by `dataset_id` (`:1339`), and the winner's own commit already checked and removed them. X3 checked this id before the fix and no longer does. | n/a |
| `keeper.Finish` / `Release` | registered ids only | nothing registered | registered ids only |
| `deleteDatasetErrorCode`, `deleteUserErrorCode` | n/a | never reached | unchanged |

## 4. Cells and mutants

| Cell | Key / tier | Shape | Expected |
|---|---|---|---|
| **L6** | knowledge_compile, unit (sqlite) | No kc row and no kb row: `BeginDeleteLease` and `BeginRestoreLease` | Both return `ErrDatasetGone` with an empty token, and no kc row exists. |
| **L6m** | knowledge_compile, integration (MySQL) | No kc row. A held transaction has deleted the kb row, uncommitted. The take runs in a goroutine and is seen waiting (bounded). Then commit. | The take returns `ErrDatasetGone`, and no kc row exists. This pins that phase 2 reads the knowledgebase under a lock that waits for the delete, as G3 does for publish. |
| **X5** | `di`, integration (MySQL) | User O owns D and E, with D < E (leases are taken in sorted order, `user_delete.go:316-321`). E's kc row is seeded with a live `restore:` lease, as D9/U9 seed `delete:other`; `BeginRestoreLease` has no route caller. D's snapshot goes stale through X3's pause: on `refuseBlockedTasks`' first query, the one-shot callback runs the dataset route on D to completion. | `DeleteTx` fails with `ErrDatasetLeaseBusy` (on E), and O and E are intact. No kc row exists for D. Then `Publish(D)` creates none, and E's restore lease is intact (same token). |
| **L7m** (r1 F2) | knowledge_compile, integration (MySQL) | The kb row exists and there is no kc row. A test hook between the phases (`beginLeasePhase2Hook`, nil in production, like `publishPhase2Hook` at `scheduler.go:361-364`) commits a kc row carrying a live `delete:other` lease before phase 2 runs. | The take returns `ErrDatasetLeaseBusy`, and the row still carries the `delete:other` token and expiry (not overwritten). |
| X3, X4 | `di` | as in the table | Outcomes unchanged (both routes succeed, no row left). Mechanism text changes: the late take answers gone, with no fresh row. |

**Mutants:**

| Mutant | Patch | Must fail |
|---|---|---|
| `kc-u1-take-creates-without-kb` | Phase 2 skips the knowledgebase check. | L6, L6m, X5 |
| `kc-u1-phase2-no-takeover-check` (r1 F2) | Phase 2 skips the `leaseRefused` check on the row it read back. | L7m |
| `kc-u1-take-kb-read-not-locking` (r1 F3) | Phase 2 reads the knowledgebase row without `FOR SHARE`. Under REPEATABLE READ the plain read still sees the row that the uncommitted delete removed. | L6m |
| `di-u5-user-gone-not-skipped` | The user route treats `ErrDatasetGone` as a failure. | X3 |
| `di-u5-dataset-gone-not-consumed` | The dataset route returns the `ErrDatasetGone` error. | X4 (`CodeServerError`) |

There is no separate dataset-route X5. With the fix, the dataset route returns at the take for a gone dataset, so
no step after the take can fail for it. X4 and its mutant cover that branch.

## 5. Blast radius in existing pins (an implementer step, measured, never guessed)

- Phase 2 needs the `knowledgebase` table and a row for every dataset whose first take finds no kc row. Fixtures
  that lease such a dataset without seeding its knowledgebase row now get `ErrDatasetGone` (or a "no such table"
  error).
- Candidates from the lead read:
  - **`restore_lease_test.go`**: the `"ds-1"` restore tests. `openLeaseTestDB` seeds only `orderKB`.
  - **`rc787_lease_mysql_integration_test.go`**: K1 (`"kb-k1"`) and W7. `rc787OpenMySQL` does not migrate
    `knowledgebase`.
  - The RC-649 O12, T3, T20 and fold pins, and L1-L5 (`orderKB`). Expected to pass if their fixture seeds
    `orderKB`'s knowledgebase row or a kc row first; check.
  - `task/rc787_dirty_fence_test.go` W9: check.
- **Step:** apply the U1 change, run `--test` on `./internal/ingestion/knowledge_compile/...` and
  `./internal/ingestion/task/...` and the kc integration tier, and list the failures.
- **Each failure is fixed by seeding the knowledgebase row** (`seedKnowledgebases`, and migrating `knowledgebase`
  in `rc787OpenMySQL`), never by changing an assertion. A failure that needs an assertion change stops the unit
  and goes to the lead.
- The list feeds the gate's `CELLS` and `KNOWN_FAIL`.

## 6. Where it lands (decision for the reviewer to confirm)

This follows the table's §7 rule: fix on the owning unit's branch.
1. **`rc787/u1`:** add the §2.1 change (with the nil-in-production `beginLeasePhase2Hook`), L6, L6m and L7m, the
   fixture seeds from §5, and the three `kc-u1-…` mutants.
   Gate: the U1 tiers.
2. **`rc787/u2`:** merge the new u1, then add §2.2. **`rc787/u3`:** merge the new u1, then add §2.3. The gate's
   `BASE` moves to the new u1 head, so the per-unit allowlist does not see U1's files as the unit's own.
3. **`rc787/u5`:** re-merge u3 and u2, then add X5 and the two `di-u5-…` mutants with M0's cells.
4. M0's X3/X4 mechanism text in `m0_shape_table.md` is updated. The outcomes are not.

The alternative is landing everything on u5 in one commit, since u5 replaces u2/u3 as M1's input. It is fewer
merges, but it breaks the ownership rule, and the per-unit gate runs on the merged tree would then cite cells that
are not on their branches. Not chosen.

## 7. Residuals and failure states

- **Residual (stated, not fixed):** a kc row that already exists for a gone dataset (an RC-734-class orphan made
  before U1's guard) still takes the found-row path and is leased. The take did not create it. A route that
  commits deletes it; a route that fails leaves it as it was.
- **Residual:** lab data may already hold such orphans. Counting them is a read-only lab query, run before the
  deploy (§4 of the merge plan).
- **Not addressed:** `BeginRestoreLease`/`TouchRestoreLease` have no non-test caller in this tree. Whether that is
  dead API is a separate question, not this fix.
  - **Settled 2026-12-18 (18e): not dead, keep.** Both came in with upstream's `ee-sync` commit `72ea8b06dd`
    (#23136, wiki-page version restore). The whitelist entry that commit added to `internal/ingestion/arch_test.go`
    names the only production caller: "the content restore in internal/service/datasetcontent". That package is
    absent from this tree and from upstream (`origin/main` `a319f41ec0`: 0 paths). The `!ee` `stub.go` states that
    this build has no restore, so the caller is out of tree. That it lives in the enterprise build is inferred.
    Upstream still carries both functions (`origin/main`, `v1.1.0`), so deleting them here would only diverge from
    upstream at the next release merge. `plan.md` §touch already treats `TouchRestoreLease` as the EE contract.
- **Failure states:**
  - L6m cannot observe the take waiting (for example, sqlite semantics leak into the MySQL runner): stop and report
    the statement log.
  - A §5 fixture failure needs an assertion change: stop, lead.
  - X5 finds the row anyway: the fix is incomplete. Back to step 1 with the evidence.
