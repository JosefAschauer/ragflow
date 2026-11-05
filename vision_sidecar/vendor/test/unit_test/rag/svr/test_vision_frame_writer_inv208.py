"""Invariant 208, writer side: structural crops cut in the render's frame and a ``vision_frame`` on page points.

Shape table: RC-28 design §16.6 rows 1, 7, 8, 17, 18, 18b, 26 and the parser gate (§16.11). The PDFs are real
(reportlab), rendered, autocropped and padded by the writer's own code; only the encoder and storage are stubbed.
"""

import json
import types
from io import BytesIO

import numpy as np
import pytest
from PIL import Image

from . import test_task_executor  # noqa: F401  (stubs the optional runtimes task_executor imports)
from rag.svr import task_executor
from rag.utils import pdf_render_isolated, vision_provenance
from rag.utils.vision_frame import (
    CROP_VERSION,
    DEEPDOC_RASTER_DPI,
    VISION_CROP_VERSION_FIELD,
    VISION_FRAME_FIELD,
    frame_for_image,
    points_to_stored_pixels,
)

# The drawn block, in parser positions: (page, left, right, top, bottom) in PDF points from the top-left.
_BLOCK = (1, 100, 300, 200, 320)


_LETTER_LINES = (90, 460, 475, 712)  # left, right, bottom, top in PDF user space


def _pdf(size=(612, 792), *, block=_BLOCK, lines=_LETTER_LINES, cropbox=None) -> bytes:
    from reportlab.pdfgen import canvas

    width, height = size
    buf = BytesIO()
    pdf = canvas.Canvas(buf, pagesize=size)
    _, left, right, top, bottom = block
    pdf.rect(left, height - bottom, right - left, bottom - top, stroke=0, fill=1)
    # Horizontal text-like lines inside the margins, so autocrop trims the white border and the page reads upright.
    line_left, line_right, line_bottom, line_top = lines
    for y in range(line_bottom, line_top, 14):
        pdf.rect(line_left, y, line_right - line_left, 3, stroke=0, fill=1)
    if cropbox:
        pdf.setCropBox(cropbox)
    pdf.showPage()
    pdf.save()
    return buf.getvalue()


def _render_in_process(binary, from_page, to_page, dpi, *, sideways_dpi=None, with_geometry=False):
    geometry = {}
    pages, attempted, failures = pdf_render_isolated.render_pdf_page_range(
        binary, from_page, to_page, dpi, geometry, sideways_dpi,
    )
    return (pages, attempted, failures, geometry) if with_geometry else (pages, attempted, failures)


def _task(*, layout="DeepDOC", config=None) -> dict:
    return {"id": "task", "doc_id": "doc", "kb_id": "kb", "tenant_id": "tenant", "name": "source.pdf",
            "type": task_executor.FileType.PDF.value,
            "parser_config": {"vision_search_stages": 2, "layout_recognize": layout, **(config or {})}}


async def _build(monkeypatch, binary, *, layout="DeepDOC", block=_BLOCK, config=None):
    stored = {}
    sideways_dpis = []

    async def execute(fn, *args, **kwargs):
        return fn(*args, **kwargs)

    async def encode(_model, images, **_kwargs):
        return [np.array([[1.0, 2.0], [3.0, 4.0]]) for _ in images]

    async def store_image(payload, _storage, identifier, kb):
        payload["img_id"] = f"{kb}-{identifier}"
        stored[identifier] = payload.pop("image").copy()

    def render(binary, from_page, to_page, dpi, **kwargs):
        sideways_dpis.append(kwargs.get("sideways_dpi"))
        return _render_in_process(binary, from_page, to_page, dpi, **kwargs)

    monkeypatch.setattr(task_executor, "thread_pool_exec", execute)
    monkeypatch.setattr(pdf_render_isolated, "render_pdf_pages_isolated", render)
    monkeypatch.setattr(vision_provenance, "inspect_pdf_regions", lambda *_: {})
    monkeypatch.setattr(task_executor, "_encode_visual_batch_resilient", encode)
    monkeypatch.setattr(task_executor, "image2id", store_image)
    monkeypatch.setattr(task_executor, "is_toolkit_available", lambda: True)
    monkeypatch.setattr(task_executor, "pool_multivector_tokens", lambda vector, _pool: vector)
    monkeypatch.setattr(task_executor.settings, "STORAGE_IMPL", types.SimpleNamespace(get=lambda *_: b"", put=lambda *_a, **_kw: None))
    monkeypatch.setattr(task_executor.settings, "docStoreConn", types.SimpleNamespace())
    chunk = {"id": "parent", "content_with_weight": "Body text", "page_num_int": [1],
             "position_int": [list(block)],
             "source_blocks_json": json.dumps([{"id": "fig", "layout": "figure", "text": "Figure OCR",
                                                "positions": [list(block)]}])}
    task = _task(layout=layout, config=config)
    model = types.SimpleNamespace(pool_multivector_toolkit=lambda vector, **_: np.mean(vector, axis=0))
    points = await task_executor.build_vision_points(task, binary, [chunk], model, None)
    by_region = {point.get(task_executor.VISION_REGION_CHUNK_ID_FIELD): point for point in points}
    return by_region, stored, sideways_dpis


