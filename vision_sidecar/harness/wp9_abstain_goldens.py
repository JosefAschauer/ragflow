"""WP9 U11 goldens: what CPython and the fork's own functions answer, for the Go ports.

  python -B harness/wp9_abstain_goldens.py indent  -> ../internal/pyvalue/testdata/indent_goldens.json (U11a)

`indent`: json.dumps(value, indent=2, ensure_ascii=...) for both ensure_ascii values over inputs carried as
json.dumps text (NaN/Infinity allowed, lone surrogates escaped), read on the Go side with pyvalue.JSONLoads.
test_wp9_abstain_goldens.py reruns this generator and diffs.
"""
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
SIDECAR = HERE.parent
sys.path.insert(0, str(SIDECAR))

INDENT_INPUTS = [
    [], {}, [[]], {"a": {}}, [{"b": [1, 2]}, {}],
    {"z": 1, "a": 2, "m": {"y": [True, False, None], "b": 0.5}},
    1.0, -0.0, 10**30, float("nan"), float("inf"), float("-inf"), [1.0, 2, 1e16, 1.5e-7],
    "plain", "café 中文", "\U0001F600 astral", "\ud800 lone", "ctl \x01\x1f\x7f tab\t nl\n \"q\" \\ /",
    "  <&>",
    {"é": "é", "": ""},
    [{"preview": "Müller — Abb. 3", "crops": ["kb-1", "kb-2"], "score": float("nan")}],
]


def indent():
    cells = []
    for value in INDENT_INPUTS:
        cells.append({"input": json.dumps(value), "ascii": json.dumps(value, indent=2, ensure_ascii=True),
                      "unicode": json.dumps(value, indent=2, ensure_ascii=False)})
    return {"cells": cells}


SECTIONS = {"indent": indent}

if __name__ == "__main__":
    sys.stdout.write(json.dumps(SECTIONS[sys.argv[1]](), indent=1) + "\n")
