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
Lightweight ONNX-based symbol classifier for verifying VLM glyph reads.

The classifier is optional — if no ONNX model file is found, all public
functions gracefully return empty results.  The model file and class map
are expected at a configurable directory (default ``/config/symbol_classifier/``
inside the container, mounted from ``~/rf/config/symbol_classifier/`` on the host).
"""

from __future__ import annotations

import json
import logging
import os
from functools import lru_cache
from pathlib import Path
from typing import Optional

import numpy as np
from PIL import Image

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------
_DEFAULT_MODEL_DIR = os.environ.get(
    "SYMBOL_CLASSIFIER_DIR",
    "/config/symbol_classifier",
)

IMG_SIZE = 48
CONFIDENCE_THRESHOLD = 0.92  # minimum softmax confidence to trust a prediction on page images


# ---------------------------------------------------------------------------
# Lazy singleton loader
# ---------------------------------------------------------------------------
class _ClassifierState:
    """Holds the ONNX session + class map.  Loaded once on first use."""

    def __init__(self):
        self.session = None
        self.idx_to_class: dict[int, str] = {}
        self.class_to_idx: dict[str, int] = {}
        self.available = False

    def load(self, model_dir: str | None = None):
        model_dir = model_dir or _DEFAULT_MODEL_DIR
        onnx_path = Path(model_dir) / "symbol_classifier.onnx"
        class_map_path = Path(model_dir) / "class_map.json"

        if not onnx_path.exists():
            logger.info("Symbol classifier ONNX not found at %s — disabled", onnx_path)
            return
        if not class_map_path.exists():
            logger.warning("Symbol classifier class_map.json not found at %s", class_map_path)
            return

        try:
            import onnxruntime as ort

            self.session = ort.InferenceSession(
                str(onnx_path),
                providers=["CPUExecutionProvider"],
            )
            with open(class_map_path, "r", encoding="utf-8") as f:
                cm = json.load(f)
            self.idx_to_class = {int(k): v for k, v in cm["idx_to_class"].items()}
            self.class_to_idx = cm.get("class_to_idx", {})
            self.available = True
            logger.info(
                "Symbol classifier loaded: %d classes, model=%s",
                len(self.idx_to_class),
                onnx_path,
            )
        except ImportError:
            logger.info("onnxruntime not installed — symbol classifier disabled")
        except Exception as exc:
            logger.warning("Failed to load symbol classifier: %s", exc)


@lru_cache(maxsize=1)
def _get_state() -> _ClassifierState:
    state = _ClassifierState()
    state.load()
    return state


def is_available() -> bool:
    """Return True if the symbol classifier is loaded and ready."""
    return _get_state().available


# ---------------------------------------------------------------------------
# Image preprocessing
# ---------------------------------------------------------------------------
def _preprocess_crop(img: Image.Image) -> np.ndarray:
    """Convert a glyph crop to the model's expected input format.

    1. Convert to grayscale
    2. Find the glyph bounding box (dark-on-light or light-on-dark)
    3. Crop with padding, pad to square
    4. Resize to IMG_SIZE × IMG_SIZE
    5. Normalize to [-1, 1]

    Returns shape ``(1, 1, IMG_SIZE, IMG_SIZE)`` float32.
    """
    gray = img.convert("L")
    arr = np.array(gray)

    bg_val = float(np.median(arr))
    threshold = bg_val - 30 if bg_val > 127 else bg_val + 30

    if bg_val > 127:
        mask = arr < threshold
    else:
        mask = arr > threshold

    if mask.any():
        rows = np.any(mask, axis=1)
        cols = np.any(mask, axis=0)
        rmin, rmax = int(np.where(rows)[0][0]), int(np.where(rows)[0][-1])
        cmin, cmax = int(np.where(cols)[0][0]), int(np.where(cols)[0][-1])

        h_glyph = rmax - rmin + 1
        w_glyph = cmax - cmin + 1
        pad = int(max(h_glyph, w_glyph) * 0.25)

        rmin = max(0, rmin - pad)
        rmax = min(arr.shape[0] - 1, rmax + pad)
        cmin = max(0, cmin - pad)
        cmax = min(arr.shape[1] - 1, cmax + pad)

        crop = gray.crop((cmin, rmin, cmax + 1, rmax + 1))
    else:
        crop = gray

    # Pad to square
    w_crop, h_crop = crop.size
    if w_crop != h_crop:
        s = max(w_crop, h_crop)
        square = Image.new("L", (s, s), int(bg_val))
        square.paste(crop, ((s - w_crop) // 2, (s - h_crop) // 2))
        crop = square

    resized = crop.resize((IMG_SIZE, IMG_SIZE), Image.LANCZOS)

    # Normalize to [-1, 1]
    out = np.array(resized, dtype=np.float32) / 255.0
    out = (out - 0.5) / 0.5
    return out.reshape(1, 1, IMG_SIZE, IMG_SIZE)


# ---------------------------------------------------------------------------
# Glyph detection (scipy-based, fast)
# ---------------------------------------------------------------------------
def _find_glyph_boxes(
    gray_arr: np.ndarray,
    min_size: int = 8,
    max_size: int = 120,
) -> list[tuple[int, int, int, int]]:
    """Find bounding boxes of symbol-like blobs in a grayscale image.

    Uses scipy.ndimage for fast C-based connected-component labeling.
    Filters for isolated, roughly-square blobs that look like symbols
    (not text runs or noise).

    Returns list of (x_min, y_min, x_max, y_max) tuples.
    """
    from scipy import ndimage

    h, w = gray_arr.shape
    bg_val = float(np.median(gray_arr))
    if bg_val > 127:
        binary = (gray_arr < (bg_val - 40)).astype(np.int32)
    else:
        binary = (gray_arr > (bg_val + 40)).astype(np.int32)

    # Fast connected-component labeling
    labeled, num_features = ndimage.label(binary)
    if num_features == 0:
        return []

    # Get bounding boxes for all components at once
    slices = ndimage.find_objects(labeled)

    boxes: list[tuple[int, int, int, int]] = []
    for label_idx, s in enumerate(slices, start=1):
        if s is None:
            continue
        y_slice, x_slice = s
        y_min, y_max = y_slice.start, y_slice.stop - 1
        x_min, x_max = x_slice.start, x_slice.stop - 1
        bw = x_max - x_min + 1
        bh = y_max - y_min + 1
        longest = max(bw, bh)

        # Size filter
        if longest < min_size or longest > max_size:
            continue

        # Aspect ratio filter: symbols are roughly square (ratio < 3:1).
        # Text runs (words) are wide and flat — skip them.
        ratio = max(bw, bh) / max(min(bw, bh), 1)
        if ratio > 3.0:
            continue

        # Fill density: symbols typically fill 15-85% of their bbox.
        # Very sparse = noise, very dense = solid block.
        fill = (labeled[y_slice, x_slice] == label_idx).sum() / max(bw * bh, 1)
        if fill < 0.10 or fill > 0.90:
            continue

        boxes.append((x_min, y_min, x_max, y_max))

    # Merge nearby boxes (parts of multi-stroke symbols like ♃ ♄ ☿)
    merged = _merge_close_boxes(boxes, gap=4)
    return merged


def _merge_close_boxes(
    boxes: list[tuple[int, int, int, int]], gap: int = 4
) -> list[tuple[int, int, int, int]]:
    """Merge boxes that are close together (parts of the same glyph)."""
    if not boxes:
        return boxes

    # Sort by x position for stable merging
    merged = sorted(boxes, key=lambda b: (b[0], b[1]))
    changed = True
    while changed:
        changed = False
        new_merged = []
        used = set()
        for i in range(len(merged)):
            if i in used:
                continue
            x1, y1, x2, y2 = merged[i]
            for j in range(i + 1, len(merged)):
                if j in used:
                    continue
                bx1, by1, bx2, by2 = merged[j]
                if (x1 - gap <= bx2 and x2 + gap >= bx1 and
                        y1 - gap <= by2 and y2 + gap >= by1):
                    x1 = min(x1, bx1)
                    y1 = min(y1, by1)
                    x2 = max(x2, bx2)
                    y2 = max(y2, by2)
                    used.add(j)
                    changed = True
            new_merged.append((x1, y1, x2, y2))
            used.add(i)
        merged = new_merged

    return merged


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------
def classify_glyph(img: Image.Image) -> Optional[tuple[str, float]]:
    """Classify a single glyph crop.

    Args:
        img: PIL Image containing a single glyph.

    Returns:
        (symbol, confidence) or None if classifier unavailable or confidence
        too low.
    """
    state = _get_state()
    if not state.available:
        return None

    inp = _preprocess_crop(img)
    input_name = state.session.get_inputs()[0].name
    outputs = state.session.run(None, {input_name: inp})
    logits = outputs[0][0]

    # Softmax
    exp = np.exp(logits - np.max(logits))
    probs = exp / exp.sum()

    idx = int(np.argmax(probs))
    conf = float(probs[idx])

    if conf < CONFIDENCE_THRESHOLD:
        return None

    symbol = state.idx_to_class.get(idx)
    if symbol is None:
        return None

    return (symbol, conf)


def classify_symbols_in_region(
    image: Image.Image,
    region: tuple[int, int, int, int] | None = None,
) -> list[dict]:
    """Detect and classify all glyphs in an image region.

    Args:
        image: Full page or chunk image.
        region: Optional (x_min, y_min, x_max, y_max) crop region.
                If None, processes the entire image.

    Returns:
        List of dicts with keys: symbol, confidence, bbox (relative to region).
    """
    state = _get_state()
    if not state.available:
        return []

    if region is not None:
        x1, y1, x2, y2 = region
        crop = image.crop((x1, y1, x2, y2))
    else:
        crop = image

    gray = np.array(crop.convert("L"))
    boxes = _find_glyph_boxes(gray)
    logger.info(
        "classify_symbols_in_region: region=%s crop=%s found %d glyph candidates",
        region, crop.size, len(boxes),
    )

    results = []
    for bx1, by1, bx2, by2 in boxes:
        # Add padding around detected glyph
        pad = max((bx2 - bx1), (by2 - by1)) // 4
        gx1 = max(0, bx1 - pad)
        gy1 = max(0, by1 - pad)
        gx2 = min(gray.shape[1] - 1, bx2 + pad)
        gy2 = min(gray.shape[0] - 1, by2 + pad)

        glyph_crop = crop.crop((gx1, gy1, gx2 + 1, gy2 + 1))
        result = classify_glyph(glyph_crop)
        if result is not None:
            symbol, conf = result
            results.append({
                "symbol": symbol,
                "confidence": conf,
                "bbox": (gx1, gy1, gx2, gy2),
            })

    return results


def build_symbol_hints(text: str, domains: set[str] | None = None) -> str:
    """Scan text for known symbols and return a VLM prompt hint string.

    Used to give the VLM explicit symbol identities so it can preserve them
    during vision answer expansion. Domain-scoped like every other lexicon
    consumer: *domains* names the KB-resolved symbol domains, and no resolved
    domain means no hints. Within the active domains an ambiguous glyph stays
    silent (fail closed); across domains the same glyph may legitimately name
    different concepts and resolves per the active scope.

    Character-level scanning is only meaningful for glyphs that are symbols on
    their own, so ASCII notation (word-level, needs boundaries) never hints
    here.

    Returns empty string if no domain is resolved, no symbols are found, or
    the lexicon is unavailable.
    """
    if not text or domains is None:
        return ""
    try:
        from rag.utils.symbol_lexicon import get_symbol_lexicon
    except ImportError:
        return ""

    lex = get_symbol_lexicon()
    found: dict[str, str] = {}
    for ch in text:
        if ch.isascii() or ch in found or ch in lex._SKIP_FORMAT:
            continue
        name = lex.canonical_display_name(ch, domains)
        if name:
            found[ch] = name

    if not found:
        return ""

    lines = [f"  {sym} = {name}" for sym, name in sorted(found.items())]
    return (
        "Symbols present on this page:\n"
        + "\n".join(lines)
        + "\nPreserve these symbols exactly as listed."
    )
