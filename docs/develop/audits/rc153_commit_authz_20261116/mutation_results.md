# RC-153 unit 1: mutation results for the commit guard pins

Executes `mutation_plan.md` against branch `lab/rc153-commit-authz` at `0ae733bf2`. Production code and tests on the
branch were not changed: every mutant was a copy of the file, laid read-only over the worktree mount of the offline
builder (`BUILDER_EXTRA="--mount type=bind,src=<mutant>,dst=/src/<path>,readonly"`).

Command per row, one container at a time, from the worktree:

```
GO_LAB_BUILD=/home/jo/rf/ragflow-go-lab/build-u2adm LAB_RUNTIME_VISION=/home/jo/rf/ragflow_go/.runtime/vision \
  timeout 1500 bash docker/go-lab-test.sh -count=1 ./internal/service/file/... ./internal/handler/...
```

There was no `-run` filter, so every row ran the full `internal/service/file` and `internal/handler` packages.
Kills were read from the `--- FAIL:` lines and the assertion text under them. The exit code was not used.

- **Baseline (unmutated):** exit 0. `ok` for `internal/service/file`, `internal/handler` and
  `internal/handler/components_testpkg`, with 0 `--- FAIL` lines.
- **Overlay probe:** a syntax error laid over `svc` gave `[build failed]` at `file_commit.go:455`. This shows the
  overlay reaches the compiled tree, so a row with no failures would be a real survivor and not a missed mount.
- **Timing:** each row ran in 8 to 20 s.

Paths: `svc` = `internal/service/file/file_commit.go`, `hdl` = `internal/handler/file_commit.go`,
`ent` = `internal/entity/dataset.go`, `gt` = `internal/service/file/file_commit_guard_test.go`. Test names are
abbreviated to their design ID. Subtest names are as `go test` prints them (spaces become `_`).

## Results

