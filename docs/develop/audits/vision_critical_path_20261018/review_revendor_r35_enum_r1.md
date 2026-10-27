# Review r1: revendor_r35_enumeration.md

Status: done (2026-10-27). Reviewer role: codex-code-reviewer, TIER complex. Scope: the enumeration only (plan review).

Reviewer: codex gpt-6-astra (profile: default); every Codex finding re-verified in-model, F2-F6 added in-model.

Tree note: Codex ran `-s read-only` and its log shows no edit, but during the review window
`s3b/classify.sh` (13:47:48 UTC), `s3b/zz_s3b_classify_test.go` (13:48:33) and an untracked
`r34_3b_reconciliation.md` appeared/changed. Most likely another session; attribution not proven.

## Impact checked
- CodeGraph initialized (Codex ran `codegraph explore` on checkVisionPoint, serveObjectPut, classifyVisionUnits,
  forkindex routes, serveNeighbours, checkNeighbourFetch, the S21 leaf, commitTOC; classifyVisionUnits: 4 callers in
  visionunits.go/visiongateway.go + tests). In-model: direct reads of the callers/readers that the new payload keys and
  requests reach: checkVisionUpsert -> checkVisionPoint -> checkStructuralUnit/checkRegionUnit/checkStoredImage ->
  commitTOC (forkindex); serveQdrant -> checkNeighbourFetch -> serveNeighbours -> checkPoints; serveScroll -> checkScroll
  -> checkFilter(hydrationLeaf); registry delegation collection set (registry.go:224-248); serveObject (dataset
  inventory). Serena not used (no callback/method-value symbol changes in Go).
- Python reach outside vendor: canonical_index/bootstrap/plan/query/answer/validate, harness generators and mutation
  checks, test_canonical_index_vision.py, golden_test.go portedPieces.

## Findings
| # | Severity | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|
| F1 | Low | enumeration:13-28, 64, 83 | counts 18/9 tests/11/6 web/26 are 17/8/12/7/25 | correct counts | VERIFIED |
| F2 | Medium | enumeration:57 (C7); golden_test.go:37,155-171 | ParserConfig piece sha moves -> TestGoldenPiecesMatchThePorts fails; create dumps gain vision_patch_snap | name the portedPieces update + expected case diffs | VERIFIED |
| F3 | Low | enumeration:53 (C3) | page-frame read fires on nearly every multimodal (TCM) turn, not a niche path | state it; gate 8 asserts vision_neighbours admitted, 0 neighbour_scope refusals | VERIFIED |
| F4 | Low | enumeration:74 | "byte-equal" false under a doc restriction (re-marshal) | two cells | VERIFIED |
| F5 | Low | enumeration:97 | "sends whole pages" too broad | narrow to positional + unmarked structural crops | VERIFIED |
| F6 | Low | enumeration:52 (C2) | new spawn target `_render_with_geometry` has no offline isolate() cell | add a with_geometry cell or record the gap | VERIFIED (gap) |

## Details

### F1 — Low — §1 lines 13-28, §4 line 64, §5 line 83: path counts are wrong
`git diff --name-status 88c02dfb0 9b5b74784` + `vendor_tool.safe_name` (vendor_tool.py:28-43) gives 17 modified
allowlisted (9 runtime + **8** tests; line 20 says "9 tests" and names 8), 8 added, **12** excluded (**7** `web/`
files: `use-knowledge-request.test.ts` is the seventh), so **25** `--path` arguments, not 26. All 17 modified paths are
byte-equal to the base blob (checked). The tool fails closed (an excluded path raises "Not allowlisted"; a missing
changed path raises "Unlisted file differs from commit", vendor_tool.py:215-250), so no silent damage, but step 3
cannot be run as written. Fix: 17 / 8 / 12 / 25 and "8 changed tests" in §4.
VERIFIED (Codex and in-model).

### F2 — Medium — C7 (line 57): the settings regeneration has a certain Go test edit the row does not name
The validation_utils hunk is inside `class ParserConfig(Base)`; the golden generator records that class as the piece
"ParserConfig (validation, F-b)" (gen_fork_settings_golden.py:391, `segment` of the class node), so its sha256 moves.
`TestGoldenPiecesMatchThePorts` (internal/forksettings/golden_test.go:155-171) then fails until `portedPieces`
(golden_test.go:37, sha `ed41e74d...`) is updated and its port ("validator worker (F-b)") re-checked. The worker
(`canonical_validate.py:229-246`) imports the vendored module whole, so it picks the field up without code change;
created datasets' full dump gains `vision_patch_snap: false`, which moves create cases in the golden (89 golden outputs already carry `vision_patch_percentile`). The row only
says "TestGoldenCases must pass; any Go cell it fails is ported". Fix: list the piece-hash update as an expected r35
Go test change (with the re-check note), and expect create-dump case diffs.
VERIFIED.

