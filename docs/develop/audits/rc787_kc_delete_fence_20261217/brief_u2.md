# Implementer brief: RC-787 U2 (dataset route: delete lease, keeper, commit-time checks, kc and file_commit rows)

Worktree `/home/jo/rf/ragflow_go-rc787u2`, branch `rc787/u2`, base `12b7d425a4` = U1's final commit (the lead fills it in at
launch; `codegraph init` and `index` have run there). U3 runs in parallel in `/home/jo/rf/ragflow_go-rc787u3` on the
same base; the two units touch disjoint files.

The plan is binding: `/home/jo/rf/ragflow_go/docs/develop/audits/rc787_kc_delete_fence_20261217/plan.md` r2.1.
- Read §0, §2.2, §2.5 and §3 whole. §2.5 overrides §2.2 where they differ. Where the plan says `ErrDatasetChanged`
  for a lost lease, read `knowledge_compile.ErrDatasetLeaseLost` (R3-1).
- The U1 API is frozen: `brief_u1.md` §B. Read it whole; do not change `internal/ingestion/**`.
- Where this brief and the plan differ, this brief wins: §A lists every lead correction with its reason.

Gate: `/home/jo/rf/ragflow_go/docs/develop/audits/scripted_steps_20261212/rc787u23_gate.sh`, run as
`U=u2 BASE=12b7d425a4 bash $G …`. Read its header, `ALLOW`, `CELLS`, `CITED` and `ALL_MUT`.

## A. Hard facts (verified by the lead on `6bcf7caf16`; U1 does not touch these files)

- **Repo rules** are in `/home/jo/rf/ragflow_go/.claude/CLAUDE.md`. Go tests run only through the gate, never raw
  `go test`/`go build`. Leave `.codegraph/` and `.serena/` alone and never stage them.
- **U1 contracts as shipped** (`12b7d425a4`; Sol r1 `review_u1_diff_r1.md` "Checked and clean", Neon r2 SHIP):
  - `CheckDatasetLeaseTx` takes `FOR UPDATE` by primary key in the caller's transaction. A missing row, an empty or
    different token, or a NULL or elapsed expiry returns a wrapped `ErrDatasetLeaseLost`. Query errors, 1205/1213
    included, come back unwrapped: U2 maps them through `dao.IsLockConflict`, U3 through `RetryLockConflicts`.
    `token == ""` (no `dao.DB`) always refuses, so every fixture that reaches the route must set `dao.DB` to its
    test database.
  - `LockWikiDirtyForDeleteTx`: empty input returns `nil, nil`. It does a plain id read, then a primary-key
    `FOR UPDATE` in sorted batches of 1000. Rows that vanished or moved to another dataset are left out of the
    returned keys. A live running claim returns a wrapped `ErrDatasetLeaseLost`, and lock errors are returned raw.
    The locks are not always gap-free (Sol F5): a key deleted between the two reads takes a gap lock, which gives
    a bounded wait and no cycle. Do not cite "no gap lock".
  - The refusal on a live claim can also fire in the W9 window (Sol F6). There, a claim whose snapshot predates
    the lease commit is `running` under a live lease until the fence resets it. That is the intended DC refusal
    path (a 409 with rows kept), not a lapse, and a pin must not treat it as a defect.
- **Code lookup.** CodeGraph first, run in the worktree (`codegraph explore|callers|impact <symbol>`); Serena
  `find_referencing_symbols` for callbacks and method values; grep/read for literals and prose.
- **Runner.** Unit tier: SQLite, no services; SQLite ignores `FOR UPDATE`/`FOR SHARE`, so lock behaviour is pinned
  only in `dsi`. The `it` tier uses a throwaway database in the lab MySQL (`mysqltest.Open(t, db, params)`, `params`
  are extra DSN parameters starting with `&`) and qdrant-go on its private network. Runs are serialized by `flock`;
  waiting on U3's run is normal.
