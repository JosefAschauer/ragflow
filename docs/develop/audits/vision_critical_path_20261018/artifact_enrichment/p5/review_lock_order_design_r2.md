# Review r2: lock_order_r2_4_design.md v2 (commit 3dcde3d74)

Reviewer: codex gpt-6.1-sol (profile: default)

Every finding re-verified in-model against the source; three further findings (R2-3..R2-5) are in-model.
Date 2026-11-06. Round 2 of 2 (the cap). Scope: the v1->v2 delta (`git diff 9db0d1dbd 3dcde3d74 -- .../lock_order_r2_4_design.md`).
Read-only: no code, lab, Docker or database touched; no test or mutation run. Codex left the tree unchanged
(`git status --short` equals the session start). Codex output: session scratchpad `codex_lockorder_r2.out`.

## Impact checked

| Symbol / unit | Tool | Callers, writers, readers found |
|---|---|---|
| `deleteUserData`, `loadUserDeletionData`, `deleteDatabaseRows`, `survivingCompletedDatasets` (W4) | CodeGraph callers/callees/node; Serena refs (Codex) | `DeleteUser` (`admin/service.go:357`, refuses active users at 348) -> `deleteUserData` (`user_delete.go:66`) -> load, `guardForkDocuments`, `deleteExternalData`, tx. `survivingCompletedDatasets`: one caller (716). |
| `applyForkDatasetParserConfig` (W2) | CodeGraph callers/impact; Serena | `ApplyDatasetParserConfig`; handler, parser-config tests, MySQL concurrency test. |
| `ensureRunIdentity`, `createAndEnqueueWithKBCache`, retry branch | CodeGraph callers/node | `CreateForDocuments`, `CreateAndEnqueue`, `ScheduleCreatedTasks`; FAILED/STOPPED -> CREATED retry on the same row (`ingestion_task_service.go:747-772`). |
| Every `ingestion_task` delete | CodeGraph callers + literal sweep + Serena (both) | W4 (`user_delete.go:727`, unconditional); W13 `IngestionTaskDAO.Delete` (`dao/ingestion_task.go:155-158`, status-conditioned) <- `Remove` (`ingestion_task_service.go:557`), `rollbackCreatedTask` (807); `DeleteIfTerminal` (`dao/ingestion_task.go:315-318`) <- `deletePreparedDocumentTask` (`document_parse.go:106`), `resetDocumentTasks` (563); `repairDuplicateIngestionTasks` (`dao/migration.go:346`, migration); importer (`labdata/importer.go:1262`, offline); `TaskDAO.DeleteIngestionTasksByDocIDs` (`dao/task.go:86-91`, unconditional, **tests only**). W5/W6 delete `task` rows, not `ingestion_task`. |
| Stop paths | CodeGraph callers | `RequestStopMany` (owner-bound, 206-213) <- `StopIngestionTasks` (`document_ingest.go:31`, route `PUT /datasets/ingestion/tasks`, `router.go:418`); `RequestStop` <- `CancelDocParse` (`document_parse.go:783`, **no owner check**) <- `StopParseDocuments` (route `POST /datasets/:dataset_id/documents/stop`, `router.go:416`, gated by dataset `OperationRun`, `handler/document.go:1594`); `markStopped`. |
| `TransitionTaskToRunning` | CodeGraph callers | one production caller, message handling (`ingestion_service.go:596`); no stale-task reaper found (`Stale/Orphan/Reap/Recover*Task`: none). |
| Range ledger, purge sweep | CodeGraph callers/node | `CreateLedger` (`forkrun/runner.go:331`) after the prior-run purge (`runner.go:296-310`, runs only when a worker starts the run); `forkPurgeCandidates` (`fork_document.go:324-332`: range row AND ingestion_task FAILED/STOPPED, or a purge-open row); sweep every 30 s (261). |
| VG evidence | CodeGraph callers/node | `visualGraphGateRows` (active tasks), `Due`/`completedAfter` (COMPLETED rows); marker writers W4, W13, W14. |
| W5, W6, W14, W17-W19, `locktest` | CodeGraph callers/node (Codex) | as v2 A.1; nine recorder consumers. |

## Answers to the narrow questions

**Q1, r1 findings.** F1 partially resolved (R2-1 below); F2 resolved at design level; F3 resolved (global sort before
chunking + PK-ordered task lock); F4 resolved (claim withdrawn, move kept as rank conformance); F5 resolved (W18/W19 in
A.1, W17 completed); F6 resolved as requested (placement exact, log pair recorded SUSPECTED, deferred); F7 resolved
(`completeTask`, one `GetTask` per attempt, 3 reads).

