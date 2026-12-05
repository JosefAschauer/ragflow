#
#  Copyright 2025 The InfiniFlow Authors. All Rights Reserved.
#
#  Licensed under the Apache License, Version 2.0 (the "License");
#  you may not use this file except in compliance with the License.
#  You may obtain a copy of the License at
#
#      http://www.apache.org/licenses/LICENSE-2.0
#
#  Unless required by applicable law or agreed to in writing, software
#  distributed under the License is distributed on an "AS IS" BASIS,
#  WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
#  See the License for the specific language governing permissions and
#  limitations under the License.
#
"""Where a PDF's text came from: typeset glyphs, or OCR over a page image.

A usable text layer is not the same as trustworthy text. A scanned page whose
creator ran OCR carries text that reads fine to
:func:`~deepdoc.parser.ocr_language._usable_text_layer` yet is a machine
transcription of pixels — the same content the vision index already holds as a
crop, only degraded. Telling the two apart needs the structural signature of an
OCR layer rather than any judgement about the text itself:

* the page is covered by a full-bleed image, and
* the text is drawn in PDF render mode 3 (invisible), sitting over that image
  purely so it can be selected and searched.

Both are read from the file, so a corpus can be classified without reparsing.
"""

from __future__ import annotations

import logging

INVISIBLE_RENDER_MODE = 3
# Scanner output routinely wraps the whole page — image and text alike — in one
# Form XObject, so the page's own stream is just `/Fm0 Do`. One level of
# recursion reaches that; deeper nesting is not something scanners produce.
_MAX_XOBJECT_DEPTH = 1

# A page is "image-backed" when a SINGLE image covers essentially all of it.
IMAGE_BACKED_COVERAGE = 0.8
# Typeset pages mix fonts (headings, body, italics); an OCR layer reports one
# synthetic font, often none at all.
TYPESET_FONT_VARIETY = 3


def _page_image_coverage(page) -> float:
    """Largest single image's share of the page area (clamped to 1.0).

    Deliberately the maximum and not the sum: a figure-dense but perfectly
    native page carries a dozen small images whose areas add up past any
    threshold, while the thing being detected is one image covering the page.
    """
    area = float(page.width) * float(page.height)
    if area <= 0:
        return 0.0
    largest = 0.0
    for image in page.images or []:
        width = abs(float(image.get("x1", 0)) - float(image.get("x0", 0)))
        height = abs(float(image.get("bottom", 0)) - float(image.get("top", 0)))
        largest = max(largest, width * height)
    return min(largest / area, 1.0)


def _render_modes(stream_object, resources, reader, depth: int = 0) -> list[int]:
    """Text render modes actually SET by a content stream, following Form
    XObjects.

    Reads tokenized operators rather than the serialized bytes. A regex over
    the bytes cannot tell an operator from the same characters inside a string
    literal — "(see figure 3 Tr for details)" reads as invisible text — and it
    misses real-number operands such as ``3.0 Tr``.
    """
    from pypdf.generic import ContentStream

    modes: list[int] = []
    operations = ContentStream(stream_object, reader).operations
    xobjects = None
    for operands, operator in operations:
        if operator == b"Tr" and operands:
            try:
                modes.append(int(float(operands[0])))
            except (TypeError, ValueError):
                logging.warning("text-provenance: unreadable Tr operand %r", operands[0])
        elif operator == b"Do" and operands and depth < _MAX_XOBJECT_DEPTH:
            if xobjects is None:
                try:
                    xobjects = (resources or {}).get("/XObject") or {}
                    xobjects = xobjects.get_object() if hasattr(xobjects, "get_object") else xobjects
                except Exception:
                    logging.exception("text-provenance: unreadable XObject resources")
                    xobjects = {}
            form = xobjects.get(operands[0]) if xobjects else None
            form = form.get_object() if hasattr(form, "get_object") else form
            if form is not None and form.get("/Subtype") == "/Form":
                modes.extend(_render_modes(form, form.get("/Resources") or resources, reader, depth + 1))
    return modes


