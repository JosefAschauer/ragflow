# U5-small code review r1 (TIER complex)

Reviewer: codex gpt-6-astra (profile: default). Findings re-verified against the worktree by the reviewing agent.
Scope: `git -C /home/jo/rf/ragflow_go-u5small diff spike/go-qdrant-rc1...lab/u5-small -- internal/ cmd/`
(b71089366 .. e75cdd144, 15 files, +1362/-120). Read-only; no builds or tests run. Codex left the tree unchanged.

## Impact checked

CodeGraph CLI (`codegraph callers/impact`) in the worktree; grep only for literals (report flag, create sites).

| Symbol | Callers / writers / readers found |
|---|---|
| `copyDocumentToDataset` | `linkDatasetFile` (file2document.go:377) <- `convertFiles` <- `LinkToDatasets` goroutine (file2document.go:168); I1/I2 integration tests |
| `convertFiles` | `LinkToDatasets` (fire-and-forget, handler/file.go:668-676 answers success), tests |
| `insertLinkedDocument` | `convertFiles` (file2document.go:262) only |
| `insertDocumentTx` | `InsertDocument`, `copyDocumentToDataset`, `insertLinkedDocument` |
| `addFileFromKB` / `kbFileRows` | uploads (local/empty/web), sync insert/update, `InitDatasetDocs`; `kbFileRows` also `copyDocumentToDataset` |
| `renameDatasetFolder` | `UpdateDataset` (update.go:257), `updateForkDatasetPass` (fork_routes.go:589) |
| `updateForkDatasetPass` | `UpdateForkDataset` (pass 1), `updateForkDatasetVision` (re-run under lock and pass 2 after store steps) |
| `CreateForkDataset` | handler `CreateDataset` (dataset.go:263) via interface; tests |
| `KnowledgebaseDAO.Create` | `CreateDataset` (crud.go:261), `CreateForkDataset` (fork_routes.go:332) only; labdata importer writes `tx.Create(kb)` directly (importer.go:654), not request-reachable |
| `datasetAppQuotaRefused` | both branches of handler `CreateDataset` |
| repair: `runRepairLinkedFiles`, `repairLinkedFilesToReport`, `repairLinkedFilesArgs` | `main`; `parseArgsFrom`; help printer |
| Lock writers cross-checked against unit 3 §3.5 | commit, move (root first), upload/folder create (`LockParentFolder`), dedup (root first), file/folder delete, user delete (`user_delete.go:1045-1092` f2d, documents, files; retried on 1213/1205 at :163), dataset delete row tx (crud.go:596-660), connector rebuild |

## Findings

| # | UNIT | VERDICT | REASON | EVIDENCE | SCOPE |
|---|---|---|---|---|---|
| F1 | Fix 2 / Fix 5 (link vs rename) | Medium, VERIFIED | The new folder->knowledgebase order creates a link/rename deadlock (design pairing (a), I2). A link chosen as victim rolls back cleanly and removes its copy, but the link runs in the `LinkToDatasets` goroutine, so the user already got "success" and the link is silently dropped (only a Warn log). Before this change the link never held the folder while wanting the knowledgebase row, so this silent-loss path is new. Unit 3's contract (victim answers `CodeConflict`) cannot hold on an async path. | document_upload.go:184-203; file2document.go:377-380 (Warn only); file2document.go:168-178 (goroutine); handler/file.go:668-676 (success) | `copyDocumentToDataset` (and `insertLinkedDocument` for symmetry): retry the row transaction a bounded number of times on `dao.IsLockConflict` before `removeCopy` (the copy is still valid; the tx is idempotent on a fresh doc id), or record the gap explicitly as accepted in L53. No handler change. |
| F2 | Fix 3 design text | Low, SUSPECTED | Design "Fix 3" says no writer reaching the File lock holds a document/knowledgebase lock first, so no new cycle; but user delete deletes `file2document` by `document_id`/`file_id` (secondary indexes, next-key locks) and documents before it deletes File rows (user_delete.go:1045-1051 then file rows). A link holding File X (or folder F in fix 2) whose mapping insert lands in a locked gap can cycle with it. Outcome is benign (user delete retries, user_delete.go:163; a link into a user being deleted is moot), so this is a text correction, not a code fix. | design.md:152-154 vs design.md:78; user_delete.go:163, :1045-1051 | design.md Fix 3 paragraph and L54: name the user-delete cell and its outcome. |
| F3 | Fix 1 ledger | Low, VERIFIED | The ledger's 2026-11-14 entry still carries "Open (Low): ... filter on lines starting with `{` until the mode writes its report to its own stream". No script, compose file or runbook consumes stdout (grep of docker/, scripts/, tools/ found none), so nothing breaks; the open item must be closed at merge. | go_migration_execution.md:145-146 | Ledger checkpoint at merge: close the item, cite L52 and the `-v <hostdir>:/report` run form. |
| F4 | Pre-existing (not a regression) | Low, VERIFIED | Dataset delete lists its documents with a plain read outside its row transaction (crud.go:516) and deletes rows by that id list plus the folder by name (:596-626). A link (or upload) committing between the list and the row tx leaves its Document (knowledgebase gone) and its File row under the deleted folder. Fix 2's folder lock does not cover this window (I1 only pins the interleaving where the delete's row tx already holds the folder). Same exposure before this change. | crud.go:516, :596-626 | Production bug register entry (lab writes it); not a fix-loop item for U5. |

