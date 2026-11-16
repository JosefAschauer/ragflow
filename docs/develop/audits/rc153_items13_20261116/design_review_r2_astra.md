# RC-153 unit 3 design v2: review round 2 of 2, final (gpt-6-astra)

Reviewer: codex gpt-6-astra (profile: default)

Scope: `git diff 845cf0277 79e8eb396 -- docs/develop/audits/rc153_items13_20261116/design.md` (design v2, 921 lines),
judged against round 1 (`design_review_r1_astra.md`, F1-F7) and the lab code. Read-only: nothing was built, run or
committed. After Codex, the reviewer agent opened the code behind every finding kept here and added the `RemoveObj`
trace and the `FileDAO` writer callers. Lock claims are **by reading InnoDB's documented REPEATABLE READ behaviour, not
run on MySQL**. VERIFIED means source plus an explicit interleaving; SUSPECTED means not confirmed.

## Impact checked

CodeGraph is initialized (CLI `callers`, `impact`, `callees`, repo root); `internal/` has no diff from `79e8eb396`.

| Symbols | Callers / writers / readers found |
|---|---|
| `CreateCommit`, `authorizeCommitFiles`, `lockedCommitFiles`, `ensureFilesInFolder`, `checkCommitRenames`, `fileTreeContains` | commit handler; guard test helpers. Lock order: commit folder `FOR UPDATE` (`file_commit.go:383`), targets, then ancestors one level per statement |
| `GetCommitFileContent`, `GetByCommitIDAndFileID`, `GetUncommittedChanges`, `computeLiveFileHash` | history/content and changes handlers |
| `FileCommitItem` | `CreateCommit`, `RecordPageEdit`, DAO readers, migration, admin user delete. `old_hash`, `new_hash`: single-column non-unique indexes (`entity/file_commit.go:53-54`) |
| `File` | `parent_id` and `location`: separate single-column non-unique indexes (`entity/file.go:22, :27`) |
| `MoveFiles`, `moveEntryRecursive`, `renameLinkedDocuments`, `Storage.Move`, `moveWithRollback` | `POST /files/move`; backends' `Move` |
| `DeleteFiles` + recursion helpers | file handler, `SkillSpaceService.asyncDeleteSpace`. The recursion (`file_delete.go:203-254`) does not apply the dataset-source skip of `:48-50` |
| `deleteUserData`/`deleteExternalData`, `releaseOwnerGone` | admin `DeleteUser` (external deletes `user_delete.go:151`, then the retried row tx `:155-167`); `applyRepairEntry` (`Remove` `linked_file_repair.go:677`, row delete `:681-687`) |
| `UploadFile`, service/DAO `CreateFolder`, `createFolderRecursive`, `FileDAO.Insert` | upload handler (unlocked key loop `file_upload.go:128-134`, Put `:149`, insert `:166-170`, unconditional `Remove` `:172`); folder create; `createFolderRecursive` uses one transaction per level, one parent each (`file_folder.go:418-437`) |
| `initSkillsFolder`, `reparentAndDeleteFolder`, `InitDatasetDocs`, `newAFileFromDataset` | `listFiles`; dataset init. `reparentAndDeleteFolder` = `UPDATE ... WHERE parent_id = dup` then hard delete (`dao/file.go:514-524`) |
| `FileDAO.UpdateByID` (callers) | `UpdateSpace` (name only, `skill_space.go:440`), `moveEntryRecursive`, `MoveFiles`, `updateSyncDocumentFile` (name/location/size of a sync-mapped File, `sync_document.go:469`), `applyDocumentRename` (name), `initSkillsFolder` (`parent_id`) |
| `FileDAO.Create` (callers) | `CreateSpace` (`skill_space.go:297`), `getSkillsFolderID` (`:162`, skills folder under root), `DocumentService.addFileFromKB` (`document_upload.go:326`), `newAFileFromKB` (`:292`) |
| `FileDAO.Delete`, `FileDAO.DeleteByIDs` (callers) | `moveEntryRecursive`, `DocumentService.addFileFromKB` (`:335`), `deleteSingleFileRecords`, `deleteFolderRecordsRecursive`, `initSkillsFolder`; `cleanupFileReferences` (knowledgebase-source rows only, `document_crud.go:620-627`), `SkillSpaceService.deleteFolderRecursive` (`skill_space.go:672, :680`) |
| `RemoveObj` (r1 gap) | `fork_document.go:110` -> `forkindex` gateway `remove`, used only by `serveObjectDelete` (refuses any pair outside `g.objects`, `forkindex/state.go:198`) and `Compensate` (`:273`). `g.objects` = the attempt's canonical objects (`gateway.go:306-307`), whose bucket must equal the scope's `KBID` (`visioncanonical/validate.go:75-78`; `AllowedBuckets` is set nowhere outside the package). **Dataset bucket only: closed** |
| proposed `named`, O6 admission, `release` | design only; evaluated against every path above |

