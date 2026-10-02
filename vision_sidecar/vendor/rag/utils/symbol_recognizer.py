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

"""
Finetuned PaddleOCR recognizer for domain-specific symbols.

Optional — if no ONNX model is found, all public functions gracefully
return empty results.  The model files (``rec.onnx`` + ``ocr.res``) are
expected at a configurable directory (default ``/config/symbol_recognizer/``
inside the container, mounted from the host).

Uses RAGFlow's existing ``TextRecognizer`` class with a different model
directory so that all preprocessing, CTC decoding, and batching are
identical to the standard OCR pipeline.
"""

from __future__ import annotations

import logging
import os
import re
from functools import lru_cache
from pathlib import Path
from typing import Optional

import numpy as np

logger = logging.getLogger(__name__)

_DEFAULT_MODEL_DIR = os.environ.get(
    "SYMBOL_RECOGNIZER_DIR",
    "/config/symbol_recognizer",
)


class _RecognizerState:
    """Holds the TextRecognizer instance.  Loaded once on first use."""

    def __init__(self):
        self.recognizer = None
        self.available = False

    def load(self, model_dir: str | None = None):
        model_dir = model_dir or _DEFAULT_MODEL_DIR
        onnx_path = Path(model_dir) / "rec.onnx"
        dict_path = Path(model_dir) / "ocr.res"

        if not onnx_path.exists():
            logger.info("Symbol recognizer ONNX not found at %s — disabled", onnx_path)
            return
        if not dict_path.exists():
            logger.warning("Symbol recognizer ocr.res not found at %s", dict_path)
            return

        try:
            from deepdoc.vision.ocr import TextRecognizer

            self.recognizer = TextRecognizer(model_dir)
            self.available = True
            logger.info("Symbol recognizer loaded: model=%s", onnx_path)
        except Exception as exc:
            logger.warning("Failed to load symbol recognizer: %s", exc)


@lru_cache(maxsize=1)
def _get_state() -> _RecognizerState:
    state = _RecognizerState()
    state.load()
    return state


def is_available() -> bool:
    """Return True if the symbol recognizer is loaded and ready."""
    return _get_state().available


def recognize_batch(
    img_list: list,
    drop_score: float = 0.5,
) -> list[tuple[str, float]]:
    """Run finetuned recognition on a list of image crops.

    Args:
        img_list: List of numpy arrays (BGR crop images, same format
                  as ``OCR.get_rotate_crop_image`` output).
        drop_score: Minimum confidence threshold.

    Returns:
        List of ``(text, score)`` tuples.  Empty string if below
        threshold or recognizer unavailable.
    """
    state = _get_state()
    if not state.available or not img_list:
        return [("", 0.0)] * max(len(img_list), 1)

    try:
        results, _elapsed = state.recognizer(img_list)
    except Exception as exc:
        logger.warning("Symbol recognizer batch failed: %s", exc)
        return [("", 0.0)] * len(img_list)

    return [
        (text, score) if score >= drop_score else ("", 0.0)
        for text, score in results
    ]


# ---------------------------------------------------------------------------
# Font-aware symbol substitution (parser-agnostic)
# ---------------------------------------------------------------------------
@lru_cache(maxsize=1)
def _get_lexicon_symbols() -> frozenset[str]:
    """Return the set of known domain symbols from the lexicon."""
    try:
        from rag.utils.symbol_lexicon import get_symbol_lexicon
        lex = get_symbol_lexicon()
        return lex.known_symbols
    except Exception:
        return frozenset()


