"""RC-408: a line wrap inside a script written without word spaces is not a word boundary.

``RAGFlowPdfParser._naive_vertical_merge`` joins two vertically adjacent boxes of one layout block. It used to write
``" "`` in every script (upstream #10475; upstream Go ``mergeTwoBoxes`` still does), so Han, kana and Thai wraps got
an invented space. ``_wrap_separator`` writes no space when the last base character of the upper line (invariant 286,
``_keeps_text_layer_space``) or the first character of the lower line is of Line_Break ID / SA / CJ. Hangul keeps
its wrap space until RC-351. Invariant 297; record
``docs/develop/audits/prodbug_round4_20261025/rc408_design_plan_20261204.md`` (row numbers below are its cells).
"""

import ast
import inspect
import textwrap

import pytest

from deepdoc.parser.pdf_parser import RAGFlowPdfParser


def sep(left, right):
    return RAGFlowPdfParser._wrap_separator(left, right)  # looked up per call, so a patched class is seen


# Invisible or combining code points, spelled by number so that editors and tools cannot normalise them.
KA = chr(0x304B)  # HIRAGANA LETTER KA
COMBINING_VOICED = chr(0x3099)  # Mn: skipped by the 286 left-side rule
SPACING_VOICED = chr(0x309B)  # Sk: outside the unspaced class (row 18 gap)
ZWSP = chr(0x200B)  # Cf

# (row, left after rstrip, right after lstrip, joined text)
CELLS = [
    ("1 latin control", "lazy", "dog", "lazy dog"),
    ("2 line-break hyphen unchanged", "exam-", "ple", "exam- ple"),
    ("3 han", "区", "第", "区第"),
    ("4 kana", "す", "に", "すに"),
    ("5 thai", "ธ", "น", "ธน"),
    ("5 lao", "ລ", "ກ", "ລກ"),
    ("5 khmer", "ក", "ខ", "កខ"),
    ("5 myanmar", "က", "ခ", "ကခ"),
    ("6 hangul unchanged (RC-351)", "에", "산", "에 산"),
    ("7 han|latin", "区", "English", "区English"),
    ("8 latin|han", "text", "然后", "text然后"),
    ("9 fullwidth comma|han", "，", "第", "，第"),
    ("9b han fullwidth comma|latin", "区，", "English", "区，English"),
    ("9c latin fullwidth comma|latin", "English，", "more", "English， more"),
    ("9d only skipped chars on the left", "，", "A", "， A"),
    ("10 han|fullwidth open paren", "区", "（注", "区（注"),
    ("10b latin|fullwidth open paren", "text", "（中", "text （中"),
    ("10c han|fullwidth digit", "区", "１", "区１"),
    ("10d latin|fullwidth digit (right-side veto)", "A", "１", "A１"),
    ("13 hangul|han", "가", "中", "가中"),
    ("13 han|hangul", "中", "가", "中가"),
    ("14 hangul|latin", "가", "A", "가 A"),
    ("15 compat jamo (LB ID)|latin", "ㄱ", "A", "ㄱA"),
    ("16 thai|latin", "ก", "A", "กA"),
    ("17 fullwidth letter|latin", "Ａ", "b", "Ａb"),
    ("18 gap: iteration mark", "ゝ", "A", "ゝ A"),
    ("18 gap: 々", "A", "々", "A 々"),
    ("18 gap: spacing voiced mark", KA + SPACING_VOICED, "A", KA + SPACING_VOICED + " A"),
    ("19 combining voiced mark skipped", KA + COMBINING_VOICED, "A", KA + COMBINING_VOICED + "A"),
    ("20 boundary rune only", "中aa", "bb", "中aa bb"),
    ("21 latin|thai", "A", "ธ", "Aธ"),
    ("21 latin|hiragana small", "A", "ぁ", "Aぁ"),
    ("21 latin|prolonged sound mark", "A", "ー", "Aー"),
    ("22 space inside the 286 skip, latin", "区 ，", "English", "区 ， English"),
    ("22 space inside the 286 skip, han", "区 ，", "第", "区 ，第"),
    ("23 latin|fullwidth comma", "English", "，more", "English ，more"),
    ("24 digit base, wide punct both sides", "图3，", "（注", "图3， （注"),
    ("25 right side does not skip Cf", "text", ZWSP + "第", "text " + ZWSP + "第"),
    ("astral han|latin", chr(0x20000), "A", chr(0x20000) + "A"),
    ("latin|astral han", "A", chr(0x20000), "A" + chr(0x20000)),
]