- **`deleteDataset`** (`internal/service/dataset/crud.go:580-857`), in order today:
  - fork profile read (`:583`); non-fork stop of ingestion (`:593`); documents read (`:608`);
    `cleanupCtx := context.WithTimeout(ctx, 5m)` (`:611`);
  - `forkrun.GuardForkDocuments(ctx, …)` (`:617`), deferred `Release`, `Purge` (`:622`);
  - fork only: `forkrun.BumpPurgeTokenUnderFence(ctx, …)` (`:631`);
  - object removals and bucket removal on `cleanupCtx` (`:635-664`);
  - `d.deleteDatasetEngineData(ctx, …)` (`:666`); legacy vision (`:673`), visual graph (`:679`), compile store
    drop (`:691`), all on `cleanupCtx`;
  - folder-id read on `dao.DB` (`:699`); then `datasetDeleteRowsSeam(kb.ID)` (`:705`; declared `:35-37`, used by
    `crud_delete_late_document_test.go:60`);
  - the row transaction (`:722-838`): folder lock, mappings, files, documents `FOR UPDATE` + snapshot refusal
    (`ErrDatasetChanged`, `:762`), documents, ingestion tasks + logs, folder row, **knowledgebase delete** (`:802`),
    fork profile, index/document tasks, `dao.DeleteDatasetRows` (visual-graph task rows only), versions (EE stub),
    chunk runtime (EE stub);
  - post-commit drops (`:842-854`).
- **The dataset route deletes no kc, backlog, inflight, `wiki_document_dirty`, `file_commit` or `file_commit_item`
  row today.** All of these are new here (plan §2.2 step 5, RC-792).
- **`deleteDatasetErrorCode`** (`crud.go:47-52`): `ErrDatasetChanged` or `dao.IsLockConflict` → `CodeConflict`,
  else `CodeServerError`. Find its callers with CodeGraph and report them.
- **`file_commit`** has `folder_id` (indexed); **`file_commit_item`** has `commit_id` in the unique index
  `idx_commit_file` (`internal/entity/file_commit.go:24,50`). Plan §2.2: the dataset's commits are those with
  `folder_id = kb.ID`.
- **The row transaction has no `RetryLockConflicts`**: a 1205/1213 returns `CodeConflict` through
  `dao.IsLockConflict`, as today (R3-9).
- **Test fixtures.** `serviceTestModels()` (`internal/service/dataset/setup_test.go:41`) migrates neither the kc
  tables, `wiki_document_dirty` nor `file_commit*`. After U2 every existing dataset-delete test reads them. Add the
  five entities to that one helper (or to `datasetTestExtraModels`); do not edit tests one by one.
  - Three `service/document` MySQL tests reach `DeleteDatasets` on a fresh database and migrate neither the kc
    tables nor `wiki_document_dirty` (two also lack `file_commit*`): `lock_order_mysql_integration_test.go:48-50`,
    `dataset_delete_late_insert_mysql_integration_test.go:47-49`, `link_race_mysql_integration_test.go:126-131`
    (review F1). They are in the gate's U2 allowlist for that fixture change only. Never weaken an
  assertion. The gate lists every existing test file you change; the report gives each a one-line reason.
- **Storage hooks in tests.** Tests swap storage with `storage.GetStorageFactory().SetStorage(…)` (see
  `crud_delete_test.go:54,99`). A test that needs to act during the cleanup steps wraps the memory storage and runs
  its hook in `Remove`/`RemoveBucket`. Add no production seam for that.
- **Lead corrections to plan §3** (binding here):
  1. **S10c.** Plan §3 creates the lapse *before* `Finish`. A lapsed lease makes `Finish` refuse (U1 K2), so the
     commit-time checks would never run and their mutants could not be killed. The route pins create the lapse
     **after `Finish`**, in `datasetDeleteRowsSeam`, by setting `claim_expires_at` into the past. That is valid
     after `Finish`: no touch runs any more (U1 K5), so there is nothing to re-arm. The lapse before `Finish` stays
     pinned by U1 K2.
  2. **S10d** (no touch during the row transaction) is U1 K5 plus D10's ordering (`Finish` runs before
     `datasetDeleteRowsSeam`). No route cell.
  3. **The cause rule** (§2.2 step 2, R3-1, R3-9c) is its own cell, D10x, on a small unexported helper.
  4. **The keeper-cancel wiring** (plan S10, R3-2): `RestoreLeaseTTL` is 30 min and U1's seams are unexported, so
     the route reaches its keeper through one unexported package var `newDeleteLeaseKeeper =
     knowledge_compile.NewDeleteLeaseKeeper`. Cell D10k wraps it with a parent built by
     `context.WithCancelCause` and cancels that parent with `ErrDatasetLeaseLost` from the storage hook:
     `context.Cause(leaseCtx)` then carries the parent's cause (review F3).
  5. **The dirty check** gets its own cell, DC (live lease, a `running` live dirty row). After a lapse both checks
     refuse, so D10cR is killed only by removing both.
