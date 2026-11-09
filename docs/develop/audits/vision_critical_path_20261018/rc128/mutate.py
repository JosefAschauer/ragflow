"""RC-128 mutation run: each mutant on a scratch copy of the worktree sidecar; the named pins must fail."""
import json, shutil, subprocess, sys
from pathlib import Path
WT = Path("/home/jo/rf/ragflow_go-rc128/vision_sidecar")
SCR = Path(sys.argv[1])
PP = "deepdoc/parser/pdf_parser.py"; TP = "deepdoc/parser/text_provenance.py"
M = [
 ("M1 operators not bytes", TP, "            total += event[1]\n            if event[2] or covered_after >= IMAGE_BACKED_COVERAGE:\n                hidden += event[1]", "            total += 1\n            if event[2] or covered_after >= IMAGE_BACKED_COVERAGE:\n                hidden += 1", ["test_invisible_layer_counted_by_glyphs_not_operators"]),
 ("M2 mode 7 visible", TP, "HIDDEN_RENDER_MODES = (3, 7)", "HIDDEN_RENDER_MODES = (3,)", ["test_render_mode_7_is_hidden"]),
 ("M3 images ignored", TP, "            if event[0] == \"image\":\n                covered_after += event[1]", "            if event[0] == \"image\":\n                covered_after += 0", ["test_text_painted_under_a_scan_is_ocr", "test_scan_strips_sum_their_coverage", "test_full_page_inline_image_after_text_hides_it"]),
 ("M4 largest not sum", TP, "                covered_after += event[1]", "                covered_after = max(covered_after, event[1])", ["test_scan_strips_sum_their_coverage"]),
 ("M5 gs alpha ignored", TP, "return state[\"ca\"] >= 1 and not state", "return not state", ["test_translucent_watermark_hides_nothing"]),
 ("M6 alpha0 visible", TP, " or state[\"ca\"] <= 0\n", "\n", ["test_fill_alpha_zero_text_is_hidden"]),
 ("M7 rotation ignored", TP, "    if raster_rotated:\n        return", "    if False:\n        return", ["test_rotated_raster_is_ocr", "test_rotation_wins_over_the_keep_rule"]),
 ("M8 keep rule removed", TP, "        if not representable(text):", "        if False:", ["test_hidden_layer_the_recogniser_cannot_spell_is_kept"]),
 ("M9 unmeasured is text", TP, "        return {\"source\": \"ocr\", \"reason\": \"unmeasured\"", "        return {\"source\": \"text\", \"reason\": \"unmeasured\"", ["test_unreadable_stream_is_ocr"]),
 ("M10 inline ignored", TP, "            elif operator == b\"INLINE IMAGE\":", "            elif operator == b\"NO INLINE\":", ["test_full_page_inline_image_after_text_hides_it"]),
 ("M11 inline always full", TP, "                    self.events.append((\"image\", self._coverage(state[\"ctm\"])))\n            elif operator == b\"Do\":", "                    self.events.append((\"image\", 1.0))\n            elif operator == b\"Do\":", ["test_small_inline_logo_hides_nothing"]),
 ("M13 leftovers dropped", PP, "        extra = self._assign_chars(chars, bxs, pagenum)\n", "        extra = self._assign_chars(chars, bxs, pagenum) and []\n", ["test_char_outside_every_detection_is_kept"]),
 ("M15 stream order", PP, ["                ordered.append(sorted(line, key=lambda c: c[\"x0\"]))", "key=lambda c: (across(c), c[along]))"], ["                ordered.append(list(line))", "key=lambda c: round(across(c)))"], ["test_reading_order_beats_stream_order"]),
 ("M16a no crop shift", PP, "                c[\"x0\"] -= cx0\n", "", ["test_cropbox_frame"]),
 ("M16b no crop clip", PP, "                if c[\"x1\"] <= cx0 or c[\"x0\"] >= cx1 or c[\"bottom\"] <= ctop or c[\"top\"] >= cbottom:\n                    continue\n", "", ["test_cropbox_frame"]),
 ("M17 is_english branch", PP, "                chars = self.page_chars[i] if source == \"text\" else []", "                chars = self.page_chars[i] if source == \"text\" and not self.is_english else []", ["test_english_and_german_pages_take_the_same_branch"]),
 ("M18 boxes appended", PP, "        self.boxes[pagenum - 1] = bxs\n", "        self.boxes.append(bxs)\n", ["test_boxes_are_stored_by_page"]),
 ("M19 page_from ignored", PP, "reader.pages[page_from + pi]", "reader.pages[pi]", ["test_page_from_reads_the_right_pypdf_page"]),
 ("M20 garble check removed", PP, "            if total_count > 0 and garbled_count / total_count >= 0.5:", "            if False:", ["test_garbled_box_is_recognised_from_the_crop"]),
 ("M21 empty boxes not recognised", PP, "        for b in bxs:\n            if not b[\"text\"]:\n                if img_np is None:", "        for b in bxs:\n            if False:\n                if img_np is None:", ["test_raster_text_on_a_text_page_is_recognised_once"]),
 # M22 (old height filter) dropped: an equivalent mutant now, leftovers keep the chars it would move
 ("M22x lossy old merge (height filter)", PP, "                if inside.any():", "                if inside.any() and (c[\"bottom\"] - c[\"top\"]) > 9:", ["test_char_outside_every_detection_is_kept"]),
 ("M23 ImageMask false truthy", TP, "or _flag(xobject.get(\"/ImageMask\", False)))", "or bool(xobject.get(\"/ImageMask\", False)))", ["test_imagemask_false_scan_is_opaque"]),
 ("M24 rotated grouped by vertical band", PP, "lo, hi = (\"top\", \"bottom\") if upright else (\"x0\", \"x1\")", "lo, hi = (\"top\", \"bottom\")", ["test_rotated_text_reads_as_one_line_in_its_direction"]),
 ("M25 rotated direction ignored", PP, "reverse=cls._upward(line[0]))", "reverse=False)", ["test_rotated_text_reads_as_one_line_in_its_direction"]),
 ("M26 form depth unlimited", TP, "if depth >= _MAX_FORM_DEPTH or key in self.forms:", "if key in self.forms:", ["test_nested_forms_are_walked_and_too_deep_is_unmeasured"]),
 ("M27 forms not walked", TP, "                    self.walk(xobject,", "                    0 and self.walk(xobject,", ["test_nested_forms_are_walked_and_too_deep_is_unmeasured"]),
 ("M28 crop y origin from bottom", PP, "            cx0, ctop, cx1, cbottom = page.cropbox", "            cx0, ctop, cx1, cbottom = page.cropbox\n            ctop = page.height - cbottom", ["test_cropbox_frame"]),
 ("M29 line-level space reference", PP, "            b[\"text\"] = self._chars_text(box_chars, page_chars=chars)", "            b[\"text\"] = self._chars_text(box_chars)", ["test_tracked_caption_keeps_its_words_whole"]),
]
only = sys.argv[2:] 
res = []
for name, f, old, new, pins in M:
    if only and name.split()[0] not in only: continue
    if SCR.exists(): shutil.rmtree(SCR)
    shutil.copytree(WT, SCR, ignore=shutil.ignore_patterns("__pycache__"))
    p = SCR / "vendor" / f; s = p.read_text()
    for o, n in zip(old if isinstance(old, list) else [old], new if isinstance(new, list) else [new]):
        assert s.count(o) == 1, (name, o, s.count(o))
        s = s.replace(o, n)
    p.write_text(s)
    sys.path.insert(0, str(SCR)); import vendor_tool as v
    m = json.loads((SCR / "manifest.json").read_text())
    info = m["files"][f]["lab_change"]
    (SCR / "manifest.json").write_text(v.render_manifest(v.record_lab_changes(SCR / "vendor", m, {f: {k: info[k] for k in ("reason", "register", "plan")}})))
    sys.path.pop(0); del sys.modules["vendor_tool"]
    out = subprocess.run(["bash", "-c", f"SRC={SCR} WD=/sidecar timeout 1500 {Path(__file__).parent}/labpy.sh -m unittest -v test_pdf_text_layer 2>&1"], capture_output=True, text=True).stdout
    failed = {l.split()[0] for l in out.splitlines() if l.endswith("... FAIL") or l.endswith("... ERROR")}
    setup_err = "ERROR: setUpClass" in out
    ok = setup_err or all(pin in failed for pin in pins)
    res.append((name, "KILLED" if ok else "SURVIVED", sorted(failed) if not setup_err else ["setUpClass"]))
    print(res[-1], flush=True)
shutil.rmtree(SCR, ignore_errors=True)
