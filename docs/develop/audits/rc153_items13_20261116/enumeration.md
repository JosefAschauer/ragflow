# RC-153 items 1 and 3: enumeration (unit 3, for review)

Date: 2026-11-16. Tree: `spike/go-qdrant-rc1` at `7f82b1351` (RC-153 item 2 guard merged at `ed8fcf9e9`).
Scope: an enumeration only. No design, no code change. A fix direction appears only as a one-line pointer.

Every claim is **by reading** unless it says **ran**. Line numbers are HEAD lines.

Register drift: the register cites the commit `Put` at `file_commit.go:212`. At HEAD it is `:226`, because the RC-153
unit 1 guard added lines; upstream `origin/main` still has it at `:212`. The register cites `file_content.go:50-57` as
"the live read". That is the *fallback* `GetStorageAddress`. The primary live read is `handler/file.go:543` (§3). The
register is not edited here.

Terms:
- **commit object**: the object at `(commit.folder_id, ".objects/<sha256>")`.
- **commit folder**: the folder named in the commit route; it can be the File's parent or any ancestor of it.
- **namer**: anything that names a commit object: a File row through `(parent_id, location)`, a `file_commit_item`
  through `new_hash`/`old_hash` plus `commit.folder_id`, or a `tree_state` entry through `hash`/`location` plus
  `commit.folder_id`.

## 1. Impact checked

The CodeGraph CLI was run in `/home/jo/rf/ragflow_go`. Serena was **not** run, because the method values that matter
were found by literal sweeps; see the gaps below.

| Command (ran) | Result |
|---|---|
| `codegraph callers CreateCommit` | handler `FileCommitHandler.CreateCommit` (`handler/file_commit.go:195`); routes `POST /folders/:folder_id/commits`, `/workspaces/:workspace_id/commits`, `/datasets/:dataset_id/commits` (`router.go:485, :498, :512`) |
| `codegraph callers GetCommitFileContent` / `impact` | handler `:645`; routes `router.go:491, :504, :518` |
| `codegraph callers computeLiveFileHash` / `impact` | only `GetUncommittedChanges` (`file_commit.go:1318`), then the handler and the `/changes` routes |
| `codegraph callers removeFileObject` / `impact` | `deleteSingleFile` (`file_delete.go:80`), `removeFolderObjectsRecursive` (`:214`), so `DeleteFiles` (`:20`) |
| `codegraph callers DeleteFiles` | `FileHandler.DeleteFiles` (`handler/file.go:386`, route `router.go:469`); `SkillSpaceService.asyncDeleteSpace` (`service/skill_space.go:575, :580`) |
| `codegraph callers moveEntryRecursive` | `MoveFiles` (`file_folder.go:658`), itself (`:774`) |
| `codegraph callers MoveFiles` | `FileHandler.MoveFiles`, route `POST /files/move` (`router.go:470`) |
| `codegraph callers GetStorageAddress` | `FileHandler.Download` (`handler/file.go:549`) |
| `codegraph callers GetDocumentStorageAddress` | `StartParseDocuments` (`document_parse.go:128`), `GetDocumentPreview` (`document_artifact.go:257`), `DownloadDocument` (`document_crud.go:71`), `forkrun` `SourceBytes` (`ingestion/forkrun/store.go:120`), `newForkRunner` (`ingestion/service/fork_document.go:129`) |
| `codegraph callers ResolveDocumentStorage` | `readParserBinary` (`ingestion/component/parser.go:681`), `newPDFEngineFromUpstream` (`chunker/pdfcrop_cgo.go:48`), `acquireSource` (`vision_enhancement_cgo.go:291`) |
| `codegraph callers fetchTagSourceBytes` | `readTagSourceFile` (`tag_source.go:725`), `loadOrBuildTagFileIndex` (`:324`) |
| `codegraph callers SkillIndexerService.getFileContent` | `getSkillContentFromFolder` (`skill_indexer.go:638`) |
| `codegraph callers Download` | route `GET /files/:id` (`router.go:474`) |
| `codegraph callers cleanupFileReferences` | `deleteDocumentFull` (`document_crud.go:324`) |

Literal sweeps (ran, raw grep with no truncation, excluding tests):
- `.objects/` over `internal`, `cmd` and `vision_sidecar` (`*.go`, `*.py`):
  - Go has exactly two sites: `file_commit.go:223` (writer) and `:1502` (reader).
  - The only other hits are the vendored fork copy `vision_sidecar/vendor/api/db/services/file_commit_service.py:297,
    :330, :668, :690`. Whether the sidecar runtime serves that commit service was not traced. The lab file routes are
    Go (`router.go:465-519`).
- Storage `Remove/RemoveBucket/RemoveEmptyBucket/Move/Copy` callers outside `internal/storage` → each hit has a row in
  §4. Hits that were read are marked "read"; the others are "not traced".
- Storage `.Get(ctx` callers (raw sweep). The File-content hits are:
  - `handler/file.go:543, :556`, `skill_indexer.go:815`, `tag_source.go:847`;
  - `document_storage.go:54` (address from R4);
  - `document_artifact.go:267` and `document_crud.go:81` (address from R3);
  - `file_commit.go:1509, :1562`.

  The other hits are not File content: wiki `:1095`, downloads buckets `file_content.go:95, :145, :198`, dataset
  thumbnails/artifacts `document_artifact.go:63, :81, :157`, chunk images `chunk.go:1962`, dataset objects in the
  repair `linked_file_repair.go:545, :549`, the query gateway `server/api/fork_retrieval.go:151`, labdata
  `importer.go:1291`, and KV stores (`harness/*`, `server/variable.go`).
