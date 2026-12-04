# RC-417 control parse (2026-12-04)

Question (handover `handover_20261204c_lab_next.md`, item 0): is the broken fork-profile chunk of
`../runtime/rc408_wraps.pdf` a regression of RC-344/RC-408, or pre-existing?

## Verdict

**Pre-existing, not a regression. RC-344 and RC-408 stay closed.** The cause sits upstream of every line they
changed. The fork's sideways detector (`rag/utils/page_orientation.py` `sideways_line_structure`, called by
`deepdoc/parser/landscape.py` `upright_sideways_raster` in `RAGFlowPdfParser.__images__`) judges the upright portrait
page sideways. It compares the ink projections: row variance 2872 against column variance 4133 at 216 dpi. A
single 170 pt column puts all the ink in one vertical band, so the column variance wins. The raster is then turned
90° (1786x2526 → 2526x1786). In the lab, the vendored RC-128 `page_text_source` then sends the page to OCR:
`page_sources` reads `{'source': 'ocr', 'reason': 'raster_rotated'}`. Without the turn it reads
`{'source': 'text', 'reason': 'visible_text_layer'}` (runs `live3*.json`).

OCR reads the turned page:
- The Latin lines come out correct.
- The Thai lines come out garbled.
- The layout model labels both `table caption`, and `_extract_table_figure` removes them.
- Only the Han lines (`text`) survive, shuffled and in turned coordinates.

The Latin loss therefore comes from the layout label on the turned page, not from text recognition.

## Runs

Script: `control.py`. It runs `rag.app.naive.chunk` on the fixture with the fork dataset's `parser_config`
(`layout_recognize` DeepDOC, vision off, no extras; no `tenant_id`, so no MySQL lookup). It records a box snapshot
after each parser stage, plus the page-char counts and the sideways decision.

Every run used a one-off `ragflow-go-lab-app:local` container: `--volumes-from ragflow-go-app-ingestor-1`,
`--network none`, `/lab-python/bin/python -B`. An old tree was mounted read-only at `/tree` (a `git archive` of
`vision_sidecar`) with `TREE=/tree`. Each run printed the parser file it imported and that file's md5, which matches
`git show <rev>:vision_sidecar/vendor/deepdoc/parser/pdf_parser.py | md5sum`.

| Run | Tree (`pdf_parser.py` md5) | Sideways bypass | Chunk |
|---|---|---|---|
| `live1.json`, `live2.json` | live `/sidecar` at `a481822de` (`bafb06b2…`) | no | the broken chunk, byte-equal to the deployed parse (`../runtime/chunks_fork.json`), positions `x 511-607` |
| `rc344.json` | `fe590f30e`, RC-344 only (`ab767163…`) | no | identical to live |
| `base.json` | `dc630a3e3^`, before RC-344 (`64753fb5…`) | no | identical to live |
| `live_nosideways.json` | live | `NO_SIDEWAYS=1` | all three paragraphs; Latin wraps `" "`, Han and Thai wraps `""` |
| `base_nosideways.json` | `dc630a3e3^` | `NO_SIDEWAYS=1` | all three paragraphs; Han and Thai wraps `" "` (the pre-RC-344/408 separator) |
| `live3.json`, `live3_nosideways.json` | live | no / `NO_SIDEWAYS=1` | as `live2` / `live_nosideways`, plus the `page_sources` dump |

Earlier versions of the script lacked some prints: `live1.json` has no `SIDEWAYS` print, and every run before
`live3` has no `page_sources`. The chunks equal the matching later runs.

`NO_SIDEWAYS=1` makes the patched `upright_sideways_raster` return the raster unchanged. It is a patched offline
call, not the deployed path.

## Side findings

- **RC-408, sidecar side (offline differential only):** with the bypass, the live tree joins 6 Latin wraps with
  `" "` and 3 Han plus 3 Thai wraps with `""`. The base tree puts `" "` at those 6 Han and Thai wraps. The fourth Han
  wrap (`空气里` → `充满了`) is a `\n` on both trees, because the `。` box sits between the two lines (next item).
  This is not a runtime PASS: the RC-408 fork-side runtime check needs a fixture that the detector leaves upright,
  run through `../runtime_check.py`.
- **Trailing punctuation splits off (RC-419):**
  - At `__images__`, the paragraph-final `.` (Latin) and `。` (Han) are separate boxes. Their coordinates are Python
    floats, where the OCR boxes' are numpy float32, so they have a different origin. (The 1-decimal look is the
    harness's rounding, which rounds only Python floats.)
  - The Latin chunk reads `sunrise .`, and `。` is missing from the chunk.
  - Identical on base and live. The Go path keeps both marks (`../runtime/chunks_upstream.json`).
  - Mechanism not located.

## Production

- Prod `deepdoc/parser/landscape.py` and `rag/utils/page_orientation.py` are byte-identical to the vendored files
  (prod `HEAD` `5166002f3`).
- Prod `__images__` calls `upright_sideways_raster` on every page (`deepdoc/parser/pdf_parser.py:1725`). So the
  raster turns in prod too.
- Prod has no RC-128 `page_text_source`/`rotated` handoff, so its text outcome on this fixture may differ.
- Not observed in prod. A read-only probe is requested from the prod session.

## Vision reach

The vision page render reads the same decision, but only when `measure_frames` is set (frame parsers). The path is
`_render_vision_units` (`task_executor.py:1063`) → `render_pdf_pages_isolated` → `_render_with_geometry` →
`render_pdf_page_range` → `_page_geometry` (`rag/utils/pdf_render_isolated.py:107`).

The render stores the unturned raster (`pdf_render_isolated.py:72-80`) and records only `sideways`.
`rag/utils/vision_frame.py:59-60` then gives the page the no-frame reason
`sideways raster (DeepDoc uprights it before OCR)`. So the effect there is a page with no vision frame, not a turned
image.

Lab reach from a canonical mode was not traced in this session.

## Sideways decision (stdout)

The JSON files do not hold the `SIDEWAYS` print. Every run from `live2` on printed the same line:
`SIDEWAYS (1786, 2526) True row_var=2872 col_var=4133`. The turned `page_wh` (2526x1786) in the `live*` and `base`/
`rc344` JSON files shows the same decision.
