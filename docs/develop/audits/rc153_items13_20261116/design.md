# RC-153 unit 3: design v2 (items 1 and 3, RC-163, RC-164)

Date: 2026-11-16. Tree: `spike/go-qdrant-rc1`, read at `de6168495` (line numbers are that tree's). The branch moved
to `4ff940c11` while this was written; `git diff --stat de6168495 4ff940c11 -- internal/` is empty (**ran**), so the
line references hold.
Status: design only, no code. For review before any implementation brief.

Inputs: `enumeration.md` r2 (writers W/L, readers R1-R8, movers M1-M12, shapes S1-S30, defects D1-D9, questions
Q1-Q9), `enumeration_review_r1_sol.md`, register entries RC-153, RC-158, RC-163, RC-164 (with fork parity) and RC-146
(invariant I1), and the unit 1 design (`audits/rc153_commit_authz_20261116/design.md`, guard G0-G6).

Every claim is **by reading** unless it says **ran**. Nothing was built or tested for this design.

Binding input: operator decision Q1 (2026-11-16), **one bucket rule: the File's parent folder**.

## 0.1 Changes in v2 (astra review r1, `design_review_r1_astra.md`, `ef3d5c2a2`, verdict REJECT)

Each finding was checked against the code before it was applied. All seven hold; none is disputed.

| Finding | Checked at | Resolution in v2 |
|---|---|---|
| F1 old-side admission not serialised against `release` | `file_commit.go:383, :402, :591-647` (lock set: commit folder, targets, current ancestors); the checker reads plainly before the loop (`:444-453`), which fixes the snapshot | The commit admits an old side with a **locking read** (`FOR SHARE`) on the File and item rows that name it. No bucket row is involved, so an absent folder row needs no special case (Q2, §3.2 O6, §4 step 7) |
| F2 user delete and repair release before their rows go | `user_delete.go:151-167` (objects, then the retried row transaction); `linked_file_repair.go:660-687` (`Remove`, then the row delete) | U6: rows first, then `release`. The predicate loses its `excluding` argument everywhere (§3.2 O2, §6 U6) |
| F3 upload outside the lock protocol | `file_upload.go:129-134` (unlocked key choice), `:149` (Put), `:166-172` (row insert, unconditional `Remove`) | New unit U8: upload chooses its key, puts and inserts under the parent folder's lock; its rollback is `release` (§3.2, §6 U8) |
| F4 dedup writers break the cycle invariant | `file_folder.go:221-231`; `dao/file.go:514-524`, callers `:550-557`, `:608-616` | **In scope (coordinator decision).** New unit U9: both writers take the tenant-root lock and re-read placement. The object-move part of D9 stays deferred (§5) |
| F5 folder delete admits children after the drain | `file_delete.go:143-163, :203-254` | **In scope (coordinator decision).** U5 re-checks for children under the folder lock; creators lock the parent row (U8). §3.5 has a delete row and the delete cells of the deadlock analysis |
| F6 lock-wait timeout unnamed | `common/error_code.go:52`; `common/response.go:40-42` (the code travels with HTTP 200) | MySQL 1205 is mapped with 1213 to `CodeConflict` (§3.5) |
| F7 delete releases a pair from an unlocked read | `file_delete.go:21` | U5's row transaction returns the `(parent_id, location)` it deleted; `release` uses that pair (§6 U5) |

Coordinator decisions recorded for §10: O1 deferred, O2 in, O3 yes, O4 yes.

Pins added for the review's list: L6, L7, C15, D10, D11, D12, UD6, UD7, UP1-UP4, DD1-DD3, X1 (§7).

## 0. Summary

- **Addressing.** A commit writes each object to `(file.parent_id, ".objects/<sha256>")`, the address every live reader
  already uses. Each commit item records the bucket of the hash it names, so a history read never derives a bucket.
- **Lifetime.** An object in a folder bucket is removed only by one function, `release`, and only when no File row
  and no commit item names it. History keeps objects alive; deleting history releases them.
- **Move.** A non-folder File moves by copy, row update, then conditional release of the source. A folder moves by
  re-parenting its row: with bucket = parent, no object of its subtree has to move, and the folder keeps its id.
- **Delete.** Rows first, then release, on every path including user delete and the repair. A deleted folder takes
  its own commit history with it.
- **Creators.** Commit, move and upload all choose keys and write under the parent folder's row lock.
- **Stored format.** Two nullable columns on `file_commit_item` and one new key in `tree_state` entries. No existing
  row is rewritten. Old-layout rows (lab e2e residue only) are deleted at deploy, not migrated (§3.4).

## 1. Impact checked

CodeGraph CLI, run in `/home/jo/rf/ragflow_go` (**ran**). Serena `find_referencing_symbols` was run on the three
storage interface methods the removers call, which closes the gap the enumeration recorded.

| Symbol to change | Command (ran) | Callers found |
|---|---|---|
| `FileCommitService.CreateCommit` (`file_commit.go:139`) | `callers --file` | handler `fileCommitService.CreateCommit` (`handler/file_commit.go:35`, called at `:195`); 12 service tests in `file_commit_delete_test.go`, `file_commit_authorization_test.go`, `file_commit_guard_test.go`, and the test helper `commit` (`file_commit_guard_test.go:150`) |
| `authorizeCommitFiles` (`:371`) | `callers` | `CreateCommit` (`:187`); test helper `authorize` (`file_commit_guard_test.go:724`) |
| `checkCommitRenames` (`:463`) | `callers` | `authorizeCommitFiles` (`:454`) only |
| `ensureFilesInFolder` (`:591`) | `callers` | `authorizeCommitFiles` (`:436`) only |
| `lockedCommitFiles` (`:579`) | `callers` | `authorizeCommitFiles` (`:402`), `ensureFilesInFolder` (`:624`) |
| `fileTreeContains` (`:98`) | `callers` | `CreateCommit` (`:290`) only; it loses that caller in U2 and is deleted |
| `GetCommitFileContent` (`:1480`) | `callers --file` | handler (`handler/file_commit.go:43`, called at `:645`) |
| `computeLiveFileHash` (`:1552`) | `callers`, `impact` | `GetUncommittedChanges` (`:1318`) only; 3 symbols affected |
| `GetUncommittedChanges` (`:1289`) | `callers --file` | handler (`handler/file_commit.go:41`, called at `:546`) |
| `GetLatestByFolderID` (`dao/file_commit.go:68`) | `callers` | `CreateCommit` (`:153`), `GetUncommittedChanges` (`:1291`); not changed, read for the RC-158 boundary |
| `GetByCommitIDAndFileID` (`dao/file_commit.go:189`) | `callers` | `GetCommitFileContent` (`:1486`) only |
| `MoveFiles` (`file_folder.go:534`) | `callers --file` | handler (`handler/file.go:464`, route `router.go:470`); 16 tests in `file_folder_test.go`, 1 in `file_browse_permission_test.go` |
| `moveEntryRecursive` (`:737`) | `callers`, `impact` | `MoveFiles` (`:658`), itself (`:774`), `TestMoveEntryRecursiveRenameUpdatesAllLinkedDocuments`; 21 symbols affected, all tests but `MoveFiles` |
| `renameLinkedDocuments` (`:719`) | `callers` | `MoveFiles` (`:674`), `moveEntryRecursive` (`:825`), `TestRenameLinkedDocumentsLookupErrorPropagates`. U4 passes it the transaction |
| `FileHandler.MoveFiles` (`handler/file.go:416`) | `callers --file` | route `POST /files/move` (`router.go:470`). Gains the conflict mapping |
| `FileCommitHandler.CreateCommit` (`handler/file_commit.go:170`) | `callers --file` | routes `router.go:485, :498, :512`; test routers `file_commit_test.go:202, :228, :875`. Gains one sentinel and the conflict mapping |
| `moveWithRollback` (`storage_common.go:63`) | `callers` | `Move` of `memory.go:282`, `s3base.go:354`, `minio.go:495`; 5 tests in `storage_common_test.go`. Removed with `Storage.Move` (§3.3) |
| `GetDocumentStorageAddress` (R3), `ResolveDocumentStorage` (R4) | `callers` | as enumeration §1, plus tests. **Not changed**; pinned by C2b |
| `DeleteFiles` (`file_delete.go:20`) | `callers --file` | handler (`handler/file.go:386`, route `router.go:469`); `SkillSpaceService.asyncDeleteSpace` (`skill_space.go:575, :580`); 5 tests (4 in `document/document_test.go`, 1 in `file_delete_test.go`) |
| `deleteSingleFile` (`:64`) | `callers` | `DeleteFiles` (`:55`) |
| `deleteFolderRecursive` (`:143`) | `callers` | `DeleteFiles` (`:52`); 3 tests in `file_delete_test.go`. (`SkillSpaceService.deleteFolderRecursive`, `skill_space.go:644`, is another function and a second **folder deleter**: the same-name purge `CreateSpace` runs before it creates a space (`:251-262`), rows only, no child re-check, no release. Corrected label, review r2 F5; implementation: the purge goes through `DeleteFiles` as the folder's creator and the function is deleted) |
| `removeFileObject` (`:86`) | `callers`, `impact` | `deleteSingleFile` (`:80`), `removeFolderObjectsRecursive` (`:214`); 5 symbols |
| `removeFolderObjectsRecursive` (`:203`) | `callers` | `deleteFolderRecursive` (`:160`), itself |
| `deleteSingleFileRecords`, `deleteFolderRecordsRecursive` | `callers` | `deleteSingleFile` (`:83`), `deleteFolderRecordsRecursive` (`:245`, `:242`), `deleteFolderRecursive` (`:163`) |
| `userDeletionData.deleteExternalData` (`admin/user_delete.go:361`) | `callers` | `deleteUserData` (`:151`) |
| `releaseOwnerGone` (`linked_file_repair.go:651`) | `callers` | `applyRepairEntry` (`:587`), from `applyLinkedFileRepair` (`:317`) |
| `initSkillsFolder`, `reparentAndDeleteFolder` | `callers` | `listFiles` (`file_folder.go:87`); `InitDatasetDocs` (`dao/file.go:555`), `newAFileFromDataset` (`:614`). Changed in U9 (root lock); their object moves stay deferred (§5) |
| `FileService.UploadFile` (`file_upload.go:28`) | `callers --file` | handler (`handler/file.go:294`, route `router.go:467`); 2 tests. Changed in U8 |
| `FileDAO.CreateFolder` (`dao/file.go:409`) | `callers --file` | service `CreateFolder` (`file_folder.go:512`), `createFolderRecursive` (`:426`), `moveEntryRecursive` (`:762`, removed by U4). U8 adds the parent lock at the two remaining callers |
| `FileDAO.Insert` (`dao/file.go:428`) | `callers --file` | `UploadFile` (`:167`), `initSkillsFolder` (`:248`, the skills folder under the root) |
| `FileDAO.Create` (`dao/file.go:326`) | `callers` (review r2) | `SkillSpaceService.CreateSpace` (`skill_space.go:297`, the space folder under a skills-folder id that may come from a cache), `getSkillsFolderID` (`:162`), `DocumentService.addFileFromKB` (`document_upload.go:326`), `newAFileFromKB` (`:292`). In the implementation `CreateSpace` and `addFileFromKB` take the parent lock (fold-in 3) |
| `DocumentService.addFileFromKB` (`document_upload.go:301`) | `callers` (review r2) | `UploadLocalDocuments` (`:112`), `copyDocumentToDataset` (`:184`), `UploadEmptyDocument` (`:235`), `:402`, `insertSyncDocument` (`sync_document.go:170`), `updateSyncDocumentFile` (`:456`); every caller rolls the document back on an error. Missing from v2 §1; takes the parent lock in the implementation, as `FileDAO.addFileFromKB` (`dao/file.go:642`, from `InitDatasetDocs`) does |

Metadata readers `DiffCommits`, `GetCommitTree`, `buildHierarchicalTree`, `GetFileVersionHistory` were checked
(`callers`: handler only, and `GetCommitTree` for `buildHierarchicalTree`). They read no object and are not changed.

Serena (**ran**), production references only:

| Method | References outside `internal/storage` and tests |
|---|---|
| `Storage.Remove` | `file_delete.go:98` (M4), `admin/user_delete.go:505` (M7), `linked_file_repair.go:676` (M12), `file_upload.go:171` (M9): **folder buckets**. `admin/user_delete.go:422`, `dataset/crud.go:559`, `document.go:345` (`removeObjectBestEffort`; its 7 call sites all pass a dataset id), `document_parse.go:956`, `sync_document.go:109`, `forkrun/purge.go:112`: dataset buckets. `chat_session.go:468`, `chunk.go:2031, :2063`: not File objects. `fork_document.go:110` (`RemoveObj`): passed to the `forkindex` gateway (`forkrun/enrich.go:292`, `abstain.go:57, :73`, `sidecar.go:526`, `visualgraph.go:201`); **the bucket it is called with was not traced** |
| `Storage.Move` | `file_folder.go:805` only. After U4 it has no production caller (§3.3) |
| `Storage.RemoveEmptyBucket` | `file_delete.go:227`, `admin/user_delete.go:527`, `linked_file_repair.go:693` |

`Storage.RemoveBucket` (literal sweep, ran): `admin/user_delete.go:438, :452` and `dataset/crud.go:572`, all dataset or
downloads buckets. No Go path removes a whole folder bucket; the fork does (§8).

Gaps: `RemoveObj`'s bucket (above; closed by review r2: dataset buckets only). `Storage.Copy` and `Storage.Put`
references were not re-run for v2; the enumeration's sweep found `.objects/` at exactly two Go sites
(`file_commit.go:223`, `:1502`).

Implementation sweep (2026-11-16, **ran**, `gopls references` in the worktree `ragflow_go-rc153u3` at `spike/go-qdrant-rc1`
`a6bfc1d66`; Serena's Go backend is gopls, the Serena MCP tool itself was not available to the implementer). Production
references outside `internal/storage` and tests, with the bucket each passes:
- `Storage.Put`: `file_commit.go:226` (commit, folder bucket: U2), `file_upload.go:149` (upload, folder bucket: U8),
  `file_commit.go:792` (`RecordPageEdit`, `.wiki_commits`), `file_upload.go:320` (`UploadInfos`, `<user>-downloads`),
  `document_upload.go:95, :388` and `sync_document.go:113` (dataset `kb.ID`), `chunk.go:1969, :1998, :2027` (chunk
  images, dataset bucket), `image_uploader.go:40` (dataset), `forkrun/store.go:83` (fork gateway, dataset),
  `docs_generator.go:382` (`<tenant>-downloads`), `universe_a_wrappers.go:917` and `code_exec.go:303` (sandbox artifact
  bucket). A literal sweep for narrow interfaces adds `forkquery/labdata/importer.go:1049` (`im.objects.Put` with the
  bucket of an export entry: the offline lab-data importer, not a request path; it can write a folder bucket only when
  importing one, outside the lock protocol by design of that tool).
- `Storage.Copy`: `document_upload.go:165` (`copyDocumentToDataset`: reads a dataset bucket, writes `kb.ID`),
  `linked_file_repair.go:751` (RC-146 repair: writes the pair's dataset bucket). Neither writes a folder bucket.
- `Storage.Move`: `file_folder.go:805` only (removed in U4 with the interface method).
- `Storage.Remove`: as the v2 table above.
No folder-bucket creator outside the lock protocol was found on a request path.

## 2. Decisions Q1-Q9

### Q1. Addressing, live and historical

**Decision.**
- Live: the commit writer puts to `(file.parent_id, ".objects/<sha256>")`, with `parent_id` taken from the row the
  guard has locked. `File.location` stays `.objects/<sha256>`. R1-R6 need no change.
- Historical: the address is recorded **per version, on the item**: two nullable columns `new_bucket` and `old_bucket`
  on `file_commit_item`, the buckets of `new_hash` and `old_hash`. Each `tree_state` entry gains a `bucket` key, the
  bucket of its `hash`; its only use is to carry the old side into the next `modify` or `delete` item of that File.
- R7 reads `(item.new_bucket, ".objects/"+new_hash)`, or the old pair for an item without a new hash. R8 reads
  `(file.parent_id, file.location)`.
- An object never moves once written. A later move copies the bytes for the live File (Q3); the item keeps naming the
  original, which stays (Q2). So a history read survives moves, nested commit folders and a deleted File.

**Reason.**
- A bucket per commit is not enough. After an in-tree move and a later `modify`, one item's old and new hash sit in
  different buckets, and a `delete` item reads the old hash (`file_commit.go:1495-1500`).
- The item is the durable record: it is indexed by hash (`entity/file_commit.go:54-55`), so the lifetime predicate
  (Q2) is a plain indexed query. `tree_state` is a JSON blob, it is lost by RC-158 and reset by an unmarshal failure
  (`:158-161`); nothing that decides whether bytes survive may rest on it.

**Rejected.**
- *Commit-folder bucket with the bucket recorded on the File.* Contradicts the operator rule, needs a new File
  column and a change in six readers.
- *Reuse `tree_state.parent_id` as the bucket.* It is the File's placement, and the backfill at `:196-206` writes the
  **current** parent into entries that lack one, which is not where an old object was written. That block is left as
  it is; `bucket` is never backfilled.
- *Derive the history bucket at read time* (commit folder, or the File's current parent). Wrong after any move.
- *Read history from `tree_state` only* (upstream PR #20966's direction). See the conflict note in §9 (R1).

### Q2. Who counts as a namer

**Decision.** History retains. The namers of `(bucket, key)` are:
1. a File row with `parent_id = bucket AND location = key`;
2. a commit item with `new_bucket = bucket AND new_hash = h`, or `old_bucket = bucket AND old_hash = h`, where
   `key = ".objects/" + h`.

A `tree_state` entry is not a namer of its own. Every entry with a hash was written together with an item naming the
same `(bucket, hash)` (`:231-269`), and R7 can read a version only through its item.

One path breaks "entry implies item": user delete. It removes items by `file_id` (`user_delete.go:1140-1142`) and
whole commits by `author_id` (`:1018-1024`), while later commits of other authors on the same folder carry the
entries forward. Two consequences, both handled:
- The stale entries are display metadata; no reader dereferences them (`buildHierarchicalTree` prints hash and
  location only, `:1455-1465`).
- A later `modify` or `delete` would copy such an entry into a new item's old side and so name an object user delete
  has already released. Therefore **the commit writer admits an old side only when a File or a surviving item still
  names it**. Otherwise the item has no old side: that version's history was erased with its commit. Pin C14.

**The admission is a locking read (review F1).** The old bucket is outside the commit's lock set whenever the File
has moved to a non-ancestor, and always for a tombstone of a gone File; its folder row may no longer exist; and the
commit's snapshot is fixed before the loop by the checker's plain reads. So the admission does not use the bucket row
or the snapshot at all:
- It selects the namer rows `FOR SHARE`: File rows with `(parent_id, location)` and item rows with the new or old
  pair. A locking read returns the latest committed rows, whatever the transaction's snapshot (INFERRED from InnoDB's
  documented behaviour; pin L6 runs it with a snapshot taken first).
- A namer found is held until the commit ends. Whoever wants to delete or re-point that row waits, and by the
  rows-first order (O5) its `release` runs only after the commit's new item is visible, and keeps the object.
- No namer found: the old side is dropped. A deleter that got there first has won; its `release` may remove the
  object, and nothing names it.

**Rejected for F1.** *Lock the old bucket's folder row.* The row can be absent, and a row lock does not refresh a
snapshot. *Record the old side unconditionally and let R7 fail.* A committed row would name bytes that are gone.

**Reason.** A version history that loses content when its File is moved or deleted is not a history. The rule is
symmetric: the last namer going is the only event that removes bytes.

**Rejected.** *Best-effort history* (only File rows count): keeps M1 and M4 destroying history (S7, S13, S14) and
leaves R7 failing for every commit naming a moved hash.

### Q3. When may a move remove the source object

**Decision.** After the row update has committed, and only if `release` finds no namer (§3.2). For commit-written
content the File's own item names the source, so a move is in effect a copy; for a plain upload the source goes.

**Rejected.** *Keep `.objects/<sha>` as the destination key.* It would make the mover a second creator of shared
content-addressed keys, would need the destination folder's lock for the Put/Remove race of Q9, and changes nothing
for history, which names the source bucket either way. The destination keeps today's fresh plain key
(`file_folder.go:795-798`).

### Q4. Folder move, and folder rename with an explicit destination

**Decision: a folder keeps its id.** A folder move is one row update (`parent_id`, and `name` when given). No object
moves: every child's bucket is its own parent's id, which does not change.

**Reason.**
- It closes D5 (history orphaned), S9, S20 and S26, and the folder half of D6: there is nothing left to fail
  part-way.
- The re-create branch has no reachable purpose. Its only extra behaviour is merging into a same-named folder at the
  destination (`:750-758`), but `MoveFiles` refuses any same-named entry there before it starts (`:624-653`,
  `NameExists` is case-insensitive over all entries, `dao/file.go:468-477`), and a nested child moves into a folder
  just created empty. The branch is reachable only through a race between that check and `Query` (`:745`).
- Re-creating also changes the folder's creator to the mover and drops its permission grants (`CreateFolder`,
  `dao/file.go:409-425`); re-parenting keeps both.

**Rejected.** *Defer D5 and keep re-creating.* Then every child still goes through the per-File mover, a folder move
copies each committed object into a new bucket while history pins the old one, and the moved folder's own commit
rows stay unreachable (`folderAccessible` needs the row, `handler/file_commit.go:137-147`).

**New hazard of re-parenting, and its rule.** Two crossing folder moves (A into B's subtree while B moves into A's
subtree) each pass the cycle check on the state they read and together make a `parent_id` cycle. Re-creating cannot
do that with existing rows. A cycle feeds every unbounded walk of the RC-157 class. So **folder re-parents are
serialised per tenant**: a request with a folder source also locks the tenant's root folder row (`parent_id = id`,
`dao/file.go:212-214`) and repeats the cycle check on the transaction after taking the lock. A request with only
non-folder sources does not take it. Pins M15 and M16.

**Every writer of a folder's `parent_id` takes that lock (review F4, coordinator decision: in scope).** Besides the
mover there are two, the dedup writers `initSkillsFolder` (`file_folder.go:221-231`) and `reparentAndDeleteFolder`
(`dao/file.go:514-524`). Unlocked, they can close a cycle: with duplicates K (kept) and D under one parent and C
under D, a move puts K under C, then the dedup sets `C.parent_id = K`. In U9 each runs in a transaction that locks
the tenant root row first and then **re-reads the duplicate set**: the kept folder and the duplicate must both still
have the parent the dedup was started for. Two siblings cannot be inside one another, so re-parenting the duplicate's
children to the kept sibling cannot close a cycle; and no folder move can change either placement while the root
lock is held. If the re-read finds fewer than two, the dedup does nothing. Pins DD1-DD3.

Open point for review: whether any consumer depends on a moved folder getting a new id (skill-space folders are the
candidate; §9 risk R3).

### Q5. Linked datasets

**Decision: deferred to its own unit, with RC-159. Operator decision needed.** Not an addressing or lifetime defect.
- After this unit a linked document reads the committed bytes through R3/R4, which already use the File's
  `(parent_id, location)`. Its `size` stays stale and it is not re-parsed, as today.
- A commit landing while the document is being parsed switches the source under the run. That is pre-existing and
  independent of where the object lives.
- This unit adds no new hazard to it: the commit does **not** release the object it supersedes (the pre-commit upload
  object, D7b). That release is exactly the event Q5 has to order against a running parse, so it is decided there.
- Move does release its source, as it does today. U4 therefore takes the fork-run guard that delete already takes
  (`forkrun.GuardDocumentsByID`, `file_delete.go:69-78`) before the copy; see §3.3.

**Rejected.** *Refuse commits on linked Files in this unit.* A new refusal on a user-visible route without an operator
decision; RC-159 raises the same question for rename.

### Q6. Garbage collection

Three classes, three answers:

| Class | Answer |
|---|---|
| Objects kept because history names them (D7a) | Policy, not a leak (Q2). Released when the naming history is deleted: folder delete (U5), user delete (U6) |
| Unnamed objects (D7b) | Commit rollback objects: released by the commit's own compensation (U2). Superseded pre-commit upload objects: deferred with Q5. Leftovers of a process death between a storage call and its row commit: deferred to a GC unit |
| Stranded by folder delete or move (D7c) | Folder delete: closed in U5 (the folder's commits go, their objects are released). Folder move: closed by Q4 |

**Deferred GC unit, with reason.** A sweep must list buckets (production runs one physical bucket with 1,093,407
keys, RC-164) and must not race an in-flight Put, so it needs its own design. Every orphan this unit can leave is
unnamed bytes: storage cost, never a wrong or failed read.

**Rejected.** *Reference counts on objects.* A counter is a second source of truth beside the rows that name the
object, and every path that fails between the two leaves it wrong. The predicate reads the rows themselves.

### Q7. Repair scope

**None.** Production holds 0 `.objects` keys and 0 file-commit rows (RC-164, scan by the ragflow_p1 session). The lab
holds no commit rows except e2e residue: `rc153u1_live_e2e.sh` deletes its folder through `DELETE /files` (`:62`),
which leaves the commit rows behind (D7c). Those rows are deleted at deploy (§3.4). No read-time fallback exists for
old-layout rows.

**Rejected.** *Backfill `new_bucket = commit.folder_id` on old rows.* It is exact for the old writer, but it would
keep the lab's test residue alive as the only rows of that shape and need a migration step that production never
runs.

### Q8. Production parity

Answered in RC-164 ("Fork parity"): the fork has the same shapes, and its folder delete is worse. The fork change
list is §8.

**Rejected.** *Fix the lab only and leave the fork until it uses file commits.* The fork's move, delete and
folder-delete defects (item 3, D1, D8, the prefix wipe) do not need a commit to lose a shared or re-parented object,
and its commit API is live.

### Q9. Coordination and recovery

**Decision.**
- **Serialisation point for new bytes: the bucket's folder row.** Every creator of an object in a folder bucket
  (commit, move destination, upload) and every `release` holds `FOR UPDATE` on the `file` row whose id is the bucket,
  from before its check until its row changes commit. The commit already does: it locks the commit folder (`:383`)
  and every ancestor of every target up to it (`ensureFilesInFolder`, `:605-640`), which includes each target's
  parent. The mover locks its destination (U4). **Upload did not; it joins in U8 (review F3).**
- **Serialisation point for existing bytes named again: the namer rows.** The one path that names an existing object
  in a bucket it has not locked is the commit's old side; it uses the locking read of Q2.
- **Rows before bytes, on every remover.** A path deletes or re-points its naming rows in a committed transaction
  first and calls `release` afterwards, for the pair that transaction actually removed (review F2, F7).
- **Admission into a folder.** Whoever inserts or re-parents a row under a folder locks that folder's row and
  requires it to exist, in the writing transaction; folder delete re-checks for children under the same lock
  (review F5).
- **Move against commit (S29).** The mover locks the source File rows and uses the locked row's `location` and
  `parent_id`, not the unlocked read at `file_folder.go:539`.
- **Recovery.** Every multi-step path is ordered so that a failure at any step leaves bytes in place: new bytes are
  written first, rows change in one transaction, old bytes are released last. A failed transaction is compensated by
  releasing what it wrote.
- **RC-158 boundary.** This unit does not fix RC-158 (the latest commit is read before the transaction, `:153`).
  Nothing here depends on that read being outside: lifetime rests on items, and a stale tree can only make an item's
  old side absent or older, never wrong. RC-158's fix (read under the folder lock) can land before or after.

Details: §3.5.

**Rejected.** *A lock table or advisory lock per bucket.* The folder row already exists, is already locked by the
commit, and dies with the folder.

## 3. Rules

### 3.1 Bucket and addressing rule

- **A1.** The content of a LOCAL non-folder File with a non-empty `location` is the object
  `(file.parent_id, file.location)`.
- **A2.** `.objects/<h>` in bucket B holds exactly the bytes whose sha256 is `h`. Only the commit writer creates keys
  containing `/`.
  - Upload conforms: `parseFilePath` splits on `/` (`file_upload.go:93, :253`) and the key is built from the last
    segment with `utility.StorageObjectName` (`:122-131`).
  - **The mover does not conform today.** It uses the File's name as the destination key (`file_folder.go:795`). Move
    refuses `/` in a `new_name` (`:611-613`), but a commit rename accepts any name: `ValidateNameRunes` checks only
    emptiness and length (`common/name_limit.go:46-55`; unit 1 §3.5, O8). A File named `.objects/<h>` would be copied
    onto that key in the destination, and a later commit of content `h` there would overwrite its bytes.
  - **Rule for U4: one key function for upload and move.** The mover builds the destination key from the last
    `/`-segment of the name with `utility.StorageObjectName` and its `attempt` argument, in place of the `_` loop.
    The File id is the key when that segment is empty. Pin M17.
- **A3.** A commit item written from this unit on carries the bucket of each hash it names. An item whose hash has no
  bucket has no readable content: R7 answers "content address not recorded" and reads nothing.

Writers reached by each rule:

| Rule | Writer | In this unit |
|---|---|---|
| A1 `location` | commit `add`/`modify` (L1, `file_commit.go:247-253`) | U2 |
| A1 `location`, `parent_id` | `moveEntryRecursive` file branch (L4, `file_folder.go:784-821`) | U4 |
| A1 `parent_id` of a folder | `moveEntryRecursive` folder branch (L5b, M2) | U4: re-parent; children keep A1 untouched |
| A1 `location` | upload (`file_upload.go:128-160`) | already conforms |
| A1 `parent_id` | `initSkillsFolder` (`file_folder.go:221-231`), `reparentAndDeleteFolder` (`dao/file.go:514-524`) | **not conforming, D9 deferred** (§5) |
| A1 | knowledgebase, sync and labdata location writers (enumeration §2.2) | not reached: non-LOCAL Files are read through `doc.kb_id` (R2-R4) |
| A2 | commit writer (W1, `:220-229`) | U2 |
| A2 | mover destination key (`file_folder.go:795-798`) | U4: the upload key function |
| A2 | upload key (`file_upload.go:122-134`) | already conforms |
| A3 | commit writer (L3, `:231-245`; `delete` branch `:272-281`) | U2 |
| A3 | `RecordPageEdit` (`:701-740`) | not reached: it writes no `new_hash`/`old_hash` (production rows: both NULL, RC-164) |

### 3.2 Object-lifetime rule

- **O1.** An object in a folder bucket is removed only by `release(bucket, key)`.
- **O2 (the single sharing predicate).** `named(bucket, key)` is true when a row matches one of:
  - `file.parent_id = bucket AND file.location = key`;
  - `key` has the form `.objects/<h>` and `file_commit_item.new_bucket = bucket AND new_hash = h`;
  - the same with `old_bucket` and `old_hash`.

  It has **no exclusion argument** (v1 had one; review F2). A row that still exists is a namer, whoever plans to
  delete it. The item clauses use the existing single-column hash indexes; no index is added.
- **O3.** `release` runs in its own short transaction: lock the `file` row with id = bucket `FOR UPDATE`; evaluate O2
  as the transaction's first plain read, so it sees everything committed before the lock was granted; if not named,
  `ObjectExists` then `Remove`. A named object is kept and logged at Info with the namer. A storage or database
  error keeps the object and is returned.
  - No folder row is fine for a creator race: nothing can put a new key into the bucket of a folder that has no
    row (commit: the parent chain must resolve, `:628-637`; move and upload: they lock the row and require it, U4,
    U8).
  - An existing object named again in a row-less bucket is the old-side case, covered by O6, not by this lock.
- **O4.** A folder bucket is removed only by `RemoveEmptyBucket`, never by `RemoveBucket`. A refusal means some
  history still names objects in it; that is logged at Info, not as a warning.
- **O5 (rows before bytes).** Every remover first commits the transaction that deletes or re-points its naming rows,
  reads inside that transaction the `(bucket, key)` pairs those rows named (Files: `parent_id`, `location`; items:
  both sides), and calls `release` for exactly those pairs afterwards. Deleting commit rows is such a removal event.
- **O6 (naming an existing object).** A transaction that writes a new namer for an object it did not just put holds
  `FOR SHARE` on an existing namer row of that object until it commits (Q2). Writer reached: the commit's old side,
  and no other (the mover copies and names its own fresh key; upload names its own fresh key).

Why O5 and O6 close the lifetime: an object is removed only by `release`, which removes only when no committed row
names it. A new namer appears either together with the Put, under the bucket lock `release` also takes, or under O6,
where the last existing namer cannot go until the new one is committed. A remover's rows are gone before its
`release` reads, so nothing has to be excluded.

Who may remove, and through what:

| Remover | Today | After |
|---|---|---|
| M1 move, source object (`file_folder.go:805`) | `Storage.Move`, unconditional | U4: `release` after the row commit |
| M2, M3b folder move | per child through M1 | U4: no object touched |
| M4 file delete (`file_delete.go:86-104`) | unconditional `Remove`, before the rows | U5: rows, then `release` |
| M5 folder delete (`:203-233`) | per File as M4, then `RemoveEmptyBucket` | U5: rows and the folder's commits, then `release` per File and per deleted item, then `RemoveEmptyBucket` |
| M6 skill-space delete | calls `DeleteFiles` (`skill_space.go:575, :580`) | covered by U5, no own code |
| M7 user delete, File objects (`user_delete.go:474-511`) | same-`parent_id` File check, before the row transaction | U6: after the row transaction, `release` per deleted pair |
| M8 user delete, folder buckets (`:513-532`) | `RemoveEmptyBucket` | U6: after those releases |
| M12 owner-gone repair (`linked_file_repair.go:651-700`) | same-`parent_id` File check, `Remove` before the row delete | U6: row delete, then `release` |
| Commit rollback (M11) | nothing | U2: `release` of each key the failed commit put |
| Move rollback | `moveWithRollback` (storage only) | U4: `release` of each destination copy |
| M9 upload rollback (`file_upload.go:171`) | unconditional `Remove` of a key chosen without a lock | U8: `release` (v1 left it as a narrowed exception; review F3 showed a move can name the same key) |

Not reached (dataset buckets, with evidence in §1): document and dataset deletes, fork purge, sync, chunk images, chat
uploads. `RemoveObj` is the one untraced site.

### 3.3 Move

`MoveFiles` keeps its unlocked pre-checks (`:539-654`: permissions, disjoint sources, cycle, names). Then:

1. **Guard.** For the non-folder sources whose parent differs from the destination: take
   `forkrun.GuardDocumentsByID` on their linked documents, as delete does. A live fork run refuses the move with
   nothing changed. Folder sources need no guard: no object moves.
2. **One transaction for the whole request** (S30, D6):
   1. Lock, in one statement ordered by id, the source rows, each source's parent row and the destination row; with
      a folder source, also the tenant root row of the source and of the destination (Q4).
   2. Re-validate on the locked rows: each source exists with the `parent_id` and `type` the pre-check saw; the
      destination is still a folder; the destination is not inside a folder source (the ancestor walk of `:578-596`,
      repeated on the transaction); no name collision (`NameExists` on the transaction). A mismatch fails the request
      with nothing changed.
   3. Folder source: update `parent_id` (and `name`).
   4. Non-folder source with a new parent: choose a destination key by the A2 key function that is neither an object
      nor named by a File row of the destination (same rule as RC-146's copy);
      `Copy((parent, locked location) → (dest, key))`; remember the copy; update `parent_id`, `location`, `name`.
   5. `renameLinkedDocuments` on the same transaction (today on `dao.DB`, `:719-734`).
3. **On any failure** in step 2, including the commit and a lock conflict (deadlock abort or lock-wait timeout): roll back, then `release` each
   remembered copy under a context detached from the request (`context.WithoutCancel`, as `moveWithRollback` does).
   State afterwards: every row and every source object as before (D8).
4. **After the commit:** `release((old parent, old location))` for each moved non-folder File. A failure here is
   logged; the source stays as an unnamed object. The request still succeeds.

Consequences:
- `Storage.Move` loses its only production caller. Per the repository rule (no unused surface) it is removed from the
  interface and the backends with `moveWithRollback`, in U4.
- The rename-only branch (`:664-677`, no destination) is unchanged. A folder sent with a destination equal to its
  parent plus a new name (S26) is now step 2.3: a rename of the same row.

### 3.4 Stored format, migration, repair

- **Go:** `entity.FileCommitItem` gains `NewBucket *string` (`new_bucket`, size 32) and `OldBucket *string`
  (`old_bucket`, size 32), both nullable, no index. `AutoMigrate` adds them (`dao/database.go:296`). In the lab that
  needs one `--migrate` run with the app stopped (the rc3 start does not migrate).
- **`tree_state`:** content entries written from now on carry `"bucket"`. Older entries lack it; an item derived
  from such an entry gets no `old_bucket`.
- **Vendored sidecar model** (`vision_sidecar/vendor/api/db/db_models.py:1411-1435`): not changed. Peewee selects
  and inserts its declared fields only, both columns are nullable, and the sidecar's own writer of this table is the
  page-edit path, which names no hash. Precedent for a Go-only column on a shared table:
  `pipeline_operation_log.run_count` (`dao/migration.go:508-512`, AGENTS.md "Shared database schema"). The fork adds
  the fields to its authoritative model (§8); the next vendor refresh carries them.
- **Existing rows:** none is rewritten, nothing is backfilled. This is the explicit answer to "does the design change
  stored formats of existing rows": it adds columns that old rows leave NULL, and A3 makes such rows unreadable
  rather than guessed at.
- **Wire.** The item columns are not serialised (`json:"-"`); no client needs them. `tree_state` is returned as the
  stored string (`handler/file_commit.go:226`), so its entries show the new `bucket` key next to `parent_id`: a folder
  id of the same kind, visible to the same callers. `GetCommitTree` builds its nodes field by field (`:1455-1462`)
  and is unchanged.
- **Lab cleanup at deploy (U7), not a migration:** the commit rows whose items have a hash and no bucket are the unit
  1 e2e residue. Preflight: count them; an unexpected row stops the deploy. Then, in order: list their objects as
  `(commit.folder_id, ".objects/" + hash)` (the old layout) into the audit directory; delete the items and commits
  in one transaction with count assertions; remove the listed objects with the MinIO client against the lab MinIO
  (`ragflow-go-stack-minio-go-1`, never a production endpoint) and record the result.
- **Production:** no step. 0 rows, 0 objects.

### 3.5 Locks, order, failure

| Path | Rows locked `FOR UPDATE`, in order | Held across |
|---|---|---|
| Commit (unit 1, unchanged) | commit folder; target rows (one statement); ancestors, one statement per level up to the commit folder | the Puts and all row writes |
| Commit, old-side admission (U2) | after all of the above: `FOR SHARE` on one namer row (File or item) per old side | until the commit ends |
| Move (U4) | with a folder source: the tenant root row(s) first, in their own statement, by primary key (root ids read before the transaction; roots never move). Then sources, their parents and the destination: one statement ordered by id (implementation fold-in 1, review r2 R2-1) | the Copies and all row writes |
| Upload, folder create (U8) | the parent folder row | key choice, Put and the row insert (upload); the row insert (folder create) |
| Dedup writers (U9) | the tenant root row first, in its own statement; then the kept and duplicate rows by primary key in one statement ordered by id, re-read on the locked rows (a locking read) | the re-read and the re-parent |
| `release` (U1) | the bucket's folder row, alone | the predicate and one `Remove` |
| File delete (U5) | the File row, in the transaction that deletes it; then `release` | the row delete |
| Folder delete (U5) | the folder row; then the items and commits of that folder as it deletes them; then `release` per pair | the child re-check and the row deletes |
| User delete (U6) | its existing row transaction (File, item and commit rows as it deletes them); then `release` per pair | the row deletes |
| Owner-gone repair (U6) | the File row in its existing transaction; then `release` | the row delete |

- **`release` cannot be part of a cycle:** it holds one lock and waits for nothing else.
- **Mover against mover:** both take all their rows in one id-ordered statement, so they acquire in the same order
  (INFERRED from InnoDB's index-order locking; not run). Two folder re-parents of one tenant always share the root
  row, so the second one's cycle check sees the first one's result. The check after the lock must be the
  transaction's first plain read, or a locking read: under REPEATABLE READ an earlier plain read would fix a snapshot
  from before the lock (INFERRED; same note as unit 1 §3.4).
- **Cost:** a commit whose commit folder is the tenant root holds the root row, so folder moves of that tenant wait
  for it, and the reverse.
- **Commit against mover, and commit against commit on nested folders:** the commit takes its locks over several
  statements, so a cycle is possible. Example: a commit holds target X and waits for ancestor W; a move holds W as a
  source and waits for X. The nested-commit case exists today (unit 1).
- **Delete cells (review F5).**
  - Folder delete against commit: both take folder rows before item rows (the commit: commit folder and ancestors,
    then its `FOR SHARE` item read; the delete: the folder row, then the items it deletes). Same order, no cycle
    between these two.
  - Folder delete against move or upload into the folder: both wait on the one folder row. Whoever gets it first
    wins; the other sees "folder gone" (creator) or "folder not empty" (delete).
  - File delete against commit or move of that File: single row; the later one finds the row gone or changed.
  - User delete against commit: the user delete's row transaction deletes Files, items and commits in its own order
    and can hold an item the commit wants to share-lock while waiting for a File row the commit holds. A cycle is
    possible. User delete already retries its row transaction on a lock conflict (`user_delete.go:155-167,
    :199-218`); the commit gets the conflict below.
  - Dedup against folder move: both take the tenant root row first, alone, in their own first statement (fold-in 1;
    v2 put the root into the mover's id-ordered statement, where a source or parent sorting before the root closed a
    cycle with the dedup). No cycle between these two; the second waits. Pins DD3 and
    `TestLockMoveRowsTakesTheRootFirstOnMySQL`, `TestMergeDuplicateFoldersLocksTheRootFirstOnMySQL`.
  - **Commit against folder-history delete (accepted cycle, review r2 R2-1).** The commit share-locks old-side namers
    (O6) one per old side inside its loop; a folder delete of another folder G deletes G's items. The commit can hold
    item I of G's history and want J while the delete holds J and wants I. InnoDB aborts one: a commit victim answers
    `CodeConflict` after its compensation; a delete victim leaves its rows (the row transaction rolled back) and
    answers the error; the request can be repeated.
  - **Non-folder move against dedup (accepted cycle, code review r1 F6).** A move of a File X takes no root lock: it
    locks `{X, X's parent, destination}` in one id-ordered statement. When X's parent is a duplicate D and `X < D`, the
    move holds X and waits on D, while the merge holds the root, K and D and its `UPDATE … WHERE parent_id = D` needs X.
    InnoDB aborts one. A move victim answers `CodeConflict` (409) and releases its copy; a merge victim changes nothing
    and is logged as dedup-skipped on conflict. Pinned only by reading (DD3 covers the folder move).
  - **Commit against dedup (accepted cycle, review r2 R2-1).** A commit through a non-root folder P holds P and a
    target X under a duplicate D and next wants D; the merge holds the root, K and D and its re-parent needs X.
    Reachable only with a File under a duplicated non-root folder (dataset folders). A commit victim answers
    `CodeConflict`; a merge victim changes nothing and is logged (**dedup-skipped on conflict**). Pinned in X1.
- **Named failure state, lock conflict:** a deadlock abort (MySQL 1213) **or a lock-wait timeout (1205, review F6)**.
  A commit holds its locks across its Puts and a move across its Copies, so a waiter can time out as well as be
  chosen as a deadlock victim. In both cases the failed path's compensation runs (U2, U4, U8): nothing it wrote
  stays named or stored. The request fails with `common.CodeConflict` (application code 409, sent with HTTP 200 like
  every error, `common/response.go:40-42`); there is no server-side retry. For `release` both errors are
  **kept-on-error**: the object stays.
- **Why the lock is needed, not only the re-check:** without it a remover can evaluate O2 while a commit has put the
  same key and not yet committed its item; the remover then deletes bytes a committed item names.
- Unit tests run on SQLite, where `FOR UPDATE` does nothing. §7 says which pins need the integration tier.

## 4. Commit writer and the RC-163 checks (U2)

Order inside `CreateCommit`, with the new steps marked:

1. Message and rename normalisation (unchanged, `:140-151`).
2. **New: duplicate file id.** Two changes naming one `file_id` refuse the commit with `ErrDuplicateCommitFile`
   (BadRequest). It runs before the transaction: it reads only the request and reveals nothing about any row.
3. **New: storage required.** A commit with an `add` or `modify` and no storage fails before the transaction (S28).
   A commit of renames and deletes only does not need storage.
4. Transaction: `authorizeCommitFiles` G0-G5 (unchanged).
5. **New, after G5 and before G6: live-file delete.** A delete-only id whose row exists inside the folder's tree is
   refused with `ErrDeleteLiveFile`. It moves here from the loop (`:290-296`), which is its single remaining place.
   - It runs after G1 and G3, so only a caller with Update on the folder learns that the id is live (unit 1 §3.3:
     permission before kind).
   - It uses the rows `lockedCommitFiles` already returned (`:402`) and resolves their ancestors with the same locked
     walk as `ensureFilesInFolder`. `fileTreeContains` loses its only caller and is deleted.
6. G6 rename collisions.
7. The loop. For `add`/`modify`: `Put(file.parent_id, key)` with the locked row's `parent_id`; remember
   `(bucket, key)`; item `new_bucket`; old side from the previous tree entry (`hash`, `location`, `bucket`), admitted
   only when the `FOR SHARE` read of Q2 finds a namer, before the row update; tree entry with `bucket`. For `delete`:
   old side likewise; the tombstone keeps `bucket`. For a `modify` whose File still sits where the old object is, the
   namer found is the File's own row, which the commit already holds `FOR UPDATE`.
8. **New: compensation.** If the transaction fails after a Put, `release` each remembered `(bucket, key)`. A key that
   an earlier committed item or a File names stays (O2); the rest go. This covers every remaining RC-163 trigger,
   including a deadlock abort and a lock-wait timeout.

Code that the duplicate refusal makes dead, and its fate (repository rule: delete, do not keep):

| Site | Today | After |
|---|---|---|
| `operations map[string][]string` and the `hasNonDelete` loop (`:390-418`) | several operations per id | one operation per id |
| `checkCommitRenames`: `finalNames`, "judged on its last name" (`:463-474`) | a File renamed more than once | one rename per File; the cross-File collision check stays |
| The in-loop `ErrDeleteLiveFile` (`:290-296`) | after earlier Puts | removed (step 5) |

Unit 1 pins that flip, each replaced, none simply dropped:

| Pin | Today | After |
|---|---|---|
| P15 (`delete` and `rename` on one File, both orders) | `ErrCommitTargetNotLocal` | `ErrDuplicateCommitFile`, zero Puts. Its mutants ("any delete makes the id delete-only", classification by first or last operation) lose their code |
| P18b (one File renamed twice, three variants) | accepted / accepted / refused | all three `ErrDuplicateCommitFile` |
| `TestCreateCommit_RejectsDeleteOfLiveFile` | green | stays green; C9 adds the "earlier add in the same commit, zero Puts" cell |

Handler: add `ErrDuplicateCommitFile` to the `errors.Is` list (`handler/file_commit.go:200`), and map a lock
conflict (1213 or 1205) to `CodeConflict`.

## 5. Scope

| Item | Decision | Unit, or reason and reach evidence |
|---|---|---|
| RC-153 item 1 (S2, S3, S4, S21) | **in** | U2 writer, U3 readers |
| RC-153 item 3 (S7, S10, S11, S13) | **in** | U1 predicate, U4 move |
| RC-163, both triggers (S24) and rollback objects | **in** | U2 |
| D1 delete removes named objects (S14) | **in** | U5 |
| D2 user delete, owner-gone repair (S17) | **in** | U6 |
| D3 changes view: wrong bucket, rename-only entry (S22b-d) | **in** | U3 |
| D4 nested commit folders (S5) | **in** | U3 (closed by A1 once R8 follows it) |
| D5 folder id (S20, S26) | **in** | U4 (Q4) |
| D6 partial move (S9, S30) | **in** | U4, one transaction |
| D7a history-retained objects | **decided** | Q2; released with their history in U5 and U6 |
| D7b rollback objects | **in** | U2 compensation |
| D7b superseded pre-commit upload objects | **deferred** | with Q5: the release is the event Q5 orders against a running parse. Reach: `file_commit.go:247-253` rewrites `location`; only File rows can name a plain key, so nothing reads the old object afterwards. Storage cost only |
| D7b crash leftovers; GC sweep | **deferred** | Q6: needs a bucket-listing design. Unnamed bytes only |
| D7c folder delete (S19) | **in** | U5 |
| D7c folder move | **in** | closed by Q4 |
| D8 object moved before the row update | **in** | U4 |
| D9 dedup re-parents: cycle hazard (review F4) | **in (coordinator decision)** | U9: tenant-root lock and re-read of placement |
| D9 dedup re-parents: objects of direct non-folder children | **deferred, own unit** | Not excluded by reach: upload checks tenant and Create on the parent only, no source-type refusal (`file_upload.go:48-57`), so a LOCAL File directly under a duplicate skills, `.knowledgebase` or dataset folder is possible. Reasons to defer: the root cause is the duplicate-folder creation race, which wants a fix at creation; `reparentAndDeleteFolder` sits in `dao` and cannot call the mover without a layering change; the trigger needs that race first. Effect when it happens: that File reads a missing object; no other File's bytes are lost. After this unit the two functions are the only writers that violate A1 (§3.1). Stays open under RC-164 |
| Upload outside the lock protocol (review F3) | **in** | U8 |
| Folder delete admission (review F5) | **in (coordinator decision)** | U5 re-check, U8 creators, U4 mover |
| Q5 linked documents after a commit | **deferred, operator** | with RC-159 |
| S27 empty content | **out** | not commit-specific: an empty upload fails the same way (`handler/file.go:547-565`). Register candidate (§9) |
| S28 storage missing | **in** | U2 step 3 |
| S29 commit against move | **in** | U4 lock and re-read |
| S25 / RC-158 | **out, boundary stated** | Q9 |
| S23 dataset-route rows before G5 | **closed** | lab: no rows; production: 0 `.objects` Files and keys (RC-164) |
| RC-157, RC-159, RC-160, RC-165 | **out** | own register entries; no shared code path except `GetUncommittedChanges`, which U3 edits at the hash call only |

Shapes closed by the rule, with no code of their own: S2, S3, S8, S15, S18 and S21 stop occurring once the object is
written where A1 says. Each still gets a pin (§7, shape index), because the mutant "put to the commit folder" must be
killed where a reader meets it: R1 (C2), R3 and R4 (C2b), R7 (H1), R8 (V1). R5 and R6 use the same expression
`(parent_id, location)` (`tag_source.go:842-849`, `skill_indexer.go:797-818`) and get no pin of their own.

## 6. Units

Each unit has one job. U1 first; U2-U6, U8 and U9 read only U1's output and can run in parallel, with two file
overlaps that run in sequence in one worktree: U2 and U3 (`file_commit.go`), and U4, U8 and U9 (`file_folder.go`).
U7 reads all of them.

| Unit | Job | Input | Output | Named failure state | Depends on |
|---|---|---|---|---|---|
| **U1** | Predicate `named`, its `FOR SHARE` form for the commit's old side, `release`, the two item columns | `(bucket, key)`; a two-method storage view (`ObjectExists`, `Remove`) declared next to the predicate in `internal/dao`, so `dao` imports no storage package | named or not, with the first namer; released, kept or missing | **kept-on-error**: any database or storage error, a lock conflict included, keeps the object and returns the error | — |
| **U2** | Commit writer: bucket = parent, bucket on item and tree entry, duplicate-id and live-delete checks, storage required, compensation | the request, locked rows | objects at A1 addresses; items with buckets | **commit-refused** (nothing put) or **commit-rolled-back** (unnamed Puts released; if a release fails, the key stays as an unnamed object and is logged) | U1 |
| **U3** | Readers: R7 by item bucket, R8 by `(parent_id, location)`, a tree entry without `hash` reported as `add` | item, File row | bytes; change list | **no-address**: an item without a bucket answers "content address not recorded" | U1 (columns) |
| **U4** | Move: per-File copy, row update, release; folder re-parent; one transaction per request; fork-run guard; remove `Storage.Move` | sources, destination | rows and objects moved, or nothing | **move-aborted** (rows unchanged, copies released) or **source-retained** (move done, source release failed) | U1 |
| **U5** | Delete: rows, then release of the pairs the row transaction deleted; folder delete re-checks for children under the folder lock, removes the folder's commits and releases their objects | Files, folders | rows gone; unnamed objects gone | **object-retained**: rows gone, a release failed; logged with the pair. **folder-not-empty**: a child arrived after the drain; the folder and that child stay, the request answers `CodeConflict` and can be repeated. A refused row step (fork fence) leaves object and rows intact | U1 |
| **U6** | User delete and owner-gone repair: rows first, then `release` of the pairs their row transaction deleted (Files and both sides of items); folder buckets last | the delete's row transaction | objects kept exactly when a surviving row names them | **rows-kept**: the row transaction failed (after its existing retries); no object was touched. **object-retained**: rows gone, a release failed; the pair is logged, and nothing re-drives it (the user is gone), so it is a leak for the GC unit | U1 |
| **U7** | Lab deploy: `--migrate`, residue cleanup, live e2e, the integration pins on lab MySQL | merged U1-U6, U8, U9 | deployed binary, e2e output | **preflight-stop**: an unexpected old-layout row or a running task stops the deploy before any change | U1-U6, U8, U9 |
| **U8** | Upload and folder create join the protocol: lock the parent row and require it; upload chooses its name and key, puts and inserts under that lock; rollback by `release` | parent folder, bytes | File row and object, or nothing | **upload-rolled-back**: the row transaction failed; the key is released (kept if a row names it). **parent-gone**: the folder was deleted first; nothing written | U1 |
| **U9** | Dedup writers take the tenant-root lock and re-read placement before re-parenting | duplicate set as first read | duplicates merged, or nothing | **dedup-skipped**: after the lock the kept folder or every duplicate no longer has the expected name and parent; nothing is changed and it is logged. **dedup-skipped on conflict**: the merge was a deadlock victim or hit the lock-wait timeout (1213, 1205); its transaction rolled back, nothing is changed, it is logged and the next listing repeats it | — |

Notes per unit:
- Every code unit (U1-U6, U8, U9) also outputs its rebase record in the same commit as its pins: one entry in
  `docs/develop/go_lab_rebase_prompt.md` (next free number after L43) naming the rule it adds (A1-A3, O1-O5, the move
  order, the delete order) and its pins. Upstream owns all of these files, so each rule must survive a merge.
- U5 order for a folder: descendant File and folder rows first (each sub-folder by this same rule); then, in one
  transaction: lock the folder row; **count the rows with `parent_id` = the folder, as the first read after the
  lock; any row aborts with folder-not-empty** (review F5); delete the folder row; read the items of the commits with
  that `folder_id` and delete those items and commits. Releases come last.
  - The folder row goes before its commits so that a commit waiting on its lock (`file_commit.go:383`) finds no
    folder and writes nothing; in the other order it would land after its history was deleted and be stranded.
  - The re-check is sound because every writer that puts a row under a folder holds that folder's row lock while it
    writes: the mover (U4), upload and folder create (U8), the commit (it changes no placement). Writers **not**
    brought under it, with reach: the knowledgebase File writers of `dao` (`dao/file.go:632, :676`,
    `addFileFromKB`) write under `.knowledgebase` and dataset folders, which `DeleteFiles` skips when selected
    (`file_delete.go:48-50`); they can sit below a deleted folder only after a dataset folder was moved under a
    LOCAL one, which `MoveFiles` does not refuse. `SkillSpaceService.CreateSpace` inserts a space folder under the
    skills folder (`skill_space.go:270-281`); not traced further. Both are listed as risk R11.
- U5 for a File (review F7): the last row step is one transaction that locks the File row, reads its `parent_id`
  and `location`, and deletes it. `release` gets that pair, not the one `DeleteFiles` read at `file_delete.go:21`.
  A row already gone releases nothing.
- U6, user delete: the File-object block of `deleteExternalData` (`user_delete.go:474-532`) moves behind the row
  transaction (`:155-167`). The row transaction reads, before it deletes them, the pairs of the Files it removes
  and both sides of the items it removes (by commit id and by `file_id`, `:1137-1143`). Kept Files
  (`data.keptFiles`) are not deleted and so not released. The dataset and document objects of `:415-455` keep their
  place: they are not folder-bucket objects. The fork-run guard is still taken first and held to the end (`:146-150`).
- U6, repair: `releaseOwnerGone` deletes the File row in its existing transaction (`linked_file_repair.go:681-687`)
  and then calls `release`; the note says kept, missing or removed. Its bucket step is unchanged.
- U8: today upload chooses the name (`file_upload.go:123`) and the key (`:129-134`) without a lock, puts (`:149`),
  then inserts (`:166-170`). In U8 one transaction per uploaded file locks the parent row, requires it, then does
  those steps in the same order; the key must be neither an object nor named by a File row of the folder (the mover's
  rule). `createFolderRecursive` (`file_folder.go:424-431`) and `CreateFolder` (`:510-521`) lock the parent row in
  the transactions they already have.
- U9: `initSkillsFolder` gets a transaction (it has none); `reparentAndDeleteFolder`'s two callers wrap the dedup
  branch in one on the `db` they are given. The root row is found by `tenant_id` and `parent_id = id`.
- U3: the `folderID` argument of `GetCommitFileContent` is no longer used for storage; the handler's
  `commit.FolderID == folderID` check stays (`handler/file_commit.go:640-643`). `folderID` is dropped from
  `computeLiveFileHash`.
- U5: the existing order, object before rows, is pinned as a known wart by
  `TestFileDeleteFenceRefusalRemovesTheObjectFirstThenTheRetryConverges` (`document_test.go:5955`), whose comment
  already says a fix flips its object assertion. The fork-run guard still comes first (`file_delete.go:69-78`).
- U5: commits with `folder_id` in the set of deleted folder ids are deleted with their items. A single-File delete
  keeps the File's items: the folder history still shows the File and its versions.
- U6: K23-K26 stay green; they are the "other File, same parent" cells of O2.

## 7. Pins

Tier: **S** = service or admin test on SQLite with `MemoryStorage`; **I** = integration on lab MySQL. Every refusal
pin asserts: the sentinel, no commit or item row, File rows unchanged, zero Puts. Every "kept" pin asserts the bytes
are still readable through the namer, not only that `Remove` was not called.

Fixture: commit folder **F**, subfolders **B** (F/B) and **C** (F/B/C), unrelated folder **G**, tenant root **R**;
content hashes **S**, **S2**.

### U1 predicate and release

| Pin | Cell | Expect | Mutant it must kill |
|---|---|---|---|
| N1 | another File, same `(parent_id, location)` | named | File clause dropped |
| N2 | item with `(new_bucket, new_hash)` | named | new-side clause dropped |
| N3 | item with `(old_bucket, old_hash)` only | named | old-side clause dropped |
| N4 | (v1's exclusion cells: removed with the argument, review F2) | — | — |
| N5 | item with the same hash in another bucket | not named | bucket dropped from the item clauses |
| N6 | File with the same location under another parent | not named | `parent_id` dropped from the File clause |
| N7 | plain key equal to the tail of an `.objects` key; item names the hash | not named | item clauses applied to keys without the `.objects/` prefix |
| L1 | `release`, named | kept, zero `Remove` | predicate skipped |
| L2 | `release`, not named | removed | never removes |
| L3 | `release`, object already missing | no error | missing treated as failure |
| L4 | `release`, storage error on `Remove` | error, object intact | error swallowed |
| L5 **I** | a commit holds the bucket's folder lock with its item uncommitted; `release` of the same key runs | `release` waits, then keeps | `FOR UPDATE` on the bucket row removed |
| L6 **I** | historical bucket against old-side admission (review F1). X committed in B through F by user U (item I1), moved to sibling C. Transaction T takes its snapshot with a plain read, then the deleter commits the delete of I1, then T runs the admission for `(B, S)` | T finds no namer and records no old side; `release(B, S)` removes the object; no committed row names it | admission by a plain read (the stale snapshot still shows I1) |
| L6b **I** | the same, other order: T's admission first, then the deleter | the deleter's row delete waits for T; after T commits, `release(B, S)` keeps the object and R7 reads T's old side | `FOR SHARE` dropped from the admission |
| L7 **I** | L6b with folder B's row already deleted (pin D7's state) | as L6b | admission or `release` that requires the bucket row |
| L8 | `release` whose bucket has no folder row, object unnamed | removed | a missing bucket row treated as an error |

### U2 commit writer

| Pin | Shape | Expect | Mutant |
|---|---|---|---|
| C1 | S1: X in F, through F | object at `(F, .objects/S)`; `new_bucket = F`; tree `bucket = F` | bucket left empty |
| C2 | S2: X in B, through F | object at `(B, …)`, nothing at `(F, …)`; `new_bucket = B`; `GET /files/:id` path reads the bytes | Put to the commit folder (the original defect) |
| C2b | S21: C2's File linked into a dataset | `GetDocumentStorageAddress` and `ResolveDocumentStorage` return `(B, .objects/S)` and the object is there | as C2, at R3 and R4 |
| C3 | S3: X in C, through F | object at `(C, …)` | bucket = the commit folder's direct child |
| C4 | S4: X in a subfolder of R, through R | object in the subfolder | bucket resolved by walking to the root |
| C5 | S5: through F, then through B | both objects in B; second item `old_bucket = B` | old side taken from the commit folder |
| C6 | X committed in F, moved to B, `modify` through F | `new_bucket = B`, `old_bucket = F` | old bucket copied from the new one |
| C7 | `delete` tombstone of a gone File | item `old_bucket`, `old_hash` from the tree; tree entry keeps `bucket` | old bucket dropped on delete |
| C8 | S24: one id twice (`modify`+`rename`; `delete`+`rename` in both orders; two renames) | `ErrDuplicateCommitFile`, zero Puts | check removed; check placed after the first Put |
| C9 | S24: `add` on A, then `delete` of live B | `ErrDeleteLiveFile`, zero Puts | live check left in the loop |
| C10 | live-file delete by a caller without Update on the folder | denied, not `ErrDeleteLiveFile` | live check before G1 |
| C11 | S28: no storage, `add` | error, no rows | nil storage skipped silently |
| C11c | no storage, rename only (control) | accepted | storage demanded for every commit |
| C12 | row failure injected after two Puts; one key already named by a sibling's item | the unnamed key is gone, the named key stays | no compensation; compensation without the predicate |
| C13 | S10: X and Y in F, same content, one commit | one object, two items naming `(F, S)` | — (fixture for M2, D2) |
| C14 | the previous tree entry names `(F, S)`, but no File and no item does (its commit was removed by user delete); `delete`, and again `modify` | the new item has no `old_hash` and no `old_bucket` | old side copied from the tree entry unconditionally |
| C14c | the same entry with its item present (control) | old side recorded | old side never recorded |
| C15 **I** | commit admission during user delete (review F2): a commit on another author's folder names, as old side, an object whose only namer is an item the user delete removes; both orders | never a committed old side for a removed object: either the commit records it and the object stays, or the object goes and the commit records none | U6 releasing before its rows are gone |
| P15', P18b' | the flipped unit 1 pins (§4) | `ErrDuplicateCommitFile` | as C8 |

### U3 readers

| Pin | Shape | Expect | Mutant |
|---|---|---|---|
| H1 | S2, history read | bytes from `(B, S)` | bucket = route folder |
| H2 | item with a hash and no bucket | "content address not recorded"; zero `Get` | fallback to `commit.folder_id` |
| H3 | `delete` item | bytes from `(old_bucket, old_hash)` | new bucket used for the old hash |
| H4 | C6's File: version 1 and version 2 | version 1 from F, version 2 from B | one bucket per commit; the File's current parent |
| V1 | S5: F's changes scan after the commit through B | `modify` for X | R8 reads the commit folder (empty hash, nothing reported) |
| V2 | S22d: committed in F, moved to B, same bytes; a decoy object `(F, <name>)` with other bytes | no entry | R8 reads `(F, name)` |
| V3 | S22b: rename-only entry, File in F | `add`, on every scan until content is committed | compared with an empty committed hash (`modify`) |
| V4 | S22c: rename-only entry, File in B | `add` | R8 reads the commit folder (nothing reported) |
| V5 | S22a: never committed (control) | `add` | — |

### U4 move

| Pin | Shape | Expect | Mutant |
|---|---|---|---|
| M1 | S7, S13: X committed in F, moved to G | destination bytes equal; `(F, S)` kept; history read works | unconditional source removal |
| M2 | S10: X moved, sibling Y names the object (File namer; fixture rows without items) | Y readable | mover skips the predicate; File clause |
| M3 | source named only by an item's old side | kept | old-side namer ignored by the mover's call |
| M4 | plain upload moved (control) | source removed | never releases |
| M5 | S8: X in B committed through F (U2 writer), moved to G | succeeds | — (closed by rule; end to end) |
| M6 | D8: row update fails (injected) | row unchanged, source intact, destination copy gone | source removed before the row update; no compensation |
| M7 | S30: two sources, the second Copy fails | first source: row unchanged, copy gone, source intact | one transaction per source |
| M8 | S9, S20: folder with committed children moved | same folder id; child rows untouched; zero storage calls; the folder's commit list and a child's history read work | folder re-created |
| M9 | S26: folder, destination = its parent, new name | same id, name changed, zero storage calls | re-create branch |
| M10 | the row's `location` changes between the pre-check read and the transaction (test seam) | the moved bytes are the new location's | mover uses the pre-check snapshot |
| M11 **I** | S29: a commit holds X's lock; move starts | move waits; File ends at the destination with the committed bytes | `FOR UPDATE` on the sources removed |
| M12 | destination key: an object exists; and a File row names the key with no object | another key chosen in both | row check dropped |
| M13 | a linked fork document has a live run | refused, nothing copied | guard removed |
| M14 | S6: upload, move, then commit (control) | as C1 | — |
| M15 | folder moved into its own subtree, re-checked under the lock (parent changed after the pre-check, test seam) | refused | cycle check only before the lock |
| M16 **I** | two crossing folder moves at once (A into B's subtree, B into A's subtree) | one succeeds, the other is refused; no `parent_id` cycle | tenant root row missing from the lock set |
| M17 | a File named `.objects/<h>` (set by a commit rename) is moved to G; then content with hash `h` is committed to another File in G | the moved File's key has no `/`; its bytes are unchanged after the commit | the name used as the key; key function applied to the whole name |
| M11c | S11: X in F and Y in B, same content, both through F; X moved to G | `(F, S)` and `(B, S)` both intact; both history reads work | — (closed by rule; control for M1) |

The 17 existing `MoveFiles` tests stay; `TestMoveFilesSingleFolderWithSubtreeStillMoves` gains the same-id assertion.

### U5 delete

| Pin | Shape | Expect | Mutant |
|---|---|---|---|
| D1 | S14: X committed in F, deleted | row gone; `(F, S)` kept; history read works | unconditional `Remove` |
| D2 | S10: X deleted, sibling Y | Y readable | predicate skipped; File clause |
| D3 | object named only by an item's old side | kept | old-side namer ignored |
| D4 | plain upload deleted (control) | object removed | never releases |
| D5 | S15: X in B committed through F, deleted | `(B, S)` kept; history read through F works | — (closed by rule) |
| D6 | S19: folder F with history deleted | F's commits and items gone; objects gone; bucket gone | commits kept; item objects not released |
| D7 | B deleted while F's history names `(B, S)`; then F deleted | first: object and bucket B kept, history read through F works; then: object gone, bucket B gone | `RemoveBucket` or prefix wipe on folder delete; release keyed on live Files only |
| D8 | fork fence held (the existing pin, flipped) | first attempt: object, File, mapping, document intact; retry completes | object removed before the rows |
| D9 | row step fails (injected) | object intact | release before the rows |
| D10 | review F7: the File's `location` and `parent_id` change between `DeleteFiles`' first read and the row transaction (test seam: a move in between) | the object at the **new** pair is released; the old pair is not touched by this delete | release of the pre-read pair |
| D11 | review F5: a child row is inserted under the folder after the drain and before the folder transaction (test seam) | folder-not-empty: folder row and child stay, `CodeConflict`; a repeat of the request deletes both | child re-check removed; re-check before the lock |
| D12 **I** | move into a folder during its delete, both orders | either the move fails with the folder gone and nothing copied stays, or the delete answers folder-not-empty; never a File whose parent row is missing | folder lock missing in the delete; mover not requiring the destination row |

`TestDeleteFolderLeavesNonemptyBucket` stays green (an untracked object is not touched). Skill-space delete has no pin
of its own: it calls `DeleteFiles` (`skill_space.go:575, :580`).

### U6 user delete and repair

| Pin | Shape | Expect | Mutant |
|---|---|---|---|
| K23-K26 | existing | green | — |
| UD1 | S17: another author's surviving item names `(F, S)` (new side) | kept | item clause not consulted by user delete |
| UD2 | the same through the old side | kept | old side ignored |
| UD3 | the only namers are Files, commits and items the delete removes | released | release before the row transaction (the rows still name it: leak) |
| UD4 | objects named only by deleted items, no File (history of the user's folder) | released; folder bucket removed | item pairs not read in the row transaction; only the new side read |
| UD5 | S18 control: X in F deleted, Y in B with the same content | `(B, S)` intact | — (closed by rule) |
| UD6 | review F2: the row transaction fails on every attempt (injected) | zero `Remove` calls; every File and item still reads its bytes | objects removed before the rows (today's order) |
| UD7 | rows gone, one `release` fails (injected storage error) | the delete reports the retained pair; the other objects are released | a failed release aborting the remaining ones silently, or being swallowed |
| RP1 | owner-gone repair, an item names the object | kept, noted | repair keeps its own File-only check |
| RP2, RP3 | another File names it; nothing names it (existing cells) | kept; removed | — |
| RP4 | repair: the row delete fails (injected) | object intact | `Remove` before the row delete (today's order) |

### U8 upload and folder create

| Pin | Shape | Expect | Mutant |
|---|---|---|---|
| UP1 | review F3, unit form: a File row of the folder names key `k` and the object exists; an upload of the same name | the upload takes another key; `k`'s bytes unchanged | key chosen without the row check |
| UP2 | the upload's row insert fails (injected) after its Put | its own key is gone | no rollback |
| UP2b | the same, with a File row naming that key inserted by the test between Put and rollback (seam) | the key stays | rollback by unconditional `Remove` |
| UP3 **I** | upload and move of the same name into G at once; the upload's insert is made to fail | two different keys, or one waits; the moved File reads its own bytes after the upload's rollback | parent lock missing from upload |
| UP4 | upload, and folder create, into a folder whose row was deleted after the pre-check (seam) | parent-gone, no object and no row | parent row not required under the lock |

### U9 dedup writers

| Pin | Shape | Expect | Mutant |
|---|---|---|---|
| DD1 | review F4, unit form: duplicates K and D listed; before the dedup's transaction K is moved under D's child C (seam) | dedup-skipped; no row changed; no `parent_id` cycle | duplicate set not re-read after the lock |
| DD2 | plain duplicates (control), once for `initSkillsFolder`, once for each `reparentAndDeleteFolder` caller | merged as today | dedup always skipped |
| DD3 **I** | dedup and a folder move of the kept folder at once, in both orders; the first pauses right after its root lock | the second waits on the root row (both take it first, alone); no cycle in either order. A non-folder move of a File under a duplicate takes no root lock and can deadlock with the merge (§3.5, code review r1 F6): 1213, the move answers 409 and releases its copy, the merge is skipped on conflict; not pinned | root lock missing from a dedup writer; root lock inside an id-ordered statement (unit form: the two dry-run lock-order pins) |

### Cross-unit

| Pin | Shape | Expect | Mutant |
|---|---|---|---|
| X1 **I** | a real MySQL deadlock between a commit and a move (the §3.5 example: commit holds X and waits for ancestor W; move holds W and waits for X), and a lock-wait timeout with the timeout set low for the session; plus the cells of fold-in 1: commit against dedup (merge holds root, K, D and needs X; the commit holds P, X and wants D) and commit against folder-history delete | the victim answers `CodeConflict` (or, for a merge, dedup-skipped on conflict); its Puts or Copies are released and no row of the failed transaction survives; the survivor completes | 1213 or 1205 not mapped; compensation skipped on an abort |

### Shape index

| Shape | Pin | Shape | Pin |
|---|---|---|---|
| S1 | C1 | S16 | K24-K26 |
| S2 | C2, H1 | S17 | UD1, UD2 |
| S3 | C3 | S18 | UD5 |
| S4 | C4; the root scan itself is RC-157, no pin here | S19 | D6 |
| S5 | C5, V1 | S20 | M8 |
| S6 | M14 | S21 | C2b |
| S7 | M1 | S22a-d | V5, V3, V4, V2 |
| S8 | M5 | S23 | no pin: no such rows (§5) |
| S9 | M8 | S24 | C8, C9 |
| S10 | M2, D2 | S25 | no pin: RC-158, out |
| S11 | M11c | S26 | M9 |
| S12 | no pin of its own: two buckets never share; N5 and N6 pin the predicate's precision | S27 | no pin: out (§5) |
| S13 | M1 | S28 | C11, C11c |
| S14 | D1 | S29 | M10, M11 |
| S15 | D5 | S30 | M7 |

Not pinnable in the unit tier, stated as limits:
- Lock presence and order need MySQL: L5, L6, L6b, L7, C15, M11, M16, D12, UP3, DD3 and X1 are the integration
  pins, tagged `integration` and run on lab MySQL in U7. Each drives its interleaving with two connections and
  explicit steps, not with timing. Mover-against-mover ordering stays a code-review check. The unit-tier seams (M10,
  M15, D10, D11, UP2b, UP4, DD1) kill the "uses the pre-lock read" mutants but not a dropped lock.
- Mutation run: every mutant column above, before the code review, as in unit 1.

## 8. Production (fork) steps

For the ragflow_p1 session; nothing is changed there by the lab. File references are RC-164's, read at `bc722ac6b`;
the fork HEAD is now `f49881567` and lines may have drifted. Production data needs no repair (0 file-commit rows,
0 `.objects` keys).

1. **Schema.** `FileCommitItem` in `api/db/db_models.py` (`:1411-1435` in the vendored copy): add nullable
   `new_bucket`, `old_bucket` (`CharField(max_length=32, null=True)`) and the matching column migration.
2. **Predicate and release.** One function pair in `FileService`: `named(bucket, key)` with the three clauses of O2
   and no exclusion argument, and `release` that locks the bucket's folder row (`select … for_update()`), evaluates
   it and calls `STORAGE_IMPL.rm`. Every remover below deletes its rows first and then releases the pairs those rows
   named (O5). The commit's old side uses a share-locking read of the namer rows (O6).
3. **Commit writer** (`api/db/services/file_commit_service.py:297-313`, `:330-343`): put to the File's `parent_id`
   (`_get_file_parent_id`, already called for the tree entry); record the bucket on the item and in the tree entry;
   refuse duplicate file ids and a live-file delete before the first put (RC-163; the order of the fork's puts and
   its row locking were not checked); fail when storage is missing; release the puts of a failed transaction.
4. **History and changes readers** (`:668-672`, `:690-693`, `get_uncommitted_changes :572-588`): read the item's
   bucket; hash the live File at `(parent_id, location)`; report a tree entry without a hash as `add`.
5. **Move** (`api/apps/services/file_api_service.py`): `_move_entry_recursive` (`:578-603`) becomes copy, row update,
   release; a folder move (`:550-575`) becomes a re-parent of the row; all sources of one request in one transaction
   (`:614-617`); lock the source rows and use the locked `location`.
6. **Delete:** `_delete_single_file` (`:346-348`): rows, then `release`. `_delete_folder_recursive` (`:444-447`):
   **remove the `remove_bucket(folder.id)` call.** In single-bucket mode it deletes every key under the folder prefix
   (`rag/utils/minio_conn.py:258-279`), which destroys objects that surviving history names. Replace it with: delete
   the folder's commits, release each File object and each deleted item's object, and remove the prefix only when it
   is empty. Re-check for children under the folder's row lock before deleting the folder row.
7. **User delete, joined tenants** (`file_service.py:692-`, `release_files_of_deleted_user_documents`): rows first,
   then `release` of the pairs they named. The owned-tenant path was not read exhaustively (RC-164).
8. **Dedup sites** (`file_service.py:338, :376, :415`): take the tenant-root lock and re-read placement, as lab U9.
   Their object moves stay deferred with lab D9.
9. **Upload and folder create** (`file_api_service.py` `upload_file :47-95`, `create_folder :121-122`; lines from
   RC-156, not re-read): lock the parent row and require it; key choice, put and row insert under that lock;
   rollback by `release`. This sits next to RC-156's authorisation fix in the same functions.
10. **Lock conflicts:** MySQL 1213 and 1205 answer the fork's conflict form after compensation.
11. **Pins:** the fork cells of §7, one per cell, mutation-checked. The `remove_bucket` removal needs pin D7.

Open in the fork, to check before its design: whether its commit transaction locks the target and ancestor rows as the
lab's does (the serialisation point of Q9 depends on it), and RC-158's fork status ("not checked" in the register).

## 9. Side findings and open risks

Register candidates (nothing is written to the register by this design):
- **S27** an empty object fails `Download` for uploads and commits alike (`handler/file.go:547-565`).
- **Tree reset on unmarshal failure:** `CreateCommit` replaces an unreadable previous `tree_state` with an empty one
  and continues (`file_commit.go:158-161`), which silently drops the folder's snapshot. Belongs with RC-158.
- **`RemoveObj` bucket** not traced (§1).
- **A commit rename accepts `/` in a name**, which upload and move refuse (`common/name_limit.go:46-55`,
  `file_folder.go:611-613`; unit 1 O8). U4 makes the mover safe against such names (A2); the rename rule itself is
  not changed here.
- **The mover's key can exceed the storage key limit:** it is the raw name, up to 255 code points, while keys are
  limited to 255 bytes (`utility/file.go:271`). Closed as a side effect of the A2 key function.
- **Nested commit folders can deadlock** on shared targets today (§3.5).

Open risks:
- **R1. Upstream conflict.** Open PR #20966 changes `GetCommitFileContent` and `DiffCommits` to read snapshots with
  `commit.FolderID` as the bucket. U3 edits the same function. If it merges, the rebase keeps the lab's bucket source
  (item or tree entry `bucket`) and can take upstream's snapshot semantics.
- **R2. Lock behaviour is verified by the integration pins only** (11 of them, lab MySQL). Lock order between commit
  and move is by review. The failure state is a 409 after compensation, not corruption, but its frequency under load
  is unknown. The `FOR SHARE` admission adds share locks on item rows, and under REPEATABLE READ a locking read that
  finds nothing can take a gap lock on the hash index, which can make two commits naming the same hash wait on each
  other (INFERRED, not run).
- **R11. Admission into a folder** (§6, U5 note; closed in the implementation by review r2 fold-in 3): both
  `addFileFromKB` writers and `SkillSpaceService.CreateSpace` lock and require the parent row (`dao.LockParentFolder`),
  and `CreateSpace`'s same-name purge goes through `DeleteFiles` (U5). Writers still outside the lock, from the r2
  `FileDAO.Create`/`Insert` caller sweep: `getSkillsFolderID` and `GetRootFolder` (they write under the tenant root,
  which `DeleteFiles` refuses to delete), and the dataset-folder creators `DocumentService.newAFileFromKB`
  (`document_upload.go:292`) and `FileDAO.newAFileFromDataset` (`dao/file.go`), which insert a folder under
  `.knowledgebase` without locking it, and the RC-146 repair's `moveToOwnFileRow` insert (`linked_file_repair.go:796`,
  a knowledgebase File under the dataset folder from `ensureKBFolder`; code review r1 F4). A `.knowledgebase` or
  dataset folder deleted or merged concurrently can orphan those rows:
  pre-existing, an orphan-row class (no object is involved), left open for the register.
- **R12. User delete can leave unnamed objects it cannot re-drive** (U6 object-retained). v1's order could instead
  leave committed rows naming removed bytes; the new order trades that for a leak.
- **R13. Upload now holds the parent folder's row lock across its Put.** Large uploads into one folder serialise with
  each other and with commits and moves into it; a waiter can meet the lock-wait timeout (answered as a conflict).
- **R3. Folder id stability changes behaviour.** A moved folder keeps its creator, grants and id. Skill-space folders
  and any index keyed by folder id were not traced; U4's enumeration step must check them before the code.
- **R4. `Storage.Move` removal** touches every backend and their tests (`copy_source_test.go`, `memory_test.go`,
  `storage_common_test.go`). It is upstream surface: every upstream merge that touches a backend's `Move` or adds a
  caller will conflict, and the rebase record must say so. Leaving it unused contradicts the repository rule. O3.
- **R9. Stale tree entries after user delete** stay in other authors' snapshots and show a hash whose content is
  gone. C14 keeps new items from naming it; the snapshot itself is not rewritten.
- **R10. Per-tenant serialisation of folder moves** rests on the tenant root row existing and being unique.
  `GetRootFolder` creates it when missing (`dao/file.go:212-220`); a tenant with two self-parented rows was not
  checked for.
- **R5. Delete order flip** changes a pinned ordering (D8). The pin's own comment anticipates it; the L24 text in
  `go_lab_rebase_prompt.md` should be re-read by the U5 reviewer.
- **R6. History now pins storage.** Deleting a File no longer frees its committed bytes until the folder's history
  goes. That is the Q2 policy; there is no per-version pruning.
- **R7. The changes view reads every live committed object to hash it**, as today. Unchanged, but now it reads the
  right objects, so the cost becomes real for subfolder Files that used to miss.
- **R8. Fork guard on move** covers fork-profile documents only, like delete. A non-fork parse reading during a move
  is not guarded (pre-existing, same as delete).

## 10. Decisions

Made by the coordinator on 2026-11-16 as operator-level choices, after the astra r1 review:

| # | Question | Decision |
|---|---|---|
| O1 | Q5: what a commit on a linked File does to its documents (re-parse, refresh, refuse) | deferred; no change in this unit |
| O2 | D5 in this unit (folder keeps its id) or deferred | in |
| O3 | Remove `Storage.Move` now | yes |
| O4 | A rename-only tree entry shows as `add` instead of `modify` in the changes view | yes |
| F4 | Dedup writers and the cycle invariant | in: tenant-root lock and re-check (U9); the object-move part of D9 may stay deferred |
| F5 | Folder delete admission | in: re-check for children under the folder lock (U5) |

Still open for the operator: none from this design. Q5 comes back with its own unit.
