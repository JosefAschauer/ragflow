# Go lab rebase prompt

Use this prompt whenever `spike/go-qdrant-rc1` is rebased or merged onto a newer
upstream tag. A green build does not prove that a rebase kept these invariants:
an upstream rewrite can drop the seam or change a merge function and every
upstream test still passes. Before each rebase, read every invariant and check
its anchor. After the merge, run every pinning test listed here. When an anchor
moves, update this file in the same commit.

Each invariant gives the rule, the reason for it, its code anchors and its
pinning tests. Number invariants `L<n>`. Never renumber them. When an
invariant is retired, mark it superseded and keep the entry.

Seam policy (operator, 2026-10-03): follow upstream rc1 Go wherever it already
has a mechanism. Keep the join between upstream and `vision_sidecar/` as narrow
as possible. Diverge from upstream only by an operator decision recorded here.

## L1 — The vendored fork source stays byte-identical

`vision_sidecar/vendor/` must match `vision_sidecar/manifest.json`, which records
fork commit `3ce39fb67`. Never edit a vendored algorithm to make an integration
pass. Adapt it in `canonical_bootstrap.py` or `canonical.py` instead. Never
re-copy from `/home/jo/rf/ragflow_p1`. Never import or mount that tree at
runtime.

- Why: the user requires the fork's vision behaviour to be preserved. Copying
  again or patching in place breaks provenance.
- Pins: `vision_sidecar/test_vendor.py`
  (`test_real_manifest_bytes_and_origins`, `test_byte_drift_and_missing_and_unexpected`,
  `test_cached_foreign_module_fails`).

## L2 — Fork canonical rows are never normalized by Go

Under the `fork-python-v1` profile, Python computes the canonical chunks. Go
validates them and passes them on with ids, content bytes, geometry, source
blocks, image references and number spellings unchanged. Go never converts the
numbers through float64, never regenerates ids and never rewrites timestamps.

- Why: the approved seam keeps canonical computation in Python and gives Go sole
  responsibility for durable writes (see `rfc_go_vision_seam.md` and
  `vision_sidecar/CANONICAL.md`).
- Anchors: `internal/visioncanonical/validate.go`, `json.go`.
- Pins: `TestResultPreservesCanonicalData`, `TestResultContentValidation`,
  `TestOpenPayloadPropertyNames`, `TestBoundaryOwnershipFields`
  (`internal/visioncanonical/validate_test.go`); Python
  `test_complete_chunks_are_preserved_with_fork_timestamps`.

## L3 — The sidecar fails closed on data side effects; processes are recorded

During canonical computation the sidecar's Python process is denied SQL, network, object-store
reads, writes outside `/tmp`, reads outside the admitted roots, and every unadmitted service
method. It raises
`SideEffectDenied`, a `BaseException`, so the fork's `except Exception` handlers cannot swallow
the denial and silently lose a write.

Process creation is allowed and recorded, not denied (operator decision, 2026-10-03). Child
processes are not covered by the audit hook. The container bounds them: network none, read-only
mounts, no capabilities, a PID limit, and a writable tmpfs `/tmp`. In the Go-caller runner the
trial directory is writable too; the helper reads its inputs before the processor starts and
creates its result exclusively afterwards. `executed` lists the programs the Python process starts
directly, as named in their arguments. A rebase
must not reintroduce a blanket subprocess ban, which breaks Docling's Tesseract OCR, and must not
drop the inventory.

- Anchors: `vision_sidecar/canonical.py` and `canonical_bootstrap.py` (`audit`,
  `record_process`, `executed`); `internal/visioncanonical/validate.go` (`validExecuted`).
- Pins: `test_audit_denials_are_not_swallowed_by_exception_handlers`,
  `test_process_creation_is_recorded_not_denied`,
  `test_process_inventory_program_names_and_bounds`, `test_result_records_executed_programs` and
  `TestExecutedInventoryKept`.

## L4 — Fork rows join upstream at `chunkIndexWriter.Write` (2026-10-03)

`PipelineExecutor.ApplyForkCanonical` (`internal/ingestion/task/fork_canonical.go`) applies a
validated fork canonical result through upstream's write path, in the fork's `insert_chunks`
order:
1. store image objects with the storage backend's `Put` (bucket `kb_id`, the fork's keys);
2. stamp availability for a disabled document (`stampDocumentAvailability`, shared with upstream
   `processOutput`);
3. write the rows with `chunkIndexWriter`, compensating a failed write.

