# RC-153 item 2 + RC-149 residual: file-commit authorisation, enumeration

Unit 1 of `handover_20261116_lab_next.md`, step 1 (impact analysis and enumeration). Lab branch
`spike/go-qdrant-rc1` at `826377818`; fork `/home/jo/rf/ragflow_p1` read only. Nothing built or run (the P5 U2 GPU
gate is armed). This file is the input to the security plan, which goes to Claude-Mythos-5-2 (`Mythos_session`).

Evidence tags: **READ** = span read directly; **TRACED** = followed through CodeGraph or grep, body not fully read;
**INFERRED** = reasoned, not read. Explorer findings are tagged as the explorer reported them; the main session
re-read the items marked (M).

## 1. Verdict

- **Severity settled (READ + TRACED): same-tenant write escalation.** Every active member of a tenant gets Read and
  Create on the tenant's root folder. The commit route asks only for Read on the commit folder, and
  `ensureFilesInFolder` accepts any File whose parent chain reaches it. So a normal member can POST a commit on the
  owner's root folder and rewrite `location` and `size` (add/modify) or `name` (rename) of every File in the tenant
  tree, including other members' folders and `knowledgebase`-source Files.
- **Not cross-tenant at the folder level:** another tenant's folders are denied on every route (§3). File rows are not
  tenant-bound inside a tree, though: `MoveFiles` never compares source and destination tenant and creates merge
  folders with the source's tenant (`file_folder.go:745, :762`). So a user holding Update on a tenant-B File and Create
  in tenant A can place it in A's tree, and every A member can then rewrite it with a root commit (review r1 R1).
  `ensureFilesInFolder` checks parent ids only.
