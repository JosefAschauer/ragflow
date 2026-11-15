# User delete keeps still-mapped Files: pin mutations (2026-11-15)

Implementation of `user_delete_keep_design.md` v3 (L0-L3) with pins K1-K22. Each mutant was applied to a copy of its
source file, mounted read-only over the original in the lab builder (`BUILDER_EXTRA`, `docker/go-lab-test.sh`), and
the pin's test alone was run (`-run '^<test>$'`, one package). The worktree was not edited for any mutant. Every
mutant made its pin fail; none failed to build. (The first form of the K14, K15 and K21 mutants did not compile, as
Go rejects an unused variable. Their final form keeps both sets referenced and drops the check by a constant.)

Pins: `internal/admin/user_delete_keep_test.go` (K1-K12, K20) and
`internal/service/document/linked_file_repair_owner_gone_test.go` (K13-K19, K21, K22).

## Shape table

Rows are input shapes, columns the code paths they reach. Each marked cell is pinned by the named pin.

| Shape | L0 join/filter | L1 object loop | L1 folder bucket | L2 `:985` | L2 `:988` | L2 `:1025` | `:1016`/`:1019` commits | result/log | L3 predicate | L3 apply |
|---|---|---|---|---|---|---|---|---|---|---|
| LOCAL File mapped by a survivor (X: F) | K1 | K1 | K7 | | K1 | K1 | | K12 | | |
| unmapped LOCAL File of the user (X: G) | | K1 | | | | K1 | | | | |
| File mapped only by the user's document | K2 | K2 | | | K2 | K2 | | | | |
| File mapped by the user's document and a survivor | | | | K3 | K3 | K3 | | | | |
| other user's document inside a deleting dataset | K4 | K4 | | | | K4 | | | | |
| dangling mapping (document row missing) | K5 | K5 | | | K5 | K5 | | | | |
| legacy `knowledgebase` File mapped by a survivor | K6 | | | | K6 | K6 | | | | |
| commit item on a kept File | | | | | | K20 | K20 | | | |
| L0 read fails before the object loop | K8 | K8 | | | | | | | | |
| L0 read fails inside the transaction | K9 | | | | | K9 | | | | |
| link made between L1's read and the transaction | K10 | K10 | | | K10 | K10 | | | | |
| survivor deleted between L1's read and the transaction | K11 | K11 | | | | K11 | | | | |
| LOCAL, unmapped, old, tenant and creator gone, folder row gone | | | | | | | | | K13 | K13 |
| as above, tenant and creator live | | | | | | | | | K14 | |
| tenant gone, creator live | | | | | | | | | K15 | |
| tenant live, creator gone | | | | | | | | | K21 | |
| younger than `unmappedFileMinAge` | | | | | | | | | K16 | |
| `knowledgebase` row, unmapped, old, both owners gone | | | | | | | | | K17 | |
| owner-gone with the object already missing | | | | | | | | | | K18 |
| scoped run | | | | | | | | | K19 | |
| owner-gone, another File row still under the folder | | | | | | | | | | K22 |

## Mutants

