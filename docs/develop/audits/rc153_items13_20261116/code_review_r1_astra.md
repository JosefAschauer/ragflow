# RC-153 unit 3: code review r1 (astra)

Reviewer: codex gpt-6-astra (profile: default). Read-only sandbox, exit 0.
- No tracked file changed. `.serena/` appeared in the worktree during the run (untracked); `.codegraph/` was there
  before.
- Every finding was checked against the code by the invoking reviewer agent (Claude). Severities in the table show
  Codex's rating and the final rating side by side. Rows marked "agent" are the agent's own additions.
- Raw output: `/tmp/claude-1000/-home-jo-rf-ragflow-go/14ccc3de-b7f1-4ea2-bcd9-5b05134ada93/scratchpad/codex_rc153u3_r1.out`.

Scope:
- `git diff spike/go-qdrant-rc1...lab/rc153-u3 -- internal/ cmd/` at 14efb43a8 (7568 diff lines), worktree
  `/home/jo/rf/ragflow_go-rc153u3`.
- Design compared: the worktree's `design.md`, whose §3.5 carries fold-ins 1-3. It differs from the main checkout's
  copy in §1, §3.5 and U9.
- Deviation records read: `mutation_results.md` §U8-U6 and Follow-up, and rebase records L44-L51.
- Nothing was built or run. The test and mutant results in the brief were taken as given.

**Direct answer.** The invariant "no committed File or file_commit_item row names a (bucket, key) whose object was
removed" holds under MinIO and S3 addressing for every writer enumerated below. It fails under OSS shared-bucket mode
(F1, pre-existing). Lock orders match the corrected §3.5, with one exception: the owner-gone repair does not lock its
File row (F3).

## Impact checked

CodeGraph is initialized in the worktree.
- Codex used the CLI (`callers`, `impact`, `callees`, `node`) and Serena for the storage interface and the
  `FileDAO.Create` references.
- The agent re-ran `codegraph callers` for `MergeDuplicateFolders`, `newAFileFromDataset`, `InitDatasetDocs`,
  `LockParentFolder`, `ReleaseFileObject`, `LockFileObjectNamer`, `addFileFromKB` and `DeleteFiles`.
- Literal sweeps covered the removers (`Remove(`, `RemoveBucket(`, `RemoveEmptyBucket(`, `DeleteByIDs(`) and the
  creators (`Put(`, `Copy(` outside `internal/storage/`, non-test).
- The creator sweep agrees with the implementer's gopls sweep (worktree `design.md` §1). The folder-bucket creators
  are only `file_commit.go:298`, `file_folder.go:819` and the upload Put. `file_commit.go:833` (`RecordPageEdit`)
  writes the dataset bucket. Every other Put and Copy targets dataset, download, sandbox or fork buckets.
  `labdata/importer.go:1049` is the offline importer, outside the protocol by design.

