# P2 mutation log (2026-11-02)

Implementation on branch `lab/p2-epub-images`, design `p2_rc49_design.md` (cells C1-C17 and the r2 amendments).
Each mutation was applied to a scratch copy of the worktree's `vision_sidecar/` (one textual replacement, asserted to
match exactly once), the cell's pins were run there, and the copy was deleted; the worktree was never mutated.

- Vendored pins: the vendored pytest file, `-k <cell>`, in the lab image (`ragflow-go-lab-app:local`, network none,
  the copy mounted read-only at `/sidecar`, the vendor tree copied to `/tmp` inside the container because the
  vendored conftest writes under its root; inert service configuration, the lab's NLTK data). Driver: a scratch script
  with the mutant table.
- Lab-boundary pins (C14, C15): the copy's manifest re-recorded with `vendor_tool.record_lab_changes` (the lab
  loader verifies it), then `python -B -m unittest` of the two tests per the README "Lab-runtime test suite" recipe.

## Input shapes and pins

| Cell | Input shape | Path | Pin |
|---|---|---|---|
| C1 | text + one image with `alt` + text | parser marker split, naive image chunk | `test_c1_image_with_alt_is_its_own_chunk_between_text_chunks` |
| C2 | text-free plate item between two text items (E1) | item with markers only | `test_c2_text_free_plate_item_keeps_its_image_in_order` |
| C3 | one item, 130 images (E2) | parser tag loop | `test_c3_an_item_with_130_images_gives_130_image_chunks` |
| C4 | 9 images in one gap (E8) | consecutive image entries | `test_c4_nine_images_in_one_gap_are_nine_unstacked_chunks` |
| C5 | image-only book, no caption (and `alt` = file name) | no text entries, message | `test_c5_image_only_book_keeps_captionless_images_and_reports_them` |
| C6 | `alt`+`title`; `title`; `figcaption`; `alt` = file name; `alt` = stem; none | `_caption`, naive fallback | `test_c6_caption_sources_in_order` (6 cases) |
| C6 | leading captionless image | fallback to the following text | `test_c6_a_leading_captionless_image_takes_the_following_section_never_a_name` |
| R2-3 | captionless run of 3 between text | `run_first` | `test_r2_3_in_a_captionless_run_only_the_first_image_takes_the_preceding_text` |
| C7 | inline image inside one `chunk_block` section | substring split | `test_c7_an_image_inside_one_merged_section_splits_it` |
| C8 | 2 items, text, image runs, chunk size 1 | ordinal per emitted chunk | `test_c8_one_reading_order_ordinal_per_chunk` |
| C8 / R2-8 | child delimiter | children share the parent ordinal | `test_c8_children_share_their_parent_ordinal` |
| C9 | not found + unreadable + empty `src` + 2 good | drop reasons, message, WARNING | `test_c9_images_that_cannot_be_stored_are_counted_by_reason` |
| R2-4 | zero-size image (loader patched; Pillow refuses such files) | parser size check | `test_r2_4_a_zero_size_image_is_not_stored` |
| R2-7c | image in `<head>` | outside-body count | `test_r2_7_an_image_outside_the_body_is_counted` |
| R2-7 | every placement (inline, loose body text, heading, list, figure, SVG, table, consecutive), real tokenizer, child delimiter, size 2 | no marker in any field | `test_r2_7_no_marker_leaks_into_any_chunk_field` |
| R2-7b | marker glued to an oversized loose-text atom, chunk size 1 | marker spacing | `test_r2_7_a_marker_glued_to_loose_text_survives_a_tiny_budget` |
| C12 | image-free book (heading, entity, `pre`, table, 2 items), size 4 | text path | `test_c12_an_image_free_book_chunks_exactly_as_the_section_path` |
| R2-9 | image-free item with non-ASCII and entities in a book with images | no soup rewrite, `decode_text` | `test_r2_9_an_image_free_item_in_a_book_with_images_parses_as_today` |
| C16 / R2-2 | run of 3 captioned images, `image_context_size` 16 | context walk over text entries | `test_c16_context_reaches_every_image_of_a_run` |
| C17 / R2-1 | image in a table cell | marker before the table | `test_c17_an_image_in_a_table_precedes_the_intact_table` |
| C10 / R2-5 | `LA`, `PA` (opaque and transparent black) | composite onto white | `test_image2id_composites_la_and_pa_onto_white` |
| C10 | `I;16`, `I;16B` (fixed scale), `I`, `F` (stretch) | wide-sample branch | `test_image2id_scales_wide_samples_to_eight_bits` |
| R2-4 | `RGBa`, `HSV`, `LAB` | RGB retry | `test_image2id_retries_a_mode_jpeg_cannot_write_as_rgb` |
| R2-4 | `La` (Pillow cannot convert it to RGB) | retry fails, fail-closed as before | `test_image2id_fails_closed_when_the_rgb_retry_fails_too` |
| C11 | `RGBA`, `P`, `L`, `RGB`, `CMYK`, `1`, `YCbCr`, `RGBX` | today's encode | `test_image2id_stores_todays_bytes_for_modes_that_encode_today` |
| C13 | Markdown with images | untouched branch | guard: `test_naive_markdown_merge.py` (12 passed), no mutant (design) |
| C14 | `epub_bytes(3)`, parse mode, vision off | canonical capture | `test_canonical.EpubParseTests.test_epub_every_image_is_its_own_image_chunk` |
| C15 | real parse output into `build_vision_points` | region units | `test_canonical_index_vision.LabRuntimeTests.test_epub_region_units_from_the_real_parse_one_per_image_chunk` |

