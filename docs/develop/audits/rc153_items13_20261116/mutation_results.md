# RC-153 unit 3: mutation results

Every mutant is a copy of one production file with one literal edit (`mutants/<unit>.json`: `file`, `old`, `new`), laid
read-only over the worktree mount of the offline builder, one container at a time:

```
GO_LAB_BUILD=/home/jo/rf/ragflow-go-lab/build-u2adm LAB_RUNTIME_VISION=/home/jo/rf/ragflow_go/.runtime/vision \
BUILDER_EXTRA="--mount type=bind,src=<mutant>,dst=/src/<file>,readonly" \
  timeout 2400 bash docker/go-lab-test.sh -count=1 -run '<run>' <pkg>
```

A row is KILLED when its package reports `--- FAIL` and the mutant compiled. The integration pins (`integration` tag,
lab MySQL) were compiled with `BUILDER_EXTRA="-e RAGFLOW_GO_TAGS=integration"` and skip without
`FORKQUERY_TEST_MYSQL_DSN`; they were **not run and not mutated** here (U7 runs them).

## U1 predicate, admission, release (`internal/dao/file_object.go`)

| Mutant | Pin(s) that failed | Verdict |
|---|---|---|
| U1-N1-file-clause-dropped | --- FAIL: TestFileObjectNamedCells (0.03s); --- FAIL: TestFileObjectNamedCells/N1_another_File,_same_parent_and_location (0.00s); --- FAIL: TestFileObjectNamedCells/N1b_File_with_a_plain_key (0.00s) | KILLED |
| U1-N2-new-side-dropped | --- FAIL: TestFileObjectNamedCells (0.02s); --- FAIL: TestFileObjectNamedCells/N2_item_new_side (0.00s); --- FAIL: TestReleaseFileObjectCells (0.02s); --- FAIL: TestReleaseFileObjectCells/L1_named:_kept,_no_Remove (0.00s) | KILLED |
| U1-N3-old-side-dropped | --- FAIL: TestFileObjectNamedCells (0.03s); --- FAIL: TestFileObjectNamedCells/N3_item_old_side_only (0.00s) | KILLED |
| U1-N5-bucket-dropped | --- FAIL: TestFileObjectNamedCells (0.04s); --- FAIL: TestFileObjectNamedCells/N5_item,_same_hash,_other_bucket (0.00s); --- FAIL: TestFileObjectNamedCells/N5b_item_with_the_hash_and_no_bucket (0.00s) | KILLED |
| U1-N6-parent-dropped | --- FAIL: TestFileObjectNamedCells (0.02s); --- FAIL: TestFileObjectNamedCells/N6_File,_same_location,_other_parent (0.00s) | KILLED |
| U1-N7-prefix-ignored | --- FAIL: TestFileObjectNamedCells (0.03s); --- FAIL: TestFileObjectNamedCells/N7_plain_key_equal_to_the_hash,_item_names_the_hash (0.00s) | KILLED |
| U1-L2-never-removes | --- FAIL: TestReleaseFileObjectCells (0.02s); --- FAIL: TestReleaseFileObjectCells/L2_not_named:_removed (0.00s); --- FAIL: TestReleaseFileObjectCells/L4_Remove_fails:_error,_object_intact (0.00s); --- FAIL: TestReleaseFileObjectCells/L8_no_folder_row,_unnamed:_removed (0.00s) | KILLED |
| U1-L3-missing-is-error | --- FAIL: TestReleaseFileObjectCells (0.02s); --- FAIL: TestReleaseFileObjectCells/L3_already_missing:_no_error (0.00s) | KILLED |
| U1-L4-remove-error-swallowed | --- FAIL: TestReleaseFileObjectCells (0.02s); --- FAIL: TestReleaseFileObjectCells/L4_Remove_fails:_error,_object_intact (0.00s) | KILLED |
| U1-L8-bucket-row-required | --- FAIL: TestReleaseFileObjectCells (0.03s); --- FAIL: TestReleaseFileObjectCells/L8_no_folder_row,_unnamed:_removed (0.00s) | KILLED |
| U1-A1-trusts-candidates | --- FAIL: TestLockFileObjectNamerCells (0.02s); --- FAIL: TestLockFileObjectNamerCells/File_candidate_moved_before_the_lock (0.00s) | KILLED |
| U1-A1b-trusts-item-candidates | --- FAIL: TestLockFileObjectNamerCells (0.02s); --- FAIL: TestLockFileObjectNamerCells/item_candidate_re-pointed_before_the_lock (0.00s) | KILLED |
| U1-A1c-candidates-only | --- FAIL: TestLockFileObjectNamerCells (0.02s); --- FAIL: TestLockFileObjectNamerCells/File_candidate_moved_before_the_lock (0.00s) | KILLED |
| U1-A2-range-share-lock | --- FAIL: TestLockFileObjectNamerSQLOnMySQL (0.00s) | KILLED |
| U1-A2b-lock-by-columns | --- FAIL: TestLockFileObjectNamerSQLOnMySQL (0.00s) | KILLED |
| U1-A2c-no-share-lock | --- FAIL: TestLockFileObjectNamerSQLOnMySQL (0.00s) | KILLED |
| U1-L5-no-bucket-lock | --- FAIL: TestReleaseFileObjectLocksTheBucketRowOnMySQL (0.00s) | KILLED |
| U1-L1-predicate-skipped | --- FAIL: TestReleaseFileObjectCells (0.02s); --- FAIL: TestReleaseFileObjectCells/L1_named:_kept,_no_Remove (0.00s) | KILLED |

