# RC-153 unit 1: mutation plan for the commit guard pins

Branch `lab/rc153-commit-authz`. Code as of `df1e59178` (U4); pins as of `9edc18876`, plus P11b and P23 from code review r1 (F1, F2). Mutants are taken from
the "Mutants it must kill" column of `design.md` §5. **Not executed:** nothing was compiled or run when this plan was
written (P5 U2 GPU gate armed). Run it once tests can run.

Procedure per row: apply the edit in the worktree, run
`bash build.sh --test ./internal/service/file/... ./internal/handler/...`, record which pins fail, then
`git checkout -- <file>`. A row passes when every listed pin fails and the code compiles. First run the unmutated
tree: every `TestCommitAuthz_*` pin and the existing commit pins must pass.

Rows marked **(sketch)** describe the mutant, not a literal edit: names such as `<scoped>` or `<folder row>` are not in
scope at the edit site, so the executor has to thread the value there (for example by returning it from
`authorizeCommitFiles` or by passing `operations` into `authorizeCommitTargets`). All other rows are literal edits.

Paths: `svc` = `internal/service/file/file_commit.go`, `hdl` = `internal/handler/file_commit.go`,
`ent` = `internal/entity/dataset.go`, `gt` = `internal/service/file/file_commit_guard_test.go`.
Test names are abbreviated to their design ID (`P1` = `TestCommitAuthz_P1_…`).

## Service mutants