## Mutations

| Mutation | File | Cell | Observed red (final pins) |
|---|---|---|---|
| M1: image attached to the preceding text chunk instead of its own chunk | `naive.py` | C1 | `test_c1_image_with_alt_is_its_own_chunk_between_text_chunks` (1 failed, 24 deselected) |
| M2: skip items whose sections hold no text besides markers (E1) | `epub_parser.py` | C2 | `test_c2_text_free_plate_item_keeps_its_image_in_order` (1 failed, 24 deselected) |
| M3: a 128-images-per-item cap (E2) | `epub_parser.py` | C3 | `test_c3_an_item_with_130_images_gives_130_image_chunks` (1 failed, 24 deselected) |
| M4: an 8-per-gap cap (E8) | `naive.py` | C4 | `test_c4_nine_images_in_one_gap_are_nine_unstacked_chunks` (1 failed, 24 deselected) |
| M5: drop an image whose chunk text is empty | `naive.py` | C5 | `test_c5_image_only_book_keeps_captionless_images_and_reports_them` (1 failed, 24 deselected) |
| M6a: title before alt | `epub_parser.py` | C6 | `test_c6_caption_sources_in_order[<img src="pic.png" alt="Alt text" title="Title text"/>-Alt text]` (1 failed, 6 passed, 18 deselected) |
| M6b: file name as caption fallback | `epub_parser.py` | C6 | `test_c6_caption_sources_in_order[<img src="pic.png" alt="pic.png"/>-Preceding section.]`; `test_c6_caption_sources_in_order[<img src="pic.png" alt="PIC" title=" "/>-Preceding section.]`; `test_c6_caption_sources_in_order[<img src="pic.png"/>-Preceding section.]`; `test_c6_a_leading_captionless_image_takes_the_following_section_never_a_name` (4 failed, 3 passed, 18 deselected) |
| M6c: fallback order swapped (following before preceding) | `naive.py` | C6 | `test_c6_caption_sources_in_order[<img src="pic.png" alt="pic.png"/>-Preceding section.]`; `test_c6_caption_sources_in_order[<img src="pic.png" alt="PIC" title=" "/>-Preceding section.]`; `test_c6_caption_sources_in_order[<img src="pic.png"/>-Preceding section.]` (3 failed, 4 passed, 18 deselected) |
| M7: split only at section boundaries (images after their section's text) | `epub_parser.py` | C7 | `test_c7_an_image_inside_one_merged_section_splits_it` (1 failed, 24 deselected) |
| M8: an image reuses its anchor's ordinal | `naive.py` | C8 | `test_c8_one_reading_order_ordinal_per_chunk`; `test_c8_children_share_their_parent_ordinal` (2 failed, 23 deselected) |
| M9: parse message removed | `naive.py` | C9 | `test_c9_images_that_cannot_be_stored_are_counted_by_reason` (1 failed, 24 deselected) |
| M10: only today's RGBA/P conversion (LA/PA and wide-sample branches removed) | `base64_image.py` | C10 | `test_image2id_composites_la_and_pa_onto_white[LA]`; `test_image2id_composites_la_and_pa_onto_white[PA]`; `test_image2id_scales_wide_samples_to_eight_bits[I;16-0-32896-0-128]`; `test_image2id_scales_wide_samples_to_eight_bits[I;16B-0-32896-0-128]`; `test_image2id_scales_wide_samples_to_eight_bits[I-1000-3000-0-255]`; `test_image2id_scales_wide_samples_to_eight_bits[F--1.5-2.5-0-255]` (6 failed, 26 deselected) |
| M10b: no RGB retry after a failed JPEG save | `base64_image.py` | R2-4 | `test_image2id_retries_a_mode_jpeg_cannot_write_as_rgb[RGBa]`; `test_image2id_retries_a_mode_jpeg_cannot_write_as_rgb[HSV]`; `test_image2id_retries_a_mode_jpeg_cannot_write_as_rgb[LAB]` (3 failed, 1 passed, 28 deselected) |
| M11: RGBA composited onto white like LA | `base64_image.py` | C11 | `test_image2id_stores_todays_bytes_for_modes_that_encode_today[RGBA]` (1 failed, 7 passed, 24 deselected) |
| M11b: CMYK converted to RGB | `base64_image.py` | C11 | `test_image2id_stores_todays_bytes_for_modes_that_encode_today[CMYK]` (1 failed, 7 passed, 24 deselected) |
| M12: text path change: ordinals start at 1 | `naive.py` | C12 | `test_c12_an_image_free_book_chunks_exactly_as_the_section_path` (1 failed, 24 deselected) |
| M12b: text path change: an image-free item's sections stripped and given a trailing space | `epub_parser.py` | C12 | `test_c12_an_image_free_book_chunks_exactly_as_the_section_path` (1 failed, 24 deselected) |
| M13: item decoded as latin-1 instead of decode_text | `epub_parser.py` | R2-9 | `test_r2_9_an_image_free_item_in_a_book_with_images_parses_as_today` (1 failed, 24 deselected) |
| M16: context ignored | `naive.py` | C16 | `test_c16_context_reaches_every_image_of_a_run` (1 failed, 24 deselected) |
| M16b: context stops at images (PDF page-bucket walk) | `naive.py` | C16 | `test_c16_context_reaches_every_image_of_a_run` (1 failed, 24 deselected) |
| M17: marker placed inside the table | `epub_parser.py` | C17 | `test_c17_an_image_in_a_table_precedes_the_intact_table` (1 failed, 24 deselected) |
| MR23: every captionless image of a run takes the fallback text | `naive.py` | R2-3 | `test_r2_3_in_a_captionless_run_only_the_first_image_takes_the_preceding_text` (1 failed, 24 deselected) |
| MR24: zero-size check removed | `epub_parser.py` | R2-4 | `test_r2_4_a_zero_size_image_is_not_stored` (1 failed, 24 deselected) |
| MR27a: outside-body check removed | `epub_parser.py` | R2-7 | `test_r2_7_an_image_outside_the_body_is_counted` (1 failed, 24 deselected) |
| MR27b: split pattern without the closing delimiter (close char leaks) | `epub_parser.py` | R2-7 | `test_r2_7_no_marker_leaks_into_any_chunk_field` (1 failed, 24 deselected) |
| MR27c: marker without surrounding spaces, loose text glued (substring split still holds) | `epub_parser.py` | R2-7 | `test_r2_7_a_marker_glued_to_loose_text_survives_a_tiny_budget` (1 failed, 1 passed, 23 deselected) |
| LAB-M1: M1 on the copy, manifest re-recorded | `naive.py` | C14, C15 | `test_epub_every_image_is_its_own_image_chunk` (`[] != ['figure 0', 'figure 1', 'figure 2']`); `test_epub_region_units_from_the_real_parse_one_per_image_chunk` (`0 != 3`) (2 failed) |

### First pass survivors and the pins that were strengthened

The first pass (same table, pins before strengthening) left three mutants alive; each pin was strengthened, the
whole table re-run, and every mutant above is red on the final pins.

- M6c (fallback order swapped): the C6 cases had no text after the image, so "following before preceding" fell back
  to the preceding text anyway. The C6 cases now have text on both sides (first pass: 7 passed).
- M10 (LA/PA and wide-sample branches removed): the RGB retry rescued `I;16`/`I` at the extremes (0 and 65535 clip to
  black and white). The pin now uses a mid-grey 16-bit value (32896 -> 128) and an `I` range of 1000..3000 (first
  pass: only `LA`, `PA`, `F` red).
- MR27c (marker without the surrounding spaces): no pin exercised an oversized loose-text atom glued to a marker.
  New pin `test_r2_7_a_marker_glued_to_loose_text_survives_a_tiny_budget` (chunk size 1, 40 glued characters): without
  the spaces `_split_oversized_block` cuts the marker into character windows (probe in the lab: the marker became
  single-character pieces) and the image is lost.

M10b leaves one test green by design: `test_image2id_fails_closed_when_the_rgb_retry_fails_too` (`La`) fails closed
with or without the retry.

After the final table two cosmetic vendored edits landed (a docstring re-wrap in `epub_parser.py`; `Image.fromarray`
without the mode argument recent Pillow deprecates, the array's `uint8` dtype gives `L`). The vendored pin files were
re-run (25 and 32 passed) and M10, M10b, M11, M11b re-run on them with the same red tests.

## Fix round after diff review r1 (`review_p2_diff_r1.md`, F1-F6)

| Finding | Fix | Pin | Mutation | Observed red |
|---|---|---|---|---|
| F1 | `parse_with_images` reads every tag's caption in a pre-pass, before any marker goes in | `test_f1_captions_are_read_before_markers_go_in` (images inside a figcaption: captions `First`, `Caption`, `Caption`; no marker character in any chunk field) | MF1: caption read in the placement loop (after earlier markers) | `test_f1_captions_are_read_before_markers_go_in` |
| F2 | the file-name/stem filter applies to `alt`/`title` only | new C6 case `<figure><img src="pic.png"/><figcaption>Pic</figcaption></figure>` -> `Pic` | MF2: filter applied to the figcaption too | `test_c6_caption_sources_in_order[...<figcaption>Pic</figcaption>...-Pic]` |
| F3 | fallback text and context walk use prose entries only (a table's HTML, appended after its item's prose, is skipped) | `test_f3_the_fallback_skips_a_table_that_ends_the_previous_item` (with and without context) | MF3: table HTML counted as prose | `test_f3_the_fallback_skips_a_table_that_ends_the_previous_item` |
| F4 | when the fallback took the preceding prose entry, `upper` walks from the entry before it (a following-entry fallback starts `lower` after it) | `test_f4_context_does_not_repeat_the_fallback_section` | MF4: `upper` walks from the fallback entry itself | `test_f4_context_does_not_repeat_the_fallback_section` |

The whole table above was re-run on the fixed code (M6a, M6b and M6c re-pointed at the rewritten `_caption` and fallback
lines): all 30 mutants red.

F5, C12 wording: C12 holds as "identical to the section path except gap-free ordinals". The old `tokenize_chunks`
skipped a whitespace-only merged chunk but consumed its ordinal; `_epub_chunks` skips it without consuming one, so for an
image-free EPUB whose delimiter makes `naive_merge` emit such a chunk (the backtick-delimiter path), the pseudo-pages and
chunk ids after it shift by one. Pseudo-pages stay unique 1..n; harmless for retrieval. The C12 pin uses a delimiter
that emits none.

F6, memory bound: the parse runs in the ingestor container, `mem_limit: 12g` (12 GiB, `docker/compose.go-app.yml`,
`docker inspect` 12884901888), shared with the Go ingestor process. Measured peak RSS of one book's parse + encode
(`post_fix.py`, one process per book): at most 1,985 MiB (Fromm Gesamtausgabe), of which about 1,510 MiB is the import
baseline; the largest increment is under 500 MiB.

Reach after the fix: the image-chunk texts of the naive branch were compared book by book, committed tree
(`4dfd63590`) against the fixed tree (scratch script, same dataset config as `post_fix.py`). 80 image texts change on
two books, all F3 (the old text was table HTML): Acupuncture Physical Medicine 79 (the book has no prose entry at all,
every section is a table, so these become empty text: empty 212 -> 291, preceding 79 -> 0, longest empty run 12 ->
132), Western Herbs According to TCM 1 (table HTML -> the preceding prose; coverage counts unchanged). F1 and F2 change
no image text on the 29 books. `post_fix.py` was re-run for those two books and their lines replaced in
`post_fix.jsonl` / `post_fix_table.txt`; the other 27 books' image texts are unchanged.

## Diff review r2 follow-up (main session)

Review r2 (`review_p2_diff_r2.md`, verdict SHIP) left three Low items.

| Item | Change | Pin | Mutant | Result |
|---|---|---|---|---|
| R2-1 | Table HTML is recognized by `_TABLE_HTML_RE` (`<table` followed by whitespace or `>`, ending in `</table>`), not by a `<table` prefix, so prose such as `&lt;table is …` stays prose | `test_r2_1_prose_that_starts_like_a_table_tag_stays_prose` | prefix check restored | red (`['Next item.']`) |
| R2-3 | (no code change) the `below += 1` step for a leading image's context gets its pin | `test_r2_3_a_leading_image_context_starts_below_the_following_section` | `below += 1` → `pass` | red (`Following section.` repeated) |
| R2-2 | Recorded, not changed: in text P, captionless image 1, table, captionless image 2, both images take P as text (the table is skipped). It adds to the captionless-fallback duplicate-text risk; at most 1 image on the 29 books has the shape. | — | — | — |

Lab image, on a copy: `test_epub_images.py` + `test_epub_parser.py` + `test_base64_image.py` + every `test_naive_*.py` under `test/unit_test/rag` → 142 passed. Host `test_vendor`/`test_canonical`/`test_canonical_index_vision` → 113 passed, 14 skipped. `vendor_tool.py verify` → verified true. Manifest records for `naive.py` and `test_epub_images.py` re-recorded with `record_lab_changes` (fork digests kept).