**Q2, the R2-4 rule.** (i) Not every path is closed: R2-1 (queued retry with retained output) and R2-3 (stale snapshot in
the authoritative check). (ii) Pre-check + locked status read is correct for the status part: the FU reads the current
status, so a task that starts after the pre-check is refused and the tx rolls back; the range part is not (R2-3).
(iii) "No live path deletes a RUNNING/STOPPING row" (after W4 refuses): TRUE for every enumerated delete (Impact checked).
The unconditional `DeleteIngestionTasksByDocIDs` has test callers only (dead code, deletion candidate, not a finding).
(iv) Escape hatch: real for a live worker (admin `PUT /users/:username/activate`, `PUT /users/:username/password` to log in
as the user, owner stop via `PUT /datasets/ingestion/tasks`), but it fails for a lost message (R2-2), and the claim that
nobody else can stop the task is wrong (R2-4).

**Q3, sorted locks.** Correct: sorting the full id list before chunking keeps a global ascending order across chunk
boundaries, so W4 and W2 cannot cycle on `document` or `ingestion_task`. W2's hoisted pluck is the transaction's first
consistent read (every earlier statement is a locking read, `fork_apply_parser_config.go:48-63`), taken after all
documents are held, so no task of a held document can be missed. P2 bites (per-page lock restored -> `document,
ingestion_task, document, ...`; by-`document_id` lock -> captured statement fails). P9: see R2-5. Neither pin crosses
the 1000-row boundary or runs MySQL locking; acceptable as proxies.

**Q4, P5 and P6.** P5 is deterministic on both arms: fixed code pauses after the document delete (nothing ranked runs
before it, `user_delete.go:625-710` are unranked tables), the run waits on D, W4 then takes T free, the run ends
not-found; current code pauses after the task FU, the run holds D and waits on T, W4's document delete closes the
cycle -> 1213. P6a's pre-check mutant bites because the fixture has the user's own documents
(`user_delete_lockorder_test.go:27-33`), so `deleteExternalData` makes a stub call. P6b misses the queued-retry shape
(R2-1). P6c distinguishes the v1 mutant at steps (3) and (4).

**Q5, W13 case (b).** Pre-existing: the status-conditioned terminal delete predates this design (blame to `686663845` 2026-09-01, upstream #19074 in the pre-split `dao/ingestion.go`, verified;
upstream refactor `f4b7b0e46`, 2026-10-15), and the sweep trigger it removes is the lab's D5 purge sweep (`a814a577d`,
2026-10-05). Lab-only Go: ragflow_p1 has no `ingestion_task` row and its failed-output settlement purges through
`document_service.py:1770` (Codex, read-only). Not a production-register candidate; record it as a lab defect.
Same share, also pre-existing: `DeleteIfTerminal` deletes FAILED/STOPPED rows (`document_parse.go:106`, `563`), but on
the re-parse/document-delete paths, which purge or replace the output; not further chased.

## Findings