def invisible_text_ratio(modes) -> float:
    """Share of the render modes set by a page that are invisible.

    Returns 0.0 for a page that never sets one — PDF's default is mode 0
    (fill), i.e. painted text. The opposite default would call every
    born-digital page a scan.
    """
    modes = list(modes)
    if not modes:
        return 0.0
    return sum(1 for mode in modes if mode == INVISIBLE_RENDER_MODE) / len(modes)


def classify_pdf(path, sample_fractions=(0.2, 0.4, 0.6, 0.8)) -> dict:
    """Classify one PDF as ``native``, ``ocr`` or ``mixed``.

    An invisible text layer decides on its own; otherwise a scan needs both an
    image-backed page and a fontless text layer. Image coverage ALONE is never
    enough — a publisher's page master is a full-bleed image under perfectly
    real typeset text, and judging on coverage called twelve such books scans.
    Conversely font variety alone misses professionally scanned books, which
    carry as many as nineteen embedded fonts. The measurements travel with the
    verdict so a corpus can be re-sliced on a different rule without being
    re-read.
    """
    import pdfplumber
    from pypdf import PdfReader

    coverages: list[float] = []
    invisible: list[float] = []
    fonts: set[str] = set()
    pages_sampled = 0

    with pdfplumber.open(path) as pdf:
        total = len(pdf.pages)
        if not total:
            return {"provenance": "unknown", "image_coverage": 0.0, "invisible_text_ratio": 0.0, "font_variety": 0, "pages_sampled": 0}
        indices = sorted({min(total - 1, int(total * fraction)) for fraction in sample_fractions})
        for index in indices:
            page = pdf.pages[index]
            coverages.append(_page_image_coverage(page))
            fonts |= {str(char.get("fontname", "")) for char in (page.chars or [])[:400]}
            pages_sampled += 1

    try:
        reader = PdfReader(str(path))
        for index in indices:
            if index >= len(reader.pages):
                continue
            page = reader.pages[index]
            contents = page.get_contents()
            if contents is None:
                invisible.append(0.0)
                continue
            invisible.append(invisible_text_ratio(_render_modes(contents, page.get("/Resources"), reader)))
    except Exception:
        # Unread evidence is NOT evidence of visible text. Report the ratio as
        # unmeasured so a scan whose render modes could not be read is never
        # mistaken for a native document with a genuine 0.0.
        logging.exception("text-provenance: render-mode inspection failed for %s", path)
        invisible = []

    coverage = sum(coverages) / len(coverages) if coverages else 0.0
    measured = len(invisible) > 0
    invisible_share = sum(invisible) / len(invisible) if measured else 0.0
    image_backed = coverage >= IMAGE_BACKED_COVERAGE

    if not measured:
        provenance = "unknown"
    elif invisible_share > 0.5 or max(invisible, default=0.0) >= 0.9:
        # Text nobody can see is not this document's typesetting — it was laid
        # over something else to make it selectable. Either the sample is
        # dominated by it, or one whole page is invisible: a half-sampled scan
        # lands exactly on 0.5 and would otherwise fall through to the font
        # rule. Coverage is not consulted, because an image painted inside a
        # Form XObject never appears in the page's own image list.
        provenance = "ocr"
    elif image_backed and len(fonts) < TYPESET_FONT_VARIETY:
        # Fontless text on a full-bleed image: the same overlay, from a
        # producer that never bothered to set a render mode.
        provenance = "ocr"
    elif image_backed:
        # Real typeset text on a page master — a publisher's layout, not a scan.
        provenance = "mixed"
    else:
        provenance = "native"

    return {
        "provenance": provenance,
        "image_coverage": round(coverage, 3),
        "invisible_text_ratio": round(invisible_share, 3) if measured else None,
        "font_variety": len(fonts),
        "pages_sampled": pages_sampled,
    }


# Per-page decision used by the parser (RC-128): does this page's own text layer
# hold the text a reader sees, or was it laid over (or under) a scan?
HIDDEN_RENDER_MODES = (3, 7)
HIDDEN_SHARE = 0.5
# Forms nest in born-digital output (a page placed in a page); scanners do not go deep.
_MAX_FORM_DEPTH = 8


