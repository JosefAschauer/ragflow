"""RC-408 (fork invariant 297): a line wrap inside a script written without word spaces is not a word boundary.

Design: docs/develop/audits/p_parsers_20261202/rc408_lab/DESIGN.md (cells G-*/S-*). The vendored
`RAGFlowPdfParser._wrap_separator` (fork e167b23bc, byte-for-byte) writes no space when the last base character of the
upper text (invariant 286, `_keeps_text_layer_space`) or the first character of the lower text is of Line_Break ID /
SA / CJ; Hangul syllables and conjoining jamo keep the space until RC-351, compatibility jamo do not. Its two vendored writers, and the Go twin `wrapSeparator` in
`mergeTwoBoxes`, share one rule:

- the shared cells `internal/deepdoc/parser/pdf/layout/testdata/rc408_wrap_cells.json` (the fork pin's 40 cells and
  row 11, also run by Go's `TestWrapSeparatorCells`; in the lab-runtime suite the layout directory is mounted
  read-only at `/internal/deepdoc/parser/pdf/layout`, README "Lab-runtime test suite") through `_wrap_separator`;
- LINE_CELLS: `_chars_text` joins the lines of one detection box with it, the left side being the text joined so far
  (D3), so a line of wide punctuation only is skipped to the base before it (S-acc). Each line is a run of touching
  5 pt glyphs on its own 10 pt band, 20 pt below the one before, so no geometric gap and no shared band;
- MERGE_CELLS: `_naive_vertical_merge` joins two stacked boxes of one layout block with it (the fork pin's merge
  cells; table and figure boxes take the same rule, row 12);
- the AST pins: in both writers the helper's return value is the separator operand of the one join that writes the
  text, and `_chars_text` no longer consults `_CJK_PATTERN`.

All of it runs through the verified vendor tree in a fresh process (LAB_RUNTIME tier, as `test_rc344_gap_guard`).
"""
import ast
import json
from pathlib import Path
import subprocess
import sys
import textwrap
import unittest

HERE = Path(__file__).resolve().parent
CELLS = HERE.parent / "internal" / "deepdoc" / "parser" / "pdf" / "layout" / "testdata" / "rc408_wrap_cells.json"
LAB_RUNTIME = Path(sys.prefix).resolve() == Path("/lab-python") and Path("/lab-assets").is_dir()

# (id, lines of one detection box, joined text)
LINE_CELLS = [
    ("S-1 han", ["区", "第"], "区第"),
    ("S-2 thai", ["ธ", "น"], "ธน"),
    ("S-3 hangul keeps the space (D1, RC-351)", ["에", "산"], "에 산"),
    ("S-4 han|latin", ["区", "English"], "区English"),
    ("S-4 latin|han", ["text", "然后"], "text然后"),
    ("S-5 wide comma line|han", ["，", "第"], "，第"),
    ("S-6 hangul|han", ["가", "中"], "가中"),
    ("S-6 han|hangul", ["中", "가"], "中가"),
    ("S-7 latin control", ["lazy", "dog"], "lazy dog"),
    ("S-acc wide comma line judged on the joined text (D3)", ["区", "，", "English"], "区，English"),
    ("S-8 right side does not skip wide punctuation", ["text", "（中"], "text （中"),
]

