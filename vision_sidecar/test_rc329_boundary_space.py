"""RC-329 + RC-285 (U2): the PDF text layer's encoded word space in the vendored parser.

Design: docs/develop/audits/rc329_rc285_space_20261128/design.md (unit U2, pin matrix column Py, one test per cell).
The LAB_RUNTIME tier runs every cell in a fresh process against the verified vendor tree:

- in-box cells call `RAGFlowPdfParser._chars_text` on hand-made pdfplumber-style chars;
- boundary cells run the real `__ocr` (text-layer chars, `_assign_chars`, `_chars_text`, the text extents and the
  page's whitespace glyphs) with the detector and recogniser stubbed to fixed boxes and texts, then the
  `_layouts_rec` frame (boxes shifted by `page_cum_height`, one layout region, one column) and the real `_text_merge`;
- P24 parses a two-page reportlab PDF through the real `__images__` (detector wrapped to split one line at its space
  glyph on page 2), the real `_layouts_rec` and `_text_merge`.
"""
import json
from pathlib import Path
import subprocess
import sys
import unittest

HERE = Path(__file__).resolve().parent
LAB_RUNTIME = Path(sys.prefix).resolve() == Path("/lab-python") and Path("/lab-assets").is_dir()

SCRIPT = r'''
import json, os, sys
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
import numpy as np
from deepdoc.parser.pdf_parser import RAGFlowPdfParser as P

W, SPACE_W, TOP, H = 6.0, 3.0, 100.0, 10.0


def ch(t, x0, w=W, top=TOP, upright=True):
    return {"text": t, "x0": x0, "x1": x0 + w, "top": top, "bottom": top + H, "width": w, "height": H,
            "upright": upright, "fontname": "Helvetica"}


def line(s, x=10.0, top=TOP):
    out = []
    for c in s:
        w = SPACE_W if c == " " else W
        out.append(ch(c, x, w, top))
        x += w
    return out


def span(chars, word):
    """x0, x1 of the first run of chars spelling ``word``."""
    texts = "".join(c["text"] for c in chars)
    i = texts.index(word)
    return chars[i]["x0"], chars[i + len(word) - 1]["x1"]


def det(x0, x1, top=TOP - 1, bottom=TOP + H + 1):
    return (x0, x1, top, bottom)


class Ocr:
    def __init__(self, dets, texts):
        self.dets, self.texts = dets, texts

    def detect(self, img, device_id=None):
        return [[[[x0, t], [x1, t], [x1, b], [x0, b]], ("", 1.0)] for x0, x1, t, b in self.dets]

    def get_rotate_crop_image(self, img, pts):
        return round(float(pts[0][0]), 3)

    def recognize_batch(self, crops, device_id=None):
        return [self.texts[c] for c in crops]


IMG = np.zeros((4, 4), dtype=np.uint8)


def run(pages, layout=None, spy=None):
    """Real __ocr per page (stubbed detector/recogniser, ZM=1), the _layouts_rec frame, real _text_merge."""
    p = P.__new__(P)
    p.boxes = [[] for _ in pages]
    p._space_glyphs = [[] for _ in pages]
    p.mean_height = [float(np.median([c["height"] for c in pg["chars"]])) if pg["chars"] else H for pg in pages]
    if spy:
        spy(p)
    for i, pg in enumerate(pages):
        p.ocr = Ocr(pg.get("dets", []), {round(float(k), 3): v for k, v in pg.get("ocr", {}).items()})
        p._RAGFlowPdfParser__ocr(i + 1, IMG, pg["chars"], ZM=1)
    p.page_cum_height = np.cumsum([0.0] + [800.0 for _ in pages])
    pre = [[b["text"] for b in page] for page in p.boxes]
    bxs = [b for page in p.boxes for b in page]
    for b in bxs:
        b["top"] += p.page_cum_height[b["page_number"] - 1]
        b["bottom"] += p.page_cum_height[b["page_number"] - 1]
        b["layoutno"], b["col_id"] = "text-0", 0
    if layout:
        bxs = layout(bxs)
    p.boxes = bxs
    p._text_merge()
    return {"pre": pre, "texts": [b["text"] for b in p.boxes],
            "keys": sorted({k for b in p.boxes for k in b if k.startswith("text_x")})}


def words_dets(chars, words, pad=None):
    out = []
    for w in words:
        x0, x1 = span(chars, w)
        if pad and w in pad:
            x0, x1 = x0 - pad[w][0], x1 + pad[w][1]
        top = chars[0]["top"]
        out.append(det(x0, x1, top - 1, top + H + 1))
    return out


out = {}
UK = "рукописної па"

# --- in-box (_chars_text) ---------------------------------------------------------------------------------
for key, s in [("P3", UK), ("P4", "漢 字"), ("P5", "ไทย ภาษา"), ("P6", "漢 Tokyo"), ("P18", "a  b"),
               ("P18b", "漢 字")]:
    out[key] = P._chars_text(line(s))

# --- boundary (__ocr + _text_merge) -----------------------------------------------------------------------
c = line(UK)
out["P7_page1"] = run([{"chars": c, "dets": words_dets(c, ["рукописної", "па"])}])
other = line("alpha beta", top=300.0)
out["P7_page2"] = run([{"chars": other, "dets": words_dets(other, ["alpha beta"])},
                       {"chars": c, "dets": words_dets(c, ["рукописної", "па"])}])

# P8: the glyph inside the LEFT detection at its trailing edge (detection padded right over it)
out["P8"] = run([{"chars": c, "dets": words_dets(c, ["рукописної", "па"], pad={"рукописної": (0, SPACE_W)})}])
# P9: the glyph inside the RIGHT detection at its leading edge (detection padded left over it)
out["P9"] = run([{"chars": c, "dets": words_dets(c, ["рукописної", "па"], pad={"па": (SPACE_W, 0)})}])
# P9b: the right neighbour's own text brings the space (a recognised raster box " па"): no double
x0, x1 = span(c, "па")
raster = [x for x in c if x["x1"] <= x0]  # "па" is raster: no text-layer chars
out["P9b"] = run([{"chars": raster, "dets": words_dets(c, ["рукописної"]) + [det(x0, x1)], "ocr": {x0: " па"}}])

# P10: detection | uncovered run ("␠па" left over: the run's text extent starts at "п")
out["P10"] = run([{"chars": c, "dets": words_dets(c, ["рукописної"])}])
# P11: uncovered run | uncovered run (a gap over the char height before the space glyph splits the leftovers)
left = line("рукописної")
gapped = left + line(" па", x=left[-1]["x1"] + 2 * H)
out["P11"] = run([{"chars": gapped, "dets": []}])

# P12: gap space after Han between two detections
han = line("漢字 東京")
out["P12"] = run([{"chars": han, "dets": words_dets(han, ["漢字", "東京"])}])
# P13: no encoded space at a split
split = line("(1+2)")
out["P13"] = run([{"chars": split, "dets": words_dets(split, ["(1+", "2)"])}])

# P14: Z = "(1+", A = "2)", the glyph after A, B = "b". (a) the glyph straddles A's right edge, centre outside A;
# (b) A's detection is padded over the glyph's centre (box extent and text extent disagree).
f3 = line("(1+2) b")
out["P14a"] = run([{"chars": f3, "dets": words_dets(f3, ["(1+", "2)", "b"], pad={"2)": (0, 1.0)})}])
out["P14b"] = run([{"chars": f3, "dets": words_dets(f3, ["(1+", "2)", "b"], pad={"2)": (0, SPACE_W)})}])

# P15: detection "рукопис", uncovered run "ної␠", detection "па"
out["P15"] = run([{"chars": c, "dets": words_dets(c, ["рукопис", "па"])}])

# P16: chains
abc = line("один два три")
out["P16_both"] = run([{"chars": abc, "dets": words_dets(abc, ["один", "два", "три"])}])
right_only = line("одиндва три")
out["P16_right_only"] = run([{"chars": right_only, "dets": words_dets(right_only, ["один", "два", "три"])}])
stale = line("один дватри")
out["P16_stale"] = run([{"chars": stale, "dets": words_dets(stale, ["один", "два", "три"])}])

# P17: OCR-filled right neighbour; (a) exact detection, (b) detection padded left over the glyph's centre
out["P17a"] = run([{"chars": raster, "dets": words_dets(c, ["рукописної"]) + [det(x0, x1)], "ocr": {x0: "па"}}])
out["P17b"] = run([{"chars": raster, "dets": words_dets(c, ["рукописної"]) + [det(x0 - SPACE_W, x1)],
                    "ocr": {x0 - SPACE_W: "па"}}])
# (c) a garbled text-layer box re-recognised from its crop takes its box extent, not its glyphs' extent: its
# detection is padded right over the glyph's centre, so the glyph is no evidence at its join (today's output)
garbled = line("QQQQQ па")
gx0, gx1 = span(garbled, "QQQQQ")


def garble(p):
    p._is_garbled_char = staticmethod(lambda ch: ch == "Q")
out["P17c"] = run([{"chars": garbled, "dets": [det(gx0, gx1 + SPACE_W)] + words_dets(garbled, ["па"]),
                    "ocr": {gx0: "рукописної"}}], spy=garble)

# P18d: line 1 "a"|"b" with no glyph between; line 2's space glyph centre has the same x (16.0)
two_lines = [ch("a", 10.0), ch("b", 16.0), ch("c", 8.5, top=130.0), ch(" ", 14.5, SPACE_W, top=130.0),
             ch("d", 17.5, top=130.0)]
out["P18d"] = run([{"chars": two_lines, "dets": [det(10.0, 16.0), det(16.0, 22.0), det(8.5, 23.5, 129.0, 141.0)]}])
# P18d (code review r1 F2): same-x space glyphs on two lines, both boundaries eligible
same_x = [ch("a", 10.0), ch(" ", 16.0, SPACE_W), ch("b", 19.0),
          ch("c", 10.0, top=130.0), ch(" ", 16.0, SPACE_W, top=130.0), ch("d", 19.0, top=130.0)]
out["P18d_both"] = run([{"chars": same_x, "dets": [det(10.0, 16.0), det(19.0, 25.0),
                                                   det(10.0, 16.0, 129.0, 141.0), det(19.0, 25.0, 129.0, 141.0)]}])

# P19: a non-upright whitespace glyph in the gap
rot = [ch("a", 10.0), ch(" ", 16.0, SPACE_W, upright=False), ch("b", 19.0)]
out["P19"] = run([{"chars": rot, "dets": [det(10.0, 16.0), det(19.0, 25.0)]}])

# P20: reversed pair (the right box first)
out["P20"] = run([{"chars": c, "dets": words_dets(c, ["рукописної", "па"])}],
                 layout=lambda bxs: sorted(bxs, key=lambda b: -b["x0"]))


# P21: non-merging neighbours: another layout region, another column
def other_layout(bxs):
    bxs[1]["layoutno"] = "text-1"
    return bxs


def other_column(bxs):
    bxs[1]["col_id"] = 1
    return bxs
out["P21_layout"] = run([{"chars": c, "dets": words_dets(c, ["рукописної", "па"])}], layout=other_layout)
out["P21_column"] = run([{"chars": c, "dets": words_dets(c, ["рукописної", "па"])}], layout=other_column)


# --- P24: end to end on a two-page PDF, the gap case on page 2 ------------------------------------------------
from reportlab.pdfgen import canvas
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
import pdfplumber

FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
pdfmetrics.registerFont(TTFont("DejaVu", FONT))
TARGET = "Її рукопис збережено в архіві міста"
BODY = ["Перший рядок тексту на цій сторінці", "Другий рядок тексту на цій сторінці",
        "Третій рядок тексту на цій сторінці", "Четвертий рядок тексту на сторінці"]


def draw(c, page):
    c.setFont("DejaVu", 12)
    lines = BODY if page == 0 else BODY[:2] + [TARGET] + BODY[2:]
    y0 = 700 if page == 0 else 500
    for k, s in enumerate(lines):
        c.drawString(72, y0 - k * 20, s)


buf = BytesIO()
cv = canvas.Canvas(buf, pagesize=(600, 800))
for page in range(2):
    draw(cv, page)
    cv.showPage()
cv.save()
blob = buf.getvalue()

with pdfplumber.open(BytesIO(blob)) as pdf:
    p2 = pdf.pages[1].chars
    i = next(k for k in range(len(p2) - 1) if p2[k]["text"] == "ї" and p2[k + 1]["text"] == " ")
    glyph = p2[i + 1]
ZOOM = 3
gx0, gx1 = glyph["x0"] * ZOOM, glyph["x1"] * ZOOM
gy = (glyph["top"] + glyph["bottom"]) / 2 * ZOOM
split_calls = []

parser = P()
real_detect = parser.ocr.detect


def detect(img, device_id=None):
    out_ = []
    for quad, rec in real_detect(img, device_id) or []:
        xs, ys = [q[0] for q in quad], [q[1] for q in quad]
        if min(xs) < gx0 and gx1 < max(xs) and min(ys) <= gy <= max(ys):
            split_calls.append(1)
            top, bottom = min(ys), max(ys)
            out_.append([[[min(xs), top], [gx0 - 1, top], [gx0 - 1, bottom], [min(xs), bottom]], rec])
            out_.append([[[gx1 + 1, top], [max(xs), top], [max(xs), bottom], [gx1 + 1, bottom]], rec])
            continue
        out_.append([quad, rec])
    return out_


parser.ocr.detect = detect
parser.__images__(blob, ZOOM)
pre = [[b["text"] for b in page] for page in parser.boxes]
parser._layouts_rec(ZOOM)
parser._text_merge()
out["P24"] = {"split_calls": len(split_calls), "pre": pre, "sources": [s["source"] for s in parser.page_sources],
              "texts": [(b["page_number"], b["text"]) for b in parser.boxes],
              "keys": sorted({k for b in parser.boxes for k in b if k.startswith("text_x")}),
              "glyphs": [len(g) for g in getattr(parser, "_space_glyphs", [])]}

print("RESULT" + json.dumps(out, default=float))
'''