class _Unmeasured(Exception):
    """The content stream could not be read completely; its text cannot be trusted as visible."""


def _matmul(m, n):
    a, b, c, d, e, f = m
    a2, b2, c2, d2, e2, f2 = n
    return (a * a2 + b * c2, a * b2 + b * d2, c * a2 + d * c2, c * b2 + d * d2, e * a2 + f * c2 + e2, e * b2 + f * d2 + f2)


def _resolved(obj):
    return obj.get_object() if hasattr(obj, "get_object") else obj


def _flag(value) -> bool:
    """A PDF boolean as Python: pypdf's ``BooleanObject(False)`` is truthy, so compare instead of ``bool()``."""
    return _resolved(value) == True  # noqa: E712


def _shown_bytes(operands, operator) -> int:
    """String bytes a text-showing operator paints (a glyph proxy)."""
    if operator == b"TJ":
        items = operands[0] if operands else []
        return sum(len(getattr(item, "original_bytes", item)) for item in items if isinstance(item, (str, bytes)))
    if operator in (b"Tj", b"'"):
        text = operands[0] if operands else b""
    else:  # b'"': aw ac string
        text = operands[2] if len(operands) > 2 else b""
    if not isinstance(text, (str, bytes)):
        raise _Unmeasured(f"text operand {text!r}")
    return len(getattr(text, "original_bytes", text))


class _PageWalk:
    """Shown text and opaque image draws of one page, in paint order."""

    def __init__(self, reader, box):
        self.reader = reader
        self.box = box  # (x0, y0, x1, y1) in default user space: the visible (crop) box
        self.events = []  # ("text", bytes, hidden_by_state) | ("image", coverage)
        self.forms = set()

    def _coverage(self, ctm) -> float:
        a, b, c, d, e, f = ctm
        xs = [e, a + e, c + e, a + c + e]
        ys = [f, b + f, d + f, b + d + f]
        x0, y0, x1, y1 = self.box
        width = min(max(xs), x1) - max(min(xs), x0)
        height = min(max(ys), y1) - max(min(ys), y0)
        area = (x1 - x0) * (y1 - y0)
        return max(width, 0.0) * max(height, 0.0) / area if area > 0 else 0.0

    @staticmethod
    def _gs_opaque(state) -> bool:
        return state["ca"] >= 1 and not state["smask"] and state["bm"] in ("/Normal", "/Compatible")

    def walk(self, stream, resources, state, depth=0):
        """Walk one content stream from ``state`` (a Form inherits the graphics state at its ``Do``)."""
        resources = _resolved(resources) or {}
        xobjects = _resolved(resources.get("/XObject")) or {}
        extgstates = _resolved(resources.get("/ExtGState")) or {}
        state = dict(state)
        stack = []
        from pypdf.generic import ContentStream

        for operands, operator in ContentStream(stream, self.reader).operations:
            if operator == b"q":
                stack.append(dict(state))
            elif operator == b"Q":
                if stack:
                    state = stack.pop()
            elif operator == b"cm":
                state["ctm"] = _matmul(tuple(float(x) for x in operands), state["ctm"])
            elif operator == b"Tr":
                try:
                    state["tr"] = int(float(operands[0]))
                except (IndexError, TypeError, ValueError) as e:
                    raise _Unmeasured(f"Tr operand {operands!r}") from e
            elif operator == b"gs":
                gs = _resolved(extgstates.get(operands[0])) if operands else None
                if gs is None:
                    raise _Unmeasured(f"unknown ExtGState {operands!r}")
                if "/ca" in gs:
                    state["ca"] = float(gs["/ca"])
                if "/SMask" in gs:
                    state["smask"] = _resolved(gs["/SMask"]) != "/None"
                if "/BM" in gs:
                    bm = _resolved(gs["/BM"])
                    state["bm"] = str(bm[0] if isinstance(bm, list) and bm else bm)
            elif operator in (b"Tj", b"TJ", b"'", b'"'):
                hidden = state["tr"] in HIDDEN_RENDER_MODES or state["ca"] <= 0
                self.events.append(("text", _shown_bytes(operands, operator), hidden))
            elif operator == b"INLINE IMAGE":
                settings = operands.get("settings", {}) if isinstance(operands, dict) else {}
                stencil = _flag(settings.get("/IM", settings.get("/ImageMask", False)))
                if not stencil and self._gs_opaque(state):
                    self.events.append(("image", self._coverage(state["ctm"])))
            elif operator == b"Do":
                if not operands:
                    raise _Unmeasured("Do without a name")
                xobject = _resolved(xobjects.get(operands[0]))
                if xobject is None:
                    raise _Unmeasured(f"unknown XObject {operands[0]!r}")
                subtype = xobject.get("/Subtype")
                if subtype == "/Image":
                    opaque = not (xobject.get("/SMask") is not None or xobject.get("/Mask") is not None
                                  or _flag(xobject.get("/ImageMask", False)))
                    if opaque and self._gs_opaque(state):
                        self.events.append(("image", self._coverage(state["ctm"])))
                elif subtype == "/Form":
                    key = id(xobject)
                    if depth >= _MAX_FORM_DEPTH or key in self.forms:
                        raise _Unmeasured("Form nesting too deep or cyclic")
                    self.forms.add(key)
                    matrix = tuple(float(x) for x in xobject.get("/Matrix", (1, 0, 0, 1, 0, 0)))
                    self.walk(xobject, xobject.get("/Resources") or resources, dict(state, ctm=_matmul(matrix, state["ctm"])), depth + 1)
                    self.forms.discard(key)

    def hidden_share(self) -> float:
        """Share of shown text bytes nobody can see: invisible by state, or painted under later opaque images
        that together cover most of the page."""
        total = hidden = 0
        covered_after = 0.0
        for event in reversed(self.events):
            if event[0] == "image":
                covered_after += event[1]
                continue
            total += event[1]
            if event[2] or covered_after >= IMAGE_BACKED_COVERAGE:
                hidden += event[1]
        return hidden / total if total else 0.0