# (id, stacked box texts, layout type, merged texts): fork e167b23bc test_merge_uses_the_separator and
# test_table_and_figure_boxes_take_the_same_rule (record rows 1, 3, 6, 7, 9, 11, 12, 20, 26)
MERGE_CELLS = [
    ("1 latin control", ["lazy", "dog"], "text", ["lazy dog"]),
    ("3 han", ["区", "第"], "text", ["区第"]),
    ("6 hangul keeps the space (RC-351)", ["에", "산"], "text", ["에 산"]),
    ("7 han|latin", ["区", "English"], "text", ["区English"]),
    ("9 wide comma|han", ["，", "第"], "text", ["，第"]),
    ("11 empty lower box", ["x", ""], "text", ["x"]),
    ("20 boundary rune only (argument order)", ["中aa", "bb"], "text", ["中aa bb"]),
    ("26 stripped operands, latin", ["lazy ", "  dog"], "text", ["lazy dog"]),
    ("26 stripped operands, han right", ["text", " 然后"], "text", ["text然后"]),
    ("12 table, han", ["区", "第"], "table", ["区第"]),
    ("12 table, latin", ["lazy", "dog"], "table", ["lazy dog"]),
    ("12 figure, han", ["区", "第"], "figure", ["区第"]),
    ("12 figure, latin", ["lazy", "dog"], "figure", ["lazy dog"]),
]

SCRIPT = r'''
import inspect, json, os, sys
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

W, H, STEP = 5.0, 10.0, 20.0


def box_chars(lines):
    chars = []
    for n, s in enumerate(lines):
        top, x = 100.0 + STEP * n, 10.0
        for t in s:
            chars.append({"text": t, "x0": x, "x1": x + W, "top": top, "bottom": top + H, "width": W, "height": H,
                          "upright": True, "fontname": "Helvetica"})
            x += W
    return chars


def merge(texts, layout_type):
    p = P.__new__(P)
    p.is_english = False
    p.mean_height = [10]
    p.mean_width = [10]
    p.boxes = [{"page_number": 1, "text": t, "top": 12 * i, "bottom": 12 * i + 10, "x0": 0, "x1": 100,
                "layoutno": layout_type + "-0", "layout_type": layout_type} for i, t in enumerate(texts)]
    p._naive_vertical_merge()
    return [b["text"] for b in p.boxes]


cases = json.loads(CASES)
cells = json.load(open(CELLS, encoding="utf-8"))["cells"]
print("RESULT" + json.dumps({
    "sep": [P._wrap_separator(c["left"], c["right"]) for c in cells],
    "lines": {name: P._chars_text(box_chars(lines)) for name, lines in cases["lines"]},
    "merge": {name: merge(texts, layout_type) for name, texts, layout_type in cases["merge"]},
    "src": {name: inspect.getsource(getattr(P, name)) for name in ("_chars_text", "_naive_vertical_merge")},
}))
'''


def _plus_chain(node):
    """The operands of a left-nested ``a + b + c`` chain, in order."""
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        return _plus_chain(node.left) + _plus_chain(node.right)
    return [node]


def _name(node):
    return node.id if isinstance(node, ast.Name) else None


def _is_separator_call(node, left, right):
    return (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "_wrap_separator"
            and not node.keywords and [_name(a) for a in node.args] == [left, right])


def _is_b_text(node):
    return (isinstance(node, ast.Subscript) and isinstance(node.value, ast.Name) and node.value.id == "b"
            and isinstance(node.slice, ast.Constant) and node.slice.value == "text")


