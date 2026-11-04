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

## P2b (2026-11-04): captionless EPUB images where vision indexes, and the skipped-region report

Design `p2b_crowding_design.md` r4 (cells P1-P10f, section 4). Same method as above: every mutant is one or more
textual replacements on a scratch copy of the worktree's `vision_sidecar/` (each asserted to match exactly once; a
mutated vendored file re-recorded in the copy's manifest so the lab loader sees no byte drift); the worktree was never
mutated. Runners: vendored pytest in the lab image (vendor tree copied to `/tmp` in the container), lab `unittest` in
the lab image with the copy mounted read-only at `/sidecar` (README recipe plus the minimal
`/lab-assets/conf`), host pytest for the serializer cells, and Go through `docker/go-lab-test.sh` with the mutated file
overlaid read-only (`BUILDER_EXTRA`). The existing fallback pins (`test_c6_caption_sources_in_order` fallback cases,
`test_c6_a_leading_…`, `test_r2_3_…`, `test_f3_…`, `test_f4_…`, `test_r2_1_…`, `test_c9_…`) are the off half
(key absent) and stay unchanged.

### Shapes and pins

| Cell | Input shape | Path | Pin |
|---|---|---|---|
| P1 | P, captionless image, P; context 0; key on | gated branch | `test_p1_a_captionless_image_keeps_empty_text_where_vision_indexes` |
| P1-off | same, key absent | fallback | `test_c6_caption_sources_in_order[<img src="pic.png"/>-Preceding section.]` (unchanged) |
| P2 | on; 3-sentence preceding section, each sentence over the budget; context 8 | context walk from `prose_before` | `test_p2_context_on_a_captionless_image_takes_the_neighbouring_sentences_only` |
| P2b | on; one-sentence 30+ token section, run of 2; context 8 | whole-part rule (fact 3, documented) | `test_p2b_a_one_sentence_section_is_repeated_whole_into_every_image_of_a_run` |
| P3 | on; captionless run of 3 between prose | | `test_p3_every_image_of_a_captionless_run_keeps_empty_text` |
| P3b | on; P, image, table (own item), image | R2-2 shape | `test_p3b_a_table_between_two_captionless_images_leaves_both_empty` |
| P3c | on; C9 fixture | drop + captionless counts | `test_p3c_drops_and_captionless_images_are_both_counted_where_vision_indexes` ("2 of 2"; `test_c9_…` keeps "1 of 2") |
| P4 | on; leading image; context 0 and 8 over a following section of 5 short sentences | `prose_before == 0` | `test_p4_a_leading_captionless_image_takes_no_section_and_bounded_context` |
| P5 | on; table-only item, then image + prose; context 0 and 64 | `_TABLE_HTML_RE` | `test_p5_a_table_only_item_before_the_image_is_no_context` |
| P5b | on; `&lt;table …` prose, then image; context 64 | R2-1 predicate | `test_p5b_prose_that_starts_like_a_table_tag_is_context` |
| P6 control | on; alt+title, title, figcaption, alt = file name; C16 run with context 16 | caption path | `test_p6_captions_are_unchanged_where_vision_indexes` (4), `test_p6_context_reaches_every_captioned_image_of_a_run_where_vision_indexes` |
| P6b | on; captionless image, context 8, prose both sides | counting rule | `test_p6b_a_captionless_image_with_context_text_is_not_counted_as_textless` |
| P7a | lab parse mode, `epub_bytes(2, captionless={1})`, KB `{enable_vision_rag, vision_adaptive_scope}` | `canonical.compute` → `chunk_builder` merge → `naive.chunk` | `P2bLabTests.test_p7a_the_captionless_image_has_empty_text_where_the_dataset_flag_is_on` |
| P7a-twin | same, flag and model ref in the task's `parser_config`, KB `{}` | | `P2bLabTests.test_p7a_twin_the_document_flag_with_an_unset_dataset_key_is_on` |
| P7a-off | same, KB `{}`, no flag | | `P2bLabTests.test_p7a_off_without_the_flag_the_fallback_text_stays` |
| P7b | the P7a chunks through the real `EmbeddingService.embed_chunks` (stub encoder) | PB-3 | `P2bLabTests.test_p7b_the_empty_text_chunk_is_stored_without_text_vectors` |
| P7c | the P7a chunks through the real `build_vision_points` (C15 harness) | region units | `P2bLabTests.test_p7c_the_empty_text_chunk_gets_its_region_unit` |
| P7d | the real `ci.index` on the P7a chunks, vision admitted | `vision_decision` through `vision_sidecar_required` | `P2bLabTests.test_p7d_the_index_decision_admits_the_flagged_epub_and_builds_the_region_unit` |
| P8a-d | doc/KB combinations (KB on + doc without keys; KB on + doc adaptive false; KB on + doc opt-out; doc on + KB `{}`; text-only) | both merge sites | `test_p8_the_vision_key_at_both_merge_sites_equals_the_gate` (5 cases) |
| P8c (chunker) | opted-out document's merged key through `naive.chunk` | fallback, no message | `test_p8c_an_opted_out_epub_keeps_the_fallback_text_and_no_message` |
| P8e | legacy `build_chunks` and refactored `run_chunking` on the same task | both sites | same test as P8a-d (asserts each site) |
| P8f | three tasks, both sites | write order | `test_p8f_the_key_lives_on_the_merged_copy_never_on_the_task` |
| P9 | `Runner.Run` with distinct doc and dataset configs | `runner.go` plan/parse/index | Go `TestPlanAndRangeTasksCarryTheSameConfigs` |
| P10a | 3 region chunks, the captionless one's image None | `_load_region_vision_units` | `test_p10a_a_skipped_region_image_is_counted` |
| P10b | `run_vision_sidecar` with 1 skip; with none; 23 of 25 skipped | message, WARNING, return, 20-id cap | `test_p10b_a_skip_is_reported_logged_and_returned`, `test_p10b_no_skip_reports_nothing_and_returns_zeros`, `test_p10b_the_warning_names_at_most_twenty_img_ids` |
| P10c | real `ci.index`, real Gateway against a loopback double: both objects valid; captionless object zero-length; undecodable; EPUB without images | `canonical_index` → `serialize_index_result` | `P2bLabTests.test_p10c_the_result_counts_the_skipped_region_images` ({2,0,0}, {2,1,1}, {2,1,1}, {0,0,0}) |
| P10c-miss | same, captionless object absent (404) | `SideEffectDenied` escapes `id2image` | `P2bLabTests.test_p10c_miss_a_missing_object_fails_the_range` (`gateway_refused`) |
| P10c-empty | vision admitted, no chunks | early return | host `RegionSkipResultTests.test_p10c_empty_an_empty_vision_range_has_no_field`; Go `TestValidateIndexResultVisionRegionSkips` (empty-range half) |
| P10c (serializer) | report present/missing/None/malformed, text-only with field | presence rule, shape | host `RegionSkipResultTests` (4 tests) |
| P10d | Go `Run` with skipped 1, skipped 2 without progress, skipped 0 | `regionSkipReport` | Go `TestRunnerReportsSkippedRegionImages` |
| P10d-val | missing, extra key, missing key, inequalities, negatives, fractional, string, null | `validateIndexResult` | Go `TestValidateIndexResultVisionRegionSkips` |
| P10e | `testdata/go_vision_index_result.json` (the P10c skip run, serialized by the sidecar) | cross-boundary | lab `P2bLabTests.test_p10e_the_result_is_what_go_validates`; Go `TestValidateIndexResultAcceptsTheSidecarsVisionResult` |
| P10f | all region images skipped; insert failure after a skip; encoder failure after a skip | emission in `build_vision_points`, failure-text prefix | `test_p10f_all_skipped_reports_before_the_failure_and_leads_the_error`, `test_p10f_a_later_failure_text_leads_with_the_skip_count`, `test_p10f_an_encode_failure_after_the_skip_is_reported_after_the_skip` |

