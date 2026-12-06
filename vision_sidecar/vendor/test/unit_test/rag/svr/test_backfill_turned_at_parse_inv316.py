"""Invariant 316 (RC-417), the frame backfill side: a page the pre-316 variance test may have turned at parse time gets
no frame from ``scripts/backfill_vision_frames.py``, even where the current test admits it.

Separate from the detector pins (``test/unit_test/rag/utils/test_sideways_detector_inv316.py``): the lab vendors the
two with different files. The positive control is the invariant 208 backfill suite, whose pages the replay still frames.
"""

# The relative imports install the optional-runtime stubs before ``task_executor`` loads: keep this order.
import asyncio  # noqa: I001
from pathlib import Path

from .test_backfill_vision_frames_inv208 import backfill_frames
from .test_vision_frame_writer_inv208 import _task
from rag.svr import task_executor

_FIXTURE = Path(__file__).resolve().parents[2] / "rag" / "utils" / "fixtures" / "rc408_wraps.pdf"
_PAYLOAD = {"id": "p1", "kb_id": "kb", "doc_id": "doc", "img_id": "kb-p1", "page_num_int": [1]}


def _never_read(img_id):
    raise AssertionError(f"a refused page must not read its stored object ({img_id})")


async def _replay(binary):
    results = await asyncio.to_thread(backfill_frames.frames_for_document, binary, _task(), [dict(_PAYLOAD)],
                                      _never_read, te=task_executor)
    return results[_PAYLOAD["id"]]


# P8: the RC-417 fixture. The current test admits the page (its render geometry says upright), the variance test
# replayed on the frame probe's real raster says sideways: refused before any stored object is read.
async def test_p8_inv316_a_page_the_variance_test_turned_gets_no_frame():
    binary = _FIXTURE.read_bytes()
    assert await _replay(binary) == (None, backfill_frames.TURNED_AT_PARSE)


# P10: two pages, upright letter lines (page 1) then the fixture (page 2). Only page 2 is refused: the measurement
# reads the right page, and page 1 goes on to the stored-object read.
async def test_p10_inv316_only_the_turned_page_of_a_document_is_refused():
    from io import BytesIO

    from pypdf import PdfReader, PdfWriter

    from .test_vision_frame_writer_inv208 import _pdf

    writer = PdfWriter()
    writer.add_page(PdfReader(BytesIO(_pdf())).pages[0])
    writer.add_page(PdfReader(_FIXTURE).pages[0])
    buf = BytesIO()
    writer.write(buf)
    page1 = dict(_PAYLOAD, id="a", img_id="kb-a", page_num_int=[1])
    page2 = dict(_PAYLOAD, id="b", img_id="kb-b", page_num_int=[2])
    reads = []

    def read(img_id):
        reads.append(img_id)
        return None, "missing_object"

    results = await asyncio.to_thread(backfill_frames.frames_for_document, buf.getvalue(), _task(), [page1, page2],
                                      read, te=task_executor)
    assert results == {"a": (None, "missing_object"), "b": (None, backfill_frames.TURNED_AT_PARSE)}
    assert reads == ["kb-a"]


# P11: closing the PDF fails after the measurement: no page's measurement is trusted.
async def test_p11_inv316_a_failure_closing_the_pdf_refuses_every_page(monkeypatch):
    import pdfplumber.pdf

    def boom(_self):
        raise RuntimeError("close failed")

    monkeypatch.setattr(pdfplumber.pdf.PDF, "close", boom)
    assert backfill_frames.turned_at_parse(_FIXTURE.read_bytes(), [1]) == {1: backfill_frames.VARIANCE_PROBE_FAILED}


# P9: a measurement that fails refuses the page (an operational failure: it fails the run).
async def test_p9_inv316_a_failed_measurement_refuses_the_page(monkeypatch):
    def boom(_raster):
        raise RuntimeError("probe failed")

    monkeypatch.setattr(backfill_frames, "sideways_line_structure", boom)
    assert await _replay(_FIXTURE.read_bytes()) == (None, backfill_frames.VARIANCE_PROBE_FAILED)
    assert backfill_frames.VARIANCE_PROBE_FAILED in backfill_frames.FAILURES
