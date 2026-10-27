# Lab re-vendor r35 (fork inv-207 + inv-208): enumeration

Status: 2026-10-27, v2, implemented and deployed (`revendor_r35.md`; its §3 corrects C5, C7, C8 and the inv-207 pin file). Review r1 (`review_revendor_r35_enum_r1.md`, codex gpt-6-astra, "ready after fixes", F1-F6) applied; each finding checked against the code by the main agent. No code changed. Decision D23 (`decisions.md`): r35 runs before the 3b slices.
Target: fork `9b5b74784ebd67120e334e28a7da811f63ff8c49` (committed tree only; the fork working tree is dirty:
`AGENTS.md`, untracked scripts and docs, none of them in the vendor). Base: vendor `source_head`
`88c02dfb0658ed8774b870ff51773c88b20b24df`.

## 1. Hard facts (measured 2026-10-27, read-only)

- **Production runs the target.** inv-207 (`1324e323c`) and inv-208 (`8bf3c9621`) were deployed in production at
  2026-10-27 13:31 UTC (`9b5b74784`, register `5871fd534`). Patch grounding is off on 22 production dialogs, so
  inv-207 is inert there. The handover line "inv-208 committed, not deployed" is stale.
- **Clean starting point.** Manifest: 1,289 files, `source_head` = base, **0 `lab_change` records**. All 17 modified
  vendored paths in the delta are byte-equal to the base blob. So `vendor_tool.py update --commit <target>` with
  `--path` for the 25 allowlisted delta paths needs no `--allow-lab-change`. No hunk is re-applied, and
  `test_vendor.py` `LAB_CHANGES` stays empty.
- **Delta (`git diff --name-status base target`): 37 paths.**
  - 17 modified, vendored (9 runtime, 8 tests): `dialog_service.py`, `vision_pipeline.py`, `validation_utils.py`, `deepdoc/parser/landscape.py`,
    `rag/nlp/search.py`, `rag/svr/task_executor.py`, `task_executor_refactor/artifact_enrichment.py`,
    `rag/utils/pdf_render_isolated.py`, `rag/utils/vision_rag.py`, 8 tests (`test_dialog_service_prompt_sanitization`,
    `test_grounding_table_glue`, `test_group_grounder_specs`, `test_mixed_evidence_grounding`,
    `test_page_grounding_inv206`, `test_artifact_enrichment`, `test_structural_vision_ocr`, `test_task_executor`).
  - 8 added, allowlisted (`vendor_tool.safe_name`: `.py` under `rag/` or `test/unit_test/<root>/`):
    `rag/utils/vision_frame.py`, `rag/utils/page_orientation.py`, pins `test_grounded_crop_inv207.py`,
    `test_grounded_image_id_inv207.py`, `test_vision_frame_reader_inv208.py`, `test_vision_frame_search_inv208.py`,
    `test_vision_frame_writer_inv208.py`, `test_vision_frame_inv208.py`.
  - 12 not allowlisted: 3 fork docs, `scripts/verify_vision_rebase.sh` (fork gate), `sdk/python/.../dataset.py`
    (legacy Python SDK, which `AGENTS.md` removes; no port), and 7 `web/` files (the dataset form and its tests, `use-knowledge-request.test.ts` included: C9).
- **Imports.** The new and changed runtime files import only roots the closure already has (`math`, `numpy`, `PIL`,
  `pdfplumber`, `pdfminer`, `pypdf`, `concurrent.futures`, `multiprocessing`) and the two new local modules.
  `naive._dispatch_pdf_parser` (called by `task_executor._vision_frame_parser`) is at
  `vendor/rag/app/naive.py:184`. Expected closure: still 2 missing local imports (re-measured after `update`).
- **Same parser frame as production.** Lab plan mode admits only `naive`/`general` PDF with DeepDOC/Docling
  (`canonical_plan.py:371-377`), and the copied fork parser computes the positions. inv-208's frame gate
  (`FRAME_PARSERS = {deepdoc, docling}`) therefore applies to the lab as it does to production.