Remaining sweep gap: Serena references for `Storage.Put` / `Storage.Copy` were not re-run (design §1 says the same);
U8's "every creator" claim rests on the enumeration's literal sweep.

## Findings

### F1. Old-side admission vs `release`
- UNIT: U1/U2. VERDICT: **RESOLVED**. VERIFIED (by reading).
- REASON: Three orders checked. (a) Admission first: T's `FOR SHARE` holds namer I1; the deleter's DELETE of I1 waits
  until T commits its new item I2 (old side `(B,S)`); the deleter's `release(B,S)` runs afterwards in a new
  transaction whose first plain read follows I2's commit, and keeps the object. (b) Deleter committed first: a locking
  read returns the latest committed version regardless of T's earlier snapshot, finds nothing, and T drops the old
  side. (c) Deleter has deleted I1 but not committed: T's locking read blocks on the X lock, then skips the committed
  delete-marked row (= b). `release` takes no lock on namers (plain read), so it cannot deadlock with O6. Absent bucket
  row: closed. Correctness rests on the namer lock plus rows-first, not on the bucket row, and every `release` caller
  in v2 (U2 compensation, U4, U5, U6, U8 rollback) is rows-first (O5) or releases only keys its own failed transaction
  put.
- EVIDENCE: design.md:153-163, :349-369, :612-621; `file_commit.go:383`.
- SCOPE: L6/L6b/L7 stay acceptance gates. SQL shape of the admission: R2-2.

### F2. User delete and repair release before their rows go
- UNIT: U1/U6. VERDICT: **RESOLVED**. VERIFIED.
- REASON: Rows first, no exclusion argument. A row transaction that fails on every retry touches no object (UD6,
  RP4). Commit admission during a user delete follows F1 (a)/(b) (C15). Residual: if U6 reads the pairs with a plain
  read before its DELETEs, a row committed after that snapshot is deleted without its pair being released. That is a
  leak (R12), not a loss.
- EVIDENCE: design.md:615-621; today's order `user_delete.go:151` then `:155-167`; `linked_file_repair.go:677` then
  `:681-687`.
- SCOPE: U6 reads the pairs with the DELETE's own locking scope (or `FOR UPDATE`) to avoid the leak; optional.

### F3. Upload outside the lock protocol
- UNIT: U8/U4. VERDICT: **RESOLVED**. VERIFIED.
- REASON: Upload first: the move's locking statement waits on G, then its key choice sees the upload's object and
  row. Move first: the upload waits on G, then sees the moved row's key. A failed upload insert releases its key
  through `release`, which keeps it if any row names it (UP2b).
- EVIDENCE: design.md:622-626, :768-776; today `file_upload.go:128-134, :149, :166-172`.
- SCOPE: as designed.

### F4. Dedup writers and the cycle invariant
- UNIT: U9. VERDICT: **RESOLVED for cycles**; deadlock in R2-1. VERIFIED.
- REASON: The locked re-read of the kept and duplicate placement under the root lock closes `K -> C -> K`. Move first:
  K is no longer under P; the dedup skips. Dedup first: siblings under one parent cannot contain each other, and the
  later folder move repeats its cycle check after taking the root.
- EVIDENCE: design.md:209-217; `file_folder.go:221-231`; `dao/file.go:514-524`.
- SCOPE: the re-read must be a locking read or the first plain read after the root lock (callers pass a `db` that may
  already be a transaction).

### F5. Folder delete admission
- UNIT: U5/U8 and the skill-space and knowledgebase writers. VERDICT: **PARTIAL**. Severity Medium.
- REASON: Sound for the cooperating writers (mover, upload, folder create, commit): an insert first makes the delete
  answer folder-not-empty; a delete first makes the creator answer parent-gone. Not for these writers, which do not
  need the dataset-folder move the design's narrowing assumes:
  1. VERIFIED code path, reachability SUSPECTED. `CreateSpace` inserts the space folder under a skills-folder id that
     can come from a process cache (`skill_space.go:103-110`), with no lock on that row and no existence check
     (`:294-297`). If U5 deletes the skills folder, the space folder and space row commit under a missing parent.
     Nothing in `DeleteFiles` (`file_delete.go:20-60`: only root refused, only dataset source skipped) or
     `handler/file.go`/`access.go` refuses the skills folder; whether its permissions allow the delete was not traced.
  2. VERIFIED. `CreateSpace`'s same-name purge (`skill_space.go:251-262` -> `SkillSpaceService.deleteFolderRecursive`,
     `:644-685`) is a second folder deleter: unlocked child listing, rows-only `DeleteByIDs`, no child re-check. If U8
     locks that folder, uploads and commits between the listing and the folder-row delete, the File is orphaned. It
     also deletes File rows without `release` (leak) and leaves the folder's commits stranded (D7c). Design §1 calls
     it "rows only, from `CreateSpace` rollback"; the call site is the pre-create purge.
  3. VERIFIED code path. DAO `addFileFromKB` (`dao/file.go:664-679`) and `DocumentService.addFileFromKB`
     (`document_upload.go:301-326`, missing from R11) insert under a dataset folder without a parent lock; the
     recursive delete does not skip dataset-sourced children (`file_delete.go:235-249`).