@unittest.skipUnless(LAB_RUNTIME, "needs the lab runtime's Python, regex and the vendored fork")
class WrapSeparatorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cells = json.loads(CELLS.read_text(encoding="utf-8"))["cells"]
        cases = json.dumps({"lines": [(n, lines) for n, lines, _ in LINE_CELLS],
                            "merge": [(n, texts, lt) for n, texts, lt, _ in MERGE_CELLS]}, ensure_ascii=True)
        proc = subprocess.run([sys.executable, "-B", "-c",
                               "HERE = %r\nCELLS = %r\nCASES = %r\n" % (str(HERE), str(CELLS), cases) + SCRIPT],
                              capture_output=True, text=True, timeout=600)
        line = [x for x in proc.stdout.splitlines() if x.startswith("RESULT")]
        if proc.returncode or not line:
            raise AssertionError("vendored helper process failed:\n" + proc.stdout[-3000:] + proc.stderr[-6000:])
        cls.got = json.loads(line[-1][len("RESULT"):])
        cls.trees = {name: ast.parse(textwrap.dedent(src)) for name, src in cls.got["src"].items()}

    def test_cell_ids_are_unique(self):
        for ids in ([c["id"] for c in self.cells], [c[0] for c in LINE_CELLS], [c[0] for c in MERGE_CELLS]):
            self.assertEqual(len(ids), len(set(ids)))

    def test_shared_cells_hold_for_the_vendored_helper(self):
        self.assertEqual(len(self.cells), 41)
        self.assertEqual(sum(c["sep"] == " " for c in self.cells), 16)
        for cell, got in zip(self.cells, self.got["sep"], strict=True):
            with self.subTest(cell=cell["id"]):
                self.assertEqual(got, cell["sep"])

    def test_line_join_in_chars_text(self):
        for name, _, want in LINE_CELLS:
            with self.subTest(cell=name):
                self.assertEqual(self.got["lines"][name], want)

    def test_box_merge_in_naive_vertical_merge(self):
        for name, _, _, want in MERGE_CELLS:
            with self.subTest(cell=name):
                self.assertEqual(self.got["merge"][name], want)

    def test_naive_vertical_merge_join_writes_the_separator(self):
        # A value pin cannot tell an equal inline rule from the helper: the one assignment that writes b["text"] must be
        # (left + _wrap_separator(left, right) + right).strip(), the helper's value a direct operand of the join.
        tree = self.trees["_naive_vertical_merge"]
        joins = [n for n in ast.walk(tree) if isinstance(n, (ast.Assign, ast.AugAssign))
                 and any(_is_b_text(t) for t in (n.targets if isinstance(n, ast.Assign) else [n.target]))]
        self.assertEqual(len(joins), 1)
        value = joins[0].value
        if not (isinstance(value, ast.Call) and isinstance(value.func, ast.Attribute) and value.func.attr == "strip"
                and not value.args):
            self.fail(ast.dump(value))
        chain = _plus_chain(value.func.value)
        self.assertEqual(len(chain), 3, ast.dump(value))
        self.assertEqual([_name(chain[0]), _name(chain[2])], ["left", "right"])
        self.assertTrue(_is_separator_call(chain[1], "left", "right"), ast.dump(chain[1]))

    def test_chars_text_line_join_writes_the_separator(self):
        # The returned text has two writes: its empty start and, per line, joined + _wrap_separator(joined, line) +
        # line, the helper's value a direct operand of the join. No inline rule beside it, no _CJK_PATTERN left.
        func = self.trees["_chars_text"].body[0]
        if not isinstance(func, ast.FunctionDef):
            self.fail(ast.dump(func))
        ret = func.body[-1]
        if not (isinstance(ret, ast.Return) and isinstance(ret.value, ast.Name)):
            self.fail(ast.dump(ret))
        acc = ret.value.id
        writes = [n for n in ast.walk(func) if isinstance(n, (ast.Assign, ast.AugAssign, ast.AnnAssign))
                  and any(_name(t) == acc for t in (n.targets if isinstance(n, ast.Assign) else [n.target]))]
        self.assertEqual(len(writes), 2, [ast.dump(w) for w in writes])
        init, join = writes
        if not (isinstance(init, ast.Assign) and isinstance(init.value, ast.Constant) and init.value.value == ""):
            self.fail(ast.dump(init))
        if not isinstance(join, ast.Assign):
            self.fail(ast.dump(join))
        chain = _plus_chain(join.value)
        self.assertEqual(len(chain), 3, ast.dump(join.value))
        self.assertEqual(_name(chain[0]), acc, ast.dump(chain[0]))
        line = _name(chain[2])
        self.assertIsNotNone(line, ast.dump(chain[2]))
        self.assertTrue(_is_separator_call(chain[1], acc, line), ast.dump(chain[1]))
        self.assertFalse([n for n in ast.walk(func) if isinstance(n, ast.Attribute) and n.attr == "_CJK_PATTERN"])


if __name__ == "__main__":
    unittest.main()
