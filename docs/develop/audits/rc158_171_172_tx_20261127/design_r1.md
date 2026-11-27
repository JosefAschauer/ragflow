# RC-158, RC-171, RC-172: reads that must happen under the row lock (design r1, 2026-11-27)

Lab only, Go. Register RC-158 (commit head read outside the transaction), RC-171 (file delete reads its mappings
before its row transaction), RC-172 (dataset delete reads its document list outside its row transaction). Writer and
lock enumeration: `enumeration.md` (HEAD `23a5bc7dc`). r0 and its review: `design_r0.md`,
`design_review_sol_r1.md` (all units REVISE; F1-F10 folded below, each marked). Branch `lab/tx-group`, worktree
`/home/jo/rf/ragflow_go-txgroup`.

## Hard facts

- MySQL InnoDB, REPEATABLE READ. A plain read fixes the snapshot at the first plain read of the transaction; locking
  reads and DML read the latest committed row and fix nothing. Every re-check below is a locking read, or a plain read
  that is the first of its transaction after the lock that serialises its writers.
- Unit tests run on SQLite: `FOR UPDATE` does nothing and the dialect strips the `FOR` clause from the SQL text (r1 F2).
  Lock statements are pinned with a GORM callback reading `Statement.Clauses["FOR"]` and `locktest.Record`/
  `AssertSequence` (pattern `internal/admin/user_delete_lockorder_test.go:40-70`); waits and deadlocks only on the
  MySQL integration tier (`internal/dao/locktest`).
- Lab MySQL EXPLAIN (2026-11-27, read-only): `file_commit WHERE folder_id = ?` uses `idx_file_commit_folder_id`;
  `document WHERE kb_id = ? FOR UPDATE` uses `idx_document_kb_id`; the dataset folder predicate
  (`source_type, type, name, tenant_id`, single-column indexes only) picks `idx_file_name` for a real name and
  `idx_file_tenant_id` for another value, so its next-key footprint is data-dependent (r1 F8).
- Existing lock table `audits/rc153_items13_20261116/design.md` §3.5; refusal pattern `ErrFolderNotEmpty`
  (`file_delete.go:71`) → `CodeConflict` (`handler/file.go:65`, `skill_space.go:676`).
- Every document insert is `insertDocumentTx` (`document/document_crud.go:414`: `INSERT document`, then
  `UPDATE knowledgebase doc_num`, refusing on 0 rows). Mapping writers either create their File row in the same
  transaction under the parent folder lock, or lock the existing File row first (`insertLinkedDocument`,
  `file2document.go:289`). `LockParentFolder` refuses `ErrParentFolderGone` on a missing row.

## U1 — RC-158: the commit head is read in the transaction, by locking reads, right after the folder lock