| Mutant | Pin | Change | Failing test and assertion |
|---|---|---|---|
| K1a | K1 | `:988` removes by `data.fileIDs` (no kept skip) | `TestDeleteUserKeepsAFileASurvivingDocumentMaps`: the mapping F -> D2 was deleted |
| K1b | K1 | `:1025` removes by `data.fileIDs` | same test: F's row was deleted |
| K1c | K1 | the object loop ignores the kept set | same test: removed objects = [P/f.pdf P/g.pdf] |
| K2 | K2 | L0 keeps the deleting documents' pairs | `TestDeleteUserRemovesAFileOnlyItsOwnDocumentMaps`: H rows = 1 |
| K3 | K3 | `:985` removes nothing | `TestDeleteUserRemovesItsDocumentsMappingOfAKeptFile`: mapping F -> D1 = 1 |
| K4 | K4 | a survivor is a document with `created_by != user` | `TestDeleteUserIgnoresAnotherUsersDocumentInADeletingDataset`: J rows = 1 |
| K5 | K5 | L0 without `JOIN document` | `TestDeleteUserIgnoresADanglingMapping`: F rows = 1, mapping = 1 |
| K6 | K6 | L2 keeps LOCAL Files only | `TestDeleteUserKeepsALegacyDatasetFileASurvivorMaps`: H2 rows = 0 |
| K7 | K7 | the folder-bucket skip removed | `TestDeleteUserKeepsTheFolderBucketOfAKeptFile`: empty-bucket removals = [P] |
| K8 | K8 | L1's read error means "nothing kept" | `TestDeleteUserFailsWhenTheKeptSetCannotBeRead`: DeleteUser succeeded |
| K9 | K9 | the in-transaction read error is ignored | `TestDeleteUserFailsWhenTheTransactionKeptSetCannotBeRead`: DeleteUser succeeded |
| K10 | K10 | L2 uses L1's set alone | `TestDeleteUserKeepsTheRowOfAFileLinkedDuringTheDelete`: G rows = 0, mapping G -> D6 = 0 |
| K11 | K11 | L2 uses the in-transaction set alone | `TestDeleteUserKeepsTheRowOfAFileWhoseLinkWentDuringTheDelete`: F rows = 0 |
| K12 | K12 | the `Kept N files` line dropped | `TestDeleteUserReportsTheKeptFiles`: details lack the kept-files line |
| K20 | K20 | `:1019` skips kept Files, and commits holding a kept File are kept | `TestDeleteUserRemovesCommitsOfAKeptFile`: the commit or its item survived |
| K13a | K13 | owner-gone apply does not remove the object | `TestRepairLinkedFilesReleasesAnOwnerGoneFile`: note "folder bucket kept: bucket P is not empty" |
| K13b | K13 | owner-gone apply does not delete the row | same test: F's row is still there |
| K13c | K13 | owner-gone apply does not remove the bucket | same test: the empty bucket P is still there |
| K14 | K14 | snapshot drops the tenant and user checks | `TestRepairLinkedFilesKeepsALocalFileWithALiveOwner/K14_tenant_and_creator_live`: an owner-gone entry |
| K15 | K15 | snapshot drops the user check | `.../K15_tenant_gone,_creator_live`: an owner-gone entry |
| K21 | K21 | snapshot drops the tenant check | `.../K21_tenant_live,_creator_gone`: an owner-gone entry |
| K16 | K16 | owner-gone without the age filter | `TestRepairLinkedFilesKeepsAYoungOwnerGoneFile`: guard "repair removed P/f.pdf" |
| K17 | K17 | the LOCAL load widened to every non-folder File | `TestRepairLinkedFilesReportsAnOwnerlessDatasetFileOnce`: H2 gets a second (owner-gone) entry |
| K18 | K18 | a missing object is an error | `TestRepairLinkedFilesReleasesAnOwnerGoneFileWithoutItsObject`: Result "object already missing", not applied |
| K19 | K19 | owner-gone evaluated in scoped runs | `TestRepairLinkedFilesScopedRunSkipsOwnerGone`: guard "repair removed P/f.pdf" |
| K22 | K22 | `RemoveEmptyBucket` called unconditionally | `TestRepairLinkedFilesKeepsTheBucketOfAFolderStillNamed`: guard "repair removed the empty bucket P" |

In K14, K15 and K21 the mutated snapshot planned an owner-gone entry, and the apply's predicate re-read turned it
`stale` (no removal). The re-read itself has no pin of its own.

## Round 2 (code review r1 fixes)

Code review r1 (sol) found that Files of one folder can name one object: `CreateCommit` stores content at the
content-addressed key `.objects/<sha256>` in the folder bucket and points `File.location` at it
(`service/file/file_commit.go:205-237`). The following changes were made:

- **L1:** the user delete keeps the object of every File at a kept File's `(parent_id, location)`.
- **L3:** owner-gone keeps an object that another File row names, deletes the row, and notes "object shared with file
  <id>; kept".
- **Apply re-read:** it now includes the age check.
- **L2 logs:** the kept-File info logs are emitted after the row transaction commits.
- **CLI help:** it states the owner-gone exception.

All 30 mutants were re-run against the round-2 code, with the same method; every one made its pin fail.

Changes to the round-1 mutants:

- **K1c:** it now drops both object skips: by id, and by kept address. With the id skip alone dropped, F's own kept
  address would still keep its object.
