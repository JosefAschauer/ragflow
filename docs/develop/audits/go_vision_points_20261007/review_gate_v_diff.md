# Gate V diff review (2026-10-07)

Reviewer: codex gpt-6.1-sol (profile: default)

Scope: `git --no-optional-locks diff 5a513d8e1..HEAD -- internal vision_sidecar docs/develop/go_lab_rebase_prompt.md docs/develop/audits/fork_defects_for_production.md`
(8022dd3b7, 07b0606da, 4aad78081, a1c224286, 9c9aa99f5; 9,690 patch lines). Codex ran `codex exec -s read-only`
(exit 0, tree unchanged: `git status --short` shows only the pre-existing `.codegraph/`, `.serena/`). Every
finding below was re-checked against the code and the vendored fork by the Claude reviewer; findings marked
"(Claude)" were found in that verification pass and were not in the Codex output. No tests were run (the
sidecar is live-mounted into the lab ingestor); no containers were touched.

## Findings

| # | Severity | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|
| 1 | High | internal/ingestion/forkindex/visionunits.go:38-52; visiongateway.go:289-298, 436 | Structural unit ids are admitted for every page of every block position, not only pages in (FromPage, ToPage], and a structural point is not bound to its page or its chunk: `checkVisionPoint` binds id to page only for page units (`g.units.pages[unit] != 0`), and `source_chunk_ids_kwd` is only checked to be a subset of the attempt's chunks. The fork drops structural pages outside the rendered range (vendor `rag/svr/task_executor.py:787-789`, `page_image_map.get(page_num) is None -> continue`). Scenario: a canonical chunk of range (0,2] whose source block has a position on page 7; the sidecar may PUT `/objects/put?key=<structural id for page 7>` and upsert that unit with a forged `page_num_int=[1]` and `source_chunk_ids_kwd=[<another chunk of the range>]`. All checks pass. Writes stay inside this document and dataset (ids include the doc id and this range's chunk id), so the effect is points/objects the fork never creates, but it contradicts L26 ("ids Go computed for the range"). The golden fixture cannot catch it: `gen_unit_ids.py` `expected()` mirrors the same unbounded page loop. | Make `structural` a map id -> {chunkID, blockID, page}, filter `block.pages` to (FromPage, ToPage] in `classifyVisionUnits`; in `checkVisionPoint` require for a structural unit `page_num_int == [page]`, `source_chunk_ids_kwd == [chunkID]` and `vision_region_chunk_id_kwd == chunkID+"::"+blockID+"::"+page` (fork line 824). Add the range filter to `gen_unit_ids.py` and refusal pins for the put and the upsert (out-of-range page, foreign source chunk, page mismatch). | VERIFIED |
| 2 | Medium | internal/service/document/document_dataset_update.go:63-66, 97-102; document_parse.go:594-608 | After a failed vision availability update the SQL status (and text availability) stay changed, so a retry of the same request hits the equal-status early return and reports success while the vision points keep the old `available_int`. The recorded deviation (slice4b note 3, L27) reports the failure but leaves no repair path, which defeats its own rationale. The fork has the same early return (vendor `api/apps/restful_apis/document_api.py:2184-2186`) and swallows the error, so this is fork-shared, not a regression; the Go batch path is also internally inconsistent: it reverts the status on a text-store failure (:71-90) but not on a vision failure. On the vision-failure `continue` the knowledge-compile status event (`publishKnowledgeCompileStatusChange`) is also skipped although the status changed. | Revert the SQL status (and the text availability) on a vision failure exactly as the text-failure branch does, so a retry repairs it; or reconcile vision on equal-status requests for fork-profile datasets. Change `TestDocumentStatusToggleReportsVisionFailure` (it currently pins "status 0 kept", :146-149) and add a retry-after-recovery step; add a test for `updateDocumentStatusOnly` (slice4b notes: no direct test). Record the fork side in fork_defects_for_production.md. | VERIFIED |
| 3 | Medium | internal/admin/user_delete.go:331-346 vs 355-367 | Admin user delete calls `forkrun.DropDatasetVision` only for datasets in the user's owned tenant. Datasets the user created in another tenant (`dataset.TenantID != data.ownedTenantID`, loop at :355) get their text chunks deleted, their documents purged and (at :757) their fork profile removed, but their per-dataset vision collection and dataset-scoped legacy vision points survive. Per-document purge removes the points, so the leak is the (empty) collection plus legacy points without doc rows; it contradicts L27 ("admin user delete drop each fork-profile dataset's own vision collection"). | Call `DropDatasetVision(ctx, docEngine, dataset.TenantID, dataset.ID)` in the non-owned loop (profiles are deleted later at :757, so the `hasForkProfile` gate still passes). Extend `TestDeleteUserDropsOwnedDatasetVision` with a fork-profile dataset in another tenant. | VERIFIED |
| 4 | Low (Claude) | docs/develop/audits/go_vision_points_20261007/slice4b_notes.md:38; docs/develop/go_lab_rebase_prompt.md L27 | The note says the toggle runs outside the `ChunkNum > 0` guard "as the fork". The fork's batch path calls `update_vision_doc_availability` inside `if chunk_num > 0` (vendor `document_api.py:2192-2222`); only the single-document path is unconditional (`document_api_service.py:208`). Go is a harmless superset, but for a 0-chunk document a Qdrant outage now fails a toggle the fork completes. | Correct the note (and keep the superset as a recorded deviation, or move the batch call inside the guard to match the fork). | VERIFIED |
| 5 | Low (Claude) | docs/develop/audits/go_vision_points_20261007/slice4b_notes.md:45-47 | Deviation 6 says admin user delete leaves per-dataset vision collections ("Report, not fixed"), but 9c9aa99f5 adds the owned-tenant drop (user_delete.go:338-346) and L27 claims it. The note is stale; the remaining gap is finding 3. | Update the note to point at finding 3. | VERIFIED |
| 6 | Low (Claude) | internal/service/dataset/crud_vision_delete_test.go:66-85 | `TestDeleteDatasetDropsVisionData` claims "its legacy points removed" but counts legacy `points/scroll` calls; the fake returns no points, so no legacy delete is ever issued and a mutant that drops the delete in `DeleteLegacyDatasetPoints` survives this pin (it is caught only by the qdrant-package pin `TestDeleteLegacyDatasetPointsKeepsTheSharedCollectionAndOtherDatasets`). Same shape in `TestDeleteUserDropsOwnedDatasetVision`. | Return one legacy point from the first scroll and assert a `points/delete` on `ragflow_tenant-1_vision` with a `kb_id` filter. | VERIFIED |

