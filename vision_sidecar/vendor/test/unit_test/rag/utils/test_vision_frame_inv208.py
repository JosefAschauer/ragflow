"""Invariant 208: one coordinate frame from parser positions (PDF points) to a stored vision page image.

Shape table: RC-28 design §16.6 (rows named per test).
"""

from io import BytesIO

import pytest
from PIL import Image, ImageDraw

from rag.utils.page_orientation import is_visibly_landscape, sideways_line_structure
from rag.utils.pdf_render_isolated import render_pdf_page_range
from rag.utils.vision_frame import (
    DEEPDOC_RASTER_DPI,
    content_box,
    expand_within_content,
    frame_for_image,
    page_frame,
    page_frame_support,
    points_to_stored_pixels,
    valid_frame,
)

_RENDER = (1224, 1584)  # US Letter at 144 dpi


def _frame(**overrides):
    frame = {"v": 1, "image_id": "kb-page", "scale": 2.0, "render": list(_RENDER), "rotate": 0, "crop": None,
             "pad": [0, 0]}
    frame.update(overrides)
    return frame


# Row 2: no rotation, crop or padding: points × scale.
def test_a_plain_frame_scales_points():
    assert points_to_stored_pixels((100, 200, 300, 320), _frame()) == (200, 400, 600, 640)


# Row 3: an autocropped page: minus the crop origin, clamped to the kept content.
def test_a_crop_moves_the_box_to_the_crop_origin_and_clamps_it():
    frame = _frame(crop=[150, 380, 1100, 1500])
    assert points_to_stored_pixels((100, 200, 300, 320), frame) == (50, 20, 450, 260)
    assert points_to_stored_pixels((50, 100, 300, 320), frame) == (0, 0, 450, 260)


# Row 4: an aspect-padded page: plus the padding offset.
def test_padding_shifts_the_box():
    assert points_to_stored_pixels((100, 200, 300, 320), _frame(pad=[7, 0])) == (207, 400, 607, 640)


# Row 5: both rotation signs, as PIL rotate(-angle, expand=True) turns the render.
@pytest.mark.parametrize("rotate", [90, -90])
def test_rotation_follows_the_pil_rotation_of_the_render(rotate):
    width, height = 40, 30
    render = Image.new("L", (width, height), 255)
    ImageDraw.Draw(render).rectangle((4, 6, 13, 9), fill=0)  # pixels x 4..13, y 6..9 (inclusive)
    rotated = render.rotate(-rotate, expand=True)
    xs, ys = zip(*[(x, y) for x in range(rotated.width) for y in range(rotated.height) if rotated.getpixel((x, y)) < 128])
    frame = _frame(scale=1.0, render=[width, height], rotate=rotate)
    assert points_to_stored_pixels((4, 6, 14, 10), frame) == (min(xs), min(ys), max(xs) + 1, max(ys) + 1)


# Row 6: a box wholly outside the kept content maps to nothing.
def test_a_box_outside_the_content_maps_to_none():
    assert points_to_stored_pixels((10, 10, 40, 40), _frame(crop=[150, 380, 1100, 1500])) is None
    assert points_to_stored_pixels((10, 10, 10, 40), _frame()) is None


# Row 19: crop and padding together; a box reaching into the padding is cut to the content first.
def test_crop_then_pad_never_lands_in_the_padding():
    frame = _frame(crop=[150, 380, 1100, 1500], pad=[10, 4])
    assert points_to_stored_pixels((50, 100, 300, 320), frame) == (10, 4, 460, 264)
    assert content_box(frame) == (10, 4, 960, 1124)


# Row 20: the margin is added after mapping, in stored pixels, and stays inside the content.
def test_the_margin_is_added_in_stored_pixels_within_the_content():
    frame = _frame(crop=[150, 380, 1100, 1500], pad=[10, 4])
    box = points_to_stored_pixels((100, 200, 300, 320), frame)
    assert box == (60, 24, 460, 264)
    assert expand_within_content(box, 24, frame) == (36, 4, 484, 288)