def _collect_page_evidence(
    page_img,
    pdf_page,
    domain_symbols: frozenset[str],
) -> tuple[set[tuple[str, str]], list[tuple[str, str, str, float]]]:
    """Collect recognition evidence from one PDF page.

    Returns:
        (unique_font_chars, entries) where unique_font_chars is a set of
        (fontname, char) pairs seen, and entries are
        (garbled, symbol, fontname, score) tuples for recognized symbols.
    """
    LOW_CONF = 0.4

    chars = pdf_page.chars if hasattr(pdf_page, "chars") else []
    if not chars:
        return set(), []

    # Collect unique (fontname, char_text) → representative pdfplumber char
    unique_pairs: dict[tuple[str, str], dict] = {}
    for c in chars:
        fn = c.get("fontname", "")
        txt = c.get("text", "")
        if not fn or not txt or len(txt) != 1:
            continue
        if txt in domain_symbols or not txt.isalpha():
            continue
        if "+" not in fn:
            continue
        key = (fn, txt)
        if key not in unique_pairs:
            unique_pairs[key] = c

    if not unique_pairs:
        return set(), []

    font_char_keys = set(unique_pairs.keys())

    # Convert page image to numpy BGR and compute scale
    if hasattr(page_img, "convert"):
        pil_img = page_img.convert("RGB")
        scale = pil_img.width / pdf_page.width
        img_np = np.array(pil_img)[:, :, ::-1].copy()
    else:
        img_np = page_img
        scale = img_np.shape[1] / pdf_page.width

    # Crop all unique pairs at once
    pad_pt = 5
    keys_and_crops: list[tuple[tuple[str, str], np.ndarray]] = []
    for key, rep in unique_pairs.items():
        x0 = max(0, int((rep["x0"] - pad_pt) * scale))
        top = max(0, int((rep["top"] - pad_pt) * scale))
        x1 = min(img_np.shape[1], int((rep["x1"] + pad_pt) * scale))
        bottom = min(img_np.shape[0], int((rep["bottom"] + pad_pt) * scale))
        crop = img_np[top:bottom, x0:x1]
        if crop.size == 0 or crop.shape[0] < 3 or crop.shape[1] < 3:
            continue
        keys_and_crops.append((key, crop))

    if not keys_and_crops:
        return font_char_keys, []

    # Batch recognize all crops
    crops = [c for _, c in keys_and_crops]
    results = recognize_batch(crops, drop_score=LOW_CONF)

    # Collect entries: (garbled, symbol, fontname, score)
    entries: list[tuple[str, str, str, float]] = []
    for ((fontname, garbled), _), (text, score) in zip(keys_and_crops, results):
        if not text:
            continue
        for ch in text:
            if ch in domain_symbols:
                entries.append((garbled, ch, fontname, score))
                break

    return font_char_keys, entries


_AMBIGUOUS_CHARS = frozenset({"a", "A"})


def _apply_safe_substitutions(text: str, char_map: dict[str, str]) -> str:
    """Replace garbled chars only when isolated (not part of a word).

    For common English single-letter words ('a', 'A'), requires symbolic
    context (degree signs, digits, equals, commas) to avoid replacing the
    English article.  Other chars are replaced whenever isolated.

    Two rounds: non-ambiguous first so that degree/symbol context is
    established before checking ambiguous chars.
    """
    if not char_map:
        return text

    non_ambig = {g: s for g, s in char_map.items() if g not in _AMBIGUOUS_CHARS}
    ambig = {g: s for g, s in char_map.items() if g in _AMBIGUOUS_CHARS}

    # Round 1: non-ambiguous chars (isolated only)
    for garbled, symbol in non_ambig.items():
        text = re.sub(
            r"(?<![a-zA-Z])" + re.escape(garbled) + r"(?![a-zA-Z])",
            symbol,
            text,
        )

    # Round 2: ambiguous chars — only in symbolic context
    for garbled, symbol in ambig.items():
        esc = re.escape(garbled)
        # After degree sign or digit (with optional space)
        text = re.sub(
            r"(?<=[\d°◦])\s?" + esc + r"(?![a-zA-Z])",
            lambda m, s=symbol, g=garbled: m.group().replace(g, s),
            text,
        )
        # After = sign (like "I = a")
        text = re.sub(
            r"(?<=\=)\s?" + esc + r"(?![a-zA-Z])",
            lambda m, s=symbol, g=garbled: m.group().replace(g, s),
            text,
        )
        # Before comma or closing paren when isolated (list context)
        text = re.sub(
            r"(?<![a-zA-Z])" + esc + r"(?=\s*[,)])",
            symbol,
            text,
        )

    return text


def _extract_page_from_tag(tag: str) -> Optional[int]:
    """Extract 1-based page number from a position tag like @@5\\t...##."""
    m = re.search(r"@@(\d+)", tag)
    if m:
        return int(m.group(1))
    return None


def inject_page_symbols_into_sections(
    sections: list,
    page_images: list,
    binary: bytes | None = None,
    page_from: int = 0,
    ocr_instance=None,
) -> list:
    """Replace garbled font-encoded chars in section text with correct symbols.

    Uses pdfplumber to identify chars from custom-encoded subset fonts, then
    crops each unique char from the rendered page image and runs the finetuned
    recognizer to determine the correct Unicode symbol.  Applies replacements
    only to isolated characters (not within words) to avoid false substitutions.

    Args:
        sections: List of (text, tag, ...) tuples from any parser.
        page_images: List of PIL Images, one per page.
        binary: Raw PDF file bytes (needed for pdfplumber char extraction).
        page_from: 0-based page offset (for parsers that process page ranges).
        ocr_instance: Optional shared OCR instance (unused, kept for compat).

    Returns:
        Sections with garbled symbol chars replaced by correct Unicode symbols.
    """
    if not sections or not page_images:
        return sections
    if not is_available():
        return sections
    if not binary:
        logger.info("inject_page_symbols: no PDF binary provided, skipping")
        return sections

    domain_symbols = _get_lexicon_symbols()
    if not domain_symbols:
        return sections

    # Open PDF for char-level font metadata
    try:
        import pdfplumber
        from io import BytesIO
        pdf = pdfplumber.open(BytesIO(binary))
    except Exception as exc:
        logger.warning("inject_page_symbols: cannot open PDF: %s", exc)
        return sections

    try:
        return _do_substitution(sections, page_images, pdf, domain_symbols, page_from)
    finally:
        pdf.close()


