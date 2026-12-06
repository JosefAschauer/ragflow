# RC-510 trace: can a writer without a valid lease clobber a newer record? (lead, 2026-12-06)

Read on `spike/go-qdrant-rc1` @ `121c8356f`. Nothing was executed.

**Answer: yes.**

## The chain

1. **The lock is fail-open** (`metadata_lock.go:76-98`). When the lock is unavailable, or contended for more than
   30 s, `fn` runs with `lease == nil`. This is fork parity (L6).
2. **The lease check is the only guard against a whole-object replacement by such a writer** (`metadata_lock.go:100-109`
   `replacementLeaseValid`: a nil lease returns false). It runs only when `documentMetadataExists` is true.
3. **`documentMetadataExists` reads a `SearchMetadata` error as "absent"** (`metadata_lock.go:111-122`), so the
   check is skipped.
4. **`SetDocumentMetadata` is a full overwrite** (`ingestion/service/doc_state.go:89-91`, which says so). Its
   ingestion callers read the stored record first, then write the merged map:
   - `mergeDocMetadata`, `doc_state.go:93-104`;
   - `replayForkMetadata`, `:111-126`;
   - `applyBuiltInMetadata`, `:154-163`.

   If W1 (no lease) reads at t0 and W2 (holding the lease) writes at t1 > t0, then W1's write at t2 replaces W2's
   record with values merged from the t0 read. W2's values are lost, and W1 reports success.
5. **`replaceDocumentMetadata`** (`document_metadata.go:539-559`, from `document_dataset_update.go:446` and
   `fork_document_update.go:550`) checks existence once at `:552`. With a lookup error it calls
   `DeleteDocumentAllMetadata` and then `SetDocumentMetadata`. The second existence check sees the record it just
   deleted as absent, so it inserts without a lease. The newer record is deleted and replaced.

## Trigger

A writer without a valid lease (the lock is down, or held by another owner for more than 30 s), plus a `SearchMetadata`
error at the existence probe. The writer's earlier read must have succeeded, because a failed read aborts the merge
writers (`doc_state.go:96-98`).

## Effect

A lost update of a document's metadata. Two cases:
- user metadata from the dataset or fork update routes;
- ingestion-derived metadata.

No document, chunk or object is lost.

## Fix shape

The same as RC-507. The probe returns `(bool, error)`. Both callers return the error before any write. This needs
the RC-507 class fix: an existence probe never reads an error as "absent".

## Class proposal

The trigger needs two coincident faults, and the loss is limited to metadata. The register's precedent is RC-410:
"the metadata case alone would stay C".

Fixing it is about 10 lines, and it is the same defect class as RC-507. **The proposal is to fold it into the RC-507
unit** and register it as fixed together, so the class is moot. If it is not folded, it is **C**, no longer
provisional.
