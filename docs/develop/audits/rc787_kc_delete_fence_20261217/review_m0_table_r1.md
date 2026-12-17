# Review: M0 shape table r1 (2026-12-17)

Reviewer: codex gpt-6.1-terra, reasoning effort high (profile: default), model set by the invoker's brief. Codex returned a partial review (its own words: X1-X4 outcomes, existing pins, all orphan paths and the gate defaults were not finished). The reviewer agent checked every Codex finding against the code and closed those gaps itself. Findings marked [agent] are the agent's, not Codex's.

Scope: m0_shape_table.md (commit 15caf79a79). Code: /home/jo/rf/ragflow_go-rc787u5 @ aeb3d0f4a7. Nothing was run. Codex ran in a read-only sandbox, and both trees were clean afterwards (only .codegraph/ and .serena/ untracked).

## Impact checked

| Symbol | Tool | Callers, readers, writers found |
|---|---|---|
| `BeginDeleteLease` / `beginDatasetLease` (restore_lease.go:159, :167) | CodeGraph (Codex), Read | `deleteDataset` crud.go:656; `preStage` user_delete.go:319. `BeginRestoreLease` shares the body. It creates a kc row with only `DatasetID` set (no tenant_id) and does no kb-row check (:186-201). |
| `leaseRefused` (restore_lease.go:125) | Read | Only `beginDatasetLease` :204 calls it. |
| `CheckDatasetLeaseTx` (restore_lease.go:288-304) | CodeGraph, Read | crud.go:922; user_delete.go:1519 (per `leasedDatasetIDs`). A missing row means `ErrDatasetLeaseLost`. |
| `DeleteLeaseKeeper.Release` (lease_keeper.go:265) → `EndRestoreLease` (restore_lease.go:330) | CodeGraph, Read | deleteDataset defer (crud.go:636-640); `preStage` `fail` (user_delete.go:304-309); `DeleteTx` defer (:230-234). The release is token-matched (:342), so it never clears another token. |
| `Finish` (lease_keeper.go:241) | Read | crud.go:740; user_delete.go:237. It calls `touchDatasetLease`, a transaction with a `SELECT … FOR UPDATE` on the kc row (restore_lease.go:259-277). |
| `DatasetService.deleteDataset` / `DeleteDatasets` | CodeGraph, Read | Steps verified in the order of table §1. The pre-lease reads are `forkprofile.Of` (no query when fork mode is off: forkprofile.go:44-48) and the stop phase's `ingestion_task` read (crud.go:1432). A missing dataset is dropped by `FilterResources` (policy.go:355-363), which leads to `CodeForbidden` (crud.go:559-566). |
| `UserDeletionService.DeleteTx` / `preStage` / `preStageExternal` | CodeGraph, Read | Admin `Service.DeleteUser` (service.go:328); `refuseBlockedTasks` first query is the `ingestion_task` Find (user_delete.go:978). `survivingFileLinks` queries only when `fileIDs` is non-empty (:166). |
| kc row readers, for §3.1 | grep for the model and the literal (CodeGraph misses GORM model reads) | scheduler.go: `publishEntry` phase 1 :399-414, `EnqueueTx` :484-497, `EnsureScheduled` :523, `claimRow` :589, SetError :796, TouchClaim :983, :1044; wiki_dirty.go:344 (lease predicate); user_delete.go:1111 (owner rows by tenant_id); crud.go:925; dao migrations. |
| Gate script | Read | rc787u23_gate.sh (whole file); the u5 diff `git diff --name-only 12b7d425a4 HEAD`. |

## Findings

### F1 — §3 X2 pause point — DEFECT — High — VERIFIED (Codex + agent)
- REASON: `preStageExternal` runs a DB statement only through `survivingFileLinks`, and only when O owns a File row (`data.fileIDs`). The X2 fixture (one plain dataset, one document) does not guarantee one. With no File row, the first statement after the lease loop is `Finish` → `touchDatasetLease`, which is a `SELECT … FOR UPDATE` on D's kc row inside a transaction. If the pause lands there, it holds the kc row lock. The dataset route's `BeginDeleteLease` then waits on that lock and, after the lock-wait timeout, answers busy through `isLeaseConflict` (restore_lease.go:220-221), not through `leaseRefused`.
  - X2 can then pass for the wrong reason, or hit the 30 s bound, depending on the DSN's `innodb_lock_wait_timeout` (D5b and G4d set `=1`).
  - Under the `leaseRefused` mutant, the X2 half survives: the take still answers busy, through the lock wait.
