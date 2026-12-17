# U4 duplicate check: residuals R2, R6, R8, R10, R11, R12, R13 against the bug register

Scope: read-only lookup. Plan: `docs/develop/audits/rc787_kc_delete_fence_20261217/plan.md`. Register: `docs/develop/production_bug_register.md` (16848 lines; RC-802 is the highest entry, next free number RC-803 per the entry at register line 14876).

## Result

| Residual | Plan line | Decision | Register entries | Why |
|---|---|---|---|---|
| R2 dataset delete leaves compile log rows and never removes `pipeline_operation_log` by `kb_id` | 500-502 | PARTIAL | RC-792 (14621), RC-734 (13349) | Same route `deleteDataset` and the same leaked compile rows. RC-792 names `knowledge_compile_docs`, `_backlog`, `_inflight` and `file_commit`, not `pipeline_operation_log`. RC-734 names "dataset compile log" as a leaked row. No entry names the dataset delete's missing `pipeline_operation_log` removal. |
| R6 user delete `PublishDeleted(..., nil, nil)` is dropped | 510-511 | DUPLICATE of RC-697 | RC-697 (12785, cites `user_delete.go:301`), RC-715 (13047, same defect, cites `user_delete.go:301`) | Same call and same drop in `event.go`. Register line numbers are stale (see evidence). |
| R8 user delete deletes every owner-tenant kc row without leasing rows outside `data.datasetIDs` | 498-499 | PARTIAL | RC-787 (14387; user-delete gap at 14480), RC-777 (14072; compile-row delete at `user_delete.go:1014`, 14111), RC-792 (14621; claim of gone-dataset rows, 14630-14631) | Same code location `user_delete.go:1014` and the same kc claim race. The register describes the user delete as having the same gap in general. It does not name the unleased set of rows outside `datasetIDs`. |
| R10 user route `file_commit_item` delete makes a fenced write wait one lock-wait timeout | 495-497 | PARTIAL | RC-751 (13640-13650) | Same user-delete statement and the same lock-wait between a user delete and a kc writer's `file_commit_item` insert. RC-751 is the `file_id` predicate with the no-index cause. R10 is the lost-lease path to the kc check. |
| R11 dataset dirty delete leaves a pending dirty row that the worker later deletes | 356-357 | PARTIAL | RC-668 (12571-12576) | Same dataset-delete versus wiki dirty compiler overlap. RC-668 covers staging writes by an in-flight dirty compile. The leftover dirty row that R11 describes is not named anywhere in the register. |
| R12 `BeginDeleteLease` creates a missing kc row without checking the knowledgebase row | 370-372 | PARTIAL | RC-734 (13326-13335) | Same defect class: an orphan kc row for a deleted dataset, created by `FirstOrCreate` with no knowledgebase-row check. RC-734 names `WithDatasetLock`, not the delete lease. RC-734's fix direction is the same. |
| R13 late completion on a deleted dataset fails with `COMPLETE-ENQUEUE-FAILED` and is redelivered | not in plan (U1 report line 137; brief line 48) | NEW | adjacent: RC-773 (13909) | The redelivery effect of the U1 guard is not registered. The register has no `COMPLETE-ENQUEUE` or `OnlyIfScheduled` entry. RC-773 covers the same trigger window but the other effect, an orphan document row. |

## Evidence

### Plan residuals (read)

- R2 — `plan.md:500` (list); `plan.md:60-62` gist: "dataset compile-log rows are unfenced, and the dataset delete never removes `pipeline_operation_log` rows by `kb_id` (the user delete does, `user_delete.go:1240`)". Table row `plan.md:83`.
- R6 — `plan.md:510` (list); `plan.md:70-71`: "`user_delete.go:326` calls `PublishDeleted(..., nil, nil)`, which `event.go:132` drops".
- R8 — `plan.md:498-499`; `plan.md:17-19`: `ownerCompileIDs` is every kc row of the owner tenant.
- R10 — `plan.md:495-497`; `plan.md:55-57`: "still deletes `file_commit_item` by a `commit_id` range (`user_delete.go:1189`)".
- R11 — `plan.md:356-357` (§2.5); `plan.md:26-27`: "Residual R11, self-cleaning".
- R12 — `plan.md:370-372` (§2.5); `plan.md:41-43`: "`BeginDeleteLease` creates a missing kc row without checking the knowledgebase row."
- R13 — absent from `plan.md` (grep `R13\b` returned no match). It appears in `audits/rc787_kc_delete_fence_20261217/u1_impl_report.md:137` ("The residuals R13 (late completion fails with `COMPLETE-ENQUEUE-FAILED`) is the lead's") and in `brief_u1.md:44-49` (the "lead records it as residual R13").