- **Root id is discoverable (review R4, READ):** `GET /api/v1/files?tenant_id=<T>` without `parent_id` passes the
  TenantMember check and returns T's root as `parent_folder` (`handler/file.go:88-91`, `file_folder.go:49-74,
  :149-150`).
- **Read disclosure too (review R6):** through Read on the root, any member reads commit history, trees and committed
  content at the root (`handler/file_commit.go:256, :364, :439, :578, :629`), although `ListFiles` filters by per-File
  Read. Where else target File ids come from (document and dataset APIs) is not traced.
- **Reference rule the commit path skips:** move and rename check `OperationUpdate` on every source File, and for a
  folder on every descendant (`checkFileTreeAccess`). Commit checks no per-File permission at all.
- **RC-149 residual (READ):** no writer in Go refuses `knowledgebase`-source Files for rename, move or commit. Only
  delete skips them, and silently.
- **Lab Python path:** the vendored fork commit API is not served in the lab. The sidecar has no HTTP app and refuses
  to import `api.apps` (`vision_sidecar/canonical_answer.py:304`, READ (M)). The fork side (§8) is a separate unit.

## 2. Impact (CodeGraph)

| Symbol | Callers | Tests |
|---|---|---|
| `FileCommitHandler.folderAccessible` `internal/handler/file_commit.go:137` | 8 handler methods (§4) | `internal/handler/file_commit_test.go` |
| `FileCommitHandler.CreateCommit` `handler/file_commit.go:170` | routes `router.go:485, :498, :512` | same |
| `FileCommitService.CreateCommit` `internal/service/file/file_commit.go:125` | only `handler/file_commit.go:195` (non-test) | `file_commit_authorization_test.go`, `file_commit_delete_test.go` |
| `authorizeCommitFiles` `file_commit.go:351` | only `file_commit.go:173`, inside the transaction | same |
| `ensureFilesInFolder` `file_commit.go:423` | only `authorizeCommitFiles` | same |

`RecordPageEdit` (wiki page commits) writes `FileCommit` rows with `FolderID = DatasetID` and does not reach
`authorizeCommitFiles`. Callers: `handler/dataset_artifact.go:178` (dataset Read via `datasetOwner`, `:72`) and
`internal/ingestion/knowledge_compile/writer.go:416` (TRACED). It writes no File row, so it is outside this unit.

## 3. Routes that reach `CreateCommit`

All sit behind `AuthMiddleware` (`router.go:256`). `ToggleFile`/`ToggleDataset` are allow-all open-source stubs
(`router/stub.go:48, :50`).

| Route | Folder resolution | Checks before the service |
|---|---|---|
| `POST /api/v1/folders/:folder_id/commits` (`router.go:485`) | URL param (`commitFolderID`, `file_commit.go:149-154`) | `folderAccessible`: Read on Folder |
| `POST /api/v1/workspaces/:workspace_id/commits` (`router.go:498`) | same | same |
| `POST /api/v1/datasets/:dataset_id/commits` (`router.go:512`) | `CommitFolderResolver` (`:81-112`): dataset Update for POST (`:92-98`), then `resolveDatasetFolderID` (`:115-130`): first File with `name = kb.Name`, `tenant_id = kb.TenantID`, `source_type = knowledgebase`, `type = folder` | dataset Update, then `folderAccessible` |

Which folders a caller can address (READ unless marked):

| Folder | Owner in the permission model | Who passes `folderAccessible` |
|---|---|---|
| Tenant root (`ParentID == ID`, `dao/file.go:218-225`) | `VisibilityTenant`, `TenantRequirement TenantMember`, tenant operations `[Read, Create]` (`permission/database_source.go:1253-1262`, READ (M)) | **every active tenant member** |
| `.knowledgebase` folder (`dao/file.go:563, :601-630`) | `CreatedBy` = tenant id = owner's user id (`service/user.go:232-240`); no `file2document` link, so private | owner only |
| Dataset folder (`dao/file.go:628, :671`) | same | owner only; on the dataset route a team member passes dataset Update and then fails the folder Read with 404 |
| A member-created folder | `CreatedBy` = that member, private (`file_upload.go:158`, `dao/file.go:409-415`) | that member only. Ownership short-circuits membership (`policy.go:590-597`), so **a former member keeps every owner operation, commits included, on folders they created** (review R2b) |
| Another tenant's folder | — | nobody. A non-root folder is private and is denied before any membership check; only the root and dataset-shared rows reach `checkTenantForUser` (`policy.go:472-487`) |

Side finding (INFERRED, owner-only, low): `resolveDatasetFolderID` matches by name with no parent constraint, and
`CreateDataset` reserves no names (`service/dataset/crud.go:70-80`). A dataset named `.knowledgebase` would resolve to
the `.knowledgebase` folder itself.

## 4. `folderAccessible` callers

Only `CreateCommit` (`:183`) writes. The other seven read: `ListCommits :256`, `GetCommit :364`,
`ListCommitFiles :439`, `DiffCommits :489`, `GetUncommittedChanges :540`, `GetCommitTree :578`,
`GetCommitFileContent :629`. `GetFileVersionHistory` (`:662`) checks Read on the File itself. **A change to the
helper itself reaches seven read routes;** a write check belongs on the write route or in the service.

`GetUncommittedChanges` on a root folder recurses without bound (`collectAllFilesRecursive`, `file_commit.go:1189`;
`ListFolderByParentID` returns the self-parented root). Registered as **RC-157**. A plan must not reuse that scan.

## 5. Permission semantics (READ (M), `internal/permission`)

- `resolveResourceForUser` (`policy.go:572-633`): the owner gets `OwnerOperations`. On a tenant-visible resource a
  member gets `TenantOperations` (or the creator's). On a shared resource a listed user or tenant member gets
  **`OwnerOperations`** (`resourceAccess`, `policy.go:765-767`).
- `fileResource` (`database_source.go:1226-1268`):
  - root folder: tenant-visible; owner gets every operation, members get Read and Create;
  - any other File or Folder: private to `CreatedBy` (falling back to the tenant owner), or shared when the File is
    mapped by `file2document` to a dataset. Then the dataset owner and, for a team dataset, the dataset's tenant
    members get the full owner operation set (Read, Create, Update, Delete, Share, Run, Use).
- Consequence for the fix: per-File `Update` is not stricter than today for linked Files. A team member of a dataset
  that maps a LOCAL File already holds Update and Delete on it through every file route. This is a
  separate, pre-existing policy question (finding F3, §10).
- `NewLockingDatabaseChecker(tx)` (`database_source.go:42`) exists for checks inside a transaction.

## 6. Shape of the target rows (READ (M), `service/file/file_commit.go`)

| Shape | Today |
|---|---|
| File in the folder tree, LOCAL | accepted for add/modify/rename |
| File in the folder tree, `source_type = knowledgebase` | accepted; location/size or name diverge from the document (breaks RC-146 I1: blob at `(doc.kb_id, doc.location)`) |
| A subfolder (`type = folder`) | accepted: add/modify sets `location`/`size` on a folder row; rename renames it. No `Type` check on File rows |
| The commit folder itself | accepted: `ensureFilesInFolder` skips `id == folderID` (`:430-431`), and `commitFileInFolder` returns true (`:485`). With the root as commit folder this renames or re-locates the root row |
| File outside the tree | refused (`ErrPermissionDenied`, `:476`), pinned |
| Delete of a File live inside the commit subtree | refused (`ErrDeleteLiveFile`, `:276-282`), pinned |
| Delete-only ID present in previous tree state | accepted without an ancestry check, even when the File is live elsewhere or its row is gone (`:387-405`); pinned by `TestCreateCommit_AllowsDeleteOfFileOutsideFolder`. Delete writes no File row, only the tombstone |
| Delete-only ID absent from previous tree state | refused (`:401-403`), pinned |
| File whose `tenant_id` differs from the folder's tenant (placed there by a move, R1) | accepted: the ancestry check reads parent ids only |
| Rename target | validated for runes and length (`normalizeCommitRenames :109-122`); **no sibling-name collision check** |
| add/modify blob | written to bucket `folderID` (`:212`); the live read uses `(file.parent_id, location)` (RC-153 item 1, its own unit) |

## 7. Other writers of `File.location`, `size`, `name`, `parent_id` (explorer, READ unless marked)

| Writer | Route | Permission | Source/type gate |
|---|---|---|---|
| Commit add/modify/rename `file_commit.go:234-237, :295` | §3 | folder Read only | none on File rows |
| `MoveFiles` rename-only `service/file/file_folder.go:671` (+ `renameLinkedDocuments :674`) | `POST /api/v1/files/move` (`router.go:470`) | `checkFileTreeAccess` Update on each source and its descendants (`:559`; `access.go:25-62` READ (M)) | none |
| `moveEntryRecursive` `file_folder.go:762-818` | same | Update on sources, Create on destination (`:574`) and merge target (`:756`) | none |
| Upload `file_upload.go:28-163` | `POST /api/v1/files` (`router.go:467`) | Create on parent folder (`:55`), parent tenant match (`:52`) | creates LOCAL rows only |
| Delete `file_delete.go:41-50` | `router.go:469` | Delete on each File | skips `knowledgebase` silently (`:48`); refuses roots (`:38`) |
| Document rename to File `document/document_dataset_update.go:933` | dataset document update | INFERRED dataset Update | none |
| Connector sync `document/sync_document.go:469` | none (sync) | none found | none |
| Dataset rename `dataset/update.go:524` | dataset update | not traced | selects the dataset folder |
| Folder de-duplication `dao/file.go:514-518`, `file_folder.go:225` | none (init) | none | none |
| Link `document/file2document.go:113-203` | `POST /api/v1/files/link-to-datasets` (`router.go:471`) | Read on each File, Update on each dataset | `knowledgebase` Files are linked by copy |

Not swept: raw SQL (`UPDATE file`, `Exec`) or `Save(&file)` outside the packages above.

Source types (READ): `entity.FileSourceLocal = ""`, `entity.FileSourceKnowledgebase = "knowledgebase"`
(`entity/dataset.go:137-138`); duplicate `FileSourceDataset` (`service/file/file.go:78`); `"local"` also treated as
local (`linked_file_repair.go:426`). `knowledgebase` Files sit directly under their dataset folder under
`.knowledgebase` under the root (`dao/dataset_file_row.go:25-47`, `document_upload.go:244, 290, 324`).

## 8. Fork (ragflow_p1, READ by explorer)

- Routes `api/apps/restful_apis/file_commit_api.py:119-355`, mounted under `/datasets/<id>` and `/workspaces/<id>`
  (`:375-376`), all `@login_required`.
- `_resolve` is `:103-116`, not `:103-130` as RC-149 says:
  - workspaces: `check_file_team_permission(folder)` (`:109-112`);
  - datasets: `KnowledgebaseService.accessible` only (`:113-116`, `_resolve_dataset_folder :64-85`), folder id = kb id.
- `check_file_team_permission` (`api/common/check_team_permission.py:40-59`): passes for the file's tenant owner, or
  through any linked dataset that is owned or TEAM-shared with a joined tenant. **There is no read/write distinction
  anywhere in the fork's file permission helpers.**
- `create_commit` (`file_commit_service.py:220-404`): no per-file check at all. add/modify write the blob to bucket
  `folder_id` and `File.update(location, size)` on any id (`:307-313, :349-355`); delete soft-deletes any id
  (`:377`); rename renames any id (`:390`). RC-149's description holds, including cross-tenant ids.
- Fork's other file writes (`api/apps/services/file_api_service.py`), unverified by the main session:
  - upload: target folder existence only, no permission check (`:47-49`);
  - create folder: parent existence only (`:121-122`);
  - move and rename: team check on sources (`:507-514`), destination existence only (`:517-520`), no source-type
    check;
  - delete: team check, then silently skips `knowledgebase` and skill-space Files (`:465-473`).

## 9. Existing pins against the input cells

Cells: operation {add/modify, rename, delete} × target {LOCAL file, `knowledgebase` file, subfolder, commit folder
itself, outside tree} × caller {folder owner, tenant member via the root, dataset-linked share, non-member} × route
{folders, workspaces, datasets}.

| Covered | Test |
|---|---|
| outside-tree File refused (service) | `TestCreateCommitRejectsFilesOutsideFolder` (`file_commit_authorization_test.go:88`) |
| inside-tree File accepted | `TestCreateCommitAcceptsFilesInsideFolderTree` (`:140`) |
| rename target validation | `:169`, `file_commit_delete_test.go:211` |
| missing folder | `:193`; handler `TestFileCommit_MissingFolderRejected` (`file_commit_test.go:787`) |
| delete rules (live, gone, unknown, outside) | `file_commit_delete_test.go:38-183` |
| foreign folder at the handler | `TestFileCommit_ForeignFolderRejected` (`file_commit_test.go:750`) |
| owner's own folder | `TestFileCommit_OwnFolderStillWorks` (`:798`) |

**Uncovered:** tenant member committing on the root; former member on a folder they created; a File of another tenant inside the tree; any caller with Read but no Update on a target File;
`knowledgebase` target; subfolder target; the commit folder as target; rename sibling collision; the datasets route as
non-owner team member.

## 10. Findings (for the plan and the register)

| ID | Finding | Status | Destination |
|---|---|---|---|
| F1 | Tenant member can rewrite any File in the tenant via a root-folder commit (§1) | READ + TRACED | unit 1 (RC-153 item 2, severity now confirmed) |
| F2 | No source-type or `type` refusal: `knowledgebase` Files, subfolders and the commit folder itself are writable by commit | READ | unit 1 (RC-149 residual) |
| F3 | A dataset-linked share grants full owner operations (Update, Delete, Share) on the LOCAL File to the dataset's team | READ, policy question | register candidate; operator decision whether shares should be Read-only |
| F4 | Rename by commit has no sibling-name collision check (move's rename path: not compared) | READ | unit 1 plan |
| F5 | `resolveDatasetFolderID` matches by name with no parent constraint | INFERRED, owner-only | register candidate, low |
| F7 | RC-149 line span: `_resolve` is `:103-116` | READ | corrected in the register (`d3c69963b`) |
| F8 | Fork upload, create-folder and move destination do not authorise the target folder | verified by the ragflow_p1 session | **RC-156** (`bf3c1ad4e`) |
| F9 | Uncommitted-changes scan recurses without bound on a root folder | READ (lab and fork) | **RC-157** |
| F10 | Move places a File of tenant B in tenant A's tree (no tenant comparison) | READ by review | unit 1 plan (target cell) |
| F11 | A former member keeps owner operations on folders they created | READ by review | register candidate with F3 (policy) |

Not determined: EE policy behaviour (`ToggleFile`/`ToggleDataset`, `newPolicyEE`).

## 11. Questions for the plan (no design here)

1. Which operation does a commit need on each target: Update on the File (move's rule), and on the commit folder
   Update or Create in place of Read?
2. Should the check run inside the commit transaction with `NewLockingDatabaseChecker`, next to the existing row locks?
3. Refuse or skip `knowledgebase` Files, folder rows and the commit folder itself? Delete skips silently today; a commit
   should refuse, so the caller is not misled.
4. One rule for lab and fork: the fork has no read/write distinction, so its version needs at least the ownership,
   ancestry and source-type parts.
5. Does F3 change the rule, or stay a separate decision?

## 12. Review

- r1, sol (gpt-6.1-sol), 2026-11-16: ACCEPT WITH FIXES, seven findings R1-R7 (`review_r1_sol.md`). All seven
  were applied in this version. R5 was re-read by the main session in the lab and the fork, then registered as RC-157.
- Not covered: Serena `find_referencing_symbols` was unavailable to the reviewer. Completeness of the `CreateCommit`
  callers rests on CodeGraph plus grep over `internal/` and `cmd/`.
