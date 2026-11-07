# Review r1 — lock-order diff `4b9e1a10a..d2c0206d3` (fix/lock-order-r2-4)

Reviewer: codex gpt-6.1-sol (profile: default), every finding re-verified in-model against the source.
Tier: regular. Round 1 of 2. Read-only: no tests, no databases, no lab. Worktree clean after Codex (`git status`: only
`.codegraph/`, `.serena/` untracked). Raw Codex log: `/home/jo/rf/codex_lockorder_diff_r1.out`.

## Impact checked

CodeGraph CLI (`impact`, `callers`, `callees`), then source reads. Serena not needed: no changed symbol is passed as a
callback or method value. The recorder callbacks were read directly.

| Symbol | Callers / readers / writers found |
|---|---|
| `deleteUserData`, `loadUserDeletionData` | `admin.Service.DeleteUser` (`service.go:357`) only; deletion and refusal tests |
| `refuseBlockedTasks`, `ingestionTasks`, `scope`, `unpurgedCandidate`, `rangeLedgerDocuments`, `unpurged`, `blockedTasksError` | `deleteUserData:75` (pre-check), `deleteDatabaseRows` (`:906`, `:1017-1023`); refusal pins |
| `lockDeletedTasks` (was `survivingCompletedDatasets`; no remaining reference in code or docs) | `deleteDatabaseRows:906`; `TestLockDeletedTasksLocksOnMySQL` |
| `deleteDatabaseRows` | `deleteUserData:102`; lock-order, VG and refusal fixtures |
| `deleteDataset` (W5) | `DeleteDatasets` → handler |
| `ConnectorDAO.RebuildConnector` (W6) | `service.RebuildConnector` → handler → rebuild route |
| `applyForkDatasetParserConfig` (W2) | `ApplyDatasetParserConfig` → handler |
| `updateForkDatasetPass` (W14) | `UpdateForkDataset`, `updateForkDatasetVision` |
| `ensureRunIdentity` (the counterparty) | `createAndEnqueueWithKBCache` ×3, `ScheduleCreatedTasks`, one test |
| `locktest.Record`/`Reset`/`AssertSequence(s)`/`AssertFirstTouches` | 13 recorder-using tests in admin, dao, dataset, document |
| purge sweep (`forkPurgeCandidates`, `fork_document.go:324-340`) | read to judge deviation (b): it selects by `document d JOIN knowledgebase ON d.kb_id` |

## Findings

| # | Severity | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|
| 1 | Low | `docs/develop/go_lab_rebase_prompt.md:851-853`, `:2675-2677` | The L18 text says the delete refuses any non-COMPLETED task "on a document outside the delete" that has range rows. The code also requires that the task's dataset survive the delete (deviation (b), `user_delete.go:547-551`). The pin `user_delete_refusal_test.go:187` expects the deleted-dataset cell to succeed. | Add "in a dataset that survives the delete" to both passages, and record deviation (b) against R2-1 in the design's binding section. | VERIFIED |

UNIT 1: L18 refusal contract. VERDICT: FIX. REASON: the contract text is wider than the code and its pin.
EVIDENCE: see the table. SCOPE: `go_lab_rebase_prompt.md` (two passages) and the design's binding section. Docs only.

No runtime defect was found.

## Answers to the narrow questions

**1. W4 against R2-1 and R2-3: implemented, with the declared exception.**
- Rule (b) covers CREATED, SCHEDULED, FAILED and STOPPED alike. The switch is RUNNING/STOPPING → refuse,
  COMPLETED → mark due, anything else → `unpurgedCandidate` (`user_delete.go:664-674`, pre-check `:623-630`).
- The range check is `FOR SHARE` (`:1017`). It runs at rank 6, after `fork document configs` (`:1005-1010`) and before
  any `task` write (`:1024`).
- The pre-check runs before `guardForkDocuments` and `deleteExternalData` (`:75`).
- The authoritative check returns its error from inside the transaction callback (`:1021-1023`), so the transaction
  rolls back. P6b checks the row counts afterwards.
- The status part stays under the `FOR UPDATE` row lock (`:660`).

Deviation (b) is safe, and it is needed. The loader puts every document of a deleted dataset into `data.documents`
(`:167-179`). The only extra tasks it exempts are therefore tasks whose document row is gone, or whose `dataset_id`
differs from the document's `kb_id`.
- Gone document: the dataset's chunks go by `kb_id` and its vision per dataset (`:343-358`, `:367-386`). The purge
  sweep could never clear such a row, because it joins `document d` (`fork_document.go:325-331`). Without (b), the
  delete would be refused forever.
- Mismatched dataset: run creation rules it out (`ingestion_task_service.go:734`, `:940`). Premise accepted, not
  re-proven.