@unittest.skipUnless(LAB_RUNTIME, "needs the vendored fork and OCR models in the lab runtime")
class BoundarySpaceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        proc = subprocess.run([sys.executable, "-B", "-c", "HERE = %r\n" % str(HERE) + SCRIPT], capture_output=True,
                              text=True, timeout=1200)
        line = [x for x in proc.stdout.splitlines() if x.startswith("RESULT")]
        if proc.returncode or not line:
            raise AssertionError("fixture process failed:\n" + proc.stdout[-3000:] + proc.stderr[-6000:])
        cls.r = json.loads(line[-1][len("RESULT"):])

    def merged(self, key, pre, texts):
        r = self.r[key]
        self.assertEqual(r["pre"], pre, key)
        self.assertEqual(r["texts"], texts, key)
        self.assertEqual(r["keys"], [], key)

    # in-box
    def test_p3_space_after_ukrainian_yi_kept(self):
        self.assertEqual(self.r["P3"], "рукописної па")

    def test_p4_space_after_han_dropped(self):
        self.assertEqual(self.r["P4"], "漢字")

    def test_p5_thai_space_dropped_and_not_restored_by_geometry(self):
        self.assertEqual(self.r["P5"], "ไทยภาษา")

    def test_p6_han_space_latin_dropped(self):
        self.assertEqual(self.r["P6"], "漢Tokyo")

    def test_p18_double_space_collapses(self):
        self.assertEqual(self.r["P18"], "a b")

    def test_p18b_nbsp_after_han_is_one_space_as_today(self):
        self.assertEqual(self.r["P18b"], "漢 字")

    # boundary
    def test_p7_gap_space_between_detections_page1(self):
        self.merged("P7_page1", [["рукописної", "па"]], ["рукописної па"])

    def test_p7_gap_space_between_detections_page2(self):
        self.merged("P7_page2", [["alpha beta"], ["рукописної", "па"]], ["alpha beta", "рукописної па"])

    def test_p8_space_inside_left_box_trailing_edge(self):
        self.merged("P8", [["рукописної", "па"]], ["рукописної па"])

    def test_p9_space_inside_right_box_leading_edge(self):
        self.merged("P9", [["рукописної", "па"]], ["рукописної па"])

    def test_p9b_right_text_brings_its_own_space_no_double(self):
        self.merged("P9b", [["рукописної", " па"]], ["рукописної па"])

    def test_p10_detection_and_uncovered_run(self):
        self.merged("P10", [["рукописної", "па"]], ["рукописної па"])

    def test_p11_uncovered_run_and_uncovered_run(self):
        self.merged("P11", [["рукописної", "па"]], ["рукописної па"])

    def test_p12_gap_space_after_han_dropped(self):
        self.merged("P12", [["漢字", "東京"]], ["漢字東京"])

    def test_p13_no_encoded_space_no_separator(self):
        self.merged("P13", [["(1+", "2)"]], ["(1+2)"])

    def test_p14_glyph_right_of_a_spaces_a_b_not_z_a(self):
        self.merged("P14a", [["(1+", "2)", "b"]], ["(1+2) b"])
        self.merged("P14b", [["(1+", "2)", "b"]], ["(1+2) b"])

    def test_p15_run_edge_space_only_at_its_own_join(self):
        self.merged("P15", [["рукопис", "ної", "па"]], ["рукописної па"])

    def test_p16_chains(self):
        self.merged("P16_both", [["один", "два", "три"]], ["один два три"])
        self.merged("P16_right_only", [["один", "два", "три"]], ["одиндва три"])
        self.merged("P16_stale", [["один", "два", "три"]], ["один дватри"])

    def test_p17_ocr_filled_neighbour(self):
        self.merged("P17a", [["рукописної", "па"]], ["рукописної па"])
        self.merged("P17b", [["рукописної", "па"]], ["рукописноїпа"])  # padded OCR box: today's output
        self.merged("P17c", [["рукописної", "па"]], ["рукописноїпа"])  # garbled box re-recognised: box extent

    def test_p18d_same_x_other_line_does_not_count(self):
        self.merged("P18d", [["a", "b", "c d"]], ["ab", "c d"])

    def test_p18d_same_x_glyphs_on_two_lines_each_count(self):
        self.merged("P18d_both", [["a", "b", "c", "d"]], ["a b", "c d"])

    def test_p19_non_upright_whitespace_glyph_is_no_evidence(self):
        self.merged("P19", [["a", "b"]], ["ab"])

    def test_p20_reversed_pair_gets_no_space(self):
        self.merged("P20", [["рукописної", "па"]], ["парукописної"])

    def test_p21_non_merging_neighbours_unchanged(self):
        self.merged("P21_layout", [["рукописної", "па"]], ["рукописної", "па"])
        self.merged("P21_column", [["рукописної", "па"]], ["рукописної", "па"])

    def test_p24_end_to_end_gap_case_on_page_2(self):
        r = self.r["P24"]
        self.assertEqual(r["sources"], ["text", "text"])
        self.assertEqual(r["split_calls"], 1)  # the detector split exactly the target line, on page 2
        self.assertIn("Її", r["pre"][1])
        self.assertTrue(any(t.startswith("рукопис") for t in r["pre"][1]), r["pre"][1])
        self.assertEqual(len(r["glyphs"]), 2)
        self.assertTrue(all(n > 0 for n in r["glyphs"]), r["glyphs"])
        page2 = [t for pn, t in r["texts"] if pn == 2]
        self.assertTrue(any("Її рукопис збережено" in t for t in page2), page2)
        self.assertFalse(any("Їїрукопис" in t for t in page2), page2)
        self.assertEqual(r["keys"], [])


if __name__ == "__main__":
    unittest.main()