## U2 commit writer (`internal/service/file/file_commit.go`)

Run: `-run 'TestCommitBucket|TestCommitAuthz|TestCreateCommit' ./internal/service/file/`. U2-C9 is a two-edit mutant (guard check removed, an in-loop check added; `extra` in the JSON).

| Mutant | Pin(s) that failed | Verdict |
|---|---|---|
| U2-C1-bucket-not-recorded | --- FAIL: TestCommitBucket_C1toC4_ObjectGoesToTheParentFolder (0.04s); --- FAIL: TestCommitBucket_C1toC4_ObjectGoesToTheParentFolder/C1_X_in_F_through_F (0.01s); --- FAIL: TestCommitBucket_C1toC4_ObjectGoesToTheParentFolder/C2_X_in_B_through_F (0.01s); --- FAIL: TestCommitBucket_C1toC4_ObjectGoesToTheParentFolder/C3_X_in_C_through_F (0.01s); --- FAIL: TestCommitBucket_C1toC4_ObjectGoesToTheParentFolder/C4_X_in_a_subfolder_of_R_through_R (0.01s); --- FAIL: TestCommitBucket_C6_OldSideKeepsTheBucketOfTheOldVersion (0.01s) | KILLED |
| U2-C1b-tree-bucket-not-recorded | --- FAIL: TestCommitBucket_C1toC4_ObjectGoesToTheParentFolder (0.04s); --- FAIL: TestCommitBucket_C1toC4_ObjectGoesToTheParentFolder/C1_X_in_F_through_F (0.01s); --- FAIL: TestCommitBucket_C1toC4_ObjectGoesToTheParentFolder/C2_X_in_B_through_F (0.01s); --- FAIL: TestCommitBucket_C1toC4_ObjectGoesToTheParentFolder/C3_X_in_C_through_F (0.01s); --- FAIL: TestCommitBucket_C1toC4_ObjectGoesToTheParentFolder/C4_X_in_a_subfolder_of_R_through_R (0.01s); --- FAIL: TestCommitBucket_C5_SecondCommitOldSideIsTheFilesBucket (0.01s) | KILLED |
| U2-C5-old-side-from-commit-folder | --- FAIL: TestCommitBucket_C1toC4_ObjectGoesToTheParentFolder (0.04s); --- FAIL: TestCommitBucket_C1toC4_ObjectGoesToTheParentFolder/C2_X_in_B_through_F (0.01s); --- FAIL: TestCommitBucket_C1toC4_ObjectGoesToTheParentFolder/C3_X_in_C_through_F (0.01s); --- FAIL: TestCommitBucket_C1toC4_ObjectGoesToTheParentFolder/C4_X_in_a_subfolder_of_R_through_R (0.01s); --- FAIL: TestCommitBucket_C5_SecondCommitOldSideIsTheFilesBucket (0.01s) | KILLED |
| U2-C6-old-bucket-copied-from-new | --- FAIL: TestCommitBucket_C6_OldSideKeepsTheBucketOfTheOldVersion (0.01s) | KILLED |
| U2-C7-old-bucket-dropped-on-delete | --- FAIL: TestCommitBucket_C14_OldSideOnlyWhenARowStillNamesIt (0.04s); --- FAIL: TestCommitBucket_C14_OldSideOnlyWhenARowStillNamesIt/C14c_delete (0.01s); --- FAIL: TestCreateCommit_DeleteRecordsTombstoneWhenLiveFileIsGone (0.01s) | KILLED |
| U2-C8-duplicate-check-removed | --- FAIL: TestCommitBucket_C8_DuplicateFileIDRefusedBeforeAnyPut (0.03s); --- FAIL: TestCommitBucket_C8_DuplicateFileIDRefusedBeforeAnyPut/modify_and_rename (0.01s); --- FAIL: TestCommitBucket_C8_DuplicateFileIDRefusedBeforeAnyPut/add_elsewhere,_then_modify_and_rename (0.01s); --- FAIL: TestCommitBucket_C8_DuplicateFileIDRefusedBeforeAnyPut/add_elsewhere,_then_two_modifies (0.01s); --- FAIL: TestCommitAuthz_P15_DeleteAndRenameOfOneIDRefused (0.02s); --- FAIL: TestCommitAuthz_P15_DeleteAndRenameOfOneIDRefused/delete_then_rename (0.01s) | KILLED |
| U2-C9-live-check-in-loop | --- FAIL: TestCommitBucket_C9_LiveDeleteRefusedBeforeAnyPut (0.01s); --- FAIL: TestCreateCommit_RejectsDeleteOfLiveFile (0.01s) | KILLED |
| U2-C10-live-check-before-G1 | --- FAIL: TestCommitBucket_C10_LiveDeleteAnswersDenialWithoutFolderUpdate (0.01s) | KILLED |
| U2-C11-nil-storage-not-refused | --- FAIL: TestCommitBucket_C11_StorageRequiredForContentOnly (0.01s); --- FAIL: TestCommitBucket_C11_StorageRequiredForContentOnly/C11_add (0.01s) | KILLED |
| U2-C12-no-compensation | --- FAIL: TestCommitBucket_C12_FailedCommitReleasesOnlyUnnamedObjects (0.01s) | KILLED |
| U2-C12b-compensation-without-predicate | --- FAIL: TestCommitBucket_C12_FailedCommitReleasesOnlyUnnamedObjects (0.01s) | KILLED |
| U2-C14-old-side-unconditional | --- FAIL: TestCommitBucket_C14_OldSideOnlyWhenARowStillNamesIt (0.04s); --- FAIL: TestCommitBucket_C14_OldSideOnlyWhenARowStillNamesIt/C14_modify (0.01s); --- FAIL: TestCommitBucket_C14_OldSideOnlyWhenARowStillNamesIt/C14_delete (0.01s) | KILLED |
| U2-C14c-old-side-never | --- FAIL: TestCommitBucket_C5_SecondCommitOldSideIsTheFilesBucket (0.01s); --- FAIL: TestCommitBucket_C6_OldSideKeepsTheBucketOfTheOldVersion (0.01s); --- FAIL: TestCommitBucket_C14_OldSideOnlyWhenARowStillNamesIt (0.04s); --- FAIL: TestCommitBucket_C14_OldSideOnlyWhenARowStillNamesIt/C14c_modify (0.01s); --- FAIL: TestCommitBucket_C14_OldSideOnlyWhenARowStillNamesIt/C14c_delete (0.01s); --- FAIL: TestCreateCommit_DeleteRecordsTombstoneWhenLiveFileIsGone (0.01s) | KILLED |
| U2-C2-put-to-commit-folder | --- FAIL: TestCommitBucket_C1toC4_ObjectGoesToTheParentFolder (0.04s); --- FAIL: TestCommitBucket_C1toC4_ObjectGoesToTheParentFolder/C2_X_in_B_through_F (0.01s); --- FAIL: TestCommitBucket_C1toC4_ObjectGoesToTheParentFolder/C3_X_in_C_through_F (0.01s); --- FAIL: TestCommitBucket_C1toC4_ObjectGoesToTheParentFolder/C4_X_in_a_subfolder_of_R_through_R (0.01s); --- FAIL: TestCommitBucket_C2b_LinkedDocumentReadsTheCommittedObject (0.01s); --- FAIL: TestCommitBucket_C5_SecondCommitOldSideIsTheFilesBucket (0.01s) | KILLED |
| U2-C11c-storage-demanded-always | --- FAIL: TestCommitBucket_C11_StorageRequiredForContentOnly (0.02s); --- FAIL: TestCommitBucket_C11_StorageRequiredForContentOnly/C11c_rename_only (0.01s); --- FAIL: TestCreateCommit_DeleteRecordsTombstoneWhenLiveFileIsGone (0.01s); --- FAIL: TestCreateCommit_RejectsDeleteOfLiveFile (0.01s); --- FAIL: TestCreateCommit_AllowsDeleteOfFileOutsideFolder (0.01s); --- FAIL: TestCreateCommit_RejectsDeleteOfUnknownFile (0.01s) | KILLED |

