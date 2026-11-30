"""Fork insert_citations with the real tokenizer and term weights, zero vectors.

Runs inside the lab api container (fork venv, infinity rag_tokenizer and its
dictionaries), from stdin, with python3 -B -I. The vendor copy is /sidecar/vendor.
insert_citations is AST-extracted from rag/nlp/search.py and run with a
FulltextQueryer whose term-weight dealer is the real one (no synonym dealer:
token similarity does not use it).
"""
import ast
import json
import logging
import re
import sys

sys.path.insert(0, "/sidecar/vendor")
import types  # noqa: E402

import numpy as np  # noqa: E402

# rag_tokenizer.tokenize reads only settings.DOC_ENGINE_INFINITY; a stub keeps
# common.settings from loading the service config (non-Infinity engine).
_settings = types.ModuleType("common.settings")
_settings.DOC_ENGINE_INFINITY = False
sys.modules["common.settings"] = _settings
import common  # noqa: E402

common.settings = _settings

from rag.nlp import rag_tokenizer, term_weight  # noqa: E402
from rag.nlp.query import FulltextQueryer  # noqa: E402

src_path = "/sidecar/vendor/rag/nlp/search.py"
tree = ast.parse(open(src_path, encoding="utf-8").read())
fn = next(n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == "insert_citations")
fn.decorator_list = []
mod = ast.Module(body=[fn], type_ignores=[])
ast.fix_missing_locations(mod)
g = {"re": re, "np": np, "logging": logging, "rag_tokenizer": rag_tokenizer}
exec(compile(mod, src_path, "exec"), g)
insert_citations = g["insert_citations"]

qryr = FulltextQueryer.__new__(FulltextQueryer)
qryr.tw = term_weight.Dealer()


class Self:
    pass


self = Self()
self.qryr = qryr


class ZeroEmb:
    def encode(self, texts):
        return [[0.0] * 4 for _ in texts], 0


CASES = [
    {
        "answer": "Cold winds bring a fever and a stiff neck in early spring. Sound sleep needs a calm mind.",
        "chunks": [
            "Sound sleep depends on a calm mind and a regular evening routine.",
            "Cold winds bring a fever and a stiff neck in early spring.",
            "Rivers flood the valley when the snow melts in the mountains.",
        ],
    },
    {
        "answer": "春天的寒风会带来发热和颈部僵硬。安稳的睡眠需要平静的心。",
        "chunks": [
            "安稳的睡眠取决于平静的心和规律的作息。",
            "春天的寒风会带来发热和颈部僵硬。",
            "山上的雪融化时河水会淹没山谷。",
        ],
    },
]

out = []
for case in CASES:
    n = len(case["chunks"])
    ans, idx = insert_citations(self, case["answer"], list(case["chunks"]), [[0.0] * 4 for _ in range(n)], ZeroEmb(),
                                tkweight=0.7, vtweight=0.3)
    out.append({"answer": case["answer"], "chunks": case["chunks"], "want": ans, "cited": sorted(int(i) for i in idx)})
json.dump(out, sys.stdout, ensure_ascii=False, indent=1)
