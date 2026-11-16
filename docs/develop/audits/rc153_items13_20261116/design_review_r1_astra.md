# RC-153 unit 3 design v1: review round 1 (gpt-6-astra)

Reviewer: codex gpt-6-astra (profile: default)

Scope: `design.md` at `845cf0277`. Read-only; nothing built or run. Each Codex finding was re-checked against the
cited code by the reviewer agent; severities adjusted where noted. Findings marked "(agent)" come from that pass.
"VERIFIED" means verified from source plus an explicit interleaving, not reproduced on MySQL.

## Impact checked

CodeGraph is initialized (CLI, repo root). Tools: CodeGraph `callers`/`impact`/`callees`/`node`; Serena
`find_referencing_symbols` for `Storage.Remove` and the `RemoveObj` callback.

| Symbols | Callers / writers / readers found |
|---|---|
| `authorizeCommitFiles`, `lockedCommitFiles`, `ensureFilesInFolder`, `checkCommitRenames` | `CreateCommit` (`file_commit.go:187`), test helper `authorize`; lock set = commit folder, non-delete targets, their current ancestors up to the commit folder (`file_commit.go:383, :402, :591-647`). Delete-only ids and historical (old-side) buckets are **not** in the lock set |
| `CreateCommit`, `fileTreeContains`, `GetCommitFileContent`, `computeLiveFileHash`, `GetUncommittedChanges` | commit handler only |
| `MoveFiles`, `moveEntryRecursive`, `renameLinkedDocuments`, `moveWithRollback` | `POST /files/move`; backends' `Move` |
| `DeleteFiles`, `deleteSingleFile`, `deleteFolderRecursive`, `removeFileObject`, `removeFolderObjectsRecursive`, `*Records*` | file handler, `SkillSpaceService.asyncDeleteSpace`; object removed before rows today; File row read unlocked at `file_delete.go:21` |
| `deleteUserData` → `deleteExternalData` | external (object) removal at `user_delete.go:151`, **before** the retried row transaction (`:155-167`) |
| `releaseOwnerGone` | `applyRepairEntry` (`linked_file_repair.go:587`); `Remove` at `:677` before the row delete at `:681-687` |
| `initSkillsFolder`, `reparentAndDeleteFolder` | `listFiles`; `InitDatasetDocs`, `newAFileFromDataset`; unlocked `parent_id` rewrites (`file_folder.go:225`, `dao/file.go:516-519`) |
| `UploadFile` | upload handler; unlocked key choice `file_upload.go:129-134`, `Put :149`, rollback `Remove :172` |
| `Storage.Put/Copy/Remove/RemoveEmptyBucket` | folder-bucket sites: commit, upload, move, file/folder delete, user delete, repair. Other Copy/Put callers target dataset, downloads or sandbox buckets |
| `RemoveObj` callback | fork-run gateway; bucket provenance not fully closed (enumeration limit, as the design states) |
| new `named`, `release` | design only; evaluated against every site above |

## Findings

### F1. Old-side admission is not serialised against `release` of the historical bucket
- UNIT: U1/U2. SEVERITY: High. VERDICT: FIX REQUIRED. VERIFIED.
- REASON: The commit evaluates `named(old bucket, old key)` (design §4 step 7, Q2), but its lock set covers only the
  commit folder, non-delete targets and their *current* ancestry. The old bucket is unlocked whenever the File moved to
  a non-ancestor since the previous entry, and always for a delete tombstone of a gone File. The predicate is also a
  plain read on the commit's REPEATABLE READ snapshot (established early by authorization reads), so a late lock on the
  old bucket would not refresh it. When the old bucket's folder row is gone (B deleted while F's history names
  `(B,S)`, pin D7) there is no row to lock at all; O3's "no row is fine" holds for creators, not for this admission.
- Interleaving: B and C are siblings under F. X committed in B through F by user U (item I1 names `(B,S)`), then moved
  to C (`(B,S)` kept by I1). Commit T2 (`modify` X through F) locks F, X, C; its `named(B,S)` sees I1. Admin deletes U:
  `release(B,S)` (I1 excluded, or I1 already gone) locks B (free), finds no other namer, removes the object. T2 commits
  an item with `old_bucket=B, old_hash=S`: a committed row names a missing object; R7's old-side read fails.