- None of these removes bytes a committed row names. They are orphan-row and leak classes, and pre-existing. R11
  calls them "orphaned, as today"; that understates (1) and (2), which need no prior misuse.
- EVIDENCE: as cited in each item; design.md:599-611, :881-884.
- SCOPE: either fold in (CreateSpace locks and requires the skills folder in its insert transaction; its purge goes
  through `DeleteFiles`/U5; both addFileFromKB writers lock and require the parent), or record (1)-(3) in the register
  and rewrite R11. Add `FileDAO.Create`, `DocumentService.addFileFromKB` and the corrected
  `SkillSpaceService.deleteFolderRecursive` label to §1.

### F6. Lock-wait timeout unnamed
- UNIT: U2/U4/U8 handlers, U1. VERDICT: **RESOLVED**. VERIFIED.
- REASON: Interleaving: a commit holds folder F across its Puts; a move into F waits past `innodb_lock_wait_timeout`
  and gets 1205. In MySQL's default configuration 1205 rolls back the statement only, not the transaction. The
  design's path (roll back, then `release` the copies, then `CodeConflict`) is correct provided the code rolls back
  the whole transaction explicitly, which GORM's `Transaction` does on any returned error. `release` keeps the object
  on 1205.
- EVIDENCE: design.md:485-490; `common/error_code.go:52`; `common/response.go:40-42`.
- SCOPE: X1's 1205 cell asserts no row of the failed transaction survives.

### F7. Delete releases a pair from an unlocked read
- UNIT: U5. VERDICT: **RESOLVED**. VERIFIED.
- REASON: Move first: `DeleteFiles` read X at `(F, k1)`; the move commits X at `(G, k2)`; U5's row transaction locks X,
  reads `(G, k2)`, deletes the row and releases `(G, k2)`; the move's own post-commit `release(F, k1)` handles the
  source. Delete first: the move's locking statement finds X gone and fails with nothing copied.
- EVIDENCE: design.md:612-614; D10 (:745); today `file_delete.go:21`.
- SCOPE: as designed.

### R2-1. Deadlock cycles missing from §3.5 (new in v2)
- UNIT: U4/U9, U2/U5, U2/U9. SEVERITY: Low (availability: the outcome is a 1213 with compensation, not a loss).
  VERDICT: FIX REQUIRED (small).
- REASON:
  - VERIFIED from the stated orders. **Dedup vs folder move.** The mover locks sources, parents, destination **and the
    root in one statement ordered by id** (design.md:398-399); the dedup locks the root **first**, then K and D (:455).
    If K or D sorts before the root id and is in the mover's set: mover holds K, waits on the root; dedup holds the
    root, waits on K. §3.5 "both take the tenant root row first. No cycle" (:484) is false, and DD3 expects a simple
    wait.
  - VERIFIED from the stated orders. **Commit admission vs folder-history delete.** O6 share-locks namers outside the
    commit's ancestry, one per old side, inside the loop. Commit C holds S on item I (folder G's history) and requests
    S on J; folder delete of G holds X on J and requests I. "Folder rows before item rows" (:474-476) gives no common
    order, because the two folders differ. SUSPECTED, not traced: further cells from gap locks of G's
    `DELETE ... WHERE commit_id / folder_id` against C's inserts.
  - VERIFIED from the code and stated orders; edge reach. **Commit vs `reparentAndDeleteFolder`.** A commit through a
    non-root P holds P and target X, then requests ancestor D; the dedup holds the root, K and D, and its
    `UPDATE ... WHERE parent_id = D` needs X. Reachable only when a LOCAL File sits under a duplicated non-root folder.
  - The dedup's failure state for 1213/1205 is not named: an aborted dedup transaction surfaces through `listFiles` /
    `InitDatasetDocs`.