## 2. Impact checked (method)

Read the fork diff hunk by hunk. Then, for each new datastore call, new payload key and changed signature, read the
Go gateway that admits it: `internal/forkquery` (`gateway.go` `serveNeighbours`, `shapes.go` leaves) for query-time
reads, and `internal/ingestion/forkindex` (`gateway.go` `routes`, `visiongateway.go` `checkVisionPoint`,
`serveObjectPut`, `visionunits.go` `classifyVisionUnits`) for ingest-time writes. Also grepped the sidecar outside
`vendor/` for callers of the changed functions (`canonical_index.py`, `canonical_plan.py`, `canonical_query.py`,
`test_canonical_index_vision.py`, `harness/gen_fork_settings_golden.py`, `test_vendor.py`). The implementation round
repeats this with CodeGraph impact and Serena for every Go symbol it changes.

## 3. Runtime couplings: what the target sends and what the lab admits

| # | Fork change (target) | Lab path | Verdict |
|---|---|---|---|
| C1 | Writer: page points carry `vision_frame` (dict); structural crops carry `vision_crop_v` (int); crops only on frame pages, at the right scale (`task_executor.py` `_attach_page_frame`, `_load_structural_region_vision_units`) | Ingest `/index` vision upsert: `checkVisionPoint` (`visiongateway.go:261-325`) checks id/unit/kb/doc/availability/page/vectors/sources/scope/img_id and has **no payload-key allowlist**. The unit set is an admission superset (`visionunits.go:39-44`), so a skipped structural crop admits. Unit-id expressions are unchanged. Objects: JPEG magic, ≤ 32 MiB (`MaxObjectBytes`) | **No Go change.** Pin: one offline gateway cell with a page point carrying `vision_frame` and a structural point carrying `vision_crop_v` (admitted) |
| C2 | Render child returns per-page geometry (`render_pdf_pages_isolated(..., with_geometry=True)`, new spawn target `_render_with_geometry`) | The signature stays backward compatible (keyword-only, default off); `test_canonical_index_vision.py:948` calls the old form. Children run under the container bounds, and process creation is recorded, not denied (`CANONICAL.md:37`) | **No change to the call sites.** The writer now always renders with `with_geometry=True`: a new child (`_render_with_geometry`, `_page_geometry`) that imports pdfminer and `page_orientation` and renders upright uncropped portrait pages a second time at 216 dpi (review F6). New offline cell in `test_canonical_index_vision.py` next to `:948`: `with_geometry=True` under `isolate()` returns 4 elements and a geometry record per page. Gate 8 observes it live: the frame log lines, a `vision_frame` on the stored page points |
| C3 | Query: `_fetch_page_frames` reads canonical page points by id through `get_points_payloads` (`vision_pipeline.py`, called from `async_chat` when `prefer_source_chunk_crops`) | The same body as S25 (`{ids, with_payload: true, with_vector: false}` on `<tenant>_vision`), served by `serveNeighbours` (`forkquery/gateway.go:364-421`): points outside the delegation refuse, other documents are removed under a doc restriction, and the payload passes whole | **No Go change** (review r1 checked: `checkNeighbourFetch` admits the body, `shapes.go:932-956`; the delegation registers exactly the tenant × dataset names plus the legacy collection `_vision_collection_names` sends, `registry.go:240-248`). **Frequency changes:** `prefer_source_chunk_crops` is true for every non-catalog answer mode (target `vision_pipeline.py:2209-2224`), so nearly every multimodal TCM turn now sends, per named collection, `GET /exists` + this by-id read, where until now only group hydration and visual-graph neighbours did (review F3). Gate 8's stub TCM turns assert the new `vision_neighbours` admissions and 0 `neighbour_scope` refusals. Pins: §4 shape table |
| C4 | Query: `_ground_page_candidates` sets `grounded_image_id`; `_build_ranked_chunk` carries `vision_crop_v` / `grounded_image_id` (`search.py`) | In-process sidecar fields; no new request | **No change**. inv-207 is inert on lab TCM turns (no patch grounding on TCM by design, handover hard facts) |
| C5 | Query, only with `vision_patch_snap` on: `_snap_regions_by_candidate` sends `search(fields, [], {"id": ids, "available_int": 1}, …, kb_ids)` on the text index | Likely the S21 hydration leaf (`anyRequired: id, kb_id`, `availableInt`; `shapes.go:250-251`), not yet proven | **Admitted today, no port** (review r1, read from code): the call becomes `POST /collections/ragflow_<tenant>/points/scroll` `{filter: {must: [id any, kb_id any], must_not: [available_int lt 1]}, limit: 256, with_payload: true, with_vector: false}` (`DEFAULT_SCROLL_BATCH_SIZE` 256 = `scrollLimit`, `shapes.go:20`); `checkScroll` routes an id-keyed filter to `hydrationLeaf` (`shapes.go:251, 821-822`). Step 2 still replays that exact body as a pin. Reached only for a framed candidate with the knob on; no lab dataset sets it |
| C6 | Ingest: `build_and_index_vision_groups` checks mint existence with `get_points_payloads` (`artifact_enrichment.py`) | `artifact_enrichment` is refused in lab plan mode (`canonical_plan.py:400-401`); the ingest gateway has no by-id read route (`forkindex/gateway.go:487-503`) | **Not reachable** in the lab (pre-existing refusal, unchanged). Record only |
| C7 | Settings: `vision_patch_snap: bool = False` in the fork's dataset validator (`validation_utils.py`); `vision_rag.vision_patch_snap` | Go settings are pinned by `vision_sidecar/testdata/fork_settings_golden.json` + corpus (`internal/forksettings/golden_test.go`). Go has no typed list for the inv-206 knobs (`vision_patch_percentile`, `vision_iou_threshold` appear only in the corpus and golden) | **Regenerate corpus + golden** in the lab image (`--network none`; r34 S8 procedure). Expected Go test edits (review F2): the generator hashes the whole `ParserConfig` class as one piece (`gen_fork_settings_golden.py:389-391`), so `portedPieces["ParserConfig (validation, F-b)"]` (`golden_test.go:37`, `ed41e74d…`) moves to the new hash after the Go side is checked to need no port (the validator worker imports the module whole, `canonical_validate.py:229-246`); created-dataset outputs gain `vision_patch_snap: false` (as 89 outputs already carry `vision_patch_percentile`). `TestGoldenCases` and `TestGoldenPiecesMatchThePorts` must pass. Any Go cell that fails beyond this is ported in r35 |
| C8 | Retrieval output: `search.py` adds two fields to the vision field selection (`vision_frame`, `vision_crop_v`) | `testdata/q1_retrieval_goldens.json` (Go golden runner) | **Regenerate** (r34 S8). Expected: no case changes, because no lab point carries the fields before a re-ingest. Any changed case is explained in the evidence |
| C9 | Web form: `vision_patch_snap` (fork `parser-config-utils.ts`, `form-schema.ts`, `common-item.tsx`, `dataset.ts`, `index.tsx`) | The lab `web/` has neither `vision_patch_percentile` nor `vision_patch_snap` | **Out of r35, into 3b:** the existing 3b form slice becomes "`vision_patch_percentile` + `vision_patch_snap`" on top of r35 (the overlap D23 resolves) |

