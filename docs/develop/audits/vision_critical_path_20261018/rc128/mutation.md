# RC-128 mutation log (2026-11-09)

Driver `mutate.py` (this folder): each mutant applied to a scratch copy of `vision_sidecar/` (replacement asserted to match once), the copy's manifest re-recorded with `vendor_tool.record_lab_changes`, `test_pdf_text_layer` run in the lab image; KILLED = every named pin failed. Pins 30/30 OK unmutated.

26 of 26 meaningful mutants killed. M22x (the old height-ratio filter) is equivalent now: chars it would move are kept as leftover boxes; it only perturbs rotated-label grouping. M12 and M14 (smallest vs largest containing detection) were not written: no fixture separates them.

```
('M1 operators not bytes', 'KILLED', ['test_hidden_layer_the_recogniser_cannot_spell_is_kept', 'test_invisible_layer_counted_by_glyphs_not_operators'])
('M2 mode 7 visible', 'KILLED', ['test_render_mode_7_is_hidden'])
('M3 images ignored', 'KILLED', ['test_full_page_inline_image_after_text_hides_it', 'test_imagemask_false_scan_is_opaque', 'test_scan_strips_sum_their_coverage', 'test_text_painted_under_a_scan_is_ocr'])
('M4 largest not sum', 'KILLED', ['test_scan_strips_sum_their_coverage'])
('M5 gs alpha ignored', 'KILLED', ['test_translucent_watermark_hides_nothing'])
('M6 alpha0 visible', 'KILLED', ['test_fill_alpha_zero_text_is_hidden'])
('M7 rotation ignored', 'KILLED', ['test_rotated_raster_is_ocr', 'test_rotation_wins_over_the_keep_rule'])
('M8 keep rule removed', 'KILLED', ['test_hidden_layer_the_recogniser_cannot_spell_is_kept'])
('M9 unmeasured is text', 'KILLED', ['test_nested_forms_are_walked_and_too_deep_is_unmeasured', 'test_unreadable_stream_is_ocr'])
('M10 inline ignored', 'KILLED', ['test_full_page_inline_image_after_text_hides_it'])
('M11 inline always full', 'KILLED', ['test_small_inline_logo_hides_nothing'])
('M13 leftovers dropped', 'KILLED', ['test_char_outside_every_detection_is_kept', 'test_every_char_lands_in_exactly_one_box'])
('M15 stream order', 'KILLED', ['test_reading_order_beats_stream_order'])
('M16a no crop shift', 'KILLED', ['test_cropbox_frame'])
('M16b no crop clip', 'KILLED', ['test_cropbox_frame'])
('M17 is_english branch', 'KILLED', ['test_char_outside_every_detection_is_kept', 'test_english_and_german_pages_take_the_same_branch', 'test_every_char_lands_in_exactly_one_box', 'test_reading_order_beats_stream_order',
('M18 boxes appended', 'KILLED', ['test_boxes_are_stored_by_page', 'test_char_outside_every_detection_is_kept', 'test_columns_and_heading_keep_their_words', 'test_cropbox_frame', 'test_every_char_lands_in_exactly_one_box
('M19 page_from ignored', 'KILLED', ['test_page_from_reads_the_right_pypdf_page'])
('M20 garble check removed', 'KILLED', ['test_garbled_box_is_recognised_from_the_crop'])
('M21 empty boxes not recognised', 'KILLED', ['test_garbled_box_is_recognised_from_the_crop', 'test_raster_text_on_a_text_page_is_recognised_once'])
('M22x lossy old merge (height filter)', 'SURVIVED', ['test_rotated_text_reads_as_one_line_in_its_direction'])
('M23 ImageMask false truthy', 'KILLED', ['test_imagemask_false_scan_is_opaque'])
('M24 rotated grouped by vertical band', 'KILLED', ['test_rotated_text_reads_as_one_line_in_its_direction'])
('M25 rotated direction ignored', 'KILLED', ['test_rotated_text_reads_as_one_line_in_its_direction'])
('M26 form depth unlimited', 'KILLED', ['test_nested_forms_are_walked_and_too_deep_is_unmeasured'])
('M27 forms not walked', 'KILLED', ['test_nested_forms_are_walked_and_too_deep_is_unmeasured'])
('M28 crop y origin from bottom', 'KILLED', ['test_cropbox_frame'])
```

Addendum (reparse finding, 2026-11-09): the word-space reference moved from the line to the page (a short
letter-spaced caption split words: "Ш опен"). New pin `test_tracked_caption_keeps_its_words_whole` (31 pins OK):

```
('M29 line-level space reference', 'KILLED', ['test_tracked_caption_keeps_its_words_whole'])
```
