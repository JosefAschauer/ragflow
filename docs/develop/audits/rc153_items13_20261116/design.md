# RC-153 unit 3: design v1 (items 1 and 3, RC-163, RC-164)

Date: 2026-11-16. Tree: `spike/go-qdrant-rc1`, read at `de6168495` (line numbers are that tree's). The branch moved
to `4ff940c11` while this was written; `git diff --stat de6168495 4ff940c11 -- internal/` is empty (**ran**), so the
line references hold.
Status: design only, no code. For review before any implementation brief.

Inputs: `enumeration.md` r2 (writers W/L, readers R1-R8, movers M1-M12, shapes S1-S30, defects D1-D9, questions
Q1-Q9), `enumeration_review_r1_sol.md`, register entries RC-153, RC-158, RC-163, RC-164 (with fork parity) and RC-146
(invariant I1), and the unit 1 design (`audits/rc153_commit_authz_20261116/design.md`, guard G0-G6).

Every claim is **by reading** unless it says **ran**. Nothing was built or tested for this design.

Binding input: operator decision Q1 (2026-11-16), **one bucket rule: the File's parent folder**.

## 0. Summary

- **Addressing.** A commit writes each object to `(file.parent_id, ".objects/<sha256>")`, the address every live reader
  already uses. Each commit item records the bucket of the hash it names, so a history read never derives a bucket.
- **Lifetime.** An object in a folder bucket is removed only by one function, `release`, and only when no File row
  and no commit item names it. History keeps objects alive; deleting history releases them.
- **Move.** A non-folder File moves by copy, row update, then conditional release of the source. A folder moves by
  re-parenting its row: with bucket = parent, no object of its subtree has to move, and the folder keeps its id.
- **Delete.** Rows first, then release. A deleted folder takes its own commit history with it.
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
| `deleteFolderRecursive` (`:143`) | `callers` | `DeleteFiles` (`:52`); 3 tests in `file_delete_test.go`. (`SkillSpaceService.deleteFolderRecursive`, `skill_space.go:644`, is another function: rows only, from `CreateSpace` rollback) |
| `removeFileObject` (`:86`) | `callers`, `impact` | `deleteSingleFile` (`:80`), `removeFolderObjectsRecursive` (`:214`); 5 symbols |
| `removeFolderObjectsRecursive` (`:203`) | `callers` | `deleteFolderRecursive` (`:160`), itself |
| `deleteSingleFileRecords`, `deleteFolderRecordsRecursive` | `callers` | `deleteSingleFile` (`:83`), `deleteFolderRecordsRecursive` (`:245`, `:242`), `deleteFolderRecursive` (`:163`) |
| `userDeletionData.deleteExternalData` (`admin/user_delete.go:361`) | `callers` | `deleteUserData` (`:151`) |
| `releaseOwnerGone` (`linked_file_repair.go:651`) | `callers` | `applyRepairEntry` (`:587`), from `applyLinkedFileRepair` (`:317`) |
| `initSkillsFolder`, `reparentAndDeleteFolder` | `callers` | `listFiles` (`file_folder.go:87`); `InitDatasetDocs` (`dao/file.go:555`), `newAFileFromDataset` (`:614`). Not changed (D9 deferred, §5) |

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

Gaps: `RemoveObj`'s bucket (above). `Storage.Copy` and `Storage.Put` references were not re-run; the enumeration's
sweep found `.objects/` at exactly two Go sites (`file_commit.go:223`, `:1502`).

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
  has already released. Therefore **the commit writer records an old side only when `named(old bucket, old key)`
  holds** at that moment (a File or a surviving item still names it). Otherwise the item has no old side: that
  version's history was erased with its commit. Pin C14.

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
- **Serialisation point: the bucket's folder row.** Every creator and every remover of an object in a folder bucket
  holds `FOR UPDATE` on the `file` row whose id is the bucket, from before its check until its row changes commit.
  The commit already does: it locks the commit folder (`:383`) and every ancestor of every target up to it
  (`ensureFilesInFolder`, `:605-640`), which includes each target's parent.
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

- **O1.** An object in a folder bucket is removed only by `release(bucket, key, excluding)`.
- **O2 (the single sharing predicate).** `named(bucket, key, excluding)` is true when a row outside `excluding`
  matches one of:
  - `file.parent_id = bucket AND file.location = key`;
  - `key` has the form `.objects/<h>` and `file_commit_item.new_bucket = bucket AND new_hash = h`;
  - the same with `old_bucket` and `old_hash`.

  `excluding` is the set an operation removes in the same step: File ids, commit ids, and File ids whose items go.
  The item clauses use the existing single-column hash indexes; no index is added.
- **O3.** `release` runs in its own short transaction: lock the `file` row with id = bucket `FOR UPDATE` (no row is
  fine: nothing can write into the bucket of a folder that has no row, since a commit target's parent chain must
  resolve, `:628-637`); evaluate O2 on that transaction; if not named, `ObjectExists` then `Remove`. A named object is
  kept and logged at Info with the namer. A storage or database error keeps the object and is returned.
- **O4.** A folder bucket is removed only by `RemoveEmptyBucket`, never by `RemoveBucket`. A refusal means some
  history still names objects in it; that is logged at Info, not as a warning.
- **O5.** Deleting commit rows is a removal event. Whoever deletes items collects their `(bucket, hash)` pairs first
  and releases them afterwards.

Who may remove, and through what:

| Remover | Today | After |
|---|---|---|
| M1 move, source object (`file_folder.go:805`) | `Storage.Move`, unconditional | U4: `release` after the row commit |
| M2, M3b folder move | per child through M1 | U4: no object touched |
| M4 file delete (`file_delete.go:86-104`) | unconditional `Remove`, before the rows | U5: rows, then `release` |
| M5 folder delete (`:203-233`) | per File as M4, then `RemoveEmptyBucket` | U5: rows and the folder's commits, then `release` per File and per deleted item, then `RemoveEmptyBucket` |
| M6 skill-space delete | calls `DeleteFiles` (`skill_space.go:575, :580`) | covered by U5, no own code |
| M7 user delete, File objects (`user_delete.go:474-511`) | same-`parent_id` File check | U6: O2 with the delete's sets excluded |
| M8 user delete, folder buckets (`:513-532`) | `RemoveEmptyBucket` | U6: after releasing the objects of the deleted items |
| M12 owner-gone repair (`linked_file_repair.go:651-700`) | same-`parent_id` File check | U6: O2 excluding the File |
| Commit rollback (M11) | nothing | U2: `release` of each key the failed commit put |
| Move rollback | `moveWithRollback` (storage only) | U4: `release` of each destination copy |
| M9 upload rollback (`file_upload.go:171`) | unconditional `Remove` | **unchanged, narrowed**: the key was chosen free (`:129-134`), written by this request, and its row insert failed, so no row ever named it; it has no `/` and cannot be a shared key (A2) |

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
3. **On any failure** in step 2, including the commit and an InnoDB deadlock abort: roll back, then `release` each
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
| Move (U4) | sources, their parents and the destination, plus the tenant root row(s) when a source is a folder: one statement ordered by id | the Copies and all row writes |
| `release` (U1) | the bucket's folder row, alone | the predicate and one `Remove` |
| File and folder delete (U5) | none of its own; then `release` per object | — |
| User delete, repair (U6) | their existing row transactions; `release` per object outside them | — |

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
- **Named failure state, deadlock:** InnoDB aborts one transaction. That path's compensation runs (U2 or U4): nothing
  it wrote stays named or stored. The request fails with a conflict the caller can retry (`common.CodeConflict`, 409);
  there is no server-side retry.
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
   `(bucket, key)`; item `new_bucket`; old side from the previous tree entry (`hash`, `location`, `bucket`), recorded
   only when `named(old bucket, old key)` holds before the row update (Q2); tree entry with `bucket`. For `delete`:
   old side likewise; the tombstone keeps `bucket`.
8. **New: compensation.** If the transaction fails after a Put, `release` each remembered `(bucket, key)`. A key that
   an earlier committed item or a File names stays (O2); the rest go. This covers every remaining RC-163 trigger,
   including a deadlock abort.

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

Handler: add `ErrDuplicateCommitFile` to the `errors.Is` list (`handler/file_commit.go:200`), and map a deadlock
abort to `CodeConflict`.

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
| D9 dedup re-parents | **deferred, own unit** | Not excluded by reach: upload checks tenant and Create on the parent only, no source-type refusal (`file_upload.go:48-57`), so a LOCAL File directly under a duplicate skills, `.knowledgebase` or dataset folder is possible. Reasons to defer: the root cause is the duplicate-folder creation race, which wants a fix at creation; `reparentAndDeleteFolder` sits in `dao` and cannot call the mover without a layering change; the trigger needs that race first. After this unit the two functions are the only writers that violate A1 (§3.1). Stays open under RC-164 |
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

Each unit has one job. U1 first; U2-U6 read only U1's output and can run in parallel, except that U2 and U3 edit
`file_commit.go` and run in sequence in one worktree. U7 reads all of them.

| Unit | Job | Input | Output | Named failure state | Depends on |
|---|---|---|---|---|---|
| **U1** | Predicate `named`, `release`, the two item columns | `(bucket, key, excluding)`; a two-method storage view (`ObjectExists`, `Remove`) declared next to the predicate in `internal/dao`, so `dao` imports no storage package | named or not, with the first namer; released, kept or missing | **kept-on-error**: any database or storage error keeps the object and returns the error | — |
| **U2** | Commit writer: bucket = parent, bucket on item and tree entry, duplicate-id and live-delete checks, storage required, compensation | the request, locked rows | objects at A1 addresses; items with buckets | **commit-refused** (nothing put) or **commit-rolled-back** (unnamed Puts released; if a release fails, the key stays as an unnamed object and is logged) | U1 |
| **U3** | Readers: R7 by item bucket, R8 by `(parent_id, location)`, a tree entry without `hash` reported as `add` | item, File row | bytes; change list | **no-address**: an item without a bucket answers "content address not recorded" | U1 (columns) |
| **U4** | Move: per-File copy, row update, release; folder re-parent; one transaction per request; fork-run guard; remove `Storage.Move` | sources, destination | rows and objects moved, or nothing | **move-aborted** (rows unchanged, copies released) or **source-retained** (move done, source release failed) | U1 |
| **U5** | Delete: rows, then release; folder delete removes the folder's commits and releases their objects | Files, folders | rows gone; unnamed objects gone | **object-retained**: rows gone, a release failed; logged, retry-safe. A refused row step (fork fence) leaves object and rows intact | U1 |
| **U6** | User delete and owner-gone repair use O2 with their removing sets; release objects named only by deleted items | the delete's File, commit and item sets | objects kept exactly when something outside the delete names them | **kept-on-error** (as U1); the existing row-transaction retry is unchanged | U1 |
| **U7** | Lab deploy: `--migrate`, residue cleanup, live e2e | merged U1-U6 | deployed binary, e2e output | **preflight-stop**: an unexpected old-layout row or a running task stops the deploy before any change | U1-U6 |

Notes per unit:
- Every code unit (U1-U6) also outputs its rebase record in the same commit as its pins: one entry in
  `docs/develop/go_lab_rebase_prompt.md` (next free number after L43) naming the rule it adds (A1-A3, O1-O5, the move
  order, the delete order) and its pins. Upstream owns all of these files, so each rule must survive a merge.
- U5 order for a folder: descendant File and folder rows first; then, in one transaction that locks the folder row,
  delete the folder row, collect the items of the commits with that `folder_id`, and delete those items and commits.
  The folder row goes first so that a commit waiting on its lock (`file_commit.go:383`) finds no folder and writes
  nothing; in the other order it would land after its history was deleted and be stranded. Releases come last.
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
| N4 | the only namer is in `excluding`: once a File id, once a commit id, once an item's File id | not named | each exclusion ignored (three mutants) |
| N5 | item with the same hash in another bucket | not named | bucket dropped from the item clauses |
| N6 | File with the same location under another parent | not named | `parent_id` dropped from the File clause |
| N7 | plain key equal to the tail of an `.objects` key; item names the hash | not named | item clauses applied to keys without the `.objects/` prefix |
| L1 | `release`, named | kept, zero `Remove` | predicate skipped |
| L2 | `release`, not named | removed | never removes |
| L3 | `release`, object already missing | no error | missing treated as failure |
| L4 | `release`, storage error on `Remove` | error, object intact | error swallowed |
| L5 **I** | a commit holds the bucket's folder lock with its item uncommitted; `release` of the same key runs | `release` waits, then keeps | `FOR UPDATE` on the bucket row removed |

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

`TestDeleteFolderLeavesNonemptyBucket` stays green (an untracked object is not touched). Skill-space delete has no pin
of its own: it calls `DeleteFiles` (`skill_space.go:575, :580`).

### U6 user delete and repair

| Pin | Shape | Expect | Mutant |
|---|---|---|---|
| K23-K26 | existing | green | — |
| UD1 | S17: another author's surviving item names `(F, S)` (new side) | kept | item clause not consulted by user delete |
| UD2 | the same through the old side | kept | old side ignored |
| UD3 | the only namers are commits and items the delete removes | released | exclusion sets not passed (object leaks) |
| UD4 | objects named only by deleted items, no File (history of the user's folder) | released; folder bucket removed | no release for item objects |
| UD5 | S18 control: X in F deleted, Y in B with the same content | `(B, S)` intact | — (closed by rule) |
| RP1 | owner-gone repair, an item names the object | kept, noted | repair keeps its own File-only check |
| RP2, RP3 | another File names it; nothing names it (existing cells) | kept; removed | — |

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
- Lock presence and order (L5, M11 and M16 are the only lock pins and need MySQL). Mover-against-mover ordering and
  the deadlock abort path are code-review checks; the compensation they lead to is pinned by C12 and M6.
- Mutation run: every mutant column above, before the code review, as in unit 1.

## 8. Production (fork) steps

For the ragflow_p1 session; nothing is changed there by the lab. File references are RC-164's, read at `bc722ac6b`;
the fork HEAD is now `f49881567` and lines may have drifted. Production data needs no repair (0 file-commit rows,
0 `.objects` keys).

1. **Schema.** `FileCommitItem` in `api/db/db_models.py` (`:1411-1435` in the vendored copy): add nullable
   `new_bucket`, `old_bucket` (`CharField(max_length=32, null=True)`) and the matching column migration.
2. **Predicate and release.** One function pair in `FileService`: `named(bucket, key, excluding)` with the three
   clauses of O2, and `release` that locks the bucket's folder row (`select … for_update()`), evaluates it and
   calls `STORAGE_IMPL.rm`. Every step below uses it; no path keeps its own check.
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
   is empty.
7. **User delete, joined tenants** (`file_service.py:692-`, `release_files_of_deleted_user_documents`): use the
   predicate with the delete's sets excluded. The owned-tenant path was not read exhaustively (RC-164).
8. **Dedup sites** (`file_service.py:338, :376, :415`): deferred with lab D9.
9. **Pins:** the fork cells of §7, one per cell, mutation-checked. The `remove_bucket` removal needs pin D7.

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
- **R2. Locks are verified by two integration pins only.** Lock order between commit and move is by review. The
  failure state is a 409 after compensation, not corruption, but its frequency under load is unknown.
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

## 10. Operator decisions needed

| # | Question | Default taken in this design |
|---|---|---|
| O1 | Q5: what a commit on a linked File does to its documents (re-parse, refresh, refuse) | deferred; no change |
| O2 | D5 in this unit (folder keeps its id) or deferred | in |
| O3 | Remove `Storage.Move` now | yes |
| O4 | A rename-only tree entry shows as `add` instead of `modify` in the changes view | yes |
