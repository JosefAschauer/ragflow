"""Page orientation predicates shared by the parsers' page normalization and the vision page frame (invariant 208).

Light on purpose: the isolated render child (``pdf_render_isolated``) imports it, so it must not pull in the
``deepdoc.parser`` package (OCR and layout models).
"""

from __future__ import annotations

import numpy as np
from PIL import Image


def is_visibly_landscape(width: float, height: float, rotate: int) -> bool:
    """Whether a page with this media box size and ``/Rotate`` displays wider than tall.

    ``normalize_landscape_pages`` rotates such pages before the parsers read them; invariant 208 gives them no
    vision frame.
    """
    if int(rotate or 0) % 360 in (90, 270):
        width, height = height, width
    return width > height


def sideways_line_structure(page_img: Image.Image) -> tuple[bool, float, float]:
    """``(sideways, row_var, col_var)`` of a page raster's ink projections.

    Horizontal text lines make row-ink variance high; sideways lines make column-ink variance high.
    ``upright_sideways_raster`` rotates exactly the rasters this calls sideways.
    """
    if page_img.size[0] < 8 or page_img.size[1] < 8:
        return False, 0.0, 0.0
    gray = np.array(page_img.convert("L"), dtype=np.float32)
    binary = (gray < 180.0).astype(np.float32)
    row_var = float(binary.sum(axis=1).var())
    col_var = float(binary.sum(axis=0).var())
    return row_var < col_var, row_var, col_var