| ID | Applied edit (actual file:line) | Compiled | Expected killers failed | Other failures | Verdict |
|---|---|---|---|---|---|
| M01 | svc:374-380 deleted (G0) | yes | yes: P14 `no_user_in_context`, killed on the `no-such-folder` iteration (`resolve commit folder no-such-folder: record not found`); P14 `context_owner,_author_member` | none | PASS |
| M02 | svc:374-380 deleted; `ctx = permission.WithIdentity(ctx, authorID, permission.TenantIDFromContext(ctx))` inserted as the first statement of `authorizeCommitFiles` (before svc:372) | yes | yes: P14 `context_member,_author_owner` | P14 `no_user_in_context` (no-such-folder iteration) | PASS |
| M03 | svc:445-450 deleted; `checker :=` at svc:444 kept | yes | yes: P1 (modify, rename), P2, P12, H4 (`/folders` route) | none; P13 survives as the plan expects | PASS |
| M03b | svc:444-453 deleted | yes | yes: P13, P1, P4 | P2, P12, P5, P6 (all 4), P7, P9 (both), P10 (both), P11 (both), P15 (both), P16, P22 G2/G3/G4/G5, P23 `forbidden_in_second_batch`, P11b (both), H4 | PASS |
| M04 | svc:448 `OperationUpdate` → `OperationCreate` | yes | yes: P1 (both), P2, H4 | none | PASS |
| M05 | svc:448 `OperationUpdate` → `OperationRead` | yes | yes: P1 (both), P2, H4 | none | PASS |
| M06 | svc:445-450 wrapped in `if len(scoped) > 0 { … }` | yes | yes: P2 | none | PASS |
| M07 | before svc:444: `if folder.ParentID == folder.ID { return permission.ErrPermissionDenied }` | yes | yes: P3, P2c, P6 `root-t/modify` + `root-t/rename` (wrong sentinel), P10 `root-t` | `TestCreateCommitAcceptsFilesInsideFolderTree` (file_commit_authorization_test.go:190) | PASS |
| M08 | svc:445-450 wrapped in `if len(scoped) == 0 { … }` | yes | yes: P12, P1 (both) | H4 | PASS |
| M09 | svc:517-521 deleted (G2) | yes | yes: P5, P22 `G2_tenant` | none | PASS |
| M10 | svc:518 `folder.TenantID` → `permission.TenantIDFromContext(ctx)` | yes | yes: P0 `tenant-other` | none | PASS |
| M11 | svc:523-552 deleted (G3) | yes | yes: P4, P16, P22 `G3_file_permission`, P11 `fm-sub-by-o` (NotFile) + `fm-kb-by-o` (NotLocal) | P23 `forbidden_in_second_batch`, P11b (both) | PASS |
| M11b | `break` inserted before svc:552 | yes | yes: P23 `forbidden_in_second_batch` | none | PASS |
| M12 | svc:531-533 deleted (kind fixed to File) | yes | yes: P9 (both, denial instead of NotFile), P10 (`folder-o`, `root-t`) | P22 `G4_not_a_folder` | PASS |
| M13 | svc:554-558 deleted (G4) | yes | yes: P9 (both), P10 (both), P22 `G4_not_a_folder` | none | PASS |
| M14 | svc:559-563 deleted (G5) | yes | yes: P6 (all 4), P7, P15 (both), P22 `G5_local` | none | PASS |
| M15 | svc:560 `!entity.IsLocalFileSource(file.SourceType)` → `file.SourceType == string(entity.FileSourceKnowledgebase)` | yes | yes: P7 | P22 `G5_local` | PASS |
| M16 | ent:146 `\|\| sourceType == "local"` dropped | yes | yes: P8 | P22 `G6_rename_collision` (its target `fo-local` is refused as NotLocal first) | PASS |
| M17 | sketch: svc:451 and svc:506 gain `operations`; G5 loop (svc:559) skips a target whose operations are all `rename`. Appendix | yes | yes: P6 `folder-kd/rename`, `root-t/rename` | none | PASS |
| M18 | svc:509 `ok {` → `ok && id != folder.ID {` | yes | yes: P10 (`folder-o`, `root-t`) | none | PASS |
| M19 | svc:554-563 (G4, G5) moved above svc:517 (G2) | yes | yes: P11 (both) | P11b (both) | PASS |
| M19b | sketch: svc:517-563 replaced by one loop over `targets` (G2, one-ref `FilterResources`, G4, G5 per target). Appendix | yes | yes: P11b `G4_target_first`, `G5_target_first` | none | PASS |
| M20 | svc:412-418 → `hasNonDelete := true`, loop sets false and breaks on `"delete"` | yes | yes: P15 (both orders) | none | PASS |
| M21a | svc:412-418 → `hasNonDelete := operations[id][0] != "delete"` | yes | yes: P15 `delete_then_rename` | none | PASS |
| M21b | svc:412-418 → `hasNonDelete := operations[id][len(operations[id])-1] != "delete"` | yes | yes: P15 `rename_then_delete` | none | PASS |
| M22 | svc:414 `operation != "delete"` → `operation == "add" \|\| operation == "modify" \|\| operation == "rename"` | yes | yes: P16 | none | PASS |
| M23 | sketch: svc:451-453 replaced by package-level `mutFolder, mutScoped` assignment; `authorizeCommitTargets(ctx, permission.NewDatabaseChecker(tx), mutFolder, []string{change.FileID}, mutScoped)` inserted before svc:325 (after the `switch`). Appendix | yes | yes: P22 `G2_tenant`, `G3_file_permission`, `G4_not_a_folder`, `G5_local` (each `refused commit wrote 2 objects`) | P4, P5, P6 `*/modify` (2), P7, P9 `modify`, P11 (both), P15 `delete_then_rename`, P23 `forbidden_in_second_batch` (501 objects), P11b (both) | PASS |
| M24 | sketch: svc:454 → `mutScoped = scoped; return nil`; `s.checkCommitRenames(ctx, tx, []entity.FileChange{change}, mutScoped)` inserted before svc:309 in `case "rename"`. Appendix | yes | yes: P22 `G6_rename_collision` (`refused commit wrote 1 objects`) | none | PASS |
| M25 | svc:488-494 deleted (`NameExists` and its checks) | yes | yes: P17, P18b (iii) `free_name_then_sibling_name`, P22 `G6_rename_collision` | none | PASS |
| M26 | svc:488 → `var n int64`; exact-case `tx.Model(&entity.File{}).Where("name = ? AND parent_id = ? AND tenant_id = ? AND id <> ?", …).Count(&n)`; `exists := n > 0` | yes | yes: P17 | none | PASS |
| M27 | svc:476 and svc:483-487 deleted | yes | yes: P18 `same_parent` | none | PASS |
| M28 | svc:483 key → `strings.ToLower(name)` | yes | yes: P18 `two_parents` | none | PASS |
| M29 | sketch: per-change claim loop over `changes` inserted after svc:476, keyed on each rename's `NewName`; per-file claim svc:483-487 deleted. Appendix | yes | yes: P18b (i) `twice_to_the_same_free_name` | none | PASS |
| M30a | svc:473 wrapped in `if _, seen := finalNames[change.FileID]; !seen { … }` (first name wins) | yes | yes: P18b (ii) `sibling_name_then_free_name`, (iii) `free_name_then_sibling_name` | none | PASS |
| M30b | sketch: `NameExists` on every rename change, inserted before svc:473. Appendix | yes | yes: P18b (ii) `sibling_name_then_free_name` | none | PASS |
| M31 | svc:488 last argument `file.ID` → `""` | yes | yes: P20 | none | PASS |
| M32 | sketch: `authorizeCommitTargets` gains `tx` (svc:451, svc:506); after the G3 `FilterResources` error check (svc:537-539), Update is demanded via `FilterResources` on every ancestor between each target and the commit folder, walked with `tx`. Appendix | yes | yes: P21 `fo-msub-file` | none | PASS |
| H-M1 | hdl:183 → `if c.Param("dataset_id") == "" && !h.folderAccessible(c, folderID) {` | yes | yes: H1 | none | PASS |
| H-M2a | hdl:201 `errors.Is(err, file.ErrCommitTargetNotFile) \|\|` dropped | yes | yes: H2 `not_a_file` | none | PASS |
| H-M2b | hdl:201 `\|\| errors.Is(err, file.ErrCommitTargetNotLocal)` dropped | yes | yes: H2 `not_local` | none | PASS |
| H-M2c | hdl:200 `\|\| errors.Is(err, file.ErrInvalidRenameTarget)` dropped | yes | yes: H2 `invalid_rename_target`, `TestFileCommit_CreateCommit_InvalidRenameIsBadRequest` | none | PASS |
| H-M3 | hdl:146 `OperationRead` → `OperationUpdate` | yes | yes: H3, all six routes (six `file_commit_test.go:1064` errors) | none | PASS |
| H-M4 | sketch: M03 on svc (svc:445-450 deleted) plus an Update folder check after hdl:186, only when `c.Param("folder_id") != ""`. Appendix | yes (rerun, see Line drift) | yes: H4 on `/api/v1/workspaces/root-r/commits` | P1 (both), P2, P12 (from the M03 part) | PASS |
| F1 | gt:107 `guardFile(guardFM, …, guardMember, …)` → `guardOwner` | yes | yes: P0 `tenant-t`, `tenant-other` | none | PASS |
| F2 | gt:302 `guardGoneTree` key `"gone-d"` → `"gone-x"` (const only, `guardDelete("gone-d")` calls unchanged) | yes | yes: P2c (`file gone-d not found in folder root-t`) | none | PASS |

