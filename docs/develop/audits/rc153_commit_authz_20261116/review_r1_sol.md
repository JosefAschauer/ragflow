# Review r1: docs/develop/audits/rc153_commit_authz_20261116/enumeration.md

Reviewer: codex gpt-6.1-sol (profile: default), findings re-verified in-model against the code; R5-R7 added by the in-model pass.

## Impact checked
- codegraph callers FileCommitService.CreateCommit: only tests in the graph; the non-test call at handler/file_commit.go:195 (through the commitService field) was confirmed by grep. No other production caller: grep for CreateCommit and /commits in internal/ outside tests matches only router.go, handler/file_commit.go and service/file/file_commit.go (plus entity and the gitlab connector, both unrelated).
- codegraph callers folderAccessible: 8 (CreateCommit :183; reads :256 :364 :439 :489 :540 :578 :629). Matches section 4.
- codegraph callers authorizeCommitFiles: 1 (CreateCommit :173). codegraph callers ensureFilesInFolder: 1 (authorizeCommitFiles :406).
- Codex: codegraph explore/node/callers/impact on the seven requested symbols, plus fileTreeContains.
- Grep, used for literals and wiring only: router.go commit routes (:485 :498 :510 Use, :512 POST); fileCommitHandler/FileCommitService users (router, server/api/server.go, dataset_artifact.go, knowledge_compile; the last two call only RecordPageEdit); ListFolderByParentID and collectAllFilesRecursive callers.
- GAP: CodeGraph missed the only production caller of FileCommitService.CreateCommit (handler/file_commit.go:195, a call through the commitService field). Serena find_referencing_symbols was not available in this reviewer session, so that reach rests on grep alone. Grep (CreateCommit and /commits across internal/ and cmd/, outside tests) found no other caller.

## Findings

R1
UNIT: section 1/3 "Not cross-tenant" (enumeration.md:18, :59)
VERDICT: FIX (Medium)
REASON: The claim holds for folders: no route gives Read on another tenant's folder to a non-member. It does not hold for File rows. MoveFiles never checks that the destination tenant matches the source tenant. Upload does (file_upload.go:52). A File whose tenant_id differs from the commit folder's tenant can therefore sit inside the tree, and ensureFilesInFolder compares parent IDs only, with no tenant check. Scenario: a user who is a member of tenant A and has Update on a file of tenant B (as owner, or through an F3 dataset share) moves it under A's root. Any other A member can then rewrite that tenant-B row with a root commit.
EVIDENCE: service/file/file_folder.go:534-576 (source Update and destination Create, no tenant comparison) and :809 (parent_id/location update); file_upload.go:52 (upload has the tenant check); service/file/file_commit.go:423-478 (no tenant_id check).
Precondition: the mover must already hold Update on the tenant-B row and Create on the destination in A. Codex rated this HIGH. I downgraded it to Medium because the attacker needs that dual access first, and with F3 Update they could already rewrite the row directly. What the commit adds is that every other A member can now write the row too. I read the whole move path (file_folder.go:534-818): the only tenant use is the source's own tenant_id, for name checks (:625, :646, :745) and for folders created under the destination (:762). That last call creates rows of tenant B inside A's tree. There is no comparison anywhere. VERIFIED.
SCOPE: enumeration sections 1, 3 and 6: add the target cell "File in tree with tenant_id != folder tenant" and qualify "not cross-tenant" to the folder level.

R2
UNIT: section 3 row "Another tenant's folder: nobody: membership check fails (policy.go:472-487)" (enumeration.md:59)
VERDICT: FIX (Low)
REASON: (a) The cited reason is wrong for most folders. A non-root folder is private, so policy.go:596-597 denies before any membership check. Only the root (VisibilityTenant) and dataset-shared rows reach checkTenantForUser. (b) Ownership short-circuits membership (policy.go:590-592). A former member keeps Read, and every owner operation, on the folders they created in a tenant they have left. They can still POST commits on those folders and on everything under them.
EVIDENCE: policy.go:590-597; service/tenant.go:462 (removing a member clears role/status and leaves File.CreatedBy unchanged). Member-created rows carry CreatedBy = the member: upload at file_upload.go:158 (CreatedBy: userID) and create-folder at dao/file.go:409-415 (createdBy is passed as UserIDFromContext, file_folder.go:426). VERIFIED.
SCOPE: section 3 caller table, plus a caller cell "former member, own folder" in section 9.

R3
UNIT: section 6 rows "Delete of a live File: refused" and "File outside the tree: refused" (enumeration.md:95-97)
VERDICT: FIX (Low)
REASON: A delete refuses a live File only while that File is inside the commit folder's subtree. A delete-only ID that appears in the previous tree_state skips the ancestry check entirely, including when the File is live elsewhere or its row is gone. The pinned test TestCreateCommit_AllowsDeleteOfFileOutsideFolder covers exactly this case. Delete writes no File row, so a File-write guard does not need it, but the cell as written misleads the plan.
EVIDENCE: service/file/file_commit.go:387-405 (delete-only IDs are checked against treeState only) and :276-282 (fileTreeContains); file_commit_delete_test.go:134-146.
SCOPE: wording of the section 6 table. VERIFIED (code and test read; test not run).

