# Structural vision units: production search and candidate range - 2026-10-07

Read-only on production (Qdrant payload scroll, MySQL SELECT, MinIO `stat_object`). Not committed. Scratch: `.../scratchpad/a4/struct_scan.py`,
`sample.py`, `stat.py`; result `a4/out/struct_scan.json`, `struct_docs.tsv`, `kb_layouts.tsv`.

## What a structural unit is

`_load_structural_region_vision_units` (`vision_sidecar/vendor/rag/svr/task_executor.py:763-830`): for each canonical chunk with `source_blocks_json`,
each block whose layout label is in `_VISUAL_BLOCK_LAYOUTS` (`caption, formula, equation, image, picture, table, figure`) becomes its own cropped
unit. Marker in the stored payload: `vision_scope_kwd = "region"` (not a separate scope value), `vision_region_chunk_id_kwd =
"<chunk id>::<block id>::<page>"` (contains `::`), `doc_type_kwd` = the block layout, `source_chunk_ids_kwd = [chunk id]`; unit id =
`xxh64("vision::<doc>::block::<chunk>::<block>::<page>")`. The only other non-page scope value in `vision_rag.py` is `group`
(`VISION_SCOPE_GROUP`, artifact-enrichment GROUP points; a refused stage in the lab, not a structural block unit).

Correction to the brief: the lab has already produced structural units live. The Docling O2 run (`acceptance3_o2_docling.md`, pages 97-108)
has 8 `caption` points whose `vision_region_chunk_id_kwd` has the `<chunk>::block-N::<page>` form (for example `...::block-9::98`), compared EQUAL to the
unadapted fork. What the lab has not exercised: `formula` units; DeepDOC (the DeepDOC range correctly has 0, see below); `group` scope; ranges
whose structural blocks cross a task boundary.

## Production scan

All 8 vision collections in `qdrant` (read via HTTP scroll, payload fields only, no vectors); structural = `::` in `vision_region_chunk_id_kwd`,
plus any scope other than `page`/`region`.

| KB (collection `ragflow_18ae692a..._<kb>_vision`) | points | page | region | of which structural (kind) | group | doc layout of its PDFs |
|---|---|---|---|---|---|---|
| `119fa2d4` (Jung) | 2,968 | 1,469 | 1,499 | 24 (20 caption, 4 formula) | 0 | Docling |
| `415b04a6` (TCM) | 60,561 | 21,703 | 38,858 | 3,127 (3,111 caption, 16 formula) | 0 | Docling |
| `44a6b434` (History, O2 KB) | 11,440 | 5,357 | 6,083 | **0** | 0 | DeepDOC |
| `476a19c4` (TCM copy, 2026-09-21) | 25,332 | 1,802 | 23,320 | 817 caption | 210 | Docling |
| `60c21e74` | 1,134 | 405 | 729 | 0 | 0 | Docling (48 pdf) |
| `64779916` (visual images) | 70 | 70 (`vision_image`) | 0 | 0 | 0 | DeepDOC |
| `ba42fce0` | 81 | 38 | 43 | 0 | 0 | Docling |
| `fb3d6b9e` (music, Russian) | 3,626 | 1,251 | 2,375 | 127 (119 caption, 8 formula) | 0 | mixed: structural docs all Docling |

(KB `476a19c4`: 1,802 page + 23,320 region + 210 group; the 817 captions are region-scope structural points.)
Kinds observed: only `caption` and `formula`. No structural `table`, `figure`, `picture`, `image` or `equation` unit exists in production (`table`
appears as chunk-level region units, 7,255 + 321 + 109 + 74 + 48 + 23 + 1, without `::`). 44 documents carry structural units: 3 in `119fa2d4`,
31 in `415b04a6`, 3 in `476a19c4`, 7 in `fb3d6b9e`. **Every one of the 44 is a Docling parse; no DeepDOC document has structural units** (the DeepDOC
KB `44a6b434`, the other DeepDOC documents in `fb3d6b9e` and the visual KB all have none), matching a DeepDOC range having no `source_blocks_json`.
The 210 `group` points (documents `5955c72c`, `eb0351a4`, `f8e3a40e` in KB `476a19c4`) are artifact-enrichment output.

## Candidate documents (source in production MinIO, all PDFs, `chunk_num` > 0, run 3 progress 1)

Source location: bucket `ragflow`, key `<kb_id>/<document.location>` (stat succeeded for each below; sizes equal the MySQL `size`).

