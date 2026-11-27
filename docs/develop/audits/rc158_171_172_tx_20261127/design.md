# RC-158, RC-171, RC-172: reads that must happen under the row lock (design r2 FINAL, 2026-11-27)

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

## U1 — RC-158: the fork's two head reads (pre-read decides the walk, the in-transaction read decides the tree)

r1's locking head read is withdrawn (sol r2 R2-1: gap S locks on `idx_file_commit_folder_id` deadlock two commits on
different folders at their INSERTs; R2-2: the S lock on the head row closes a cycle with the admin user delete, breaking
`internal/admin/user_delete_commit_mysql_integration_test.go:96-160`). The shape is the fork's (`_phase_a`/`_phase_b`/
`_check_deletes_and_renames`, `file_commit_service.py:147-245, :452-470`), which meets r2's three constraints: (a) no
ancestry walk of a delete ID absent from the tree it was judged against, (b) no plain read before the last locking read,
(c) no locking read on `file_commit`. **Not re-reviewed as a plan (cap reached); checked by the pins below and the one
astra diff pass.**

- **Change:**
  1. Keep the pre-transaction head read (unlocked, `dao.DB`) as **discovery only**: its tree (`preTree`) decides which
     delete IDs are walked and locked, exactly as today. It no longer sets `ParentID` and its error is no longer
     swallowed into a new root (an error fails the commit before any Put).
  2. In the transaction, right after `lockFolderAncestry` (the last locking read) and before the checker, the
     authoritative head: `GetLatestByFolderID(ctx, tx, folderID)`, strict (`gorm.ErrRecordNotFound` = no head, any
     other error fails). It is the transaction's first plain read, so it sees every commit that held the folder lock
     before this one. Its tree (`tree`) is parsed as today (invalid JSON resets with the warning) and becomes the
     parent, the delete rules, the old-side admission and the new `tree_state`.
  3. Delete rules on `tree`, in today's places:
     - ID not in `tree` → permission denied (today's rule, now on the authoritative tree).
     - ID in `tree`, row live, walked (it was in `preTree`) → today's live-delete check (`ErrDeleteLiveFile`).
     - ID in `tree`, row live, not walked (it entered the tree after the pre-read) → `ErrCommitFolderChanged` ("the
       folder changed while this commit was prepared; try again"), answered `CodeConflict`. It is raised where
       `ErrDeleteLiveFile` is (after the folder Update check and `authorizeCommitTargets`), so only a caller with Update
       on the folder learns the ID is live.
     - ID in `tree` without a row → tombstone (history-only delete), as today.
  4. One timestamp `ts = max(now, head.create_time + 1)` sets `create_time`, `update_time`, `create_date`, `update_date`
     on the commit; the final `tree_state` update writes `update_time`/`update_date` = `ts` explicitly so
     `BeforeUpdate` keeps them (r2 R2-3; `entity/base.go:101-117` honours explicit fields). The response returns `ts`.
- **Lock order:** unchanged from today (folder → targets → ancestors; no lock on `file_commit`).
- **Failure state:** head read error → commit fails before any Put; `ErrCommitFolderChanged` → `CodeConflict`, nothing
  written; lock conflict → existing `CodeConflict`.
- **Writers in reach:** `file_commit` rows: `CreateCommit` and `RecordPageEdit` (`folder_id` = dataset id, own mutex;
  unchanged). `GetUncommittedChanges` (`:1330`) reads the head for display; unchanged.
- **Pins (unit, one per delete-ID cell):** delete ID × (in `preTree`, in `tree`, row live):
  - P1 a second commit lands at a seam between the pre-read and the transaction; the first commit's parent is the
    second commit and its `tree_state` keeps the second commit's entries (fails today).
  - P4a in `tree` only, no row → accepted as tombstone (fails today: denied on the stale tree).
  - P4b in `tree` only, row live → `ErrCommitFolderChanged`; and a caller without folder Update gets the denial, not the
    conflict.
  - P4c in both, live in the folder → `ErrDeleteLiveFile` (today); P4d in both, row gone → tombstone (today); P4e in
    neither → denied (today).
  - P2 head `create_time` in the future → the committed row (reloaded) and the response carry `ts` = head + 1 in all
    four fields.
  - P3 an error injected at the in-transaction head read fails the commit with no object put.
  - P5 statement order via a GORM callback spy on Query/Create/Update reading `Clauses["FOR"]` (not `locktest.Record`,
    r2 R2-5): no `file_commit` read carries a `FOR` clause, and the in-transaction `file_commit` read comes after the
    last `file` `FOR UPDATE` and before the first checker read.
  - MySQL (integration): two commits on two distinct folders without history, paused after the head read, both succeed
    (r2 R2-1); `user_delete_commit_mysql_integration_test.go` stays green (r2 R2-2).
  - Mutants: `ParentID` from the pre-read (P1); delete rules on `preTree` (P4a); conflict branch dropped (P4b) or
    raised before the folder check (P4b denial cell); `+1` dropped or `update_*` left to the clock (P2); error
    swallowed (P3); head read made locking or moved before the walk (P5).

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
  **Accepted inverse, new (sol r2 R2-4, regression, rare):** the admin user delete deletes mappings and documents
  (`admin/user_delete.go:1041, :1047`), then locks File rows including the owned tenant's dataset folder (`:1326`).
  Against a dataset delete of that owner (folder → mappings) a cycle is possible; InnoDB aborts one. A dataset-delete
  victim answers `CodeConflict` after its pre-transaction cleanup (the repeat finishes it); an admin victim retries its
  row transaction (`user_delete.go:155-167`). The folder barrier is not moved after the mappings: the mapping `Find`
  is the row transaction's first plain read, so a barrier after it would let an upload File step commit in between and
  leave a File row under the deleted folder (RC-172 again).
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
  P12 uses a dedicated GORM callback spy (Query/Create/Update/Delete, table + `Clauses["FOR"]` strength), not
  `locktest.Record`, which records only ranked tables and collapses repeats (r2 R2-5); P12 is what kills a "FOR UPDATE
  became a plain read" mutant, P11 alone does not. Integration (MySQL, `mysqltest.AwaitLockWait` with a pause callback,
  r1 F10, r2 R2-5): an insert into the dataset started after the locking read waits at its
  document INSERT, for an empty and a populated dataset, and rolls back after the delete commits; an insert already in
  flight before the locking read makes the delete wait, then refuse with `ErrDatasetChanged`. Mutants: the locking read
  or the compare removed (P11); the folder lock removed or moved after the mappings (P12); `%w` dropped (P13).

## Not in scope

RC-148 (folder identity and predicate), legacy `create_time` ties (RC-198 class), the pre-transaction partial cleanup,
`RecordPageEdit`'s mutex, the repair CLI's unlocked insert (`linked_file_repair.go:796-830`, operator-run), dead DAO
helpers (`DocumentDAO.Create`, `DecreaseDocumentNum`, `AtomicIncreaseDocNumByID`, `FileCommitDAO.UpdateTreeState`;
report only), RC-277 (async space delete).

## Verification

`bash build.sh --test ./internal/service/file/... ./internal/service/dataset/... ./internal/handler/... ./internal/dao/... ./internal/admin/...`;
the MySQL pins and `internal/admin` via `--test-integration`, one package per prefix; mutants per unit. Review: plan
sol r1 REVISE, r2 (cap) U1 REVISE / U2 APPROVE / U3 APPROVE WITH CHANGES; r2 findings are binding here; then one astra
pass on the code diff, scoped to U1's constraints (a)-(c), the C1/I1 pair with the admin user delete, and U3's order
against the admin user delete. U1 lands in its own commits: if its pins or the astra pass fail, U1 is dropped from the
merge (U2, U3 ship) and handed back with its record.
