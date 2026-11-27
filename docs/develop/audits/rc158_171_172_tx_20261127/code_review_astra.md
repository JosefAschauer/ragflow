# txgroup astra code review (23a5bc7dc..8db43e7c2 -- internal/) — in progress

## Impact checked (codegraph CLI from /home/jo/rf/ragflow_go-txgroup, index present)
- CreateCommit: handler FileCommitHandler.CreateCommit (handler/file_commit.go:195) only non-test caller.
- authorizeCommitFiles: CreateCommit (file_commit.go:248) only.
- readCommitHead: CreateCommit:218 (pre-read, dao.DB), authorizeCommitFiles:534 (tx).
- deleteFileRow: deleteSingleFileRecords:194 only. deleteSingleFileRecords: deleteSingleFile:121, deleteFolderRecordsRecursive:289.
- deleteDataset: DatasetService.DeleteDatasets crud.go:510 (+tests). deleteDatasetErrorCode: DeleteDatasets:512 (+tests).
- File2DocumentDAO.DeleteByIDs: deleteSingleFileRecords:189 only.
- file2document writers (literal sweep + codegraph callers File2DocumentDAO.Create): insertLinkedDocument (locks existing File FOR UPDATE first), copyDocumentToDataset / addFileFromKB / dao/file.go:647 (new File under LockParentFolder), linked_file_repair.go:796-830 (new File, operator CLI, design out-of-scope), labdata importer (offline import, new File). No writer maps an existing File without locking it.

(Codex astra output pending; own verification notes below.)

## Codex gpt-6-astra (profile default, exit 0, tree untouched) — raw: scratchpad/codex_txgroup.out

### F1 U1 Low (codex: Medium) VERIFIED — file_commit.go:513-514 vs 23a5bc7dc loop
Old code denied a delete ID absent from the tree inside the loop, BEFORE lockFolderAncestry. New code `continue`s and denies at :549-550, after the walk (:522) and the in-tx head read. A batch [X (in A's tree, file now under folder B), unknown-ID] now locks B's chain before it is denied; with a mirrored request on B ([Y now under A, unknown]) the pre-existing A<->B ancestry inversion closes and InnoDB aborts one side (CodeConflict instead of denial; the victim may be the legitimate partner). Cycle itself pre-existing for valid batches; the reach into formerly early-denied batches is new. Literal (a)-(c) still hold. Not reproduced on MySQL.
Fix options (implementer's choice): deny before the walk an ID absent from preTree with no live row is NOT enough (P4a needs it as tombstone); one workable shape is: if any delete ID is absent from preTree, do not walk liveDeletes and, after the head read, deny IDs absent from tree and answer ErrCommitFolderChanged for the rest. Or accept and record as a known gap.

### Other answers: U1 (a)(b)(c) hold; C1/I1 no new cycle; U2 no unlocked mapper of an existing File; U3 no new cycle beyond recorded inverses, no plain read before folder lock in tx, empty-dataset compare correct; test expectation change correct.
Verdicts: U1 SHIP WITH FIXES (or SHIP with F1 recorded), U2 SHIP, U3 SHIP.