def _do_substitution(sections, page_images, pdf, domain_symbols, page_from):
    """Core substitution logic — accumulates evidence across pages.

    Font confirmation uses aggregated cross-page evidence so that a symbol
    font with only 1-2 chars on a late page still gets confirmed if earlier
    pages already established it as a symbol font.
    """
    HIGH_CONF = 0.8
    MIN_HIT_RATIO = 0.50  # ≥50% of unique chars must be high-conf symbols
    MIN_HITS = 2  # need at least 2 confirmed symbol chars
    MAX_FONT_UNIQUE = 30  # real symbol fonts are small
    MAX_SCAN_PAGES = 12  # scan more pages since confirmation is deferred

    # Accumulate across pages
    doc_font_chars: dict[str, set[str]] = {}  # fontname → unique chars seen
    all_entries: list[tuple[str, str, str, float]] = []  # (garbled, symbol, fontname, score)
    pages_with_evidence = 0

    for idx, img in enumerate(page_images):
        pdf_page_idx = page_from + idx
        if pdf_page_idx >= len(pdf.pages):
            continue

        pdf_page = pdf.pages[pdf_page_idx]
        font_char_keys, entries = _collect_page_evidence(
            img, pdf_page, domain_symbols,
        )

        # Merge unique (fontname, char) pairs
        for fontname, char in font_char_keys:
            doc_font_chars.setdefault(fontname, set()).add(char)

        if entries:
            all_entries.extend(entries)
            pages_with_evidence += 1

        if pages_with_evidence >= MAX_SCAN_PAGES:
            break

    if not all_entries:
        logger.info("inject_page_symbols: no recognition entries found")
        return sections

    # --- Font confirmation using aggregated evidence ---
    font_hit_count: dict[str, int] = {}
    high_entries: list[tuple[str, str, str]] = []
    low_entries: list[tuple[str, str, str]] = []

    # Deduplicate: only count each (fontname, garbled) once at highest score
    best_per_pair: dict[tuple[str, str], tuple[str, float]] = {}
    for garbled, symbol, fontname, score in all_entries:
        key = (fontname, garbled)
        if key not in best_per_pair or score > best_per_pair[key][1]:
            best_per_pair[key] = (symbol, score)

    for (fontname, garbled), (symbol, score) in best_per_pair.items():
        if score >= HIGH_CONF:
            high_entries.append((garbled, symbol, fontname))
            font_hit_count[fontname] = font_hit_count.get(fontname, 0) + 1
        else:
            low_entries.append((garbled, symbol, fontname))

    confirmed_fonts: set[str] = set()
    for fn, hits in font_hit_count.items():
        unique = len(doc_font_chars.get(fn, set())) or 1
        if unique > MAX_FONT_UNIQUE:
            continue
        if hits < MIN_HITS:
            continue
        if hits / unique >= MIN_HIT_RATIO:
            confirmed_fonts.add(fn)
            logger.info(
                "Confirmed symbol font: %s (%d/%d chars = %.0f%%)",
                fn, hits, unique, 100 * hits / unique,
            )

    if not confirmed_fonts:
        logger.info("inject_page_symbols: no fonts confirmed as symbol fonts")
        return sections

    # Build char_map from confirmed fonts only
    doc_char_map: dict[str, str] = {}
    for garbled, symbol, fontname in high_entries:
        if fontname in confirmed_fonts and garbled not in doc_char_map:
            doc_char_map[garbled] = symbol
    for garbled, symbol, fontname in low_entries:
        if fontname in confirmed_fonts and garbled not in doc_char_map:
            doc_char_map[garbled] = symbol

    if not doc_char_map:
        return sections

    # Log the substitution map with symbol names
    try:
        from rag.utils.symbol_lexicon import get_symbol_lexicon
        lex = get_symbol_lexicon()
        named = {g: f"{lex.symbol_to_name.get(s, '?')} ({s})" for g, s in doc_char_map.items()}
    except Exception:
        named = doc_char_map
    logger.info("Symbol substitution map: %s", named)

    # Apply to all sections
    subs_count = 0
    result = []
    for section in sections:
        if not isinstance(section, (tuple, list)) or len(section) < 2:
            result.append(section)
            continue

        text = section[0]
        new_text = _apply_safe_substitutions(text, doc_char_map)
        if new_text != text:
            subs_count += 1

        if isinstance(section, tuple):
            result.append((new_text, *section[1:]))
        else:
            result.append([new_text, *section[1:]])

    logger.info("Applied substitutions to %d/%d sections", subs_count, len(sections))
    return result