**Totals:** 45 rows, 45 PASS, 0 FAIL, 0 compile failures, 0 survivors.

## Line drift

There was none. Every svc, hdl, ent and gt line the plan names was checked against the current files at `0ae733bf2`
before mutating, and each matched: svc:372-380, 412-418, 444-454, 466-494, 506-563, 309, 325-326; hdl:146, 183-186,
200-201; ent:146; gt:107, gt:302. Mutants were applied as exact-string replacements that assert exactly one match, so
any drift would have stopped generation.

Notes on how rows were executed, none of which is drift:

- **H-M4, first run:** it reported `[setup failed]`. The cause was a harness defect, not the mutant: both overlays
  were staged under the basename `file_commit.go` in one directory, so the handler copy overwrote the service copy
  and was mounted over `svc` as well (`found packages file … and handler … in /src/internal/service/file`). The
  overlays were restaged under path-unique names and the row was rerun; the table records the rerun. No other row
  laid two files with the same basename.
- **M23 plan text:** the plan expects "one Put of the earlier `add`" for each P22 cell. The sketch puts the
  per-change check after the `switch`, so the refused change has already done its own Put, and the pins report
  `refused commit wrote 2 objects`. The kill is unaffected.
- **M23 and M24 threading:** `authorizeCommitFiles` keeps its signature, because gt:724 calls it directly and a
  changed signature would break the test build. The folder row and `scoped` reach `CreateCommit` through
  mutant-only package variables. No test in either package calls `t.Parallel`.
- **M25 and M30a, P18b (iii):** the kill comes from the wrong sentinel. Once the G6 refusal is gone, the commit
  fails at the item insert with `duplicated key not allowed` (the unique `(commit_id, file_id)` index) instead of
  `ErrInvalidRenameTarget`.

