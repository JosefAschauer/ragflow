"""RC-128: each PDF page reads its own text layer unless that layer is hidden over or under a scan.

Design: docs/develop/audits/vision_critical_path_20261018/rc128/design.md (one pin per cell of its table).
The LAB_RUNTIME tier builds every fixture PDF with reportlab/pypdf in a fresh process, runs the vendored
`text_provenance.page_text_source` and the real `RAGFlowPdfParser.__images__` (OCR models from /lab-assets) on
them, and returns what each cell needs as JSON; the tests assert on that.
"""
import json
from pathlib import Path
import subprocess
import sys
import unittest

HERE = Path(__file__).resolve().parent
LAB_RUNTIME = Path(sys.prefix).resolve() == Path("/lab-python") and Path("/lab-assets").is_dir()

SCRIPT = r'''
import json, os, sys, tempfile
from io import BytesIO
sys.path[:0] = [HERE, HERE + "/vendor"]
os.environ.update(HOME="/tmp", TMPDIR="/tmp", HF_HUB_OFFLINE="1", HF_HOME="/lab-hf", DEVICE="cpu", CUDA_VISIBLE_DEVICES="",
                  NLTK_DATA="/lab-assets/nltk_data:/lab-assets/ragflow_deps/nltk_data")
import canonical_bootstrap
canonical_bootstrap.write_inert_config()
from lab_imports import activate, VENDOR
activate(resource_base="/lab-assets")
os.chdir(VENDOR)
import logging
logging.disable(logging.WARNING)
from PIL import Image, ImageDraw, ImageFont
from reportlab.pdfgen import canvas
from reportlab.lib.utils import ImageReader
from pypdf import PdfReader, PdfWriter
from pypdf.generic import RectangleObject, NameObject, DecodedStreamObject, BooleanObject
import pdfplumber
from deepdoc.parser.text_provenance import page_text_source
from deepdoc.parser.pdf_parser import RAGFlowPdfParser

W, H = 600, 800
LONG = "The quick brown fox jumps over the lazy dog near the river bank today"


def pdf(draw, pagesize=(W, H), pages=1):
    buf = BytesIO()
    c = canvas.Canvas(buf, pagesize=pagesize)
    for i in range(pages):
        draw(c, i)
        c.showPage()
    c.save()
    return buf.getvalue()


def scan(w=W, h=H):
    im = Image.new("L", (w // 2, h // 2), 255)
    ImageDraw.Draw(im).rectangle((20, 20, 60, 60), fill=0)
    return ImageReader(im)


def source(blob, page=0, chars=None, rotated=False, representable=None):
    reader = PdfReader(BytesIO(blob))
    if chars is None:
        with pdfplumber.open(BytesIO(blob)) as p:
            chars = [dict(c) for c in p.pages[page].chars]
    rep = representable or RAGFlowPdfParser._ocr_can_represent
    return page_text_source(reader.pages[page], reader, chars, rotated, rep)


def raw_page(content, resources=None):
    w = PdfWriter()
    p = w.add_blank_page(W, H)
    stream = DecodedStreamObject()
    stream.set_data(content)
    p[NameObject("/Contents")] = w._add_object(stream)
    if resources is not None:
        p[NameObject("/Resources")] = resources
    out = BytesIO()
    w.write(out)
    return out.getvalue()


def text_lines(c, lines, x=72, y=700, size=12, font="Helvetica"):
    c.setFont(font, size)
    for i, line in enumerate(lines):
        c.drawString(x, y - i * size * 1.6, line)


out = {}
fake = [{"text": "x", "x0": 0, "x1": 1, "top": 0, "bottom": 1}]

# --- U1 cells -----------------------------------------------------------------------------------------
out["no_chars"] = source(pdf(lambda c, i: None), chars=[])


def tr3_pair(c, i):
    # one long hidden show and two short visible ones: by operators 1/3 hidden, by glyphs most of the page
    t = c.beginText(72, 700)
    t.setFont("Helvetica", 12)
    t.setTextRenderMode(3)
    t.textLine(LONG)
    t.setTextRenderMode(0)
    t.textLine("vis")
    t.textLine("ible")
    c.drawText(t)
out["tr3_pair"] = source(pdf(tr3_pair))


def mode7(c, i):
    t = c.beginText(72, 700)
    t.setFont("Helvetica", 12)
    t.setTextRenderMode(7)
    for k in range(10):
        t.textLine(LONG)
    c.drawText(t)
out["mode7"] = source(pdf(mode7))


def text_then_scan(c, i):
    text_lines(c, [LONG] * 10)
    c.drawImage(scan(), 0, 0, W, H)
out["text_before_scan"] = source(pdf(text_then_scan))


def scan_then_text(c, i):
    c.drawImage(scan(), 0, 0, W, H)
    text_lines(c, [LONG] * 10)
out["scan_before_text"] = source(pdf(scan_then_text))

out["typeset"] = source(pdf(lambda c, i: text_lines(c, [LONG] * 10)))


def alpha0(c, i):
    c.setFillAlpha(0)
    text_lines(c, [LONG] * 10)
out["fill_alpha0"] = source(pdf(alpha0))


def watermark(c, i):
    text_lines(c, [LONG] * 10)
    c.setFillAlpha(0.3)
    c.drawImage(scan(), 0, 0, W, H)
out["watermark_after_text"] = source(pdf(watermark))


def strips(c, i):
    text_lines(c, [LONG] * 10)
    for k in range(4):
        c.drawImage(scan(W, H // 4), 0, k * H / 4, W, H / 4)
out["strips_after_text"] = source(pdf(strips))


def inline_full(c, i):
    text_lines(c, [LONG] * 10)
    c.drawInlineImage(Image.new("L", (60, 80), 200), 0, 0, W, H)
out["inline_full_after_text"] = source(pdf(inline_full))


def inline_logo(c, i):
    text_lines(c, [LONG] * 10)
    c.drawInlineImage(Image.new("L", (10, 10), 0), 500, 740, 40, 40)
out["inline_logo"] = source(pdf(inline_logo))

def imagemask_false(blob):
    r = PdfReader(BytesIO(blob))
    w = PdfWriter()
    for page in r.pages:
        for xo in page["/Resources"]["/XObject"].values():
            xo.get_object()[NameObject("/ImageMask")] = BooleanObject(False)
        w.add_page(page)
    b = BytesIO()
    w.write(b)
    return b.getvalue()
out["imagemask_false_scan"] = source(imagemask_false(pdf(text_then_scan)))


def nested(depth):
    def draw(c, i):
        c.beginForm("F0")
        text_lines(c, [LONG] * 10)
        c.endForm()
        for k in range(1, depth):
            c.beginForm("F%d" % k)
            c.doForm("F%d" % (k - 1))
            c.endForm()
        c.doForm("F%d" % (depth - 1))
    return pdf(draw)
out["nested_2"] = source(nested(3))
out["nested_10"] = source(nested(10))

out["rotated"] = source(pdf(lambda c, i: text_lines(c, [LONG] * 10)), rotated=True)
out["bad_tr"] = source(raw_page(b"BT /F1 12 Tf 72 700 Td /Foo Tr (abc) Tj ET"), chars=fake)
out["unknown_xobject"] = source(raw_page(b"q 600 0 0 800 0 0 cm /Im9 Do Q"), chars=fake)
cyr = [{"text": ch, "x0": 0, "x1": 1, "top": 0, "bottom": 1} for ch in "Воображаю какую ироническую улыбку"]
out["hidden_cyrillic"] = source(pdf(tr3_pair), chars=cyr)
out["rotated_cyrillic"] = source(pdf(tr3_pair), chars=cyr, rotated=True)


# --- U2 / U4 cells: the real __images__ ------------------------------------------------------------------
def parse(blob, page_from=0, page_to=10 ** 6, path=False, spy=None):
    parser = RAGFlowPdfParser()
    if spy is not None:
        spy(parser)
    src = blob
    if path:
        fd, src = tempfile.mkstemp(suffix=".pdf")
        os.write(fd, blob)
        os.close(fd)
    parser.__images__(src, 3, page_from, page_to)
    chars = [["".join(c["text"].split()) for c in page] for page in parser.page_chars]
    return {
        "sources": [s["source"] for s in parser.page_sources],
        "boxes": [[{k: b[k] for k in ("x0", "x1", "top", "bottom", "text", "page_number")} for b in page] for page in parser.boxes],
        "chars": ["".join(p) for p in chars],
        "char_xy": [[(c["x0"], c["top"], c["text"]) for c in page[:3]] for page in parser.page_chars],
        "image_size": [im.size for im in parser.page_images],
    }


def columns(c, i):
    c.setFont("Helvetica-Bold", 24)
    c.drawString(72, 740, "Chapter Heading Words")
    c.setFont("Helvetica", 12)
    for k in range(12):
        c.drawString(72, 690 - k * 18, "left column text %d" % k)
        c.drawString(72 + 160, 690 - k * 18, "right column body %d" % k)
out["columns"] = parse(pdf(columns))


def reverse_stream(c, i):
    # one line whose second half is shown first, a word space apart: one detection, stream order reversed
    text_lines(c, [LONG] * 4)
    c.setFont("Helvetica", 14)
    first = "first half here "
    c.drawString(72 + c.stringWidth(first, "Helvetica", 14), 600, "second half of the line")
    c.drawString(72, 600, first)
out["reverse_stream"] = parse(pdf(reverse_stream))


def tiny(c, i):
    text_lines(c, [LONG] * 3)
    c.setFont("Helvetica", 2)
    c.drawString(500, 100, "tinymark")
out["tiny"] = parse(pdf(tiny))

def tracked_caption(c, i):
    # body text, then a small caption whose letters carry character spacing (tracking) but no word break
    text_lines(c, [LONG] * 8)
    t = c.beginText(72, 400)
    t.setFont("Helvetica", 8)
    t.setCharSpace(1.4)
    t.textLine("Nocturne Opus nine")
    c.drawText(t)
out["tracked_caption"] = parse(pdf(tracked_caption))

out["short_line"] = parse(pdf(lambda c, i: text_lines(c, [LONG] * 6 + ["a b", "Go"])))


def cropped():
    c_pdf = pdf(lambda c, i: (text_lines(c, [LONG] * 5, x=100, y=650), c.setFont("Helvetica", 10), c.drawString(10, 790, "SLUGLINE")))
    r = PdfReader(BytesIO(c_pdf))
    w = PdfWriter()
    p = r.pages[0]
    p.cropbox = RectangleObject([50, 100, 560, 760])
    w.add_page(p)
    b = BytesIO()
    w.write(b)
    return b.getvalue()
out["cropbox"] = parse(cropped())


def raster_text(c, i):
    text_lines(c, [LONG] * 4)
    im = Image.new("L", (900, 160), 255)
    ImageDraw.Draw(im).text((20, 20), "RASTER", fill=0, font=ImageFont.load_default(size=110))
    c.drawImage(ImageReader(im), 72, 300, 300, 53)
out["raster_text"] = parse(pdf(raster_text))

crops = []


def crop_spy(parser):
    real = parser.ocr.recognize_batch

    def batch(images, device_id=None):
        crops.extend([1] * len(images))
        return real(images, device_id)
    parser.ocr.recognize_batch = batch
out["languages"] = parse(pdf(lambda c, i: text_lines(c, [LONG] * 6 if i == 0 else ["Die Furcht vor der Freiheit ist gross und tief"] * 6), pages=2), spy=crop_spy)
out["languages_recognised"] = len(crops)


def two_pages(c, i):
    # page 1 hides its whole layer, page 2 is plain typeset: parsing from page 2 must read page 2's stream
    if i == 0:
        mode7(c, i)
    else:
        text_lines(c, [LONG] * 10)
def rotated_label(c, i):
    text_lines(c, [LONG] * 6)
    c.saveState()
    c.translate(500, 200)
    c.rotate(90)
    c.setFont("Helvetica", 14)
    c.drawString(0, 0, "VERTICAL LABEL TEXT")
    c.restoreState()
out["rotated_label"] = parse(pdf(rotated_label))

out["page_from"] = parse(pdf(two_pages, pages=2), page_from=1, path=True)
out["landscape"] = parse(pdf(lambda c, i: text_lines(c, ["landscape page words here"] * 4, y=500), pagesize=(800, 600)))
out["order"] = parse(pdf(lambda c, i: text_lines(c, ["pageword%d alpha beta" % i] * 3), pages=3))

recognised = []


def garble_spy(parser):
    real = parser.ocr.recognize_batch

    def batch(images, device_id=None):
        texts = real(images, device_id)
        recognised.extend(texts)
        return texts
    parser.ocr.recognize_batch = batch
    parser._is_garbled_char = staticmethod(lambda ch: ch == "Q")
out["garbled"] = parse(pdf(lambda c, i: text_lines(c, [LONG, "QQQQQ QQQQ", LONG])), spy=garble_spy)
out["garbled_recognised"] = recognised

print("RESULT" + json.dumps(out, default=float))
'''


