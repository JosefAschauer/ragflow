# RC-153 items 1 and 3 enumeration: review round 1 (sol)

Reviewer: codex gpt-6.1-sol (profile: default), read-only sandbox. Every finding below was re-checked
against the code at HEAD `d6fb7d961` by the invoking reviewer agent. Notes added during that check are
marked "Verifier". Nothing was built or tested, no SQL was run, and the tree is unchanged
(`git status --short` matches the pre-run state).

Subject: `docs/develop/audits/rc153_items13_20261116/enumeration.md` (308 lines).

## Impact checked

CodeGraph is initialized. The CodeGraph CLI (`impact`, `callers`, `callees`, `node`) was used, and Serena
`find_referencing_symbols` was run on `storage.Storage.Remove`.

| Symbol | Tool | Callers / writers / readers found |
|---|---|---|
| `CreateCommit` | CG impact, callers, callees, node | handler → service; folder, workspace and dataset routes. Writes commit objects, File location and size, items and tree_state. |
| `MoveFiles` / `moveEntryRecursive` | CG impact, callees, node | file handler → service → recursive move. Creates dest folders, moves objects, updates parent and location, deletes source folders. The rename-only branch calls `renameLinkedDocuments`. |
| `UploadFile` | CG callers, node | handler → service. Writes the upload object and the LOCAL File location. |
| `lockedCommitFiles` | CG node | `authorizeCommitFiles`, `ensureFilesInFolder`. Locks File rows; `MoveFiles` takes no matching lock. |
| `initSkillsFolder` | CG node | `listFiles`. Re-parents children without relocating objects. |
| `reparentAndDeleteFolder` | CG callers, node | **Not in the enumeration**: `InitDatasetDocs`, `newAFileFromDataset` (`dao/file.go:514`, `:555`, `:614`). |
| DAO and service `addFileFromKB`, `DatasetDocumentFile`, `mapFile`/`planFiles`, `updateSyncDocumentFile` | CG callers, node | knowledgebase, import and sync File-location writers. |
| `Register`, admin `CreateUser` | CG callers | root folders with an empty location. |
| `Download`, `GetStorageAddress`, `GetDocumentStorageAddress`, `SourceBytes`, `newForkRunner`, `ResolveDocumentStorage`, `fetchTagSourceBytes`, skill `getFileContent` | CG node, callers | content readers R1-R6, as in the enumeration. |
| `GetCommitFileContent`, `computeLiveFileHash`, `GetUncommittedChanges`, `collectAllFilesRecursive` | CG node | R7, R8 and the changes scan. |
| `DiffCommits`, `GetCommitTree`, `buildHierarchicalTree`, `GetFileVersionHistory`, `ListCommitFiles`, `GetCommit`, `ListCommits` | CG callers, node | metadata only; no further blob reader. |
| `DeleteFiles`, `deleteSingleFile`, `removeFileObject`, `deleteFolderRecursive`, `removeFolderObjectsRecursive` | CG callers, node | file handler and `asyncDeleteSpace`. |
| `deleteExternalData`, `deleteDatabaseRows` (admin user delete) | CG, Serena | removes objects plus selected commit and item rows. |
| `RepairLinkedFiles` → `releaseOwnerGone` | CG callers, node | checks File sharing, not commit references. |
| `cleanupFileReferences` | CG node | `deleteDocumentFull`; LOCAL Files are only unlinked. |
| `RecordPageEdit`, `storePageContent`, `readPageContent` | CG callers | separate `.wiki_commits` store; excluding it is correct. |
| storage `Move`, `moveWithRollback` | CG node | copy, then remove the source; the rollback covers a failed source removal, not a later row-update failure. |

## Findings

### F1. UNIT: RC-153 items 1 and 3 (core claims)
- VERDICT: CONFIRMED.
- REASON: An ancestor commit writes `(commit folder, .objects/<sha>)` but sets the location of a descendant
  File whose live readers use `file.parent_id`. `MoveFiles` moves a directly committed File's
  content-addressed object without checking other Files or history that name it.
- EVIDENCE: `internal/service/file/file_commit.go:226`, `:248-268`; `internal/handler/file.go:543`;
  `internal/service/file/file_folder.go:805`; `internal/storage/storage_common.go:63`.
- SCOPE: none; keep both.

### F2. UNIT: §2.2 parent writers and the location-writer inventory
- VERDICT: WRONG (incomplete).
- REASON: Line 121 says no writer other than `MoveFiles` changes a File's `parent_id`. That is false:
  `reparentAndDeleteFolder` (`dao/file.go:514-524`) re-parents every child of a duplicate `.knowledgebase`
  folder (`InitDatasetDocs`, `:555`) or duplicate dataset entry (`newAFileFromDataset`, `:614`) without
  moving any object. Also missing from the location-writer list: the service `addFileFromKB`
  (`document_upload.go:301`) and the labdata `mapFile`/`DatasetDocumentFile` path (`columns.go:266`,
  `importer.go:746`).
