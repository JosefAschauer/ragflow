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
