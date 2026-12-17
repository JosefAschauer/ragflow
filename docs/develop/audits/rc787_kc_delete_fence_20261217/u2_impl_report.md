# RC-787 U2 implementation report (dataset delete route)

Worktree `/home/jo/rf/ragflow_go-rc787u2`, branch `rc787/u2`, base `12b7d425a4`.

**Commit: `4f0e056e2a`** `feat(dataset): RC-787 U2 dataset delete under the delete lease, commit-time checks, kc and page-commit rows`
(10 files, +1177 -25). `git status --short` after the mutant run shows no tracked changes (only the untracked `.codegraph/`).

## Gate lines (verbatim, last run on the committed content)

```
ok   step=scope+gofmt 10 files
existing test files changed (5; each needs a reason in the report): internal/service/dataset/crud_delete_lockorder_test.go internal/service/dataset/setup_test.go internal/service/document/dataset_delete_late_insert_mysql_integration_test.go internal/service/document/link_race_mysql_integration_test.go internal/service/document/lock_order_mysql_integration_test.go
ok   step=unit-ku whole package ok, cells PASS: L1 L2 L3 L4 L5 C1 C2 K2 K3 K4 K5 K6 D10b W1 G1 G2, cited PASS: 2 (log .../rc787u2-evidence/unit_ku.log)
ok   step=unit-tu whole package ok, cells PASS: W2 W4 W9, cited PASS: 0
ok   step=unit-iu whole package ok, cells PASS: none, cited PASS: 0
ok   step=unit-ar whole package ok, cells PASS: none, cited PASS: 0
ok   step=unit-su whole package ok, cells PASS: none, cited PASS: 0
ok   step=unit-du whole package ok, cells PASS: none, cited PASS: 0
ok   step=unit-dsu whole package ok, cells PASS: D1 D2 D3 D4 D6 D7 D8 D9 D10 D10x D10k D10a D10cF D10cP D10cR DC D11a D11b D11c W3 D12, cited PASS: 0
ok   step=unit-au whole package ok, cells PASS: none, cited PASS: 0
ok   step=unit-hu whole package ok, cells PASS: none, cited PASS: 0
ok   step=unit-dau whole package ok, cells PASS: none, cited PASS: 0
ok   step=it-dsi whole package ok (tag integration, mysql runner + qdrant-go), cells PASS: D5 D5b K1e G4d W5, 7 SKIP
ok   step=it-ki whole package ok (tag integration, mysql runner + qdrant-go), cells PASS: L4m K1 W6 W7 G3 G5 G6, 0 SKIP
ok   step=it-ti whole package ok (tag integration, mysql runner + qdrant-go), cells PASS: none, 2 SKIP
ok   step=it-si whole package ok (tag integration, mysql runner + qdrant-go), cells PASS: none, 9 SKIP
ok   step=it-di whole package ok (tag integration, mysql runner + qdrant-go), cells PASS: none, 3 SKIP
ok   step=mutants 17/17 killed by every listed cell
```

The cited test `TestDatasetDeleteRacingAnEventWriterLeavesNoLogOnMySQL` passes (gate: dsi package ok, cited checked). The 7/9/3/2
SKIPs are pre-existing (no `TestRC787` test skips; the gate fails on that). The three `service/document` MySQL tests I changed
(`TestUploadRacingDatasetDeleteDoesNotDeadlockOnMySQL`, `TestInsertAfterDatasetDeleteLockedItsDocumentsWaitsOnMySQL`, link race)
ran in `it-di`; the first two show `--- PASS` in `it_di.log`.

Step history: the first `unit dsu` run STOPPED on `TestDeleteDatasetFollowsTheLockOrder` (see "Facts challenged" 2); the first
`it dsi` run STOPPED on K1e (see "Facts challenged" 1). Each was one fix-verify cycle. The first `it dsi` invocation of the final
form was started twice by mistake (the first was moved to the background; both completed, same package, no source edit between).

## Mutants (`rc787u2-evidence/mutants.tsv`) and the assertion that bit