## U3 readers (`internal/service/file/file_commit.go`)

Run: `-run TestCommitReader ./internal/service/file/`.

| Mutant | Pin(s) that failed | Verdict |
|---|---|---|
| U3-H1-route-folder-bucket | --- FAIL: TestCommitReader_H1_HistoryReadsTheItemBucket (0.01s); --- FAIL: TestCommitReader_H4_EachVersionFromItsOwnBucket (0.01s) | KILLED |
| U3-H2-fallback-to-commit-folder | --- FAIL: TestCommitReader_H2_ItemWithoutBucketReadsNothing (0.01s) | KILLED |
| U3-H3-new-bucket-for-old-hash | --- FAIL: TestCommitReader_H3_DeleteItemReadsTheOldSide (0.01s) | KILLED |
| U3-H4-current-parent-as-bucket | --- FAIL: TestCommitReader_H4_EachVersionFromItsOwnBucket (0.01s) | KILLED |
| U3-V1-live-hash-from-commit-folder | --- FAIL: TestCommitReader_V1_ChangesViewReadsTheFilesBucket (0.01s); --- FAIL: TestCommitReader_V2_MovedFileWithSameBytesIsUnchanged (0.01s) | KILLED |
| U3-V3-rename-only-as-modify | --- FAIL: TestCommitReader_V3toV5_RenameOnlyEntryIsAdd (0.01s) | KILLED |

## U4 move (`internal/service/file/file_folder.go`)

Run: `-run 'TestMove|TestLockMoveRows' ./internal/service/file/`. M11, M16 and X1 (deadlock, 1205) are integration pins in `internal/service/file/file_object_mysql_integration_test.go`: compiled, not run, not mutated.