- Verifier: the children there are knowledgebase Files. R2-R4 read those from `doc.kb_id`, so this
  re-parenting does not break content reads unless a LOCAL File sits under `.knowledgebase`. It is
  therefore an inventory gap, not a new item 1 instance. The false sentence at :121 must still be fixed,
  and D9 should name both dedup paths.
- SCOPE: §2.2 (:117-121), D9.

### F3. UNIT: M3 / L5 ("rename or same parent: none")
- VERDICT: WRONG as stated.
- REASON: A **folder** sent with `dest_file_id = its current parent` and a `new_name` does not take the
  rename-only branch (`file_folder.go:655-661`). It goes through `moveEntryRecursive`: `Query(newName, dest)`
  finds no folder, so `CreateFolder` (`:762`) makes a new id, every child is moved with M1, and the source
  row is deleted (`:780`). The folder loses its id (D5) and every root child's object goes through M1
  (item 3). This holds for files only when `needStorageMove` is false (`:784`).
- EVIDENCE: `file_folder.go:620-634` (`targetParentID == file.ParentID` passes the name check), `:655-661`,
  `:743-780`.
- SCOPE: M3, L5, S20, Q4. Add a shape.

### F4. UNIT: D1
- VERDICT: CONFIRMED.
- REASON: `removeFileObject` removes `(parent_id, location)` without counting other Files or commit items.
  Neither the single-file nor the folder delete removes commit rows.
- EVIDENCE: `file_delete.go:86-104`, `:235-253`; `file_commit.go:1509`.
- SCOPE: none.

### F5. UNIT: D2 / S17
- VERDICT: CONFIRMED, but the S17 example is wrong as written.
- REASON: User delete removes items by `file_id` for every deleted File (`user_delete.go:1140-1142`) and every
  commit authored by the user or on the user's folders (`:1018-1024`, `:1137`). An item from another
  author that names the deleted X itself is therefore deleted as well. The defect needs a **surviving**
  namer: an item for another File Y with the same hash in a commit that survives, on a folder that
  survives. S18 shows this when those ownership conditions hold. The repair path (`linked_file_repair.go:660`,
  `:677`) has the same gap.
- SCOPE: S17 wording, D2.

### F6. UNIT: D3
- VERDICT: CONFIRMED.
- REASON: A rename-only tree_state entry has no `hash` (`file_commit.go:317-321`). `GetUncommittedChanges`
  compares a non-empty live hash with `""` and reports `modify` on every scan (`:1318-1329`). A descendant
  with a plain location is read from the commit-folder bucket (`:1562`); a miss gives `""`, which is
  suppressed.
- SCOPE: S22d should also note that the stale pre-commit upload object (§2.2 :105-107) can supply the bytes
  that are read.

### F7. UNIT: D4 / S5
- VERDICT: CONFIRMED, with a condition.
- REASON: The scan is blind only when the new hash S2 is **absent** from F's bucket. If `(F, .objects/S2)`
  exists, for example from another File, the scan hashes it and can report correctly.
- SCOPE: qualify S5/D4 with "S2 not present in F".

### F8. UNIT: D5
- VERDICT: CONFIRMED.
- EVIDENCE: `file_folder.go:762`, `:780`; `handler/file_commit.go:137-147` (`folderAccessible` needs the row).
- SCOPE: also cover the F3 variant.

### F9. UNIT: D6
- VERDICT: CONFIRMED.
- REASON: Children move one at a time and the first error returns. The outer loop over multiple
  unrelated sources (`file_folder.go:655-661`) has the same no-rollback partial outcome.
- SCOPE: D6, plus the new shape in F15.

### F10. UNIT: D7
- VERDICT: UNVERIFIABLE as a blanket defect. Orphan accumulation is CONFIRMED.
- REASON: Whether history-named objects are a "leak" depends on Q2, which is still open. Three different
  mechanisms are mixed together: (a) objects kept because history names them, which is policy; (b) unnamed
  pre-commit upload objects and RC-163 rollback objects, which are real orphans; (c) objects and history
  stranded after a folder delete or move, which are real and unreachable.
- EVIDENCE: `file_commit.go:226-253`; `file_delete.go:227-249`; `handler/file_commit.go:139`.
- SCOPE: split D7 and align it with Q2 and Q6.

### F11. UNIT: D8
- VERDICT: CONFIRMED.
- REASON: `Move` succeeds (the source is removed), then `UpdateByID` fails, and nothing restores the object
  or the row. The storage-level rollback in `moveWithRollback` does not cover this.
- EVIDENCE: `file_folder.go:805-819`; `storage_common.go:63-79`.
- SCOPE: none; optionally distinguish it from the storage rollback.

### F12. UNIT: D9
- VERDICT: CONFIRMED for direct non-folder children that have content.
- REASON: A child folder that is re-parented keeps its own id as bucket, so its descendants are unaffected.
  Only direct File children of the duplicate lose their object address. The DAO dedup path (F2) is
  missing.
