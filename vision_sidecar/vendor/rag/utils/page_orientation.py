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


def _edges_per_ink(profile: np.ndarray) -> float:
    """Total variation of an ink projection per ink pixel: ``sum |p[i+1] - p[i]| / sum p`` (0.0 for no ink).

    Across text lines the projection rises and falls once per line, about two edges per line height; along the
    lines it is smooth. Margins and gutters add only a few edges, and ink that every row shares (a scan's dark edge
    strip along a long side) adds none.
    """
    exact = profile.astype(np.float64)  # float32 sums of large rasters round; the profile's integers are exact
    total = float(exact.sum())
    if total == 0.0:
        return 0.0
    return float(np.abs(np.diff(exact)).sum()) / total


def sideways_line_structure(page_img: Image.Image) -> tuple[bool, float, float]:
    """``(sideways, row_var, col_var)`` of a page raster's ink projections.

    Two independent line-structure signals must agree before a raster is called sideways (invariant 316, RC-417):
    the column-ink variance exceeds the row-ink variance, and the column projection has more edges per ink pixel
    than the row projection (``_edges_per_ink``). Variance alone also fires on upright pages whose ink sits in one
    narrow column or beside a dark scan edge; the edge count alone fires on covers and tables. Requiring both never
    calls a raster sideways that the variance test calls upright. ``upright_sideways_raster`` rotates exactly the
    rasters this calls sideways; the vision frame reads the same decision (invariant 208).
    """
    if page_img.size[0] < 8 or page_img.size[1] < 8:
        return False, 0.0, 0.0
    gray = np.array(page_img.convert("L"), dtype=np.float32)
    binary = (gray < 180.0).astype(np.float32)
    rows = binary.sum(axis=1)
    cols = binary.sum(axis=0)
    row_var = float(rows.var())
    col_var = float(cols.var())
    if not binary.any():
        return False, row_var, col_var
    sideways = row_var < col_var and _edges_per_ink(cols) > _edges_per_ink(rows)
    return bool(sideways), row_var, col_var