| Mutant | Pin(s) that failed | Verdict |
|---|---|---|
| U4-M1-unconditional-source-removal | --- FAIL: TestMove_M1_CommittedSourceStaysForHistory (0.01s); --- FAIL: TestMove_M2_SiblingFileNamerKeepsTheObject (0.01s); --- FAIL: TestMove_M3_OldSideNamerKeepsTheObject (0.01s); --- FAIL: TestMove_M5_CommittedSubfolderFileMoves (0.01s) | KILLED |
| U4-M4-never-releases-source | --- FAIL: TestMove_M4_UnnamedSourceIsRemoved (0.01s) | KILLED |
| U4-M6-no-copy-compensation | --- FAIL: TestMove_M6_RowFailureReleasesTheCopy (0.01s); --- FAIL: TestMove_M7_OneTransactionForTheRequest (0.01s) | KILLED |
| U4-M6b-source-removed-before-row | --- FAIL: TestMove_M1_CommittedSourceStaysForHistory (0.02s); --- FAIL: TestMove_M2_SiblingFileNamerKeepsTheObject (0.02s); --- FAIL: TestMove_M3_OldSideNamerKeepsTheObject (0.01s); --- FAIL: TestMove_M5_CommittedSubfolderFileMoves (0.01s); --- FAIL: TestMove_M6_RowFailureReleasesTheCopy (0.01s); --- FAIL: TestMove_M7_OneTransactionForTheRequest (0.02s) | KILLED |
| U4-M8-folder-goes-through-copy | --- FAIL: TestMoveFilesAllowsUnrelatedEntries (0.01s); --- FAIL: TestMoveFilesSingleFolderWithSubtreeStillMoves (0.01s); --- FAIL: TestMove_M8_FolderMoveReparentsTheRow (0.01s) | KILLED |
| U4-M10-precheck-location | --- FAIL: TestMove_M10_MoverUsesTheLockedLocation (0.01s) | KILLED |
| U4-M12-row-check-dropped | --- FAIL: TestMove_M12_DestinationKeyAvoidsObjectsAndRows (0.01s) | KILLED |
| U4-M13-guard-removed | --- FAIL: TestMove_M13_LiveForkRunRefusesTheMove (0.01s) | KILLED |
| U4-M15-cycle-check-only-before-lock | --- FAIL: TestMove_M15_CycleCheckedUnderTheLock (0.01s) | KILLED |
| U4-M15b-destination-not-required | --- FAIL: TestMove_M15b_DestinationGoneUnderTheLock (0.01s) | KILLED |
| U4-M16-root-lock-missing | --- FAIL: TestLockMoveRowsTakesTheRootFirstOnMySQL (0.00s) | KILLED |
| U4-M16b-root-in-the-id-ordered-statement | --- FAIL: TestLockMoveRowsTakesTheRootFirstOnMySQL (0.00s) | KILLED |
| U4-M17-name-as-key | --- FAIL: TestMove_M17_DestinationKeyHasNoSlash (0.01s) | KILLED |
| U4-M15c-source-not-revalidated | --- FAIL: TestMove_M10b_SourceReparentedAfterThePrecheckIsRefused (0.01s) | KILLED |

## U8 upload, folder create and the F5 residual creators

Run: per row in `mutants/u8.json` (`TestUpload_` in `./internal/service/file/`; `TestAddFileFromKBRequiresTheDatasetFolder` in `./internal/dao/` and `./internal/service/document/`; `TestCreateSpaceRequiresTheSkillsFolder` in `./internal/service/`). U8-UP4b first survived: the multipart parser strips directories from `Filename`, so the subfolder cell never reached `createFolderRecursive`; the pin now sets `Filename` after parsing, and the rerun killed it. UP3 is an integration pin (compiled, not run).

| Mutant | Pin(s) that failed | Verdict |
|---|---|---|
| U8-UP1-row-check-dropped | --- FAIL: TestUpload_UP1_KeyAvoidsObjectsAndRows (0.02s); --- FAIL: TestUpload_UP1_KeyAvoidsObjectsAndRows/a_File_row_naming_the_key,_no_object (0.01s) | KILLED |
| U8-UP2-no-rollback | --- FAIL: TestUpload_UP2_FailedInsertReleasesItsObject (0.02s); --- FAIL: TestUpload_UP2_FailedInsertReleasesItsObject/UP2_unnamed (0.01s) | KILLED |
| U8-UP2b-unconditional-remove | --- FAIL: TestUpload_UP2_FailedInsertReleasesItsObject (0.02s); --- FAIL: TestUpload_UP2_FailedInsertReleasesItsObject/UP2b_named_by_another_row (0.01s) | KILLED |
| U8-UP4-upload-parent-not-required | --- FAIL: TestUpload_UP4_ParentGoneUnderTheLock (0.03s); --- FAIL: TestUpload_UP4_ParentGoneUnderTheLock/upload (0.01s); --- FAIL: TestUpload_UP4_ParentGoneUnderTheLock/upload_into_a_new_subfolder (0.01s) | KILLED |
| U8-UP4c-folder-create-parent-not-required | --- FAIL: TestUpload_UP4_ParentGoneUnderTheLock (0.03s); --- FAIL: TestUpload_UP4_ParentGoneUnderTheLock/folder_create (0.01s) | KILLED |
| U8-KB-dao-parent-not-required | --- FAIL: TestAddFileFromKBRequiresTheDatasetFolder (0.01s); --- FAIL: TestAddFileFromKBRequiresTheDatasetFolder/folder_gone (0.00s) | KILLED |
| U8-KB-service-parent-not-required | --- FAIL: TestAddFileFromKBRequiresTheDatasetFolder (0.04s); --- FAIL: TestAddFileFromKBRequiresTheDatasetFolder/folder_gone (0.02s) | KILLED |
| U8-CS-parent-not-required | --- FAIL: TestCreateSpaceRequiresTheSkillsFolder (0.01s) | KILLED |
| U8-CS-cache-kept | --- FAIL: TestCreateSpaceRequiresTheSkillsFolder (0.01s) | KILLED |
| U8-LPF-type-not-checked | --- FAIL: TestLockParentFolderRequiresAFolder (0.00s) | KILLED |
| U8-UP4b-subfolder-parent-not-required | --- FAIL: TestUpload_UP4_ParentGoneUnderTheLock (0.03s); --- FAIL: TestUpload_UP4_ParentGoneUnderTheLock/upload_into_a_new_subfolder (0.01s) | KILLED |