### Register entries (read)

- RC-792 — `production_bug_register.md:14621-14647`. Names `deleteDataset` (`crud.go:580-857`) as naming neither `knowledge_compile_docs`/`_backlog`/`_inflight` nor `file_commit`/`file_commit_item`. No `pipeline_operation_log`.
- RC-734 — `production_bug_register.md:13326-13335`. Dataset delete leaves `knowledge_compile_docs`; `WithDatasetLock` `FirstOrCreate` re-creates it (`scheduler.go:388-400`). Line 13349: "leaked rows (lock row, queue rows, dataset compile log)".
- RC-697 — `production_bug_register.md:12785-12795`. `CleanupUserExternal` publishes `doc_deleted` with nil variants (`user_delete.go:301`); `PublishDeleted` drops it (`event.go:124-131`).
- RC-715 — `production_bug_register.md:13047-13053`. Same defect, `user_delete.go:301`, "delta F34".
- RC-787 — `production_bug_register.md:14387-14485`. Lab D to C on 2026-12-17. Line 14480: "The user delete has the same gap (RC-777, lab C since 2026-12-17)."
- RC-777 — `production_bug_register.md:14072-14147`. Line 14111: user delete removes compile rows (`user_delete.go:1014`, `:1398-1416`) but never cancels or waits.
- RC-751 — `production_bug_register.md:13640-13650`. `DeleteTx` deletes `file_commit_item` by `file_id` (`user_delete.go:1184`), no leading index; 50 s lock-wait; `knowledge_compile_docs` row in the cycle. Lab C proposed.
- RC-668 — `production_bug_register.md:12571-12576`. Dataset delete neither fences nor sweeps the wiki dirty compiler; a dirty compile can write staging rows into the deleted dataset's store.
- RC-773 — `production_bug_register.md:13909-13943`. User-delete snapshot then delete-by-list; document committed in the window is orphaned.

### Code locations (grep and sed, current tree)

- `internal/service/user_delete.go:326` — `knowledge_compile.PublishDeleted(publishCtx, ..., document.ID, nil, nil)`. Confirms R6. The register's `:301` is stale.
- `internal/ingestion/knowledge_compile/event.go:128` (func), `:132` (`if defaultPublisher == nil || len(variants) == 0 { return nil }`). Confirms the drop. The plan's `event.go:132` is correct; the register's `:124-131` is the comment block.
- `internal/service/user_delete.go:1014` — `ownerCompileIDs` pluck from `KnowledgeCompileDataset` by `tenant_id = owner`. Confirms R8's location.
- `internal/service/user_delete.go:1186` — `removeIDs("file commit items", ..., "commit_id", commitIDs)`. `:1189` — `removeIDs(..., "file_id", data.fileIDs)`. So the plan's R10 citation `:1189` is the `file_id` delete, not the `commit_id` delete. The `commit_id` delete is at `:1186`. The register's RC-751 cites `:1184` (stale).
- `internal/service/user_delete.go:1240` — `removeIDs("pipeline logs", &entity.PipelineOperationLog{}, "kb_id", data.datasetIDs)`. Confirms the user-side log delete that R2 cites.
- `internal/service/dataset/crud.go` — no `PipelineOperationLog`, `file_commit`, `FileCommit` or `knowledge_compile` reference (grep returned no match). Confirms R2's "dataset delete never removes" for this file.
- `internal/ingestion/service/ingestion_service.go:1123` — `COMPLETE-ENQUEUE-FAILED` warning; `:1128` `completionEnqueueHook(task, event)`; `:1270` func `completionEnqueueHook`. Confirms R13's literal is in the tree. `internal/ingestion/service/fork_document.go:477` uses `OnlyIfScheduled: true`.
- `BeginDeleteLease` — no symbol in `internal` (grep over `*.go` returned no match). INFERRED: the symbol belongs to the unit the plan describes, not the current tree. `EndRestoreLease` exists at `internal/ingestion/knowledge_compile/restore_lease.go:173`.
- `internal/ingestion/knowledge_compile/scheduler.go:424` and `:1116` — `errDatasetNotScheduled` returned by enqueue (R13 mechanism).

