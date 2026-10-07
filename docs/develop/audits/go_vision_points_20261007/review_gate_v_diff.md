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

## Round 2 (fixes, 0632cb6eb)

Reviewer: codex gpt-6.1-sol (profile: default)

Scope: `git --no-optional-locks show 0632cb6eb` (1,320 patch lines; fixer log `review_fixes_notes.md`). Codex ran
`codex exec -s read-only` (exit 0; `git status --short` afterwards shows only the pre-existing untracked
`.codegraph/`, `.serena/`, `docker/compose.gate-v-oracle.yml`, `vision_sidecar/harness/`). Every Codex claim was
re-checked against the Go code and the vendored fork; items marked "(Claude)" come from that pass. No tests were
run, no containers touched.

### Round 1 findings

| # | Status | Grounds |
|---|---|---|
| 1 | RESOLVED | `visionunits.go:60` keeps only block pages in `(FromPage, ToPage]` (fork `task_executor.py:788-789`, `page_image_map` holds only rendered pages, :1227); `structuralUnit{chunkID, blockID, page}` per id; `checkStructuralUnit` (`visiongateway.go:332`) requires `page_num_int == [page]`, `source_chunk_ids_kwd == [chunk]`, `vision_region_chunk_id_kwd == chunk::block::page` (fork :813, :824-825). `/objects/put` uses the same filtered set. Fixture generator filters the same way. |
| 2 | RESOLVED for the reviewed scenario; residuals R2-1, R2-2 | Batch (`document_dataset_update.go:102`) and single path (`document_parse.go:615`) revert the SQL status and re-write the previous text and vision availability, so a retry after recovery re-applies every store (pinned by `TestDocumentStatusToggleRetryAfterVisionRecovery`). F-V-2 recorded. The revert itself can fail and is only logged (R2-1). |
| 3 | RESOLVED | `user_delete.go:360` drops the vision of non-owned datasets with `dataset.TenantID`, before `ChunkStoreExists` (correct: the collection can exist without a text store), and before profile removal, so the `hasForkProfile` gate passes and an error aborts with the profile still present (retryable). |
| 4 | RESOLVED | Batch vision call now inside `if doc.ChunkNum > 0` (fork `document_api.py:2192-2222`); single path unconditional (fork `document_api_service.py:208`). Notes and L27 corrected. |
| 5 | RESOLVED | `slice4b_notes.md` item 6 rewritten. |
| 6 | RESOLVED | Both delete pins serve one legacy point and assert a `points/delete` on the legacy collection with the `kb_id` filter and the scrolled id. |

### New findings

| # | Severity | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|
| R2-1 | Medium | internal/service/document/document_dataset_update.go:127-149 | `revertStatusToggle` runs on the request context (`c.Request.Context()`, handler/document.go:569 batch, :1845 single) and only logs its own failures. When the toggle failed *because* the context was cancelled (client disconnect, proxy timeout), `DocumentDAO.UpdateByID` (`db.WithContext(ctx)`, dao/document.go:86) fails too: the SQL status stays at the new value, the vision points keep the old availability, and the retry meets the equal-status early return (:63) and reports success: the F-V-2 state the fix set out to remove. Same for any other failed revert (DB down). The batch text-failure branch (:79, :86) has the same pre-existing shape. | Run the revert on `context.WithTimeout(context.WithoutCancel(ctx), <bounded>)`; on a failed SQL restore, return that fact in the per-document error instead of only a warning. Pin with a cancelled-context case. | VERIFIED |
| R2-2 | Low | internal/service/document/document_dataset_update.go:127-149, document_parse.go:592-622 | The revert writes the remembered previous status unconditionally, and neither toggle path serializes per document. A (disable, previous 1) writes SQL 0; B (disable) reads 0, returns success via the equal-status shortcut; A's vision update fails and restores SQL, text and vision to 1. B's reported disable is undone. Under an outage, two opposite toggles that both fail can also end with SQL and vision availability disagreeing. Fork-shared race (no lock there either) and the same shape as the pre-existing batch text-failure revert. | Make the SQL restore conditional (`WHERE id = ? AND status = <new status>`) so it cannot overwrite a status another request has set since; full protection of the store writes needs a per-document toggle lock. Record as a known limit in L27 otherwise. | VERIFIED |
| R2-3 | Low | internal/service/document/document_parse.go:606-609 | Behaviour change outside the fork seam: the single-document text-store failure now reverts the SQL status for every dataset (no fork-profile gate), with `storesWritten=false`, although `updateDocumentChunkAvailability` (wiki_refresh.go:48-57) writes 1,000-id batches sequentially and may have changed earlier batches. Codex graded this Medium; after verification it is not a regression: before, the SQL status stayed changed and the retry of the same request was a no-op; now the retry re-applies every chunk. What remains is that an opposite toggle (the one SQL now shows as a no-op) does not repair partially written chunks, which is pre-existing in the batch path. The change matches the upstream batch path's existing revert but is recorded only in slice4b_notes item 3, not in L27's recorded deviation. | Add the single-path text-failure revert to L27 (it touches non-fork datasets and a rebase can drop it); optionally pass `storesWritten=true` there so the earlier batches are restored as well. | VERIFIED |
| R2-4 | Low (Claude) | internal/service/document/document_dataset_update.go:79, :86 vs :102 | Two revert mechanisms in one function: the text-failure branches keep their bare `_ = UpdateByID(...)` while the vision branch uses `revertStatusToggle`. AGENTS.md "one path"; it also means the R2-1 fix would land in only one of them. | Call `revertStatusToggle(..., false)` in the text-failure and nil-engine branches. | VERIFIED |
| R2-5 | Low (Claude) | internal/service/document/document_vision_status_test.go:223-263 | Pin gaps. (a) `TestUpdateDocumentStatusOnly` retries with the same in-memory `doc` (still `Status "1"` from the first read), so its retry half passes whether or not the SQL status was restored; M10 is caught only by the `documentStatus == "1"` assertion. The real caller re-reads the document per request. (b) The vision restore inside `revertStatusToggle` is unobservable with the all-or-nothing fake (failing writes are not recorded), so a mutant that drops it survives; it only matters for a partial failure (per-dataset collection written, legacy collection failed). (c) No pin for a failed revert or a cancelled context (R2-1). | (a) Re-read `doc` from the DB before the retry. (b) Let the fake fail only the legacy collection and assert the per-dataset collection gets the restore write. (c) Add with the R2-1 fix. | VERIFIED |