## U9 dedup writers (`internal/dao/file_object.go`, `internal/service/file/file_folder.go`)

Run: `-run 'MergeDuplicateFolders|DatasetFolderWriters' ./internal/dao/`; `-run TestInitSkillsFolderMergesDuplicates ./internal/service/file/`. DD3 and the X1 commit-against-dedup cell are integration pins (compiled, not run).

| Mutant | Pin(s) that failed | Verdict |
|---|---|---|
| U9-DD1-keep-not-reread | --- FAIL: TestMergeDuplicateFolders_DD1_SkipsWhenPlacementChanged (0.01s); --- FAIL: TestMergeDuplicateFolders_DD1_SkipsWhenPlacementChanged/kept_folder_moved_under_the_duplicate's_child (0.00s) | KILLED |
| U9-DD1c-dup-name-not-rechecked | --- FAIL: TestMergeDuplicateFolders_DD1_SkipsWhenPlacementChanged (0.01s); --- FAIL: TestMergeDuplicateFolders_DD1_SkipsWhenPlacementChanged/duplicate_renamed (0.00s) | KILLED |
| U9-DD2-always-skipped | --- FAIL: TestMergeDuplicateFolders_DD2_MergesPlainDuplicates (0.01s); --- FAIL: TestMergeDuplicateFolders_DD2_MergesPlainDuplicates/one_duplicate (0.00s); --- FAIL: TestMergeDuplicateFolders_DD2_MergesPlainDuplicates/one_of_two_duplicates_moved_away (0.00s); --- FAIL: TestDatasetFolderWritersMergeDuplicates (0.01s); --- FAIL: TestDatasetFolderWritersMergeDuplicates/InitDatasetDocs (0.00s); --- FAIL: TestDatasetFolderWritersMergeDuplicates/newAFileFromDataset (0.00s) | KILLED |
| U9-DD3-root-lock-missing | --- FAIL: TestMergeDuplicateFoldersLocksTheRootFirstOnMySQL (0.00s) | KILLED |
| U9-DD3b-root-in-the-row-statement | --- FAIL: TestMergeDuplicateFoldersLocksTheRootFirstOnMySQL (0.00s) | KILLED |
| U9-DD2b-skills-not-merged | --- FAIL: TestInitSkillsFolderMergesDuplicates (0.01s) | KILLED |
| U9-DD1b-dup-not-reread | --- FAIL: TestMergeDuplicateFolders_DD1_SkipsWhenPlacementChanged (0.01s); --- FAIL: TestMergeDuplicateFolders_DD1_SkipsWhenPlacementChanged/duplicate_moved_away (0.00s); --- FAIL: TestMergeDuplicateFolders_DD1_SkipsWhenPlacementChanged/duplicate_renamed (0.00s); --- FAIL: TestMergeDuplicateFolders_DD2_MergesPlainDuplicates (0.01s); --- FAIL: TestMergeDuplicateFolders_DD2_MergesPlainDuplicates/one_of_two_duplicates_moved_away (0.00s) | KILLED |

## U5 delete (`internal/service/file/file_delete.go`, `internal/service/skill_space.go`)

Run: `-run 'TestDelete_|TestDeleteFolder' ./internal/service/file/`; D8 in `./internal/service/document/`; the purge in `./internal/service/`. First run: U5-D6c survived (the old side in D6 was also an earlier new side; D6 now seeds an item whose old side is its only record) and the D8/D9 mutant "release before the rows" survived because it is harmless by construction (the predicate still sees the row); the mutant that matters is today's order, an unconditional `Remove` before the rows, and both pins kill it. D12 is an integration pin (compiled, not run).