- EVIDENCE: design.md:398-399, :452-455, :474-484, :784; `dao/file.go:514-519`.
- SCOPE: with a folder source, the mover takes the root row in its own first statement and then the rest in id order
  (or the dedup takes root, K and D in one id-ordered statement); correct §3.5 and DD3; add the commit-vs-history-delete
  and commit-vs-dedup cells (accepted as a 409 with compensation, pinned in X1); name "dedup-skipped on lock conflict"
  for U9.

### R2-2. The O6 locking read takes range locks on non-unique indexes (the author's gap-lock question)
- UNIT: U1/U2. SEVERITY: Low-Medium (availability regression). VERDICT: FIX at implementation. Schema VERIFIED; lock
  footprint by reading the InnoDB documentation, not run.
- REASON: Under REPEATABLE READ an equality locking read on a non-unique index takes next-key locks on every scanned
  record plus the gap after the last one, **whether or not a match is found**. For the admission as written:
  - Item clauses use the single-column `new_hash`/`old_hash` indexes: the S locks cover every item with that hash in
    **every** bucket (the bucket is filtered after the scan), plus the adjacent gaps. Another transaction that inserts
    an item whose hash falls in such a gap waits until the commit ends, which is after its Puts. Two commits that each
    hold a gap and then insert into the other's deadlock. In a small item table (the lab) the gaps span most of the
    hash space, so commits on unrelated tenants collide.
  - File clause: if the optimizer picks `parent_id`, the commit S-locks every File row of the old bucket folder and its
    gap until it ends. Uploads into that folder, moves into or out of it, and deletes in it then wait for the commit.
  - No S->X upgrade on the selected namer was found: targets are already X-locked, and historical items are only read.
- SCOPE: the binding fix is a MySQL pin of the generated SQL and its lock footprint (DryRun probe, plus an integration
  cell: two commits, absent hash, concurrent item inserts). One workable shape, not run: find the candidates with a
  plain read, then `SELECT ... WHERE id IN (...) FOR SHARE` by primary key and re-check the clause columns on the
  locked rows; if no candidate is found or none survives, drop the old side. This narrows the footprint but does not
  remove it: a purged candidate still yields a primary-key gap lock. Safety is unchanged. The cost is that a namer
  committed after the snapshot is missed and its old side dropped (history, never bytes).

## Verified clean
- `RemoveObj` is dataset-bucket only (Impact table); the r1 provenance gap is closed.
- `FileDAO.UpdateByID`, `Create`, `Delete`, `DeleteByIDs`: no caller removes folder-bucket bytes or names an existing
  folder-bucket object outside the protocol. The `parent_id` writers are the mover and `initSkillsFolder` (U9); the
  `location` writers are the mover and `updateSyncDocumentFile` (a sync-mapped File, non-LOCAL, design §3.1).
- O3/O5/O6 themselves: no interleaving found in which a committed File or item row names removed bytes.

## Tests touched
None. This is a design review; nothing was built or run.

## Remaining risk

| Risk | Class |
|---|---|
| R2-1 deadlock cells (dedup vs move, commit vs folder-history delete, commit vs dedup), answered by 1213 + compensation; DD3 expectation wrong | regression (locks new in v2) |
| R2-2 range/gap locks from the O6 admission: false conflicts and 1205/1213 for commits, folder-wide blocking via `parent_id` | regression |
| R13 upload holds the parent row across its Put: uploads serialise, 1205 under load | regression (accepted in the design) |
| F5 residual writers: CreateSpace insert and same-name purge, both addFileFromKB writers -> orphan rows, leaks, stranded history | pre-existing |
| D9 dedup re-parent of direct LOCAL children breaks A1 for those Files | pre-existing (deferred) |
| `Storage.Put`/`Copy` Serena sweep not re-run | pre-existing enumeration gap |
| Lock behaviour verified only by the 11 integration pins on lab MySQL, none run yet | design limit |

For the writers enumerated above, no interleaving was found in which a committed File or item row names removed
bytes, inside or outside the protocol.

## Verdict

**SHIP WITH FIXES.** Fold these in at implementation; no third design round:
1. Lock order for folder-source moves: the root row first in its own statement (or the dedup in the mover's id
   order); fix the §3.5 "no cycle" claims and DD3; add the commit-vs-history-delete and commit-vs-dedup cells to X1;
   name the dedup's conflict failure state.
2. O6 admission: pin the generated SQL and its lock footprint on MySQL; adopt a primary-key-narrowed shape (R2-2) or
   record the measured contention.
3. F5 residual writers: fold in the CreateSpace parent lock and route its purge through U5 (and lock the
   addFileFromKB parents), or move them to the register and rewrite R11. Correct the §1 label of
   `SkillSpaceService.deleteFolderRecursive`, and add `FileDAO.Create` and `DocumentService.addFileFromKB` to §1.
