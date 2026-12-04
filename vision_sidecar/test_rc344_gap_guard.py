"""RC-344 (fork invariant 296): a geometric gap next to a glyph of a script written without word spaces is no space.

The vendored `RAGFlowPdfParser._chars_text` turns a gap over a quarter of the page's mean glyph advance into a word
space unless either glyph matches `_has_unspaced_script` (`_CJK_PATTERN` or `_UNSPACED_SCRIPT_CHAR`, Line_Break ID /
SA / CJ), the fork's a05090c0f predicate and the lab Go `hasUnspacedScript`. Every cell is one line of hand-made
pdfplumber-style chars (5 pt wide, 2 pt apart: the threshold is 1.25 pt), run through the verified vendor tree in a
fresh process (LAB_RUNTIME tier, as `test_rc329_boundary_space`).

- GO_CELLS: the 23 cells of Go's `TestLineToTextBoxGapGuardByScript`
  (`internal/deepdoc/parser/pdf/layout/chars_boxes_test.go`), same names and values;
- FORK_CELLS: the fork pin's multi-character glyph texts (`test_rc344_geometric_word_space.py`);
- DECISION_CELLS: D1 = (a), the gap rule is stricter than the encoded-space rule (invariant 286): fullwidth ID
  punctuation guards on either side, the fullwidth comma U+FF0C (Line_Break CL) stays a boundary on either side;
- LAB_CELLS: a CJ rune outside `_CJK_PATTERN` (U+FF67), on each side;
- SUPPRESS_CELLS: a dropped encoded space skips the gap test across it (invariant 286, RC-285). Since RC-344 a guarded
  glyph left of the space already blocks the gap test, so this cell puts the wide comma there: `_keeps_text_layer_space`
  skips it and judges the Thai base (drop), while the comma/Latin gap is outside the guard, so only the suppression
  keeps the space out.

The whitespace cell differs from the fork's in path, not in value: `_chars_text` keeps the encoded `" "` glyph
(`_keeps_text_layer_space`) and the gap test is then skipped because the text already ends in a space.
"""
import json
from pathlib import Path
import subprocess
import sys
import unittest

HERE = Path(__file__).resolve().parent
LAB_RUNTIME = Path(sys.prefix).resolve() == Path("/lab-python") and Path("/lab-assets").is_dir()

GO_CELLS = [
    ("latin", "a", "b", "a b"),
    ("latin with diacritic", "é", "b", "é b"),
    ("thai (SA)", "ก", "ข", "กข"),
    ("thai mark-only glyph (SA)", "ก", "ิ", "กิ"),
    ("lao (SA)", "ກ", "ຂ", "ກຂ"),
    ("khmer (SA)", "ក", "ខ", "កខ"),
    ("myanmar (SA)", "က", "ခ", "ကခ"),
    ("han (ID)", "乙", "丙", "乙丙"),
    ("hangul syllables (IsCJK only)", "가", "나", "가나"),
    ("hangul jamo (IsCJK only)", "ᄀ", "ᄂ", "ᄀᄂ"),
    ("fullwidth latin (ID)", "Ａ", "Ｂ", "ＡＢ"),
    ("emoji (ID)", "☕", "A", "☕A"),
    ("thai then latin", "ก", "A", "กA"),
    ("latin then thai", "A", "ก", "Aก"),
    ("lao then latin", "ກ", "A", "ກA"),
    ("latin then lao", "A", "ກ", "Aກ"),
    ("khmer then latin", "ក", "A", "កA"),
    ("latin then khmer", "A", "ក", "Aក"),
    ("myanmar then latin", "က", "A", "ကA"),
    ("latin then myanmar", "A", "က", "Aက"),
    ("latin then emoji", "A", "☕", "A☕"),
    ("hangul then latin", "가", "A", "가A"),
    ("latin then hangul", "A", "가", "A가"),
]

FORK_CELLS = [
    ("latin then han", "A", "乙", "A乙"),
    # a multi-character glyph text is judged by any of its characters, on either side and in any position
    ("multi-char han last, left", "a乙", "A", "a乙A"),
    ("multi-char thai last, left", "aก", "A", "aกA"),
    ("multi-char hangul last, left", "a가", "A", "a가A"),
    ("multi-char thai last, right", "A", "aก", "Aaก"),
    ("multi-char hangul last, right", "A", "a가", "Aa가"),
    ("multi-char thai middle, left", "aกb", "A", "aกbA"),
    ("multi-char thai middle, right", "A", "aกb", "Aaกb"),
    ("multi-char hangul middle, left", "a가b", "A", "a가bA"),
    ("multi-char hangul middle, right", "A", "a가b", "Aa가b"),
]