- EVIDENCE: user_delete.go:366-377, :164-166, :518-527 (fileIDs come only from File rows); :237; restore_lease.go:259-262, :220-221; rc787_delete_lease_mysql_integration_test.go:105.
- SCOPE: the table's X2 pause cell. Name the statement exactly. Either (i) add a File row owned by O to the fixture and pause on `survivingFileLinks`' `file2document` query (user_delete.go:171), or (ii) pause on D's `RevokeWikiDirtyClaims` `dirtyDocumentIDs` pluck on `wiki_document_dirty` (wiki_dirty.go:189). That pluck runs after the take has committed, as a plain read in an open transaction that holds no row lock. Never pause on a kc-table statement. Add one assertion: the X2 busy error names a live delete lease ("is under a live delete lease", restore_lease.go:205), not a lock wait.

### F2 — §3 every pause callback must be one-shot (X3 nested call worst) — DEFECT — High — VERIFIED (Codex + agent)
- REASON: The X3 callback runs `DeleteDatasets` synchronously on the `ingestion_task` read. The nested dataset route's stop phase reads `ingestion_task` too (crud.go:1432), so the same callback fires again. The table does not require the callback to disarm itself before the nested call. Without that, the nested route re-enters the callback: it recurses, or it blocks on its own channel.
- EVIDENCE: user_delete.go:978 / :850-858; crud.go:1432; the precedent disarms with a CAS before it waits (dataset_delete_late_insert_mysql_integration_test.go:106).
- The same rule is needed in every cell. In X1 the arriving user route's load reads `file` (user_delete.go:518), the same table as the pause. In X2, under the mutant, the dataset route runs the same revoke pluck.
- SCOPE: all four pause cells. State "one-shot: `CompareAndSwap(true,false)` before blocking or before the nested call", with a predicate beyond the table name. Also name the statement predicate (table `ingestion_task`, query callback). A connection is not held: GORM's query closes its rows before the after-callbacks run, and mysqltest sets no pool cap.

### F3 — §3 X4 pause point — DEFECT — High — VERIFIED (Codex + agent)
- REASON: `forkprofile.Of` issues no query when fork mode is off (forkprofile.go:44-48). The table fixes a plain dataset but leaves the fork mode open, so the named pause may never fire. If fork mode is on, the nested user route also reads `fork_dataset_profile` in `guardForkDocuments` (user_delete.go:770), so the F2 one-shot rule applies here as well.
- EVIDENCE: forkprofile.go:44-48; crud.go:605-616, :1432; user_delete.go:752, :770.
- SCOPE: the X4 pause cell. Pause on the stop phase's `ingestion_task` read (crud.go:1432). It runs for a plain dataset in either mode, before the lease, outside any transaction. Make the callback one-shot as in F2: the nested `refuseBlockedTasks` reads `ingestion_task`. Alternatively, require fork mode on and pause on `fork_dataset_profile`.

### F4 — §3.1 orphan "unreachable" rationale — DEFECT — Medium — VERIFIED code path, SUSPECTED producer [agent]
- REASON: The lead read holds only while the orphan's queue stays empty.
  - `publishEntry` phase 1 locks and appends to any **existing** kc row with no knowledgebase check. Only phase 2, the creation path, checks the kb row (`knowledgebaseExistsShared`). `EnqueueTx` does the same.
  - A publish for D after the orphan exists therefore appends a backlog entry and makes the row pending. `findClaimableID` (TryClaim) selects any non-failed row without a live lease that has backlog or inflight entries, and `claimRow` claims it. Neither reads a kb row.
  - So the orphan is unclaimable only until a late publish. Without the orphan row, that same publish would take phase 2 and create nothing. The scheduler states that invariant at scheduler.go:515-517 ("A dataset whose knowledgebase row is gone gets no row"), and G1/G2 pin it.
  - The row is created with an empty tenant_id (restore_lease.go:187), so the owner sweep by tenant_id (user_delete.go:1111) never removes it.
  - The "already accepted orphan" the table cites (user_delete.go:1506-1508) is a different case: a row a late publish creates past the read.