### Blocks live acceptance (open gate, not a defect in this diff)

- A (Codex #4, reclassified): the acceptance-3 oracle (plan v3.1 R3-2/R3-3: unadapted fork recording against
  throwaway MySQL/Redis/Qdrant/MinIO, then a `manual` Go replay through `indexRange`) does not exist yet.
  `internal/ingestion/forkrun/record_manual_test.go` still refuses vision model resolution ("the recording runs
  no vision step") and its `Index` returns synthetic accounting. slice4a_notes "Not verified here" assigns
  acceptance 2-6 to later slices, so this is planned work; it must exist before the O2 range (pages 97-108,
  Docling), the DeepDOC range and the `vision_search_stages = 3` case (R3-5) can be judged.
- B (Claude): finding 1 should be fixed before the first live vision range, because the oracle comparison
  (acceptance 3: "unit id sets equal") assumes the gateway's admitted set is the range's.

## Verified clean

- Collection scoping: only `Collection + "_" + KBID + "_vision"` is admitted as the vision collection
  (visiongateway.go:55, gateway.go serveQdrant switch); the legacy collection and other datasets' collections are
  refused; vision mutations other than create / sparse patch / upsert / delete are refused (`visionCheck == nil`).
- Points: storage id must map to a unit id equal to `payload.id` (visiongateway.go:263); `kb_id`/`doc_id` equal the
  attempt's; `available_int` exactly 1 (fork stamps 1 on every unit, task_executor.py:821/862; F-V-1 recorded);
  page in range; region units must carry the chunk's own `img_id` and `display_img_id` (fork :864-866, :1470);
  page/structural `img_id` must be `<kb>-<unit>` of an object this attempt put; at most 4 points per upsert
  (`_iter_vision_insert_batches` max_points=4, :869).
- Deletes: `checkDelete` keys the journal by (collection, storage id) (gateway.go journalKey), so the sidecar can
  delete only what this attempt journalled in that collection.
- Compensation: deletes journalled ids per collection and every object in `putJournal`; for a text-only attempt
  `VisionCollection == ""` is skipped and `putJournal` is empty, so the `remove == nil` error cannot fire
  (state.go `Compensate`). The canonical rollback set is deliberately left to the purge.
- Objects: `/objects/put` requires bucket = kb_id, key = page or structural unit id, JPEG magic, <= 32 MiB,
  `beginMutation` (refused after cancel); journalled before the put; the runner inventories with
  `OnConflict DoNothing` before storing (runner.go `visionAttempt`, store.go:62). `/objects/get` serves only
  `ObjectKeys`. Python `Storage.put` returns `True` because `image2id` fails closed on None
  (vendor `rag/utils/base64_image.py:118-131`); `tenant_id` arrives through `partial(..., tenant_id=...)`
  (task_executor.py:1464).
- Settings record: `visionSettingsGate` runs under the tenant lock before each vision create and upsert;
  absent collection -> record (replacing a stale record); present -> compare key by key; present without record ->
  `ErrVisionSettingsUnrecorded`. Readers/writers of the column are serialized by the tenant lock; dataset delete
  holds the guard (all run leases), so no TOCTOU with a concurrent run was found.
- Lease order in `ProcessSidecar.Index`: run lease (caller) -> `fork_vision_runtime` -> tenant lock, one context
  chain (`runCtx` -> `held`), released in reverse by defer order; a busy vision lease returns
  `ErrVisionRuntimeBusy` before any lock or gateway. No deadlock: text-only ranges take only the tenant lock.
- Caps: `maxIndexRequest` = 178,956,972 + 67,108,864 + 8,388,608 = 254,454,444 = Python `INDEX_MAX_INPUT`;
  `main()` reads up to the larger cap and canonical/plan modes still enforce `MAX_INPUT` (canonical.py:91-92,
  canonical_plan.py:37).
- Fidelity: `vision_decision` uses the fork's `_effective_vision_parser_config`, `is_vision_enabled` and
  `_supports_vision_sidecar_indexing` (task_handler.py:1027-1033) and refuses a disagreement before any work;
  `run_vision_sidecar` is called with the same `chunks`, `ctx.raw_task`, `ctx.progress_cb`, `inserted_text_chunks=True`
  as task_handler.py:1041-1050, with the same `except Exception: progress_cb(-1); raise`. `has_canceled` stays the
  bootstrap's `False` stub, so cancellation surfaces as a gateway 409 -> fork `Exception` branch -> no-op cleanup
  adapter -> Go purge. `DOC_ENGINE_QDRANT` is set only around the vision call (`vision_engine`); the text index
  path in task_executor_refactor does not read it, and `QDRANT.sparse_model` must be empty.
- Model resolver mirrors `get_model_config_from_provider_instance` (vendor
  `api/db/joint_services/tenant_model_service.py:466-599`): right-anchored split, bitmask `model_type & 128 > 0`
  (Go DAO tenant_model.go:143), default-instance fallback, status inactive/unsupported refusals, model extra over
  instance extra for `profile` and `runtime_model_name`, `max_tokens` fallback 8192 (catalog source deviation 8
  recorded). `is_tools` is not carried (not read by the vision bundle). No `id`, so `increase_usage_by_id` is never
  reached (llm_service.py:227-230) and is denied anyway.
- Spawn inventory: `multiprocessing.util.spawnv_passfds` is the call used by `popen_spawn_posix`; recorded before
  delegation (canonical_bootstrap.py).
- Purge order matches L27: chunk and vision images (read before points go), text rows, vision points (verified by
  re-scroll), metadata, ledger last. Status toggle writes payload only with `wait=true` on both collections.
- All pin names cited in L25-L27 resolve to existing Go/Python test functions.

## Tests touched

Go: forkindex `visionunits_test.go`, `visiongateway_test.go` (+ testdata), forkrun `vision_test.go`,
`purge_test.go`, `runner_test.go`, `record_manual_test.go`, ingestion/service `fork_redelivery_test.go`,
visioncanonical `index_test.go`, `plan_test.go`, dao `fork_profile_test.go`, engine/qdrant
`vision_lifecycle_test.go`, service/dataset `crud_vision_delete_test.go`, service/document
`document_vision_status_test.go`, admin `user_delete_test.go`. Python: `test_canonical_index_vision.py`,
`test_canonical_plan.py`, `test_canonical_index.py`. Weak or wrong pins: finding 1 (fixture shares the
defect), finding 2 (pins the non-revert), finding 6 (scroll counted as delete).

## Verdict

SHIP WITH FIXES. Finding 1 blocks any live vision range: it is the one place the gateway admits writes outside
L26's "ids Go computed for the range". Fix findings 2 and 3 before the lifecycle acceptance (5). The oracle
harness (A) is planned work for the acceptance slices, not a reason to revert this diff. (Codex's own verdict was
DO NOT SHIP, partly because of A; after verification, A is an open gate and findings 2-3 are lifecycle gaps with
small fixes.)
