# Review r1: P2 RC-49 diff `76cdc96ee..4dfd63590` (branch `lab/p2-epub-images`)

Reviewer: codex gpt-6-astra (profile: default), findings verified and extended in-model (2026-11-02).
Tier: complex. Read-only review; no docker, no whole-directory pytest. Codex output: `/tmp/ragflow-go-codex-review.out`.

## Impact checked

| Symbol | Tool | Callers / readers found |
|---|---|---|
| `image2id` | `codegraph callers` | 18: `task_executor.upload_to_minio` (x2), `build_vision_points`, `chunk_service.upload_to_minio` (x2), `artifact_enrichment._stitch_group_display`, `pdf_chunk_metadata.restore_pdf_text_previews`, flow parser, encoder tests. Only modes that raised before (`LA`, `PA`, `I;16*`, `I`, `F`, other unwritable modes via the RGB retry) change; `RGBA`/`P`/`1`/`L`/`RGB`/`RGBX`/`CMYK`/`YCbCr` code path untouched. |
| `RAGFlowEpubParser.parse_with_images` | `codegraph callers` + grep for the `EpubParser` alias | `naive.chunk` (`naive.py:1523`) only in runtime; tests; `post_fix.py`. Flow parser `_epub` (`rag/flow/parser/parser.py:1422`) uses `__call__`, unaffected. |
| `_load_archive_image` | `codegraph callers` | `parse_with_images` only (+ reach script). Return contract changed to `(image, reason)`; no other reader. |
| `_caption` | `codegraph callers` | `parse_with_images`, `post_fix.py`. |
| `_epub_chunks` / `_epub_image_context` | `codegraph callers` | `naive.chunk` EPUB branch only. |
| removed `_stack_images`, `_IMG_REF_RE`, `_MAX_*` | grep (literals) | no remaining references outside audits. |
| image chunks downstream | read | `tokenize_table` -> `doc_type_kwd=image`; `embedding` skips empty text (PB-3, `task_executor.py:2247`); `_region_chunk_candidates`; `_page_key` collapse (`search.py:204`) keeps both text and image chunk (distinct pseudo-pages); no content dedupe in retrieval. |

## Findings

| # | Severity | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|
| 1 | Medium | `vision_sidecar/vendor/deepdoc/parser/epub_parser.py:138` (`_caption` called after earlier tags were replaced, `:140-145`) | Captions are read from the already-mutated soup, so a figcaption that contains an image picks up the earlier image's marker (PUA + nonce) as caption text. `<figure><img a/><figcaption>Caption <img b/><img c/></figcaption></figure>`: image c's caption = `Caption <nonce>1`, stored in `content_with_weight`, tokens, and a nonce-dependent chunk; R2-7 violated, not counted as lost. The R2-7 leak pin has a figure but no image inside a figcaption. | Collect all captions before inserting any marker (first pass over `tags`), or strip markers from captions; add a pin with images inside a figcaption. | VERIFIED (code read; codex probe reproduced) |
| 2 | Low | `epub_parser.py:174-185` | The file-name/stem suppression applies to the figcaption too, but R2-3 limits it to `alt`/`title`. `<figure><img src="anatomy.png"/><figcaption>Anatomy</figcaption></figure>` returns `""`, so the image takes the preceding section instead of its explicit caption. | Apply the `names` filter to `alt`/`title` only; add the C6 case. | VERIFIED |
| 3 | Low | `naive.py:191-192` with `html_parser.py:74-75` | Fallback "nearest text entry before" can be the previous item's table HTML: tables are appended after each item's prose, so a captionless image opening item N+1 after an item that ends with a table gets the raw `<table>...</table>` string (with `<img>` tags) as its chunk text. | Skip table entries (strings starting with `<table`) when choosing the fallback, or accept and record. | VERIFIED (code path), reach unmeasured |
| 4 | Low | `naive.py:193-195` | A captionless image that took the preceding section as text also gets that section again in `upper` context when `image_context_size` > 0 (`upper + text + lower`), doubling its term weight in the image chunk. Implementer-flagged. | Use context only (no fallback) when `image_context_size` > 0, or drop the fallback section from `upper`. | VERIFIED |
| 5 | Low | `naive.py:173-178` vs old `tokenize_chunks` | C12 "identical to today" holds only when `naive_merge` emits no whitespace-only chunk: the backtick-delimiter path can (`rag/nlp/__init__.py:2098-2111`); `tokenize_chunks` skipped it but consumed ordinal `ii`, the new path does not, so later pseudo-pages/chunk ids shift by one for image-free EPUBs with such delimiters. Harmless for retrieval (unique 1..n is arguably better); a claim correction, not a fix. | Record in C12 as "identical except gap-free ordinals". | VERIFIED |
| 6 | Low (doc) | `p2_mutation_log.md`, `post_fix_table.txt` | R2-6 asks the implementer to state the canonical worker's memory bound; the numbers are there (peak RSS max 1,985 MiB, about 470 MiB over base, Fromm) but no bound is stated in the commit. | State the worker's bound in the ledger/log. | VERIFIED |