# Rows 7/8 (the record): the steps must compose to the stored size, else no frame.
def test_page_frame_requires_the_steps_to_compose_to_the_stored_size():
    common = {"image_id": "kb-page", "scale": 2.0, "render_size": _RENDER, "rotate": 0}
    assert page_frame(**common, crop=None, pad=(0, 0), stored_size=_RENDER)["crop"] is None
    assert page_frame(**common, crop=[10, 20, 1210, 1570], pad=(0, 0), stored_size=(1200, 1550)) is not None
    assert page_frame(**common, crop=None, pad=(3, 0), stored_size=(1230, 1584)) is not None
    assert page_frame(**common, crop=None, pad=(0, 0), stored_size=(1200, 1584)) is None  # trimmed but unrecorded
    assert page_frame(**common, crop=None, pad=(2, 0), stored_size=(1230, 1584)) is None  # wrong centring
    assert page_frame(**common, crop=[0, 0, 2000, 10], pad=(0, 0), stored_size=(2000, 10)) is None  # crop off the page


# Row 21: a frame is bound to the image it was recorded for, and malformed records are refused.
def test_a_frame_binds_to_its_own_image_only():
    assert frame_for_image(_frame(), "kb-page") is not None
    assert frame_for_image(_frame(), "kb-display") is None
    assert frame_for_image(_frame(), "") is None
    for bad in (None, {}, _frame(v=2), _frame(image_id=""), _frame(scale=0), _frame(scale="x"), _frame(rotate=180),
                _frame(render=[0, 10]), _frame(pad=[-1, 0]), _frame(crop=[5, 5, 5, 9]),
                # review r1: a malformed shape sends the page whole instead of failing the answer
                _frame(crop=[]), _frame(crop=[1, 2, 3]), _frame(render=[1224]), _frame(pad=[0, 0, 0]),
                _frame(crop=[1.5, 2, 30, 40]), _frame(pad=[True, 0]), _frame(render="1224x1584"),
                # review r2: fractional, infinite and overflowing numbers
                _frame(rotate=90.5), _frame(rotate=float("inf")), _frame(scale=10**400), _frame(scale=float("nan")),
                _frame(render=[float("inf"), 1584]), _frame(crop=[0, 0, 10**400, 10])):
        assert valid_frame(bad) is None
        assert frame_for_image(bad, "kb-page") is None


def test_a_valid_frame_comes_back_normalized():
    """Review r1: numeric strings in a stored record are normalized, so the mapping does arithmetic on numbers."""
    frame = frame_for_image(_frame(scale="2", render=["1224", "1584"], crop=["150", "380", "1100", "1500"],
                                   pad=["0", "0"]), "kb-page")
    assert frame["crop"] == [150, 380, 1100, 1500] and frame["scale"] == 2.0
    assert points_to_stored_pixels((100, 200, 300, 320), frame) == (50, 20, 450, 260)


_PORTRAIT = {"mediabox": [0.0, 0.0, 612.0, 792.0], "cropbox": None, "rotate": 0, "sideways": False}


# Rows 17, 18, 18b and the parser gate (design §16.11): only a page whose parser coordinates are the render's page.
@pytest.mark.parametrize("geometry, parser, supported", [
    pytest.param(_PORTRAIT, "deepdoc", True, id="portrait-deepdoc"),
    pytest.param(_PORTRAIT, "docling", True, id="portrait-docling"),
    pytest.param(dict(_PORTRAIT, cropbox=[0.0, 0.0, 612.0, 792.0]), "deepdoc", True, id="cropbox-equals-mediabox"),
    pytest.param(_PORTRAIT, "mineru", False, id="unverified-parser"),
    pytest.param(_PORTRAIT, "plaintext", False, id="plain-text"),
    pytest.param(dict(_PORTRAIT, mediabox=[0.0, 0.0, 792.0, 612.0]), "deepdoc", False, id="landscape"),
    pytest.param(dict(_PORTRAIT, rotate=90), "deepdoc", False, id="rotate-90"),
    pytest.param(dict(_PORTRAIT, rotate=180), "docling", False, id="rotate-180"),
    pytest.param(dict(_PORTRAIT, cropbox=[20.0, 20.0, 592.0, 772.0]), "docling", False, id="cropped"),
    pytest.param(dict(_PORTRAIT, sideways=True), "deepdoc", False, id="sideways-deepdoc"),
    pytest.param(dict(_PORTRAIT, sideways=True), "docling", False, id="sideways-docling"),
    pytest.param(dict(_PORTRAIT, sideways=None), "deepdoc", False, id="sideways-unmeasured"),
    pytest.param(None, "deepdoc", False, id="no-geometry"),
])
def test_page_frame_support(geometry, parser, supported):
    reason = page_frame_support(geometry, parser)
    assert (reason == "") is supported
    assert supported or reason  # every refusal names its reason (it is logged per document)