@pytest.mark.parametrize("left,right,want", [c[1:] for c in CELLS], ids=[c[0] for c in CELLS])
def test_wrap_separator_cells(left, right, want):
    assert left + sep(left, right) + right == want


def test_empty_right_side_does_not_crash():
    # Row 11: an empty lower line reaches the join only through the geometry checks; the result is ``left``.
    assert sep("x", "") == " "


def _merge(*rows, layoutno="text-0", layout_type="text"):
    """Run ``_naive_vertical_merge`` on stacked boxes of one layout block, one per text, and return their texts."""
    p = RAGFlowPdfParser.__new__(RAGFlowPdfParser)
    p.is_english = False
    p.mean_height = [10]
    p.mean_width = [10]
    p.boxes = [
        {
            "page_number": 1,
            "text": t,
            "top": 12 * i,
            "bottom": 12 * i + 10,
            "x0": 0,
            "x1": 100,
            "layoutno": layoutno,
            "layout_type": layout_type,
        }
        for i, t in enumerate(rows)
    ]
    p._naive_vertical_merge()
    return [b["text"] for b in p.boxes]


@pytest.mark.parametrize(
    "rows,want",
    [
        (("lazy", "dog"), ["lazy dog"]),  # 1
        (("区", "第"), ["区第"]),  # 3
        (("에", "산"), ["에 산"]),  # 6
        (("区", "English"), ["区English"]),  # 7
        (("，", "第"), ["，第"]),  # 9
        (("x", ""), ["x"]),  # 11
        (("中aa", "bb"), ["中aa bb"]),  # 20, also kills swapped arguments at the call site
        (("lazy ", "  dog"), ["lazy dog"]),  # 26: the call site passes stripped texts
        (("text", " 然后"), ["text然后"]),  # 26
    ],
)
def test_merge_uses_the_separator(rows, want):
    assert _merge(*rows) == want


@pytest.mark.parametrize("layout_type", ["table", "figure"])
@pytest.mark.parametrize("rows,want", [(("区", "第"), ["区第"]), (("lazy", "dog"), ["lazy dog"])])
def test_table_and_figure_boxes_take_the_same_rule(layout_type, rows, want):
    # Row 12: C2 (laws) and C4 (flow) reach the join with table and figure boxes, which carry their layout_type here;
    # there is no layout-type branch in the separator.
    assert _merge(*rows, layoutno=f"{layout_type}-0", layout_type=layout_type) == want


def _is_b_text(node):
    return (
        isinstance(node, ast.Subscript)
        and isinstance(node.value, ast.Name)
        and node.value.id == "b"
        and isinstance(node.slice, ast.Constant)
        and node.slice.value == "text"
    )


def test_the_join_calls_the_separator():
    # A value pin cannot tell an equal inline rule from the helper. The call must sit in the assignment that writes
    # b["text"], so a dead call beside an inline rule does not pass. Parsed, so a comment does not pass either.
    tree = ast.parse(textwrap.dedent(inspect.getsource(RAGFlowPdfParser._naive_vertical_merge)))
    joins = [n for n in ast.walk(tree) if isinstance(n, ast.Assign) and any(_is_b_text(t) for t in n.targets)]
    assert len(joins) == 1
    calls = [
        n
        for n in ast.walk(joins[0].value)
        if isinstance(n, ast.Call)
        and isinstance(n.func, ast.Attribute)
        and n.func.attr == "_wrap_separator"
        and [a.id for a in n.args if isinstance(a, ast.Name)] == ["left", "right"]
    ]
    assert len(calls) == 1
