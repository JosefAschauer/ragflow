"""Generate the Go side's character classes for the text-layer space rule (RC-285, fork invariant 286).

`RAGFlowPdfParser._keeps_text_layer_space` (vendored `deepdoc/parser/pdf_parser.py`) decides with Python's
`str.isspace`, `unicodedata` and the `regex` module's Unicode Line_Break property. Go has no UAX #14 data, so
`internal/deepdoc/parser/pdf/layout/KeepsTextLayerSpace` reads these four classes, derived here over every code
point 0..0x10FFFF (unassigned and private-use included) with the same calls the Python helper makes:

- `space`: `str.isspace`;
- `skip`: general category `M*` or `Cf`, or `P*` with East_Asian_Width W or F (the scan continues past them);
- `punct_keep`: every other `P*` (narrow punctuation keeps the space);
- `unspaced`: `\\p{Line_Break=ID}`, `\\p{Line_Break=SA}` or `\\p{Line_Break=CJ}`.

The Go helper tests the classes in this order, as the Python helper does, so overlaps resolve the same way.
Run in the lab image (its `regex` and `unicodedata` versions are recorded in the file and checked by
`test_text_layer_space`):

    python -B vision_sidecar/gen_text_layer_space_classes.py

Design: docs/develop/audits/rc329_rc285_space_20261128/design.md (U1).
"""
import json
from pathlib import Path
import sys
import unicodedata

import regex

OUT = (Path(__file__).resolve().parent.parent
       / "internal" / "deepdoc" / "parser" / "pdf" / "layout" / "text_layer_space_classes.json")
# The vendored helper's `_UNSPACED_SCRIPT_CHAR` pattern (`test_text_layer_space` checks they are equal).
UNSPACED_PATTERN = (
    r"[\p{Line_Break=Ideographic}\p{Line_Break=Complex_Context}\p{Line_Break=Conditional_Japanese_Starter}]"
)
CLASS_NAMES = ("space", "skip", "punct_keep", "unspaced")


def _classes_of(ch, unspaced):
    names = []
    if ch.isspace():
        names.append("space")
    category = unicodedata.category(ch)
    if category[0] == "M" or category == "Cf":
        names.append("skip")
    elif category[0] == "P":
        names.append("skip" if unicodedata.east_asian_width(ch) in ("W", "F") else "punct_keep")
    if unspaced.match(ch):
        names.append("unspaced")
    return names


def derive():
    """The classes as sorted, merged inclusive [lo, hi] ranges, with the data versions they come from."""
    unspaced = regex.compile(UNSPACED_PATTERN)
    ranges = {name: [] for name in CLASS_NAMES}
    for cp in range(0x110000):
        for name in _classes_of(chr(cp), unspaced):
            spans = ranges[name]
            if spans and spans[-1][1] == cp - 1:
                spans[-1][1] = cp
            else:
                spans.append([cp, cp])
    return {"regex": regex.__version__, "unicodedata": unicodedata.unidata_version, "classes": ranges}


def render(table):
    lines = ['{', ' "generator": "vision_sidecar/gen_text_layer_space_classes.py",',
             ' "regex": %s,' % json.dumps(table["regex"]),
             ' "unicodedata": %s,' % json.dumps(table["unicodedata"]),
             ' "classes": {']
    names = list(table["classes"])
    for i, name in enumerate(names):
        tail = "," if i < len(names) - 1 else ""
        lines.append('  %s: %s%s' % (json.dumps(name), json.dumps(table["classes"][name], separators=(",", ":")), tail))
    lines += [' }', '}', '']
    return "\n".join(lines)


def main():
    OUT.write_text(render(derive()), encoding="utf-8")
    print("wrote", OUT, file=sys.stderr)


if __name__ == "__main__":
    main()