R4
UNIT: section 10 "Not determined: how a member learns the root folder id" (enumeration.md:175)
VERDICT: FIX (Low; it strengthens F1)
REASON: The question can be settled now. `GET /api/v1/files?tenant_id=<T>` with no parent_id passes CheckTenant(TenantMember). It resolves T's root and returns that root as `parent_folder`: GetParentFolder(root) is the root itself, because parent_id == id. Any active member therefore learns the root ID in one call.
EVIDENCE: handler/file.go:88-91 (tenant_id query parameter); service/file/file_folder.go:49-58 (member check), :66-74 (root resolution and Read on root), :149-150 and :197 (ParentFolder); dao/file.go:240-252. checkFilePathAccess (file_folder.go:396-410) on the root checks the tenant match and Read on the root, and a member passes both. VERIFIED by reading the code; not exercised.
SCOPE: section 10, "Not determined".

R5
UNIT: section 4 / root as commit folder: GET changes on the root never terminates (pre-existing, adjacent read route)
VERDICT: FIX in the enumeration, then the bug register (Medium)
REASON: ListFolderByParentID has no `id != parent_id` filter, unlike ListNonFolderByParentID, so the root lists itself as its own subfolder. collectAllFilesRecursive(root) then calls itself forever, issuing two DB queries per frame. It stops only on context cancellation, because errors are swallowed and yield an empty list, or when the goroutine stack is exhausted, which is fatal to the whole Go process. Any active member can reach it with `GET /api/v1/folders/<root>/changes` (or the /workspaces alias). This is VERIFIED by reading the code; the runtime outcome (process crash, or a long DB hammer ended by client disconnect) was not observed. It belongs in the enumeration because "the root as commit folder" is the F1 shape, and a plan that reuses collectAllFilesRecursive or the uncommitted-changes scan inherits this.
EVIDENCE: dao/file.go:379-382 vs :372-375; service/file/file_commit.go:1137 and :1190-1206; router.go:492 and :505.
SCOPE: section 4 note and a register candidate. Not part of the commit-write fix.

R6
UNIT: section 1 severity: target File-ID discoverability (enumeration.md:13-17)
VERDICT: FIX (Low, SUSPECTED for the paths not traced)
REASON: "Rewrite every File in the tenant tree" assumes the attacker knows the target File IDs, which are 32-hex tokens. The enumeration traces how the root ID is learned (R4), but not how target IDs are. Paths seen: the root's read routes (ListCommits, GetCommitTree, ListCommitFiles, GetCommitFileContent) expose the IDs, names and content of every File committed at the root by anyone. That is also a same-tenant read disclosure, through the same Read-on-root grant, and section 1 omits it. ListFiles at the root filters by per-File Read, so it does not leak other members' private IDs. Document/dataset APIs for team datasets were not traced. The capability claim stands; the exploitability statement should name the ID sources or mark them not traced.
EVIDENCE: handler/file_commit.go:256, :364, :439, :578, :629 (Read on folder only); service/file/file_folder.go:113-121 (ListFiles per-File Read scope).
SCOPE: section 1 wording; section 4 (root Read also discloses root commit history and content).

R7
UNIT: section 2/3 route line numbers
VERDICT: FIX (trivial)
REASON: The datasets POST route is router.go:512. Line :510 is the CommitFolderResolver `Use` and :511 is `{`.
EVIDENCE: router.go:509-512. VERIFIED.
SCOPE: sections 2 and 3, line references.

## Verified clean (spot or full read)
- Sections 1/5: root resource = tenant-visible, TenantMember (owner/admin/normal, not invite: policy.go:743-744), TenantOperations [Read, Create] (database_source.go:1253-1262); shared -> OwnerOperations (policy.go:620-628, 765-767); NewLockingDatabaseChecker at database_source.go:42-44.
- Section 3: folderAccessible = Read on Folder (file_commit.go:137-147); CommitFolderResolver Update for POST (:92-98); resolveDatasetFolderID (:115-130); .knowledgebase folder and dataset folder CreatedBy = tenant id (dao/file.go:563, :628); document File rows also CreatedBy = tenant id (:671); root CreatedBy = user (service/user.go:232-240); ToggleFile/ToggleDataset allow-all (router/stub.go:48-50).
- Section 6: :173, :212, :234-237, :295, :401-403, :430-431, :476, :485 all match. Commit folder itself and folder rows accepted: confirmed.
- Section 2: RecordPageEdit callers (dataset_artifact.go:178 with dataset Read at :72; knowledge_compile/writer.go:416) write no File row. No MCP, agent or EE route reaches CreateCommit in this tree.
- Section 7 spot: move :559 :574 :671 :674 :756, upload :52 :55, delete :38 :48, checkFileTreeAccess (access.go:25-62): match. LinkToDatasets: Read on each File, Update on each dataset; folders are expanded, never linked, so no folder becomes shared through file2document. No extra folder-Read path.
- Section 8 spot: fork _resolve :103-116 and route mounts :375-376; check_file_team_permission :40-59 (tenant owner or a linked dataset). In the fork, tenant members get nothing on the root, so the lab's member Read/Create on the root is wider than the fork. Informational, not a document defect.

- Section 1 sidecar claim: vision_sidecar/canonical_answer.py:304-305 raises BoundaryError("api_apps_imported"). Read.

## Tests touched
None. Nothing was built or run.

## Verdict
ACCEPT WITH FIXES. F1's severity (same-tenant, whole tenant tree through the root) is supported and R4 strengthens it. "Not cross-tenant" holds at folder level only (R1). The plan input also needs R2 (former-member caller), R3 (delete cell wording), R5 (root self-loop on the changes route) and R6 (ID discoverability and the root read disclosure).