- **K16:** it now fails on the reported entry. The apply re-read's age check turns the mutated entry `stale`, so the
  guard no longer sees a removal.

New shapes and pins:

| Shape | Path | Pin |
|---|---|---|
| the user's unkept File at a kept File's `(parent_id, location)` | L1 object loop | K24 |
| owner-gone File whose object another, mapped File row names | L3 apply (object) | K23 |
| owner-gone File under a surviving folder row `id = P` with no children | L3 apply (bucket, `id = P` half) | K22b |

| Mutant | Pin | Change | Failing test and assertion |
|---|---|---|---|
| K24 | K24 | the object loop checks kept Files by id only | `TestDeleteUserKeepsAnObjectAKeptFileShares`: removed objects = [P/g.pdf P/f.pdf] |
| K23 | K23 | owner-gone apply without the shared-address check | `TestRepairLinkedFilesKeepsAnObjectAnotherFileNames`: guard "repair removed P/f.pdf" |
| K22b | K22b | the bucket check counts only `parent_id = P` | `TestRepairLinkedFilesKeepsTheBucketOfALiveFolderRow`: guard "repair removed the empty bucket P" |
| K6b | K6 | the design's site: L0 gets only the LOCAL File ids, at both call sites | `TestDeleteUserKeepsALegacyDatasetFileASurvivorMaps`: H2 rows = 0, mapping H2 -> D5 = 0 |

The round-1 K6 mutant (L2 keeps LOCAL Files only) was re-run as well and still fails its pin.

## Open risks (recorded, not fixed)

- **Removal before re-read (review r1 finding 4):** owner-gone apply removes the object before the in-transaction
  re-read that guards the row delete. If that re-read turns the entry `stale`, the row stays without its object. The
  app-stopped precondition makes this narrow, and the next run reports the File again with "object already missing".
- **Re-read age check:** it has no pin of its own. The plan and the apply use the same clock, so only a File whose
  `create_time` changed between them would reach it.
- **Shared addresses outside the user's own Files (review r2 R2-A, pre-existing): fixed by K25/K26.** This is
  reachable in the community build:
  - `MoveFiles` checks only Update on the source and Create on the destination, with no tenant equality check
    (`file_folder.go:559`, `:574`).
  - The move keeps `created_by` and `tenant_id` (`:787-819`). So another member's File can sit in the user's folder,
    and the user's File can sit in another's.
  - `CreateCommit` then gives Files of one folder with equal content one key, `.objects/<sha256>`.
  - The L1 object loop now also skips an object that any File outside the delete names. That is every File row not in
    `data.files` minus the kept ones, regardless of creator. A query error fails the delete.

## Round 3 (code review r2, R2-A)

The L1 object loop now has a single shared-address check. Before removing an object it lists every File row at the
same `(parent_id, location)`, regardless of creator. If any of them is outside the delete (not in `data.files`, or
kept), the object stays. This check subsumes the round-2 kept-address check, which was removed, so K24 is now pinned
by the same check as K25 and K26. The kept-by-id skip stays first.

New shapes:

| Shape | Path | Pin |
|---|---|---|
| another creator's mapped File, moved into the user's folder, shares the address of the user's unkept File | L1 object loop | K25 |
| the user's File, moved into another creator's folder, shares the address of that creator's live File | L1 object loop | K26 |

| Mutant | Pin | Change | Failing test and assertion |
|---|---|---|---|
| K25 | K25 | the outside-the-delete check dropped | `TestDeleteUserKeepsAnObjectAFileOutsideTheDeleteNames`: removed objects = [P/g.pdf P/s.pdf] |
| K26 | K26 | the same | `TestDeleteUserKeepsAnObjectOfAnotherUsersFolder`: removed objects = [P/g.pdf Q/q.pdf] |
| K24 | K24 | the same (it now carries the kept-address case) | `TestDeleteUserKeepsAnObjectAKeptFileShares`: removed objects = [P/g.pdf P/f.pdf] |
| K1c | K1 | the kept-by-id skip and the outside check both dropped | `TestDeleteUserKeepsAFileASurvivingDocumentMaps`: removed objects = [P/f.pdf P/g.pdf] |

K1a, K1b and K7 were re-run on the round-3 code and still fail their pins.
