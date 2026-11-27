# RC-158, RC-171, RC-172: reads that must happen under the row lock (design r0, 2026-11-27)

Lab only, Go. Register RC-158 (commit head read outside the transaction), RC-171 (file delete reads its mappings
before its row transaction), RC-172 (dataset delete reads its document list outside its row transaction). The writer
and lock enumeration is `enumeration.md` (same folder, HEAD `23a5bc7dc`). Branch `lab/tx-group`, worktree
`/home/jo/rf/ragflow_go-txgroup`.

## Hard facts

- MySQL InnoDB, REPEATABLE READ. A plain (consistent) read fixes the transaction's snapshot at the first plain read; a
  locking read (`FOR UPDATE`/`FOR SHARE`) and a DML statement read the latest committed row and do not fix the
  snapshot. So every re-check below is either a locking read or the first plain read after the lock that serialises
  its writers.
- Unit tests run on SQLite, where `FOR UPDATE` does nothing. Ordering and refusals are pinnable there (with the
  existing seams); real lock waits and deadlocks only on the integration tier (MySQL).
- Existing lock table: `audits/rc153_items13_20261116/design.md` §3.5. The refusal-and-retry pattern exists:
  `ErrFolderNotEmpty` (`file_delete.go:71`), answered `CodeConflict` by `handler/file.go:65` and
  `skill_space.go:676`.
- `document.kb_id` is indexed (`entity/document.go:25`).
- Every document insert goes through `insertDocumentTx` (`document/document_crud.go:414`): `INSERT document`, then
  `UPDATE knowledgebase SET doc_num = doc_num + 1`, refusing when 0 rows (dataset gone). Every `file2document` insert
  either creates its File row in the same transaction under the parent folder lock (copy, `addFileFromKB`, the DAO
  `addFileFromKB`) or locks the existing File row first (`insertLinkedDocument`, `file2document.go:289`).
  `LockParentFolder` refuses with `ErrParentFolderGone` when the folder row is gone (`dao/file_object.go:250-258`).

## U1 — RC-158: the commit head is read inside the commit transaction, after the last lock

- **Job:** `CreateCommit` (`service/file/file_commit.go:192`) builds on the head committed last under the folder lock.
- **Change:**
  1. Remove the pre-transaction `GetLatestByFolderID(ctx, dao.DB, …)` and the `ParentID` set from it.
  2. `authorizeCommitFiles` no longer needs the previous tree to pick its locks: it locks the folder, the targets and
     their ancestors, and the rows of every delete ID that still has one (the fork's phase B order, RC-149: locks
     first, then the head, then the delete/rename checks). After the last locking read it reads the head **strictly**
     on `tx` (`gorm.ErrRecordNotFound` → no head; any other error fails the commit; the lab today swallows it and
     starts a new root), parses the tree (invalid JSON resets to `{}` with the existing warning), and then runs the
     delete checks that need the tree (ID must be in the tree; a live delete inside the folder is refused) and the
     existing checker and rename checks, in today's order relative to each other.
  3. `create_time = max(now, head.create_time + 1)` set on the commit before `tx.Create` (BeforeCreate keeps a
     non-nil value), so the next head lookup (`ORDER BY create_time DESC`) returns this commit. The response's
     `create_time` is that value (today it is a separate `time.Now()`).
- **Failure state:** head read error → the commit fails before any Put (no object written). Lock conflict → existing
  `CodeConflict` path.
- **Writers in reach:** `file_commit` rows are written by `CreateCommit` and `RecordPageEdit` (`:742`). `RecordPageEdit`
  uses `folder_id = dataset id` and its own per-page mutex and item chain; it never shares a head with a File folder.
  Not changed. Deleters (folder delete, user delete) are unchanged.