Rows are decoded with `UseNumber` and are never passed through `ProcessChunksForPipeline`, which
requires `text`, overwrites `create_time`, regenerates ids and reprocesses positions. A rebase that
routes fork rows back through it silently violates L2.

The fork's outline write returns as `PipelineResult.Metadata` for the unchanged finalizer, even
when there are no rows. Embeddings are not computed in this stage, and it is not yet dispatched
(gates B and C).

- Anchors: `internal/ingestion/task/fork_canonical.go` and `pipeline_executor.go`
  (`stampDocumentAvailability`, `objectPut`).
- Pins: `internal/ingestion/task/fork_canonical_test.go` (rows byte-identical including number
  spelling, objects before rows, disabled-document stamp, compensation, outline without rows,
  foreign scope). Mutation-checked: skipping the stamp, decoding to float64 and writing objects
  after rows are each caught.

## L5 — The PDF outline goes through upstream's metadata path (2026-10-03)

The sidecar returns the fork's outline write as `document_metadata`. Go applies it through the
unchanged upstream `docStateUpdater.apply`, then `mergeDocMetadata` (L6 lock, L7 merge), then
`SetDocumentMetadata` (L7 split, L6 lease), then `DocEngine.UpdateMetadata`. Stored system fields
survive the merge.

- Pin: `internal/ingestion/service/fork_canonical_chain_test.go`. It feeds the retained
  isolated-container Docling result (`testdata/fork_canonical_docling_outline.json`, a copy of
  `go_applier_20261003/result-go-docling1003.json`) through `ValidateResult`, then
  `ApplyForkCanonical`, then the finalizer, and asserts the three-entry outline lands next to the
  stored `_version`/`author`, inside the lock.

## L6 — Document metadata writes follow the fork's lock and lease policy (operator D2, 2026-10-03)

Upstream takes no lock around metadata read-merge-write. The fork's `document_metadata_lock` and
`update_document_metadata` behaviour is ported (`internal/service/document/metadata_lock.go`):
- the key is `doc_metadata_<doc_id>`, with a 60s lease and up to 30s of waiting;
- the lock fails open: a contended or unavailable lock is logged and the write proceeds;
- the held lock travels in the context, as the fork's `ContextVar` does;
- `SetDocumentMetadata` locks itself when the caller holds no lock, and refuses to replace an
  existing record without a renewed lease it still owns (`ErrMetadataLeaseLost`);
- the first insert of absent metadata needs no lease (the fork's ES branch, followed for the lab's
  engine);
- deleting keys and the replace path need the lease as well;
- delete-all (document deletion, explicit clear) holds the lock, so an in-flight merge cannot
  resurrect the record, but needs no lease and is never refused;
- `mergeDocMetadata`, `applyBuiltInMetadata`, `BatchUpdateDocumentMetadatas` and the replace path
  hold one lock across their read and write.

The Kvrocks `DistributedLock` gains `AcquireWithin` (bounded, cancellable, Kvrocks errors kept
separate from contention), `Renew` (a token-checked Lua `pexpire`) and `Owned`. `Acquire` is
unchanged for its existing callers. A rebase that removes a lock site, or turns the lease refusal
into a silent write, brings back lost updates.

- Anchors: `internal/service/document/metadata_lock.go`, `document_metadata.go`
  (`SetDocumentMetadata`, `DeleteDocumentMetadata`, `replaceDocumentMetadata`,
  `BatchUpdateDocumentMetadatas`), `internal/ingestion/service/doc_state.go` and
  `internal/engine/kvrocks/redis.go`.
- Pins: `internal/service/document/metadata_lock_test.go`; `internal/engine/kvrocks/lock_test.go`
  (miniredis); `lock_integration_test.go` (real lab Kvrocks, tag `integration`).
  Mutation-checked:
  - per-call lock identities (no serialisation) fail the concurrent-merge test;
  - an always-valid lease fails three refusal tests;
  - an always-required lease fails the fail-open insert test;
  - reading outside the lock in the ingestion merge or the batch update fails
    `TestDocStateUpdater_MetadataMergesHoldTheDocumentLock` or
    `TestBatchUpdateReadsAndWritesInsideTheLock`.

  `TestDocumentMetadataLockKeyMatchesFork` pins the key string.

## L7 — Upstream metadata merge and split follow the fork exactly (operator D1, 2026-10-03)

