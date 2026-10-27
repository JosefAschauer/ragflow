# Review r1 — revendor/r35 diff (spike/go-qdrant-rc1..revendor/r35)

TIER: complex. Reviewer: codex gpt-6-astra (pending) + in-model verification. Findings appended incrementally.

## Findings (incremental)

### In-model verification (written while Codex runs)

- V1 vendor bytes: all 25 changed vendor paths are byte-equal to `git -C ragflow_p1 show 9b5b74784:<path>`; every one of the 1,297 manifest entries hashes equal to the fork target blob (0 mismatches, 0 dirty); `source_head` = 9b5b74784. The 12 non-vendored delta paths are fork docs, the fork gate script, the legacy SDK and 7 web files (C9, deferred to 3b). CLEAN.
- V2 C1 frame literal: keys and value types match `vision_frame.page_frame` (v, image_id, scale, render, rotate, crop, pad) and pass `valid_frame` (crop inside 1224x1584). CLEAN.
- V3 C3 unrestricted cell: the fake writes `envelope(points)` and the pin compares to `envelope(points)` (same deterministic json.Marshal); bytes.Equal is a real comparison. Note: a UseNumber decode/re-encode would also yield equal bytes, so the cell proves "frame unchanged", not "relay verbatim" (wording only, not a defect).
- V4 C5: `_snap_regions_by_candidate` (search.py:1043-1046) calls `dataStore.search` with the same condition `{"id": ids, "available_int": 1}`, offset 0, limit len(ids), index names and kb_ids as `_fetch_text_chunks_by_ids` (S21, search.py:1070-1081); only the select-field list differs, and `checkScroll`/`readEnvelope` (shapes.go:209-217, 791-822) admit only `with_payload: true`, so the field list cannot reach the wire. Evidence claim holds.
- V5 C7: `gen_fork_settings_golden.py:389-391` records ParserConfig/CreateDatasetReq/UpdateDatasetReq as hashed pieces ("hashed, not run"); 0 case changes is consistent. No lab code outside vendor names `vision_patch_snap`/`vision_patch_percentile`.
- V6 C8: q1 golden diff = exactly 53 x `"vision_crop_v": null` + 53 x `"grounded_image_id": ""` + the source_head line. Evidence claim holds.
- V7 lab callers: `canonical_index.py` enters the vision writer through `executor.run_vision_sidecar` and patches only model lookups/cleanup (`install_vision_adapters`); no lab file outside vendor calls `_positions_bbox`, `_load_structural_region_vision_units`, `_derive_member_region_ids` (renamed in target) or `_render_vision_units`. The lab task dict carries `type` (canonical_plan.py:22,374), which `_frame_pages` requires. Only `test_canonical_index_vision.py` calls `render_pdf_pages_isolated` (old 3-tuple form still valid; the new cell uses the keyword form).

## Codex result (gpt-6-astra, profile default, exit 0)

Codex independently confirmed V1-V7 (provenance, frame literal checked against an actual `page_frame` result, C5/C7/C8 claims) and found no runtime defect. Raw output: session scratchpad `codex_r35.out` (not retained in the repo).

## Findings

| # | Severity | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|
| F1 | Low | docs/develop/go_migration_execution.md (no r35 checkpoint); docs/develop/production_bug_register.md:964-981, :1107-1109 (RC-28 / RC-32 lab-status lines still "re-vendor pending"); docs/develop/go_lab_rebase_prompt.md (no inv-207/208 invariant lines) | Plan step 7's records are not written in the range | Write them after gate 8; separate "vendored" from "deployed in the lab", B1/B2 backfills and the C9 form slice | VERIFIED (known, deferred by design) |
| F2 | Low (wording) | docs/develop/audits/vision_critical_path_20261018/revendor_r35.md §4, M3 row; internal/forkquery/gateway_test.go TestPageFrameReachesTheWorker "unrestricted: verbatim" | The byte-equal cell would also pass for a json.UseNumber decode/re-encode relay (sorted map keys), so it proves "frame unchanged", not "relayed verbatim" | Optional: reword, or give the fake a non-canonical key order / whitespace so only a verbatim relay matches | VERIFIED |

## Verdict

SHIP WITH FIXES: the code and vendor are correct; write the F1 records (after gate 8, which is the remaining acceptance gate and outside this review).
