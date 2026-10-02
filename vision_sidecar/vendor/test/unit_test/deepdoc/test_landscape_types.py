"""Pinning test: landscape helpers must satisfy beartype under numpy inputs.

2026-07-04: top_bias() returned np.float32 against a `float` hint; beartype
(active package-wide via deepdoc/__init__) rejected it, every landscape page
failed to render, and fail-closed cancelled whole books (Zeng 4/6 pages,
Yuan 3/12 pages). Numpy scalars must be cast at annotated boundaries.
"""

import logging

import pytest
from PIL import Image, ImageDraw


def _blank_landscape_pdf(tmp_path):
    from pypdf import PdfWriter

    path = tmp_path / "landscape.pdf"
    writer = PdfWriter()
    writer.add_blank_page(width=200, height=100)
    with path.open("wb") as output:
        writer.write(output)
    return path


@pytest.mark.p1
def test_choose_landscape_rotation_image_runs_under_beartype():
    from deepdoc.parser.landscape import choose_landscape_rotation_image
    img = Image.new("L", (200, 120), 255)
    draw = ImageDraw.Draw(img)
    draw.rectangle([10, 10, 190, 40], fill=0)  # ink concentrated on one side
    angle = choose_landscape_rotation_image(img, logging.getLogger("test"))
    assert angle == 0


@pytest.mark.p1
def test_choose_landscape_rotation_keeps_upright_spread(monkeypatch, tmp_path):
    from deepdoc.parser import landscape

    scores = iter((302.0, 302.0, 240.0))
    monkeypatch.setattr(landscape, "text_readability_score", lambda text: next(scores))

    assert landscape.choose_landscape_rotation(
        0, str(_blank_landscape_pdf(tmp_path)), logging.getLogger("test")
    ) == 0


@pytest.mark.p1
def test_choose_landscape_rotation_rotates_sideways_text(monkeypatch, tmp_path):
    from deepdoc.parser import landscape

    scores = iter((20.0, 302.0, 240.0))
    monkeypatch.setattr(landscape, "text_readability_score", lambda text: next(scores))

    assert landscape.choose_landscape_rotation(
        0, str(_blank_landscape_pdf(tmp_path)), logging.getLogger("test")
    ) == 90


@pytest.mark.p1
def test_upright_sideways_raster_rotates_vertical_text_lines():
    from deepdoc.parser.landscape import upright_sideways_raster
    # Portrait canvas, a thick vertical ink bar (sideways "text line").
    src = Image.new("RGB", (80, 200), (255, 255, 255))
    draw = ImageDraw.Draw(src)
    draw.rectangle([10, 10, 25, 190], fill=(0, 0, 0))
    out = upright_sideways_raster(src, logging.getLogger("test"))
    assert out.size[0] > out.size[1]
    # Horizontal bar (upright line) must stay portrait.
    upright = Image.new("RGB", (80, 200), (255, 255, 255))
    ImageDraw.Draw(upright).rectangle([5, 20, 75, 35], fill=(0, 0, 0))
    same = upright_sideways_raster(upright, logging.getLogger("test"))
    assert same.size == (80, 200)


@pytest.mark.p1
def test_upright_landscape_for_encoder_keeps_upright_landscape_spread():
    from deepdoc.parser.landscape import upright_landscape_for_encoder
    src = Image.new("RGB", (200, 100), (255, 255, 255))
    ImageDraw.Draw(src).rectangle([10, 20, 190, 35], fill=(0, 0, 0))
    out = upright_landscape_for_encoder(src, logging.getLogger("test"))
    assert src.size == (200, 100)
    assert out is src
    assert out.size == (200, 100)
    portrait = Image.new("RGB", (100, 200), (0, 0, 255))
    assert upright_landscape_for_encoder(portrait, logging.getLogger("test")) is portrait