def _ink(image: Image.Image, box) -> float:
    gray = np.asarray(image.convert("L").crop(tuple(box)), dtype=np.float32)
    return float((gray < 128).mean())


# Row 1: the structural crop box is the points × 2 plus a 24 px margin, not the points read as pixels.
def test_positions_bbox_scales_points_before_the_pixel_margin():
    assert task_executor._positions_bbox([_BLOCK], scale=2.0, page_size=(1224, 1584)) == (176, 376, 624, 664)
    assert task_executor._positions_bbox([_BLOCK], scale=2.0, page_size=(500, 600)) == (176, 376, 500, 600)


# Rows 7 and 26: on a real page, the recorded frame maps the parser box onto the drawn block in the stored image,
# and the structural crop shows that block and carries the correct-cut marker.
@pytest.mark.parametrize("size, block, lines", [
    pytest.param((612, 792), _BLOCK, _LETTER_LINES, id="letter-autocropped"),
    # 20 x 9000 pt renders 40 x 18000 px, past the encoder's aspect bound, so it is padded. Lines run edge to edge:
    # with white side margins DeepDoc's raster test calls a sliver sideways (no frame).
    pytest.param((20, 9000), (1, 0, 20, 4000, 4200), (0, 20, 100, 8900), id="sliver-padded"),
])
async def test_the_frame_maps_parser_positions_onto_the_stored_page(monkeypatch, size, block, lines):
    by_region, stored, sideways_dpis = await _build(monkeypatch, _pdf(size, block=block, lines=lines), block=block)
    page = by_region[None]
    frame = frame_for_image(page.get(VISION_FRAME_FIELD), page["img_id"])
    assert frame is not None, "a supported page records its frame"
    image = stored[page["id"]]
    assert (page["image_width"], page["image_height"]) == image.size
    if size[0] < 100:
        assert frame["pad"] != [0, 0], "the sliver fixture must be padded"
    else:
        assert frame["crop"] is not None, "the letter fixture must be trimmed by autocrop"
    _, left_pt, right_pt, top_pt, bottom_pt = block
    box = points_to_stored_pixels((left_pt, top_pt, right_pt, bottom_pt), frame)
    assert _ink(image, box) > 0.97, "the mapped box lies on the drawn block"
    left, top, right, bottom = box
    width, height = right - left, bottom - top
    ring = (max(0, left - width // 4), max(0, top - height // 4), min(image.width, right + width // 4),
            min(image.height, bottom + height // 4))
    assert _ink(image, ring) < 0.9, "and not on a larger dark area around it"
    child = by_region["parent::fig::1"]
    assert child[VISION_CROP_VERSION_FIELD] == CROP_VERSION
    assert _ink(stored[child["id"]], (0, 0) + stored[child["id"]].size) > 0.4, "the structural crop shows the block"
    assert sideways_dpis == [DEEPDOC_RASTER_DPI]


# Rows 17 and 18: a landscape page and a cropped page get neither a frame nor a structural crop.
@pytest.mark.parametrize("binary", [
    pytest.param(_pdf((792, 612)), id="landscape"),
    pytest.param(_pdf(cropbox=(20, 20, 592, 772)), id="cropped"),
])
async def test_an_unsupported_page_gets_no_frame_and_no_structural_crop(monkeypatch, binary):
    by_region, _, _ = await _build(monkeypatch, binary)
    assert VISION_FRAME_FIELD not in by_region[None]
    assert "parent::fig::1" not in by_region


# Parser gate (§16.11): a parser whose coordinates were never checked gets no frame, no structural crop and no probe.
async def test_an_unverified_parser_gets_no_frame(monkeypatch):
    by_region, _, sideways_dpis = await _build(monkeypatch, _pdf(), layout="MinerU")
    assert VISION_FRAME_FIELD not in by_region[None]
    assert "parent::fig::1" not in by_region
    assert sideways_dpis == [None]


# Row 8: a transform that does not compose to the stored size writes no frame (and says so).
async def test_an_inconsistent_transform_writes_no_frame(monkeypatch, caplog):
    def autocrop_without_record(units, _config):
        for unit in units:
            unit["image"] = unit["image"].crop((5, 5, unit["image"].width - 5, unit["image"].height - 5))

    monkeypatch.setattr(task_executor, "_autocrop_vision_units", autocrop_without_record)
    by_region, _, _ = await _build(monkeypatch, _pdf())
    assert VISION_FRAME_FIELD not in by_region[None]
    assert "does not compose to the stored size" in caplog.text
