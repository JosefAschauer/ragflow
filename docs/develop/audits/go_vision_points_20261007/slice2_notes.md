# Gate V slice 2 — Go gateway (progress log, 2026-10-07)

Files (internal/ingestion/forkindex/): `gateway.go` (Chunk/Attempt fields, routes, collection dispatch,
journal key, `ChunkFromRow`), `state.go` (`Compensate`), `visionunits.go` (classification refactor),
new `visiongateway.go`, `visiongateway_test.go`, `testdata/vision_qdrant_bodies.json`.
Provenance of the recorded bodies: `gen_vision_bodies.py` (this directory): qdrant-client 1.18.0 of the lab
image sends the fork's own `_vision_vectors_config`/`_sparse_vector_params` (extracted by `ast` from the vendored
`qdrant_conn.py`) to a loopback stub; 6 create bodies (none/int8/binary x global off/on), sparse PATCH, upsert,
delete and reads are recorded. The Go tests replay them.

## What the gateway does now
- `Attempt` gains `VisionCollection`, `FromPage`, `ToPage`, `ObjectKeys`, `VisionSettings`; `Chunk` gains
  `SourceBlocks`, `ImgID`, `DisplayImgID`. `New` validates the vision part and builds the unit sets
  (`classifyVisionUnits`: pages by id -> page, regions by id -> chunk, structural); `expectedVisionUnits` is their union
  (slice-1 pins unchanged). `VisionUnits()` lists the ids; `VisionUpserted()` the journalled vision storage ids.