### Mutations (all re-run on the final code; logs in the session scratchpad `p2b/mutants/`)

| Cell | Mutation | File | Red test(s) | Output line |
|---|---|---|---|---|
| P1, P2 (a), P3, P3b, P3c, P4 | fallback always (`and not vision_indexes` dropped) | `naive.py` | `test_p1_…`, `test_p2_…`, `test_p3_…`, `test_p3b_…`, `test_p3c_…`, `test_p4_…` | 6 failed, 40 deselected |
| P1-off | fallback block deleted (A unconditional: `if False and …`) | `naive.py` | `test_c6_caption_sources_in_order` (3 fallback cases), `test_c6_a_leading_…` | 4 failed, 4 passed |
| P7a-off | same, lab boundary | `naive.py` | `P2bLabTests.test_p7a_off_without_the_flag_the_fallback_text_stays` | FAILED (failures=1) |
| P2 (b), P4 (context), P5, P6 | context ignored (`if image_context_size:` → `if False:`) | `naive.py` | `test_p2_…`, `test_p4_…`, `test_p5_…` (+3 more, incl. the P6 context twin) | 6 failed, 4 passed |
| P2b | a part whose prospective size exceeds the budget is rejected before it is appended | `naive.py` | `test_p2b_…` | 1 failed, 45 deselected |
| P2b | the part truncated to the budget | `naive.py` | `test_p2b_…` | 1 failed, 45 deselected |
| P4 | lower bound dropped | `naive.py` | `test_p4_…` | 1 failed, 45 deselected |
| P5 | MF3: table HTML counted as prose | `naive.py` | `test_p5_…` | 1 failed, 1 passed |
| P5b | prefix check restored (`startswith("<table")`) | `naive.py` | `test_p5b_…` | 1 failed, 45 deselected |
| P6 | M6a: title before alt | `epub_parser.py` | `test_p6_captions_are_unchanged_where_vision_indexes[…alt="Alt text" title="Title text"…]` | 1 failed, 4 passed |
| P6 | M6b: a file-name alt is a caption | `epub_parser.py` | `test_p6_captions_are_unchanged_where_vision_indexes[<img src="pic.png" alt="pic.png"/>-]` | 1 failed, 4 passed |
| P6 | M16b-like: context dropped next to a neighbouring image | `naive.py` | `test_p6_context_reaches_every_captioned_image_of_a_run_where_vision_indexes` | 1 failed, 4 passed |
| P6 | (survived, discarded) no context after the run's first image: a no-op for captioned runs, where `run_first` holds for every image; replaced by the row above | `naive.py` | none | 5 passed |
| P6b | count by `not caption` | `naive.py` | `test_p6b_…` | 1 failed, 45 deselected |
| P7a | merge removed in `chunk_builder` (lab path) | `chunk_builder.py` | `P2bLabTests.test_p7a_the_captionless_image_…`, `test_p7a_twin_…` | FAILED (failures=2) |
| P7a | M5 at the boundary: an empty-text image chunk is dropped | `naive.py` | `P2bLabTests.test_p7a_the_captionless_image_…` | FAILED (failures=1) |
| P7a-twin, P8d | KB-only read (`parser_config={}`) | `task_executor.py` | lab `test_p7a_twin_…`; vendored `test_p8_…[P8c]`, `[P8d]`, `test_p8c_an_opted_out_epub_…` | FAILED (failures=1); 3 failed, 6 passed |
| P7b | PB-3 filter removed | `embedding_service.py` | `P2bLabTests.test_p7b_…` | FAILED (failures=1) |
| P7c | `_region_chunk_candidates` skips empty text | `task_executor.py` | `P2bLabTests.test_p7c_…` | FAILED (failures=1) |
| P7d | `vision_sidecar_required` inverted alone | `task_executor.py` | `P2bLabTests.test_p7d_…` (`['BoundaryError', 'vision_inputs', …]`) | FAILED (failures=1) |
| P8a | merge reads the doc snapshot (`kb_parser_config={}`) | `task_executor.py` | `test_p8_…[P8a]`, `[P8b]` | 2 failed, 7 passed |
| P8b | doc value preferred over the KB | `task_executor.py` | `test_p8_…[P8b]` | 1 failed, 8 passed |
| P8c | opt-out ignored | `task_executor.py` | `test_p8_…[P8c]`, `[P8d]`, `test_p8c_an_opted_out_epub_…` | 3 failed, 6 passed |
| P8e | legacy site skipped | `task_executor.py` | `test_p8_…` (5), `test_p8f_…` (3) | 8 failed, 1 passed |
| P8e | refactored site skipped | `chunk_builder.py` | `test_p8_…` (5), `test_p8f_…` (3) | 8 failed, 1 passed |
| P8f | attach before the OCR merge (onto `merge_table`'s return, the task's own dict) | `task_executor.py` | `test_p8f_…[doc1-kb1]`, `[doc2-kb2]` (the `{}` case: `merge_table` returns a fresh `{}`) | 2 failed, 1 passed |
| P9 | `forkTask` built from swapped configs | `runner.go` | `TestPlanAndRangeTasksCarryTheSameConfigs` | `runner_test.go:699: task 0: parser_config map[dataset_only:kb …]` |
| P9 | `planConfigs` read a second time with another input (`planConfigs(profile, nil)`) | `runner.go` | `TestPlanAndRangeTasksCarryTheSameConfigs` | `runner_test.go:699` |
| P10a, P10c | the skip records nothing | `task_executor.py` | `test_p10a_…`, `test_p10b_…` (2), `test_p10f_…` (3); lab `test_p10c_…` ({2,0,0}) | 6 failed, 1 passed; FAILED (failures=1) |
| P10b | message only when `skipped == candidates` | `task_executor.py` | `test_p10b_a_skip_…`, `test_p10b_the_warning_…` | 2 failed, 1 passed |
| P10b | WARNING removed | `task_executor.py` | `test_p10b_a_skip_…`, `test_p10b_the_warning_…` | 2 failed, 1 passed |
| P10b | message emitted at zero | `task_executor.py` | `test_p10b_no_skip_…` | 1 failed, 2 passed |
| P10b (R3-5) | id cap 20 → 25 | `task_executor.py` | `test_p10b_the_warning_names_at_most_twenty_img_ids` | 1 failed, 2 passed |
| P10c | field omitted from the outcome | `canonical_index.py` | lab `test_p10c_…` | FAILED (failures=1) |
| P10c-miss | `SideEffectDenied` caught in `id2image` (`except BaseException`) | `base64_image.py` | lab `test_p10c_miss_…` | FAILED (failures=1) |
| P10c-empty | presence "whenever `vision_model_config` is set" (Python) | `canonical_index.py` | host `test_p10c_empty_an_empty_vision_range_has_no_field` | 1 failed, 3 passed |
| P10c-empty | presence "whenever `VisionModelConfig` is set" (Go) | `index.go` | `TestValidateIndexResultVisionRegionSkips` | `index_test.go:477: empty vision range without the field` |
| P10c (shape) | report validity check dropped (Python) | `canonical_index.py` | host `RegionSkipResultTests` | 11 failed, 4 passed (subtests) |
| P10d | report dropped from the step (`return ""`) | `runner.go` | `TestRunnerReportsSkippedRegionImages` | `runner_test.go:737: step … does not carry the skip count` |
| P10d | appended at 0 | `runner.go` | `TestRunnerReportsSkippedRegionImages` | `runner_test.go:772: … reports a skip of zero` |
| P10d | WARN downgraded to debug | `runner.go` | `TestRunnerReportsSkippedRegionImages` | `runner_test.go:742: 0 skip warnings` |
| P10d-val | key not added to the field list | `index.go` | `TestValidateIndexResultVisionRegionSkips`, `TestValidateIndexResultAcceptsTheSidecarsVisionResult` | `index_test.go:469`, `:529` |
| P10d-val | inequality check dropped | `index.go` | `TestValidateIndexResultVisionRegionSkips` | `index_test.go:502: without text over skipped`, `skipped over candidates` |
| P10d-val | exact-object check dropped | `index.go` | `TestValidateIndexResultVisionRegionSkips` | `index_test.go:502: missing key`, `null count` |
| P10e | Go renames the field (json tag) | `index.go` | both Go tests above | `index_test.go:529` |
| P10e | Python renames the field | `canonical_index.py` | lab `test_p10e_…` (serializer refuses, no result) | FAILED (errors=1) |
| P10f | emission moved after the empty-points checks (lost on the raise) | `task_executor.py` | `test_p10f_all_skipped_…`, `test_p10f_an_encode_failure_…` | 2 failed, 1 passed |
| P10f | emission moved to right after `build_vision_points` returns | `task_executor.py` | `test_p10f_an_encode_failure_after_the_skip_…` | 1 failed, 2 passed |
| P10f | prefix dropped from the all-skipped `RuntimeError` | `task_executor.py` | `test_p10f_all_skipped_…` | 1 failed, 2 passed |
| P10f | prefix dropped from the handler's `-1` text | `task_executor.py` | `test_p10f_a_later_failure_…`, `test_p10f_an_encode_failure_…` | 2 failed, 1 passed |