Checked and not a finding:
- Ambiguous `COMMIT` (error returned after server commit) then `removeCopy` deletes an object the committed rows name: documented residual (design.md:67-69), same kind as before.
- Pass-2 lock conflict in `updateForkDatasetPass` after vision store steps: answered as a refusal annotated "the vision store steps already ran ... retry" by the existing `updateForkDatasetVision` handling (fork_vision_settings.go:289-293); consistent with other pass-2 refusals.

## Verified clean

- Q1 lock order vs unit 3 §3.5: commit, move, upload/folder create, file/folder delete, dedup and CreateSpace take only `file` rows (root first where applicable) and never a `document`/`knowledgebase` row, so fix 2 (folder first) and fix 3 (File first) add no cycle with them; dedup/move/delete against the link wait on the one folder row and the loser sees `ErrParentFolderGone` (`file-row-failed`, copy removed). Fix 5's order (knowledgebase FOR UPDATE at update.go:636, profile, then folder UPDATE) matches upstream `UpdateDataset`; its cycle with fix 2 is the accepted pairing (a), pinned by I2 (exactly one victim, both roll back). Both rename paths map 1213/1205 to `CodeConflict` and roll back the whole update (update.go:257-272, fork_routes.go:589-600). Every failure inside the new transactions rolls back all rows and `removeCopy` runs on any tx error (document_upload.go:184-203).
- Q2 RC-169: fork create runs quota (handler, before the service, user's own tenant, which is where it writes), `CheckTenant(member)` and `CheckFeature("dataset", write)` before any write, and `GrantResourceOwner` inside the insert transaction (fork_routes.go:243-253, :332-334), matching crud.go:84-91, :259-263. Refusals precede `dedupeDatasetName`/insert; a failed grant rolls back the knowledgebase and profile. No other request-reachable create path: `KnowledgebaseDAO.Create` has only the two callers; upstream `CreateDataset` refuses in fork mode (crud.go:64-67); labdata import is an offline operator tool; the OSS admin router has no dataset create. The `ee` policies and billing are not runtime-verifiable in this tree.
- Q3: the report goes only to the `O_EXCL` `--report` file (cmd/repair_linked_files.go:31-48); `--report` is required with the mode and refused without it (cmd/ragflow_server.go:324-338); no operational consumer of stdout found.

## Tests touched

`cmd/repair_linked_files_test.go`, `internal/service/dataset/{fork_create_checks,fork_rename_folder,rename_conflict}_test.go`, `internal/service/document/file2document_copy_test.go`, `internal/service/document/link_race_mysql_integration_test.go` (integration tag). Not re-run by this review; coordinator reports unit suites rc=0, mutants killed, I1/I2 PASS on lab MySQL 8.4.5.

## Verdict

SHIP WITH FIXES: F1 (bounded retry on lock conflict in the async link transactions, or an explicit accepted-gap record in L53); F2 and F3 are text; F4 goes to the register.
