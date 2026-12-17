# RC-787 u5 implementation report (written incrementally)

## Step 1-2: state and impact

- Worktree /home/jo/rf/ragflow_go-rc787u5, HEAD `ae78b11c49`, no tracked change, `$EV` did not exist.
- `codegraph sync` done. Impact (no production file is touched, so this is reach only):
  - `BeginDeleteLease` (`restore_lease.go:164`): production callers are exactly two: `DatasetService.deleteDataset`
    (`internal/service/dataset/crud.go:658`) and `userDeletionData.preStage` (`internal/service/user_delete.go:324`).
    All other callers are tests (kc L/K/W tests, task W9).
  - `preStage` (`user_delete.go:289`): called from `UserDeletionService.DeleteTx` (`:212`).
  - `deleteDataset` (the brief's `deleteDatasetLeased`; `crud.go:600`): called from `DeleteDatasets` (`:478`).
  - `UserDeletionService.DeleteTx`: production caller admin `Service.DeleteUser` (`internal/admin/service.go:328`);
    the rest are service tests and `u7e2Race`.
- Brief fact check: all brief facts matched the code so far (consumer branches, handler.go:349 mapping, helpers).

## Shape table (m0 §3 + brief X5/A1)

| Cell | Order | Pause | Expected |
|---|---|---|---|
| X1 | dataset route holds, user delete arrives | dataset route, folder-ID pluck (file/source_type/type=folder) | DeleteTx busy; dataset route CodeSuccess count 1; no kc/backlog/inflight D; retry deletes O |
| X2 | user route holds, dataset delete arrives | user route, wiki_document_dirty pluck of D (never kc) | DeleteDatasets CodeConflict + "under a live delete lease"; DeleteTx ok; retry CodeForbidden |
| X3 | dataset route deletes D between user load and take | user route, first ingestion_task read of refuseBlockedTasks; nested dataset route inline | both succeed; no kc/backlog/inflight D; O gone |
| X4 | user delete completes between dataset load and take | dataset route stop-phase ingestion_task read; nested DeleteTx + cleanup inline | DeleteTx ok; dataset route CodeSuccess count 1; no rows D |
| X5 | X3 stale snapshot plus E under live restore lease (D<E) | as X3 | DeleteTx ErrDatasetLeaseBusy; O, E kb intact; no kc D; PublishCompleted(D) creates none; E restore token+expiry unchanged; control F creates kc row |
| A1 | admin handler | n/a | CodeConflict for lease-busy, real Service.DeleteUser, sqlite testutil fixture |

## Result

- Commit `ed93a068ba` (`rc787/u5`): `test(rc787): M0 cross-route cells X1-X4, A1 and RC-805's X5`. Files (both new):
  `internal/service/document/rc787_cross_route_mysql_integration_test.go` (X1-X5), `internal/admin/rc787_delete_user_conflict_test.go` (A1).
  No production file and no existing test changed. After the commit and the mutant run `git status --short` shows no tracked change.
- Evidence dir: `/home/jo/rf/ragflow-go-lab/build-wp17/rc787u5-evidence` (logs, `mutants/`, `step4_statement_log.txt`).

## Step 4: statement log and chosen pauses (log file: `step4_statement_log.txt`)

A recorder on create/query/update/delete/row/raw logged every statement of each route alone (SQL, table, tx flag, FOR clause).
The recorder and its log test were removed before the commit.

| Cell | Pause statement | Why it holds no row lock |
|---|---|---|
| X1 | dataset route: `SELECT id FROM file WHERE source_type = ? AND type = ? AND name = ? AND tenant_id = ?` (log line 19) | tx=false, no FOR clause; it comes after Finish's kc transaction committed (lines 17-18), so only the lease (a committed kc row claim) is held. The user route's own `file` read has other columns and predicate (`created_by = ? OR tenant_id = ?`). |
| X2 | user route: `SELECT document_id FROM wiki_document_dirty WHERE dataset_id IN (?) ORDER BY document_id` (log line 54) | plain read, first statement of the revoke's own transaction (RevokeWikiDirtyClaims, wiki_dirty.go:226); the take's transaction (lines 48-53) is already committed; `lockDirtyRows` runs no statement for no dirty row. No kc statement is a pause (r1 F1). |
| X3, X5 | user route: `SELECT id,document_id,dataset_id,status FROM ingestion_task WHERE user_id = ? OR document_id IN (?) OR dataset_id IN (?) ORDER BY id` (line 46) | tx=false, no FOR; after the load (lines 39-45) and before the first take (line 48). Matcher requires `user_id = ? OR document_id IN`; the nested dataset route's stop-phase read has other SQL, and the CAS disarms first. |
| X4 | dataset route: `SELECT * FROM ingestion_task WHERE dataset_id = ? AND status IN (?,?,?,?)` (line 7) | tx=false, no FOR; after the kb load (lines 2-5) and before the documents read and the take. Matcher requires `status IN`; the nested DeleteTx reads ingestion_task with other SQL, and the CAS disarms first. |

Observed take shape (both routes): kc `FOR UPDATE` (miss), then kb `SELECT id ... FOR SHARE`, then insert, as the two-phase take.
No STOP rule fired: every pause point is reachable with a GORM query callback.

## Gate lines (verbatim)

Step 5 (`go`, then `it di`, then `unit au`):
```
ok   step=scope+gofmt 22 files
ok   step=it-di whole package ok (tag integration, mysql runner + qdrant-go), cells PASS: X1 X2 X3 X4 X5, 3 SKIP (log .../it_di.log)
ok   step=unit-au whole package ok, cells PASS: A1, cited PASS: 1 (log .../unit_au.log)
```
(The `go` run's `existing test files changed (9)` are the u2/u3 merge's files vs BASE `fdc92b990e`, not this unit's: this unit changed none. The 3 SKIPs are pre-existing, none TestRC787.)

Step 6 (`unit`, then `it`; all keys ok):
```
ok   step=unit-ku ... cells PASS: L1 L2 L3 L4 L5 L6 C1 C2 K2 K3 K4 K5 K6 K7 D10b W1 G1 G2, cited PASS: 2
ok   step=unit-tu ... cells PASS: W2 W4 W9
ok   step=unit-iu / unit-ar / unit-du ... ok
ok   step=unit-su ... cells PASS: U1 U2 U3 U4 U6 U7 U8 U9 U10 U10x U10k U10a U10cF U10cP U10cR W8 W8b U11a U11b U11c U12 UR
ok   step=unit-dsu ... cells PASS: D1 D2 D3 D4 D6 D7 D8 D9 D10 D10x D10k D10a D10cF D10cP D10cR DC D11a D11b D11c W3 D12
ok   step=unit-au ... cells PASS: A1, cited PASS: 1
ok   step=unit-hu / unit-dau ... ok
ok   step=it-ki ... cells PASS: L4m L6m L7m K1 W6 W7 G3 G5 G6, 0 SKIP
ok   step=it-ti ... 2 SKIP
ok   step=it-si ... cells PASS: U5 U5b G4u, 9 SKIP
ok   step=it-di ... cells PASS: X1 X2 X3 X4 X5, 3 SKIP
ok   step=it-dsi ... cells PASS: D5 D5b K1e G4d W5, 7 SKIP
```

Step 8 (mutants; control `ok step=mutants-control di: X1 X2 X3 X4 X5`, `ok step=mutants-control au: A1`):
```
ok   step=mutants 5/5 killed by every listed cell
```

## Mutants

| Id | Patch | Result |
|---|---|---|
| di-u5-delete-ignores-live-delete | `leaseRefused`: delete asker returns true only over a restore owner | KILLED (failing: X1 X2) |
| au-u5-handler-server-error | `handler.go:349` answers `CodeServerError` | KILLED (failing: A1) |
| di-u5-take-creates-without-kb | byte copy of `ki-u1-take-creates-without-kb.patch` (`cmp` identical) | KILLED (failing: X5) |
| di-u5-user-gone-not-skipped | removes the `ErrDatasetGone` branch in `user_delete.go` | KILLED (failing: X3) |
| di-u5-dataset-gone-not-consumed | removes the `ErrDatasetGone` branch in `crud.go` | KILLED (failing: X4) |

Patches in `$EV/mutants/`, each `git apply --check` clean on HEAD before the run.

## Notes and UNVERIFIED

- X5 seeds E's restore lease through `knowledge_compile.BeginRestoreLease` (real API), as the brief says. The publisher is initialised before the run
  (`SetScheduler(nil)` then `InitializePublisher`, restored on cleanup). The scheduler's own publish phase 2 also refuses a gone dataset (`knowledgebaseExistsShared`),
  so the "publish for D creates none" assertion alone would pass even if the take had left a row absent... it is the kc-row assertion right after DeleteTx
  that pins RC-805 (mutant X5 dies on it); the F control proves the publisher is live.
- X1/X2 assert the winner's lease owner and token are unchanged while the loser is refused (not in the table; added to pin "loser does not clear the winner's lease").
- X3/X4 assert outcomes only (both routes succeed, rows gone, no kc/backlog/inflight rows), not the log line.
- A1 drives the real `Service.DeleteUser` on the sqlite `testutil` fixture; no engine, storage, Redis or NATS was needed (no STOP). It also asserts the user row survives, the
  message contains "under a live delete lease" and the other holder's lease is unchanged.
- Not run: no per-cell isolation run beyond the gate's mutant control (`-run` of the cells), which passed.
- No failure, no STOP.