- Full reader enumeration: grep for `entity.KnowledgeCompileDataset`, non-test; CodeGraph misses GORM model reads.
  - restore_lease.go: take, touch, check and end. All are keyed by dataset id with a token.
  - scheduler.go: loadRow :350, publish :400/:431, EnqueueTx :484, EnsureScheduled :523 (an existing row means it returns early), WithDatasetLock :569, claimRow :590, Ack :714, SetError :796, UpdateProgress :850, CancelInflight :875, RetryFailed :925, ReleaseClaim :959, TouchClaim :983, findClaimableID :1044.
  - wiki_dirty.go:344 (lease predicate); task/knowledge_compiler_wiring.go:480 (lease read, then `PublishCompleted`); dataset/compilation_status.go:63 (status read); crud.go:925 and user_delete.go:1111/:1524 (deletes); dao migrations.
  - **No sweeper or reconcile path deletes a kc row whose knowledgebase row is gone.** The only removers are the two delete routes.
- Not traced: whether a publish to a gone dataset is reachable in practice (for example a worker finishing after the stop phase marked its task STOPPED, crud.go:1420-1470), and what a worker does with a claimed gone dataset. Hence the producer is SUSPECTED.
- EVIDENCE: scheduler.go:399-414 (phase 1), :418-422 (phase 2 kb check), :484-497, :589-640, :1038-1050; restore_lease.go:186-201; rc787_lease_test.go:582 (G1), :609 (G2).
- SCOPE: the §3.1 decision. Option (a) as written rests on a false premise. Either (b) register it as C with this reach, or (a') keep X5 and also pin what a late `Publish(D)` does to the orphan, recording the outcome. Option (c) stays a U1 lease-API change and needs its own design.

### F5 — §3.1 X5 fixture order — GAP — Medium — VERIFIED (Codex)
- REASON: The user route takes leases in sorted id order. If E sorts before D, the route is refused on E before it creates D's row, and X5 does not exercise the orphan path.
- EVIDENCE: user_delete.go:316-321.
- SCOPE: the X5 cell. Fix the ids so that D < E, and assert that D's kc row was created (exists) and then released (idle, no claim, empty claim_expires_at).

### F6 — §6 ALLOW misses internal/admin/handler.go — DEFECT — High — VERIFIED [agent]
- REASON: u5 contains u3's admin 409 fix in `internal/admin/handler.go` (e6e7978e63). u3's ALLOW lists only `internal/admin/*_test.go`, and `allowed()` matches within one directory per pattern. With ALLOW = u2 ∪ u3 ∪ the new test, `go` on U=u5 stops with "internal/admin/handler.go is outside the RC-787 u5 allowlist".
- EVIDENCE: `git -C /home/jo/rf/ragflow_go-rc787u5 diff --name-only 12b7d425a4 HEAD` lists internal/admin/handler.go; rc787u23_gate.sh:56, :179, :190.
- SCOPE: the §6 ALLOW line. Add `internal/admin/handler.go` for u5 (and for u3, if u3's `go` step is re-run).

### F7 — §6 base dry run names a non-existent step — DEFECT — Medium — VERIFIED (Codex + agent)
- REASON: The gate has no `mutants-control` subcommand. The control runs only inside `mutants`, after every selected patch file exists (:228-242). The usage branch (:263) exits 2. The baseline as written cannot be run before the patches are written.
- EVIDENCE: rc787u23_gate.sh:181-264.
- SCOPE: §6 "Base dry run". Use `CHECK_NAMES=0 U=u5 … unit` and `… it` (all keys) on aeb3d0f4a7 as the baseline. The control is the first phase of `mutants` once the patches exist.

### F8 — §6 baseline covers too few keys — GAP — Low — VERIFIED [agent]
- REASON: u5 is a merge. `KNOWN_FAIL` is filled per key, and the default `unit` and `it` runs cover every key (:205, :215). A baseline of only `unit au`, `it di` and `it dsi` leaves su, si, dsu, ku and ki without a baseline on the merged tree. The u2 and u3 dry runs were on BASE, not on the merge.
- EVIDENCE: rc787u23_gate.sh:84-87, :205, :215.
- SCOPE: §6. Run the full `unit` and `it` with CHECK_NAMES=0 on aeb3d0f4a7 once, before launch.

### F9 — §6 CELLS[au]/CELLS[di] not marked u5-only — GAP — Low — VERIFIED [agent]
- REASON: `CELLS[au]="A1"` and `CELLS[di]="X1…"` are written without a branch. They must be set only under U=u5: A1 and X* do not exist on u2 or u3, and a re-run there would report them missing. The u2/u3 `if/else` at :71-77 sends every U other than u2 to the u3 branch, so u5 needs its own branch, which sets the u2 and u3 cells together.
- EVIDENCE: rc787u23_gate.sh:33, :71-77, :124.
- SCOPE: §6 CELLS. Add an explicit `u5` branch, and add `u5` to the `case` at :33 and to the usage line.

### F10 — §3 X2 step 4 cites the wrong mechanism, and the cell does not pin the code — GAP — Low — VERIFIED [agent]
- REASON: The dataset-route retry answers `CodeForbidden` because `FilterResources` drops the missing dataset (`ErrResourceNotFound` is skipped, policy.go:360-362), and the id is then unauthorized (crud.go:559-566). `LoadKBsInOrder` never sees the id. The outcome is right, but "asserts the observed code and records it" pins nothing.
- EVIDENCE: crud.go:522-547, :559-566; policy.go:345-366; loadResources sets ErrResourceNotFound for a missing resource at policy.go:618.
- SCOPE: X2 expected outcome. Assert `CodeForbidden`.

### F11 — §3 X1/X2 "Adds over existing pins" overstates — GAP — Low — VERIFIED [agent]
- REASON: In both cells the loser is refused at its take for D, so `keeper.Add` never runs for D (crud.go:656-659; user_delete.go:319-324). Its `Release` has no token for D to end. "The loser's failure path must not clear the winner's token" is therefore not exercised. What protects the winner is the token match in `EndRestoreLease` (restore_lease.go:342), not anything these cells drive.
- EVIDENCE: as cited.
- SCOPE: the X1 "Adds" text. Drop that claim, or give the user-route loser a second dataset D0 < D that it leases before the refusal, and assert that D0 is released while D keeps the winner's token.

## Verified clean

- **X1 outcome** (the end states; see F11 for the "Adds" claim). The dataset route holds no row lock or transaction at the folder pluck. The pluck always runs and is outside the transaction (crud.go:747-750). Finish's touch has committed. The user route's take answers busy (restore_lease.go:203-205). `fail` returns the error unchanged (`leaseStepError`, no lost cause), so `errors.Is(ErrDatasetLeaseBusy)` holds. The user keeper registered nothing, so its `Release` touches nothing (and is token-matched anyway). The dataset route then commits (CodeSuccess, `success_count` 1), and the retry finds D gone.
- **X2 outcome** (given F1's pause). `CodeConflict` through `deleteDatasetErrorCode` (crud.go:66-70); `errors.Is` holds (crud.go:656-658 returns the error unchanged).
- **X3 and X4 outcomes.** The user route has no row-count or stale-snapshot refusal (user_delete.go:1058-1530). The fresh kc row is deleted through `datasetIDs` (:1511-1524) in X3, and at crud.go:922-930 in X4, so no kc row is left. Both routes answer success. The accepted outcome of §3 is sound.
- **§4 mutants.**
  - `di-u5-delete-ignores-live-delete` at `leaseRefused` (restore_lease.go:125-128) is the right location. In X1 the user route takes D over and succeeds (step 1 fails), and the dataset route then fails `CheckDatasetLeaseTx` on the missing row. In X2 the dataset route takes over and succeeds (step 1 fails). Both are killed.
  - `au-u5-handler-server-error` at handler.go:349 kills A1 without touching `TestDeleteUserErrorCode`, which calls the function directly.
  - The `-u5-` filter and `${id%%-*}` route `di` to `it` and `au` to `unit` correctly.
- **A1 fixture.** The admin unit tests use `testutil.SetupTestDB` (user_delete_test.go:37), and U9 already runs the same lease refusal at the unit tier (rc787_user_delete_test.go:183). `Service.DeleteUser` needs an inactive user that is not a superuser (service.go:318-325).
- **Existing pins.** No current cell runs the real dataset route against the real user route. D9/U9 seed `delete:other`. L5 is the takeover matrix, and L4/L4m cover the missing row. No listed cell duplicates an existing one. A take blocked on the other route's commit-time kc lock reaches the X3/X4 end states through L4's missing-row path, so no extra cell is required.
- **§6.** The WT, EV and MUT defaults derive from `$U` and resolve correctly for u5 once `:33` accepts it. `CITED[au]="TestDeleteUserErrorCode"` matches delete_user_error_code_test.go:33, which exists on u3/u5 only.

## Tests touched

None. Nothing was run and no source was changed. This file is the only write.

## Verdict

SHIP WITH FIXES. F1, F2, F3 and F6 block a working brief and gate. F4 changes the §3.1 decision: (a) as argued is not supported. F5, F7, F8, F9, F10 and F11 are table edits. No cell needs a redesign.
