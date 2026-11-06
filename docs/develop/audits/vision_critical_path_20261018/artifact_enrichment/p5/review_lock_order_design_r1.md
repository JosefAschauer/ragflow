# Review r1: lock_order_r2_4_design.md (commit 9db0d1dbd)

Reviewer: codex gpt-6.1-sol (profile: default)

Every finding re-verified in-model against the source.
Date 2026-11-06. Round 1 of 2. Read-only: no code, lab or database touched. Codex left the tree unchanged
(`git status --short` matches the session start). Note: the Codex stdout file in the session scratchpad was
overwritten by another session's Codex run with the same file name; the final message was recovered from the
rollout `~/.codex/sessions/2026/11/06/rollout-2026-11-06T22-14-14-01a1b2ed-...jsonl`.

## Impact checked

CodeGraph CLI (callers/callees/impact/explore) by Codex for W1-W17, `UpdateStatusIfCurrent`,
`survivingCompletedDatasets`, `locktest.Record`/`AssertSequence`, `WriteParserConfig`, `backfillForkDataset`,
`FencedTransaction`; Serena references for the W14 callbacks and `writeSQL`. In-model: a literal sweep of every
`Transaction(` (134 non-test sites) and `.Begin()` (3: `admin/service.go:215`, `dao/chat.go:150`,
`dao/ingestion_task.go:102`) under `internal/` and `cmd/`; read in full: W2, W4 (`user_delete.go:477-860`), W5
(`crud.go:578-635`), W6 (`connector.go:294-404`), W13, W14 (`fork_routes.go:481-600`, `fork_vision_settings.go:450-541`),
`ensureRunIdentity`, `TransitionTaskToRunning`, `resetDocumentForRun`, `ensureTerminalEvent`, `settleToTerminal`,
`defaultCancelCheck`, the VG gate SQL and ledger (`Due`, `completedAfter`, `MarkVisualGraphDue`, `DeleteDatasetRows`),
`locktest.go`, L18 (`go_lab_rebase_prompt.md:815-837`), the MySQL template (`lock_order_mysql_integration_test.go:100-175`).
Named function values: `FencedTransaction(ctx, db, fn)` (3 callers: purge token bump, VG arm, VG end; task-only),
`SystemSettingsDAO.Transaction(fn)`, `TenantModelInstanceDAO.Create` `Transaction(create)`: none writes two of the
seven tables. Existing `locktest` consumers: 9 tests in 7 files (`user_delete_lockorder_test.go:77`,
`crud_delete_lockorder_test.go:84`, `connector_lockorder_test.go:43,99`, `fork_apply_parser_config_test.go:407,421`,
`fork_snapshot_test.go:195,201`, `fork_reset_test.go:296`, `fork_settings_test.go:469`).

## Findings

