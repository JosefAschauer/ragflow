# U2 layer 5a report (implementer, 2026-12-08; condensed by the lead from the agent's reply)

**Result:** all 13 paths are resolved and staged, and `git rerere` recorded them. Nothing was stopped. Three files
outside the layer were edited because of DL: `fork_document.go`, `fork_document_test.go` and `forkmode_off_test.go`.

The lead re-ran the layer check:
- no 5a path is unmerged;
- `fork_document.go` and the layer files contain no markers;
- `git diff --cached --check` is clean;
- 40 paths are unmerged in total, all in layers 5b, 6/0 and 7.

## Resolutions
- **`ingestion_service.go`:**
  - h3 (DL): `GetTask`, `leaseForkRun(taskRootCtx, …)` and `TransitionTaskToRunning` all run on `taskRootCtx`, in the
    lab's order and with its error handling.
  - h4: the tag's claim body, with `runCtx = WithAttempt(leaseCtx, …)`.
  - h5: take-tag.
  - h6-h9: `completeTask` and `completeOrSettle` return `(entity.TaskStatus, error)`, with the lab's stamp branch (the
    `ErrVisionGenerationChanged` mismatch is permanent).
  - C19: the placements are correct; no edit.
  - C20: the cancel flag is removed. `forkrun.LeaseLost` is still checked before the user-stop branch.
  - C17: the call was already right. The discarded error from `apply` at `fork_document.go:298` is U3.
- **`doc_state.go`:**
  - `mergeDocMetadata(…, managedKeys)` runs under the L6 lock. It reads the stored map and copies it, deletes the
    managed keys, takes `target` = the run's metadata or `map{}` (C18), calls `UpdateMetadataTo(target, existing)`
    (L7), then `SetDocumentMetadata`.
  - **DR:** `removeDroppedChunks` deletes nothing on a fork-profile document. It fails closed: an unreadable profile
    also deletes nothing.
- **`doc_state_test.go`:**
  - The tag's dropped-chunk test is taken, and the new DR pin `TestRemoveDroppedChunksKeepsForkProfileRows` is added
    (not run).
  - The stub's `SetDocumentMetadata` is now a full overwrite, as the real one is.
  - The test made obsolete by L7 is dropped.
- **`builtin_registry_test.go`:** both sides kept.
- **`agentic_search.go`:** take-tag for the whole file, including the auto-merged `vectorWeight` lines. This is what
  res G3 rows 91-93 and :231 say: both sides fixed the same inversion.
- **`retrieval.go`, `retrieval_nlp_test.go`:** as res.
- **`grep_service.go`** (C25): the tag's single metadata-filter path inside the lab's paging loop, and the tag's
  conversion over all pages. `toChunks` is dropped.
- **`tool_navigate_structure.go`:** `IndexNamesFor` plus the lab's `KbIDs`. The loader gets `datasetIDs`.
- **`admin/server.go`:** keep-lab (L33); `Bootstrap(arguments.InitSuperUser)` with its error return.
- **`admin/service.go`:** C7 (`ApplyDefaultTenantInviteEnabled` is dropped). `base64` and `regexp` are dropped.
- **`admin/user_delete_test.go`:** take-tag. The fakes move with C24.
- **`rest_api.go`:** keep-lab (`restAPIPyFloat`).

**Edits outside the hunks** (not in rerere; staged):
- `handleAndExecute` `default:` gets `return` (the tag has it).
- **DZ:**
  - `finalizeStoppingTask` takes the lease, skips the task on `ErrLeaseUnavailable` without writing anything, and
    otherwise runs `FinalizeStoppingTask(leaseCtx)`.
  - `recoverStoppingTasks` uses it.
  - The new `sweepForkStoppingTasks` runs in `startForkPurgeSweep` at start and every 30 s, over STOPPING tasks of
    fork-profile datasets.
- **DL:** `leaseForkRun(parent, task)`; all 3 returns use `parent`. The 4 test call sites are updated.
- The DR refusal and the stub overwrite.

## Unruled decisions: lead-accepted 2026-12-08
- **E-a:** DZ, including its sweep re-drive, is implemented now. This is the §1 DZ ruling. It is new concurrency code
  in `ingestion_service.go`/`fork_document.go`, so it goes into the astra pass on the merge commit's lock files
  (§8).
- **E-b:** the claim comment, and the initial `runCtx := taskRootCtx`.
- **E-c:** DR fails closed.
- **E-d:** `mergeDocMetadata` copies the stored map.
- **E-e:** the stub overwrite. U3 runs the package to catch tests that relied on the merging stub.
- **E-f:** the import drops.

## U3 items
- **C17:** handle the error from `apply` at `fork_document.go:298`.
- **C40:** `deep_read_paging_test.go:140` (drop `"t"`; the dataset → tenant mapping for `IndexNamesFor`).
- C24: the admin user-delete fakes and tests.
- **Pins, each mutation-checked:**
  - DZ (a): the start pass leaves a leased STOPPING fork task alone;
  - DZ (b): the sweep finalises the task once its lease is free;
  - DL: a lost lease cancels the attempt context;
  - C20: a lease-lost run is left for redelivery, not marked STOPPED;
  - run the DR pin and mutate it.
- `bootstrap_test.go`'s `Bootstrap(false)` case is now unreachable from the CLI. Keep the test.