| Mutant | Pin(s) that failed | Verdict |
|---|---|---|
| U5-D1-unconditional-remove | --- FAIL: TestDelete_D1_HistoryKeepsTheObject (0.01s); --- FAIL: TestDelete_D2_SiblingFileNamerKeepsTheObject (0.01s); --- FAIL: TestDelete_D3_OldSideNamerKeepsTheObject (0.01s); --- FAIL: TestDelete_D5_SubfolderFileHistoryKeepsTheObject (0.01s); --- FAIL: TestDelete_D7_HistoryInAnotherFolderPinsTheBucket (0.01s); --- FAIL: TestDeleteFolderKeepsTheObjectWhenItsReleaseFails (0.01s) | KILLED |
| U5-D4-never-releases | --- FAIL: TestDelete_D4_UnnamedObjectIsRemoved (0.01s); --- FAIL: TestDelete_D6_FolderDeleteTakesItsHistory (0.01s); --- FAIL: TestDelete_D7_HistoryInAnotherFolderPinsTheBucket (0.01s); --- FAIL: TestDelete_D10_ReleasesThePairTheTransactionDeleted (0.01s); --- FAIL: TestDeleteFolderLeavesNonemptyBucket (0.01s) | KILLED |
| U5-D6-commits-kept | --- FAIL: TestDelete_D6_FolderDeleteTakesItsHistory (0.01s); --- FAIL: TestDelete_D7_HistoryInAnotherFolderPinsTheBucket (0.01s) | KILLED |
| U5-D6b-history-objects-not-released | --- FAIL: TestDelete_D6_FolderDeleteTakesItsHistory (0.01s); --- FAIL: TestDelete_D7_HistoryInAnotherFolderPinsTheBucket (0.01s) | KILLED |
| U5-D7-prefix-wipe | --- FAIL: TestDelete_D7_HistoryInAnotherFolderPinsTheBucket (0.01s); --- FAIL: TestDeleteFolderLeavesNonemptyBucket (0.01s); --- FAIL: TestDeleteFolderKeepsTheObjectWhenItsReleaseFails (0.01s) | KILLED |
| U5-D7b-released-bucket-not-removed | --- FAIL: TestDelete_D7_HistoryInAnotherFolderPinsTheBucket (0.01s) | KILLED |
| U5-D10-pre-read-pair | --- FAIL: TestDelete_D10_ReleasesThePairTheTransactionDeleted (0.01s) | KILLED |
| U5-D11-no-child-recheck | --- FAIL: TestDelete_D11_LateChildRefusesTheFolderDelete (0.01s) | KILLED |
| U5-SP-purge-rows-only | --- FAIL: TestCreateSpacePurgeGoesThroughTheFolderDelete (0.01s) | KILLED |
| U5-D6c-old-side-not-read | --- FAIL: TestDelete_D6_FolderDeleteTakesItsHistory (0.01s) | KILLED |
| U5-D9-remove-before-rows | --- FAIL: TestDelete_D1_HistoryKeepsTheObject (0.01s); --- FAIL: TestDelete_D2_SiblingFileNamerKeepsTheObject (0.01s); --- FAIL: TestDelete_D3_OldSideNamerKeepsTheObject (0.01s); --- FAIL: TestDelete_D5_SubfolderFileHistoryKeepsTheObject (0.01s); --- FAIL: TestDelete_D9_RowFailureKeepsTheObject (0.01s); --- FAIL: TestDelete_D10_ReleasesThePairTheTransactionDeleted (0.01s) | KILLED |
| U5-D8-remove-before-rows-document | --- FAIL: TestFileDeleteFenceRefusalKeepsTheObjectThenTheRetryConverges (0.02s) | KILLED |

## U6 user delete and owner-gone repair (`internal/admin/user_delete.go`, `internal/service/document/linked_file_repair.go`)

Run: `-run TestDeleteUser ./internal/admin/`; `-run TestRepairLinkedFiles ./internal/service/document/`. U6-UD3 is a two-edit mutant (the release moved before the row transaction). C15 (commit admission during user delete, integration) was not written; see the report.

| Mutant | Pin(s) that failed | Verdict |
|---|---|---|
| U6-UD1-no-predicate | --- FAIL: TestDeleteUserKeepsAnObjectAKeptFileShares (0.04s); --- FAIL: TestDeleteUserKeepsAnObjectAFileOutsideTheDeleteNames (0.04s); --- FAIL: TestDeleteUserKeepsAnObjectOfAnotherUsersFolder (0.04s); --- FAIL: TestDeleteUserKeepsAnObjectAnotherAuthorsHistoryNames (0.08s); --- FAIL: TestDeleteUserKeepsAnObjectAnotherAuthorsHistoryNames/new (0.04s); --- FAIL: TestDeleteUserKeepsAnObjectAnotherAuthorsHistoryNames/old (0.04s) | KILLED |
| U6-UD3-release-before-rows | --- FAIL: TestDeleteUserKeepsAFileASurvivingDocumentMaps (0.04s); --- FAIL: TestDeleteUserRemovesAFileOnlyItsOwnDocumentMaps (0.04s); --- FAIL: TestDeleteUserIgnoresAnotherUsersDocumentInADeletingDataset (0.04s); --- FAIL: TestDeleteUserIgnoresADanglingMapping (0.04s); --- FAIL: TestDeleteUserReleasesAnObjectOnlyItsRowsNamed (0.04s); --- FAIL: TestDeleteUserReleasesTheHistoryObjectsOfItsFolders (0.04s) | KILLED |
| U6-UD4-item-pairs-not-read | --- FAIL: TestDeleteUserReleasesTheHistoryObjectsOfItsFolders (0.04s) | KILLED |
| U6-UD4b-new-side-only | --- FAIL: TestDeleteUserReleasesTheHistoryObjectsOfItsFolders (0.04s) | KILLED |
| U6-UD6-objects-before-rows | --- FAIL: TestDeleteUserKeepsAFileASurvivingDocumentMaps (0.04s); --- FAIL: TestDeleteUserKeepsTheRowOfAFileLinkedDuringTheDelete (0.04s); --- FAIL: TestDeleteUserKeepsTheRowOfAFileWhoseLinkWentDuringTheDelete (0.04s); --- FAIL: TestDeleteUserKeepsAnObjectAKeptFileShares (0.04s); --- FAIL: TestDeleteUserKeepsAnObjectAFileOutsideTheDeleteNames (0.04s); --- FAIL: TestDeleteUserKeepsAnObjectOfAnotherUsersFolder (0.04s) | KILLED |
| U6-UD7-retained-not-reported | --- FAIL: TestDeleteUserReportsARetainedObject (0.04s) | KILLED |
| U6-UD7b-abort-on-first-failure | --- FAIL: TestDeleteUserReportsARetainedObject (0.04s) | KILLED |
| U6-K7-kept-folder-bucket-tried | --- FAIL: TestDeleteUserKeepsTheFolderBucketOfAKeptFile (0.04s) | KILLED |
| U6-RP1-no-predicate | --- FAIL: TestRepairLinkedFilesReleasesAnOwnerGoneFileWithoutItsObject (0.02s); --- FAIL: TestRepairLinkedFilesKeepsAnObjectAnotherFileNames (0.02s); --- FAIL: TestRepairLinkedFilesKeepsAnObjectACommitItemNames (0.02s) | KILLED |
| U6-RP4-remove-before-row | --- FAIL: TestRepairLinkedFilesReleasesAnOwnerGoneFile (0.02s); --- FAIL: TestRepairLinkedFilesReleasesAnOwnerGoneFileWithoutItsObject (0.02s); --- FAIL: TestRepairLinkedFilesKeepsAnObjectAnotherFileNames (0.02s); --- FAIL: TestRepairLinkedFilesKeepsAnObjectACommitItemNames (0.02s); --- FAIL: TestRepairLinkedFilesKeepsTheObjectWhenTheRowDeleteFails (0.02s) | KILLED |