| ID | Edit (file:line, before → after) | Expected killers | Design cell |
|---|---|---|---|
| M01 | svc:374-380, delete the whole G0 block | P14 "no user in context" (unknown-folder iteration), P14 "context owner, author member" | P14 G0 removed |
| M02 | svc:374-380 deleted, and at the top of `authorizeCommitFiles` add `ctx = permission.WithIdentity(ctx, authorID, permission.TenantIDFromContext(ctx))` | P14 "context member, author owner" | P14 checker evaluated for authorID |
| M03 | svc:445-450, delete the `checker.CheckResource(... folder ...)` block (keep `checker :=` at :444) | P1, P2, P12, H4. Not P13: G3 still denies X on `fo`. | P1 G1 removed |
| M03b | svc:444-453, delete G1 and the `authorizeCommitTargets` call (no service permission check left; G6 stays) | P13, P1, P4 | P13 service relying on the handler prefilter |
| M04 | svc:448 `permission.OperationUpdate` → `permission.OperationCreate` | P1, P2, H4 | P1 G1 asks Create |
| M05 | svc:448 `permission.OperationUpdate` → `permission.OperationRead` | P1, P2, H4 | P1 G1 asks Read |
| M06 | svc:445-450, wrap the G1 block in `if len(scoped) > 0 { … }` | P2 | P2 G1 inside the row-writing branch |
| M07 | svc:444, insert before it `if folder.ParentID == folder.ID { return permission.ErrPermissionDenied }` | P3, P2c, P6 (R subtests reach the wrong sentinel), P10 (R subtest) | P3 G1 refusing every root commit |
| M08 | svc:445-450, run the G1 block only when `len(scoped) == 0` (File access stands in for folder access) | P12, P1 | P12 folder access derived from File access |
| M09 | svc:517-521, delete the G2 loop | P5, P22 "G2 tenant" | P5 G2 removed |
| M10 | svc:518 `folder.TenantID` → `permission.TenantIDFromContext(ctx)` | P0 subtest `tenant-other` | P0 G2 compares the caller's tenant |
| M11 | svc:523-552, delete the G3 batch loop | P4, P16, P22 "G3 file permission", P11 (`fm-sub-by-o` then answers NotFile, `fm-kb-by-o` NotLocal) | P4 G3 removed |
| M11b | svc:552 (the closing `}` of the batch loop), insert `break` on a new line before it: only the first batch is checked | P23 "forbidden in second batch" | P23 G3 limited to the first batch (code review r1 F1) |
| M12 | svc:531-533, delete the `kind = permission.ResourceKindFolder` branch (kind fixed to File) | P9 (denial instead of NotFile), P10 | P9 ref kind fixed to File |
| M13 | svc:554-558, delete the G4 loop | P9, P10, P22 "G4 not a folder" | P9 G4 removed |
| M14 | svc:559-563, delete the G5 loop | P6, P7, P15, P22 "G5 local" | P6 G5 removed |
| M15 | svc:560 `!entity.IsLocalFileSource(file.SourceType)` → `file.SourceType == string(entity.FileSourceKnowledgebase)` | P7 | P7 allow-list replaced by `!= knowledgebase` |
| M16 | ent:146 `return sourceType == string(FileSourceLocal) \|\| sourceType == "local"` → `return sourceType == string(FileSourceLocal)` | P8 | P8 allow-list narrowed to `""` |
| M17 | **(sketch)** G5 for add/modify only: pass `operations` into `authorizeCommitTargets` and at svc:560 skip the target when every operation of its id is `"rename"` | P6 (rename subtests) | P6 G5 applied to add/modify only |
| M18 | svc:509 `if file, ok := scoped[id]; ok {` → `if file, ok := scoped[id]; ok && id != folder.ID {` | P10 | P10 the `id == folderID` skip bypassing G2-G5 |
| M19 | svc:554-563 (G4 and G5 loops) moved above svc:517 (before G2 and G3) | P11 | P11 G4/G5 before G3 |
| M19b | **(sketch)** svc:517-563, replace the four guard loops by one loop over `targets` that runs G2, G3 (a one-ref `FilterResources`), G4 and G5 per target | P11b "G4 target first", P11b "G5 target first" | P11b checks per target instead of per guard (code review r1 F2) |
| M20 | svc:412-418, classification → `hasNonDelete := true` and in the loop `if operation == "delete" { hasNonDelete = false; break }` | P15 (both orders) | P15 any delete makes the id delete-only |
| M21a | svc:412-418 → `hasNonDelete := operations[id][0] != "delete"` | P15 "delete then rename" | P15 classification by the first operation |
| M21b | svc:412-418 → `hasNonDelete := operations[id][len(operations[id])-1] != "delete"` | P15 "rename then delete" | P15 classification by the last operation |
| M22 | svc:414 `if operation != "delete" {` → `if operation == "add" \|\| operation == "modify" \|\| operation == "rename" {` | P16 | P16 unknown operations not row-writing |
| M23 | **(sketch)** svc:451-453 deleted; inside the per-change loop of `CreateCommit`, after the `switch` (before `tx.Create(item)`), call `authorizeCommitTargets(ctx, permission.NewDatabaseChecker(tx), <folder row>, []string{change.FileID}, <scoped>)` | P22 "G2 tenant", "G3 file permission", "G4 not a folder", "G5 local" (each: one Put of the earlier `add`) | P22 G2-G5 moved into the per-change loop |
| M24 | **(sketch)** svc:454 → `return nil`; inside `case "rename":` (svc:304) call `s.checkCommitRenames(ctx, tx, []entity.FileChange{change}, <scoped>)` before the update | P22 "G6 rename collision" | P22 G6 `NameExists` inside `case "rename"` |
| M25 | svc:488-494, delete the `NameExists` call and its checks | P17, P18b (iii), P22 "G6 rename collision" | P17 sibling check removed |
| M26 | svc:488 `s.fileDAO.NameExists(...)` → an exact-case count `tx.Model(&entity.File{}).Where("name = ? AND parent_id = ? AND tenant_id = ? AND id <> ?", name, file.ParentID, file.TenantID, file.ID).Count(&n)`, `exists := n > 0` | P17 | P17 case-sensitive comparison |
| M27 | svc:476 and svc:483-487, delete `claimed` and the in-commit duplicate check (:476 too, or `claimed` is unused and the mutant does not compile) | P18 "same parent" | P18 in-commit duplicate check removed |
| M28 | svc:483 `key := file.ParentID + "\x00" + strings.ToLower(name)` → `key := strings.ToLower(name)` | P18 "two parents" | P18 duplicate check ignoring the parent |
| M29 | **(sketch)** svc:466-487, claim per rename change instead of per file: iterate `changes`, and for each rename build the key from that change's `NewName`; refuse when the key is already claimed | P18b (i) | P18b a File colliding with itself |
| M30a | svc:473 `finalNames[change.FileID] = change.NewName` → only set when `!seen` (first name wins) | P18b (ii), P18b (iii) | P18b sibling check on the first rename |
| M30b | **(sketch)** sibling check on every rename: run `NameExists` for each rename change in svc:466-474, not only on the final name | P18b (ii) | P18b sibling check on every rename |
| M31 | svc:488 last argument `file.ID` → `""` | P20 | P20 `excludeID` dropped |
| M32 | **(sketch)** over-refusal: after svc:536, also call `checker.FilterResources` with Update on every ancestor of each target below the commit folder (walk `ParentID` with `tx` until `folder.ID`) | P21 `fo-msub-file` | P21 Update demanded on ancestors |

