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
