# Unit 7 P1 precheck (2026-11-17, read-only)

- `knowledgebase` rows, any status: 27; rows without a `fork_dataset_profile` row: 0. PASS.
- Every `kb_id` with points in the `ragflow_<tenant>` collections and their `_vision` collections belongs to a
  profiled dataset (Qdrant facet on `kb_id`, exact), with one exception: `ragflow_trial-tenant` holds 6 points of
  `kb_id` `trial-kb`. That is the known conformance leftover; no `knowledgebase` row exists for it. The collection
  holds exactly those 6 points.
- `kb_id`s with 0 points (stale facet values of deleted throwaway datasets) are ignored.
- The `ragflow_doc_meta_*` collections have no `kb_id` index, so they were not faceted. They hold document metadata,
  not chunks.
- Clearing `trial-kb` was refused by the permission system, so it waits on the operator. As a design precheck exception
  it stops the deploy until the operator decides.
- Before snapshot of every collection's point count and config hash: `snapshot_before.tsv`, 14 collections.