## Design-level risks for the operator (not defects against the binding design)

- **Captionless fallback crowding (R2-3/r5).** Verified by construction: the fallback text is a text entry that also lives in the preceding text chunk; both chunks have distinct pseudo-pages, `_page_key` keeps both and retrieval has no content dedupe. For Potent Points (415 preceding), Acupressure Unbekannt (318), Mastering Yang (296) a query that hits the paragraph before a figure returns the text chunk and its image twin, halving distinct evidence in a small top-n. Before the fix the image rode on the text chunk (one chunk). Whether this is a net regression needs a retrieval A/B on one of these books (with vision on, the twin is also the vision handle). Recommend measuring before the P5 TCM re-parse.
- **Inline glyph splitting (R2-10).** World Century: 2,035 of 2,036 images inline, text chunks 552 -> 2,224 (4x), plus 2,036 tiny (max 4 KB) region vision units: sentence-fragment text chunks and many low-value vision points. Accepted by R2-10, but the measured magnitude merits an explicit operator decision (e.g. inline images below a size threshold emit an image chunk without breaking the text run). Finding 1 is more likely in this book if glyphs sit inside figcaptions.
- **In-table images (R2-1).** Acupuncture Physical Medicine: 326 in tables, 212 with empty text: only the first of each in-table run gets text, none gets its cell text. Vision-only datasets retrieve them; text-only datasets store dead chunks.
- Fromm 8,511 chunks vs the 10,000 bound; World Century 2,036 vs 2,048 objects (margin 12): unchanged ledger notes.

## Verified clean

- Marker survives `_split_oversized_block` at `chunk_token_num=1` (marker atom is one tokenizer token; spaces isolate it); outer-table placement via `find_parents("table")[-1]`; multiple images in one table keep order; markers never inside table HTML (C17).
- Image-free items are parsed exactly as `__call__` (`decode_text`, no soup rewrite); items whose tags all fail load are not rewritten.
- `section_images`/`res` initialised before the branch (`naive.py` chunk top); shared merge gets `sections=[]` and adds nothing.
- `image2id`: existing-mode code unchanged; new branches only reach modes that raised before; RGB retry only after a save failure; `La` still fails closed.
- Manifest `lab_change` records for all five vendored files, `test_vendor.LAB_CHANGES` updated, rebase prompt entry added (L1).
- Pins: mutation log shows each cell's mutant red; C15 asserts one region unit per image chunk.

## Tests touched

`vendor/test/unit_test/deepdoc/test_epub_images.py`, `vendor/test/unit_test/rag/utils/test_base64_image.py`, `test_canonical.py` (C14), `test_canonical_index_vision.py` (C15), `test_vendor.py`. Gap: no pin for an image inside a figcaption (F1), a figcaption equal to the file stem (F2), or a captionless image after a table-ending item (F3).

## Verdict

SHIP WITH FIXES: fix F1 (marker leak into indexed text, R2-7) and F2 (R2-3 deviation) with pins before deploy; F3-F6 recorded or fixed at the implementer's choice; operator decides on the crowding and glyph-split risks (ideally after one retrieval A/B).
