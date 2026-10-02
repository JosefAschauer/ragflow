#
#  Copyright 2026 The InfiniFlow Authors. All Rights Reserved.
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

"""Landscape PDF page detection and normalization.

Shared across all PDF parsing engines (RAGFlowPdfParser, DoclingParser,
VisionParser) and the vision rendering path in task_executor.
"""

from __future__ import annotations

import logging
import re
from io import BytesIO
from pathlib import Path

import numpy as np
import pdfplumber
from PIL import Image
from pypdf import PdfReader, PdfWriter


def text_readability_score(text: str) -> float:
    """Score how readable extracted text is — higher means more real words.

    When pdfplumber extracts text from a page rotated the wrong way, words
    appear reversed (e.g. "secnetnes" instead of "sentences").  This function
    detects that by checking how many extracted tokens look like real
    forward-reading words (contain early vowels, match common short words).
    """
    tokens = re.findall(r"[a-zA-Z]{3,}", text)
    if not tokens:
        return 0.0
    vowels = frozenset("aeiouAEIOU")
    # Real words almost always have a vowel in the first 3 characters
    vowel_hits = sum(1 for t in tokens if any(c in vowels for c in t[:3]))
    # Common function words that only appear in forward text
    common = frozenset({
        "the", "and", "for", "with", "that", "this", "from", "have", "are",
        "was", "not", "but", "can", "all", "has", "its", "will", "each",
        "which", "their", "been", "would", "make", "like", "than", "into",
        "some", "could", "them", "other", "also", "after", "use", "two",
        "how", "our", "work", "first", "well", "way", "even", "new",
        "page", "line", "text", "table", "figure", "section", "number",
    })
    lower_tokens = {t.lower() for t in tokens}
    common_hits = len(lower_tokens & common)
    return vowel_hits + common_hits * 3.0


def choose_landscape_rotation(
    page_idx: int,
    src_path: str,
    logger: logging.Logger,
) -> int | None:
    """Decide whether a landscape page needs CW (+90) or CCW (-90) rotation.

    Extracts text from the original page and two rotated candidates via
    pdfplumber.  A rotation is selected only when it is strictly more
    readable than the original page.

    Returns +90, -90, or 0 when text establishes the page orientation.  Returns
    None only when every score is 0 (scanned page with no embedded text — the
    caller should fall back to image-based detection).
    """
    pdf_bytes = Path(src_path).read_bytes()
    scores = {}
    for angle in (0, 90, -90):
        try:
            reader = PdfReader(BytesIO(pdf_bytes))
            if angle:
                reader.pages[page_idx].rotate(angle)
            writer = PdfWriter()
            writer.add_page(reader.pages[page_idx])
            buf = BytesIO()
            writer.write(buf)
            buf.seek(0)
            with pdfplumber.open(buf) as pdf:
                text = pdf.pages[0].extract_text() or ""
            scores[angle] = text_readability_score(text)
        except Exception as exc:
            logger.debug("rotation probe %+d° failed for page %d: %s", angle, page_idx + 1, exc)
            scores[angle] = 0.0

    logger.debug(
        "page %d orientation: original(0)=%.1f  CW(+90)=%.1f  CCW(-90)=%.1f",
        page_idx + 1, scores.get(0, 0), scores.get(90, 0), scores.get(-90, 0),
    )
    # When both directions score 0 (scanned page, no embedded text),
    # return None so the caller can fall back to image-based detection.
    if all(score == 0 for score in scores.values()):
        return None
    best_rotation = 90 if scores.get(90, 0) >= scores.get(-90, 0) else -90
    if scores[best_rotation] <= scores.get(0, 0):
        return 0
    return best_rotation