## Handler mutants

| ID | Edit (file:line, before → after) | Expected killers | Design cell |
|---|---|---|---|
| H-M1 | hdl:183 `if !h.folderAccessible(c, folderID) {` → `if c.Param("dataset_id") == "" && !h.folderAccessible(c, folderID) {` | H1 | H1 prefilter bypassed after dataset Update |
| H-M2a | hdl:201 drop `\|\| errors.Is(err, file.ErrCommitTargetNotFile)` | H2 "not a file" | H2 sentinel missing from the list |
| H-M2b | hdl:201 drop `\|\| errors.Is(err, file.ErrCommitTargetNotLocal)` | H2 "not local" | H2 sentinel missing from the list |
| H-M2c | hdl:200 drop `\|\| errors.Is(err, file.ErrInvalidRenameTarget)` | H2 "invalid rename target", `TestFileCommit_CreateCommit_InvalidRenameIsBadRequest` | H2 sentinel missing from the list |
| H-M3 | hdl:146 `permission.OperationRead` → `permission.OperationUpdate` | H3 (all six routes) | H3 `folderAccessible` changed to Update |
| H-M4 | **(sketch)** M03 applied (service G1 removed), and in `CreateCommit` after hdl:186 add an Update check on the folder only when `c.Param("folder_id") != ""` | H4 (the `/workspaces` POST) | H4 write check in a helper another route skips |

## Fixture mutants (positive controls)

| ID | Edit | Expected killers | Design cell |
|---|---|---|---|
| F1 | gt fixture: `guardFile(guardFM, …, guardMember, …)` → created by `guardOwner` (M loses everything on FM) | P0 | P0 fixture faults that deny M everything |
| F2 | gt: `guardGoneTree` key `gone-d` → `gone-x` (P2's refusal would then come from the history check) | P2c | P2c the P2 fixture fails before G1 |

## Known limits (from design §5, plus findings while writing the pins)

- **Not killable here:** Read in place of Update on a File (G3), Create in place of Read in `folderAccessible`, a
  checker call before the last locking read, `dao.DB` in place of `tx` for the checker (expected to hang on the
  single-connection SQLite fixture, not to fail), row locks and lock order. Code-review checks only.
- **P14 "no user in context" on a known folder** does not kill M01 on its own: the checker answers
  `ErrUnauthenticated` too. The unknown-folder iteration and the "context owner, author member" subtest do.
- **P21 "G2 against the wrong row"** (design column) is not killed: every row of the fixture's ancestor chains is in
  one tenant. The wrong-tenant-variable mutant (M10) is killed by P0.
- **P18b (i) and (ii)** call `authorizeCommitFiles` directly ((iii) goes through `CreateCommit`): `file_commit_item` has a unique `(commit_id, file_id)` index
  (`entity/file_commit.go:50-51`, and the Peewee model), so a commit with two changes on one file fails at the item
  insert whatever the guard decides. Cases (i) and (ii) therefore pin the guard, not `CreateCommit`.
