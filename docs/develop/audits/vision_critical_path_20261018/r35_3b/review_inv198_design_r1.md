# Review r1: inv198_design.md (design, no code)

Reviewer: codex gpt-6.1-sol (profile: default), merged with in-model verification (every finding re-checked at the cited lines)

Scope: docs/develop/audits/vision_critical_path_20261018/r35_3b/inv198_design.md at 4ec0a6fbd; fork bytes at 9b5b74784. Tree unchanged after Codex (`git status --short` shows only the pre-existing untracked entries).

## Impact checked

| Symbol | Tool | Callers / readers |
|---|---|---|
| storeChunkImage | codegraph callers + impact | AddChunk (chunk.go:1402), UpdateChunk (:1116), TestStoreChunkImageMergesExistingImage :1593, TestStoreChunkImageReplaceOverwritesExistingImage :1629, TestChunkImageOperationsShareThePerChunkLock :1686; impact adds 12 AddChunk/UpdateChunk tests |
| removeChunkImage | codegraph callers | UpdateChunk, TestRemoveChunkImageSkipsMissingObject :1657, lock test :1686 |
| AddChunk | codegraph callers | handler/chunk.go:656 -> POST /:dataset_id/documents/:document_id/chunks (router.go:413); handler tests |
| UpdateChunk | codegraph callers | handler/chunk.go:421 -> PATCH .../chunks/:chunk_id (router.go:420); handler tests |
| storeChunkImageFunc / removeChunkImageFunc | grep (func fields) | set only in chunk_test.go: store 912, 971, 1089, 1484; remove 975, 1030. No production setter. |
| restoreChunkImage | codegraph | does not exist yet (new) |

The design's Impact section is accurate.

## Findings

| # | Severity | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|
| 1 | High | design "AddChunk: ... a deferred restore"; chunk.go:1542-1543 | The restore context is unspecified. AddChunk does `ctx, cancel := context.WithTimeout(ctx, 600s); defer cancel()` after the store, so that defer runs before a restore defer registered at the store (defers run last-in, first-out). A closure that captures `ctx` sees the reassigned, already-cancelled context, and MemoryStorage Put/Remove (memory.go:70, :112) and MinIO both return ctx.Err(). Result: every insert refusal, which is every lab add-chunk, leaves the image in place. A client disconnect or deadline that fails Embed (:1529), or UpdateChunks (:1270), also cancels the restore. | Capture `restoreCtx := context.WithoutCancel(ctx)` (bounded with its own timeout) at the store site and pass it explicitly to the restore, the same way markWikiDirty does. Add one pin with a request ctx cancelled after the store. A1/A2 on MemoryStorage would catch the defer-order half at implementation time; nothing catches the client-cancel half. | VERIFIED |
| 2 | Medium | design "replace mode reads them only when the object exists" | The design does not say what replace mode does when ObjExist is true but Get fails. If the store goes ahead with `existed=false`, a later restore Removes an object that existed before, which loses data. Under the fork's behaviour, replace never read the object at all. | State that a prior-read failure fails the store before any Put (the request answers "Failed to store chunk image"). Pin it with a storage double whose Get errors. | VERIFIED (gap in design) |
| 3 | Medium | design shape table | Several cells needed to kill plausible wrong implementations are missing. (a) Insert succeeds and incrementChunkStats fails (chunk.go:1549-1550): a "restore on any returned error" mutant passes every listed pin and would revert an image that the committed chunk points at. (b) Errors from getEmbeddingModel (:1519), the embedding count (:1533) and merge (:1536): only Embed is pinned, so a restore placed on each return path instead of one defer can skip these. (c) Update in append mode with an existing X, refused: U1 covers replace/present and U2 append/absent. (d) Update in replace mode with no object, refused: this is the only path through replace's skip-Get branch (existed=false -> Remove). (e) An UpdateChunk version of A5 (restore error vs update error). (f) A restore Put that fails on an existing object (A5 covers only Remove). | Add A7 (stats failure -> image kept, chunk img_id set), A8 (getEmbeddingModel error with present X -> X), U4 (append, present X, refused -> X), U5 (replace, absent, refused -> absent), U6 (restore fails -> update error returned). | VERIFIED |
| 4 | Low | design A6 | A6 ("no image, storage untouched") runs with empty storage, so a mutant that restores even when `!stored` (Remove-if-exists) cannot change anything observable. | Seed X at (dataset, ChunkID(doc, content)) in A6 and expect X byte-identical. | VERIFIED |
| 5 | Low | design A5 / "MemoryStorage via the factory" | MemoryStorage Remove/Put fail only on ctx.Err() (memory.go:62-125), so A5, U6 and 3(f) cannot be built on plain MemoryStorage. | Name a fault-injecting wrapper around MemoryStorage (or extend chunkImageStorage, chunk_test.go:2331) for those cells. The factory is a global, so keep the SetStorage/Cleanup pattern and no t.Parallel. | VERIFIED |
| 6 | Low | design "Hard facts" / fork deviation paragraph | The fork's update_chunk also leaves the image when it returns the Q&A-format error (chunk_api.py:1428 @9b5b74784) and when the embedding raises (:1431), both between the store (:1417) and update (:1434). The fork's update has no replace mode (it always stacks). The design lists only the update failure. | List all three exits in the RC-34 register entry and its production fix steps. RC-34 is confirmed as the next free label (register has RC-30..RC-33). | VERIFIED |
| 7 | Low | design "Residual, stated" | The race statement is understated. If two concurrent requests to the same key are both refused (likely on the lab, where all are refused), they restore in the wrong order: A stores, B stores, A restores X, B restores its prior (A's stacked image). The end state is A's image, not X. Codex judged the statement accurate; this reviewer considers the last-in-first-out consequence worth one sentence. | Add the sentence. | VERIFIED |
| 8 | Low | design (whole) | An ambiguous index error (for example the 600 s deadline expiring after Elasticsearch has applied the write) makes the restore revert or remove an image the index now points at. This is the failure the UpdateChunk comment at chunk.go:1236-1238 warns about. The fork's remove has the same exposure on insert. Inert on the Qdrant lab. | State it as a residual next to the race. | SUSPECTED (depends on the engine's error semantics) |
| 9 | Low | chunk_test.go:1610, :1646, :1718, :1721 | The new `(chunkImagePrior, error)` signature breaks these four direct callers at compile time. The design does not list them among the touched tests. | List them. The assertions themselves stay valid: chunkImageStorage.Get returns oldBinary, and putCalls stays 1 in replace mode. | VERIFIED |