### New behaviour scrutinised

- Region page (`gateway.go:699-759`, `visiongateway.go:356`). Exact port for admissible pages. Fork:
  `page_num = pages[0] if pages else positions[0][0]` with `pages = _chunk_pages(chunk)`,
  `positions = _region_position_int(chunk)` (task_executor.py:565-584, 587-600, 844-846). Go matches each branch:
  list (skip `None`, `int()` of int/float/bool/str, a non-convertible item raises in the fork, so the whole vision run
  fails, and Go returns 0 and refuses: same outcome), `None`/absent (positions loop with `pos` non-empty, `int(pos[0])`
  errors skipped), scalar (`int(value)`, errors -> `[]`), then the first position with five convertible ints. The
  `TestChunkFromRow` table covers list, scalar, string item, `null` item, `null` with positions, short first position,
  empty list, malformed item, dict, absent. Which chunks get a region unit at all: unique id, non-empty `img_id`, not a
  native-provenance prose preview, at least one valid 5-int position (`_region_chunk_candidates`, :602-622), not a chunk
  that produced a structural unit, image readable. Every fork candidate therefore has a computable page, so
  `RegionPage == 0` refuses nothing the fork would write except page 0/negative/huge values, which the pre-existing
  `visionPage` range check already refused. The fork's chunks are `copy.deepcopy(request["chunks"])` (canonical_index.py:482),
  the same `canonical.Chunks` Go reads (runner.go:352/355); the text insert and embedding do not rewrite
  `page_num_int`/`position_int` (only raptor/graph summaries set `[100000000]`, not canonical rows).
- Pre-existing live risk (not introduced here, watch in the oracle run): region units are not range-filtered by the
  fork (no `page_image_map` check in `_load_region_vision_units`); a canonical chunk of the range whose first page lies
  outside `(FromPage, ToPage]` would be written by the fork and refused by Go's `visionPage`.
- Structural units. `parseChunkSourceBlocks` uses the raw `enumerate` index for `block-{idx}` (non-dict and empty blocks
  still advance it), the decimal string of `int(pos[0])` as the page key (equal to the fork's f-string), and one id per
  distinct page of a multi-page block. Duplicate block ids on the same chunk and page (different bboxes) give the fork
  two crops with one unit id (the later upsert wins); Go keeps one map entry with identical `{chunk, block, page}`, so
  both pass the binding checks: no new refusal. The `_is_visual_block`/bbox/crop filters stay out (admission superset).
- `revertStatusToggle`: R2-1, R2-2, R2-4. A `NULL` previous status is written back as `NULL` and the availability
  defaults to 1. Non-fork datasets: the vision calls no-op (`hasForkProfile` false), so the only behaviour change is
  R2-3. No compile-status event on a failed toggle, consistent with the text-failure branch.
- User delete placement: correct (finding 3 row).
- Pins: the structural/region refusal cases, `TestClassifyVisionUnitsFiltersStructuralPagesToTheRange`, the out-of-range
  object put and the delete pins are real (the fixer's mutation table M1-M5, M11-M15 is consistent with the assertions).
  `TestVisionUnitsAreWhatGoComputed` compares the gateway with `expectedVisionUnits`, which calls the same
  `classifyVisionUnits` (visionunits.go:72-73): a wiring pin, not a correctness pin. `gen_unit_ids.py` runs the fork's
  block parser but hand-copies the unit loop and the new range filter, so the fixture is an independent check of
  hashing and parsing, not of range semantics; acceptance 3 (oracle) remains the real check. Toggle pins: R2-5.

### Verdict

SHIP WITH FIXES. Findings 1, 3-6 are resolved and finding 1 no longer blocks a live vision range. Fix R2-1 (revert on a
non-cancellable bounded context, together with R2-4 so both revert sites share it) before lifecycle acceptance (5);
R2-2, R2-3 and R2-5 are small follow-ups (conditional restore or recorded limit, L27 wording, pins). Codex's verdict was
also SHIP WITH FIXES (finding 2 PARTIAL); its partial-text-write finding is downgraded to Low (R2-3) because the change
gains a repair path rather than losing one.
