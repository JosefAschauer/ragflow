# 3b slice inv-198: a refused chunk write leaves the chunk image as it was (design, 2026-10-27)

## Hard facts (verified this session)

- Main checkout `/home/jo/rf/ragflow_go`, branch `spike/go-qdrant-rc1` at `4ec0a6fbd`. Fork bytes are read at
  `9b5b74784` (the r35 vendor target). Fork HEAD `a166c3084` changes neither `api/apps/restful_apis/chunk_api.py`
  nor `api/utils/image_utils.py` (empty `git diff --stat 9b5b74784..HEAD` on both).
- The lab engine is Qdrant. `DocEngine.InsertChunks` always returns `unsupported`
  (`internal/engine/qdrant/docengine.go:84-86`). `DocEngine.UpdateChunks` serves only single-field payload writes
  (`available_int`, pagerank and its removal; `docengine.go:532-562`). So on the lab **every** add-chunk is refused
  at the insert, and **every** update-chunk that carries `image_base64` is refused at the update.
- Go stores the image before the index write in both paths:
  - `AddChunk` (`internal/service/chunk/chunk.go:1402`): `storeChunkImage(..., append)` at :1508, then the embedding
    model (:1519), `Embed` (:1527), the count check (:1531), `mergeChunkEmbeddings` (:1534), and `InsertChunks`
    (:1544). Each of these five errors returns with the image stored.
  - `UpdateChunk` (`chunk.go:1116`): `storeChunkImage(..., imageMode)` at :1247 (append or replace), then
    `UpdateChunks` (:1270). Its error returns with the image changed.
- The image key is `(dataset_id, chunk_id)`. The add-chunk id is `common.ChunkID(document_id, content)`
  (`chunk.go:1437`), deterministic, so adding content that already exists reaches an existing object. The store in
  append mode stacks onto it (`storeChunkImage`, `chunk.go:1838-1891`).
- The fork has the same order. `add_chunk` (`chunk_api.py:1243-1264` at `9b5b74784`) stores, then embeds, then
  inserts. On an insert refusal it removes the object (invariant 198, comment "the chunk id is new"). An embedding
  exception leaves the object, and a re-add of existing content loses the existing chunk's image on the refusal,
  because `store_chunk_image` (`api/utils/image_utils.py:24-40`) stacks onto an existing object too.
  `update_chunk` (`chunk_api.py:1412-1435`) stores, then on `docStoreConn.update` failure returns "Index updating
  failure" with the image changed. No cleanup.

## Impact checked

- `codegraph callers storeChunkImage`: `AddChunk`, `UpdateChunk`, three storage tests
  (`TestStoreChunkImageMergesExistingImage` :1593, `...ReplaceOverwritesExistingImage` :1629,
  `TestChunkImageOperationsShareThePerChunkLock` :1686).
- `codegraph callers removeChunkImage`: `UpdateChunk` (remove mode, after the update), `TestRemoveChunkImageSkipsMissingObject`,
  the lock test.
- Hook fields (grep; CodeGraph misses func-value sites): `storeChunkImageFunc` is set at `chunk_test.go:912, 971, 1089,
  1484`; `removeChunkImageFunc` at :975, :1030. No production code sets either.
- `AddChunk` callers: `internal/handler/chunk.go:656` (route `POST /:dataset_id/documents/:document_id/chunks`,
  `router.go:413`). `UpdateChunk`: the handler's PATCH route. No other writer of chunk images goes through these
  helpers (ingestion stores images in its own pipeline).

## Bug

1. Add-chunk with `image_base64`, refused insert (every lab add-chunk) or failed embedding: the object stays in
   MinIO with no chunk pointing at it. If the content already existed as a chunk with an image, the existing
   chunk's image now has the new image stacked below it, and the fork's removal would delete it outright.
2. Update-chunk with `image_base64`, refused update (every lab image update): the request answers an error, but
   the chunk's image object is already replaced or extended, so the unchanged chunk shows the new image. If the
   chunk had no image, the object is an orphan.

## Design

The store reports what it overwrote; every failure before the index write commits puts that back.

- `storeChunkImage` returns `(chunkImagePrior, error)`. `chunkImagePrior{stored, existed bool; data []byte}` is read under
  the per-chunk lock the store already holds: append mode already reads the old bytes; replace mode reads them
  only when the object exists.
- New `restoreChunkImage(ctx, bucket, chunkID, prior)` under the same lock: nothing when `!stored` (the zero
  value); `existed` → `Put(prior.data)`;
  otherwise `Remove` when the object exists. A restore error is logged (`common.Error`, dataset and chunk id) and
  never replaces the request's own error, as the fork logs its removal failure.
- `AddChunk`: after a successful store, a deferred restore runs unless the insert returned nil. The five error
  returns between store and insert all restore. Errors after the insert (`incrementChunkStats`) do not: the index
  then points at the image.
- `UpdateChunk`: the same, keyed on `UpdateChunks` returning nil. The remove-mode path is unchanged (it removes
  after the update).
- Hook: `storeChunkImageFunc` keeps returning only `error` (the hooked store returns the zero `chunkImagePrior`, so the
  restore does nothing and a hooked test does not have to model storage). The new pins run against `storage.NewMemoryStorage()` through the
  factory, with no hook, so they exercise the real store and restore. `removeChunkImageFunc` is unchanged.

