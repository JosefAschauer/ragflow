"""RC-344: a geometric gap next to a glyph of a script written without word spaces is not a word boundary.

Lab (RC-128): ``RAGFlowPdfParser._chars_text`` writes the box text and invents a space when the advance gap to the
next glyph exceeds a quarter of the mean glyph advance (the fork's ``_insert_word_spaces`` is not taken). It must
not do that when either glyph holds a character of ``_CJK_PATTERN`` or of ``_UNSPACED_SCRIPT_CHAR`` (Line_Break ID / SA / CJ): Thai, Lao, Khmer, Myanmar, Han, kana, pictographs, fullwidth
forms, and Hangul (kept, RC-351). Cells G1-G23 are the lab's Go cells (``TestLineToTextBoxGapGuardByScript``,
``internal/deepdoc/parser/pdf/layout/chars_boxes_test.go``), same names and values. Invariant 296; record
``docs/develop/audits/prodbug_round4_20261025/rc344_design_plan_20261203.md``.
"""

import ast
import inspect
import textwrap

import pytest

from deepdoc.parser.pdf_parser import RAGFlowPdfParser

GLYPH_W = 5.0
GAP = 2.0  # threshold is 0.25 * 5.0 = 1.25 pt, so every gap here is above it


def _join(*glyphs):
    """Lay out ``glyphs`` (one pdfplumber char each, possibly multi-character text) with a GAP pt gap between them on
    one upright line and return ``_chars_text``'s text of it."""
    chars, x = [], 0.0
    for text in glyphs:
        chars.append({"text": text, "x0": x, "x1": x + GLYPH_W, "top": 100.0, "bottom": 110.0, "width": GLYPH_W,
                      "height": 10.0, "upright": True})
        x += GLYPH_W + GAP
    return RAGFlowPdfParser._chars_text(chars)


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


@pytest.mark.parametrize("left,right,want", [c[1:] for c in GO_CELLS], ids=[c[0] for c in GO_CELLS])
def test_go_cells(left, right, want):
    assert _join(left, right) == want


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


@pytest.mark.parametrize("left,right,want", [c[1:] for c in FORK_CELLS], ids=[c[0] for c in FORK_CELLS])
def test_fork_cells(left, right, want):
    assert _join(left, right) == want


def test_whitespace_glyph_gets_no_second_space():
    assert _join("a", " ", "b") == "a b"


# D1 = (a) lab parity: the inferred-gap rule is stricter than the encoded-space rule (invariant 286), which skips
# wide punctuation and judges only the glyph before the space. Fullwidth ID punctuation guards on either side;
# the fullwidth comma U+FF0C is Line_Break CL, outside the class, so it stays a boundary.
DECISION_CELLS = [
    ("latin then fullwidth ampersand", "A", "＆", "A＆"),
    ("fullwidth ampersand then latin", "＆", "A", "＆A"),
    ("fullwidth latin then fullwidth ampersand", "Ａ", "＆", "Ａ＆"),
    ("latin then fullwidth hyphen-minus", "A", "－", "A－"),
    ("fullwidth hyphen-minus then latin", "－", "A", "－A"),
    ("latin then fullwidth solidus", "A", "／", "A／"),
    ("fullwidth comma then latin (CL, outside the class)", "，", "A", "， A"),
    # The mirror cell: a guard that over-covers U+FF0C as the right-hand glyph would pass every other cell.
    ("latin then fullwidth comma (CL, outside the class)", "A", "，", "A ，"),
]


@pytest.mark.parametrize("left,right,want", [c[1:] for c in DECISION_CELLS], ids=[c[0] for c in DECISION_CELLS])
def test_d1_decision_cells(left, right, want):
    assert _join(left, right) == want


def test_the_ocr_path_calls_the_writer():
    # Lab: __ocr is the only production caller (each detection box's chars); a value pin cannot see the call being
    # dropped. Parsed, not text-matched, so a commented-out call does not pass.
    tree = ast.parse(textwrap.dedent(inspect.getsource(RAGFlowPdfParser._RAGFlowPdfParser__ocr)))
    calls = [
        n
        for n in ast.walk(tree)
        if isinstance(n, ast.Call)
        and isinstance(n.func, ast.Attribute)
        and n.func.attr == "_chars_text"
        and isinstance(n.func.value, ast.Name)
        and n.func.value.id == "self"
        and [a.id for a in n.args if isinstance(a, ast.Name)] == ["box_chars"]
        and [(k.arg, getattr(k.value, "id", None)) for k in n.keywords] == [("page_chars", "chars")]
    ]
    assert len(calls) == 1