## Follow-up: file write error mapping and purge identity

Run: `-run TestFileWriteErrorCode ./internal/handler/` (with `TestCommitAuthz_H2` for 1205); `-run TestCreateSpacePurge ./internal/service/`. The four handler call sites of `fileWriteErrorCode` (upload, folder create, move, delete) have no handler-level pin (no `FileHandler` test harness exists); they were checked by reading.

| Mutant | Pin(s) that failed | Verdict |
|---|---|---|
| F-purge-as-caller | --- FAIL: TestCreateSpacePurgeGoesThroughTheFolderDelete (0.03s); --- FAIL: TestCreateSpacePurgeGoesThroughTheFolderDelete/caller_user-2 (0.01s) | KILLED |
| F-folder-not-empty-not-mapped | --- FAIL: TestFileWriteErrorCode (0.00s); --- FAIL: TestFileWriteErrorCode/folder_not_empty (0.00s) | KILLED |
| F-lock-conflict-1205-dropped | --- FAIL: TestCommitAuthz_H2_SentinelResponses (0.04s); --- FAIL: TestCommitAuthz_H2_SentinelResponses/lock_wait_timeout_(X1_unit_form) (0.01s); --- FAIL: TestFileWriteErrorCode (0.00s); --- FAIL: TestFileWriteErrorCode/lock_wait_timeout (0.00s) | KILLED |
| F-conflict-not-mapped | --- FAIL: TestFileWriteErrorCode (0.00s); --- FAIL: TestFileWriteErrorCode/deadlock (0.00s); --- FAIL: TestFileWriteErrorCode/lock_wait_timeout (0.00s) | KILLED |

## Integration pins (lab MySQL)

Runner: `docker/go-lab-mysql-it.sh`. It creates a throwaway database and user `rc153u3_<runid>` in
`ragflow-go-stack-mysql-go-1` as root via `docker exec` (password read inside the container, never printed). The user gets
ALL on that database, the global read-only PROCESS privilege and SELECT on `performance_schema.data_lock_waits`,
`data_locks` and `metadata_locks`. The run joins only the internal lab network, uses `-p 1`, and an EXIT trap drops the
user and the database. The helpers read `FORKQUERY_TEST_MYSQL_DB` through `internal/dao/mysqltest` (one database,
tables dropped per test with FOREIGN_KEY_CHECKS off). The runs were executed by the coordinator (the implementer's
session was not permitted the root SQL step).

- Run 1: every waiter missed by the probe, and two packages clobbered one shared database. Fixed by `-p 1`, the FK-safe
  reset and a diagnostic dump.
- Run 2: the dump showed the waiter (a `DELETE` in state `updating`) blocked behind the holder, but invisible in
  `information_schema.innodb_trx` to the test user. Fixed: the probe reads `performance_schema.data_lock_waits` joined
  to `data_locks` of the test database, with a process-list fallback.
- Run 3 (2026-11-16): **all integration pins pass** in `internal/dao`, `internal/service/file` and `internal/admin`. The
  tests that need server-wide CREATE skip with a reason; `deepdoc/native` fails for missing testdata under the
  integration tag and is not judged.

Integration mutation check (`run_it_mutants.sh` in the session scratchpad; definitions `mutants/integration.json`): one
pin per container, the staged mutant overlaid read-only, verdict from the pin's own `--- FAIL:`/`--- PASS:` line and its
package line, never from the exit code. Run 1 of the mutation check: **15 of 15 KILLED**.