- If a fact here or in the plan looks wrong against the code, STOP and report it with evidence. Don't work around it.

## B. Design (plan §2.2 + §2.5, as the code must read)

1. **Keeper first.** After the documents read: `keeper, leaseCtx := newDeleteLeaseKeeper(ctx)` (§A correction 4);
   `cleanupCtx` derives from `leaseCtx` (5 min, as today). `GuardForkDocuments` and its `Purge` run on `leaseCtx`.
2. **Take.** After `GuardForkDocuments` returns and **before** `forkGuard.Purge()` (plan §2.2 step 2; review F4): `token, err := knowledge_compile.BeginDeleteLease(leaseCtx, kb.ID)`;
   `keeper.Add(kb.ID, token)`; then `knowledge_compile.RevokeWikiDirtyClaims(leaseCtx, kb.ID)`. From the take on a
   deferred `keeper.Release` runs on any error and is skipped after a successful commit.
3. **Every external step after the take on `cleanupCtx`/`leaseCtx` (R3-2):** `BumpPurgeTokenUnderFence`,
   `deleteDatasetEngineData`, and the folder-id read (`dao.DB.WithContext(leaseCtx)`). No step after the take runs
   on the raw `ctx`.
4. **Cause rule.** One unexported helper: when a step fails and
   `errors.Is(context.Cause(leaseCtx), knowledge_compile.ErrDatasetLeaseLost)`, return that cause wrapped with the
   step; otherwise return the step's error unchanged (a parent cancel leaves the cause `context.Canceled`; the
   5-minute timeout leaves it nil).
5. **`keeper.Finish(ctx)`** after the compile-store drop and **before** the folder-id read and
   `datasetDeleteRowsSeam`.