`utility.UpdateMetadataTo` ports the fork's `common.metadata_utils.update_metadata_to` branch by
branch:
- all-string lists are deduplicated and merged, and an empty one is skipped;
- structured lists and dicts are set only when their key is absent;
- str, bool, int, float and None scalars are kept, append into all-string list targets, leave
  structured targets alone, and otherwise replace;
- empty strings are values.

Upstream's string-only normalization dropped stored `_isCurrent`, `_version`, dicts and outlines on
every merge. `common.SplitCombinedMetadataValues` ports `_split_combined_values`, deduplicating by
Python `str()` identity (`common.PythonStr`). It runs once, in `SetDocumentMetadata`, as the fork
does in `update_document_metadata`. The duplicate split in `document_metadata.go` and the second
split in `doc_state.go` are removed.

When upstream changes either function, re-port it against the fork source. Never revert to
upstream's normalization.

Known limits come from Go's JSON decoding. JSON `1` and `1.0` both decode to float64, and dict key
order is lost. So `1.0` and `"1"` collapse, and dicts that differ only in key order dedupe, where
the fork keeps both. The fork's `json_repair` handling of string input is not ported, because no
Go caller passes a string.

- Anchors: `internal/utility/metadata.go`, `internal/common/metadata_utils.go`,
  `internal/common/python_str.go`, `internal/service/document/document_metadata.go`
  (`SetDocumentMetadata`) and `internal/ingestion/service/doc_state.go`.
- Pins: `internal/utility/metadata_test.go` (the fork's `test_update_metadata_to.py` transcribed,
  plus every branch) and `TestSplitCombinedMetadataValues`/`TestPythonStr`. They were
  mutation-checked: dropping structured lists, the bool/None scalars, or Python-str dedupe each
  fails a pin.

## L8 — Delimiter parent/child rows fail closed (operator D3, 2026-10-03)

Rows that carry `mom` or `mom_with_weight` come from a non-empty effective
`children_delimiter`. They are rejected at both boundaries with `delimiter_child`. The fork builds
their hidden parent rows after parsing, using `mother_chunk_id`, which is a different ID from
upstream `MaterializeParentChunks`. That construction is not ported. The operator does not use
delimiter parent/child, and fork grouping clears the delimiter for PDFs. This must not be
confused with the fork's enrichment GROUP parent/child, which has its own gate.

- Anchors: `vision_sidecar/canonical.py` (`serialize_result`) and
  `internal/visioncanonical/validate.go` (`delimiterChild`).
- Pins: `TestResultRejections` (`delimiter child`, `delimiter child unweighted`) and
  `test_result_carries_metadata_delta_and_rejects_delimiter_children`.

## L9 — The sidecar runs the fork worker's default chunking path (2026-10-03)

The fork worker's default `TE_RUN_MODE` "0" runs the refactored `ChunkService.build_chunks`, which
applies the dataset Element-grouping config (`chunk_builder.py:99`). The original
`task_executor.build_chunks` does not apply it. The sidecar must construct `TaskContext` and
`ChunkService` as `TaskManager.run_refactored_task` does, and stop at the chunk set. It binds its
metadata adapter on `chunk_builder.DocMetadataService`. If the fork changes its default run mode
or its entry point, follow it.

- Anchor: `vision_sidecar/canonical_bootstrap.py` (`load_chunk_service`).
- Pin (isolated container, manual):
  `python docs/develop/audits/go_applier_20261003/entrypoint_pin.py`. With grouping active it must
  succeed with no parent/child rows; without grouping it must fail with `delimiter_child`. The pin
  was mutation-checked against the original entry point.

## L10 — Docling is admitted with production-identical weights (2026-10-03)

`layout_recognize` "Docling" runs the fork's unchanged Docling parser, including OCR-language
detection and Tesseract OCR. The PDF outline reaches Go as the `document_metadata` delta.

Docling's layout and TableFormer weights are read offline from the lab Hugging Face cache
(`.runtime/vision/hf-cache`, mounted read-only at `/lab-hf`). They are pinned to the revisions in
production's cache:
- `docling-layout-heron` `main` → `8f39ad3c…`;
- `docling-models` `v2.3.0` → `fc0f2d45…`.

All 14 files are hash-identical to production's (see `go_applier_20261003/docling-weights.txt`).
If the fork's Docling version or its cached revisions change, re-provision and re-hash. Never
switch to a different revision silently.

`DOCLING_OUTPUT_DIR=/tmp/docling` replaces the fork default, which is the current directory and is
read-only here.

