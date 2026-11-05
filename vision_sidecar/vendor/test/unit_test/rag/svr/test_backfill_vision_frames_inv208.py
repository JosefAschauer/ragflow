"""Invariant 208 backfill B1 (``scripts/backfill_vision_frames.py``): a frame only where the writer reproduces the bytes.

Shape table: RC-28 design §16.13. The oracle is the writer itself: ``build_vision_points`` builds the page from a real
(reportlab) PDF and records its frame; its stored bytes are the page image through ``image2id``'s own encoder. The
backfill, replaying the source PDF, must arrive at that same frame, or at none.
"""

import asyncio
import importlib.util
import json
import types
from pathlib import Path

import pytest

from . import test_task_executor  # noqa: F401  (stubs the optional runtimes task_executor imports)
from .test_vision_frame_writer_inv208 import _LETTER_LINES, _build, _pdf, _task
from rag.svr import task_executor
from rag.utils import pdf_render_isolated
from rag.utils.vision_frame import VISION_FRAME_FIELD

_PATH = Path(__file__).resolve().parents[4] / "scripts" / "backfill_vision_frames.py"
_SPEC = importlib.util.spec_from_file_location("backfill_vision_frames", _PATH)
backfill_frames = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(backfill_frames)

_SLIVER = dict(size=(20, 9000), block=(1, 0, 20, 4000, 4200), lines=(0, 20, 100, 8900))


async def _ingest(monkeypatch, binary, *, config=None, layout="DeepDOC", block=None):
    """The writer's page point and the bytes it stored for it."""
    kwargs = {"block": block} if block else {}
    by_region, stored, _ = await _build(monkeypatch, binary, config=config, layout=layout, **kwargs)
    page = by_region[None]
    stored_bytes = await asyncio.to_thread(backfill_frames._encode_like_writer, stored[page["id"]])
    payload = {"id": page["id"], "kb_id": "kb", "doc_id": "doc", "img_id": page["img_id"], "page_num_int": [1]}
    return page, payload, stored_bytes, stored[page["id"]]


async def _replay(binary, payload, stored_bytes, *, task=None):
    def read(img_id):
        assert img_id == payload["img_id"]
        return (stored_bytes, "") if stored_bytes is not None else (None, "missing_object")

    results = await asyncio.to_thread(backfill_frames.frames_for_document, binary, task or _task(), [payload], read,
                                      te=task_executor)
    return results[payload["id"]]


# Rows 1 and 2: the writer's autocropped page and its padded sliver: the replay arrives at the writer's own frame.
@pytest.mark.parametrize("pdf_kwargs, block", [
    pytest.param({}, None, id="letter-autocropped"),
    pytest.param(_SLIVER, _SLIVER["block"], id="sliver-padded"),
])
async def test_the_replay_reproduces_the_writers_frame(monkeypatch, pdf_kwargs, block):
    binary = _pdf(**pdf_kwargs)
    page, payload, stored_bytes, _ = await _ingest(monkeypatch, binary, block=block)
    assert page.get(VISION_FRAME_FIELD), "the writer framed this page"
    assert await _replay(binary, payload, stored_bytes) == (page[VISION_FRAME_FIELD], "")


# Rows 3 and 4: the autocrop setting changed since ingest, either way: the bytes pick the branch that ran.
@pytest.mark.parametrize("ingest_config, now_config, cropped", [
    pytest.param({"vision_autocrop": False}, {}, False, id="ingested-uncropped-now-on"),
    pytest.param({}, {"vision_autocrop": False}, True, id="ingested-cropped-now-off"),
])
async def test_the_bytes_decide_the_autocrop_branch(monkeypatch, ingest_config, now_config, cropped):
    binary = _pdf()
    page, payload, stored_bytes, _ = await _ingest(monkeypatch, binary, config=ingest_config)
    frame, reason = await _replay(binary, payload, stored_bytes, task=_task(config=now_config))
    assert (frame, reason) == (page[VISION_FRAME_FIELD], "")
    assert (frame["crop"] is not None) is cropped


# Row 5: same size, other bytes (an encoder or renderer drift, or another image): no frame.
async def test_same_size_other_bytes_get_no_frame(monkeypatch):
    binary = _pdf()
    _, payload, _, image = await _ingest(monkeypatch, binary)
    other = image.copy()
    other.paste((0, 0, 0), (0, 0, 8, 8))
    other_bytes = await asyncio.to_thread(backfill_frames._encode_like_writer, other)
    assert await _replay(binary, payload, other_bytes) == (None, "not_reproduced_same_size")


# Row 6: a stored image of another size: no frame.
async def test_another_size_gets_no_frame(monkeypatch):
    binary = _pdf()
    _, payload, _, image = await _ingest(monkeypatch, binary)
    smaller = image.crop((0, 0, image.width - 2, image.height))
    smaller_bytes = await asyncio.to_thread(backfill_frames._encode_like_writer, smaller)
    assert await _replay(binary, payload, smaller_bytes) == (None, "not_reproduced_size_differs")