Note on the design's `:1718`: the `TaskCanceledException` handler of `run_vision_sidecar` emits no `-1` text, so the
prefix applies to the `Exception` handler's text (`Vision indexing failed: <skip count>; <error>`), the insert-error
text and the all-skipped `RuntimeError`; the lab's own `Vision indexing failed: {error}` (`canonical_index.py`), the
last negative message and so the fork-failure text, carries the count only when the raised error does (the
all-skipped case).

### Reach (section 5), `p2_rc49_reach/post_fix.py` re-run on the 29 books in the lab image

`post_fix.py` sets `epub_vision_indexes` per book from `docs.tsv` (TCM on, Psychology off). `post_fix_table_r2.txt`
and `post_fix_r2.jsonl` keep the previous run.

| Expectation | Observed |
|---|---|
| TCM `prec` 1,353 → 0 on all 21 books | 1,353 → 0; 0 books with `prec` > 0 |
| TCM `empty` 335 → 1,688 | 335 → 1,688 |
| 14 TCM books change text | 14 |
| 15 TCM books carry the message | 6 → 15 |
| `longest_empty_run` rises | rises on 14 books, max 132 → 419 (Potent Points) |
| Psychology unchanged (44 `prec`, 2 `empty`, 2 message books) | 44, 2, 2; no book changes |
| `found`/`stored`/`txt_bef`/`txt_aft`/`chunks`/`objects`/`inTab`/`inline` identical | identical on all 29 (also `not_stored`, `encode_fail`) |