## 4. Tests

- **Vendored pins that arrive with the target** (run in the lab image, `--network none`, the inert environment of
  `test_vendored_inv171.py`): the 6 new pins + the 9 changed tests. Mutant per invariant (from the fork commits):
  inv-208: revert `_positions_bbox` scaling (writer pin fails); inv-207: drop the `grounded_image_id` write in
  `_ground_page_candidates` (`test_grounded_image_id_inv207.py` fails).
- **Lab tests outside the vendor:** `test_vendor.py` (closure count), `test_fork_settings_golden.py` (new golden),
  `test_canonical_index_vision.py` (render child), the full lab-image unittest suite (baseline: the 2 pre-existing
  `test_vision_toggles` web-file failures). Host pytest on named files only; `pyright --project
  vision_sidecar/pyrightconfig.lab.json`; `python3 -B vendor_tool.py verify`.
- **Go:** `bash build.sh --test ./internal/forksettings/... ./internal/forkquery/... ./internal/ingestion/forkindex/...`
  with the regenerated goldens; plus the C1/C3 (and C5 if ported) gateway cells.
- **Shape table for the new Go cells (one pin per cell):** C1 page point + `vision_frame` → admitted; C1 structural
  point + `vision_crop_v` → admitted; C3 S25 answer with `vision_frame`, no document restriction → passed through byte-equal; C3 the same under a
  document restriction → JSON-equal with `vision_frame` intact and other documents' points removed (`serveNeighbours`
  re-encodes, `gateway.go:397-419`; review F4); C5 the target's snap scroll body → admitted as hydration. Sidecar:
  the C2 `with_geometry` isolate cell.