# Row 7: an unsupported page (landscape) is refused by the writer's gate before any stored object is read.
async def test_an_unsupported_page_is_refused_by_the_gate(monkeypatch):
    binary = _pdf((792, 612), lines=_LETTER_LINES)
    _, payload, _, _ = await _ingest(monkeypatch, binary)
    frame, reason = await _replay(binary, payload, None)
    assert frame is None and reason == backfill_frames.page_frame_support(
        {"mediabox": [0.0, 0.0, 792.0, 612.0], "cropbox": None, "rotate": 0, "sideways": None}, "deepdoc")


# Row 8: an unverified parser gets no frame and no render.
async def test_an_unverified_parser_is_not_rendered(monkeypatch):
    binary = _pdf()
    _, payload, stored_bytes, _ = await _ingest(monkeypatch, binary)

    def no_render(*_args, **_kwargs):
        raise AssertionError("an unverified parser must not be rendered")

    monkeypatch.setattr(pdf_render_isolated, "render_pdf_pages_isolated", no_render)
    frame, reason = await _replay(binary, payload, stored_bytes, task=_task(layout="MinerU"))
    assert frame is None and "has no verified page frame" in reason


# Rows 9 and 10: a point naming another image, and a stored object that is gone.
async def test_a_foreign_img_id_and_a_missing_object_get_no_frame(monkeypatch):
    binary = _pdf()
    _, payload, stored_bytes, _ = await _ingest(monkeypatch, binary)
    assert await _replay(binary, payload, None) == (None, "missing_object")
    foreign = dict(payload, img_id="kb-another")
    results = await asyncio.to_thread(backfill_frames.frames_for_document, binary, _task(), [foreign],
                                      lambda _id: (stored_bytes, ""), te=task_executor)
    assert results[payload["id"]] == (None, "img_id_mismatch")


class _Conn:
    """A Qdrant connection with the field-scoped payload calls the backfill uses."""

    def __init__(self, points, *, refuse=()):
        self.points = {p["id"]: dict(p) for p in points}
        self.refuse = set(refuse)
        self.writes, self.deletes = [], []
        self.client = types.SimpleNamespace(scroll=self._scroll)

    def _scroll(self, _collection, **_kwargs):
        return [types.SimpleNamespace(payload=dict(p)) for p in self.points.values()], None

    def _fetch_scoped_payload(self, _collection, _kb, point_id, _doc):
        point = self.points.get(point_id)
        return point_id, (dict(point) if point else None)

    def set_payload_fields(self, _collection, _kb, point_id, fields, _doc):
        if point_id in self.refuse:
            return None
        self.writes.append((point_id, fields))
        prior = {"present": {}, "missing": list(fields)}
        self.points[point_id].update(fields)
        return prior

    def delete_payload_fields(self, _collection, _kb, point_id, keys, _doc):
        self.deletes.append((point_id, keys))
        for key in keys:
            self.points[point_id].pop(key, None)
        return True


_FRAME = {"v": 1, "image_id": "kb-p1", "scale": 2.0, "render": [1224, 1584], "rotate": 0, "crop": None, "pad": [0, 0]}


def _points():
    digest = __import__("hashlib").sha256(b"pdf").hexdigest()
    return [
        {"id": "p1", "kb_id": "kb", "doc_id": "doc", "img_id": "kb-p1", "page_num_int": [1], "source_pdf_sha256": digest},
        {"id": "p2", "kb_id": "kb", "doc_id": "doc", "img_id": "kb-p2", "page_num_int": [2]},
        {"id": "p3", "kb_id": "kb", "doc_id": "doc", "img_id": "kb-p3", "page_num_int": [3], "source_pdf_sha256": "other"},
        {"id": "p4", "kb_id": "kb", "doc_id": "doc", "img_id": "kb-p4", "page_num_int": [4], VISION_FRAME_FIELD: _FRAME},
        {"id": "p5", "kb_id": "kb", "doc_id": "doc", "img_id": "kb-p5", "page_num_int": [5], "source_pdf_sha256": digest},
    ]


