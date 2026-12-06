"""Invariant 316 (RC-417): a raster is sideways only when the variance test and the edge test agree.

Each pin names its raster's two component outcomes, (variance, edges): variance = column-ink variance above row-ink
variance (the pre-316 test); edges = more edges per ink pixel in the column projection than in the row projection.
Plan: docs/develop/audits/aftermath_cleanup_20261204/plan_rc417_sideways_detector.md.
"""

import hashlib
import logging
from pathlib import Path

import numpy as np
import pdfplumber
from PIL import Image, ImageDraw

from rag.utils import page_orientation
from rag.utils.page_orientation import sideways_line_structure
from rag.utils.vision_frame import DEEPDOC_RASTER_DPI

_FIXTURE = Path(__file__).parent / "fixtures" / "rc408_wraps.pdf"
_FIXTURE_MD5 = "05f44159b97192f090158af50d89e3df"


def _components(img: Image.Image) -> tuple[bool, bool]:
    binary = (np.array(img.convert("L"), dtype=np.float32) < 180.0).astype(np.float32)
    rows, cols = binary.sum(axis=1), binary.sum(axis=0)
    edges = page_orientation._edges_per_ink
    return bool(rows.var() < cols.var()), bool(edges(cols) > edges(rows))


def _lines(width=200, height=300, x0=20, x1=180) -> Image.Image:
    img = Image.new("L", (width, height), 255)
    draw = ImageDraw.Draw(img)
    for y in range(20, height - 20, 20):
        draw.rectangle((x0, y, x1, y + 4), fill=0)
    return img


def _block(canvas: tuple[int, int], box: tuple[int, int, int, int]) -> Image.Image:
    img = Image.new("L", canvas, 255)
    ImageDraw.Draw(img).rectangle(box, fill=0)
    return img


def _fixture_raster(antialias=True) -> Image.Image:
    with pdfplumber.open(_FIXTURE) as pdf:
        return pdf.pages[0].to_image(resolution=DEEPDOC_RASTER_DPI, antialias=antialias).annotated


# P1: the RC-417 fixture, an upright narrow column (variance True, edges False): neither caller turns it.
def test_p1_inv316_the_rc417_fixture_stays_upright_in_both_callers():
    from deepdoc.parser.landscape import upright_sideways_raster
    from rag.utils.pdf_render_isolated import _page_geometry

    assert hashlib.md5(_FIXTURE.read_bytes()).hexdigest() == _FIXTURE_MD5
    raster = _fixture_raster()
    assert _components(raster) == (True, False)
    assert sideways_line_structure(raster)[0] is False
    assert upright_sideways_raster(raster, logging.getLogger("test")).size == raster.size
    with pdfplumber.open(_FIXTURE) as pdf:
        assert _page_geometry(pdf.pages[0], DEEPDOC_RASTER_DPI)["sideways"] is False


# P2: full-width upright lines (False, False) stay upright; turned (True, True) they are sideways.
def test_p2_inv316_full_width_lines_and_their_turn():
    lines = _lines()
    assert _components(lines) == (False, False)
    assert sideways_line_structure(lines)[0] is False
    turned = lines.rotate(90, expand=True)
    assert _components(turned) == (True, True)
    assert sideways_line_structure(turned)[0] is True


# P3: upright lines beside a dark full-height edge strip, as on a scan (True, False): upright.
def test_p3_inv316_a_scan_edge_strip_does_not_turn_upright_lines():
    page = _lines(width=300, height=400, x0=60, x1=260)
    ImageDraw.Draw(page).rectangle((0, 0, 29, 399), fill=0)
    assert _components(page) == (True, False)
    assert sideways_line_structure(page)[0] is False


# P4: a tall bar on a very wide, low canvas: the edges say sideways, the variance says upright (False, True).
def test_p4_inv316_the_edge_test_alone_does_not_turn_a_page():
    bar = _block((8000, 64), (100, 2, 109, 61))
    assert _components(bar) == (False, True)
    assert sideways_line_structure(bar)[0] is False


# P5: a square block on a tall canvas: an exact edge tie with the variance saying sideways (True, tie): upright.
def test_p5_inv316_an_edge_tie_is_not_sideways():
    square = _block((100, 300), (40, 140, 59, 159))
    binary = (np.array(square, dtype=np.float32) < 180.0).astype(np.float32)
    edges = page_orientation._edges_per_ink
    assert edges(binary.sum(axis=0)) == edges(binary.sum(axis=1))
    assert _components(square)[0] is True
    assert sideways_line_structure(square)[0] is False


# P5b: the edge ratio is exact where a float32 sum would round (ink totals above 2**24 on large rasters).
def test_p5b_inv316_the_edge_ratio_does_not_round_large_ink_totals():
    profile = np.zeros(2003, dtype=np.float32)
    profile[1:-1] = 8385
    exact_total = 8385 * 2001
    assert float(profile.sum()) != exact_total  # precondition: float32 accumulation rounds this total
    assert page_orientation._edges_per_ink(profile) == (2 * 8385) / exact_total


# P6: no ink, and a raster under 8 px: (False, 0.0, 0.0).
def test_p6_inv316_blank_and_tiny_rasters():
    assert sideways_line_structure(Image.new("L", (200, 300), 255)) == (False, 0.0, 0.0)
    assert sideways_line_structure(Image.new("L", (7, 300), 0)) == (False, 0.0, 0.0)


# P7: Python types for both decisions (the runtime type check rejects numpy scalars).
def test_p7_inv316_python_types():
    for raster in (_lines(), _lines().rotate(90, expand=True)):
        sideways, row_var, col_var = sideways_line_structure(raster)
        assert type(sideways) is bool and type(row_var) is float and type(col_var) is float