## Survivors

None. Every listed expected killer failed in every row.

The plan's "Known limits" section stands as written; those mutants were not run here (Read for Update on G3, Create
in `folderAccessible`, checker before the last locking read, `dao.DB` for `tx`, lock order).

## Appendix: sketch diffs

These are the exact diffs for the sketch rows, against `0ae733bf2`.

### M17

```diff
--- a/internal/service/file/file_commit.go
+++ b/internal/service/file/file_commit.go
@@ -448,7 +448,7 @@
 	}, permission.OperationUpdate); err != nil {
 		return commitPermissionError(err, "folder "+folder.ID)
 	}
-	if err := authorizeCommitTargets(ctx, checker, &folder, ids, scoped); err != nil {
+	if err := authorizeCommitTargets(ctx, checker, &folder, ids, scoped, operations); err != nil {
 		return err
 	}
 	return s.checkCommitRenames(ctx, tx, changes, scoped)
@@ -503,7 +503,7 @@
 // the kind checks, so a caller without Update on a row learns nothing about
 // its type or source. Targets are visited in request order, so the error
 // names the first offending ID; any refusal refuses the whole commit.
-func authorizeCommitTargets(ctx context.Context, checker *permission.Checker, folder *entity.File, ids []string, scoped map[string]*entity.File) error {
+func authorizeCommitTargets(ctx context.Context, checker *permission.Checker, folder *entity.File, ids []string, scoped map[string]*entity.File, operations map[string][]string) error {
 	targets := make([]*entity.File, 0, len(scoped))
 	for _, id := range ids {
 		if file, ok := scoped[id]; ok {
@@ -557,6 +557,16 @@
 		}
 	}
 	for _, file := range targets {
+		allRename := true
+		for _, op := range operations[file.ID] {
+			if op != "rename" {
+				allRename = false
+				break
+			}
+		}
+		if allRename {
+			continue
+		}
 		if !entity.IsLocalFileSource(file.SourceType) {
 			return fmt.Errorf("%w: %s", ErrCommitTargetNotLocal, file.ID)
 		}
```

### M19b

```diff
--- a/internal/service/file/file_commit.go
+++ b/internal/service/file/file_commit.go
@@ -518,45 +518,21 @@
 		if file.TenantID != folder.TenantID {
 			return fmt.Errorf("%w: file %s is outside the tenant of folder %s", permission.ErrPermissionDenied, file.ID, folder.ID)
 		}
-	}
-
-	for start := 0; start < len(targets); start += commitPermissionBatchSize {
-		end := start + commitPermissionBatchSize
-		if end > len(targets) {
-			end = len(targets)
-		}
-		refs := make([]permission.ResourceRef, 0, end-start)
-		for _, file := range targets[start:end] {
-			kind := permission.ResourceKindFile
-			if file.Type == FileTypeFolder {
-				kind = permission.ResourceKindFolder
-			}
-			refs = append(refs, permission.ResourceRef{Kind: kind, ID: file.ID})
+		kind := permission.ResourceKindFile
+		if file.Type == FileTypeFolder {
+			kind = permission.ResourceKindFolder
 		}
-		accessible, err := checker.FilterResources(ctx, refs, permission.OperationUpdate)
+		ref := permission.ResourceRef{Kind: kind, ID: file.ID}
+		accessible, err := checker.FilterResources(ctx, []permission.ResourceRef{ref}, permission.OperationUpdate)
 		if err != nil {
 			return err
 		}
-		if len(accessible) != len(refs) {
-			allowed := make(map[permission.ResourceRef]struct{}, len(accessible))
-			for _, ref := range accessible {
-				allowed[ref] = struct{}{}
-			}
-			for _, ref := range refs {
-				if _, ok := allowed[ref]; !ok {
-					return fmt.Errorf("%w: file %s", permission.ErrPermissionDenied, ref.ID)
-				}
-			}
-			return permission.ErrPermissionDenied
-		}
-	}
-
-	for _, file := range targets {
+		if len(accessible) != 1 {
+			return fmt.Errorf("%w: file %s", permission.ErrPermissionDenied, ref.ID)
+		}
 		if file.Type == FileTypeFolder {
 			return fmt.Errorf("%w: %s", ErrCommitTargetNotFile, file.ID)
 		}
-	}
-	for _, file := range targets {
 		if !entity.IsLocalFileSource(file.SourceType) {
 			return fmt.Errorf("%w: %s", ErrCommitTargetNotLocal, file.ID)
 		}
```