Residual, stated: a concurrent request writing the same `(dataset, chunk)` between this request's store and its
restore is overwritten by the restore. That needs two simultaneous writes of the same chunk, one of them refused.

Deviation from the fork: the fork removes on an insert refusal only; the lab also restores on an embedding
failure and restores (not removes) an object that existed before. Both are fork defects and go to the register
(next free label RC-34), with the production fix steps. Comparison: no Q1-e cell writes chunks, so none.

## Shape table (one pin per cell; MemoryStorage via the factory, `addChunkTestEngine.insertErr`, an update engine
whose `UpdateChunks` errors)

| # | path | object before | failure | expected object after | expected error |
|---|---|---|---|---|---|
| A1 | add | absent | insert refused | absent | insert error |
| A2 | add | present (img X) | insert refused | X, byte-identical | insert error |
| A3 | add | absent | `Embed` error | absent | embed error |
| A4 | add | absent | none | stored new image, chunk carries `img_id` | nil (existing test covers; assert the object) |
| A5 | add | absent | insert refused, restore's `Remove` fails | — | insert error, not the remove error |
| A6 | add, no image | — | insert refused | storage untouched | insert error |
| U1 | update, replace | present (X) | update refused | X | update error |
| U2 | update, append | absent | update refused | absent | update error |
| U3 | update, replace | present (X) | none | new image | nil |

Mutants: drop the deferred restore in AddChunk (A1, A2, A3 fail); restore by `Remove` only (A2 fails); restore
before the insert result is known / on success (A4 fails); return the restore error (A5 fails); same three for
UpdateChunk (U1, U2, U3).

## Verification

`GO_LAB_BUILD=build-rc2 bash docker/go-lab-test.sh -count=1 ./internal/service/chunk/... ./internal/handler/...`,
then the Go all-unit run, then build and `--help` for the api mode. No lab restart needed for the pins; the deploy
rides the next Go binary rebuild.

## Amendments after review r1 (`review_inv198_design_r1.md`, SHIP WITH FIXES; all nine findings verified)

1. (F1) The restore runs on `restoreCtx := context.WithoutCancel(ctx)` taken at the store, bounded by
   `cleanupTimeout`-style `context.WithTimeout(restoreCtx, 30*time.Second)`, and is called explicitly, not through
   a closure over `ctx`: `AddChunk` rebinds `ctx` to a 600 s timeout with `defer cancel()` (:1542-1543), which
   would cancel a deferred restore first; a client disconnect that fails `Embed`/`UpdateChunks` would too. Cell
   R1 pins it (context cancelled after the store, insert refused → object absent).
2. (F2) In both modes the store reads the prior object before any `Put`: `ObjExist` true and `Get` failing fails
   the store (no `Put`), so a restore can never remove an object that existed. Cell S1.
3. (F3, F4) Added cells below; A6 now seeds X at the key.
4. (F5) Fault cells use a wrapper over `MemoryStorage` with injectable `Put`/`Remove`/`Get` errors, installed by
   the factory `SetStorage` + `t.Cleanup` pattern, no `t.Parallel`.
5. (F6) The RC-34 entry lists the fork's `update_chunk` exits too: Q&A-format refusal, embedding exception,
   update failure (the fork's update always stacks; it has no replace mode).
6. (F7, F8) Residuals: two concurrent refused writes of one key can restore in the wrong order and leave the first
   request's stacked image; an ambiguous index error (the engine committed, then the deadline expired) makes the
   restore revert an image the index references (the fork's remove has the same exposure; impossible on the
   Qdrant lab, where the write is refused before any request).
7. (F9) Compile fixes for the two-value return: `chunk_test.go:1610, :1646, :1718, :1721`.

Added cells:

| # | path | object before | failure | expected object after | expected error |
|---|---|---|---|---|---|
| A6' | add, no image | X | insert refused | X | insert error |
| A7 | add | absent | insert OK, `incrementChunkStats` fails | new image kept | stats error |
| A8 | add | absent | `getEmbeddingModel` error; count mismatch; merge error (three sub-cells) | absent | that error |
| U4 | update, append | X | update refused | X | update error |
| U5 | update, replace | absent | update refused | absent | update error |
| U6 | update, replace | X | update refused, restore `Put` fails | — | update error, not the restore error |
| R1 | add | absent | ctx cancelled after the store, insert refused | absent | insert error |
| S1 | add/replace | X, `Get` fails | — | X, no `Put` | store error ("Failed to store chunk image") |

Mutants added: restore on any error (A7 fails); restore on `ctx` (R1 fails); store proceeds on failed prior read (S1).

## Implementation (2026-10-27) and diff review r1 (`review_inv198_diff_r1.md`, SHIP WITH FIXES, all Low, applied)

- Pins: `internal/service/chunk/chunk_image_restore_test.go` (A1-A8, A6', U1-U6, R1, R2 for the update, S1 in
  both modes). Mutants M1-M7 all killed (M7: UpdateChunk restores on the request ctx → R2).
- F3: A5 asserts the failing `Remove` ran; U6 asserts the second `Put` ran. F4: the restore timeout starts after
  the per-chunk lock is taken.
- Residual (F1): `MinioStorage.ObjExist` answers false on any stat error (`internal/storage/minio.go:246-253`),
  so a transient stat failure over an existing image records it as absent and a refused write's restore removes
  it. Before this change the same trigger already lost the image by overwriting it. A real fix needs a
  three-state existence check in `storage.Storage`; not in this slice.
