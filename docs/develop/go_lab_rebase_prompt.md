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

## L3 — The sidecar fails closed on side effects

During canonical computation the sidecar denies SQL, network, object-store
reads, process creation and every unadmitted service method. It raises
`SideEffectDenied`, a `BaseException`, so the fork's `except Exception`
handlers cannot swallow the denial and silently lose a write.

- Anchors: `vision_sidecar/canonical.py`, `canonical_bootstrap.py`.
- Pins: `test_audit_denials_are_not_swallowed_by_exception_handlers`,
  `test_compute_cannot_swallow_subprocess_denial_after_import`,
  `test_real_subprocess_is_denied_before_creation_and_stdlib_probes_fallback`.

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

## Pending (Gate A, 2026-10-03): seam invariants this gate introduces

These entries become active in the commit that adds their pinning tests. Fill
in each pin's exact name when the code lands.

- **L4 — Fork rows join upstream at `chunkIndexWriter.Write`.** Fork rows reach
  `DocEngine.InsertChunks` through the existing writer and its
  `compensateFailedIndexWrite`. They never pass through
  `indexdoc.ProcessChunksForPipeline`, which requires `text`, overwrites
  `create_time`, regenerates ids and reprocesses positions. A rebase that
  routes them back through that function silently violates L2.
- **L5 — The PDF outline goes through upstream's metadata path.** The sidecar
  returns the fork's outline as a delta, `{"outline": [...]}`. Go applies it
  through the unchanged upstream `docStateUpdater` → `mergeDocMetadata`
  (`UpdateMetadataTo`, then `SplitCombinedMetadataValues`, then
  `SetDocumentMetadata`, then `DocEngine.UpdateMetadata`). If upstream changes
  either Go merge port, check it again against the fork's
  `update_metadata_to` / `_split_combined_values` for structured lists.
- **L6 — Metadata read-merge-write runs under the Kvrocks lock.** This is an
  operator decision (2026-10-03) to diverge from upstream, which takes no
  lock. `mergeDocMetadata` and `applyBuiltInMetadata` hold the Kvrocks
  `DistributedLock` with key `doc_metadata_<doc_id>`, as the fork's Redis lock
  does. Without it, concurrent writers lose updates. The pin is a test of two
  concurrent merges that fails when the lock is removed.
