# RC-153 item 2 + RC-149 residual: file-commit authorisation, security design

Unit 1, step 2 (design). Author: Claude-Mythos-5-2 (`Mythos_session`), 2026-11-16. Lab `spike/go-qdrant-rc1` at
`e67d57131`; fork `/home/jo/rf/ragflow_p1` at `fb972ca9c`, source read only. Input: `enumeration.md` and
`review_r1_sol.md` in this folder; register RC-149, RC-153, RC-156, RC-157.

Revision 2, 2026-11-16: sol review r1 (`design_review_r1_sol.md`, ACCEPT WITH FIXES) applied. All seven findings were
checked against the code first; finding 1 was re-read in the fork (`file_commit_service.py:376-377`). Changes: §2.2
item 2 (fork delete writes the row), §3 step order and §3.4 (G1 after the last locking read), §3.5 (distinct Files),
pins P2c, P16, P22, H1, H3, decision O9.

Revision 3, 2026-11-16: sol review r2 (`design_review_r2_sol.md`, ACCEPT WITH FIXES, final round) applied, its fixes
only: U8 (§2.2 item 2, form (a)), U9 (G1-G6 before the loop, P22 G6 variant, implementer note), U10 (P18b), U11
(§3.4 lock note).

**Nothing was built or run** (P5 U2 GPU gate armed). Every statement about runtime behaviour is a reading of the code.
Evidence tags as in the enumeration: **READ** (span read in this session), **TRACED** (CodeGraph, Serena or grep, body
not fully read), **INFERRED** (reasoned). Line numbers are for `e67d57131`.

## 1. Impact checked

| Symbol | Tool | Result |
|---|---|---|
| `FileCommitService.authorizeCommitFiles` `internal/service/file/file_commit.go:351` | `codegraph callers` | 1 caller: `CreateCommit :173`, inside the transaction |
| `ensureFilesInFolder` `:423` | `codegraph callers` | 1 caller: `authorizeCommitFiles :406` |
| `FileCommitService.CreateCommit` `:125` | Serena `find_referencing_symbols` on the handler interface method `fileCommitService/CreateCommit` (`handler/file_commit.go:35`) | 1 production reference: `handler/file_commit.go:195`. Test references: 4 tests in `file_commit_authorization_test.go`, 6 in `file_commit_delete_test.go` (5 delete cells and one rename pin). **This closes the gap in enumeration §12** (CodeGraph misses the call through the interface field). |
| `FileCommitHandler.folderAccessible` `handler/file_commit.go:137` | `codegraph callers` | 8: `CreateCommit :183` and seven readers (`:256, :364, :439, :489, :540, :578, :629`) |
| `checkFileAccess` `service/file/access.go:11` | `codegraph callers` | 11 call sites in 9 functions; hard-codes `dao.DB` |
| Request identity: `setAuthIdentity` `handler/auth.go:222-227` | Read | sets gin `"user"` (read by `GetUser`, `handler/common.go:79-90`) and `permission.WithIdentity` from the same `identity.User` in one place. So on every `AuthMiddleware` route the handler's `user.ID` equals `UserIDFromContext(ctx)` (READ). |
| `checkFileTreeAccess` `access.go:25` | `codegraph callers` | `MoveFiles :559`, `DeleteFiles :41`, 1 test; hard-codes `dao.DB` |
| `NewLockingDatabaseChecker` `permission/database_source.go:42` | `codegraph callers` | `dataset/update.go:201, :221, :636` only |
| `mockFileCommitSvc.CreateCommit` `handler/file_commit_test.go:55` | grep | implements the handler interface; **the design does not change the signature**, so the mock is not reached |
| Direct `File` row updates | grep (`UpdateByID`, `Model(&entity.File{}).…Update`, `Table("file")`, `UPDATE file`) | commit `:234, :295`; `dao/file.go:335` (`UpdateByID`) with callers `file_folder.go:225, :671, :818`, `document/sync_document.go:469`, `document/document_dataset_update.go:933`, `service/skill_space.go:440` |

Consequences used below:

- The new guard sits in `authorizeCommitFiles`. It reaches **one writer**, `CreateCommit`, on three routes (§5).
- `folderAccessible` is not edited, so its seven read callers keep today's behaviour (pin H3).
- `checkFileAccess` and `checkFileTreeAccess` are not reused: they read through `dao.DB`, outside the commit
  transaction, and changing them reaches move, delete, upload, create-folder and the browse paths.
- `skill_space.go:440` renames a skill-space folder row through `UpdateByID`. It is missing from enumeration §7. Its
  permission check was not traced (side finding S5).

## 2. The shared rule

**R. A file-manager write is authorised on the rows it writes or records under, for a write operation, on the state
that is written.** In five parts:

- **R1 container.** The caller holds a *write* operation on the folder the write lands in or is recorded under.
  Existence or Read of the folder is never enough.
- **R2 targets.** The caller holds a write operation on every existing File row the write changes. A folder target
  includes its descendants.
