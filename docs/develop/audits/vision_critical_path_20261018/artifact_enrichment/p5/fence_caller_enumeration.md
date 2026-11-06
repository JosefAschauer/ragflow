# Fence-refusal callers: enumeration (2026-11-06, read-only)

Gap from the VG diff review ("No caller-level fence-refusal tests for connector rebuild, reparse, document delete,
keep-file delete or PATCH Reset", `vg_unit_plan.md` "Diff review"). Produced by the explorer agent with CodeGraph
callers and rg. The keep-file ordering was checked by the main agent (`file_delete.go:64-84`).

## Mechanism
- The fence is taken only in `BumpPurgeTokenUnderFence` (`internal/ingestion/forkrun/purge.go:166`). It is reached
  through `EnginePurger.PurgeDocument` (`purge.go:109`) or directly from dataset delete (`dataset/crud.go:525`).
- All five callers reach it through `Guard.Purge()` (`purge.go:484`), after their run-lease guard is held.
- For non-fork datasets `GuardForkDocuments` returns an empty guard (`purge.go:339-341`), so only fork-profile
  datasets reach the fence.
- **Test seams:**
  - `VGFenceLocks` (`vg_lease.go:67`): a Lock whose `AcquireWithin` returns false gives `ErrLeaseUnavailable`
    (`purge.go:184-185`), or an error (`purge_test.go:825`).
  - `Purgers` (`purge.go:357`): an erroring purger, with no Kvrocks needed.
  - `holdFence` (`purge_test.go:966`): a real miniredis holder.

## The five callers
| Caller | Path to the fence | On refusal | State changed before the fence | Existing tests | Fence-refusal test |
|---|---|---|---|---|---|
| Connector rebuild | `handler/connector.go:458` → `RebuildConnector` `connector.go:1077` → `deleteConnectorDocumentChunks` `:1121/:1254` → `GuardForkDocuments` `:1259` → `Purge` `:1263` | `CodeServerError` (`:1123`), body code with HTTP 200 | earlier documents of the loop already purged; no connector row changed | `connector_syncer_test.go:212,297` | no |
| Reparse | `Ingest` `document_ingest.go:156` → `PrepareForkReparseWith` `document_reparse.go:33` → `StartParseDocuments` `document_parse.go:121` → `clearParseResults` `:158/:428` → `Purge` `:471` | `CodeExceptionError`, batch stops (handler mapping not traced) | earlier documents of the batch already cleared and enqueued | `document_reparse_test.go:363-700`, `document_test.go:5511` (run lease) | no |
| Document delete | `handler/document.go:414` → `DeleteDocument` `document_crud.go:212` → `deleteDocumentFull` `:276` → `GuardForkDocuments` `:287` → `Purge` `:292` | HTTP 500 `{"error": …}` (`handler/document.go:440-446`) | none | `document_test.go:857,901,925,1089,1102,1146` | no |
| Keep-file delete | `DeleteFiles` `file_delete.go:55` → `deleteSingleFile` `:64` → `removeFileObject` `:84` → `deleteSingleFileRecords` `:107` → `RemoveDocumentKeepFile` (`document_crud.go:329`) → `Purge` `:349` (folder: `deleteFolderRecursive` `:143/:159`) | error returned (handler not traced) | **the storage object is removed, the file and document records stay**; a retry converges because `removeFileObject` treats a missing object as a warning (`file_delete.go:94-96`) | `document_test.go:943`, `:5511`, `:5575` (run lease) | no |
| PATCH Reset | `UpdateForkDocument` `fork_document_update.go:74` → `plan.Execute` `:190` → `forkPatchEffects.Reset` `:375` → `Purge` `:384` | `forkDocumentRefusal` → `RouteError`, HTTP 200, `CodeDataError` | **meta, rename and config already written** (`:162-190`) | `fork_reset_test.go:65-438` | no |

## Other callers that reach the fence
- Dataset delete: `crud.go:488-525`. It has a refusal test (`crud_visual_graph_delete_test.go:276`).
- Dataset wipe: `crud.go:658`.
- Admin user delete: `user_delete.go:241`.
- Fork-run prior purge: `forkrun/runner.go:309`.
- Sweep purge: `ingestion/service/fork_document.go:370-387`.
- Sweep snapshot and publish: `fork_visual_graph.go:363,376,469,482`.
- `convertFiles`: `document/file2document.go:208`. It takes path 4 without the outer file-delete guard.
- The build mutation uses a separate fence factory, `vgBuildFenceLocks` (`vg_lease.go:73`).

## Findings beyond the test gap (pre-existing ordering; the fence makes a refusal more likely)
1. **Keep-file delete removes the source object before the purge.** On any purge failure the user keeps a document
   whose source is gone until they retry; a retry converges. This also predates the VG slice: an engine error in the
   purge had the same effect.
2. **PATCH Reset commits meta, rename and config before the purge.** A refused Reset leaves the new settings stored
   without the reset. *Corrected after the pins:* a retry converges only when the reset is planned from the document
   row (method switch, `pipeline_id`). A config-triggered reset (`ocr_override`, template group) is planned against the
   stored config, which already holds the new values, so the retry succeeds without a reset. That is register RC-120.
3. Reparse batches and connector rebuild loops are not atomic across documents. That is batch semantics; documents
   handled before the failing one keep their reset.

Not traced: the HTTP mapping for reparse, keep-file delete and the PATCH handler. Serena was not run.