- `File.location` writers: the `"location":` / `["location"] =` / `Update("location"` keys, plus `Location:` struct
  fields and every `File` `UpdateByID`/`Updates` → §2.2.
- `FileCommit`/`FileCommitItem` users outside the commit service and handler → only `admin/user_delete.go:1018-1143`
  and DAO/migration.
- `git log -S'func ensureFilesInFolder'` (ran) → introduced by `33806977d` (#21795).

Live data (ran, read-only SELECT):
- Lab MySQL (`ragflow-go-stack-mysql-go-1`, `ragflow_go`): 0 `file_commit` rows, 0 `file_commit_item` rows, 0 File
  rows with `location LIKE '.objects/%'`.
- Production (`rf-mysql-1`, `rag_flow`, under `timeout`): 4 `file_commit` rows, all on folder id `kb1` dated
  2026-10-24, with no File row of id `kb1`, and 4 `add` items. All 4 items have `new_hash` NULL and `new_location`
  NULL. Their `content_after_location` is `.wiki_commits/…` with a `page_type_kwd`, so they are wiki page edits, not
  file commits. There are 0 File rows with `location LIKE '.objects/%'`.
- Lab: no commit rows, so nothing there can have been touched.
- Production: no conclusion is drawn.
  - A File location of 0 does not exclude earlier moves (M1 rewrites the location to a plain name, `file_folder.go:809-810`)
    or deletes.
  - Commit rows deleted by user delete leave no trace.
  - `.objects/*` keys in production folder buckets were not scanned (Q7).

Gaps:
- Serena `find_referencing_symbols` was not run. The storage methods are called through the `storage.Storage`
  interface; the sweeps above cover direct calls only.
- Calls through function values were found by literal search, not by type: `RemoveObj` (`fork_document.go:110`) and
  `p.Objects.Remove` (`forkrun/purge.go:113`).

## 2. Writers

### 2.1 Commit objects (`.objects/<sha>`)

| # | Writer | Bucket | Key | Transaction context | Evidence |
|---|---|---|---|---|---|
| W1 | `CreateCommit`, `add`/`modify` change | the **commit folder** (`folderID` from the route) | `.objects/` + sha256(content) | `storageImpl.Put` runs **inside** the DB transaction (`dao.DB.Transaction`, `:183`) but is not transactional itself. A later rollback leaves the object behind (RC-163). An existing key is overwritten with the same bytes. The `Put` is skipped when storage is not initialised (`if storageImpl != nil`, `:225`), yet the location, item and `tree_state` rows are still written (S28). Empty content stores an empty object (S27). | `file_commit.go:220-229` |

No other writer of `.objects/*` exists (sweep above).

Out of scope, a separate content-addressed store: `RecordPageEdit` → `storePageContent` writes
`(datasetID, ".wiki_commits/<sha256>")` (`file_commit.go:785-796`). Its reader is `readPageContent` (`:1088-1101`). No
File row names these keys; they live in the dataset bucket and go when `RemoveBucket(kb.ID)` deletes the dataset
(`service/dataset/crud.go:572`). Not part of items 1 or 3.

### 2.2 File.location and File.size of commit-written Files

| # | Writer | What it writes | Context | Evidence |
|---|---|---|---|---|
| L1 | `CreateCommit` `add`/`modify` | `location = ".objects/<sha>"`, `size = len(content)` on the File id. The File can be **anywhere in the commit folder's tree** (`ensureFilesInFolder`, `:591-`). The bucket is not recorded. | same transaction as W1; the row is locked by `lockedCommitFiles` (`:579-586`) | `:247-253` |
| L2 | `CreateCommit` `tree_state` entry | `{hash, location, name, size, status:"1", parent_id: <File.parent_id>}`. `parent_id` is the File's parent, **not** the bucket. | same transaction | `:255-269` |
| L3 | `CreateCommit` item | `new_hash`, `new_location = ".objects/<sha>"`; for `modify` also `old_hash`/`old_location` from the previous tree | same transaction | `:231-245` |
| L4 | `MoveFiles` → `moveEntryRecursive` (to another folder) | `parent_id = dest`, `location = <effective name>`, with a `_` suffix until the key is free in dest. A commit-written File loses `.objects/…`; commit items and `tree_state` still name `(commit folder, .objects/<sha>)`. | no transaction; the storage `Move` comes first, then `UpdateByID` | `file_folder.go:784-821` |
| L5 | `MoveFiles` rename with no `dest_file_id`, or a **file** whose explicit dest equals its current parent | `name` only; `location` and `parent_id` unchanged | no storage operation (`needStorageMove` false, `:784`) | `:664-677`, `:784` |
| L5b | `MoveFiles` on a **folder** with an explicit `dest_file_id` equal to its current parent plus a `new_name` | Not a rename. An explicit dest always goes through `moveEntryRecursive` (`:655-661`), and the name check passes (`:620-634`). `Query(newName, dest)` finds nothing, so `CreateFolder` makes a **new id** (`:762`). Every child goes through M1 and the source row is deleted (`:780`) (S26). | no transaction | `file_folder.go:620-661`, `:743-780` |
| L6 | commit `rename` | `name` only | commit transaction | `file_commit.go:304-311` |

The pre-commit object is never removed. An upload stores the File at `(parent_id, <unique name>)`
(`file_upload.go:128-160`). A later commit `add`/`modify` rewrites `location` (L1). Nothing removes the old upload
object, so it stays as an unnamed orphan (suspected leak, by reading).

Other `File.location` writers do not produce commit-written Files and are listed only for completeness:
- `file_upload.go:153-160` (LOCAL upload, bucket `lastFolder.ID`);
- `dao/file.go:665-675` and `dao/dataset_file_row.go:30-45` (knowledgebase Files);
- `linked_file_repair.go:777-800` (Document location plus a knowledgebase File);
- `service/user.go:231-239` and `admin/service.go:236-247` (root folder, empty location);
- `forkquery/labdata/importer.go:771-772` (knowledgebase folder);
- `sync_document.go:444-475` `updateSyncDocumentFile` (connector-synced documents' Files; read, not traced further).

More location writers, found by the sol r1 review (read):
- `addFileFromKB` (`document_upload.go:298-`, knowledgebase File for a document);
- labdata `mapFile` → `planFiles` (`forkquery/labdata/columns.go:266-270`, `importer.go:742-748`, imported File rows
  with their exported location).

None of these produces a commit-written File.

Parent writers that move no object:
- `initSkillsFolder` (`file_folder.go:210-232`) re-parents every child of a duplicate skills folder to the kept one
  (`UpdateByID(child, parent_id = keepID)`, `:225`) and moves no object (suspected D9, §7).
- `reparentAndDeleteFolder` (`dao/file.go:514-524`) does the same in one `UPDATE … SET parent_id = keepID WHERE
  parent_id = dupID`. Its callers are `InitDatasetDocs` (duplicate `.knowledgebase` folders, `:550-557`) and
  `newAFileFromDataset` (duplicate dataset entries, `:608-616`).
  - Those children are normally knowledgebase Files, read through `doc.kb_id` (R2-R4), so content reads are
    unaffected unless a LOCAL File sits under such a folder.
- Only **direct non-folder children** lose their object address. A re-parented child folder keeps its own id as its
  bucket, so its descendants are unaffected.
- Apart from `MoveFiles` and these two dedup paths, no writer changes a File's `parent_id` (sweep of `File`
  `UpdateByID`/`Updates`, ran; `reparentAndDeleteFolder` found by the review's CodeGraph pass).

Since `ed8fcf9e9`, G5 (`authorizeCommitTargets`, `file_commit.go:559-563`) admits only LOCAL Files as commit targets
(`IsLocalFileSource`: `""` or `"local"`, `entity/dataset.go:145-147`).
- `skill_space` is the source type of the skill-space **folder** row (`skill_space.go:279`), so G5 rejects that row,
  and G4 rejects it as a folder anyway.
- Skill Files uploaded into a space are LOCAL (`file_upload.go:163`), so the skill rows (R6, D9) apply to LOCAL Files
  under a skills folder only.

## 3. Readers of a File's content

| # | Reader | Bucket derived from | Key | Reached from | Item 1 effect for a File committed through an ancestor | Evidence |
|---|---|---|---|---|---|---|
| R1 | `FileHandler.Download`, primary read | `file.parent_id` | `file.location` | `GET /api/v1/files/:id` (`router.go:474`) | reads `(subfolder, .objects/<sha>)`: missing (unless that subfolder holds the same key by chance), then falls to R2 | `handler/file.go:539-544` |
| R2 | `FileService.GetStorageAddress`, fallback when R1's blob is empty | LOCAL: `file.parent_id`; other sources: `doc.kb_id` + `doc.location` | `file.location` / `doc.location` | R1 only (`handler/file.go:546-557`); needs a file2document row, else "file2document mapping not found" | same wrong bucket, so the handler answers `CodeServerError` ("Failed to retrieve file blob" or "Failed to get file storage address"); the HTTP status was not observed | `file_content.go:34-80` |
| R3 | `GetDocumentStorageAddress` | LOCAL File mapped to the document: `file.parent_id`; else `doc.kb_id` | `file.location` / `doc.location` | parse start, preview, `DownloadDocument`, fork-run source bytes (§1) | a committed LOCAL File linked into a dataset: parse, preview and download read the missing object | `document_crud.go:24-56` |
| R4 | `component.ResolveDocumentStorage` | same rule as R3 | same | parser input, PDF crops, vision enhancement (§1) | same as R3 for ingestion | `ingestion/component/document_storage.go:74-110` |
| R5 | `fetchTagSourceBytes` | `f.parent_id` | `f.location` | tag-file index / tag extraction (§1) | a committed tag-source File in a subfolder cannot be loaded | `tag_source.go:842-849` |
| R6 | `SkillIndexerService.getFileContent` | `file.parent_id` (falls back to the tenant id only if empty) | `file.location` | skill indexing of a skill-space folder (`skill_indexer.go:638`) | same, for committed skill Files in subfolders | `skill_indexer.go:797-818` |
| R7 | `GetCommitFileContent` (history) | the route `folderID`; the handler checks `commit.FolderID == folderID` (`handler/file_commit.go:640-643`) | `.objects/` + item `new_hash`, else `old_hash` | `GET …/commits/:commit_id/files/:file_id/content` (`router.go:491, :504, :518`) | correct bucket for every File of the commit (the bucket W1 wrote). It breaks only when the object was removed (§4). | `file_commit.go:1480-1515` |
| R8 | `computeLiveFileHash` (uncommitted-changes scan) | the **commit folder** (`folderID`), not `file.parent_id` | `file.location` | `GetUncommittedChanges` (`:1318`) → `GET …/changes` (`router.go:492, :505, :519`) | Runs only for Files with a live `tree_state` entry (`:1311-1329`); a never-committed upload goes to the `add` loop (`:1344-1351`) and is never hashed. Right bucket only when the latest content commit of that File went through this folder. Wrong bucket for a tree entry whose File holds a non-`.objects` location: a rename-only entry (`:317-321`) or a File moved within the tree after its commit (L4). Also wrong after a later commit through a subfolder (S5). Suspected D3/D4, §7. | `file_commit.go:1552-1569` |

Commit-history readers that read no object (metadata only):
- `DiffCommits` (`:1189-1285`) compares items and reads no object.
- `GetCommitTree` / `buildHierarchicalTree` (`:1377-1477`) prints `tree_state.location` but not the bucket.
- `GetFileVersionHistory` (`:1518-1549`) returns hashes only.
- `ListCommitFiles` (`:1184`) returns items only.

Dataset path: a commit-written File can be linked to a dataset.
- G5 refuses knowledgebase Files, but LOCAL Files can be linked with `POST /files/link-to-datasets`.
- `convertFiles` copies `doc.Location = file.Location` at link time (`document/file2document.go:256-258`), and R3/R4
  then resolve through the LOCAL File's `(parent_id, location)`.
- A commit after the link changes the File's `location` and `size`; the Document keeps the old `location` and `size`
  and is not re-parsed (open question Q5).

Bucket derivations in use for File content:
- (a) `file.parent_id`: R1, R2 (LOCAL), R3, R4, R5, R6;
- (b) the commit folder: W1, R7, R8;
- (c) `doc.kb_id`: R2, R3, R4 for non-LOCAL Files.

Item 1 is the mismatch between W1/L1 (b) and the (a) readers whenever the commit folder is not the File's parent.

## 4. Paths that move, copy or delete storage objects of Files

Column A: does the path account for **other Files** that name the same (bucket, key)?
Column B: does it account for **commit items or `tree_state`** that name it?

| # | Path | Object touched | A: other Files | B: commit history | Evidence |
|---|---|---|---|---|---|
| M1 | `MoveFiles` → `moveEntryRecursive`, file to another folder | `Move(file.parent_id, file.location → dest, name)` = Copy, then Remove source (`storage_common.go:63-79`; MinIO `minio.go:494-499`, S3 `s3base.go:353-359`). A missing source makes Copy return false; nothing is removed and `MoveFiles` fails with "move file failed at storage layer". | **No.** A root-level sibling committed with the same content loses its object (register item 3). | **No.** The commit object of a root-level File goes, so R7 fails for every commit naming that hash, even with no sibling. | `file_folder.go:784-811` |
| M2 | `MoveFiles` folder move | recreates the folder row with a **new id** (`CreateFolder`, `:762`) unless a same-named folder exists in dest; moves children through M1; deletes the source folder row (`:780`). The old bucket is never removed. | as M1, per child | **No.** The commit history of the moved folder (`file_commit.folder_id = old id`) is orphaned: `folderAccessible` needs the folder row (`handler/file_commit.go:137-147`), so the history becomes unreachable (suspected D5). | `file_folder.go:743-781` |
| M3 | `MoveFiles` rename without `dest_file_id`, or a **file** with an explicit dest equal to its parent | none | n/a | n/a | `:664-677`, `:784` |
| M3b | `MoveFiles` **folder** with an explicit dest equal to its parent plus `new_name` (L5b) | as M2: new folder id, children through M1, source row deleted | as M1 | **No** (D5) | `file_folder.go:655-661`, `:743-780` |
| M4 | `DeleteFiles` → `deleteSingleFile` → `removeFileObject` | `ObjectExists`, then `Remove(file.parent_id, file.location)` | **No.** A root-level committed sibling with the same content loses its object (suspected D1, same class as item 3). | **No.** It removes the object R7 reads. `file_commit*` rows are never deleted on this path. | `file_delete.go:64-105` |
| M5 | `DeleteFiles` → `deleteFolderRecursive` | M4 for each descendant, then `RemoveEmptyBucket(folder.id)`. That refuses a bucket that still holds objects (`minio.go:413-445`), e.g. history objects whose live File moved away or was re-committed. | No (as M4) | **No.** Commit rows of the deleted folder stay; objects that no File names keep the bucket alive (D7c). | `file_delete.go:143-233` |
| M6 | `SkillSpaceService.asyncDeleteSpace` → `DeleteFiles` | as M4/M5 | No | No | `skill_space.go:575-580` |
| M7 | Admin user delete (`lab/userdel-keep`, merged; pins K23-K26) | `Remove(file.parent_id, file.location)` for the user's Files | **Partly.** It keeps the object when any File **with the same `parent_id`** outside the delete names it (`:482-496`). | **No.** It ignores commit items of other authors that name the object. It deletes commits authored by the user or on the user's folders/datasets, and the items of the user's Files (`:1018-1024`, `:1137-1143`). | `admin/user_delete.go:474-511` |
| M8 | User delete, folder buckets | `RemoveEmptyBucket(file.id)` for owned folders without kept Files | n/a | Commit objects left behind keep the bucket (leak) | `admin/user_delete.go:513-532` |
| M9 | Upload rollback | `Remove(lastFolder.ID, location)` of the object just written | n/a (new key) | n/a | `file_upload.go:171-172` |
| M10 | Commit `delete` operation | none. Tombstone in `tree_state` only; refuses a live File (`ErrDeleteLiveFile`) | n/a | n/a | `file_commit.go:271-302` |
| M11 | Commit rollback (RC-163) | none. Objects already `Put` stay. | n/a | n/a | `file_commit.go:226`, `:326-328` |
| M12 | Linked-file repair, owner-gone entry (`RepairLinkedFiles` → `applyLinkedFileRepair` → `applyRepairEntry` → `releaseOwnerGone`). Applies to LOCAL Files with no mapping whose tenant and creator rows are both gone (`:428-457`). | `ObjectExists`/`Remove(file.parent_id, file.location)`, then `RemoveEmptyBucket(parent)` once no File row names the folder | **Partly.** Same-`parent_id` File check (`:660-662`), as M7. | **No.** Commit items are not counted. | `linked_file_repair.go:651-700` (read) |

Out of scope (read unless marked otherwise):
- **Document delete** `cleanupFileReferences` (`document_crud.go:579-650`) removes `(kbID, file.location)` only for
  knowledgebase Files. LOCAL Files are unlinked only (`:629-631`).
- **User delete, document objects and dataset/downloads buckets** `admin/user_delete.go:415-455` use
  `(document.kb_id, document.location)`, `RemoveBucket(dataset.id)` and `RemoveBucket(<tenant>-downloads)`; no
  file-manager folder bucket is involved. A dataset bucket is not a commit folder's bucket, because commit folders
  are File ids.
- **Linked-file repair copy** `linked_file_repair.go:751` copies between dataset buckets (`e.OwnerDataset → e.Dataset`).
  The `:677`/`:694` removals are M12.
- **Dataset delete** `RemoveBucket(kb.ID)` at `dataset/crud.go:572` uses the dataset bucket (not traced beyond the
  call).
- **Fork purge** `forkrun/purge.go:100-115` removes `datasetObject(kbID, …)` keys (read).
- **Fork derived objects** `fork_document.go:110-111` (`RemoveObj`): its callers inside `forkrun` were **not traced**.
  Assumed to be dataset-bucket derived objects; to be confirmed.
- **Chat uploads** `chat_session.go:455-470` remove `(bucket, fileID)` of chat upload blobs; the bucket variable was
  not traced, and these are not File rows.
- **Chunk images** `chunk.go:2032, :2064` are not File objects (not traced).
- **Labdata** `forkquery/labdata/importer.go:1320-1338` undoes the import journal's own object writes (read). `export.go:1039,
  :1083` stat and copy documents' `(kb_id, location)` (not traced further). It is a lab migration tool.
- **Document upload / sync** `document_upload.go:105-173, :396-404` and `sync_document.go:364` use dataset buckets
  (`kb.ID`; not traced further).
- **Garbage collection**: none exists. Nothing removes `.objects/*` by reference count, and only user delete deletes
  `file_commit`/`file_commit_item` rows (sweep in §1).

## 5. Input shapes

F is the commit folder. B and C are subfolders (F/B, F/B/C). G is another folder. S is a content hash.

| # | Shape | Current code, by reading | Defect? |
|---|---|---|---|
| S1 | File X directly in F, committed through F | W1 `(F, .objects/S)`, L1 `X.location`. R1 reads `(F, .objects/S)`: ok. R7 ok. R8 ok. | no |
| S2 | X in F/B (depth 1), committed through F | Object at `(F, .objects/S)`. R1/R2 read `(B, .objects/S)`: missing, so the download answers `CodeServerError`. R3/R4/R5/R6 fail the same way. R7 ok. R8 reads `(F, …)`: ok, so the changes view reports nothing wrong. | **yes, item 1** |
| S3 | X in F/B/C (depth 2), committed through F | as S2, reading `(C, .objects/S)` | **yes, item 1** |
| S4 | Tenant root R as the commit folder (`parent_id = id`), X directly in R | as S1. X in a subfolder of R: as S2. The `/changes` scan on R does not terminate (RC-157). | item 1 for subfolders; RC-157 |
| S5 | X in F/B committed through F, then through B (nested commit folders), with S2 **not present** in F's bucket | The F commit writes `(F, .objects/S1)`; the B commit writes `(B, .objects/S2)` and `X.location = .objects/S2`. R1 is ok after the B commit. F's R8 reads `(F, .objects/S2)`: missing → hash "" → no `modify` reported, so F's changes view does not see B's commit. If `(F, .objects/S2)` exists (e.g. from another File), R8 hashes it and reports `modify` correctly. | **yes, suspected D4** (conditional) |
| S6 | X uploaded into F/B, moved to F root, then committed through F | M1 moves `(B, name) → (F, name')`; the commit then writes `(F, .objects/S)`. As S1. | no |
| S7 | X in F root, committed, then moved to G | M1 copies `(F, .objects/S) → (G, name)` and removes `(F, .objects/S)`. X ok. R7 for every commit naming S in F fails. | **yes, item 3 (history)** |
| S8 | X in F/B committed through F, then moved to G | M1 Copy of `(B, .objects/S)` fails (missing). `MoveFiles` errors; X cannot be moved. | **yes, consequence of item 1** |
| S9 | Folder F/B holding S8's X is moved | M2 creates the dest folder, moves earlier children, then fails on X. The source folder is not deleted, and earlier children are already in the new folder. No rollback. | **yes, suspected D6** (partial move) |
| S10 | X and Y both in F root, same content S, committed | Both name `(F, .objects/S)`. Moving X (M1) or deleting X (M4) removes it: Y's R1 fails and R7 fails for both. | **yes, item 3 (move) and D1 (delete)** |
| S11 | X in F root and Y in F/B, same S, committed through F | Both commit items name `(F, .objects/S)`. Y's live read already fails (S2). Moving or deleting X removes `(F, .objects/S)`, so Y's history read fails too. | **yes, items 1 and 3** |
| S12 | X in F root and Y in G root, same S, each committed through its own parent | `(F, .objects/S)` and `(G, .objects/S)` are separate objects; there is no sharing across buckets. | no |
| S13 | Commit-history read after a move (S7) | R7 `(F, .objects/S)` → "failed to read file content from storage". | **yes, item 3** |
| S14 | Commit-history read after X (F root) is deleted (M4) | as S13 | **yes, D1** |
| S15 | X in F/B, committed through F, then deleted (M4) | `removeFileObject` checks `(B, .objects/S)`: missing, it warns and keeps nothing to remove. `(F, .objects/S)` stays, so R7 still works. | no new loss (item 1 already applies) |
| S16 | User delete removes X (F root); Y in F root, same S, survives | K24-K26 keep the object (Y has the same `parent_id`). | no |
| S17 | User delete removes X (F root, `.objects/S`). Another File Y once had content S: Y was moved or deleted, so no File names the object any more, but Y's item survives in a commit by **another author** on a folder **outside** the delete. | Items for X itself go with X (`user_delete.go:1140-1142`), as do commits by the user or on the user's folders (`:1018-1024`, `:1137`). Y's surviving item still names `(F, .objects/S)`; the object is removed and Y's R7 fails. | **yes, suspected D2** |
| S18 | User delete removes X (F root); Y in F/B, same S, committed through F | Y's `parent_id` is B, so the same-`parent_id` check does not see it. The object goes, and Y's R7 fails. | **yes, D2** |
| S19 | X committed (F root), then the folder F is deleted | M5 removes the live objects; `RemoveEmptyBucket(F)` fails while history-only objects remain. `file_commit` rows stay, unreachable. | **D7c** (suspected) |
| S20 | Commit folder F itself moved (M2) | F gets a new id; its history stays under the old id, unreachable. Root-level commit objects are moved out (M1), the rest stay in the old bucket. | **yes, D5 (suspected)** |
| S21 | Commit-written File linked to a dataset, X in F/B | R3/R4 read `(B, .objects/S)`: parse, preview and download fail. | **yes, item 1** |
| S22a | X never committed, anywhere in F's tree; `GET /folders/F/changes` | No `tree_state` entry, so R8 is not called and X is reported as `add` (`:1344-1351`). | no |
| S22b | X in F root with only a commit `rename` in F's history (entry without `hash`, `:317-321`) | R8 reads `(F, <upload name>)`, the right bucket, and hashes the bytes. The committed hash is "", so X is reported as `modify` on every scan. | **yes, suspected D3** |
| S22c | X in F/B with only a commit `rename` in F's history | R8 reads `(F, <upload name>)`: missing → "" → nothing is reported. If F holds an object with that name, those bytes are hashed and a false `modify` is reported. | **yes, suspected D3** |
| S22d | X committed in F root, then moved to F/B (within F's tree) | L4 sets `location = <name>` in B. R8 reads `(F, <name>)`. If it is missing → "" → the move does not show in the changes view, which is acceptable for unchanged content. If it exists, R8 hashes those bytes and can report a false `modify`. One such object is X's own stale pre-commit upload object, which commits never remove (§2.2). | **suspected D3** (false positive only) |
| S23 | Rows a dataset-route commit rewrote before `ed8fcf9e9` (G5 absent) | knowledgebase Files with `.objects/…` locations. Lab: none (no commit rows). Production: 0 File rows with an `.objects/` location, but no conclusion is drawn (§1, Q7). | lab none; production open (Q7) |
| S24 | Same File, two changes in one commit | RC-163 (500 plus orphan objects) | RC-163 |
| S25 | Concurrent commits on F | RC-158 (lost `tree_state` entries) | RC-158 |
| S26 | Folder sent with an explicit `dest_file_id` equal to its parent plus `new_name` (L5b/M3b) | Not a rename: new folder id, every child through M1, source row deleted. History is orphaned (D5), and root-level commit objects go through M1 (item 3). | **yes, D5 and item 3** |
| S27 | `add`/`modify` with empty content (`Content` is `omitempty`, `entity/file_commit.go:90`) | W1 stores an empty object. R1 treats a zero-length blob as a failure (`handler/file.go:547-565`), even in S1's correct bucket. An empty upload behaves the same, so this is not commit-specific. | Low, not commit-specific |
| S28 | Storage not initialised during a commit | `Put` is skipped (`file_commit.go:225`), but the location, item and `tree_state` rows are committed and name an object that was never written. | Low |
| S29 | Commit concurrent with a `MoveFiles` of the same File | `MoveFiles` reads the File with `dao.DB`, without a transaction or row lock (`file_folder.go:539`). `CreateCommit` locks the row only inside its own transaction (`file_commit.go:183-187`, `:579-585`). The move can copy the old upload bytes from the old location, and its `UpdateByID` (`file_folder.go:818`) then overwrites the committed `.objects/` location after the commit returns. Race not run. | **suspected** (Q9) |
| S30 | One `MoveFiles` with several unrelated sources; a later one fails | Each source is moved in turn and the first error returns (`file_folder.go:655-661`). The earlier sources stay moved while the request reports failure. | **yes, D6** |

## 6. Upstream status

What was checked (ran):
- Local `origin/main` is `f9a53a377` (2026-11-13). It has the same sites:
  - `file_commit.go:209-212` (`Put(ctx, folderID, ".objects/"…)`);
  - `:1334-1341` (R7);
  - `:1394` (R8);
  - `file_folder.go:805` (M1);
  - `file_delete.go:84` (M4).
- `git log HEAD..origin/main` on those files shows `085dc5e88` (#22212, error messages), `5cc37f896` (#22291, audit
  hooks) and `f9a53a377` (#22350, MinIO health). None touches the bucket, key or sharing logic.
- #21795 (`33806977d`, scope commit changes to the folder tree) and #21796 (`0d159a974`, record deletions without a
  status column) are both ancestors of HEAD (`git merge-base --is-ancestor`, ran).
  - #21795 introduced `ensureFilesInFolder` (`git log -S`, ran). It admits Files anywhere in the tree, which is the
    reach item 1 depends on.
  - Neither PR changes item 1 or item 3.
- The remote tip `5f6d04c8` (`git ls-remote`, ran) was **not fetched**. The GitHub API commit lists since 2026-11-06,
  per path (ran):
  - `file_commit.go`: none;
  - `file_delete.go`: none;
  - `file_folder.go`: only `085dc5e88`;
  - `handler/file.go`: `871411831` (2026-11-16, audit request hooks; its patch touches only operation-log lines near
    the storage errors).
- PR search, two keyword queries through the GitHub search API (ran): no PR addressing item 1 or 3 was found by these
  searches.
  - Open PR #20966 ("compare and read complete commit snapshots", head `72b13c5c`) changes R7 to read
    `storageImpl.Get(ctx, commit.FolderID, file.Location)` from `tree_state`. It still uses the commit-folder bucket,
    so it fixes neither item.
  - It will conflict with any lab change to `GetCommitFileContent`/`DiffCommits`.
  - It also documents a further upstream defect: `DiffCommits` compares items, not snapshots, and R7 needs an item in
    the exact commit (upstream issue #20963).
- Fork, by reading (`/home/jo/rf/ragflow_p1` at `bc722ac6b`): the same shape.
  `api/db/services/file_commit_service.py:297-301, :330-343` puts to `(folder_id, ".objects/<hash>")` and sets
  `location`. The history reads at `:668-672, :690-693` use `folder_id`. The fork move/delete paths were not checked.

## 7. Open questions and further suspected defects

Open questions for the design:
- **Q1. Addressing rule, live and historical.** Where does a commit object live: the File's parent (one object per
  parent), or the commit folder with the bucket recorded on the File? This decides R1-R6 against R7/R8. The same rule
  must also fix how each **item** and **`tree_state` entry** stores its object's address (`file_commit.go:244-268`,
  read at `:1502-1509`). Today history implies `(commit.folder_id, .objects/<hash>)`, which stays resolvable only while
  that object is never moved. A bucket on the live File alone does not keep historical versions addressable after
  moves or nested commits. One line: one derivation for every reader, live and historical.
- **Q2. Who counts as a namer.** Do commit items and `tree_state` keep their object alive (history retention), or is
  history best-effort? The rule must reach every remover: M1, M3b, M4/M5, M6, M7, M12 and the dedup re-parents (D9).
- **Q3. When may a move remove the source object?** The code already re-keys into the destination
  (`file_folder.go:795-810`). The open points are separate from that destination key:
  - whether the source may be removed while another File, item or `tree_state` entry names it;
  - how history references stay resolvable after the move.
- **Q4. Folder move and folder rename with an explicit dest (M2, M3b/S26).** Should they keep the folder id, so
  history survives? Today both re-create the row.
- **Q5. Linked datasets.** Should a commit to a LOCAL File linked into datasets trigger a re-parse or refresh
  `doc.location`/`size`? Today it does neither (S21; RC-159 is the rename sibling). Also decide what happens when a
  commit lands while that document is being parsed: the parse reads the File's current `(parent_id, location)` through
  R3/R4 (`forkrun/store.go:120-124`, `document_crud.go:43-47`), so the source can change mid-run.
- **Q6. GC.** Keep three things apart:
  - objects retained because history names them (policy, decided by Q2);
  - truly unnamed objects (the pre-commit upload object, RC-163 rollback objects, S28 rows without an object);
  - objects and rows stranded by a folder delete or move.

  Which of these should a sweep remove?
- **Q7. Repair scope.** Lab: no commit rows, so there is nothing to repair.
  - Production holds 4 commit rows on folder `kb1` (no File row with that id) and 4 `add` items with `new_hash` and
    `new_location` NULL.
  - Their `content_after_storage = minio`, `content_after_location = .wiki_commits/…` and `page_type_kwd`
    (concept/entity) show they are **wiki page-edit commits** (`RecordPageEdit` shape, `file_commit.go:701-740`), not
    file commits (read-only SELECT, ran). So they name no `.objects` object.
  - Still owed before deciding there is no repair unit: a read-only scan of production folder buckets for
    `.objects/*` keys, to find any file-commit objects whose rows were since deleted.
- **Q8. Production parity.** Does the fork's Python move/delete (`file_api_service.py`) have M1/M4? Not checked. The
  vendored `file_commit_service.py` establishes only the commit layout. This check is required before any parity
  claim.
- **Q9. Coordination and recovery.** RC-158 serialises commit against commit only.
  - `MoveFiles` and `DeleteFiles` read File rows without a lock (`file_folder.go:539`) and change storage outside any
    transaction (`:805-819`). `CreateCommit` locks rows inside its transaction (`file_commit.go:183-187`, `:579-585`).
    How are commit, move and delete of the same File or folder ordered (S29)?
  - How does a partial storage/DB failure recover: D6, D8, S30 and RC-163?

Further defects, all **suspected, by reading**:
- **D1.** `DeleteFiles` (M4) removes a commit object that sibling Files and commit history still name (S10, S14).
  Same class as item 3, but not in the register. Reached from `DELETE /api/v1/files` (`router.go:469`) and from
  skill-space delete (M6).
- **D2.** User delete (M7) and the owner-gone repair (M12) check sharing only among Files with the same `parent_id`.
  Commit items, and Files in subfolders committed through an ancestor, are not counted (S17, S18).
- **D3.** `computeLiveFileHash` (R8) reads `(commit folder, file.location)` for every committed tree entry whose File
  is live.
  - A rename-only entry at the folder root is reported as `modify` forever, because it has no committed hash (S22b).
  - Subfolder entries without a `.objects` location read the wrong bucket (S22c, S22d).
- **D4.** Nested commit folders: a commit through B makes F's changes view blind to it (S5).
- **D5.** A folder move, and a folder "rename" sent with an explicit dest equal to the parent, re-create the folder with
  a new id and orphan its commit history (S20, S26).
- **D6.** A folder move that fails part-way, or a multi-source move whose later source fails, leaves a partial move with
  no rollback (S9, S30).
- D7 is split into three parts:
  - **D7a** (policy, not a defect yet): objects that history names are kept with no lifetime rule; this depends on Q2.
  - **D7b** (confirmed orphans, by reading): pre-commit upload objects (§2.2) and RC-163 rollback objects, which nothing
    names and nothing removes.
  - **D7c** (stranded, by reading): after a folder delete (S19) or move (S20, S26), commit rows and history objects
    stay but are unreachable, and `RemoveEmptyBucket` refuses the bucket.
- **D8.** `moveEntryRecursive` moves the object before `UpdateByID` (`file_folder.go:805-821`). A failed row update
  leaves the File naming a removed source. `moveWithRollback` (`storage_common.go:63-79`) covers only a failed source
  removal, not this later row-update failure.
- **D9.** Two dedup paths re-parent the children of a duplicate folder without moving their objects:
  - `initSkillsFolder` (`file_folder.go:221-231`);
  - `reparentAndDeleteFolder` (`dao/file.go:514-524`, from `InitDatasetDocs` and `newAFileFromDataset`).

  Only **direct non-folder children** are affected: each then reads `(keepID, location)`, where its object is not.
  Re-parented child folders keep their own bucket. For the DAO path, the children are normally knowledgebase Files read
  through `doc.kb_id`, so it matters only for LOCAL Files under such a folder. This is not commit-specific; it has the
  same bucket-derivation class and is upstream shape (fork not checked).
- Upstream #20963 (via PR #20966): history diffs and reads use items, not snapshots.

## 8. Review response (sol r1, `enumeration_review_r1_sol.md`, `59fb4885e`)

Each finding was checked against the code before it was applied.

Applied:
- **F2.** `reparentAndDeleteFolder` and its callers were read (`dao/file.go:514-524, :550-557, :608-616`); added to
  §2.2 and D9. `addFileFromKB` and labdata `mapFile`/`planFiles` were added as location writers.
- **F3.** Read at `file_folder.go:620-661, :743-780`; added as L5b, M3b and S26.
- **F5.** Read at `user_delete.go:1018-1024, :1137-1142`; S17 rewritten so the namer is a surviving item of another
  File. D2 names M12.
- **F6.** The stale pre-commit upload object was added to S22d.
- **F7.** S5 and D4 are now conditional on S2 being absent from F's bucket.
- **F8.** D5 covers the S26 variant.
- **F9.** D6 covers multi-source moves (S30).
- **F10.** D7 split into D7a/D7b/D7c.
- **F12.** D9 is limited to direct non-folder children and names both dedup paths.
- **F13.** The production "untouched" conclusion was dropped (§1, S23, Q7).
- **F14.** Q1 now covers historical addressing; Q2 lists every remover; Q3 is reframed around the source object's
  lifetime; Q4 includes S26; Q5 adds a commit during a parse; Q6 separates the three classes; Q8 is a required parity
  check; Q9 was added.
- **F15.** Added S26-S30, the W1 conditional `Put`, and the G5/`skill_space` precision in §2.2.

Partly disputed:
- **F13 / the coordinator's Q7 instruction** asked for an object-existence check of the 4 production `add` items at
  `(kb1, .objects/<new_hash>)`. Read-only SELECT (ran, under `timeout`) shows all four have `new_hash` NULL, with
  `content_after_storage = minio`, `content_after_location = .wiki_commits/…` and `page_type_kwd` set. They are wiki
  page-edit commits (`RecordPageEdit`), not file commits, so there is no `.objects` key to check.
- The remaining production check is a scan of folder buckets for `.objects/*` keys (Q7). I agree that no "untouched"
  claim is made.

Not applied (no change needed): F1, F4, F11 (confirmed; F11's distinction from `moveWithRollback` was added to D8).