| # | Severity | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|
| F1 | High | design:190-196; `fork_visual_graph.go:187-193`; `ingestion_service.go:1159-1171`; `visual_graph_ledger.go:220-244`, `393-398` (build success deletes the armed marker revision) | The R2-4 fix (mark RUNNING/STOPPING too) does not close the gap: W4 deletes the in-flight task, the VG gate's `parsing` term (active `ingestion_task` rows) goes false, the sweep builds and consumes the marker, and the orphaned worker (its cancel check returns false on a missing task) keeps landing chunks; its completion updates 0 rows, so neither a marker nor a COMPLETED row ever covers them. | Quiesce first. Preferred: W4 refuses (like W13 for executing tasks, `ingestion_task.go:178-180`) while a task it deletes is RUNNING/STOPPING in a surviving dataset; engine-independent. Alternative (fork datasets only, L24 leases exist only for profile datasets): W4 takes the run lease on the documents of every RUNNING/STOPPING task it deletes in a surviving dataset. Either way only terminal rows are deleted and the COMPLETED-only marker stays correct. Re-assess the rejected worker-side marker against the facts that W13 refuses executing rows and W5/W6 hold leases. Extend P6 through build consumption and a late chunk write. | VERIFIED; pre-existing runtime gap, new design defect |
| F2 | Medium | design:214; `user_delete.go:607-615`, `490`; `ingestion_task_service.go:932-936`; template `lock_order_mysql_integration_test.go:138-158` | P5 is not deterministic as written: (i) "first statement on a ranked table" fires on the plain `Pluck` of `ingestion_task` (no lock held) unless the pause uses the recorder's callback set (I/U/D + locking query); (ii) under the current code the run waits on `ingestion_task`, not `document`, so the rendezvous times out ("never waited") instead of the claimed 1213; (iii) under the fixed code the run's document is deleted by W4, so the run must end not-found, not "both finish". Also confirm the fork run lease does not stop `CreateAndEnqueue` before `ensureRunIdentity` (W4 leases `data.documents` before its tx). | Pause after the first locking statement; rendezvous on a lock wait on any table of the test schema by the run's connection; expected outcomes per path (mutant: 1213 or timeout fail, fixed: delete succeeds, run gets not-found, no 1213); pick a fixture document W4 deletes but does not lease, or a non-fork dataset. | VERIFIED (i, ii); iii and the lease question SUSPECTED |
| F3 | Medium | A.5 item 3; `user_delete.go:532-545` (`removeIDs` chunks of 1000 in load order), `488-491` (task FU chunks in pluck order, `ORDER BY id`); `fork_apply_parser_config.go:47-50`, `60-63` (`ORDER BY document_id`) | Same-table order is the next live cycle and should be in B.2, not "if picked up": W4 locks documents and tasks in unsorted chunks, W2 pages documents by id and (in the proposed hoist) tasks via `document_id`. Case for tasks without document contention: U's tasks on a member's documents in K (W4 leases and locks none of K's documents), W4 locks t1,t2 by task id, W2 locks t2,t1 by document id. | `sort.Strings` on `data.documentIDs` and `ingestionTaskIDs` at load; in W2's hoist, resolve task ids with a plain read and lock `WHERE id IN ? ORDER BY id` in sorted chunks, matching W4. | Document case VERIFIED as code shape (needs a user with >1000 documents); task-index case SUSPECTED (depends on the scan plan). Pre-existing |
| F4 | Low | design:86, 146-150; `fork_routes.go:482`; `user_delete.go:793, 817-823, 835-838` | The W14-vs-W4 config/task cycle cannot form: both take K's knowledgebase row before the config rows and marker of K (W4 deletes or counter-updates K before deleting configs), so whichever holds K serializes the other. | Correct A.4/B.7; keep the W14 marker move only as rank conformance (it is harmless and P8 still pins it), not as a deadlock fix. | VERIFIED |
| F5 | Low | A.2 heading vs content; `fork_document_update.go:452-465`; `dao/migration.go:1459-1505`; `labdata/importer.go:661-668, 736-743` | Enumeration labelling: `WriteParserConfig` (config then task) and `backfillForkDataset` (profile then config inserts) sit under "exactly one of the five tables"; W17 omits `fork_document_config` I in phase 1 (interleaved D, C per document) and `fork_object_inventory` I in phase 2. No contention (offline, new rows), so no deadlock is claimed. | Move the two into A.1 (both comply with the order); complete W17. | VERIFIED |
| F6 | Low | `ingestion_task_service.go:1165-1181`; `user_delete.go:721-724`, `784-790` | Outside the seven-table scope: `ensureTerminalEvent` locks `pipeline_operation_log` then inserts `ingestion_task_log`; W4 deletes `ingestion_task_log` (by `pipeline_log_id`) before `pipeline_operation_log` (by `document_id`/`kb_id`, and all tenant logs when the user owns a tenant). Under REPEATABLE READ an API-side terminal write for one of those logs while W4 runs can close a cycle. Relatedly, the B.2 item 1 placement "after documents, before datasets" must be "immediately after documents", ahead of the pipeline-log deletes (785-790), or W1's `CreateOpenLog` after its task lock inverts against it. | Register note; state the W4 placement exactly; consider ranking `pipeline_operation_log`/`ingestion_task_log` after `ingestion_task`. | SUSPECTED (isolation not read from the live server); pre-existing |
| F7 | Low | design:216 | P7 calls `completeOrSettle`, so it does not pin the three-retry behaviour of `completeTask` it describes. | Call `completeTask` or drop the claim. | VERIFIED (Codex), not re-run |

## A.5 resolved

- RebuildConnector holds the old documents' run leases across W6: VERIFIED (`service/connector.go:1121-1124` defers
  `forkGuard.Release()` after `deleteConnectorDocumentChunks`, which takes `forkrun.GuardForkDocuments` at 1259 and purges at 1263).