### Literal searches on the register

Searched for: `pipeline_operation_log`, `file_commit_item`, `file_commit`, `PublishDeleted`, `user_delete.go` (with lines 301, 326, 1014, 1186, 1189, 1240), `BeginDeleteLease`, `EndRestoreLease`, `wiki_document_dirty`, `dirty row`, `KnowledgeCompileDataset`, `knowledge_compile_dataset`, `ENQUEUE`, `EnsureScheduled`, `OnlyIfScheduled`, `errDatasetNotScheduled`, `completionEnqueueHook`, `publishDocumentCleanup`, `kc row`. Matches are listed in the table above. No register entry matches `BeginDeleteLease`, `COMPLETE-ENQUEUE`, `OnlyIfScheduled`, `errDatasetNotScheduled` or `pipeline_operation_log` in a dataset-delete context.

Possible missed site: the register could name a residual by a different symbol (for example a prose description with no literal). I searched by literal and by the table and route names, so a prose-only entry about the same defect could be missed. The matches above are the ones I found.

## Notes for the caller

- R6: the plan's cited line `user_delete.go:326` is right. The register's RC-697 and RC-715 cite `:301`. Those are stale in the register and should not be used as the code location.
- R10: the plan's cited line `user_delete.go:1189` is the `file_id` delete. The `commit_id` delete is `:1186`. The plan text says `commit_id`, so the citation should be checked before the residual is recorded.
- R13 is NEW on the register, but it is a consequence of the U1 guard, so it is only a new register candidate if the operator accepts the redelivery effect as a defect.
- Nothing in the repository or register was modified.

## Lead verification (2026-12-17, on base `12b7d425a4`)

- R6: confirmed DUPLICATE of RC-697. `git show 12b7d425a4:internal/service/user_delete.go` line 326 is
  `PublishDeleted(..., nil, nil)`, and `event.go:130-131` returns nil when `len(variants) == 0`. The register's
  `:301` is a stale line. U4 updates RC-697's line rather than adding an entry.
- R10: plan.md:495 cites `:1189` for the `commit_id` delete. On base, `:1186` deletes by `commit_id` and `:1189`
  by `file_id`. The U4 entry uses `:1186` and the measured timeout count from U3's G4u.
- The other verdicts (PARTIAL/NEW) are not yet lead-verified; U4 re-reads each cited RC before writing.

## Lead verification, session 17m (register entries re-read at their current lines)

Proposed U4 shape (an update to an existing entry unless marked new):
- R2 → **update RC-792** (14621). RC-792's rows are kc + `file_commit*`, and U2 deletes them. The compile log
  (`pipeline_operation_log` by `kb_id`, plan.md:83 table row) is not named there. RC-734:13349's "dataset compile
  log" is a leaked-row list item, not a separate entry. Record R2 as RC-792's remaining half.
- R8 → **update RC-777** (14072; user-delete compile rows at 14111). R8 is the residual of U3's fix of that gap
  (the unleased owner-tenant kc rows outside `datasetIDs`).
- R10 → **update RC-751** (13640). It has the same tables and the same two-connection wait. U3 moved the cycle
  to the lost-lease path. Use `:1186`, plus G4u's measured result (3 attempts, `Error 1205`).
- R11 → **no new entry**. It is self-cleaning (plan §2.5 R3-4). Note it in RC-787's fix record, and check
  whether U2's dirty fence closes RC-668 (12571).
- R12 → **update RC-734** (13326). Its fix direction already names "lock refuses a missing knowledgebase
  row". R12 is the same `FirstOrCreate`-without-a-kb-check class, on `BeginDeleteLease`.
- R13 → **new candidate RC-803** if U4 confirms the effect. `runTask` returns false on the `EnsureScheduled`
  error (`ingestion_service.go:1122-1126`, read on U2's tree). Still to read: what the redelivery bound is, and
  whether the task is ever marked terminal.