DECISION_CELLS = [
    ("latin then fullwidth ampersand", "A", "＆", "A＆"),
    ("fullwidth ampersand then latin", "＆", "A", "＆A"),
    ("fullwidth latin then fullwidth ampersand", "Ａ", "＆", "Ａ＆"),
    ("latin then fullwidth hyphen-minus", "A", "－", "A－"),
    ("fullwidth hyphen-minus then latin", "－", "A", "－A"),
    ("latin then fullwidth solidus", "A", "／", "A／"),
    ("fullwidth comma then latin (CL, outside the class)", "，", "A", "， A"),
    ("latin then fullwidth comma (CL, outside the class)", "A", "，", "A ，"),
]

LAB_CELLS = [
    ("halfwidth small katakana (CJ only) then latin", "ｧ", "A", "ｧA"),
    ("latin then halfwidth small katakana (CJ only)", "A", "ｧ", "Aｧ"),
]

SANITY_CELLS = [
    # the gap of every cell is over the threshold: a Latin pair at that gap gets a space, a narrower one does not
    ("latin at the cell gap", ["a", "b"], 2.0, "a b"),
    ("latin under the threshold", ["a", "b"], 1.0, "ab"),
    ("whitespace glyph gets no second space", ["a", " ", "b"], 2.0, "a b"),
]

SUPPRESS_CELLS = [
    # the comma/A gap is 9 pt (the space glyph's 5 pt advance and two 2 pt gaps), far over the 1.25 pt threshold
    ("dropped space after thai and a wide comma is not restored by geometry", ["ก", "，", " ", "A"], 2.0, "ก，A"),
]

SCRIPT = r'''
import json, os, sys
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
from deepdoc.parser.pdf_parser import RAGFlowPdfParser as P

W, H, TOP = 5.0, 10.0, 100.0


def line(glyphs, gap):
    chars, x = [], 10.0
    for t in glyphs:
        chars.append({"text": t, "x0": x, "x1": x + W, "top": TOP, "bottom": TOP + H, "width": W, "height": H,
                      "upright": True, "fontname": "Helvetica"})
        x += W + gap
    return chars


print("RESULT" + json.dumps({name: P._chars_text(line(glyphs, gap)) for name, glyphs, gap in json.loads(CASES)}))
'''


def _cases():
    pairs = [(n, [left, right], 2.0) for n, left, right, _ in GO_CELLS + FORK_CELLS + DECISION_CELLS + LAB_CELLS]
    return pairs + [(n, glyphs, gap) for n, glyphs, gap, _ in SANITY_CELLS + SUPPRESS_CELLS]


@unittest.skipUnless(LAB_RUNTIME, "needs the lab runtime's Python, regex and the vendored fork")
class GapGuardTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cases = json.dumps(_cases(), ensure_ascii=True)
        proc = subprocess.run([sys.executable, "-B", "-c", "HERE = %r\nCASES = %r\n" % (str(HERE), cases) + SCRIPT],
                              capture_output=True, text=True, timeout=600)
        line = [x for x in proc.stdout.splitlines() if x.startswith("RESULT")]
        if proc.returncode or not line:
            raise AssertionError("vendored helper process failed:\n" + proc.stdout[-3000:] + proc.stderr[-6000:])
        cls.got = json.loads(line[-1][len("RESULT"):])

    def check(self, cells):
        for name, *_, want in cells:
            with self.subTest(cell=name):
                self.assertEqual(self.got[name], want)

    def test_cell_names_are_unique(self):
        names = [c[0] for c in GO_CELLS + FORK_CELLS + DECISION_CELLS + LAB_CELLS + SANITY_CELLS + SUPPRESS_CELLS]
        self.assertEqual(len(names), len(set(names)))
        self.assertEqual((len(GO_CELLS), len(DECISION_CELLS)), (23, 8))

    def test_sanity_cells(self):
        self.check(SANITY_CELLS)

    def test_go_cells(self):
        self.check(GO_CELLS)

    def test_fork_cells(self):
        self.check(FORK_CELLS)

    def test_d1_decision_cells(self):
        self.check(DECISION_CELLS)

    def test_lab_cells(self):
        self.check(LAB_CELLS)

    def test_suppress_cells(self):
        self.check(SUPPRESS_CELLS)


if __name__ == "__main__":
    unittest.main()