| mutant | verdict | failing assertion (first quoted line of the mutant log) |
|---|---|---|
| dsi-u2-commit-items-by-range | KILLED (G4d) | `rc787_delete_lease_mysql_integration_test.go:209: delete next to an open item insert = delete dataset kb-1: delete the page commit items: Error 1205 (HY000): Lock wait timeout exceeded` |
| dsi-u2-no-lease-take | KILLED (D5 D5b) | D5 `:94 delete after the worker committed = ... check the delete lease: ... kb-1 is no longer held by this delete`; D5b `:114 delete under a held row = ... check the delete lease: Error 1205 ..., want ErrDatasetLeaseBusy` |
| dsi-u2-touch-rowsaffected | KILLED (K1e) | `:166: try 0: delete of an empty dataset = ... confirm the delete lease: knowledge_compile: the dataset lease was lost: kb-1` |
| dsu-u2-add-after-revoke | KILLED (D11c) | `rc787_delete_lease_test.go:430: the lease stays after a failed revoke: owner "delete:knowledgecompile-..." token "..."` |
| dsu-u2-busy-not-conflict | KILLED (D8 D9) | `:189: code 500, want CodeConflict` / `:196: code 500, want CodeConflict` |
| dsu-u2-cause-dropped | KILLED (D10x) | `:258: got step failed: context canceled, want the lease cause wrapped with the step` |
| dsu-u2-cleanup-on-raw-ctx | KILLED (D10k) | `:304: objects removed = "obj-1,obj-2", want only obj-1 (the next object must not be removed after the cancel)` |
| dsu-u2-no-backlog-delete | KILLED (D3) | `:90: queue entries after the delete: backlog 2, inflight 0` |
| dsu-u2-no-commit-checks | KILLED (D10cR) | `:356: delete = <nil>, want ErrDatasetLeaseLost` |
| dsu-u2-no-commit-delete | KILLED (D12) | `:473: commits of the deleted dataset = 2, want 0` |
| dsu-u2-no-dirty-check | KILLED (DC) | `:370: delete = <nil>, want ErrDatasetLeaseLost` |
| dsu-u2-no-dirty-delete | KILLED (W3) | `:448: dirty rows of the deleted dataset = 2, want 0` |
| dsu-u2-no-finish | KILLED (D10) | `:235: the row transaction seam was reached 1 times, want 0` |
| dsu-u2-no-kc-check | KILLED (D10a D10cF D10cP) | `:315 / :328 / :339: delete = <nil>, want ErrDatasetLeaseLost` |
| dsu-u2-no-kc-delete | KILLED (D1 D7) | `:60: the scheduling row stays after the delete` (D1), `:141` (D7) |
| dsu-u2-no-lease-take | KILLED (D1 D2 D3 D4 D6 D7) | the in-flight hook assertions bit first, e.g. D1 `:56 during the delete: no scheduling row, want a delete: lease`, D2 `:69 during the delete: claim owner "" token "", want a delete: lease`; the commit-time kc check then also refuses (`:58/:71 delete = ... check the delete lease: ... kb-1 has no scheduling row / is no longer held by this delete`), as the brief predicted (review F10). |
| dsu-u2-no-release | KILLED (D11a D11b) | `:390: the lease stays: owner "delete:knowledgecompile-..." token ... expires ...`; D11b `:409: row after the failure: owner "delete:..." ... state "failed", want released and failed` |

All 17 patches are `git diff` patches against `4f0e056e2a` in `/home/jo/rf/ragflow-go-lab/build-wp17/rc787u2-evidence/mutants/`.
The mutants `dsi-u2-no-lease-take` and `dsu-u2-no-lease-take` are the same patch (the take, i.e. `BeginDeleteLease`, replaced by
`leaseToken := ""`); `dsi-u2-touch-rowsaffected` patches `internal/ingestion/knowledge_compile/restore_lease.go` (`touchDatasetLease`
decides by `RowsAffected`). Control run on HEAD passed every named cell first.

## Impact checked