## Verified clean

- Lab facts: Qdrant InsertChunks always returns unsupported (docengine.go:84-86). UpdateChunks accepts only single-field payloads (:532-562). Go UpdateChunk always sends id, content_with_weight, the ltks fields and others, so every lab update-chunk is refused, not only the image ones (the design understates this; not a defect).
- AddChunk order: store :1508, then getEmbeddingModel :1519, Embed :1529, count :1533, merge :1536, InsertChunks :1544. The design cites :1527/:1531/:1534 (line drift only). All five error exits return with the image stored.
- UpdateChunk: store :1247, UpdateChunks :1270, no fallible step in between. The remove error after the update belongs to remove mode, where nothing was stored.
- Chunk id: Go common.ChunkID (format.go:191) and the fork's xxh64(content+doc_id) are both deterministic. The fork's comment "the chunk id is new" is false for re-added content, and store_chunk_image stacks onto an existing object (image_utils.py:24-40). So the fork's plain remove loses the existing image: restoring the prior object is correct and the right fork-defect classification.
- Fork add_chunk: store :1246, insert :1256, remove on refusal only. Embedding failures leave the object. Fork HEAD has no diff on either file from 9b5b74784.
- Zero-value prior for hooked stores: the hook tests (912/971/1089/1484) assert call arguments, engine calls and error text, never storage state after a failure. Nothing breaks. The restore never goes through removeChunkImageFunc.
- Key consistency: store and restore both use (datasetID, chunkID) with the same lock key `bucket/chunkID`. MemoryStorage Get/Put make defensive copies, and Remove of a missing key is a no-op.

## Tests touched (planned by the design)

internal/service/chunk/chunk_test.go: new A1-A6, U1-U3 plus the cells from findings 3-5; compile updates at :1610, :1646, :1718, :1721. No test was run (design review).

## Verdict

SHIP WITH FIXES. Before implementing: fix 1 (restore context), fix 2 (prior-read failure aborts the store), and the cells from finding 3. Findings 4-9 are small amendments to the design text and pins.