| # | Severity | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|
| R2-1 | High | design:238-244, P6b:300; `ingestion_task_service.go:747-772`; `forkrun/runner.go:296-310`; `fork_document.go:329-332`; `ingestion_service.go:573-578` | Rule (b) checks range rows only for FAILED/STOPPED, but a retry moves the same row FAILED/STOPPED -> CREATED -> SCHEDULED while the prior run's range rows and chunks stay until a worker starts and purges them. W4 deletes the SCHEDULED row (allowed, no marker), the delivery finds no task and acks, the sweep never selects D (no FAILED/STOPPED row). | Rule (b): refuse any to-be-deleted non-COMPLETED row (CREATED, SCHEDULED, FAILED, STOPPED) whose document is outside `data.documents` and still has `task_type = ''` rows. P6b: add CREATED and SCHEDULED with range rows (refused) and without (deleted, no marker). | VERIFIED |
| R2-2 | Medium | design:264-268, 319-324 (B.5); `ingestion_task_service.go:342-355` (RUNNING -> STOPPING only), `581-596` (`GetTask` settles nothing), `253-268` (only `TransitionTaskToRunning` finalizes, sole caller `ingestion_service.go:596`) | With a lost broker message, the stop leaves the row STOPPING forever; "finalized ... on the next delivery or read" is false for "read"; the sweep does not select STOPPING; the admin delete stays refused indefinitely. | Correct B.3/B.5: the hatch needs a delivery; record the lost-message orphan as an open operational gap (it already blocks `Remove`); an admin-side settle of a worker-less STOPPING row is a separate item. | VERIFIED (no reaper found: SUSPECTED that none exists elsewhere) |
| R2-3 | Medium | design:255-259; `user_delete.go:607-618` (plain reads inside the tx establish the snapshot), 716 | The authoritative check "re-reads the range rows"; as a plain read under REPEATABLE READ it sees the snapshot from the tx's first consistent read, while the task FU sees the current status. Scenario: member-document task T is CREATED at the snapshot; before W4's task FU (now later, after the document deletes) a worker runs T, lands ranges, fails; FU reads FAILED, the snapshot shows no range rows, T is deleted, D's chunks stay without trigger or marker. A locking read of `task` at the ingestion_task step would break the new rank order. | Do the range part of the check as a locking read (`FOR SHARE`) in W4's task phase (after `fork_document_config`, rank 6), where the moved task deletes run, refusing and rolling back there; the status part stays at the FU. State it in B.3. | VERIFIED (code shape); live isolation level SUSPECTED RR as in r1 |
| R2-4 | Low | design:265-268; `router.go:416`; `handler/document.go:1594`; `document_parse.go:773-784` | "Nobody else can stop a deactivated user's task" is false: `POST /datasets/:dataset_id/documents/stop` stops the document's active task for any user with `OperationRun` on K, with no owner check. | Name this hatch first in the message (no reactivation or password change); keep the reactivate path as the fallback. | VERIFIED |
| R2-5 | Low | P9:304; `user_delete.go:153-175` (no ORDER BY; owned-by docs appended before dataset docs) | P9's premise "load order (create_time)" is wrong: the loader has no ORDER BY, so with the sort removed the Vars follow SQLite's scan (rowid) and the append order; a fixture inserted in id order lets the mutant survive. | Build the fixture from the append order: a created-by document whose id sorts after a dataset document's id, and rows inserted in reverse id order; same for the task pluck. | VERIFIED |
| R2-6 | Low | design:245-248 | "In practice the refused rows are exactly the surviving-dataset member tasks" does not hold for the pre-check, which runs before `guardForkDocuments`: a RUNNING task on the user's own document is refused there (for fork datasets the guard would refuse anyway; on non-fork engines this is a new refusal where today the delete proceeds). | State the behaviour change for own documents on non-fork engines; cover one own-document RUNNING case in P6a. | VERIFIED |

## Verified clean

- No live path deletes a RUNNING/STOPPING `ingestion_task` row once W4 refuses (enumeration above).
- Pre-check before any external change: placed before `guardForkDocuments` (whose `HoldGuard` purges) and
  `deleteExternalData` (`user_delete.go:80-87`); retry after an in-tx refusal is safe as stated.
- W2 hoist (snapshot taken after all documents are held), sorted chunk locking in W4 and W2, P2, P5, P6a, P6c, P7.
- `ingestion_task` is unique per `document_id` (`dao/ingestion_task.go:37-56`), so range rows on D belong to D's
  only task row; the rule needs no per-task ledger attribution.

## Tests touched

None. All pins are proposed; no test, mutation or MySQL run.

## Remaining risk

| Item | Regression or pre-existing |
|---|---|
| R2-1 queued retry loses the sweep trigger under W4 | pre-existing gap the new rule claims to close and does not (design defect) |
| R2-3 snapshot read in the authoritative check | design defect in new code (would ship as a new race) |
| R2-2 lost-message STOPPING/RUNNING row blocks admin delete forever | regression in operability introduced by the refusal; the underlying missing-message recovery is pre-existing (same for `Remove`) |
| W13 `Remove` (and `DeleteIfTerminal`) of unpurged FAILED/STOPPED rows | pre-existing, lab-only; lab defect list, not the production register |
| Log-table pair, isolation level | pre-existing, SUSPECTED |
| W3 L18 exception | pre-existing, lab-unreachable |
| Pins not executed | validation gap |

## Verdict per unit

| UNIT | VERDICT | REASON | EVIDENCE | SCOPE |
|---|---|---|---|---|
| Part A | OK | F4, F5, F6 resolved | design:96, 60-62, 113-120 | - |
| B.1, B.2 | OK | F3 resolved, sorts correct | design:175-200 | - |
| B.3 rule and checks | REWORK | R2-1, R2-3 | see table | rule (b) status set; range check as locking read in the task phase |
| B.3/B.5 escape hatch | OK WITH FIXES | R2-2, R2-4, R2-6 | see table | text only, record R2-2 as a gap |
| B.4 pins | OK WITH FIXES | P6b shapes (R2-1), P9 fixture (R2-5) | design:300, 304 | P6b, P9 |

## Verdict

REWORK, narrowly: B.3 needs the widened rule (b) and the range check as a locking read in W4's task phase; the rest is
OK or text fixes. Both fixes are mechanical; round 2 is the cap, so the operator decides whether they are folded and
implemented without a third review or recorded as binding on the implementation unit.