| Symbols | Callers / writers / readers reached |
|---|---|
| `FileObjectNamed`, `ReleaseFileObject`, `releaseFileObjectTx` | `releaseCommitObjects`, move/upload `releaseFileObjects`, `releaseDeletion`, admin `releaseFileObjects`, `releaseOwnerGone`. Each runs after its caller's transaction returned; none passes a transaction. |
| `LockFileObjectNamer`, `admitOldSide` | `CreateCommit` modify/delete only: a plain candidate read, then `FOR SHARE` by PK and a re-check (fold-in 2) |
| `CreateCommit`, `authorizeCommitFiles`, `lockedCommitFiles`, `lockFolderAncestry` | commit handler. The Put bucket (the target's parent) is the commit folder or an ancestor that the level walk has locked `FOR UPDATE`. |
| `MoveFiles`, `moveIntoFolder`, `lockMoveRows`, `refuseMoveIntoOwnSubtree`, `folderObjectKey` | move handler. Roots first in their own statement, then one id-ordered statement (fold-in 1). Upload shares `folderObjectKey`. |
| `LockParentFolder` | `UploadFile`, `CreateFolder`, `createFolderRecursive`, `CreateSpace`, DAO and service `addFileFromKB` |
| `MergeDuplicateFolders` | `initSkillsFolder`, `InitDatasetDocs`, `newAFileFromDataset`. All pass `dao.DB`. |
| `DeleteFiles`, `deleteFileRow`, `deleteFolderRecordsRecursive`, `releaseDeletion` | file handler, `CreateSpace` purge, `asyncDeleteSpace`. None runs inside a transaction. |
| `deleteDatabaseRows`, `lockReleasedObjects`, admin `releaseFileObjects` | admin `DeleteUser`: pairs read `FOR UPDATE` in the retried row transaction and released after it |
| `ownerGoneFile`, `releaseOwnerGone` | `applyRepairEntry` |
| residual inserts `newAFileFromKB`, DAO `newAFileFromDataset`, repair `moveToOwnFileRow`, `initSkillsFolder`, `getSkillsFolderID` | `ensureKBFolder`, dataset init, repair adoption, root listing |
| storage backends' `resolveBucketAndPath` | `Storage.Move`, `moveWithRollback` and `reparentAndDeleteFolder` are gone. The remaining `Remove` callers outside `ReleaseFileObject` address dataset buckets only. |

## Findings

| # | Severity (Codex → final) | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|
| F1 | High → Medium (pre-existing, OSS shared mode only) | internal/storage/oss.go:98-109; internal/dao/file_object.go:75-99, :220-235 | With `oss.bucket` set, every logical bucket maps to one physical bucket with no bucket segment, so `(F, .objects/h)` and `(G, .objects/h)` are one object. O2 is evaluated per logical bucket. | Refuse folder-bucket commits under OSS shared mode, or put the logical bucket into the OSS key (a migration). Register entry. | VERIFIED |
| F2 | Medium → Medium | internal/service/skill_space.go:268-270, :325-334 | `CreateSpace` logs a failed purge (1213/1205 or `ErrFolderNotEmpty` from `DeleteFiles`) and creates a second same-name space folder anyway. A conflict on its own insert answers `CodeOperatingError`, not `CodeConflict`. | Return the purge error. Map `IsLockConflict` / `ErrFolderNotEmpty` to `CodeConflict`. | VERIFIED |
| F3 | Medium → Low (silent §3.5 deviation) | internal/service/document/linked_file_repair.go:613-623, :657-668 | The owner-gone row transaction re-checks with a plain `Take`, deletes by id only and releases the planned `(e.Bucket, e.Key)`. §3.5 has it lock the File row, and L51 does not record a deviation. A move that commits between the read and the DELETE gets its new row deleted, and `(G, k2)` leaks. | `FOR UPDATE` on the File row as the transaction's first statement. Release the pair read from the locked row. | VERIFIED |
| F4 | Medium → Low (mostly recorded) | internal/service/document/linked_file_repair.go:788 (new); document_upload.go:292 and dao/file.go:604 (already recorded as design R11) | Knowledgebase folder and File inserts take no parent lock, so a dedup merge or folder delete can orphan rows. They are non-LOCAL; no object is involved. R11 already lists `newAFileFromKB` and `newAFileFromDataset`. The repair's `moveToOwnFileRow` insert is not listed. | Add `moveToOwnFileRow` to R11 / the register. | VERIFIED |
| F6 | agent: Low (§3.5 cell missing) | internal/service/file/file_folder.go:877-879; internal/dao/file_object.go:310, :327 | Non-folder move against dedup. The mover locks `{X, dup, dest}` in id order without the root. When `X < dup` it holds X and waits on dup. The dedup holds root, keep and dup, and `UPDATE … WHERE parent_id = dup` needs X. That is a cycle. The worktree §3.5 lists only the folder-move, commit and history-delete cells. The outcome is correct: 1213, the move answers 409 and releases its copy, and the dedup logs "skipped on conflict". | Add the cell to §3.5 / DD3. No code change. | VERIFIED by reading, not run |
| F7 | agent: Low | internal/service/file/file_folder.go:667-672 | The rename-only branch (no destination) swaps the DB error for `errors.New("Database error (File rename)!")`. A 1205, for example while a commit holds the File row across its Puts, answers `CodeBadRequest`, not `CodeConflict`. | Wrap with `%w`, or map the conflict before replacing the error. | VERIFIED |

F5 (agent, withdrawn as a finding): commit add/modify re-points `File.location` (file_commit.go:308-313) without
releasing the previous upload-key object. This is the recorded deferral "D7b superseded pre-commit upload objects:
deferred with Q5" (design §5), a leak only.

Detail per finding (UNIT, VERDICT, REASON, EVIDENCE, SCOPE):

- **F1.** UNIT: U1/U2/storage. VERDICT: RECORD (fix optional).
  - REASON: Identical content committed in folders F and G is one physical key under OSS shared mode. Deleting F's
    history releases `(F, .objects/h)`, which finds no F namer and removes the key that G's File and item still
    name. No concurrency is needed.
  - Pre-existing: before this unit, M5 removed each File's location unconditionally, with the same effect.
  - Uploads and moves are not affected, because `folderObjectKey` checks `ObjectExists`, which resolves to the
    physical key.
  - MinIO and S3 put the logical bucket into the path (storage/doc.go:34-39). The lab runs MinIO and is not
    affected. doc.go:48-49 already notes that OSS cannot scope removals.
  - SCOPE: OSS backend, or a refusal in `CreateCommit`/`ReleaseFileObject` under OSS shared mode.
- **F2.** UNIT: U5/U8 (F5 fold-in). VERDICT: FIX.
  - REASON: In the commit-against-history-delete cycle (§3.5 accepted cell; integration pin
    file_object_mysql_integration_test.go:480), the purge can be the deadlock victim. `CreateSpace` then creates a
    duplicate-named folder and space and reports success.
  - Rows and objects stay consistent: `DeleteFiles` released only what it deleted.
  - The swallow predates this unit. The purge can newly fail with conflicts because it now runs through U5.
  - SCOPE: `CreateSpace` only.
- **F3.** UNIT: U6. VERDICT: FIX (small).
  - REASON: r2 F2 asked U6 to read its pairs under its locking scope. User delete does that (`lockReleasedObjects`);
    the repair does not.
  - The result is a stale delete plus a leak. It never loses a named object, because release re-checks O2.
  - Reach is narrow: an authorized move must still be in flight after both the tenant row and the creator row are
    gone.
  - SCOPE: `releaseOwnerGone` / `ownerGoneFile`.
- **F4.** UNIT: U8/U9 residue. VERDICT: RECORD.
  - REASON: Fold-in 3 covered CreateSpace and both `addFileFromKB` writers. R11 records two of the remaining
    inserts; the repair insert is the gap.
  - SCOPE: R11 text / the register.
- **F6.** UNIT: U4/U9. VERDICT: DOC.
  - REASON: R2-1 fixed the folder-move cell only.
  - SCOPE: design §3.5.
- **F7.** UNIT: U4 handler mapping. VERDICT: FIX (one line).
  - REASON: The "Follow-up" mapping covers the move branch, but not the rename-only branch, which §3.3 leaves
    unchanged.
  - SCOPE: `MoveFiles` rename-only branch.

## Verified clean

- **Release (O3).** It runs in its own transaction: bucket row `FOR UPDATE`, the O2 predicate as the first plain
  read, then `ObjectExists`/`Remove`. Errors keep the object. No caller passes a transaction.
- **Commit.** The Put bucket row is locked before the Put (file_commit.go:254, :298, :639-689).
  - Compensation runs after rollback and is gated by O2, so a same-hash key that an earlier committed row names
    stays.
  - Admission follows the r2 shape: candidates from a plain read, locked `FOR SHARE` by PK, clause columns
    re-checked (file_object.go:113-158).
- **Move.**
  - Lock order: roots first in their own statement, then the rest in one id-ordered statement (file_folder.go:853-886,
    matching worktree §3.5). The first plain read comes after the locks.
  - Rows are re-validated on the locked versions. The destination key contains no `/` and is free of objects and
    File rows.
  - Copies are released on failure. Sources are released after the commit. A folder source moves no object.
- **Upload and folder create.** The parent is locked; name, key, Put and insert all happen under that lock.
  Rollback goes through O2.
- **File and folder delete.**
  - The row is locked, and the pair comes from the locked row.
  - For a folder: lock, then the child re-check as the first read (`ErrFolderNotEmpty`), then the row, commits and
    items are deleted.
  - Releases come after the rows. `RemoveEmptyBucket` is the only bucket remover.
- **User delete.** The pairs are read `FOR UPDATE` inside the retried row transaction. Releases run only after a
  successful commit.
- **Dedup.** It locks the root, then keep and the duplicates by PK, re-reads placement on the locked rows, skips, and
  logs conflicts.
- **CreateSpace.** It locks the skills-folder parent and clears the cache on `ErrParentFolderGone`.
- **Conflict mapping.** Commit, upload, folder create, the move branch and delete map 1213/1205 to `CodeConflict`.
  Errors are wrapped with `%w`. Rename-only is the exception (F7).
- **Storage I/O under row locks** happens only where the design allows it: commit Puts, move `ObjectExists`/`Copy`,
  upload `ObjectExists`/`Put`, and release `ObjectExists`/`Remove`.

## Tests touched

None. This was a read-only review; nothing was built or run.

## Remaining risk

| Risk | Class |
|---|---|
| F1 OSS shared-bucket aliasing of `.objects/<h>` across folders | pre-existing, config-conditional; register candidate |
| F2 swallowed purge conflict in CreateSpace | reach is new (the purge now runs through U5); the swallow is pre-existing |
| F3 repair plain read: stale delete plus leak | silent deviation from §3.5, new code path |
| F4 `moveToOwnFileRow` orphan-row class | pre-existing; add to R11 |
| F6 non-folder move against dedup cycle | doc gap; behaviour correct |
| F7 rename-only 1205 answered as BadRequest | pre-existing branch, not covered by the new mapping |
| D7b upload-key leak on commit (F5), D9 dedup re-parent of LOCAL children | recorded deferrals |

## Verdict

**SHIP WITH FIXES.** The invariant holds under MinIO and S3; the OSS shared-bucket exception (F1) is pre-existing and
goes to the register. Fix F2, F3 and F7 (each small and local). Record F4 (`moveToOwnFileRow` in R11) and add the
F6 cell to §3.5.