- EVIDENCE: `internal/service/file/file_commit.go:383, :402, :410-436, :591-647`; `internal/admin/user_delete.go:1018-1024, :1140-1145`; design.md:126-129, :231-234, :296-299, :426-429.
- SCOPE: U2 old-side admission and the U1 contract. A row lock on the old bucket is insufficient (absent rows, stale
  snapshot). One workable shape: read the namer rows with a locking read (`FOR SHARE` on the matching item/File rows)
  so the deleter's row removal waits for the commit, combined with F2's rows-before-release order. Integration pins:
  historical-bucket release vs old-side admission, with a pre-established RR snapshot and with an absent bucket row.

### F2. User delete and owner-gone repair release objects while the excluded rows are still committed
- UNIT: U1/U6. SEVERITY: High. VERDICT: FIX REQUIRED. VERIFIED.
- Pre-existing for File namers (today's user delete and repair already remove objects before rows, File-only check);
  new for item namers, which this design introduces.
- REASON: Both paths remove objects before their row transaction (`deleteExternalData` runs before the retried row
  tx; `releaseOwnerGone` removes before deleting the File). With `excluding` the predicate ignores rows that are still
  visible to everyone else, so (a) a failed or exhausted row transaction leaves committed Files/items naming removed
  bytes, and (b) in the window between release and row deletion a concurrent commit's C14 check sees the excluded
  item as a live namer and records an old side for an already-removed object, which is exactly the case C14 exists for.
- EVIDENCE: `internal/admin/user_delete.go:151-167` (external first, row tx retried after); `internal/service/document/linked_file_repair.go:671-687`; design.md:294, :314-316, :389, :499, :518.
- SCOPE: U6 ordering: delete the naming rows (or mark them) in the row transaction first, then `release` without
  exclusion sets; restate the U6 failure state; pin "release then row-tx failure" and "commit admission during user
  delete".

### F3. Upload is a creator outside the folder-row protocol (Q9 claim false)
- UNIT: U1/U4 (upload exception M9). SEVERITY: High (lost bytes for a committed row); the race is pre-existing in kind
  but the design's "every creator holds FOR UPDATE on the bucket row" (Q9) and the M9 "narrowed" claim do not hold.
  VERDICT: FIX REQUIRED (protocol or stated limit). VERIFIED.
- REASON: Upload picks a key by an unlocked `ObjExist` loop, Puts, then inserts the row, and on insert failure removes
  the key unconditionally. U4 now uses the same key function (A2) for the move destination, under the destination
  lock that upload never takes.
- Interleaving: upload and move of same-named content into G both see key `k` free; the move copies to `k` and
  commits its row; the upload's Put overwrites `k` (the moved File now serves the upload's bytes); if the upload's row
  insert then fails, rollback `Remove(k)` deletes the object the moved row names.
- EVIDENCE: `internal/service/file/file_upload.go:129-134, :149, :170-172`; design.md:231-234, :319, :339-341.
- SCOPE: upload key allocation/Put/rollback joins the folder-row lock (or rollback goes through `release` and Put uses
  a create-if-absent primitive); or the design records this as an explicit pre-existing limit with a register entry.

### F4. D9 deferral breaks the new cycle invariant, not only A1
- UNIT: U4 / D9. SEVERITY: Medium (codex: High; downgraded by the verifier: needs a pre-existing duplicate folder plus
  a concurrent folder move). VERDICT: DEFERRAL UNSAFE AS JUSTIFIED. VERIFIED.
- REASON: The dedup writers rewrite `parent_id` without the tenant-root lock and without a cycle re-check. With
  duplicate folders K (kept) and D under the root, C under D: U4 validly moves K under C and commits; dedup then sets
  `C.parent_id = K`, giving `K -> C -> K`, which feeds the unbounded walks (`dao/file.go:302-320`). `MoveFiles` has no
  type or system-folder refusal (`file_folder.go:534-665`; `checkFileTreeAccess`, `access.go:25-50`, is
  permission-only; whether permissions deny moving a skills/.knowledgebase folder was not checked). The design's §5 D9 row argues only the A1 violation.