- Anchors: `vision_sidecar/canonical.py` (`LOCAL_LAYOUT_PARSERS`) and
  `canonical_bootstrap.py` (`isolate` environment, `/lab-hf`).
- Pins: the Docling case of `entrypoint_pin.py` (exact three-entry outline delta, Tesseract
  recorded) and `test_local_layout_parsers_admitted`.

## L11 — Every lab invariant serves full fork parity (operator goal, 2026-10-03)

Keep upstream Go code wherever it works, and implement every fork feature at 100%. Upstream text
RAG must keep working with the fork's enhancements ported into it. Examples:
- Docling multi-language;
- chat response streams pinned to their chat, so focus changes cannot lose them;
- gold-set evaluation;
- dataset-gap finding;
- symbol maps;
- all other fork features.

At this stage a feature lives on the fork (sidecar) side of the seam when necessary. It lives on
the upstream Go side when that is cheaper, but then it needs an invariant in this file. The
feature inventory comes from the fork's own invariant ledger (`vision_rag_rebase_prompt.md`) and
from its code, not from memory.

## L12 — Structural metadata is never a rendered document attribute (fork invariant 161, 2026-10-03)

`common.StructuralMetadataKeys` (`outline`) and `common.DocumentAttributes` port the fork's
`STRUCTURAL_METADATA_KEYS` and `document_attributes`. Upstream Go rendered every metadata key.
With outlines now stored, that would put thousands of outline entries into evidence and citation
cards; the fork saw 37k-token blocks from it.

`AttachDocMetaToChunks` strips structural keys before any field filter, as the fork's
`reference_metadata_utils` does, and attaches nothing when only structural keys remain.
`formatChunkEntry` renders attributes only, as the fork's `kb_prompt` does. Stored metadata is
untouched; readers that need the outline (section routing) read it directly.

- Anchors: `internal/common/metadata_utils.go`, `internal/service/metadata.go`
  (`AttachDocMetaToChunks`) and `internal/service/kb_prompt.go` (`formatChunkEntry`).
- Pins: `internal/service/structural_metadata_test.go`. Mutation-checked: removing the filter
  fails both tests.

## L13 — The index-mode seam runs the fork's own index path (2026-10-03)

The sidecar index mode (`vision_sidecar/canonical_index.py`) runs the fork's unchanged
`EmbeddingService.embed_chunks`, `QdrantConnection.create_idx` and `ChunkService.insert_chunks`.
Only side effects are adapted: the migration-state seams, document status, the task checkpoint,
image deletes, the model's `DB.connection_context` wrapper, and Langfuse. Never port
`_make_point`, `build_text_lexical_vector` or the `TextLexicalMigrator` to Go. If the fork changes
these files, re-vendor them; the trial below re-proves the seam.

- Anchors: `vision_sidecar/canonical_index.py` and `canonical_bootstrap.py`
  (`load_index_modules`, `allow_endpoint`, `BUDGETS`).
- Pins:
  - `vision_sidecar/test_canonical_index.py`: request validation, the endpoint allowlist through
    a real child process, embedding events and the result shape;
  - the isolated trial `docs/develop/audits/go_applier_20261003/index_trial.py` with
    `verify_index_readback.py`.

## L14 — Model egress is a single-destination raw TCP forwarder (operator decision, 2026-10-03)

`docker/compose.go-egress.yml` runs one static forwarder (`tools/golabegress`). It joins the
lab-only internal network `ragflow-go-lab_model-egress` and production's `rf_ragflow-network`,
and forwards one port to `jina-hf-runtime:8080`. No production container is modified. The
forwarder is a raw TCP pipe: the restriction is at the network level (one destination host and
port), not at the protocol level, so every HTTP path of that runtime is reachable through it.

The index sidecar joins only `ragflow-go-lab_index` and `model-egress`. Container-level probes
must show only `model-egress:18080` as reachable. Production IPs, host gateways and published
ports must all be blocked; see `egress-negative-probes.log`, 64 blocked. Repeat the probes after
any topology change, and stop the forwarder between runs.

## L15 — Go executes every fork index mutation through a validating gateway (2026-10-03)

`internal/ingestion/forkindex` is the only path from the index sidecar to Qdrant and SQL, so Go
remains the sole mutation applier for these documents. It replaces L4's `chunkIndexWriter` writer
for Qdrant-indexed fork documents; L4 still governs the canonical rows and metadata.