## 5. Steps (after review)

1. **Worktree** `/home/jo/rf/ragflow_go-revendor-r35` (branch `revendor/r35` from `spike/go-qdrant-rc1`), `codegraph
   init`. The main checkout stays untouched until every gate passes (the live mount runs `verify` at activation).
2. **Pins first:** the C1, C3 (both cells) and C5 gateway cells and the C2 isolate cell (§4 shape table).
3. **V:** `vendor_tool.py update --source /home/jo/rf/ragflow_p1 --commit 9b5b74784ebd67120e334e28a7da811f63ff8c49`
   with `--path` × 25. **S:** regenerate the settings corpus/golden and the q1 retrieval goldens (lab image). **G:**
   ports, if any, from C5/C7.
4. **Gates** of §4 in the worktree; gate 8 (throwaway vision ingest + stub TCM turns, r34 procedure) observes C2:
   `vision_frame` on stored page points, structural crops marked `vision_crop_v`, and no refusal in the ingest log.
5. **Review:** `codex-code-reviewer`, `TIER: complex`, at most two rounds.
6. **Deploy** (lab restarts are cleared): preflight that no ingestion is RUNNING (lab MySQL), fast-forward merge,
   recreate api → admin → ingestor; "fork worker ready" lines after the recreate, no `byte drift`; one retrieval smoke
   per test dataset; log scan `byte drift|traceback|panic`.
7. **Records:** ledger checkpoint, register lab-status lines (RC-28 inv-208, RC-32 inv-207), `go_lab_rebase_prompt.md`
   invariant lines, and correct the handover's stale "not deployed".

## 6. Not in r35

- **inv-208 data backfills B1/B2** need their own design and operator OK, in production as in the lab. Until they run,
  existing lab points have no `vision_frame`. The target's reader then cuts no positional crop (`_framed_crop_bbox` returns
  None) and sends an unmarked structural crop as its page (`_is_unmarked_structural_crop`, target
  `vision_pipeline.py:3635-3642`); parser-made stored region crops are still sent, and inv-207 grounded crops are
  still cut without a frame (`:3645-3662`) (review F5). Step 4 pins that on lab data: a stub
  multimodal turn over a pre-r35 dataset shows page-image specs and no positional crop of an unmarked structural point.
- The 3b slices (`handover_r34_3b_slices.md`) follow r35. The form slice absorbs C9.

## 7. Remaining risk (after review r1)

- C5 is proven by reading the code and an offline replay pin, not by a live turn: no lab dataset sets
  `vision_patch_snap`. Gate 8 may ingest one throwaway dataset with the knob on (stub turns, no paid model); decided in
  the implementation round.
- inv-207 stays unobserved in the lab, as in production (TCM turns do not patch-ground; grounding is off on the 22
  production dialogs).