def _run(monkeypatch, conn, tmp_path, *, outcomes=None, **kwargs):
    seen = []
    outcomes = outcomes or {"p1": "frame", "p5": "not_reproduced_same_size"}

    def frames(_binary, _task, payloads, _reader, *, te):
        seen.extend(p["id"] for p in payloads)
        return {p["id"]: (dict(_FRAME, image_id=p["img_id"]), "") if outcomes[p["id"]] == "frame" else (None, outcomes[p["id"]])
                for p in payloads}

    monkeypatch.setattr(backfill_frames, "frames_for_document", frames)
    te = types.SimpleNamespace(_vision_frame_parser=lambda _task: "docling")
    log = backfill_frames.JsonlLog(str(tmp_path / "b1.jsonl")) if kwargs.get("apply") else None
    out = __import__("io").StringIO()
    total = backfill_frames.backfill(conn, types.SimpleNamespace(), ["c_vision"], te=te, log=log, out=out,
                                     source=lambda _doc: (b"pdf", {"doc_id": "doc"}, ""), **kwargs)
    if log:
        log.close()
    return total, seen, out.getvalue()


# Row 11 (dry run): framed points are skipped; a point without this file's digest (none, or another) is refused
# before any replay, since byte equality proves the frame only for the current file (review r1 #1); nothing is written.
def test_the_dry_run_counts_and_writes_nothing(monkeypatch, tmp_path):
    conn = _Conn(_points())
    total, seen, _ = _run(monkeypatch, conn, tmp_path)
    assert seen == ["p1", "p5"]
    assert (total["already_framed"], total["source_changed"], total["no_source_digest"]) == (1, 1, 1)
    assert (total["would_write"], total["not_reproduced_same_size"]) == (1, 1)
    assert conn.writes == []
    assert not backfill_frames.run_failed(total)


# Row 14 (review r1 #2): an operational failure is listed per point with its detail and fails the run.
def test_a_render_failure_is_listed_and_fails_the_run(monkeypatch, tmp_path):
    conn = _Conn(_points())
    total, _, out = _run(monkeypatch, conn, tmp_path, outcomes={"p1": "frame", "p5": "render_failed (child timed out)"})
    assert total["render_failed"] == 1
    assert "render_failed (child timed out): points ['p5']" in out
    assert backfill_frames.run_failed(total)


# Row 12 (apply): only ``vision_frame`` is written, logged before and after; a frame written since the scan is kept.
def test_apply_writes_only_the_frame_and_logs_it(monkeypatch, tmp_path):
    conn = _Conn(_points())
    total, _, _ = _run(monkeypatch, conn, tmp_path, apply=True)
    assert conn.writes == [("p1", {VISION_FRAME_FIELD: dict(_FRAME, image_id="kb-p1")})]
    assert total["written"] == 1
    ops = [json.loads(line)["op"] for line in (tmp_path / "b1.jsonl").read_text().splitlines()]
    assert ops == ["intent", "done"]

    conn = _Conn(_points())
    original_fetch = conn._fetch_scoped_payload

    def framed_meanwhile(collection, kb, point_id, doc):
        storage_id, payload = original_fetch(collection, kb, point_id, doc)
        return storage_id, dict(payload, **{VISION_FRAME_FIELD: _FRAME})

    conn._fetch_scoped_payload = framed_meanwhile
    total, _, _ = _run(monkeypatch, conn, tmp_path, apply=True)
    assert (conn.writes, total["framed_since_scan"]) == ([], 1)

    # Review r1 remaining risk: a re-parse replaced the point (same id, other source) after the scan.
    conn = _Conn(_points())
    original_fetch = conn._fetch_scoped_payload

    def reparsed_meanwhile(collection, kb, point_id, doc):
        storage_id, payload = original_fetch(collection, kb, point_id, doc)
        return storage_id, dict(payload, source_pdf_sha256="reparsed")

    conn._fetch_scoped_payload = reparsed_meanwhile
    total, _, _ = _run(monkeypatch, conn, tmp_path, apply=True)
    assert (conn.writes, total["changed_since_scan"]) == ([], 1)

    conn = _Conn(_points(), refuse={"p1"})
    total, _, _ = _run(monkeypatch, conn, tmp_path, apply=True)
    assert (total["refused"], total["written"]) == (1, 0)


# Row 13 (rollback): delete only the frame this script wrote; a changed or absent frame is left alone.
def test_rollback_deletes_only_its_own_frame(tmp_path):
    frame = dict(_FRAME, image_id="kb-p1")
    log = tmp_path / "b1.jsonl"
    log.write_text("\n".join(json.dumps({"op": "intent", "collection": "c", "kb_id": "kb", "doc_id": "doc", "id": pid,
                                         "frame": frame}) for pid in ("p1", "p2", "p3", "gone")) + "\n")
    conn = _Conn([
        {"id": "p1", VISION_FRAME_FIELD: frame},
        {"id": "p2", VISION_FRAME_FIELD: dict(frame, crop=[1, 1, 9, 9])},
        {"id": "p3"},
    ])
    counts = backfill_frames.rollback(conn, str(log))
    assert conn.deletes == [("p1", [VISION_FRAME_FIELD])]
    assert (counts["restored"], counts["changed_since"], counts["already_restored"], counts["point_gone"]) == (1, 1, 1, 1)