- **Change:**
  1. Remove the pre-transaction `GetLatestByFolderID(ctx, dao.DB, …)` and the `ParentID` set from it.
  2. In `authorizeCommitFiles`, right after the folder `FOR UPDATE` (its first statement) and before
     `lockedCommitFiles`, read the head with locking reads (r1 F1: the tree check keeps its place before the ancestry
     walk, so no ancestor of an untracked delete ID is locked and every refusal stays what it is today):
     `SELECT id, create_time FROM file_commit WHERE folder_id = ? FOR SHARE` (folder_id index; every head writer
     holds the folder lock, so no commit of this folder is in flight), pick the greatest `create_time` (ties by id,
     the RC-198 residual), then that row by primary key `FOR SHARE`. Errors fail the commit (the lab swallows them
     today and starts a new root). The tree parse and the parent_id backfill stay as they are, on the new head.
     `authorizeCommitFiles` returns the head and tree to `CreateCommit`, which sets `ParentID`.
     Lock order: folder → commit rows of that folder (shared) → targets → ancestors. Folder delete takes the folder,
     then deletes that folder's commits: same order. User delete is the accepted cycle of §3.5 (it retries).
  3. One timestamp `ts = max(now, head.create_time + 1)` sets `create_time`, `update_time`, `create_date` and
     `update_date` of the commit (r1 F3, as the fork's `:483-492`); the response returns it.
- **Failure state:** a head read error fails the commit before any Put. Lock conflict → existing `CodeConflict`.
- **Writers in reach:** `file_commit` rows are written only by `CreateCommit` and `RecordPageEdit` (`folder_id` =
  dataset id, own mutex, never a File folder's head; unchanged). `GetUncommittedChanges` (`:1330`) reads the head
  plainly for display; unchanged.
- **Pins (unit):** P1 a second commit lands at a seam just before the transaction; the first commit chains on it and
  keeps its tree entries (fails today). P2 timestamps strictly above a future head, all four equal. P3 a head read
  error (injected at the `file_commit` query) fails with no object put. P4 a delete ID present only in the second
  commit's tree is accepted. P5 statement order via the clause spy: folder `UPDATE`, `file_commit` `SHARE` (twice),
  then the targets (r1 F2). Mutants: pre-tx read restored; head read moved after `lockedCommitFiles` (P5); `+1`
  dropped (P2); one of the four timestamps left to the clock (P2); error swallowed (P3).

## U2 — RC-171: the file delete removes only the links it read, and its row step refuses a late one

- **Change:**
  1. `deleteSingleFileRecords` deletes the mappings it read by their ids (r1 F4; today `DeleteByFileID` also deletes a
     link that committed during the per-document cleanup, whose document then survives unmapped).
     `File2DocumentDAO.DeleteByFileID` has no other caller and is replaced by `DeleteByIDs`.
  2. `deleteFileRow`: after the File `FOR UPDATE` (first statement), count `file2document` rows with that `file_id`
     (first plain read). Any → `ErrFileLinked` ("the file got a new link while it was being deleted; try again"); the
     row stays. `CodeConflict` wherever `ErrFolderNotEmpty` is answered (`handler/file.go:65`, `skill_space.go:676`).
- **Why it is enough:** the only writer that maps an existing File locks that File first, so a link committed before
  the lock is counted and one that waits finds the row gone (`errLinkedFileGone`).
- **Failure state:** refused → the File and the late link and its document stay; documents removed by the earlier
  steps stay removed; a repeat removes the late document. Folder delete: the refusal stops the recursion like
  `ErrFolderNotEmpty`. Known gap (r1 F5, pre-existing, register RC-277): the async skill-space delete marks the space
  deleted after two failed `DeleteFiles`, whatever the error (`skill_space.go:603-611`).
- **Pins:** P6 the file started linked, a second link arrives at a seam inside the cleanup → `ErrFileLinked`, File,
  late mapping and its document remain (fails today: `DeleteByFileID` removes the late mapping, the File goes); P7 the
  file started unlinked, a link arrives at a seam before the row step → `ErrFileLinked` (fails today: the mapping
  dangles); P8 the repeat after P6 succeeds; P9 normal delete unchanged; P10 the handler answers `CodeConflict`.
  Mutants: delete-by-file-id restored (P6); the count removed (P7).

## U3 — RC-172: the dataset delete holds its folders, then refuses a document it did not clean up

- **Change (row transaction; pre-transaction steps unchanged):**
  1. Before the transaction, read the ids of the rows the folder predicate matches (today's predicate, unchanged;
     RC-148 owns it). First statement of the transaction: `SELECT id FROM file WHERE id IN ? FOR UPDATE` on them
     (primary key record locks; r1 F8: not the predicate DELETE, whose footprint is data-dependent). An upload's File
     step (`LockParentFolder` on that folder) that comes later waits and then finds the folder gone; one that
     committed earlier is seen by the mapping read below.
  2. Today's mapping read and delete, `UnmappedFileIDs` and the File deletes, in their place (r1 F6: mappings before
     documents, as `RebuildConnector` and the admin user delete take them).
  3. Before the document delete: `SELECT id FROM document WHERE kb_id = ? FOR UPDATE`. An id not in the
     pre-transaction `docIDs` → `ErrDatasetChanged` ("the dataset got a new document while it was being deleted; try
     again"); everything rolls back. Missing ids are fine. The read waits for an in-flight insert and blocks later
     ones until the commit; they then find no knowledgebase row and roll back.
  4. The document delete, the folder predicate DELETE, the knowledgebase row, fork rows and tasks as today.
  5. Every error of the row transaction is wrapped with `%w` (r1 F9; today `"delete dataset error for %s"` hides
     them), and `DeleteDatasets` answers `ErrDatasetChanged` and `dao.IsLockConflict` with `CodeConflict`.
- **Lock order:** dataset folder (by id) → mappings → dataset File rows → documents → knowledgebase → fork, task rows.
  Same order: copy (folder → File → mapping → document → knowledgebase), upload File step (folder → File → mapping),
  insert and document delete (document → knowledgebase), `RebuildConnector` (mapping → File → documents), admin user
  delete (mappings → documents), link (file-manager File → document → knowledgebase; the delete never locks a
  file-manager File). Known inverses, pre-existing, end in `CodeConflict` with the row transaction rolled back (r1 F7):
  `apply_parser_config` (knowledgebase → documents, `document_apply_parser_config.go:53, :98`), dataset rename and the
  fork update (knowledgebase → folder, `update.go:257, :588`, `fork_routes.go:524, :600`). The folder lock is taken
  earlier than today's predicate DELETE, so the rename/update window is longer.
- **Precondition and residual (r1 F8):** the barrier holds for the folder rows the predicate finds by the name loaded
  before the transaction. A rename that commits in between leaves the renamed folder unlocked; an upload File step into
  it can then land under a deleted dataset. That is RC-148's folder identity, recorded there; `InitDatasetDocs` creates
  folders without a lock (same entry).
- **Failure state:** `ErrDatasetChanged` or a lock conflict → `CodeConflict`, rows intact. The pre-transaction steps
  (objects, bucket, engine data, vision drop) already ran for the snapshot documents, as today for any row-step
  failure; the repeat finishes them (they tolerate missing objects and buckets).
- **Pins:** P11 a document inserted at a seam between the snapshot and the transaction → `ErrDatasetChanged`, rows
  remain (fails today). P12 statement order via the clause spy: `file` `UPDATE` by id first, `document` `UPDATE` after
  the mapping and File statements and before the document delete. P13 a lock error injected at a real statement inside
  the transaction answers `CodeConflict` and rolls back (fails today: wrapped away). P14 normal delete unchanged.
  Integration (MySQL, `locktest`, r1 F10): an insert into the dataset started after the locking read waits at its
  document INSERT, for an empty and a populated dataset, and rolls back after the delete commits; an insert already in
  flight before the locking read makes the delete wait, then refuse with `ErrDatasetChanged`. Mutants: the locking read
  or the compare removed (P11); the folder lock removed or moved after the mappings (P12); `%w` dropped (P13).

## Not in scope

RC-148 (folder identity and predicate), legacy `create_time` ties (RC-198 class), the pre-transaction partial cleanup,
`RecordPageEdit`'s mutex, the repair CLI's unlocked insert (`linked_file_repair.go:796-830`, operator-run), dead DAO
helpers (`DocumentDAO.Create`, `DecreaseDocumentNum`, `AtomicIncreaseDocNumByID`, `FileCommitDAO.UpdateTreeState`;
report only), RC-277 (async space delete).

## Verification

`bash build.sh --test ./internal/service/file/... ./internal/service/dataset/... ./internal/handler/... ./internal/dao/...`;
the MySQL pins via `--test-integration`, one package per prefix; mutants per unit; review: design sol r2, then one
astra pass on the code diff (lock order).