- FK/cascade: none on the seven tables (`constraint:` only in `entity/conversation_history.go`). The moves need no FK order.
- Isolation level: no `transaction_isolation` override in `docker/`, `internal/dao`, `internal/server`, `conf`; the lab runs
  MySQL's default REPEATABLE READ unless the server config sets it (SUSPECTED; one `SELECT @@transaction_isolation` on the
  lab settles it). The A.4 gap-lock residual and F6 therefore likely apply.

## Verified clean

- Canonical order (B.1) is consistent with L18 (`go_lab_rebase_prompt.md:815-837`) and `locktest.rank`
  (`locktest.go:19-25`): the five ranked tables keep their relative order; `ingestion_task` and `task` are inserted. Every
  existing pin's `want` stays a valid ascending subsequence. `AssertSequence`'s error text hardcodes the five-table list
  (update with item 7).
- W1, W2, W4, W5, W6, W13, W14 lock sequences match the cited lines. P1's stated mutant sequence (`ingestion_task, task,
  document`) matches the current W4.
- Moves preserve semantics: W4's marker uses the pluck-captured task ids and the status read under the lock, not documents;
  W5's two task deletes have no intervening task reads (the purge-open comment at 625-627 still holds after the move); W6
  keeps `docIDs`; W2's hoisted non-terminal check sees the same rows (the documents are held); W14 needs the "early returns
  must mark" clause the doc already states.
- R2-4 diagnosis (B.3 steps 1-4) is correct; CREATED/SCHEDULED rows cannot land chunks: `TransitionTaskToRunning` returns
  not-found on the deleted row and the delivery is acked (`ingestion_service.go:596-602`).
- Q3 cost bound: at most one marker per surviving dataset per user delete (bounded by the surviving datasets with the
  user's active tasks), so the spurious-build cost is bounded and acceptable; the question is superseded by F1, because
  the build can also run too early, not only spuriously.

## Tests touched

None. P1-P8 are proposed, not implemented; no test, mutation or MySQL run was executed.

## Remaining risk

- F1 (pre-existing gap, design fix incomplete): until quiesced, an admin delete during a member's parse can leave the
  visual graph silently missing that parse's chunks.
- F3 (pre-existing): same-table cycles on `document` (users with >1000 documents) and possibly `ingestion_task`.
- F6 (pre-existing, outside scope): pipeline-log/task-log inversion; isolation level unverified.
- STOPPING (SUSPECTED, pre-existing, register candidate): a STOPPING run whose chunks landed appears to end STOPPED via
  `settleToTerminal` (`ingestion_service.go:1047-1063`) and is never VG evidence even without a user delete; not read:
  whether the stop path purges partial chunks. Marking STOPPING in W4 is conservative but inconsistent with that path.
- W3's L18 exception stays open (pre-existing, lab-unreachable), as the doc records.
- No mutation was executed and no MySQL reproduction run; all findings are source-level.

## Verdict per unit

| UNIT | VERDICT | REASON | SCOPE |
|---|---|---|---|
| Part A | OK WITH FIXES | F4 cycle disproved; F5 labelling | A.1, A.2, A.4, B.7 text |
| B.1 | OK | consistent with L18 and locktest | - |
| B.2 | OK WITH FIXES | F3 sort/PK order belongs in the change; F6 exact W4 placement | W4 load order, W2 hoist, B.2 item 1 wording |
| B.3 | REWORK | F1 | W4 lease/refusal design, P6 |
| B.4 | OK WITH FIXES (P5 REWORK) | F2, F7 | P5, P7 |

## Verdict

REWORK (B.3 must change before implementation; the rest is OK WITH FIXES).