def test_the_orientation_predicates_are_the_parsers_own():
    assert is_visibly_landscape(792, 612, 0) and not is_visibly_landscape(612, 792, 0)
    assert is_visibly_landscape(612, 792, 90) and not is_visibly_landscape(612, 792, 180)
    lines = Image.new("L", (200, 300), 255)
    draw = ImageDraw.Draw(lines)
    for y in range(20, 280, 20):
        draw.rectangle((20, y, 180, y + 4), fill=0)
    assert sideways_line_structure(lines)[0] is False
    assert sideways_line_structure(lines.rotate(90, expand=True))[0] is True


def _pdf(pages: list[dict]) -> bytes:
    from reportlab.pdfgen import canvas

    buf = BytesIO()
    pdf = canvas.Canvas(buf)
    for page in pages:
        pdf.setPageSize(page.get("size", (612, 792)))
        if page.get("lines", True):
            for y in range(100, 700, 20):
                pdf.rect(72, y, 400, 4, stroke=0, fill=1)
        if page.get("rotate"):
            pdf.setPageRotation(page["rotate"])
        if page.get("cropbox"):
            pdf.setCropBox(page["cropbox"])
        pdf.showPage()
    pdf.save()
    return buf.getvalue()


# Row 18b (and 17/18 at the source): the render child measures the page boxes and the sideways test at DeepDoc's zoom.
def test_the_render_child_measures_page_geometry(monkeypatch):
    import pdfplumber.page

    resolutions = []
    to_image = pdfplumber.page.Page.to_image

    def spy(self, *args, **kwargs):
        resolutions.append(kwargs.get("resolution"))
        return to_image(self, *args, **kwargs)

    monkeypatch.setattr(pdfplumber.page.Page, "to_image", spy)
    binary = _pdf([{}, {"size": (792, 612)}, {"rotate": 90}, {"cropbox": (20, 20, 592, 772)}])
    geometry = {}
    pages, attempted, failures = render_pdf_page_range(binary, 0, None, 144, geometry, DEEPDOC_RASTER_DPI)
    assert (len(pages), attempted, failures) == (4, 4, [])
    assert geometry[1] == {"mediabox": [0.0, 0.0, 612.0, 792.0], "cropbox": None, "rotate": 0, "sideways": False}
    assert geometry[2]["sideways"] is None and is_visibly_landscape(792, 612, geometry[2]["rotate"])
    assert geometry[3]["rotate"] == 90 and geometry[3]["sideways"] is None
    assert geometry[4]["cropbox"] == [20.0, 20.0, 592.0, 772.0] and geometry[4]["sideways"] is None
    # One page-image render per page at 144 dpi, plus the probe at DeepDoc's 216 dpi only where it can decide.
    assert resolutions.count(144) == 4 and resolutions.count(DEEPDOC_RASTER_DPI) == 1
    assert [page_frame_support(geometry[p], "deepdoc") == "" for p in (1, 2, 3, 4)] == [True, False, False, False]


def test_without_a_geometry_dict_the_child_keeps_its_contract():
    pages, attempted, failures = render_pdf_page_range(_pdf([{}]), 0, None, 72)
    assert attempted == 1 and failures == [] and len(pages[0]) == 3