**2. The block moves and the W2 hoist preserve semantics.**
- W4: `memoryTaskIDs` and `pipelineLogIDs` are plucked before any delete. `markDue` is computed under the lock and
  written last (`:1038`). The `document tasks` delete (by `doc_id IN data.documentIDs`) cannot hit a due marker of a
  surviving dataset, whose `doc_id` is a kb id. No statement between the old and new positions reads the moved tables.
- W5: `datasetIndexTaskIDs(kb)` reads the in-memory `kb`. W6 keeps `docIDs`.
- W14: the three `change`/`held` cases are unchanged, and the marker still commits in the same callback.
- Sorting across chunk boundaries:
  - W4 sorts `documentIDs` (`:185`) and `ingestionTaskIDs` (`:794`) globally before chunking.
    `rangeLedgerDocuments` sorts and compacts its ids.
  - W2 sorts all task ids globally before its 1000-id lock chunks (`fork_apply_parser_config.go:79-84`).
- W2 note (no finding): the plain pluck's read view opens after every document lock is held. A CREATED task inserted by
  `createAndEnqueueWithKBCache:778` (an autocommit insert outside the document lock) can commit between the pluck and
  the task lock and be missed. Its `ensureRunIdentity` then waits on the held document. The result is the same as an
  insert after W2, which the old code also let through after commit (gap lock). The comment at `:63-65` is accurate.

**3. The locktest change is correct and hides no real transaction.**
- GORM's `BeginTransaction` sets `gorm:started_transaction` only when its own `Begin` succeeds. Inside an explicit
  transaction, `*sql.Tx` and `PreparedStmtTX` have no `BeginTx`, so the nested `Begin` returns
  `ErrInvalidTransaction` and the flag stays unset.
- A real multi-statement transaction is therefore never classed as implicit. `TestRecorderGroupsByTransaction`
  (`locktest_test.go:38`) exercises this.
- Grouping by `ConnPool` identity is sound: the map keeps each `*sql.Tx` alive, so no pointer is reused.
- What the filter does drop is a write made through `dao.DB` (not `tx`) inside a callback. Such a write holds no lock
  across statements, so no ordering violation is hidden.

**4. The pins bite. None is vacuous; two have known limits (checked by reading, not by running mutants).**
- P1 pins the full seven-table sequence, and exactly one `FOR SHARE` read on `task`
  (`user_delete_lockorder_test.go:66-69`).
- P6a covers the transaction and the pre-check, with an own-document cell (R2-6).
- P6b has 11 cells, including CREATED/SCHEDULED with and without range rows (R2-1). It checks the pre-check and the
  in-transaction check separately (`:200`, `:208`).
- P9 makes the append order differ from id order on both documents and tasks (R2-5).
- Limit: P2 crosses the 200-document page boundary but not the 1000-task lock chunk (coverage, Low).
- Limit: P6c step (2) checks a copy of the gate's parsing term (`user_delete_refusal_test.go:259`), not
  `visualGraphGateSQL`. This is deviation (d), disclosed; a change to the real gate would not fail P6c (coverage, Low).
- P5 is plausibly deterministic as written:
  - On the fixed code, the first ranked statement with locks under the pause context is the `documents` delete. Before
    it come only the pre-check's plain reads and non-ranked deletes, and the dataset has no profile, so no guard.
  - The run request's reads before `GetByIDForUpdate(D)` are plain MVCC reads. The rendezvous therefore sees a real
    wait on D.
  - After the release, the delete takes T freely; the run holds nothing else.
  - The run's `Take` returns `ErrRecordNotFound`, wrapped with `%w` (`ingestion_task_service.go:740`).
  - Not run: MySQL behaviour unverified.

**5. L18 text: it matches the code apart from Finding 1.** The order, the writers, the id-order rule, the W3 exception
and the `FOR SHARE` phase all match. Every pin named exists (checked by grep), and no stale name
(`survivingCompletedDatasets`, `*L18LockOrder` for the renamed tests) remains.

## Verified clean

W4 refusal and lock order, W2 hoist, W5/W6/W14 moves, the locktest grouping and implicit filter, id ordering across
chunks, L18 writer list and pin names.

## Tests touched

The admin refusal, lock-order, VG and MySQL-integration tests; locktest; complete-task not-found; fork apply; fork routes
lock order; dataset delete lock order; connector lock order. Unit tier green on HEAD (invoker's run). P5 compiled, not run.

## Verdict

SHIP WITH FIXES: Finding 1 only (docs). Remaining risk: P5 has never run on MySQL, and the P2 and P6c coverage limits
above remain. None of these is a regression.