- `codegraph impact deleteDataset` (63 affected symbols): production caller `DatasetService.DeleteDatasets` (`crud.go:458`, call
  at `:555`) only; the rest are tests in `internal/service/dataset` (`crud_delete_test`, `crud_vision_delete_test`,
  `crud_delete_fork_task_test`, `crud_delete_projection_test`, `crud_store_drop_test`, `crud_delete_late_document_test`, the
  `fork_*`, `rc650_x8_*`, `rename_folder_test`, `update_test`) and the three `service/document` MySQL tests. `DeleteDatasets` is
  reached from `internal/handler/dataset.go` (the HTTP route) only through the service; no method value of `deleteDataset` exists
  (grep: no non-test reference other than `crud.go:555`).
- `codegraph impact deleteDatasetErrorCode`: callers `DeleteDatasets` (`crud.go:558`) and two tests
  (`crud_delete_late_document_test.go:89/90` `TestDeleteDatasetRefusesALateDocument`, `:200/201/206`
  `TestDeleteDatasetKeepsALockConflict`).
- `datasetDeleteRowsSeam` (var, `crud.go:37`): read only in `deleteDataset` (`:705`); assigned only by tests (the existing late-document,
  vision, store-drop, fork-task, projection, lockorder tests and the new fixture).
- Reach of the new guards (the lease take, `LockWikiDirtyForDeleteTx`, `CheckDatasetLeaseTx` and the kc deletes) is the one writer
  `deleteDataset`; its only production entry is `DeleteDatasets`. The user route (`user_delete.go`) is U3's.
- Tests that execute `deleteDataset` and so read the kc, dirty and `file_commit*` tables: fixed once in `serviceTestModels()`.

## Existing test files changed (reason)

- `internal/service/dataset/setup_test.go`: `serviceTestModels()` migrates the three kc tables, `wiki_document_dirty`, `file_commit`
  and `file_commit_item` (6 entities; the brief says five), which every dataset delete now reads.
- `internal/service/dataset/crud_delete_lockorder_test.go`: **assertion changed, see "Facts challenged" 2**. The recorded
  lock-order sequences now include the scheduling-row transactions; the row transaction ends with `knowledge_compile_docs`.
- `internal/service/document/lock_order_mysql_integration_test.go`: fresh-database migrate list adds the kc tables,
  `wiki_document_dirty`, `file_commit*` (the dataset delete reads them).
- `internal/service/document/dataset_delete_late_insert_mysql_integration_test.go`: same migrate-list addition.
- `internal/service/document/link_race_mysql_integration_test.go`: migrate list adds the kc tables and `wiki_document_dirty`
  (it already had `file_commit*`).

New files: `rc787_fixture_test.go`, `rc787_delete_lease_test.go` (dsu), `rc787_delete_lease_mysql_integration_test.go` (D5, D5b, K1e,
G4d), `rc787_w5_qdrant_integration_test.go` (W5), all in `internal/service/dataset/`.

## Callers of `deleteDatasetErrorCode`

`DatasetService.DeleteDatasets` (`crud.go:558`, the only production caller); tests `TestDeleteDatasetRefusesALateDocument` and
`TestDeleteDatasetKeepsALockConflict` (`crud_delete_late_document_test.go`). The new pins call it from `rc787_delete_lease_test.go`
and the integration file. It now maps `ErrDatasetChanged`, `knowledge_compile.ErrDatasetLeaseBusy`,
`knowledge_compile.ErrDatasetLeaseLost` and `dao.IsLockConflict` to `CodeConflict`.

## Production change (as built, `internal/service/dataset/crud.go`)

- Unexported seam var `newDeleteLeaseKeeper = knowledge_compile.NewDeleteLeaseKeeper` and helper
  `leaseStepError(leaseCtx, step, err)` (cause rule: `errors.Is(context.Cause(leaseCtx), ErrDatasetLeaseLost)` returns the cause
  wrapped with the step, else the step error unchanged).
- Order in `deleteDataset`: documents read, keeper + `leaseCtx`, deferred `keeper.Release(ctx)` unless `committed`, `cleanupCtx`
  derived from `leaseCtx`, `GuardForkDocuments(leaseCtx, ...)`, `BeginDeleteLease(leaseCtx, kb.ID)`, `keeper.Add`,
  `RevokeWikiDirtyClaims`, then `forkGuard.Purge()`, the purge-token bump (on `leaseCtx`), object and bucket removal (`cleanupCtx`),
  engine data (`leaseCtx`), legacy vision, visual graph, compile store drop, `keeper.Finish(ctx)`, the folder-id read on
  `dao.DB.WithContext(leaseCtx)`, the seam, the row transaction.