- EVIDENCE: `internal/service/file/file_folder.go:210-231`; `internal/dao/file.go:514-524`; design.md:166-171, :277, :473.
- SCOPE: either the two dedup writers take the tenant-root lock and re-check ancestry (minimal, does not need the
  layering change), or the D9 deferral states the cycle hazard with reach evidence and an operator decision.

### F5. Folder delete has no admission barrier against moves (or uploads) into the folder
- UNIT: U4/U5. SEVERITY: Medium (codex: High; pre-existing race, but U5 adds a folder-row lock and the design claims
  it orders waiters). VERDICT: FIX REQUIRED. VERIFIED by reading.
- REASON: U5 deletes descendants first, then locks and deletes the folder row; a move into F that locks F in between
  commits a child after the drain, and U5 then deletes F under it: a live File whose parent does not resolve (and whose
  object sits in an orphaned bucket). §3.5 also says delete takes "no locks of its own", contradicting §6's locked
  folder transaction, so delete is absent from the deadlock analysis.
- EVIDENCE: `internal/service/file/file_delete.go:143-163, :203-233, :235-249` (children enumerated unlocked, folder row deleted last); design.md:332, :388, :506-509.
- SCOPE: U5's locked transaction re-checks "no children" (refuse/retry) after taking the folder lock; §3.5 row for
  delete; MySQL pin move-into-folder-during-delete.

### F6 (agent). Lock-wait timeout has no named failure state
- UNIT: U2/U4 handlers. SEVERITY: Low. VERIFIED.
- REASON: Only a deadlock abort (1213) is mapped to `CodeConflict`. A commit holds its folder and target locks across
  its Puts (network I/O), so a waiting move or `release` can hit `innodb_lock_wait_timeout` (1205), which surfaces as a
  generic error (for `release`: kept-on-error). `CodeConflict` = 409 is the application code (`common/error_code.go:52`)
  sent with HTTP 200 (`common/response.go:40-42`); the design's "409" is consistent with that.
- SCOPE: map 1205 next to 1213, or name it as a failure state.

### F7 (agent). File delete releases the pair from an unlocked pre-read
- UNIT: U5. SEVERITY: Low (leak, not loss). VERIFIED.
- REASON: `DeleteFiles` reads rows at `file_delete.go:21` before any lock; after a concurrent move or commit the
  release targets the stale `(parent_id, location)`, leaving the current object unnamed. Release should use the row as
  deleted (read in the row transaction).
- SCOPE: U5 row transaction returns the pair it deleted.

## Sweep gap
The Put/Copy sweep was a receiver-name regex; Serena references for `Storage.Put` and `Storage.Copy` were not run
(design §1 also says "not re-run"). Non-folder Put sites checked: `docs_generator.go:381` and `file_upload.go:319`
(downloads buckets), `universe_a_wrappers.go:917` (artifact bucket). No further folder-bucket writer was found.

## Answers to Q1-Q5
1. Lifetime: not guaranteed (F1, F2, F3). A standalone `release` whose first consistent read follows its lock is
   sound; the commit's in-transaction `named` is not. Commit-vs-move lock order is inconsistent by the design's own
   admission; the deadlock victim's compensation is correct in principle (release with predicate), but only 1213 is
   mapped (F6) and the abort path is review-only.
2. Root-row serialisation suffices for cooperating writers with a post-lock current read; the D9 writers defeat it
   (F4). Interaction with commit ancestry locking: additional deadlock cells (commit holding the root as commit folder
   vs folder move), accepted as 409; no correctness break found.
3. Missed: `UploadFile` (`file_upload.go:129, :149, :172`); `initSkillsFolder` (`file_folder.go:225`);
   `reparentAndDeleteFolder` (`dao/file.go:518`); the commit's old-side admission (F1); U6 ordering (F2).
4. D9: not justified for the cycle invariant (F4). D7b superseded objects, crash GC and Q5: justified (bytes retained,
   leak only).
5. Missing pins: historical-bucket release vs old-side admission (I); U6 release then row-tx failure; commit
   admission during user delete; upload vs move with failed upload insert; dedup writer vs folder move; move into a
   folder during its delete (I); a real MySQL deadlock abort exercising compensation and the response mapping.

## Verdict
The architecture stands: bucket = parent, buckets recorded on items, a single `release`. F1-F3 are design-level
lifetime holes and F4-F5 need scope decisions. Revise the design before any implementation brief.

REJECT
