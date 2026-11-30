"""Record RC-353 goldens from the fork's own source (vendor copy), read by path.

insert_citations: the method body is AST-extracted from rag/nlp/search.py and run
with a stub `self` (similarity) and stub tokenizer; one capture call is inserted
before the encode to record the fork's `pieces` / `idx` locals. The splitter,
fix-up, length filter and marker rebuild are the fork's own code.
strip_markup / citation_text_for_chunk: the module and function source run as is.
Run: python3 -B -I record_goldens.py <vendor-root>
"""
import ast
import json
import logging
import re
import sys
import types

import numpy as np

root = sys.argv[1]


def load_func(path, name, extra_globals, before_encode_capture=False):
    src = open(path, encoding="utf-8").read()
    tree = ast.parse(src)
    fn = None
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name == name:
            fn = node
            break
    assert fn is not None, name
    if before_encode_capture:
        # insert `_capture(pieces, idx)` right before `ans_v, _ = embd_mdl.encode(pieces_)`
        body = fn.body
        for i, stmt in enumerate(body):
            if isinstance(stmt, ast.Assign) and "encode" in ast.unparse(stmt):
                cap = ast.parse("_capture(list(pieces), list(idx))").body[0]
                body.insert(i, cap)
                break
        else:
            raise SystemExit("encode statement not found")
    fn.decorator_list = []
    mod = ast.Module(body=[fn], type_ignores=[])
    ast.fix_missing_locations(mod)
    g = dict(extra_globals)
    exec(compile(mod, path, "exec"), g)
    return g[name]


# ---- strip_markup (module loaded by path; it imports only html and re) ----
su_path = f"{root}/common/string_utils.py"
su = types.ModuleType("fork_string_utils")
exec(compile(open(su_path, encoding="utf-8").read(), su_path, "exec"), su.__dict__)
strip_markup = su.strip_markup

citation_text_for_chunk = load_func(f"{root}/api/db/services/reference_payload.py", "citation_text_for_chunk",
                                    {"strip_markup": strip_markup, "Any": object})

strip_inputs = [
    "",
    "plain prose stays",
    "<table><tr><td>Herb</td><td>Dose</td></tr><tr><td>Ma Huang</td><td>9 g</td></tr></table>",
    "<p>First   para</p>\n\n\n<p>Second\tpara</p>",
    "a < b and List<T> and x <- y",
    "<b>bold</b> and <i>it</i>alic",
    "<foo>unknown</foo> element",
    "Fish &amp; chips &lt;tag&gt; &quot;q&quot; &#39;s &#x41; &copy; &nbsp;x",
    "line one&nbsp;\n&nbsp;line two",
    "<bé>not a tag</bé> <bé>x",
    "<br/>break<br />again<BR>",
    "<div class=\"x\">　 wide  space </div>",
    "  \n  lead and trail  \n ",
    "<span>a</span><span>b</span>",
    "&amp text &unknown; &#128512;",
    "<td١>arabic digit after name</td>",
    "<h1_x>underscore</h1_x>",
]
strip_golden = [{"in": s, "out": strip_markup(s)} for s in strip_inputs]

ctext_inputs = [
    {"content_with_weight": "<p>Body</p>", "content": "other", "vision_expansion": "v", "content_ltks": "t"},
    {"content_with_weight": "", "content": "<td>Cell</td>", "content_ltks": "t"},
    {"content": "", "vision_expansion": "<b>Vision</b> text", "content_ltks": "t"},
    {"content_with_weight": "", "content": "", "vision_expansion": "", "content_ltks": "<b>raw</b> ltks"},
    {"cited_content_with_weight": "cited", "content_ltks": ""},
    {},
]
ctext_golden = [{"in": c, "out": citation_text_for_chunk(c)} for c in ctext_inputs]


# ---- insert_citations splitter / rebuild ----
class _Recorder:
    pass


def run_insert(answer):
    rec = {}

    def _capture(pieces, idx):
        rec["pieces"] = pieces
        rec["idx"] = idx

    state = {"n": 0, "i": 0}

    class Qryr:
        def rmWWW(self, t):
            return t

        def hybrid_similarity(self, avec, bvecs, atks, btkss, tkweight, vtweight):
            # piece k scores 1.0 on chunk k only: every eligible piece cites its own chunk
            sim = np.zeros(len(bvecs))
            if state["n"] == 0:  # first pass: record pieces, cite nothing
                return sim, list(sim), list(sim)
            i = state["i"] % state["n"]
            state["i"] += 1
            sim[i] = 1.0
            return sim, list(sim), list(sim)

    class Tok:
        @staticmethod
        def tokenize(t):
            return t

    class Emb:
        def encode(self, texts):
            return [[0.0] for _ in texts], 0

    self = types.SimpleNamespace(qryr=Qryr())
    fn = load_func(f"{root}/rag/nlp/search.py", "insert_citations",
                   {"re": re, "np": np, "logging": logging, "rag_tokenizer": Tok, "_capture": _capture},
                   before_encode_capture=True)
    # first pass with one chunk records the pieces; second pass gives one chunk per eligible piece
    out1, _ = fn(self, answer, ["c"], [[0.0]], Emb())
    if "pieces" not in rec:
        return {"answer": answer, "pieces": None, "idx": None, "cited_all": out1}
    n = len(rec["idx"])
    state["n"], state["i"] = n, 0
    rec2 = dict(rec)
    out2, _ = fn(self, answer, ["c"] * n, [[0.0]] * n, Emb())
    return {"answer": answer, "pieces": rec2["pieces"], "idx": rec2["idx"], "cited_all": out2}


split_inputs = [
    "Hello world. This is a test.",
    "你好世界。这是一个测试。",
    "In his life, a plague struck the town, and he wrote 3.5 books about it.",
    "The dose is 3.5 g daily. Take it with water.",
    "مرحبا بالعالم، هذا اختبار. نعم۔ لا؟ حسنا",
    "Intro text here.\n```python\nx = 1. y = 2.\n```\nAfter the block.",
    "Before fence. ```unterminated code. still code",
    "The answer is here [ID:0]. More text follows!",
    "Short. Hi! A longer sentence goes here?",
    "| a | b |\n| c | d |\nTable done.",
    "Line one\nLine two\nLine three",
    "Is it? yes; no! ok.",
    "",
]
split_golden = [run_insert(a) for a in split_inputs]

json.dump({"strip_markup": strip_golden, "citation_text": ctext_golden, "split": split_golden},
          sys.stdout, ensure_ascii=False, indent=1)