- **R3 tenant.** Every changed row belongs to the tenant of its container.
- **R4 kind.** A write changes only rows the route owns. A `knowledgebase` File belongs to its document, and a folder
  row has no content. A row of the wrong kind is **refused with an error**, never skipped: a skipped change reports
  success for something that did not happen.
- **R5 same state, before side effects.** R1-R4 are evaluated on the rows that are then written (same transaction, rows
  locked where the store supports it) and before the first side effect that cannot be rolled back (an object write).

### 2.1 Lab form (Go)

| Route | R1 container | R2 targets | R3 | R4 | Status |
|---|---|---|---|---|---|
| Upload `file_upload.go:48-57` | Create on parent | none (new row) | parent tenant = caller's tenant (`:52`) | creates LOCAL only | conforms (READ) |
| Create folder `file_folder.go:476-485` | Create on parent | none | same (`:480`) | — | conforms (READ) |
| Move / rename `file_folder.go:534-678` | Create on destination (`:574`, merge target `:756`) | Update on each source and its descendants (`:559`) | **no comparison** (`:745, :762`, review R1) | no source-type refusal | R3 and R4 open: **out of this unit** (O6) |
| Delete `file_delete.go:20-60` | — | Delete on each source and descendants (`:41`) | — | `knowledgebase` **skipped silently** (`:48`) | R4 violated in form (skip, not refuse): out, side finding S6 |
| **Commit** `file_commit.go:125-336` | **Read** on the commit folder (handler only) | **none** | **none** | **none** | **this unit** |

Commit after this unit: R1 = **Update on the commit folder**; R2 = **Update on each target File**; R3 = target tenant
equals folder tenant; R4 = LOCAL non-folder Files only; R5 = inside the commit transaction on the locked rows.

### 2.2 Fork form (Python): what the ragflow_p1 session needs

The fork form is designed in the ragflow_p1 unit. Facts and invariants for it, from the enumeration §8 (explorer READ)
and from this session reading `api/common/check_team_permission.py:26-59` and
`api/apps/restful_apis/file_commit_api.py:55-150` at `fb972ca9c`:

1. **The fork has one predicate, not operations.** `check_file_team_permission(file, user)` is true when
   `file.tenant_id == user`, or when the File is linked to a dataset the user owns or that is TEAM-shared with a tenant
   the user joined. A tenant member gets nothing on the tenant's unlinked Files. So in the fork "write holder" can only
   mean "passes this predicate", and the lab's Read/Update split on the root has no fork counterpart. Whether a
   dataset-linked share should keep write access is decision O1, the same question in both trees.
2. **Invariants a fork commit must hold** (R1-R5 restated without Go terms):
   - the caller passes the predicate on the commit folder, and the folder is a `folder` row;
   - each non-delete `file_id` exists, its parent chain reaches the folder, and the caller passes the predicate on that
     File itself;
   - `file.tenant_id == folder.tenant_id`;
   - the File is not a folder and its `source_type` is LOCAL (empty or `local`; the fork also has skill-space rows, so
     use an allow-list, not `!= knowledgebase`);
   - all of this runs before the first `STORAGE_IMPL.put` and inside the transaction that writes.

   **Delete is a row write in the fork** (review r1 finding 1). The fork's delete soft-deletes the live row:
   `File.update(status="0").where(File.id == file_id)` (`file_commit_service.py:376-377`, READ). The lab's delete
   writes no File row, so the lab's delete-only rule (id in the previous tree state, no row check) must **not** be
   ported as it stands: a folder user could soft-delete a File they cannot access after it moved away. The fork unit
   picks one of two forms and records it as a decision:
   - (a) every id whose row a delete changes is a row-writing target and gets all the invariants above (predicate,
     ancestry, tenant, kind); an id with no row in the tree gets a tombstone in the tree state and **no**
     `File.update`, and **only if the id is in the folder's previous tree state** (the lab rule,
     `file_commit.go:342-346`). Any other id is refused: otherwise arbitrary ids get delete items that
     `get_file_version_history` exposes (fork `file_commit_service.py:367-381, :397, :957-962`, review r2 U8);
   - (b) the fork delete becomes history-only like the lab's (no `File.update` at all), with the lab's rule.

   Form (a) keeps today's behaviour for a permitted File; form (b) changes what a commit delete does.