| Label | Pin | Mutant | Verdict |
|---|---|---|---|
| L5 | `TestReleaseWaitsForACommitHoldingTheBucketOnMySQL` | U1-L5-no-bucket-lock | KILLED |
| L6 | `TestAdmissionAfterTheDeleteDropsTheOldSideOnMySQL` | IT-L6-admission-by-plain-read | KILLED |
| L6b | `TestAdmissionBeforeTheDeleteKeepsTheObjectOnMySQL` | U1-A2c-no-share-lock | KILLED |
| L7 | `TestAdmissionWithTheBucketRowGoneOnMySQL` | U1-L8-bucket-row-required | KILLED |
| R2-2 | `TestAdmissionOfAbsentHashesTakesNoRangeLockOnMySQL` | U1-A2-range-share-lock | KILLED |
| X1-dedup | `TestDedupAgainstACommitLockOrderOnMySQL` | IT-lock-conflict-not-recognized | KILLED |
| M11 | `TestMoveWaitsForACommitOfTheSameFileOnMySQL` | IT-M11-move-rows-unlocked | KILLED |
| M16 | `TestCrossingFolderMovesLeaveNoCycleOnMySQL` | U4-M16-root-lock-missing | KILLED |
| X1-move | `TestCommitAndMoveDeadlockAnswersConflictOnMySQL` | IT-lock-conflict-not-recognized | KILLED |
| X1-1205 | `TestMoveLockWaitTimeoutAnswersConflictOnMySQL` | F-lock-conflict-1205-dropped | KILLED |
| X1-history | `TestCommitAndHistoryDeleteDeadlockAnswersConflictOnMySQL` | IT-lock-conflict-not-recognized | KILLED |
| UP3 | `TestUploadAndMoveOfOneNameKeepEachOthersBytesOnMySQL` | U8-UP4-upload-parent-not-required | KILLED |
| D12 | `TestMoveIntoAFolderDuringItsDeleteOnMySQL` | U4-M15b-destination-not-required | KILLED |
| DD3 | `TestDedupAndFolderMoveSerialiseOnTheRootOnMySQL` | U9-DD3-root-lock-missing | KILLED |
| C15 | `TestCommitAdmissionDuringUserDeleteOnMySQL` | U1-A2c-no-share-lock | KILLED (run 1 by the 10-minute go test timeout; re-run after the fix: by assertion, see below) |

C15 was killed only by `panic: test timed out after 10m0s`, not by an assertion: under the mutant the commit-first
order never takes its share lock, so the pause never fired and the test blocked on it. The pin now bounds every wait
(`c15AwaitPause`: a first request that finishes without pausing, or no pause within 60 s, fails the pin with a message;
`c15AwaitDone`: 90 s). The C15 mutant was re-staged for that version and re-run (2026-11-17, by the coordinator):

- Unmutated: `--- PASS: TestCommitAdmissionDuringUserDeleteOnMySQL (1.93s)`, `ok ragflow/internal/admin`.
- Mutant U1-A2c-no-share-lock: **KILLED by assertion**, no timeout (`FAIL ragflow/internal/admin 1.878s`). Both
  subtests fail:
  - commit first: "the first request finished without pausing after the commit's share lock on I1: it never took that
    lock";
  - delete first: "old side recorded true, object present true; want no old side and the object released".

Final integration mutation result: **15 of 15 killed, every one by its pin's assertion.**

Mutant choices that differ from the design's pin tables: the three X1 deadlock cells use "lock conflict not recognized"
(`IsLockConflict` always false) instead of "compensation skipped", because InnoDB picks the victim and a compensation
mutant would only be caught when the commit loses. D12 uses "destination not required"; dropping the delete's folder
lock leaves its delete-first order without a locking statement to pause at, so the pin would only fail by the
test-binary timeout.

## Code review r1 fixes (F2, F3, F7)

Run: per row in `mutants/review_r1.json`. F3's second half (release the pair read from the locked row) has no mutant of its own: the predicate requires the locked row's pair to equal the planned `(e.Bucket, e.Key)`, so releasing either is equivalent.

| Mutant | Pin(s) that failed | Verdict |
|---|---|---|
| R1-F2-purge-error-logged | --- FAIL: TestCreateSpaceRefusesWhenItsPurgeFails (0.01s) | KILLED |
| R1-F2-insert-conflict-not-mapped | --- FAIL: TestCreateSpaceAnswersConflictOnItsInsert (0.01s) | KILLED |
| R1-F2-lock-conflict-not-mapped | --- FAIL: TestCreateSpaceRefusesWhenItsPurgeFails (0.01s); --- FAIL: TestCreateSpaceAnswersConflictOnItsInsert (0.01s); --- FAIL: TestSpaceWriteErrorCode (0.00s) | KILLED |
| R1-F2-folder-not-empty-not-mapped | --- FAIL: TestSpaceWriteErrorCode (0.00s) | KILLED |
| R1-F3-row-not-locked | --- FAIL: TestDeleteOwnerGoneRowLocksTheRowFirstOnMySQL (0.00s) | KILLED |
| R1-F7-rename-error-replaced | --- FAIL: TestMoveFilesRenameOnlyKeepsTheLockConflict (0.01s) | KILLED |