### Diff review r1 fix round (`review_p2b_diff_r1.md`, SHIP WITH FIXES)

- **F1** (`canonical_index.py`): the index wrapper re-emits `Vision indexing failed: {error}` only when the recorder
  holds no failure yet. Preconditions checked in code: `recorder.check()` runs after the text insert, so the recorder is
  clean when the vision step starts; the TOC thread running beside it emits no negative progress
  (`_build_toc`/`run_toc_from_text` pass only positive messages); `run_vision_sidecar`'s `except Exception` handler emits
  its own `-1` text before re-raising, and an Exception that left without one (its `TaskCanceledException` branch)
  still gets the wrapper's text because the guard is then false. The earlier pin
  `FailureMessageTests.test_the_last_negative_message_wins` (P1 design P8), which asserted the wrapper's text
  overwrote the step's own, protected the superseded behaviour: it is renamed
  `test_the_vision_steps_own_negative_message_is_kept` and inverted. A new `test_the_last_negative_message_wins`
  pins last-wins on `ProgressRecorder` directly, so the P1 "first message kept" mutant stays killed.
- **F2** (`task_executor._load_region_vision_units`): `candidates` is set before the loop and `skipped` /
  `skipped_without_text` are incremented inside `if image is None:`; the WARNING stays after the loop. Pin chosen:
  the fork-side equivalent. In the lab, a missing object raises `SideEffectDenied`, a BaseException that bypasses both
  handlers, so no failure text exists on that path (it still fails the range as `gateway_refused`, P10c-miss).
  The pin therefore raises an Exception in a later loop iteration instead.

| Cell | Mutation | File | Red test(s) | Output line |
|---|---|---|---|---|
| F1 (lab) | guard removed (wrapper always re-emits) | `canonical_index.py` | lab `P2bLabTests.test_p10f_lab_the_failure_text_keeps_the_skip_count_after_a_later_failure` (the all-skipped text pin `test_p10f_lab_the_all_skipped_failure_text` stays green: both texts are equal there) | `- Vision indexing failed: encoder down`; FAILED (failures=1) of 2 |
| F1 (host) | guard removed | `canonical_index.py` | `FailureMessageTests.test_the_vision_steps_own_negative_message_is_kept` | `'Vision indexing failed: late' != 'vision trouble'`; 1 failed, 5 passed |
| P8 (P1 design) | `record_failure_message` keeps the first text | `canonical.py` | `FailureMessageTests.test_the_last_negative_message_wins` | 1 failed, 5 passed |
| F2 | counters incremented after the loop (from a list), not per skip | `task_executor.py` | `test_p10_a_later_failure_in_the_region_loop_keeps_the_earlier_skips` | `['Vision indexing failed: storage down']`; 1 failed, 7 passed |
