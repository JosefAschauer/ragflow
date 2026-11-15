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