### M23

```diff
--- a/internal/service/file/file_commit.go
+++ b/internal/service/file/file_commit.go
@@ -322,6 +322,9 @@
 				}
 			}
 
+			if err := authorizeCommitTargets(ctx, permission.NewDatabaseChecker(tx), mutFolder, []string{change.FileID}, mutScoped); err != nil {
+				return err
+			}
 			// Save commit item
 			if err := tx.Create(item).Error; err != nil {
 				return fmt.Errorf("failed to create commit item: %w", err)
@@ -448,9 +451,7 @@
 	}, permission.OperationUpdate); err != nil {
 		return commitPermissionError(err, "folder "+folder.ID)
 	}
-	if err := authorizeCommitTargets(ctx, checker, &folder, ids, scoped); err != nil {
-		return err
-	}
+	mutFolder, mutScoped = &folder, scoped
 	return s.checkCommitRenames(ctx, tx, changes, scoped)
 }
 
@@ -1567,3 +1568,7 @@
 	hash := sha256.Sum256(data)
 	return hex.EncodeToString(hash[:])
 }
+
+// mutant-only threading of the guard state into CreateCommit
+var mutFolder *entity.File
+var mutScoped map[string]*entity.File
```

### M24

```diff
--- a/internal/service/file/file_commit.go
+++ b/internal/service/file/file_commit.go
@@ -306,6 +306,9 @@
 				item.OldName = &change.OldName
 				item.NewName = &newName
 
+				if err := s.checkCommitRenames(ctx, tx, []entity.FileChange{change}, mutScoped); err != nil {
+					return err
+				}
 				if err := tx.Model(&entity.File{}).Where("id = ?", change.FileID).Update("name", newName).Error; err != nil {
 					return fmt.Errorf("failed to rename file: %w", err)
 				}
@@ -451,7 +454,8 @@
 	if err := authorizeCommitTargets(ctx, checker, &folder, ids, scoped); err != nil {
 		return err
 	}
-	return s.checkCommitRenames(ctx, tx, changes, scoped)
+	mutScoped = scoped
+	return nil
 }
 
 // checkCommitRenames refuses a rename whose final name collides, ignoring
@@ -1567,3 +1571,7 @@
 	hash := sha256.Sum256(data)
 	return hex.EncodeToString(hash[:])
 }
+
+// mutant-only threading of the guard state into CreateCommit
+var mutFolder *entity.File
+var mutScoped map[string]*entity.File
```

### M29

```diff
--- a/internal/service/file/file_commit.go
+++ b/internal/service/file/file_commit.go
@@ -474,17 +474,26 @@
 	}
 
 	claimed := make(map[string]string, len(renamed))
+	for _, change := range changes {
+		if change.Operation != "rename" {
+			continue
+		}
+		file, ok := scoped[change.FileID]
+		if !ok {
+			return fmt.Errorf("%w: file %s not found", permission.ErrPermissionDenied, change.FileID)
+		}
+		key := file.ParentID + "\x00" + strings.ToLower(change.NewName)
+		if other, taken := claimed[key]; taken {
+			return fmt.Errorf("%w: files %s and %s are both renamed to %q", ErrInvalidRenameTarget, other, change.FileID, change.NewName)
+		}
+		claimed[key] = change.FileID
+	}
 	for _, id := range renamed {
 		file, ok := scoped[id]
 		if !ok {
 			return fmt.Errorf("%w: file %s not found", permission.ErrPermissionDenied, id)
 		}
 		name := finalNames[id]
-		key := file.ParentID + "\x00" + strings.ToLower(name)
-		if other, taken := claimed[key]; taken {
-			return fmt.Errorf("%w: files %s and %s are both renamed to %q", ErrInvalidRenameTarget, other, id, name)
-		}
-		claimed[key] = id
 		exists, err := s.fileDAO.NameExists(ctx, tx, name, file.ParentID, file.TenantID, file.ID)
 		if err != nil {
 			return fmt.Errorf("check rename target of file %s: %w", id, err)
```

### M30b