6. **Row transaction**, unchanged up to and including the folder-row delete (`:797`). Then, before the knowledgebase
   delete:
   - `file_commit` ids by `folder_id = kb.ID` and `file_commit_item` ids by `commit_id IN ?` (plain reads); then
     `DELETE file_commit_item WHERE id IN ?` and `DELETE file_commit WHERE id IN ?`, sorted, batched at 1000,
     skipped when empty (R3-9b);
   - `ids, err := knowledge_compile.LockWikiDirtyForDeleteTx(tx, []string{kb.ID})`; then delete
     `wiki_document_dirty` by those primary keys (R3-4), batched, skipped when empty;
   - the knowledgebase delete and the rest of the transaction, unchanged;
   - **last:** `knowledge_compile.CheckDatasetLeaseTx(tx, kb.ID, token)`, then delete kc, backlog and inflight by
     `dataset_id` (in that order: the scheduler's).
7. **Error codes:** `deleteDatasetErrorCode` adds `errors.Is(err, knowledge_compile.ErrDatasetLeaseBusy)` and
   `errors.Is(err, knowledge_compile.ErrDatasetLeaseLost)` → `CodeConflict`.
8. Post-commit drops unchanged. No release after a commit: the row is gone.

## C. Pins (cells; test names are `TestRC787<cell>_<Description>`, subtests allowed)

New files `internal/service/dataset/rc787_*_test.go`; MySQL pins in `rc787_*_mysql_integration_test.go` whose first
line is `//go:build integration`. "Rows kept" means the knowledgebase and document rows still exist and the kc row
is not deleted.

| Cell | Key | Pin | Mutant (`ALL_MUT`) |
|---|---|---|---|
| D1 | dsu | no kc row: during the delete (storage hook) the kc row exists with a `delete:` owner; after the commit no kc row | `dsu-u2-no-lease-take`, `dsu-u2-no-kc-delete` |
| D2 | dsu | idle/completed row, empty queues: `delete:` owner during the delete; rows gone after | `dsu-u2-no-lease-take` |
| D3 | dsu | pending with backlog, no lease: during the delete the scheduler's `TryClaim` and `Claim` do not acquire; after, kc and backlog rows gone | `dsu-u2-no-lease-take`, `dsu-u2-no-backlog-delete` |
| D4 | dsu | live worker lease: inflight folded; the worker's `WithDatasetLock` with its old token sees another token (no write) | `dsu-u2-no-lease-take` |
| D6 | dsu | expired worker lease, token set: taken (`delete:` owner during the delete) | `dsu-u2-no-lease-take` |
| D7 | dsu | failed row: state `failed` kept during the delete; rows gone after | `dsu-u2-no-lease-take`, `dsu-u2-no-kc-delete` |
| D8 | dsu | live `restore:` lease: busy, `CodeConflict`, nothing removed (objects, rows, and no fork purge ran) | `dsu-u2-busy-not-conflict` |
| D9 | dsu | live `delete:` lease (concurrent delete): busy, `CodeConflict` | `dsu-u2-busy-not-conflict` |
| D10 | dsu | token changed during the cleanup (storage hook): `ErrDatasetLeaseLost`, `CodeConflict`, `datasetDeleteRowsSeam` **not reached**, rows kept; a repeat after the foreign lease is released succeeds | `dsu-u2-no-finish` |
| D10x | dsu | cause helper: cause `ErrDatasetLeaseLost` → returned (wrapped, `errors.Is` holds); cause `context.Canceled` (parent cancel) or nil → step error unchanged | `dsu-u2-cause-dropped` |
| D10k | dsu | keeper cancel during the cleanup (§A correction 4; the test storage wrapper returns `ctx.Err()` on a done context): the next object is **not** removed, the error wraps `ErrDatasetLeaseLost`, `CodeConflict`, rows kept | `dsu-u2-cleanup-on-raw-ctx` (`cleanupCtx` derived from `ctx`) |
| D10a | dsu | token changed in `datasetDeleteRowsSeam` (after `Finish`): `ErrDatasetLeaseLost`, `CodeConflict`, rows kept | `dsu-u2-no-kc-check` |
| D10cF | dsu | lapse after `Finish` (seam), dirty claim finished (row deleted): refuses, rows kept | `dsu-u2-no-kc-check` |
| D10cP | dsu | lapse after `Finish`, dirty claim failed (row `pending`): refuses, rows kept | `dsu-u2-no-kc-check` |
| D10cR | dsu | lapse after `Finish`, dirty claim `running` with a live claim: refuses, rows kept | `dsu-u2-no-commit-checks` (both checks removed) |
| DC | dsu | live lease, a `running` live dirty row of the dataset inserted in the seam: refuses `ErrDatasetLeaseLost`, rows kept | `dsu-u2-no-dirty-check` |
| D11a | dsu | failure after the take (storage `Remove` error), row not failed: lease released (owner empty), a `TryClaim` acquires | `dsu-u2-no-release` |
| D11b | dsu | same failure, row failed: released, still `failed`, not claimable | `dsu-u2-no-release` |
| D11c | dsu | revoke fails after the take (no `wiki_document_dirty` table in that fixture): the lease is released | `dsu-u2-add-after-revoke` (`Add` moved after the revoke) |
| W3 | dsu | the dataset's dirty rows deleted in the row transaction; another dataset's dirty rows kept | `dsu-u2-no-dirty-delete` |
| D12 | dsu | a page commit (`file_commit` with `folder_id = kb.ID` + items) inserted before the delete: both gone after; another folder's commit kept | `dsu-u2-no-commit-delete` |
| D5 | dsi | a worker inside `WithDatasetLock` (fn blocked on a channel) when the delete starts: the take waits (`mysqltest.AwaitLockWait`), then proceeds after the worker commits; the delete succeeds | `dsi-u2-no-lease-take` |
| D5b | dsi | the worker holds past the lock-wait timeout (DSN `&innodb_lock_wait_timeout=1` on the delete's `dao.DB`): busy, `CodeConflict`, nothing removed | `dsi-u2-no-lease-take` |
| K1e | dsi | end-to-end deletes of empty datasets on MySQL, repeated until a take and its `Finish` fall in the same second (at least once in 10 tries; the test records the seconds and fails if none shared one): each succeeds, no kc row after (plan P-K1; review F8) | `dsi-u2-touch-rowsaffected` (the U1 touch decides by `RowsAffected`) |
| G4d | dsi | an open transaction holds an uncommitted `file_commit_item` insert under an **existing commit of the dataset** (review F2) while the delete runs, DSN `&innodb_lock_wait_timeout=1`: the delete completes within 5 s with no lock wait | `dsi-u2-commit-items-by-range` (`DELETE … WHERE commit_id IN ?`) |
| W5 | dsi | plan W5 (F1, qdrant): a dirty compile that resumes after the revoke and the first store drop and writes MAP cache leaves no compile collection after the commit | none: characterization (AdmitCreate and the post-commit drop both close it; review F11) |

Cited (must still PASS): `TestDatasetDeleteRacingAnEventWriterLeavesNoLogOnMySQL` (dsi).

If a mutant survives because another layer already refuses,
STOP and report it with the run log; don't loosen the pin and don't change the mutant.

## D. Fixed command list (stop on the first failure; reason only on a STOP)

Set `G=/home/jo/rf/ragflow_go/docs/develop/audits/scripted_steps_20261212/rc787u23_gate.sh`, export `U=u2
BASE=12b7d425a4`, and run every command from `/home/jo/rf/ragflow_go-rc787u2`.

1. **Impact first.** `codegraph impact` on `deleteDataset`, `deleteDatasetErrorCode` and `datasetDeleteRowsSeam`;
   `codegraph callers deleteDataset`. Record every production caller and test reached in "Impact checked".
2. Implement §B.
3. Fix the fixtures (§A).
4. Write the pins in §C.
5. `bash $G go`.
6. `bash $G unit dsu`, then `ku`, `tu`, `su`, `du`, `hu`, `au`, `iu`, `ar`, `dau` (one call each, or `bash $G unit`).
7. `bash $G it dsi`, then `ki`, `ti`, `si`, `di`.
8. **Commit** with explicit paths, never `git add -A` or `.`: `git add <files> && git commit -m "feat(dataset):
   RC-787 U2 dataset delete under the delete lease, commit-time checks, kc and page-commit rows"`. Keep the
   configured author; add the trailer `Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>`.
   Before step 9, `git status --short -- internal` must be empty, untracked files included: the mutant restore runs
   `git clean` on `internal/`.
9. **Mutants.** Write every `-u2-` mutant of `ALL_MUT` as a `git diff` patch against the commit, to
   `/home/jo/rf/ragflow-go-lab/build-wp17/rc787u2-evidence/mutants/<id>.patch`; then `bash $G mutants`. Every mutant
   must be KILLED; on SURVIVED or PARTIAL fix the pin, re-run steps 5-7, amend, re-run `mutants`.
10. `git status --short` must show no tracked changes. Then report.

Never edit the gate or a file under test while a gate run is in flight.

## E. Report

Write it to `/home/jo/rf/ragflow_go/docs/develop/audits/rc787_kc_delete_fence_20261217/u2_impl_report.md`, then
return a short summary. It contains: the commit SHA; every gate step's `ok` or `STOP` line, verbatim; the mutants
table (`rc787u2-evidence/mutants.tsv`) and, for every KILLED row, the failing assertion quoted from its log (the
`no-lease-take` mutants are also caught by the commit-time kc check; the quote shows which assertion bit, review
F10); "Impact checked"; every existing test file changed, each with a one-line
reason; the callers of `deleteDatasetErrorCode`; any fact you challenged; anything UNVERIFIED; failures in the fixed
shape UNIT, VERDICT, REASON, EVIDENCE (file:line or command output), SCOPE.