- Collections: the text collection behaves as before. The vision collection is admitted only when it equals
  `Collection + "_" + KBID + "_vision"` (so never the legacy `ragflow_<tenant>_vision`, never another kb's).
  Reads (exists, GET, count, scroll) are open on both; vision mutations are create / sparse PATCH / upsert / delete only
  (payload index, `/vectors/<name>` and anything else are refused there); text bodies are refused on the vision
  collection and vision bodies on the text collection.
- Vision create: built from the dataset's `vision_quantization` (none/int8/binary), compared exactly with the recorded
  qdrant_client body: two MaxSim multivectors (cosine, `hnsw m=0`, quantization + `on_disk` when quantized), optional
  `vision_global` (cosine, `m=16`), sparse `sparse` (idf, on_disk), `on_disk_payload`. Sizes: positive integers, taken from the body.
- Vision sparse PATCH: only the fork's `sparse` params.
- Vision upsert: <=4 points; storage id = `visionStorageID(payload.id)` with `payload.id` a unit of the range; doc/kb equal;
  `available_int` 1; `page_num_int` one integer in (FromPage, ToPage]; page units' id must match their page;
  `source_chunk_ids_kwd` subset of attempt chunks; vectors only `vision_dense`, `vision_late` (both required),
  optional `vision_global`, `sparse`; scope `page` for page units, `region` for region and structural units; images:
  page/structural `img_id` = `<kb>-<unit id>` of an object whose put succeeded in this attempt (a page without `img_id` is
  allowed, as the fork leaves it unset when the page has no image; a structural unit must have one; neither may carry a
  non-empty `display_img_id`); region units: `img_id` equals the chunk's own non-empty `img_id`, `display_img_id` (if present) the chunk's,
  `source_chunk_ids_kwd == [chunk]`, `vision_region_chunk_id_kwd == chunk`.
- `VisionSettings(ctx, snapshot)` is called after the body check and before the journal/forward, for every vision create and every vision upsert
  (snapshot = exactly the four keys of the attempt). nil callback or an error refuses.
- `/objects/get?bucket=&key=`: GET, only `(bucket,key)` in `ObjectKeys`, raw bytes, capped at `MaxObjectBytes` (32 MiB), open after cancel.
- `/objects/put?bucket=&key=`: POST raw body, bucket == KBID, key a page or structural unit id (region ids refused), JPEG magic `FF D8 FF`,
  body <= `MaxObjectBytes` (413 above), query exactly `bucket`+`key` once each; counts as a mutation (409 after Stop/cancel);
  journalled (`putJournal`) before `PutObject` is called, marked stored (`putStored`) only after it succeeded; reply `{"bucket","key"}`.
- Journal: `written` is keyed by (collection, storage id); `checkDelete` restricts a delete to ids journalled for that very collection.
  `Compensate` deletes journalled ids in the text then the vision collection, then removes every object in `putJournal` U `Objects`
  (each once), then restores the checkpoint; all failures are joined.
- `ChunkFromRow(raw)` builds a `Chunk` from a canonical row (id, `available_int` raw text, `compile_kwd` presence, raw `source_blocks_json`,
  `img_id`, `display_img_id`). Slice 4 can replace forkrun's `attemptChunks` with it (not edited here).

## Deviations from / additions to the contract (and why)
1. `ObjectKeys` is a separate read set; `Objects` stays the delete-on-rollback set (not reused: the sidecar's `/objects/delete` is restricted
   to `Objects`, and a read-only list must not become deletable).
2. `Chunk.DisplayImgID` added (contract lists only `ImgID`): the fork copies `display_img_id` from the canonical chunk onto region units
   (task_executor.py `_load_region_vision_units`), review 4 asks for it, and without it the field is unverifiable.
3. `Attempt.VisionCollection` must equal `Collection_KBID_vision`; the contract says "Go-derived", so Go can and does check the derivation.
4. `FromPage` / `ToPage` validated: `0 <= FromPage < ToPage` and `ToPage-FromPage <= 65536` (memory guard for the page-unit set; the coordinator
   must clamp an open-ended fork `to_page` to the PDF's page count — slice 4). This is the one hard cap I added; it only prevents a wrong
   `ToPage` (the fork's default is 100000000) from allocating the page ids.
5. `VisionSettings` field of `Attempt` is `map[string]string` with exactly the four keys required; `vision_quantization` must be `""`, `none`,
   `int8` or `binary` (the fork maps every other value to none, which would silently store a different schema than the record says).
6. Page units' `page_num_int` must equal the page their id was computed from (stronger than "within the range"); region/structural units only
   need to be in (FromPage, ToPage]. Risk to watch in the live gate: a chunk whose own page lies outside the range would be refused.
7. Sparse is always present in the create body (fork `create_vision_idx` always sends `sparse_vectors={sparse: idf}`), so "sparse on/off" does not change
   the create body; it changes only whether points carry sparse values. Vector dimensions of upsert points are not checked (the dimensions of an
   existing collection are not known to the gateway).
8. `Compensate` now also removes `Objects` for text-only attempts (contract: "plus the existing rollback objects"); previously it left them.
   A coordinator that re-stores canonical objects idempotently per run is expected; an object shared with an earlier completed attempt would be
   removed by this compensation.
9. Equivalent mutant: `upsert: unit known` (dropping the `known` lookup flag) cannot be observed: an unknown storage id with payload id `""`
   is still refused by the scope/image rules that follow. The flag stays as defence in depth.

## Tests
- Builder (offline, read-only mount): `bash builder-test.sh ./internal/ingestion/forkindex/... ./internal/ingestion/forkrun/...` ->
  `ok ragflow/internal/ingestion/forkindex 0.499s`, `ok ragflow/internal/ingestion/forkrun 0.281s` (unit tier; 3m17s).
- `go vet` and `gofmt -l` clean. `-race` is not available here (needs the tokenizer C library the builder wires).
- The existing text tests are unchanged and green.

## Mutation check
Each row: one edit to the implementation, `CGO_ENABLED=0 go test ./internal/ingestion/forkindex/` (1 s; the builder is the evidence run, this loop
was only for speed), the failing tests, file restored. 96 mutations; 95 fail a test, the survivor is the equivalent mutant of deviation 9.

| Mutation | Failing test |
|---|---|
| create: int8 body | TestVisionCreateAdmitsWhatQdrantClientSends |
| create: binary body | TestVisionCreateAdmitsWhatQdrantClientSends |
| create: quantization ignored | TestVisionCreateAdmitsWhatQdrantClientSends |
| create: distance | TestVisionCreateAdmitsWhatQdrantClientSends |
| create: max_sim comparator | TestVisionCreateAdmitsWhatQdrantClientSends |
| create: dense/late hnsw m=0 | TestVisionCreateAdmitsWhatQdrantClientSends |
| create: global hnsw m=16 | TestVisionCreateAdmitsWhatQdrantClientSends |
| create: quantized on_disk | TestVisionCreateAdmitsWhatQdrantClientSends |
| create: on_disk_payload true | TestVisionCreateRefusesDeviations |
| create: envelope keys | TestVisionCreateRefusesDeviations |
| create: size positive int | TestVisionCreateRefusesDeviations |
| create: global vector shape | TestVisionCreateRefusesDeviations |
| create: sparse params | TestVisionCreateRefusesDeviations |
| create: sparse names | TestVisionCreateRefusesDeviations |
| create: vector names | TestVisionCreateRefusesDeviations |
| patch: sparse params | TestVisionSparsePatchOnlyTheForksSparse |
| patch: sparse names | TestVisionSparsePatchOnlyTheForksSparse |
| patch: envelope keys | TestVisionSparsePatchOnlyTheForksSparse |
| settings: nil callback refuses | TestVisionSettingsGateCreateAndUpsert |
| settings: callback error refuses | TestVisionSettingsGateCreateAndUpsert |
| settings: snapshot values | TestVisionCreateAdmitsWhatQdrantClientSends |
| settings: never called | TestVisionCreateAdmitsWhatQdrantClientSends |
| settings: not called on upsert | TestVisionSettingsGateCreateAndUpsert |
| settings: not called on create | TestVisionCreateAdmitsWhatQdrantClientSends |
| routing: vision collection exact | TestVisionCollectionRouting |
| routing: mutation without visionCheck refused | TestVisionCollectionRouting |
| routing: vision uses the vision check | TestVisionCollectionRouting |
| New: vision collection derivation | TestNewValidatesTheVisionAttempt |
| New: range validity | TestNewValidatesTheVisionAttempt |
| New: range upper bound | TestNewValidatesTheVisionAttempt |
| New: settings count | TestNewValidatesTheVisionAttempt |
| New: settings keys present | TestNewValidatesTheVisionAttempt |
| New: unknown quantization | TestNewValidatesTheVisionAttempt |
| upsert: max 4 points | TestVisionUpsertChecks |
| upsert: unit known | SURVIVED |
| upsert: unit equals payload id | TestVisionUpsertChecks |
| upsert: kb_id | TestVisionUpsertChecks |
| upsert: doc_id | TestVisionUpsertChecks |
| upsert: available_int 1 | TestVisionUpsertChecks |
| upsert: page lower bound | TestVisionUpsertChecks |
| upsert: page upper bound | TestVisionUpsertChecks |
| upsert: page single entry | TestVisionUpsertChecks |
| upsert: page integer | TestVisionUpsertChecks |
| upsert: vector names | TestVisionUpsertChecks |
| upsert: vectors required | TestVisionUpsertChecks |
| upsert: source chunks subset | TestVisionUpsertChecks |
| upsert: source list type | TestVisionUpsertChecks |
| upsert: scope matches kind | TestVisionUpsertChecks |
| upsert: page unit id matches page | TestVisionUpsertChecks |
| upsert: region scope | TestVisionUpsertChecks |
| upsert: region sources | TestVisionUpsertChecks |
| upsert: region chunk field | TestVisionUpsertChecks |
| upsert: region img_id | TestVisionUpsertChecks |
| upsert: region img_id nonempty | TestVisionUpsertChecks |
| upsert: region display_img_id | TestVisionUpsertChecks |
| upsert: no display image on page/structural | TestVisionUpsertChecks |
| upsert: structural needs image | TestVisionUpsertChecks |
| upsert: page without image allowed | TestVisionUpsertChecks |
| upsert: img_id form | TestVisionUpsertChecks |
| upsert: image put by attempt | TestVisionUpsertChecks |
| upsert: stored marked only after success | TestVisionUpsertChecks |
| delete: journal keyed by collection | TestVisionDeleteOnlyJournalled |
| journal: keyed by collection | TestVisionCompensateSpansBothCollectionsAndObjects, TestVisionDeleteOnlyJournalled |
| put: bucket == kb | TestVisionObjectPut |
| put: region units refused | TestVisionObjectPut |
| put: key must be a unit | TestVisionObjectPut, TestVisionObjectPutNeedsCoordinatorAndLiveAttempt |
| put: structural units admitted | TestVisionCompensateSpansBothCollectionsAndObjects, TestVisionObjectPut |
| put: page units admitted | TestVisionCollectionRouting, TestVisionCompensateReportsFailures |
| put: nil PutObject refuses | TestVisionObjectPutNeedsCoordinatorAndLiveAttempt |
| put: size cap | TestVisionObjectPut |
| put: JPEG magic | TestVisionObjectPut |
| put: JPEG magic length | TestVisionObjectPut |
| put: counted as mutation | TestVisionObjectPutNeedsCoordinatorAndLiveAttempt |
| put: journal before PutObject | TestVisionCompensateSpansBothCollectionsAndObjects, TestVisionObjectPut |
| put: journalled only on success | TestVisionObjectPut, TestVisionObjectPutIsJournalledEvenWhenTheStoreFails |
| put: method POST | TestVisionObjectPut |
| put: reply body | TestVisionObjectPut |
| query: exactly bucket and key | TestVisionObjectGet, TestVisionObjectPut |
| query: no duplicate key | TestVisionObjectGet, TestVisionObjectPut |
| query: bucket present | TestVisionObjectPut |
| get: object set | TestVisionObjectGet |
| get: Objects readable instead of ObjectKeys | TestVisionObjectGet |
| get: nil GetObject refuses | TestVisionObjectGet |
| get: read error reported | TestVisionObjectGet |
| get: size cap | TestVisionObjectGet |
| get: method | TestVisionObjectGet |
| compensate: vision collection | TestVisionCompensateReportsFailures, TestVisionCompensateSpansBothCollectionsAndObjects |
| compensate: text collection | TestCompensateDeletesWrittenPointsAndRestoresCheckpoint, TestCompensationReachesTheAuditJournal |
| compensate: put objects | TestVisionCompensateSpansBothCollectionsAndObjects, TestVisionObjectPutIsJournalledEvenWhenTheStoreFails |
| compensate: rollback objects | TestVisionCompensateSpansBothCollectionsAndObjects |
| compensate: object errors reported | TestVisionCompensateReportsFailures |
| compensate: delete failure reported | TestVisionCompensateReportsFailures |
| units: page range lower | TestExpectedVisionUnitsMatchForkFixture |
| chunkrow: source blocks | TestChunkFromRow |
| chunkrow: img ids | TestChunkFromRow |
| New: source blocks reach units | TestVisionCompensateSpansBothCollectionsAndObjects, TestVisionObjectPut |

## Main-session change (2026-10-07)
Contract note 7 reversed: `Compensate` removes only objects put through `/objects/put`, not the canonical rollback set `Objects` (the old text-path behaviour removed no objects; a retried attempt reads the canonical objects again and the purge owns them). Test `TestVisionCompensateSpansBothCollectionsAndObjects` updated; mutation (re-adding `g.objects`) fails it. Builder: `ok forkindex 0.479s`, `ok forkrun 0.266s`.