def choose_landscape_rotation_image(page_img: Image.Image, logger: logging.Logger) -> int:
    """Fallback for scanned pages: rotate only column-dominant line structure.

    For scanned landscape pages (no embedded text), horizontal text lines have
    at least as much row-ink variance as column-ink
    variance and are already upright, so return 0.  For sideways text (column
    variance dominates), compare top-half vs bottom-half ink density after each
    rotation. Documents typically have more content in the upper portion.
    Returns 0, +90, or -90.
    """
    gray = np.array(page_img.convert("L"), dtype=np.float32)
    binary = (gray < 180.0).astype(np.float32)
    row_var = float(binary.sum(axis=1).var())
    col_var = float(binary.sum(axis=0).var())
    if row_var >= col_var:
        logger.debug("image orientation: horizontal line structure; leave unrotated")
        return 0

    cw = page_img.rotate(-90, expand=True)   # PIL -90° = visual CW
    ccw = page_img.rotate(90, expand=True)   # PIL +90° = visual CCW

    def top_bias(img: Image.Image) -> float:
        """Positive when upper half has more ink than lower half."""
        gray = np.array(img.convert("L"), dtype=np.float32)
        binary = (gray < 180.0).astype(np.float32)
        mid = binary.shape[0] // 2
        top_ink = binary[:mid].sum()
        bot_ink = binary[mid:].sum()
        # Runtime type-checking rejects np.float32 against the `float` hint
        # (observed 2026-07-04: every landscape page failed to render, which
        # fail-closed whole books). numpy scalars must be cast at the boundary.
        return float(top_ink - bot_ink)

    bias_cw = top_bias(cw)
    bias_ccw = top_bias(ccw)
    logger.debug("image orientation: CW top_bias=%.0f  CCW top_bias=%.0f", bias_cw, bias_ccw)
    return 90 if bias_cw >= bias_ccw else -90


def upright_sideways_raster(page_img: Image.Image, logger: logging.Logger) -> Image.Image:
    """Rotate a page raster that has sideways text (90° CW/CCW) to upright.

    Jung-style naive-parser crops were portrait bitmaps whose glyphs read 90°
    clockwise. Aspect-ratio checks miss that (the page is already portrait).
    Horizontal text lines make row-ink variance high; sideways lines make
    column-ink variance high. When columns dominate, pick CW vs CCW with the
    existing top-ink heuristic.
    """
    if page_img.size[0] < 8 or page_img.size[1] < 8:
        return page_img
    gray = np.array(page_img.convert("L"), dtype=np.float32)
    binary = (gray < 180.0).astype(np.float32)
    row_var = float(binary.sum(axis=1).var())
    col_var = float(binary.sum(axis=0).var())
    if row_var >= col_var:
        return page_img
    angle = choose_landscape_rotation_image(page_img, logger)
    logger.info(
        "upright_sideways_raster: col_var/row_var=%.2f → rotate %+d",
        col_var / max(row_var, 1e-6),
        angle,
    )
    return page_img.rotate(-angle, expand=True)


def upright_landscape_for_encoder(page_img: Image.Image, logger: logging.Logger) -> Image.Image:
    """Upright a sideways landscape raster for the vision encoder only.

    Layout and region-crop coordinates live in the unrotated pdfplumber page
    image. Rotating that image in place (the old vision-render path) made
    hover crops appear 90° clockwise and oversized relative to the bbox.
    Callers must pass a copy into page units and keep the original for
    `_crop_page_region`. Already-upright landscape spreads stay landscape.
    """
    if page_img.width <= page_img.height:
        return page_img
    angle = choose_landscape_rotation_image(page_img, logger)
    if angle == 0:
        return page_img
    return page_img.rotate(-angle, expand=True)