LONG = "The quick brown fox jumps over the lazy dog near the river bank today"


def words(page):
    return " ".join(b["text"] for b in page).split()


@unittest.skipUnless(LAB_RUNTIME, "needs the vendored fork and OCR models in the lab runtime")
class TextLayerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        proc = subprocess.run([sys.executable, "-B", "-c", "HERE = %r\n" % str(HERE) + SCRIPT], capture_output=True,
                              text=True, timeout=1200)
        line = [x for x in proc.stdout.splitlines() if x.startswith("RESULT")]
        if proc.returncode or not line:
            raise AssertionError("fixture process failed:\n" + proc.stdout[-3000:] + proc.stderr[-6000:])
        cls.r = json.loads(line[-1][len("RESULT"):])

    # U1
    def test_page_without_chars_is_ocr(self):
        self.assertEqual(self.r["no_chars"]["source"], "ocr")

    def test_invisible_layer_counted_by_glyphs_not_operators(self):
        self.assertEqual(self.r["tr3_pair"]["source"], "ocr")
        self.assertGreater(self.r["tr3_pair"]["hidden_share"], 0.5)

    def test_render_mode_7_is_hidden(self):
        self.assertEqual(self.r["mode7"]["source"], "ocr")

    def test_text_painted_under_a_scan_is_ocr(self):
        self.assertEqual(self.r["text_before_scan"]["source"], "ocr")

    def test_typeset_text_over_a_page_master_is_text(self):
        self.assertEqual(self.r["scan_before_text"]["source"], "text")

    def test_typeset_page_is_text(self):
        self.assertEqual(self.r["typeset"]["source"], "text")

    def test_fill_alpha_zero_text_is_hidden(self):
        self.assertEqual(self.r["fill_alpha0"]["source"], "ocr")

    def test_translucent_watermark_hides_nothing(self):
        self.assertEqual(self.r["watermark_after_text"]["source"], "text")

    def test_scan_strips_sum_their_coverage(self):
        self.assertEqual(self.r["strips_after_text"]["source"], "ocr")

    def test_full_page_inline_image_after_text_hides_it(self):
        self.assertEqual(self.r["inline_full_after_text"]["source"], "ocr")

    def test_small_inline_logo_hides_nothing(self):
        self.assertEqual(self.r["inline_logo"]["source"], "text")

    def test_imagemask_false_scan_is_opaque(self):
        self.assertEqual(self.r["imagemask_false_scan"]["source"], "ocr")

    def test_nested_forms_are_walked_and_too_deep_is_unmeasured(self):
        self.assertEqual((self.r["nested_2"]["source"], self.r["nested_2"]["reason"]), ("text", "visible_text_layer"))
        self.assertEqual((self.r["nested_10"]["source"], self.r["nested_10"]["reason"]), ("ocr", "unmeasured"))

    def test_rotated_raster_is_ocr(self):
        self.assertEqual(self.r["rotated"]["source"], "ocr")

    def test_unreadable_stream_is_ocr(self):
        self.assertEqual((self.r["bad_tr"]["source"], self.r["bad_tr"]["reason"]), ("ocr", "unmeasured"))
        self.assertEqual((self.r["unknown_xobject"]["source"], self.r["unknown_xobject"]["reason"]), ("ocr", "unmeasured"))

    def test_hidden_layer_the_recogniser_cannot_spell_is_kept(self):
        self.assertEqual((self.r["hidden_cyrillic"]["source"], self.r["hidden_cyrillic"]["reason"]), ("text", "hidden_unrepresentable"))

    def test_rotation_wins_over_the_keep_rule(self):
        self.assertEqual(self.r["rotated_cyrillic"]["source"], "ocr")

    # U2
    def assertEveryCharOnce(self, case):
        for page, chars in zip(self.r[case]["boxes"], self.r[case]["chars"]):
            self.assertEqual(sorted("".join(words(page))), sorted(chars), case)

    def test_columns_and_heading_keep_their_words(self):
        got = words(self.r["columns"]["boxes"][0])
        for k in range(12):
            for w in ("left", "column", "text", "right", "body", str(k)):
                self.assertIn(w, got)
        self.assertTrue(any("Chapter Heading Words" in b["text"] for b in self.r["columns"]["boxes"][0]))
        self.assertFalse(any("left" in b["text"] and "right" in b["text"] for b in self.r["columns"]["boxes"][0]))
        self.assertEveryCharOnce("columns")

    def test_reading_order_beats_stream_order(self):
        self.assertTrue(any("first half here second half of the line" in b["text"] for b in self.r["reverse_stream"]["boxes"][0]))

    def test_tracked_caption_keeps_its_words_whole(self):
        texts = [b["text"] for b in self.r["tracked_caption"]["boxes"][0]]
        self.assertTrue(any("Nocturne Opus nine" in t for t in texts), texts)

    def test_char_outside_every_detection_is_kept(self):
        self.assertIn("tinymark", words(self.r["tiny"]["boxes"][0]))
        self.assertEveryCharOnce("tiny")

    def test_short_native_line_is_not_read_twice(self):
        self.assertEqual(sorted(words(self.r["short_line"]["boxes"][0])), sorted(LONG.split() * 6 + ["a", "b", "Go"]))

    def test_cropbox_frame(self):
        r = self.r["cropbox"]
        self.assertEqual(r["image_size"][0], [510 * 3, 660 * 3])
        self.assertNotIn("SLUGLINE", words(r["boxes"][0]))
        first = min(r["boxes"][0], key=lambda b: b["top"])
        self.assertAlmostEqual(first["x0"], 100 - 50, delta=1.5)
        # baseline 650 on an 800 pt page: pdfplumber top ~138-150, minus the CropBox top (800 - 760 = 40)
        self.assertTrue(94 <= first["top"] <= 112, first["top"])
        self.assertEveryCharOnce("cropbox")

    def test_every_char_lands_in_exactly_one_box(self):
        for case in ("columns", "tiny", "languages", "order"):
            self.assertEveryCharOnce(case)

    def test_garbled_box_is_recognised_from_the_crop(self):
        self.assertTrue(any("Q" in t for t in self.r["garbled_recognised"]))
        self.assertIn("quick", words(self.r["garbled"]["boxes"][0]))

    def test_raster_text_on_a_text_page_is_recognised_once(self):
        got = words(self.r["raster_text"]["boxes"][0])
        self.assertEqual(sum(1 for w in got if "RASTER" in w.upper()), 1)
        self.assertEqual(got.count("quick"), 4)

    def test_rotated_text_reads_as_one_line_in_its_direction(self):
        texts = [b["text"] for b in self.r["rotated_label"]["boxes"][0]]
        self.assertTrue(any("VERTICAL LABEL TEXT" in t for t in texts), texts)

    def test_english_and_german_pages_take_the_same_branch(self):
        self.assertEqual(self.r["languages"]["sources"], ["text", "text"])
        self.assertEqual(self.r["languages_recognised"], 0)

    # U4
    def test_page_from_reads_the_right_pypdf_page(self):
        self.assertEqual(self.r["page_from"]["sources"], ["text"])

    def test_landscape_page_reads_its_text(self):
        self.assertIn("landscape", words(self.r["landscape"]["boxes"][0]))

    def test_boxes_are_stored_by_page(self):
        for i, page in enumerate(self.r["order"]["boxes"]):
            self.assertTrue(page)
            self.assertEqual({b["page_number"] for b in page}, {i + 1})
            self.assertIn("pageword%d" % i, words(page))


if __name__ == "__main__":
    unittest.main()