3. **The datasets prefix cannot take file changes.** There the folder id is the dataset id
   (`_resolve_dataset_folder :64-85`, READ), which is not a File row. If no File has a dataset id as `parent_id`
   (INFERRED; the fork's File layout was not read here), no parent chain reaches it, and a ported ancestry check
   refuses every add, modify and rename on `/datasets/<id>/commits`. Page history is written by
   `record_page_edit`, not by this POST. The ragflow_p1 unit should say so explicitly, and should decide whether the
   POST stays on that prefix (it serves artifact-page history there, per the resolver's own docstring).
4. **RC-156 is R1 for three more routes:** upload, create-folder and the move destination check existence only.
   The fork form of R1 there is the predicate on the target folder plus R3 (`folder.tenant_id` = the tenant the row is
   created with).
5. **RC-157 shape:** do not reuse `_collect_all_files_under` for any ancestry or descendant check.

Not verified by this session: the fork's `create_commit` body and `file_api_service.py` (taken from the enumeration).

## 3. Lab design: the commit write path

All new checks live in `authorizeCommitFiles` (and one helper it calls). The function already runs first in the
transaction, before the commit row, before every `storageImpl.Put` (`:212`) and before every File update, so R5 holds
by position. Checks run in this order; the first failure aborts the transaction.

| Step | Check | On failure |
|---|---|---|
| G0 identity | `permission.UserIDFromContext(ctx)` is non-empty and equals `authorID` (no database read) | empty: `permission.ErrUnauthenticated`; different: `permission.ErrPermissionDenied` |
| (existing) | lock the folder row; it is a `folder` (`:352-358`) | unchanged |
| (existing) | per id: existence, delete-only id in the previous tree state, ancestry (`:372-406`, `ensureFilesInFolder`). These take the last row locks. | unchanged (`ErrPermissionDenied`) |
| **G1 folder** | **Update** on the commit folder (`ResourceKindFolder`). First checker read; it runs for every commit, also one with only delete changes. | `ErrPermissionDenied` |
| **G2 tenant** | each row-writing target: `file.TenantID == folder.TenantID` | `ErrPermissionDenied` |
| **G3 File permission** | each row-writing target: **Update**, one `FilterResources` call per batch, the ref kind taken from the row's `type` as `access.go:44-48` does | `ErrPermissionDenied` |
| **G4 not a folder** | each row-writing target: `type != folder`. This also covers `id == folderID`. | `ErrCommitTargetNotFile` (new) |
| **G5 LOCAL** | each row-writing target: `source_type` is LOCAL, by allow-list (`""` and `"local"`) | `ErrCommitTargetNotLocal` (new) |
| **G6 rename** | each rename: no sibling-name collision (§3.5) | `ErrInvalidRenameTarget` (existing) |

G0 cannot fail a request that came through `AuthMiddleware`: both values come from one assignment (§1). It exists so
the checker, which reads the context, and the commit's `author_id`, which reads the parameter, can never name two
users for a caller added later.

G1 runs after the existing checks, not before them (review r1 finding 6): the checker's plain reads must come after
the last locking read (§3.4). The existing checks and G1-G3 return the same sentinel, so the order discloses nothing.
G1-G6 all run inside `authorizeCommitFiles`, over all targets, before the per-change loop starts (pin P22).
Implementer note (review r2): `authorizeCommitFiles` ends in `return ensureFilesInFolder(...)` (`:406`), which returns
nil early when there is no row-writing target (`:424-426`). That tail must be restructured so G1 still runs on a
commit with only delete changes, as the G1 row above requires.

"Row-writing target" is every id with at least one operation other than `delete`. This is today's `hasNonDelete`
classification (`:382-394`). An unknown operation string therefore gets the full guard; no closed operation list is
added.

### 3.1 The folder operation is Update, not Create (G1)

- A commit rewrites the folder's shared record: the commit row, the parent pointer and the whole `tree_state`. That is
  a change of the folder, not a new child in it.
- The delete-only change decides it. It writes no File row, so G3 cannot gate it. It flips an entry of the folder's
  tree state to a tombstone (`:284-288`). Members hold Create on the tenant root (`database_source.go:1262`), so with
  Create any member could tombstone entries of Files other members committed at the root. With Update only the folder's
  owner can.
- Who holds Update on a folder (READ `database_source.go:1253-1276`, `policy.go:590-633`): the owner (`CreatedBy`, else
  the tenant owner). Folders are never linked by `file2document` (review r1, "Verified clean"), so no share reaches
  a folder.
- **Behaviour change:** a tenant member can no longer commit on the tenant root, also not for Files of their own. They
  commit on a folder they created. The tenant owner still commits on the root. Confirmation is decision O3.
- The handler's `folderAccessible` stays as it is: a Read prefilter that answers 404 before the body is parsed.

### 3.2 Per-File rule (G2, G3)

- G3 is move's rule (`checkFileTreeAccess` with Update) for a single row. Targets are never folders (G4), so there is
  no descendant expansion and no tree scan. The guard walks upward only, through the existing bounded ancestor walk
  (`maxCommitFolderDepth`, cycle check in `commitFileInFolder`), which terminates on a self-parented root. It does not
  touch `collectAllFilesRecursive` (RC-157).
- G2 closes the R1 cell of the review (a tenant-B File inside tenant A's tree). G3 already stops other A members from
  writing that row; G2 also keeps a foreign-tenant row out of A's commit history and A's bucket. It refuses, it does
  not repair: existing mixed-tenant rows stay where they are (O6).
- Delete-only changes get G1 only. They write no File row and the row may be gone.
- **Behaviour change:** the tenant owner cannot commit a File that a member created, also not through a root commit:
  such a File is private to its creator (`database_source.go:1246-1276`). Move and delete already behave this way.

### 3.3 Refuse, do not skip (G4, G5), and the order

- **Refuse.** Delete skips `knowledgebase` Files silently today; a commit that skipped would return a commit whose
  `file_count` and tree state claim changes that were not made. The whole commit is refused and nothing is written.
- **Folder rows (G4):** add/modify sets `location` and `size` on a folder row today, and a rename by commit bypasses
  move's collision checks. Folder rename stays available through `POST /api/v1/files/move`. Removing folder rename from
  the commit route is a behaviour change (O4).
- **The commit folder itself:** refused by G4 as a folder. The special case that skips `id == folderID` in
  `ensureFilesInFolder` (`:430-431`) must not bypass G2-G5: the guard iterates over all scoped targets, not over
  `parentOf`.
- **LOCAL by allow-list (G5):** File rows carry `""`, `"knowledgebase"`, and folder rows also `"system"` and
  `"skill_space"` (`skill_space.go:159, :279`); `"local"` is treated as LOCAL elsewhere
  (`document/linked_file_repair.go:426`). An allow-list fails closed on a value added later. Put the predicate next to
  `entity.FileSourceLocal` (`entity/dataset.go:137`) and use it in the guard only; `localSourceTypes` in the repair is a
  SQL `IN` list and is not touched.
- **Order: permission before kind.** G4 and G5 run after G3, so the 400 answers are given only to a caller who holds
  Update on that row. A caller without it gets the same denial for "missing", "outside the tree", "other tenant",
  "no Update", and learns nothing about type or source.

### 3.4 In-transaction check, without row locks from the checker

Use **`permission.NewDatabaseChecker(tx)`**: the non-locking checker bound to the commit transaction. Not
`NewLockingDatabaseChecker`.

- The facts that must not move between check and write are File row facts: `parent_id`, `tenant_id`, `created_by`,
  `type`, `source_type`. The transaction already holds `FOR UPDATE` locks on the folder, every target and every
  ancestor (`:353, :416, :456`) before the checker runs. G2, G4 and G5 read the locked rows directly.
- The locking checker would add `FOR UPDATE` on `file2document` joined with `document` (`database_source.go:913-919`),
  on `knowledgebase` (`:1020-1023`), on the caller's `user_tenant` row (`:50-53`) and on the tenant owner rows
  (`model_resources.go:90-94`), and hold them across the object-storage Puts of the commit loop. Its own doc comment
  restricts it to a short-lived transaction (`:40-41`).
- Lock order: the commit would take File rows, then mapping/document rows, then the knowledgebase row. Dataset delete
  takes mapping rows, File rows, document rows, then the knowledgebase row (`dataset/crud.go:596-627`, and the L18 note
  there). The inverted File/mapping order is a deadlock candidate (INFERRED, not run). Parsing also updates document
  rows continuously; a commit on a linked File would block it for the length of its Puts.
- **Accepted window:** a dataset link, a dataset's permission or a membership that is revoked while the commit runs may
  still be seen as present. That is the same outcome as the commit arriving a moment earlier; no invariant of this
  design rests on it.
- InnoDB note (INFERRED, snapshot semantics not run): under REPEATABLE READ the first plain read of a transaction
  fixes its snapshot. The checker reads plainly (`database_source.go:831-833` with `lockRows` false). So **no checker
  call may come before the last locking read**: G1 and G3 run after `ensureFilesInFolder`, when the folder, every
  target and every ancestor are locked, and the snapshot then shows those rows as locked. A checker call placed before
  `lockedCommitFiles` would make G3 judge an older version of the target rows. G2, G4 and G5 do not depend on this:
  they use the rows returned by `lockedCommitFiles`.
- Price of that order (review r2 U11): a caller with only Read on the folder briefly holds `FOR UPDATE` locks on
  arbitrary target and ancestor rows until G1 denies. The existing checks already take these locks today; accepted.
- A checker error that is not a denial (database error, `ErrInvalidPermission` such as a tenant without an active
  owner) is returned unchanged. The transaction rolls back and the handler answers 500. Fail closed.

### 3.5 Rename (G6)

In this unit: the sibling collision only (finding F4). For each rename change, after G5:

- no sibling has the name: `fileDAO.NameExists(ctx, tx, newName, file.ParentID, file.TenantID, file.ID)`
  (case-insensitive, excludes the File itself, `dao/file.go:468-477`);
- no two **distinct Files** of one commit end on the same name (case-insensitive) under the same parent. Without this
  second part the first is bypassed by one request. A File's final name is that of its last rename in the commit; one
  File renamed twice, also twice to the same name, does not collide with itself (review r1 finding 7). The sibling
  query uses the final name.

It is evaluated against the state before the commit plus the commit's own final names. So a chain or swap inside one
commit (A to B while B to C) is refused and the caller sends two commits; this is a consequence of the collision check,
listed as O8. There is no unique index, so a concurrent upload of the same name can still race; move has the same
window and no transaction at all.

Out, with evidence:

- Move's two other name rules, no `/` and an unchanged extension (`file_folder.go:611-618`), are not applied by the
  commit rename (`normalizeCommitRenames :109-122` checks runes and length only). They are new restrictions, not
  authorisation; decision O8.
- Move also renames the linked documents (`renameLinkedDocuments`, `file_folder.go:674`); the commit rename (`:295`)
  does not (side finding S2).
- `MoveFiles` is not edited by this unit.

### 3.6 Error codes

The handler passes permission errors through `respondPermissionErrorIf(c, err, true)` (`handler/file_commit.go:206`).
With `hideResource` both Forbidden and NotFound become `CodeNotFound`, "Resource not found"
(`permission/response/errors.go:63-66`, READ). The other file routes use the same hidden form (`handler/file.go:46,
:296, :332, :387, :465, :519`).

| Outcome | Error | Response |
|---|---|---|
| No Read on the folder, or not a folder (handler prefilter, unchanged) | — | `CodeNotFound`, "Workspace not found" |
| G0 no user in the context | `ErrUnauthenticated` | `CodeUnauthorized` |
| G0 mismatch, G1, existence, ancestry, G2, G3 | `ErrPermissionDenied` | `CodeNotFound` (hidden) |
| G4 | `file.ErrCommitTargetNotFile` | `CodeBadRequest` |
| G5 | `file.ErrCommitTargetNotLocal` | `CodeBadRequest` |
| G6, and the existing rune/length validation | `file.ErrInvalidRenameTarget` | `CodeBadRequest` |
| Delete of a live File (unchanged) | `file.ErrDeleteLiveFile` | `CodeBadRequest` |
| Checker or database fault | as returned | 500 through `jsonInternalError` |

Handler change: add the two new sentinels to the `errors.Is` list at `:200`. Nothing else in the handler changes.

### 3.7 The datasets route after the fix

`POST /api/v1/datasets/:dataset_id/commits`: dataset Update (middleware `:92-98`), folder Read (handler), then G1.
The dataset folder is created by the tenant id (`dao/file.go:628`), so only the tenant owner passes G1; a team member
already fails the folder Read with 404 today. The Files directly under a dataset folder are `knowledgebase` Files
(`dao/dataset_file_row.go:25-47`), which G5 refuses. What still succeeds there: delete-only tombstones, and LOCAL Files
if any were uploaded into the dataset folder (not traced whether upload refuses that parent). No in-repo client sends
this POST: `web/` uses only the two GET routes (`web/src/utils/api.ts:186-189`), and `internal/cli` and the Python SDK
have no commit call (grep). Keeping or removing the POST on this prefix is decision O5; this unit keeps it.

## 4. Writers the guard reaches

The guard can fail exactly one writer.

| Writer | Reached | Evidence |
|---|---|---|
| `FileCommitService.CreateCommit` via `POST /folders/:id/commits`, `/workspaces/:id/commits`, `/datasets/:id/commits` (`router.go:485, :498, :512`) | **yes**, all three, same code | §1 |
| `RecordPageEdit` (`dataset_artifact.go:178`, `knowledge_compile/writer.go:416`) | no | does not call `authorizeCommitFiles`; writes no File row (enumeration §2) |
| `MoveFiles`, `moveEntryRecursive`, `DeleteFiles`, `UploadFile`, `CreateFolder` | no | `access.go` helpers not edited |
| Document rename to File (`document_dataset_update.go:933`), connector sync (`sync_document.go:469`), dataset rename, folder de-duplication (`file_folder.go:225`), skill-space rename (`skill_space.go:440`), link (`file2document.go`) | no | they call `fileDAO.UpdateByID`, not the commit service |
| The seven commit read routes | no | `folderAccessible` not edited |

Sweep limit: direct File updates were searched by the patterns in §1 over `internal/`, outside tests. `gorm` calls
that build the model another way would be missed (UNVERIFIED beyond those patterns).

### 4.1 Implementation units

One implementer, one worktree; U1-U3 edit one function and are sequential, U4 is independent once the sentinel names
above are fixed. Pins are written with the unit they belong to.

| Unit | One job | Input | Output | Failure state |
|---|---|---|---|---|
| U1 | G0 at the top of `authorizeCommitFiles`, G1 after `ensureFilesInFolder` | `ctx`, `authorID`, the locked folder row, a checker on `tx` | continue, or `ErrUnauthenticated` / `ErrPermissionDenied` | **folder-denied**: transaction aborted, no row, no object. A checker fault aborts with that error (500). |
| U2 | G2-G5 over the scoped targets | the locked target rows (`scoped`), the folder row, the checker | continue, or `ErrPermissionDenied` / `ErrCommitTargetNotFile` / `ErrCommitTargetNotLocal` | **target-refused**: the whole commit is refused, never a partial commit; the error names the first offending id only after G3 passed for it |
| U3 | G6 rename collision (sibling query on `tx` + in-commit duplicates) | the rename changes, the locked rows | continue, or `ErrInvalidRenameTarget` | **rename-refused**: as U2. A failed sibling query aborts with that error (500). |
| U4 | Handler mapping of the two new sentinels | the service error | `CodeBadRequest` | **unmapped**: a sentinel missing from the list falls through to 500 (pin H2) |
| U5 | Test fixture: identity and membership for the commit tests | the existing fixtures | every existing commit pin runs as the folder's owner | **fixture-incomplete**: a missing table surfaces as a checker database error, not as a denial; pins assert the sentinel, so it cannot pass by accident |

U2 reads U1's checker and folder row; U3 reads U2's result (LOCAL non-folder rows only). U4 reads only the names.

## 5. Pins

Layer: **S** = service test on SQLite in `internal/service/file` with the real checker; **H** = handler test.
Handler tests mock the service (`mockFileCommitSvc`), so per-File behaviour is pinned at S; H-real means a handler test
wired with the real `FileCommitService`. The S fixture needs, besides the commit tables and `File`: `user_tenant`,
`file2document`, `document`, `knowledgebase` (model: `file_browse_permission_test.go`, which uses
`permission.WithIdentity`; TRACED). Every refusal pin asserts four things: the sentinel, no commit or item row, the
File row unchanged, and zero object Puts on a recording storage double.

Fixture actors: tenant T with owner **O** and normal member **M**; root **R**; **FO** (O's folder under R) with LOCAL
file `fo`; **FM** (M's folder under R) with LOCAL file `fm`; dataset folder **KD** under `.knowledgebase` with
`knowledgebase` file `k`; **X**, no membership; **S**, who holds a dataset-linked share on `fo`.

| Pin | Cell (caller, folder, target, operation) | Expect | Mutants it must kill |
|---|---|---|---|
| P0 S | M, FM, `fm`, modify and rename (**positive control** for every pin with M) | accepted, row and tree state updated | fixture faults that deny M everything (P1, P4, P5, P11 would stay green with their guard removed); G2 comparing with the caller's tenant instead of the folder's, in a variant where M's context tenant differs from T |
| P1 S | M, R, `fm` (M holds Update on it), modify and rename | denied | G1 removed; G1 asking Create; G1 asking Read |
| P2 S | M, R, delete-only id `d`: in R's tree state, live row gone | denied | G1 placed inside the row-writing branch |
| P2c S | O, R, the same id `d` on the same fixture (**positive control** for P2) | accepted, tombstone recorded | a P2 fixture that fails on the history check or on `ErrDeleteLiveFile` instead of on G1 |
| P3 S | O, R, `fo`, modify | accepted | G1 refusing every root commit |
| P4 S | M, FM, a File under FM created by O (M: folder Update, no File access) | denied | G3 removed |
| P5 S | M, FM, a File under FM with `tenant_id` of another tenant, created by M | denied | G2 removed (the wrong-tenant-variable mutant is killed by P0, not here) |
| P6 S | O, KD and again O, R; `k`; modify and rename | `ErrCommitTargetNotLocal` | G5 removed; G5 applied to add/modify only |
| P7 S | O, FO, a File with `source_type = "skill_space"` | `ErrCommitTargetNotLocal` | allow-list replaced by `!= knowledgebase` |
| P8 S | O, FO, a File with `source_type = "local"`, modify | accepted | allow-list narrowed to `""` |
| P9 S | O, FO, a subfolder of FO; modify and rename | `ErrCommitTargetNotFile` | G4 removed; ref kind fixed to File (the result would be a denial, not this sentinel) |
| P10 S | O, FO, target id = FO; and O, R, target id = R; rename | `ErrCommitTargetNotFile` | the `id == folderID` skip bypassing G2-G5 |
| P11 S | M, FM, a subfolder under FM created by O; and M, FM, a `knowledgebase` File under FM created by O | **denied**, not a 400 sentinel | G4/G5 evaluated before G3 (attribute disclosure) |
| P12 S | S, FO, `fo`, modify | denied | G1 satisfied by File access; any path that derives folder access from a File share. Holds whatever O1 decides. |
| P13 S | X, FO, `fo` | denied | service relying on the handler prefilter |
| P14 S | no user in `ctx`; and `ctx` user different from `authorID` | `ErrUnauthenticated`; denied | G0 removed; checker evaluated for `authorID` while the context names someone else |
| P15 S | O, KD, `k` with `delete` and `rename` in one commit, in both orders | `ErrCommitTargetNotLocal` | "any delete operation makes the id delete-only"; classification by the first or the last operation |
| P16 S | M, FM, a File under FM created by O (no File access for M) **that is present in FM's previous tree state**, operation `"touch"` | denied | unknown operations classified as not row-writing. The tree-state entry is required: without it the existing history check refuses the mutant with the same sentinel. |
| P22 S | O, FO, two changes in one commit: a valid `add` on `fo` first, then a refused target second; one variant per guard G2-G5, and a G6 variant: the second change renames another File onto a sibling's name | that guard's refusal, **zero Puts**, no commit or item row, `fo` unchanged | G2-G5 moved into the per-change loop (the Put at `:212` is inside it, so an earlier valid change would leave an object behind); for the G6 variant: `NameExists` called inside `case "rename"` |
| P17 S | O, FO, rename onto a sibling's name in another case | `ErrInvalidRenameTarget` | sibling check removed; case-sensitive comparison |
| P18 S | O, FO, two Files renamed to one name in one commit; control: the same name under two parents is accepted | refused; accepted | in-commit duplicate check removed; duplicate check ignoring the parent |
| P19 | (not used: the extension and `/` rules are out, O8) | — | — |
| P18b S | O, FO, one File with two renames in one commit: (i) twice to the same free name; (ii) first onto a sibling's name, then to a free name; (iii) first to a free name, then onto a sibling's name | (i) accepted; (ii) accepted; (iii) `ErrInvalidRenameTarget` | (i) a File colliding with itself in the in-commit check; (ii) and (iii) the sibling check applied to every rename, or to the first one, instead of to the final name |
| P20 S | O, FO, rename of `fo` to its own name in another case | accepted | `excludeID` dropped from the sibling query |
| P21 S | O, FO, LOCAL file in a subfolder: add, modify, rename | accepted, row and tree state updated | over-refusal: Update demanded on ancestors, or G2 against the wrong row |
| H1 H (mock) | datasets route: team member with dataset Update, not the folder owner | `CodeNotFound`, **and the mock service is not called** | the handler prefilter bypassed after dataset Update. The call assertion is required: with the real service G1 would return the same 404 and hide the bypass. |
| H2 H (mock) | service returns each sentinel | NotFile, NotLocal, InvalidRenameTarget: `CodeBadRequest`; denied: `CodeNotFound` | a sentinel missing from the handler list |
| H3 H-real | M on R: six of the seven GET routes (not `…/changes`, see §6) | success, as today | `folderAccessible` changed to Update. Not Create: M holds Create on the root, see below. |
| R2b | former member E, a folder E created, a File E created, modify | **deferred on O2, no pin in this unit.** Today and after this unit: accepted. If O2 removes the ownership short-circuit: denied by G1. | — |
| H4 H-real | M on R: POST with `fm` | `CodeNotFound`, nothing written | the write check placed in a handler helper that another route skips |

Cells of enumeration §9 not listed above:

- **Delete cells** (live, gone, unknown id, outside tree): the five existing delete pins in
  `file_commit_delete_test.go` stay and run as the folder owner (U5), as does its rename pin
  (`TestCreateCommitRejectsInvalidRenameBeforeWritingObjects`).
- **Outside-tree, missing folder, rename runes/length:** existing pins in `file_commit_authorization_test.go`, re-run
  as the folder owner. `TestCreateCommitRejectsMissingFolder` and `TestCreateCommitRejectsInvalidRenameTarget` call
  with `context.Background()` (`:175, :197`); with G0 first, the missing-folder pin would fail on identity instead of
  on the folder. Both get an identity so they keep testing their own cell.
- **Former member on a folder they created (review R2b):** row R2b above. Ownership short-circuits membership
  (`policy.go:590-592`), and this design does not change it. A pin would freeze a policy that is open (O2).
- **Routes:** `/folders` and `/workspaces` share `commitFolderID` and one handler; H4 runs on both. The datasets route
  is H1 (prefilter) plus P6 (the owner on KD, service).

What these pins cannot prove:

- **Read in place of Update on a File (G3).** In the open-source policy a non-root File grants all owner operations or
  none (`database_source.go:1266-1276`), so no fixture separates Read from Update on a File. Only the folder check (P1)
  separates them. Unkillable without an EE policy.
- **Create in place of Read in `folderAccessible`.** A root member holds Read and Create
  (`database_source.go:1262`); every other folder grants all operations or none. No fixture separates the two, so H3
  kills only the Update mutant.
- **G1 or G3 placed before the last locking read** (§3.4). SQLite has no such snapshot; code-review check.
- **`dao.DB` in place of `tx` for the checker.** On a single-connection SQLite fixture this probably hangs rather than
  fails (INFERRED). It needs a code-review check, not a pin.
- **Row locks, lock order and the InnoDB snapshot note in §3.4.** Not reachable in the unit tier. An integration pin
  (concurrent move against commit on lab MySQL) is possible later; none exists today for the current locks either.

## 6. Interactions with the units left out

- **RC-153 item 1 (bucket).** Not changed: content still goes to `(commit folder, .objects/<sha256>)`. After this unit
  the targets are LOCAL non-folder Files only, each with its locked row and `parent_id` at hand, which is the input
  item 1 needs. Item 1 must keep its object write after the guard.
- **RC-153 item 3 (move deletes a shared object).** No interaction.
- **RC-157 (unbounded scan).** The guard adds no descendant scan and does not call `collectAllFilesRecursive`. H3
  must not call `GET …/changes` on a root folder until RC-157 is fixed. The fixture has no non-root folder on which M
  holds Read without Update, so that route is **unpinned** in H3. The other six share the helper and kill the mutant.
- **RC-146 invariant I1.** G5 closes the commit path's way to diverge a `knowledgebase` File from its document.

## 7. Side findings for the coordinator (register candidates; nothing written to the register here)

Status from the coordinator, 2026-11-16 (register `69386d950`): S1 is **RC-158**, S2 is **RC-159**, S7 is item 3 of
**RC-160** (with F3 and F11). S5 and S6 are not registered: the skill-space rename is authorised through the skill
space, and the delete skip is existing behaviour shared with the fork.

- **S1** `latestCommit` and `treeState` are read before the transaction (`file_commit.go:139-148`). Two concurrent
  commits on one folder both build on the same parent, and the later tree state overwrites the earlier one. The
  delete-only check reads that stale tree. Pre-existing, READ, not run.
- **S2** A commit rename does not rename the linked documents; move does (§3.5).
- **S3** A commit add/modify on a LOCAL File that is linked to a dataset changes `location` and `size` under the
  document (INFERRED; belongs with item 1 and the LOCAL-link design).
- **S4** `MoveFiles` has no tenant comparison (F10, already known). It is the source of the rows G2 refuses.
- **S5** `skill_space.go:440` renames a folder row; not in enumeration §7; permission not traced.
- **S6** `DeleteFiles` skips `knowledgebase` Files silently and reports success (`file_delete.go:48`).
- **S7** The root Read disclosure (review R6) is not changed by this unit: every member still reads commit history,
  trees and committed content at the root through the read routes. It has no row in the enumeration's findings table.
  After this unit only the tenant owner can add content to the root's history.

## 8. Open operator decisions

None of these is decided by this design. Where the design has a default, it is stated.

| ID | Decision | Default in this design | Reach if changed |
|---|---|---|---|
| O1 (F3, RC-160 item 1) | Should a dataset-linked share keep full owner operations on the LOCAL File? | unchanged. It does not open the commit path: the share gives no folder access (P12). | `fileResource` / `resourceAccess`: every file route in the lab, and `check_file_team_permission` in the fork |
| O2 (F11, R2b, RC-160 item 2) | Should a former member keep owner operations on rows they created? | unchanged, not pinned. A commit-only membership check would make commit differ from move and delete; the fix belongs in the policy. | `policy.go:590-592`: every resource kind |
| O3 | Members can no longer commit on the tenant root (G1 = Update). Confirm, or choose Create plus a separate gate for delete-only changes. | Update | commit route only |
| O4 | Folder rename through a commit is removed (G4); move remains. | removed | commit route only |
| O5 | Keep or remove `POST /datasets/:id/commits` (§3.7); the same question exists in the fork (§2.2 item 3). | keep | one route; no in-repo client |
| O6 | Tenant comparison in `MoveFiles`, and what to do with mixed-tenant rows that already exist. | out of this unit; G2 only refuses them in commits | every move caller; needs its own enumeration of existing rows |
| O7 | Should a commit refuse a LOCAL File that is linked to a dataset (S3)? | no | decide with item 1 and the LOCAL-link design |
| O9 (S7, RC-160 item 3) | Should every tenant member keep reading commit history, trees and committed content at the tenant root (Read on the root, review R6)? | unchanged; the seven read routes are not edited (H3 pins that). After this unit only the tenant owner adds content there. | `folderAccessible` and its seven read callers, or the root's `TenantOperations` (then also browse and upload at the root) |
| O8 | Commit rename: (a) accept that a chain or swap inside one commit is refused by the collision check; (b) also apply move's `/` and extension rules? | (a) accepted; (b) not applied | commit route only |

### 8.1 Operator decisions (2026-11-16, binding)

- O3, O4, O5, O8: the defaults are accepted. A commit needs Update on the folder, so members can no longer commit on
  the tenant root. Folder rename through a commit is removed; move still renames folders.
  `POST /datasets/:id/commits` stays. A rename chain or swap inside one commit is refused, and commit rename does not
  get move's `/` and extension rules.
- O1, O2, O9 (register RC-160): unchanged in this unit. RC-160 gets its own unit after unit 1, enumeration first; it
  is a security item, so its plan goes to Claude-Mythos-5-2.
- O6: its own unit. Enumerate the existing mixed-tenant rows first. In this unit, G2 only refuses such Files in
  commits.
- O7: no. Revisit with RC-153 item 1.