- Row transaction after the folder-row delete and before the knowledgebase delete: `file_commit` ids (`folder_id = kb.ID`),
  `file_commit_item` ids (`commit_id IN ?`, batched), primary-key deletes of items then commits, `LockWikiDirtyForDeleteTx` then a
  primary-key delete of the locked `wiki_document_dirty` ids; last, `CheckDatasetLeaseTx` and the deletes of kc, backlog and inflight
  by `dataset_id`. The helpers `idBatches`, `deleteByIDs`, `deleteByColumn` sort, batch at 1000 and skip an empty list.
- Defer order: the keeper release is registered right after the keeper is created (not only after the take), so an early failure
  also cancels `leaseCtx`; before the take it has no lease and ends nothing. Taking `Add` before the revoke is what D11c pins.

## Facts challenged

1. **Second-precision `DATETIME` (brief §A K1e, plan §3).** The lab MySQL schema from `AutoMigrate` stores `claim_expires_at` as
   `DATETIME(3)` (the first K1e run read expiries such as `18:11:41.003`, take and Finish always differing by a few ms), so the
   same-value case never occurs on that schema and K1e could not pass as briefed ("0 of 10 tries"). K1e therefore narrows the column
   on its own throwaway database with `ALTER TABLE knowledge_compile_docs MODIFY claim_expires_at DATETIME NULL` before the tries, and
   aligns each try to the start of a second. It then showed 10 of 10 tries with the same stored expiry. What this proves: the touch
   does not decide by `RowsAffected` where the column has second precision. Whether the production schema has `DATETIME(0)` or
   `DATETIME(3)` I did not determine; U1's K1 (fixed clock) covers the same-value case on the real schema independent of this.
2. **"Existing tests change for fixtures only" (brief §A).** `TestDeleteDatasetFollowsTheLockOrder` pins the exact sequence of the
   lock-ordered tables per transaction and fails on the new, intended lock sequence `[knowledge_compile_docs] [task]
   [knowledge_compile_docs] [document ... task knowledge_compile_docs]`. Its expectation now lists them
   (take, bump, Finish, then the row transaction ending in the scheduling row, the rule "kc row last"). No assertion was
   weakened (it names more locks, in the intended order). The gate allowlist admitted the file.
3. Brief §A "five entities": six are migrated (kc, backlog, inflight, `wiki_document_dirty`, `file_commit`, `file_commit_item`).

## UNVERIFIED

- Lock behaviour on the SQLite unit tier is unpinned by design; it is pinned only by D5, D5b, K1e, G4d (MySQL, all PASS).
- Production column precision of `claim_expires_at` (see 1).
- Whether `Release` after a failure that follows a forced `Finish` timeout behaves under a hung DB; not exercised (U1 K-cells cover
  the keeper).
- The gate does not run the ee build, `go vet` or the binary-help check (this change adds no binary mode); not run.

## Failures (fixed shape)

- UNIT: `unit dsu` (first run), VERDICT: STOP, REASON: `TestDeleteDatasetFollowsTheLockOrder` expected the pre-RC-787 lock
  sequence, EVIDENCE: `crud_delete_lockorder_test.go:74: transactions locked tables in order [[knowledge_compile_docs] [task]
  [knowledge_compile_docs] [document ingestion_task knowledgebase fork_dataset_profile fork_object_inventory fork_document_config task
  knowledge_compile_docs]], want [[task] [document ...]]`, SCOPE: that test's expectation (fixed, "Facts challenged" 2).
- UNIT: `it dsi` (first run), VERDICT: STOP, REASON: K1e premise (second-precision column) false on the AutoMigrate schema,
  EVIDENCE: `take and Finish stored the same expiry in 0 of 10 tries`, SCOPE: K1e fixture only (fixed, "Facts challenged" 1).

## RC-805 (stage u2)

Status: STOPPED at step 3 (fallout classification). No route edit, no seed commit, no mutants run.