Admission rules:
- The exact Qdrant REST surface of `create_idx` and `insert`, plus the fork's rollback.
- Only the Go-derived ordinary collection.
- Every mutation body is parsed strictly before admission: case-sensitive keys, exact duplicate
  keys rejected everywhere, numbers kept as written. Case variants are rejected in every admitted
  envelope, through the exact key allowlists; open payload dictionaries keep their keys
  unchanged. The same bytes are then forwarded, so what Go validated is exactly what Qdrant reads.
- Collection create, PATCH, payload-index and named-vector bodies only with the exact keys and
  values the fork's `create_idx`/`ensure_schema` send:
  - create: one dense cosine vector of positive integer size, both sparse vectors with IDF
    on-disk params, and `on_disk_payload: true`;
  - PATCH: those sparse params only;
  - payload index: the `content_with_weight` text index (a fork tokenizer, lowercase, on-disk)
    or the keyword generation marker;
  - named vector: `text_lexical` with an IDF sparse config.
- Upserts in `{"points":[...]}` form only; point ids within the attempt's canonical ids, mapped
  through `qdrant.StorageID`; payload `id`/`kb_id`/`doc_id` equal to the attempt's.
- `available_int` as the fork produces it. On a disabled document, ordinary rows must carry 0;
  compiled rows, and every row of an enabled document, keep the row's own value, default 1.
- Deletes only of points this attempt wrote.
- Migration state only under the exact name `migration_state_name(collection)`, with the fork's
  source and data type and the collection named in the value.
- The checkpoint only for the attempt's task, and object deletes only for the attempt's objects.
- No mutation after cancellation.

Requests are forwarded byte for byte. The ids an admitted upsert may write are journalled before
it is forwarded, so a transport failure after Qdrant has committed is still compensated. The
journal only grows: a rollback delete never removes an id, because an upsert of the same id still
in flight may commit after the delete (deleting an absent point is a no-op). Every forwarded
mutation, compensation included, is reported to `OnForward`.

`Compensate` deletes the journalled points and restores the task checkpoint, including SQL NULL.
Migration state stays as the fork left it. Coordinator (`tools/golabforkindex`):
- It holds a per-collection Kvrocks lock (`forkindex_<collection>`, renewed) for the whole
  attempt. Renewal failures are tolerated until the lease could have expired. A real loss stops
  the attempt and compensates.
- On stop, the gateway refuses new mutations and waits for admitted ones (`Gateway.Stop`) before
  compensating. If they do not finish, the coordinator exits 4 and does not claim compensation.
- It admits fresh documents only: no points, and an empty task checkpoint. The document's
  chunk/token/duration counters are checked by Gate D, which owns the document table.
- Reruns wait for Gate D fencing.

- Anchors: `internal/ingestion/forkindex/{gateway,state,sql}.go` and `tools/golabforkindex`.
- Pins: `internal/ingestion/forkindex/*_test.go`. Mutation-checked: dropping the payload scope
  check, the rollback-delete journal check or the state-name check is each caught, and so is
  removing ids from the journal on a delete (`TestRollbackDeleteKeepsInFlightUpsertInJournal`).


## L16 — A new run takes its document's counts out of the knowledge base (Gate D1, 2026-10-04)

Upstream `PrepareValidatedRun` zeroed a document's `chunk_num`/`token_num` at the start of every
run without touching the knowledge-base aggregate. A run that applied its counts
(`ApplyDocCounts`) and then died before its ack was redelivered: the reset zeroed the document,
the replay applied the full counts again as a delta from 0, and the knowledge base counted the
document twice. `resetDocumentForRun` now locks the document row, zeroes its counters and
subtracts the previous counts from the knowledge base (clamped at zero, as `ApplyDocCounts`
clamps) in one transaction. It takes locks in the same order as `ApplyDocCounts`. The rerun path
(`clearDocumentAndKBCountersForRerun`) already zeroes the counts first, so nothing is subtracted
twice. This applies to every document, not only fork-profile ones.

- Anchor: `internal/service/ingestion_task_service.go` (`resetDocumentForRun`,
  `PrepareValidatedRun`).
- Pin: `TestPrepareValidatedRunTakesDocumentCountsOutOfKnowledgebase`. Mutation-checked: dropping
  the knowledge-base decrement fails it.
- On an upstream merge: if upstream changes `PrepareValidatedRun` or the document counter
  ownership, keep the reset and the aggregate decrement in one transaction.