| Doc id (prefix) | KB | file | size | layout | structural units (pages) |
|---|---|---|---|---|---|
| `eb0351a4` | `476a19c4` | Yang, "Chinese Herbal Medicines: Comparisons" (2026-09-21 parse, newest code: carries `source_pdf_sha256`, `source_region_provenance`, `vision_context_only_b`) | 2,438,722 B | Docling | 125 captions (+110 group) |
| `f177f224` | `415b04a6` | same PDF, 2026-04-10 parse (older payload shape) | 2,438,722 B | Docling | 118 captions over 45 pages |
| `e3fd735a` | `119fa2d4` | Jung, "Collected Papers on Analytical Psychology" | 64,662,740 B | Docling | 12 captions + 4 formulas (formulas p154, p229, p230) |
| `0285b39d` | `415b04a6` | Duke, "Chinese Herbs and Herbal Medicine" | 3,356,269 B | Docling | 27 captions, 21 pages |
| `1c50b25c` | `415b04a6` | Abbate, "Advanced Techniques in Oriental ..." | 4,000,553 B | Docling | 73 captions |
| `10f9814e` | `fb3d6b9e` | Neygauz (Russian, ASCII name) | 5,295,999 B | Docling | formulas p4, p45 (2), p99; captions p43, p201-206 |
| `1c1862d0` | `fb3d6b9e` | Russian text (name needs a utf8mb4 query) | 2,051,406 B | Docling | 18 captions on pages 142-149 |
| `ff5acfb6` | `fb3d6b9e` | Russian text | 4,246,997 B | Docling | formula p3, 8 captions p42-68 |
| `40a0dbb2` | `415b04a6` | Chinese Traditional Herbal Medicine Vol. I | 21,919,722 B | Docling | caption p37, formula p324 |

The densest TCM windows (180 captions in 12 pages, documents `9a7d51f8`, `c804462f`, `5955c72c`; 180-227 MB PDFs) are not candidates: they multiply the
encode count tenfold.

## Page ranges, from the production points (12-page windows; unit counts are the production counts for that window)

| Doc | Pages | Production vision points in window | Structural | Notes |
|---|---|---|---|---|
| `eb0351a4` (Yang, newest code) | **179-190** | 73 = 12 page + 31 image + 30 caption | 30 captions on pages 179-185, 188, 189 (2,3,4,3,4,5,4,2,3 per page) | captions only; 2.4 MB PDF; current payload shape |
| `e3fd735a` (Jung) | **154-165** | 34 in pages 150-165 (16 page, 9 image, 3 table, 2 formula, 4 caption) | 2 formulas (p154), 4 captions (p156, 157 x2, 158) | the only small English window with a formula; PDF 64.7 MB but only the range is parsed |
| `1c1862d0` | 142-149 | 42 in 140-152: 18 captions on 8 pages | 18 captions | smallest page span; Russian text (OCR/language risk) |
| `f177f224` (Yang, old parse) | 179-190 | 75 = 12 + 34 + 29 | 29 captions | same pages as the 2026-09 parse (29 vs 30 captions) |

## Recommendation

Smallest range likely to produce structural units with a production witness and the least risk:

1. **Formula + caption range: `e3fd735a` (Jung, KB `119fa2d4`, Docling), pages 154-158** (5 pages: 2 formula units on 154, captions on 156-158), i.e.
   the task range (153,158]; if the harness keeps its 12-page convention use pages 154-165 (range (153,165], config `pages [[154,166]]`). Expected units:
   page units for the range + chunk-level image/table regions + 2 formula + 4 caption structural units (production had 6 structural units for the
   window). Source: MinIO `ragflow/119fa2d4b2a511f181271de208d4ec14/<document.location>` (64.7 MB, copy read-only into the lab's `oracle/`).
2. **Caption-dense range: `eb0351a4` (KB `476a19c4`, the 2026-09-21 parse), pages 179-190** (Yang, 2.4 MB): 30 structural captions across 9 pages,
   73 production vision points in the window, so about 11 minutes of encode at the production runtime's pace. Choose this one if only one range is
   run and the goal is volume and a current-code production witness; it does not cover formulas.
3. Lab Docling already produced 8 caption units equal to the fork (Conquest pages 97-108), so range 1 adds `formula`, and range 2 adds a second
   document and a multi-page caption density; neither can be replaced by a DeepDOC range (0 structural units exist for any DeepDOC document
   in production).

Caveats: production structural counts come from Docling versions at parse time (April 2026 for `f177f224`, September for `eb0351a4`/`e3fd735a`); the lab
pins Docling 2.107.0, so the lab counts need not equal production's (class: Docling version drift, not gated). `document_index`/navigation
payload fields can also appear on Docling documents.
