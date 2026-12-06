"""RC-129 candidate 1: a space the PDF text layer encodes is kept after every character of a spaced script.

The old rule kept it only after ``[0-9a-zA-Zа-яА-Я,.?;:!%]``; measured on prod documents (record
``rc129_measured_gap_20261128.md``) it fused words such as ``рукописноїпа``. The space is still dropped when the
last base character belongs to a script written without word spaces (Unicode Line_Break ID / SA / CJ), with
marks, format characters and punctuation skipped when finding that base (sol review r1).
"""

import inspect

import pytest

from deepdoc.parser.pdf_parser import RAGFlowPdfParser

keep = RAGFlowPdfParser._keeps_text_layer_space


@pytest.mark.parametrize(
    "prev_text",
    [
        "a", "Z", "7", "мя", "Я",  # the old class (control: unchanged)
        "рукописної", "і", "є", "ґ", "ё", "Ї",  # Ukrainian / Russian letters outside а-я (the measured defect)
        "café", "ß", "ø", "ł",  # accented / extended Latin
        "λόγος", "Ω",  # Greek
        "word)", "«слово»", "“quote”", "x]", "it'", "self-", "x −",  # closing punctuation after a spaced base; math
        "한국", "한국）",  # Hangul is spaced, also behind full-width punctuation
        "سلام", "שלום", "नमस्ते",  # Arabic, Hebrew, Devanagari
        "é",  # base + combining mark
        "東京:", "漢”", "漢)",  # narrow punctuation after Han keeps the space ("東京: Tokyo", sol r2)
        "漢2", ":",  # digit after Han; punctuation only
    ],
)
def test_space_after_a_spaced_script_is_kept(prev_text):
    assert keep(prev_text) is True


@pytest.mark.parametrize(
    "prev_text",
    [
        "中", "漢字", "あ", "カ", "ｶ", "ッ", "ー",  # Han, kana (full and half width), small kana, prolonged mark
        "ภา", "ພາ", "ភា", "မြန်",  # Thai, Lao, Khmer, Myanmar (Line_Break SA)
        "漢\U000E0100",  # Han + variation selector
        "漢，", "漢。", "漢（", "漢）",  # wide / full-width punctuation after an unspaced base
        "Ａ",  # full-width Latin (Line_Break ID; old rule dropped it too)
        "a ", "a\t", "a　",  # no double space
        "",
    ],
)
def test_space_after_unspaced_base_or_whitespace_is_dropped(prev_text):
    assert keep(prev_text) is False


def test_the_box_text_loop_uses_the_rule():
    # Lab (RC-128): the box text is written by ``_chars_text``, which keeps an encoded space by the rule.
    src = inspect.getsource(RAGFlowPdfParser)
    assert "if cls._keeps_text_layer_space(text):" in inspect.getsource(RAGFlowPdfParser._chars_text)
    assert 're.match(r"[0-9a-zA-Zа-яА-Я,.?;:!%%]", b["text"][-1])' not in src