- EVIDENCE: `file_folder.go:221-230`; `dao/file.go:514-524`.
- SCOPE: qualify D9 and add the DAO path.

### F13. UNIT: §1 live-data inference / Q7
- VERDICT: UNVERIFIABLE; the inference is unsupported.
- REASON: Line 71 says "neither database holds a row these defects have touched yet". Zero File rows with
  an `.objects/` location does not exclude earlier moves (M1 rewrites location to a plain name,
  `file_folder.go:809-810`) or deletes, and R7 reads history from items, independently of the File
  location (`file_commit.go:1495-1509`).
- Verifier: the lab claim holds, because the lab has 0 `file_commit` rows. Production has 4 commit rows
  and 4 `add` items. Whether their objects still exist was not checked.
- SCOPE: drop the "untouched" conclusion for production. Q7 should require a reference-to-object check of
  those 4 items (object exists at `(kb1, .objects/<new_hash>)`?) before deciding the repair scope.

### F14. UNIT: Q1-Q8
- Q1: VERDICT CONFIRMED but incomplete. Recording a bucket on the live File does not address
  **historical** versions after moves or nested commits. The question must cover the stored address of
  each item and tree_state entry as well (`file_commit.go:244-268`, `:1502-1509`). SCOPE: Q1 and the
  "namer" definition.
- Q2: VERDICT CONFIRMED. The rule must reach every remover: M1, M4/M5, M7, M12, folder delete and dedup.
  SCOPE: Q2.
- Q3: VERDICT WRONG as an either/or. The code already re-keys into the destination
  (`file_folder.go:795-810`). The open questions are the source object's lifetime and how history
  references stay resolvable. These are independent of the destination addressing. SCOPE: reframe Q3.
- Q4: VERDICT CONFIRMED. Include the explicit-destination folder rename (F3). SCOPE: Q4.
- Q5: VERDICT CONFIRMED. Also decide what happens when a commit lands while the linked document is being
  parsed (`forkrun/store.go:120-124`, `document_crud.go:43-47`). SCOPE: Q5.
- Q6: VERDICT CONFIRMED. Separate unnamed and rollback objects from history-retained ones. SCOPE: Q6, D7.
- Q7: see F13.
- Q8: VERDICT CONFIRMED as an evidence gap. Checking the fork's move and delete paths is required before
  any parity claim. The vendored `file_commit_service.py` establishes only the commit layout. SCOPE: Q8.
- **Missing question (VERDICT CONFIRMED):** coordination between a commit and a concurrent move or delete,
  and recovery after a partial storage/DB failure. RC-158 serialises commit against commit only.
  `MoveFiles` reads File rows without locks (`file_folder.go:539`) and runs its storage move outside any
  transaction (`:805-819`), while `CreateCommit` locks rows inside its transaction (`file_commit.go:183-187`,
  `:579-585`). SCOPE: add a Q9.

### F15. UNIT: §5 missing input shapes
- VERDICT: CONFIRMED omissions.

| Missing shape | Consequence | Evidence | Status |
|---|---|---|---|
| Commit concurrent with a move of the same File | The move reads the old location, copies the old upload bytes, and its `UpdateByID` overwrites the committed `.objects/` location after the commit returns. S25 covers commit against commit only. | `file_folder.go:539`, `:805-818`; `file_commit.go:226-251`, `:579-585` | SUSPECTED (by reading, race not run) |
| Several unrelated sources in one move; a later one fails | The earlier sources stay moved while the request reports failure | `file_folder.go:655-661` | VERIFIED |
| Folder renamed with an explicit destination equal to its parent | New folder id, children go through M1 (F3) | `file_folder.go:655-677`, `:743-780` | VERIFIED |
| Empty `add`/`modify` content | An empty object is stored, and `Download` treats a zero-length blob as a failure even in S1's correct bucket. Verifier: an empty upload behaves the same, so this is not commit-specific. | `entity/file_commit.go:90` (`omitempty`); `file_commit.go:220-226`; `handler/file.go:547-565` | VERIFIED, Low |
| Storage not initialised | `Put` is skipped (`if storageImpl != nil`), yet location, item and tree_state rows are committed | `file_commit.go:225-229`, `:248-268` | VERIFIED, Low |

- REASON: the omitted shapes listed in the table above.
- EVIDENCE: the file:line cited in each row.
- SCOPE: §5, W1 (the conditional `Put`), and Q9. Linked dataset documents, the tenant root and skill
  readers are already covered. A small precision fix: G5 rejects the `skill_space` source type, so S-rows
  about skill Files apply to LOCAL Files under a skills folder only.

## Overall verdict

**ACCEPT WITH FIXES.** The items 1 and 3 analysis and D1, D3-D6 and D8 stand. Required before the design:
- F2: correct :121 and add `reparentAndDeleteFolder`.
- F3: the M3/L5 folder-rename path.
- F5: the S17 example.
- F7: the S5 condition.
- F10: split D7.
- F13: the production inference.
- F14: reframe Q1 and Q3, and add Q9 on coordination and recovery.
- F15: add the missing shapes.