```diff
--- a/internal/service/file/file_commit.go
+++ b/internal/service/file/file_commit.go
@@ -470,6 +470,15 @@
 		if _, seen := finalNames[change.FileID]; !seen {
 			renamed = append(renamed, change.FileID)
 		}
+		if file, ok := scoped[change.FileID]; ok {
+			exists, err := s.fileDAO.NameExists(ctx, tx, change.NewName, file.ParentID, file.TenantID, file.ID)
+			if err != nil {
+				return err
+			}
+			if exists {
+				return fmt.Errorf("%w: %q", ErrInvalidRenameTarget, change.NewName)
+			}
+		}
 		finalNames[change.FileID] = change.NewName
 	}
 
```

### M32

```diff
--- a/internal/service/file/file_commit.go
+++ b/internal/service/file/file_commit.go
@@ -448,7 +448,7 @@
 	}, permission.OperationUpdate); err != nil {
 		return commitPermissionError(err, "folder "+folder.ID)
 	}
-	if err := authorizeCommitTargets(ctx, checker, &folder, ids, scoped); err != nil {
+	if err := authorizeCommitTargets(ctx, tx, checker, &folder, ids, scoped); err != nil {
 		return err
 	}
 	return s.checkCommitRenames(ctx, tx, changes, scoped)
@@ -503,7 +503,7 @@
 // the kind checks, so a caller without Update on a row learns nothing about
 // its type or source. Targets are visited in request order, so the error
 // names the first offending ID; any refusal refuses the whole commit.
-func authorizeCommitTargets(ctx context.Context, checker *permission.Checker, folder *entity.File, ids []string, scoped map[string]*entity.File) error {
+func authorizeCommitTargets(ctx context.Context, tx *gorm.DB, checker *permission.Checker, folder *entity.File, ids []string, scoped map[string]*entity.File) error {
 	targets := make([]*entity.File, 0, len(scoped))
 	for _, id := range ids {
 		if file, ok := scoped[id]; ok {
@@ -537,6 +537,34 @@
 		if err != nil {
 			return err
 		}
+		ancestors := make([]permission.ResourceRef, 0)
+		seenAncestor := make(map[string]bool)
+		for _, file := range targets[start:end] {
+			p := file.ParentID
+			for p != "" && p != folder.ID {
+				var row entity.File
+				if err := tx.Where("id = ?", p).First(&row).Error; err != nil {
+					return err
+				}
+				if !seenAncestor[row.ID] {
+					seenAncestor[row.ID] = true
+					ancestors = append(ancestors, permission.ResourceRef{Kind: permission.ResourceKindFolder, ID: row.ID})
+				}
+				if row.ParentID == row.ID {
+					break
+				}
+				p = row.ParentID
+			}
+		}
+		if len(ancestors) > 0 {
+			allowedAncestors, err := checker.FilterResources(ctx, ancestors, permission.OperationUpdate)
+			if err != nil {
+				return err
+			}
+			if len(allowedAncestors) != len(ancestors) {
+				return permission.ErrPermissionDenied
+			}
+		}
 		if len(accessible) != len(refs) {
 			allowed := make(map[permission.ResourceRef]struct{}, len(accessible))
 			for _, ref := range accessible {
```

### H-M4

```diff
--- a/internal/service/file/file_commit.go
+++ b/internal/service/file/file_commit.go
@@ -442,12 +442,6 @@
 	// rows it judges are already held, and locking the dataset rows behind a
 	// link would hold them across the object writes of the commit.
 	checker := permission.NewDatabaseChecker(tx)
-	if err := checker.CheckResource(ctx, permission.ResourceRef{
-		Kind: permission.ResourceKindFolder,
-		ID:   folder.ID,
-	}, permission.OperationUpdate); err != nil {
-		return commitPermissionError(err, "folder "+folder.ID)
-	}
 	if err := authorizeCommitTargets(ctx, checker, &folder, ids, scoped); err != nil {
 		return err
 	}
--- a/internal/handler/file_commit.go
+++ b/internal/handler/file_commit.go
@@ -185,6 +185,16 @@
 		return
 	}
 
+	if c.Param("folder_id") != "" {
+		if err := permission.NewDatabaseChecker(dao.DB).CheckResource(c.Request.Context(), permission.ResourceRef{
+			Kind: permission.ResourceKindFolder,
+			ID:   folderID,
+		}, permission.OperationUpdate); err != nil {
+			common.RespondError(c, common.CodeNotFound, "Workspace not found")
+			return
+		}
+	}
+
 	var req CreateCommitRequest
 	if err := c.ShouldBindJSON(&req); err != nil {
 		common.RespondError(c, common.CodeBadRequest, err.Error())
```