def materialize_and_normalize(fnm, logger: logging.Logger) -> tuple[object, list]:
    """Make landscape PDFs portrait even when ingest passes bytes, not a path.

    Naive parse is called as ``__images__(binary)``. The old ``isinstance(fnm, str)``
    guard skipped normalize, so scanned landscape pages (Jung Occult: 792×612,
    /Rotate 0) stayed landscape; crops of those pages display 90° clockwise.
    Returns ``(openable, cleanup_paths)``.
    """
    from tempfile import NamedTemporaryFile

    cleanup: list[Path] = []
    src_path: Path | None = None
    if isinstance(fnm, str):
        src_path = Path(fnm)
    elif isinstance(fnm, (bytes, bytearray)):
        tmp = NamedTemporaryFile(suffix=".pdf", delete=False)
        tmp.write(fnm)
        tmp.close()
        src_path = Path(tmp.name)
        cleanup.append(src_path)
    else:
        return fnm, cleanup
    try:
        rotated = normalize_landscape_pages(src_path, logger)
        if rotated:
            cleanup.append(rotated)
            return str(rotated), cleanup
    except Exception:
        logger.debug("landscape normalization skipped", exc_info=True)
    if src_path is not None and src_path in cleanup:
        return str(src_path), cleanup
    return fnm, cleanup


def normalize_landscape_pages(src_path: Path, logger: logging.Logger) -> Path | None:
    """Rewrite the PDF with landscape pages rotated to portrait.

    Returns a new temporary path when at least one page was rotated, or None
    when no rotation was needed.  Layout models and pdfplumber renderers then
    see portrait-oriented pages, avoiding broken layout detection and
    landscape image snippets.

    Rotation direction is determined per page:

    1. For pages with embedded text: compare the original, CW, and CCW
       orientations. Rotate only when CW or CCW is strictly more readable.
    2. For scanned pages (no text): compare top-half vs bottom-half ink
       density (documents typically have more content in the upper portion).
    """
    try:
        reader = PdfReader(str(src_path))
    except Exception as exc:
        logger.warning("landscape check: cannot read PDF: %s", exc)
        return None

    # Identify which pages are landscape
    landscape_indices: list[int] = []
    for idx, page in enumerate(reader.pages):
        box = page.mediabox
        width = float(box.width)
        height = float(box.height)
        existing_rotation = int(page.get("/Rotate") or 0) % 360
        if existing_rotation in (90, 270):
            visible_width, visible_height = height, width
        else:
            visible_width, visible_height = width, height
        if visible_width > visible_height:
            landscape_indices.append(idx)

    if not landscape_indices:
        return None

    # Determine rotation direction for each landscape page
    rotation_map: dict[int, int] = {}
    text_decisions: set[int] = set()
    # First try text-based detection (works for PDFs with embedded text)
    for idx in landscape_indices:
        try:
            result = choose_landscape_rotation(idx, str(src_path), logger)
            if result is not None:
                text_decisions.add(idx)
            if result:
                rotation_map[idx] = result
            # result is None → no usable text, needs image fallback;
            # result is 0 → text proves this landscape page is already upright.
        except Exception as exc:
            logger.debug("text-based orientation failed for page %d: %s", idx + 1, exc)

    # Fallback: image-based detection for pages where text method failed or had no text
    pages_needing_image_check = [
        idx for idx in landscape_indices
        if idx not in text_decisions
    ]
    if pages_needing_image_check:
        try:
            with pdfplumber.open(str(src_path)) as pdf:
                for idx in pages_needing_image_check:
                    if idx >= len(pdf.pages):
                        continue
                    try:
                        page_img = pdf.pages[idx].to_image(resolution=72, antialias=True).original
                        result = choose_landscape_rotation_image(page_img, logger)
                        if result:
                            rotation_map[idx] = result
                    except Exception as exc:
                        logger.debug("image orientation failed for page %d: %s", idx + 1, exc)
        except Exception as exc:
            logger.warning("orientation pre-render failed: %s", exc)

    if not rotation_map:
        return None

    # Rewrite the PDF with rotated pages
    writer = PdfWriter()
    for idx, page in enumerate(reader.pages):
        if idx in rotation_map:
            page.rotate(rotation_map[idx])
            logger.info(
                "page %d: landscape → portrait (%+d°)",
                idx + 1, rotation_map[idx],
            )
        writer.add_page(page)

    rotated_path = src_path.with_suffix(".portrait.pdf")
    with open(rotated_path, "wb") as f:
        writer.write(f)
    return rotated_path
