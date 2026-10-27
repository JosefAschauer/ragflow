"""Invariant 208: one coordinate frame from parser positions to a stored vision page image.

Parser positions (``position_int``, ``source_blocks_json``) are ``(page, left, right, top, bottom)`` in PDF points
of the page the parser saw. A stored vision page image is ``pad(autocrop(rotate(render)))`` of a render at
``scale = dpi / 72`` (``task_executor.build_vision_points``). The page point records that transform as
``vision_frame``; the writer and every reader map a point box through ``points_to_stored_pixels`` and nothing
else. A page whose parser coordinates are not the renderer's page (landscape-normalized, rotated, sideways
raster, cropped page box, unverified parser) has no frame, so no positional crop is cut from it
(RC-28 design §16).
"""

from __future__ import annotations

import math

from rag.utils.page_orientation import is_visibly_landscape

VISION_FRAME_FIELD = "vision_frame"
VISION_CROP_VERSION_FIELD = "vision_crop_v"
FRAME_VERSION = 1
CROP_VERSION = 1

# Parsers whose page coordinates were checked against the vision render (design §16.1, §16.11).
FRAME_PARSERS = frozenset({"deepdoc", "docling"})
# DeepDoc rasterizes at 72 × zoomin dpi, zoomin 3 in every chunk method, and uprights sideways rasters at that
# zoom (``RAGFlowPdfParser.__images__``). Docling never uprights a raster.
DEEPDOC_RASTER_DPI = 72 * 3

_ROTATIONS = (0, 90, -90)


def page_frame_support(geometry: dict | None, parser: str) -> str:
    """Return "" when parser positions on this page are in the renderer's page frame, else the reason.

    ``geometry`` is the render child's page record: raw ``mediabox`` and ``cropbox`` ``[x0, y0, x1, y1]``,
    ``rotate`` (the page's ``/Rotate``) and ``sideways`` (DeepDoc's raster test at DeepDoc's zoom, or None when
    it was not measured).
    """
    if parser not in FRAME_PARSERS:
        return f"parser {parser or 'unknown'} has no verified page frame"
    if not isinstance(geometry, dict):
        return "page geometry not measured"
    mediabox = geometry.get("mediabox")
    if not _is_box(mediabox):
        return "no media box"
    rotate = int(geometry.get("rotate") or 0) % 360
    if rotate:
        return f"page /Rotate {rotate}"
    width, height = mediabox[2] - mediabox[0], mediabox[3] - mediabox[1]
    if is_visibly_landscape(width, height, rotate):
        return "landscape page (the parsers may read a rotated rewrite)"
    cropbox = geometry.get("cropbox")
    if cropbox is not None and [float(v) for v in cropbox] != [float(v) for v in mediabox]:
        return "crop box differs from media box"
    # Measured for every parser: a chunk method may run DeepDoc whatever the layout setting names.
    sideways = geometry.get("sideways")
    if sideways is None:
        return "sideways raster test not measured"
    if sideways:
        return "sideways raster (DeepDoc uprights it before OCR)"
    return ""


def page_frame(
    *,
    image_id: str,
    scale: float,
    render_size: tuple[int, int],
    rotate: int,
    crop: list[int] | tuple[int, int, int, int] | None,
    pad: tuple[int, int],
    stored_size: tuple[int, int],
) -> dict | None:
    """The frame record of one stored page image, or None when the steps do not compose to its size."""
    frame = {
        "v": FRAME_VERSION,
        "image_id": str(image_id or ""),
        "scale": float(scale),
        "render": [int(render_size[0]), int(render_size[1])],
        "rotate": int(rotate),
        "crop": [int(v) for v in crop] if crop is not None else None,
        "pad": [int(pad[0]), int(pad[1])],
    }
    if valid_frame(frame) is None:
        return None
    content = content_box(frame)
    stored_w, stored_h = int(stored_size[0]), int(stored_size[1])
    content_w, content_h = content[2] - content[0], content[3] - content[1]
    # The padding centres the content on the canvas (``_pad_image_to_aspect_limit``).
    if (stored_w - content_w) // 2 != frame["pad"][0] or (stored_h - content_h) // 2 != frame["pad"][1]:
        return None
    if stored_w < content_w or stored_h < content_h:
        return None
    return frame