## L17 — Qdrant is a registered DocEngine with an explicit per-method contract (Gate D0, 2026-10-04)

Operator decision: engine route C, split by operation. `doc_engine: qdrant` registers
`internal/engine/qdrant.DocEngine` (`NewDocEngine(client, fence)`). Upstream hunks:
- the `qdrant` case in `internal/engine/global.go`;
- the `qdrant` config section with the fork's keys and defaults (`host` qdrant, `http_port` 6333,
  `https`, `timeout` 10, `url` override; gRPC keys are not read);
- `DOC_ENGINE=qdrant` accepted in `server/config/environments.go`;
- the `GetAllConfigs` case in `server/config.go`.

Every DocEngine method is classified in `internal/engine/qdrant/COVERAGE.md`:
- **Native, in the fork's shapes:** deletes by document, id or dataset, scoped by `kb_id` and
  verified after the delete; the availability toggle; pagerank set and remove; `GetChunk`; the
  bounded filter-only `Search` the lifecycle needs; and the metadata store
  `ragflow_doc_meta_<tenant>` (one-dimensional `[0.0]` vector, payload `{id, kb_id, meta_fields}`).
- **Refused with `ErrUnsupported`:** content-bearing inserts and updates (sidecar plus gateway
  only); retrieval search (query seam, later gate); rename (Go tokens differ from the fork's);
  memory, skills, tenant `CreateChunkStore` and `RunSQL`.
- Any condition shape not listed is refused.
- `FilterDocIdsByMetaPushdown` returns nil, meaning "not pushed down".
- Existence checks return errors (the fork's `index_exist` swallows them).

Ordinary text writes honour the fork's lexical-migration fence. `forkindex.TextWriteFence` reads
the `system_settings` row `qdrant.text_lexical_migration.<collection>`. A row that is not
`complete`, a corrupt row and duplicate rows all fence the write. A read error is returned as
itself. A nil fence refuses text writes.

Recorded divergences:
- `DropChunkStore(kb)` deletes the dataset's points, where the fork's `delete_idx` does nothing.
- The chunk API's `{id: [...], doc_id}` delete is native, scoped to that document, as the fork's
  `delete` accepts it. Updates still refuse that shape.
- Dropping a whole tenant text collection (`DropChunkStore(index, "")`) is refused, because the
  fork maintains that collection's migration state. Admin user delete on qdrant therefore drops per
  dataset, as it does on Infinity. A user who owns memories is refused before any external data is
  removed, because memory is not supported on qdrant. Pins: `TestDeleteUserOnQdrantDropsPerDataset`
  and `TestDeleteUserOnQdrantRefusesMemoriesBeforeTouchingStorage`, both mutation-checked.
- `UpdateMetadata` deletes then inserts, exactly as the fork does.
- The fork's lexical-readiness check is not replicated; only the write fence is.

- Anchors: `internal/engine/qdrant/docengine.go`, `internal/engine/global.go`,
  `internal/ingestion/forkindex/fence.go`, `internal/server/config/doc_engine_config.go`.
- Pins:
  - `internal/engine/qdrant/docengine_test.go` (wire, 20 mutations caught);
  - `TestTextWriteFenceFollowsTheFork` (phase and duplicate mutations caught);
  - `TestQdrantConfigUsesTheForksKeys`;
  - the live `TestDocEngineQdrantLive` (integration tag).

## L18 — Fork profile and fork configuration live in fork-owned tables (Gate D0, 2026-10-04)

`fork_dataset_profile(kb_id, profile, parser_config)` and `fork_document_config(doc_id, kb_id,
parser_config)` are Go-only tables, registered in both `InitDB` model lists. They are kept apart
from the component-scoped `knowledgebase.parser_config`, which upstream rebuilds from the
pipeline DSL and would strip of fork keys. On the qdrant engine every new dataset gets the
`fork-python-v1` row in its create transaction. Other engines get none. No API changes a
profile. Dataset delete, document delete (`deleteDocRecordWithCounters`) and admin user delete
remove the rows.

- Anchors: `internal/entity/fork_profile.go`, `internal/dao/fork_profile.go`,
  `internal/service/dataset/crud.go` (create and delete), `internal/service/document/document_crud.go`,
  `internal/admin/user_delete.go`.
- Pins: `TestCreateDataset_QdrantEngineWritesForkProfile` (the mutation that always skips the
  profile is caught), `TestForkProfileDeleteScopes`.