- **Residual (as the fork's RC-198):** existing rows that already share a `create_time` keep an ambiguous head; only
  new commits are ordered.
- **Pins (unit, SQLite):** P1 a commit started from a stale head (seam between the old pre-tx point and the tx, a
  second commit lands) now chains on the second commit and its tree keeps the second commit's entries (fails on
  today's code); P2 `create_time` strictly above a head whose `create_time` is in the future; P3 a head read error
  fails the commit with no object put; P4 a delete check uses the in-transaction tree (an ID only in the second
  commit's tree is accepted). Mutants: pre-tx read restored; `+1` dropped; error swallowed; check against the stale
  tree.

## U2 — RC-171: the file row delete refuses when a link arrived

- **Job:** `deleteFileRow` (`file_delete.go:120`) deletes a File only if no `file2document` row names it.
- **Change:** inside its transaction, after the `FOR UPDATE` of the File row (the first statement), count
  `file2document` rows with `file_id = ?` (the first plain read after the lock). If any: return `ErrFileLinked`
  ("the file got a new link while it was being deleted; try again"), the row stays. Answered like
  `ErrFolderNotEmpty`: `CodeConflict` in `handler/file.go:65` and `skill_space.go:676`.
- **Why it is enough:** the only writer that maps an existing File (`insertLinkedDocument`) locks that File row first,
  so a link that committed before the lock is seen by the count, and one that waits finds the row gone
  (`errLinkedFileGone`). The other mapping writers create their File row in the same transaction, so they cannot
  target a File being deleted.
- **Failure state:** refused → the File and the new link stay; the documents removed by the earlier steps of this
  delete stay removed (as today for any later failure); the request can be repeated and then removes the new link's
  document. Folder delete: the refusal stops the recursion like `ErrFolderNotEmpty`.
- **Pins:** P5 a link inserted at a seam between `deleteSingleFileRecords`' mapping read and `deleteFileRow` →
  `ErrFileLinked`, File row and mapping remain (fails today: the File goes, the mapping dangles); P6 normal delete
  unchanged; P7 handler maps `ErrFileLinked` to `CodeConflict`. Mutant: the count removed.

## U3 — RC-172: the dataset delete takes the folder and the document rows first, and refuses a late document

- **Job:** `deleteDataset` (`service/dataset/crud.go:~516`) deletes exactly the documents it cleaned up, or refuses.
- **Change (row transaction only; the pre-transaction purge, object and engine steps unchanged):**
  1. First statement: the existing delete of the dataset's folder File row (by its existing predicate, unchanged:
     RC-148 owns that predicate) moves to the top, so the folder row is X-locked before anything else. An upload's
     File step (`LockParentFolder` on that folder) that comes later finds it gone; one that committed earlier is seen
     by the mapping read below.
  2. Second statement: a locking read `SELECT id FROM document WHERE kb_id = ? FOR UPDATE` (kb_id index). It waits
     for an in-flight insert to finish and blocks later inserts into this dataset until the commit (their
     `UPDATE knowledgebase` then finds no row and they roll back).
  3. If it returns an id not in the pre-transaction `docIDs`: return `ErrDatasetChanged` ("the dataset got a new
     document while it was being deleted; try again"); everything rolls back. Ids missing from it (deleted
     meanwhile) are fine.
  4. The rest of the transaction as today (mappings, File rows, documents, knowledgebase, fork rows, tasks); its plain
     reads now come after these locks.
- **Lock order:** dataset folder → document rows → knowledgebase row → fork/task rows. Against the writers
  (`enumeration.md` A-D): insert (document → knowledgebase), document delete (document → knowledgebase), copy (folder →
  File → mapping → document → knowledgebase), upload File step (folder → File → mapping), link (source File →
  document → knowledgebase; the delete never locks a file-manager File) all acquire in the same order. The known
  inverse is `apply_parser_config` (knowledgebase → documents, `document_apply_parser_config.go:53`, :98), which
  already crosses today's delete (documents → knowledgebase); this unit does not add it. InnoDB aborts one side.
- **Failure state:** `ErrDatasetChanged` or a lock conflict → `CodeConflict` from `DeleteDatasets` (today any
  failure is `CodeServerError`); rows intact. The pre-transaction steps already ran for the earlier documents (objects,
  bucket, engine data, vision drop): as today for any row-step failure, the dataset is then partially cleaned and the
  repeat finishes it (those steps tolerate missing objects and buckets). Stated, not changed.
- **Pins:** P8 a document inserted at a seam between the snapshot and the transaction → `ErrDatasetChanged`, dataset
  row and the new document remain (fails today: the document is orphaned); P9 a mapping and File row written by an
  upload File step for a snapshot document before the transaction → removed by the delete (today too; guard); P10
  normal delete unchanged; P11 the service maps `ErrDatasetChanged` and lock conflicts to `CodeConflict`. Mutants:
  locking read removed / compare dropped; folder delete moved back last (pinned by statement order with a SQL spy,
  as the RC-149 pins did); conflict mapped to server error. Integration (MySQL) pin, one: a document insert blocked
  by the delete's locking read rolls back with "knowledgebase not found" after the delete commits.

## Not in scope

RC-148 (folder predicate), RC-198-style legacy ties, the pre-transaction partial cleanup, `RecordPageEdit`'s
process-local mutex, the repair CLI's unlocked File insert under a dataset folder (`linked_file_repair.go:796-830`,
operator-run, offline), dead DAO helpers found by the enumeration (`DocumentDAO.Create`, `DecreaseDocumentNum`,
`AtomicIncreaseDocNumByID`, `FileCommitDAO.UpdateTreeState`; report only).

## Verification

`bash build.sh --test ./internal/service/file/... ./internal/service/dataset/... ./internal/handler/...`; the MySQL pin
via `--test-integration` for its package alone; mutants per unit; review: plan sol; code diff one astra pass on the
lock order (concurrency).