def valid_frame(frame) -> dict | None:
    """The normalized record when ``frame`` is a well-formed version-1 frame, else None (payloads are external data,
    so a malformed one must send the page whole, never fail the answer)."""
    if not isinstance(frame, dict) or frame.get("v") != FRAME_VERSION or not frame.get("image_id"):
        return None
    try:
        scale = float(frame["scale"])
        render_w, render_h = _ints(frame["render"], 2)
        (rotate,) = _ints([frame["rotate"]], 1)
        pad_x, pad_y = _ints(frame["pad"], 2)
        crop = None if frame.get("crop") is None else _ints(frame["crop"], 4)
    except (KeyError, TypeError, ValueError, OverflowError):
        return None
    if not math.isfinite(scale) or scale <= 0 or render_w <= 0 or render_h <= 0 or rotate not in _ROTATIONS:
        return None
    if pad_x < 0 or pad_y < 0:
        return None
    rotated_w, rotated_h = _rotated_size(render_w, render_h, rotate)
    if crop is not None and not (0 <= crop[0] < crop[2] <= rotated_w and 0 <= crop[1] < crop[3] <= rotated_h):
        return None
    return {"v": FRAME_VERSION, "image_id": str(frame["image_id"]), "scale": scale, "render": [render_w, render_h],
            "rotate": rotate, "crop": crop, "pad": [pad_x, pad_y]}


def _ints(values, length: int) -> list[int]:
    if not isinstance(values, (list, tuple)) or len(values) != length:
        raise ValueError(f"expected {length} values")
    out = []
    for value in values:
        if isinstance(value, bool) or (isinstance(value, float) and not value.is_integer()):
            raise ValueError("not an integer")  # also inf and nan
        out.append(int(value))
    return out


def frame_for_image(frame, image_id) -> dict | None:
    """The frame only when it was recorded for exactly this image (a display or other image has another frame)."""
    frame = valid_frame(frame)
    if frame is None or not image_id or str(frame["image_id"]) != str(image_id):
        return None
    return frame


def content_box(frame: dict) -> tuple[int, int, int, int]:
    """Where the rendered page content sits on the stored canvas."""
    render_w, render_h = (int(v) for v in frame["render"])
    rotated_w, rotated_h = _rotated_size(render_w, render_h, int(frame["rotate"]))
    crop = frame.get("crop")
    width, height = (crop[2] - crop[0], crop[3] - crop[1]) if crop is not None else (rotated_w, rotated_h)
    pad_x, pad_y = (int(v) for v in frame["pad"])
    return pad_x, pad_y, pad_x + width, pad_y + height


def points_to_stored_pixels(box_pt, frame: dict) -> tuple[int, int, int, int] | None:
    """Map a ``(left, top, right, bottom)`` box in PDF points onto the stored image, or None outside its content.

    The box is mapped bare; a caller adds any margin afterwards in stored pixels (``expand_within_content``).
    """
    left, top, right, bottom = (float(v) for v in box_pt)
    if right <= left or bottom <= top:
        return None
    scale = float(frame["scale"])
    render_w, render_h = (int(v) for v in frame["render"])
    corners = [_rotate_point(x * scale, y * scale, render_w, render_h, int(frame["rotate"]))
               for x, y in ((left, top), (right, bottom))]
    x0, x1 = sorted(c[0] for c in corners)
    y0, y1 = sorted(c[1] for c in corners)
    crop = frame.get("crop")
    if crop is not None:
        x0, y0 = max(x0, crop[0]) - crop[0], max(y0, crop[1]) - crop[1]
        x1, y1 = min(x1, crop[2]) - crop[0], min(y1, crop[3]) - crop[1]
    else:
        rotated_w, rotated_h = _rotated_size(render_w, render_h, int(frame["rotate"]))
        x0, y0, x1, y1 = max(x0, 0), max(y0, 0), min(x1, rotated_w), min(y1, rotated_h)
    if x1 <= x0 or y1 <= y0:
        return None
    pad_x, pad_y = (int(v) for v in frame["pad"])
    return (math.floor(x0) + pad_x, math.floor(y0) + pad_y, math.ceil(x1) + pad_x, math.ceil(y1) + pad_y)


def expand_within_content(box, margin: int, frame: dict) -> tuple[int, int, int, int]:
    """Grow a stored-pixel box by ``margin`` on every side without leaving the page content."""
    c_left, c_top, c_right, c_bottom = content_box(frame)
    return (
        max(c_left, int(box[0]) - margin),
        max(c_top, int(box[1]) - margin),
        min(c_right, int(box[2]) + margin),
        min(c_bottom, int(box[3]) + margin),
    )


def _is_box(box) -> bool:
    if not isinstance(box, (list, tuple)) or len(box) != 4:
        return False
    try:
        x0, y0, x1, y1 = (float(v) for v in box)
    except (TypeError, ValueError):
        return False
    return x1 > x0 and y1 > y0


def _rotated_size(width: int, height: int, rotate: int) -> tuple[int, int]:
    return (height, width) if rotate else (width, height)


def _rotate_point(x: float, y: float, width: int, height: int, rotate: int) -> tuple[float, float]:
    # PIL ``rotate(-angle, expand=True)``, as ``upright_landscape_for_encoder`` applies it: +90 turns the page
    # clockwise, -90 counter-clockwise.
    if rotate == 90:
        return height - y, x
    if rotate == -90:
        return y, width - x
    return x, y