- Merge SHA (rc787/u2): `7359ea5398` (clean, no conflict). Pre-state evidence copy: `/home/jo/rf/ragflow-go-lab/build-wp17/rc787u2-evidence-pre-rc805` (made after the merge command, before any gate run; the merge touches no evidence).
- Impact (before edit, partial): `codegraph impact deleteDataset` = 88 affected symbols (DeleteDatasets + the crud_*_test files); `codegraph callers BeginDeleteLease` = 13 (U1 tests, W9 fence tests, take site crud.go:656).
- Gate (step 3): go ok (scope+gofmt, 5 existing test files listed); unit ku tu iu ar su du ok; unit dsu STOP; au hu dau ok; it ki ti si di ok; it dsi STOP.

UNIT: u2 step 3, key unit-dsu and it-dsi (same two tests in both)
VERDICT: STOP, case 3 (assertion change needed)
REASON: U1's take now reads the knowledgebase row in its own transactions. Seeding cannot help: the rows exist.
1. `TestDeleteDatasetsBatchesDatasetQueries`: `crud_delete_batch_test.go:59` knowledgebase SELECTs = 7 for 5 datasets, want <= 2 (limit `1+DatasetPermissionQueryCount(n)`). The take adds one `SELECT id FROM knowledgebase WHERE id = ? LIMIT 1` per dataset (the take's existence read).
2. `TestDeleteDatasetFollowsTheLockOrder`: `crud_delete_lockorder_test.go:77` got `[[kcd] [knowledgebase kcd] [task] [kcd] [document ingestion_task knowledgebase ...]]`, want `[[kcd] [task] [kcd] [document ...]]`. The take is now two transactions: the second locks `knowledgebase` then `knowledge_compile_docs`.
EVIDENCE: `$EV/unit_dsu.log` lines 218-219, 299, 312; `$EV/it_dsi.log` lines 225, 308 (fail=2).
SCOPE: fixing needs a changed expectation in `internal/service/dataset/crud_delete_batch_test.go` (limit +N for the take's per-dataset read) and `crud_delete_lockorder_test.go` (insert `[knowledgebase knowledge_compile_docs]` after the first sequence). The brief forbids assertion changes in step 3; the lead decides whether to authorize them.
Note: `it-ki` passed with L4m L6m L7m K1 W6 W7 G3 G5 G6; the gate's `it` default run printed only part of its output when chained after a failing `unit` in one shell line, so keys were rerun one at a time.
UNVERIFIED: step 5-9 (route edit, mutants 17/17, status) not run.

### Update after lead authorization (fallout case 4, design-driven assertion update, lead-authorized)

- Seed commit: none. Test commit `d0579a6b01`; fix commit `db1987420a`; merge `7359ea5398`.
- `TestDeleteDatasetsBatchesDatasetQueries` (`crud_delete_batch_test.go`): old: knowledgebase SELECTs <= 1+DatasetPermissionQueryCount(n). New: the take's existence reads (`SELECT \`id\` FROM \`knowledgebase\` WHERE id = ... LIMIT 1`) == len(ids), and the remaining knowledgebase SELECTs <= the old bound. The capture is classified in the test; the shared helper in `search_batch_test.go` is untouched. Adds the `strings` import.
- `TestDeleteDatasetFollowsTheLockOrder` (`crud_delete_lockorder_test.go`): old: [kcd] [task] [kcd] [row tx]. New: [kcd] [knowledgebase kcd] [task] [kcd] [row tx]. The observed log had phase 1 as the first [kcd], as described.
- Gate after the route edit: go ok (11 files); unit ku tu iu ar su du dsu au hu dau ok; it ki ti si di dsi ok (all verbatim in the gate's output).
- Mutants: `dsu-u2-no-lease-take` and `dsi-u2-no-lease-take` no longer applied; regenerated (same semantics: the take, with its gone branch, replaced by `leaseToken := ""`; both files are now identical). `step=mutants 17/17 killed by every listed cell`; no-lease-take dsu killed by D1 D2 D3 D4 D6 D7, dsi by D5 D5b.
- Not mutation-tested: the two new assertions (the lead authorized them; their bite was not separately mutated). The gone branch itself is pinned on u5 per the brief.
- `git status --short`: no tracked change.