### F3 — Low — C3 (line 53): reach understated; the new by-id read fires on nearly every multimodal turn
`prefer_source_chunk_crops` is True for every non-catalog answer mode (target vision_pipeline.py:2209-2224,
`_multimodal_prefers_source_chunk_crops`), so `_fetch_page_frames` runs on ordinary lab TCM multimodal turns (target
dialog_service.py ~2291-2300, and again from `_prompt_image_ids` when no frames are passed). Each run is, per named
collection, `GET /exists` + `POST /collections/<c>/points {ids, with_payload:true, with_vector:false}`; until now that
body came only from group hydration / visual-graph neighbours. Verdict "no Go change" holds: `checkNeighbourFetch`
(shapes.go:932-956) admits it, and the delegation registers exactly the tenant x dataset cross product plus the legacy
tenant collection that `_vision_collection_names` sends (registry.go:240-248 vs vendor search.py:250-266); each answer
is kb-checked and doc-filtered (gateway.go:393-412) and the fork re-checks (kb, doc) itself. Fix: say so in C3 and make
gate 8's stub TCM turns assert the new `vision_neighbours` admissions with zero `neighbour_scope` refusals (C4's
"inert on TCM" is about inv-207 only).
VERIFIED.

### F4 — Low — §4 line 74: the C3 pin "passed through byte-equal" is only true without a document restriction
`serveNeighbours` relays the bytes only when `e.docs == nil`; under a restriction it decodes and re-marshals the
envelope (gateway.go:397-419), so key order/escaping change. Fix: two cells, unrestricted = byte-equal; restricted =
JSON-equal payload with `vision_frame` intact (and another document's point removed).
VERIFIED.

### F5 — Low — §6 line 97: "the reader then sends whole pages" is too broad
Without a frame, `_framed_crop_bbox` returns None (target vision_pipeline.py:3699-3713) so no positional page-crop is
cut, and an unmarked structural child goes as its page (`_is_unmarked_structural_crop`, :3635-3642). But parser-made
stored region crops are still sent (the `stored` spec without bbox), and inv-207 grounded crops are cut without a frame
(`_grounded_page_crop_bbox`, :3645-3662). The step-4 pin wording is fine; the narrative should be narrowed to
"positional crops and unmarked structural crops fall back to the page". (Codex finding 2, confirmed.)
VERIFIED.

### F6 — Low — C2 (line 52): the new spawn target has no offline cell under isolate()
The writer now always calls `render_pdf_pages_isolated(..., sideways_dpi=216 or None, with_geometry=True)` (target
task_executor.py `_render_vision_units`), i.e. the new child `_render_with_geometry` + `_page_geometry`, which imports
`pdfminer.pdftypes` and `rag.utils.page_orientation` in the child and rasters each upright, uncropped portrait page a
second time at 216 dpi. The lab test (test_canonical_index_vision.py:948-949) calls only the old positional form.
Gate 8 observes it live, but an offline lab cell (same isolate()/rlimit test, `with_geometry=True`, asserting four
elements and a geometry record per page) would catch a spawn/import/rlimit failure before a live ingest.
VERIFIED (gap, not a defect).

## Verified clean
- C1: no payload-key allowlist or payload-shape check on the ingest vision upsert: `checkVisionUpsert`/`checkVisionPoint`
  (visiongateway.go:243-325) check id, unit, kb/doc, availability, page, named vectors, sources, scope, structural
  binding and img_id only; `checkRegionUnit`/`checkStoredImage` (:368-417) likewise; `commitTOC` (toc.go:100-127)
  records digests of text points and region stamps only; the vision payload-index allowlist (gateway.go:574-576) is not
  touched (qdrant_conn.py is not in the delta). Limits: 4 points/request, 64 MiB body, 32 MiB object. Skipped
  structural crops leave units unused in the superset; their chunks may become region units, also in the superset.
- C5: target `qdrant_conn.search` with no match expressions scrolls (`_scroll_points`, `_build_filter`):
  `POST /collections/ragflow_<tenant>/points/scroll` `{filter:{must:[id any, kb_id any], must_not:[available_int lt 1]},
  limit:256 (DEFAULT_SCROLL_BATCH_SIZE, qdrant_conn.py:57 = scrollLimit, shapes.go:20), with_payload:true, with_vector:false}`; `checkScroll` routes `keys["id"]` to `hydrationLeaf`
  (shapes.go:251, 821-822) and admits it. Only reached with a framed candidate and the knob on.
- C6 unreachable (canonical_plan.py:400-401); C8: every admitted query requires `with_payload: true`, no projection.
- Closure: new imports are numpy/PIL/math/pdfminer + the two new local modules; `naive` already imported
  (task_executor.py:101), `_dispatch_pdf_parser` at naive.py:184 and pure (`normalize_layout_recognizer`); LOCAL_LAYOUT
  _PARSERS {DeepDOC, Docling} map to FRAME_PARSERS {deepdoc, docling}.
- landscape.py refactor is behaviour-equivalent (page_orientation.py vs removed lines).
- Harness anchors still match the target: all 13 search.py/artifact_enrichment.py mutants of
  q1e3_prodbug_mutation_check.py occur exactly once; w2a_step0 log anchors present.

## Tests touched
None (plan review; no test run). Checks run: fork delta name-status, byte-equality of the 17 paths vs base, manifest closure, mutant-anchor counts on the target files.

## Verdict
ready after fixes (F1, F2 must be in the plan before step 3; F3-F6 are wording/pin additions).