def page_text_source(pypdf_page, reader, chars, raster_rotated, representable) -> dict:
    """``{"source": "text"|"ocr", "reason", "hidden_share"}`` for one PDF page (RC-128).

    ``chars`` are the page's usable characters (already filtered and cleared when garbled); ``representable`` tells
    whether the OCR recogniser could spell a text. A page whose rendering does not match its characters (rotated
    raster), that has none, or whose text is hidden over or under a scan is OCRed; every other page reads its own
    text layer. An unreadable content stream counts as hidden: re-OCR costs time, a wrong layer costs text.
    """
    if raster_rotated:
        return {"source": "ocr", "reason": "raster_rotated", "hidden_share": None}
    if not chars:
        return {"source": "ocr", "reason": "no_text_layer", "hidden_share": None}
    try:
        if pypdf_page is None:
            raise _Unmeasured("no pypdf page")
        crop = pypdf_page.cropbox
        walk = _PageWalk(reader, (float(crop.left), float(crop.bottom), float(crop.right), float(crop.top)))
        contents = pypdf_page.get_contents()
        if contents is not None:
            walk.walk(contents, pypdf_page.get("/Resources"),
                      {"ctm": (1.0, 0.0, 0.0, 1.0, 0.0, 0.0), "tr": 0, "ca": 1.0, "smask": False, "bm": "/Normal"})
        share = walk.hidden_share()
    except Exception as e:
        logging.warning("text-provenance: page content unmeasured (%s); OCR it", e)
        return {"source": "ocr", "reason": "unmeasured", "hidden_share": None}
    if share > HIDDEN_SHARE:
        text = "".join(c.get("text", "") for c in chars)
        if not representable(text):
            # Re-OCR with a recogniser that cannot spell this script yields garbage; the layer is the best text.
            return {"source": "text", "reason": "hidden_unrepresentable", "hidden_share": round(share, 3)}
        return {"source": "ocr", "reason": "hidden_text_layer", "hidden_share": round(share, 3)}
    return {"source": "text", "reason": "visible_text_layer", "hidden_share": round(share, 3)}
