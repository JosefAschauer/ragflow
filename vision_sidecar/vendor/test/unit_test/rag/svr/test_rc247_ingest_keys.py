"""Invariant 262 (RC-247): the six vision ingestion keys follow the dataset at ingest.

U1: the executor overlay takes ``vision_use_toolkit``, ``vision_pool_strategy``, ``vision_pool_max_rows``,
``vision_autocrop``, ``vision_autocrop_threshold`` and ``vision_search_stages`` from the dataset, as every other
vision setting. U1b: the readers it makes authoritative (group pooling without the toolkit; the frame replay's
thresholds). U2b: backfill B2 drops a group's stale global vector. Design record:
docs/develop/audits/prodbug_round4_20261025/rc247_design_20261125.md (cells O1-O8i, R2, R3, B3, B3c).
"""

import asyncio
import types

import numpy as np
import pytest
from qdrant_client import models

from . import test_backfill_vision_frames_inv208 as frames_t
from . import test_backfill_vision_structural_inv208 as b2_t
from .test_backfill_vision_structural_inv208 import env  # noqa: F401  (fixture)
from rag.svr import task_executor
from rag.svr.task_executor_refactor import artifact_enrichment
from rag.utils.vision_frame import VISION_FRAME_FIELD
from rag.utils.vision_rag import VISION_GLOBAL_VECTOR_FIELD

# The pins' own list (sol F10): never the production set. Snapshot value -> dataset value, all different.
SIX = {
    "vision_use_toolkit": (True, False),
    "vision_pool_strategy": ("row_mean", "gaussian"),
    "vision_pool_max_rows": (32, 64),
    "vision_autocrop": (True, False),
    "vision_autocrop_threshold": (0.95, 0.5),
    "vision_search_stages": (2, 3),
}


# O1-O6: for each key, a dataset value overrides a differing snapshot value.
@pytest.mark.parametrize("key", sorted(SIX))
def test_o1_o6_the_dataset_value_wins_over_the_snapshot(key):
    snapshot, dataset = SIX[key]
    cfg = task_executor._effective_vision_parser_config({"parser_config": {key: snapshot}, "kb_parser_config": {key: dataset}})
    assert cfg[key] == dataset


# O7: a dataset None keeps the snapshot value. RC-269 took stages and toolkit out of this rule (a second reader
# takes them from the dataset with a default); their cells are in test_rc269_dataset_defaulted_keys.py.
@pytest.mark.parametrize("key", sorted(set(SIX) - {"vision_search_stages", "vision_use_toolkit"}))
def test_o7_a_dataset_none_keeps_the_snapshot(key):
    snapshot, _ = SIX[key]
    cfg = task_executor._effective_vision_parser_config({"parser_config": {key: snapshot}, "kb_parser_config": {key: None}})
    assert cfg[key] == snapshot


def _page_points(env, monkeypatch, snapshot_stages, dataset_stages):  # noqa: F811
    task = {"type": "pdf", "parser_id": "naive", "doc_id": "doc", "kb_id": "kb", "tenant_id": "tenant", "name": "source.pdf",
            "language": "English", "parser_config": {"layout_recognize": "DeepDOC", "vision_search_stages": snapshot_stages},
            "kb_parser_config": {"vision_search_stages": dataset_stages}}
    return asyncio.run(task_executor.build_vision_points(dict(task, from_page=0, to_page=12), frames_t._pdf(),
                                                         [dict(c) for c in b2_t._chunks()], b2_t._model(), b2_t._SPARSE))


# O8 and O8i: _encode_vision_units takes compute_global from the dataset, both ways.
@pytest.mark.parametrize("snapshot_stages, dataset_stages, has_global", [(2, 3, True), (3, 2, False)])
def test_o8_the_global_vector_follows_the_datasets_stages(env, monkeypatch, snapshot_stages, dataset_stages, has_global):  # noqa: F811
    points = _page_points(env, monkeypatch, snapshot_stages, dataset_stages)
    assert points
    assert all((VISION_GLOBAL_VECTOR_FIELD in p) is has_global for p in points)


# R2: group pooling uses the page writer's rule: without the toolkit, row_mean; with it, the dataset strategy.
@pytest.mark.parametrize("toolkit_setting, available, expected", [
    (False, True, "row_mean"), (True, False, "row_mean"), (True, True, "gaussian")])
def test_r2_group_pooling_follows_the_toolkit_rule(monkeypatch, toolkit_setting, available, expected):
    monkeypatch.setattr(artifact_enrichment, "is_toolkit_available", lambda: available)
    strategies = []
    model = types.SimpleNamespace(
        pool_multivector_rows=lambda concat, max_rows: np.asarray(concat)[:max_rows],
        pool_multivector_toolkit=lambda vector, strategy, **_: strategies.append(strategy) or np.mean(vector, axis=0))
    artifact_enrichment.pool_group_vectors([np.ones((2, 2))], model, {"vision_use_toolkit": toolkit_setting,
                                                                     "vision_pool_strategy": "gaussian"})
    assert strategies == [expected]


# ---- R3: the frame replay tries each threshold a stored page may have been cropped with ----

def _barred_pdf() -> bytes:
    """The frame test page plus a full-width uniform dark bar in the top margin. The threshold skips uniform
    non-white rows (``uniform_rowcol_std_threshold``), so the bar is content at 0 and margin at 0.95: the two
    thresholds crop this page differently (pin strength, sol r2 c)."""
    from io import BytesIO

    from reportlab.pdfgen import canvas

    from .test_vision_frame_writer_inv208 import _BLOCK, _LETTER_LINES

    width, height = 612, 792
    buf = BytesIO()
    pdf = canvas.Canvas(buf, pagesize=(width, height))
    _, left, right, top, bottom = _BLOCK
    pdf.rect(left, height - bottom, right - left, bottom - top, stroke=0, fill=1)
    line_left, line_right, line_bottom, line_top = _LETTER_LINES
    for y in range(line_bottom, line_top, 14):
        pdf.rect(line_left, y, line_right - line_left, 3, stroke=0, fill=1)
    pdf.setFillGray(0.3)
    pdf.rect(0, height - 40, width, 20, stroke=0, fill=1)
    pdf.showPage()
    pdf.save()
    return buf.getvalue()


async def _stored_page(monkeypatch, binary, threshold):
    page, payload, stored_bytes, _ = await frames_t._ingest(monkeypatch, binary, config={"vision_autocrop_threshold": threshold})
    return page, payload, stored_bytes


def _task(snapshot_threshold, dataset_threshold):
    task = frames_t._task(config={"vision_autocrop_threshold": snapshot_threshold})
    task["kb_parser_config"] = {"vision_autocrop_threshold": dataset_threshold}
    return task


async def test_r3_a_page_cropped_at_the_snapshot_threshold_matches_under_another_dataset_threshold(monkeypatch):
    binary = _barred_pdf()
    page, payload, stored = await _stored_page(monkeypatch, binary, 0.0)
    _, _, other = await _stored_page(monkeypatch, binary, 0.95)
    assert stored != other, "pin strength: the two thresholds store different bytes"
    frame, reason = await frames_t._replay(binary, payload, stored, task=_task(0.0, 0.95))
    assert (frame, reason) == (page[VISION_FRAME_FIELD], "")


async def test_r3b_a_stored_zero_cropped_at_the_old_reading_still_matches(monkeypatch):
    """sol r2 N3: before RC-247 a stored 0 cropped at 0.95; a page stored then must still be reproduced."""
    binary = _barred_pdf()
    page, payload, stored = await _stored_page(monkeypatch, binary, 0.95)
    _, _, at_zero = await _stored_page(monkeypatch, binary, 0.0)
    assert stored != at_zero, "pin strength: the new reading of 0 crops differently"
    frame, reason = await frames_t._replay(binary, payload, stored, task=_task(0, 0))
    assert (frame, reason) == (page[VISION_FRAME_FIELD], "")


async def test_r3_equal_thresholds_are_tried_once(monkeypatch):
    binary = _barred_pdf()
    _, payload, _, image = await frames_t._ingest(monkeypatch, binary, config={"vision_autocrop_threshold": 0.95})
    other = image.copy()
    other.paste((0, 0, 0), (0, 0, 8, 8))
    other_bytes = await asyncio.to_thread(frames_t.backfill_frames._encode_like_writer, other)
    thresholds = []
    real = task_executor._autocrop_vision_units
    monkeypatch.setattr(task_executor, "_autocrop_vision_units",
                        lambda units, cfg: thresholds.append(cfg["vision_autocrop_threshold"]) or real(units, cfg))
    frame, reason = await frames_t._replay(binary, payload, other_bytes, task=_task(0.95, 0.95))
    assert frame is None and reason.startswith("not_reproduced") and thresholds == [0.95]


def test_r3_matching_branches_with_different_frames_are_ambiguous():
    """sol code r1 #3: cropping a uniform margin and padding it back can store the same bytes as no crop. A byte
    match then does not prove one frame; the replay must not pick the first candidate."""
    from PIL import Image

    image = Image.new("RGB", (5, 800), "white")
    for y in range(800):
        image.putpixel((2, y), (128, 128, 128))
    uncropped = image.copy()
    stored = frames_t.backfill_frames._encode_like_writer(uncropped)
    unit, _sizes, reason = frames_t.backfill_frames.reproduce_page(
        image, {"vision_autocrop_threshold": 0.0}, stored, te=task_executor,
        snapshot_config={"vision_autocrop_threshold": 0.95})
    assert (unit, reason) == (None, "ambiguous_frame")


@pytest.mark.parametrize("kind", ["noise", "dark"])
def test_r3_a_full_bleed_page_is_not_ambiguous(kind):
    """Advisor check after sol code r1: on a page without margins autocrop reports a full-image crop box, the no-crop
    branch none. Both are the same frame, so the replay must frame it, not answer ambiguous_frame."""
    from PIL import Image

    if kind == "noise":
        image = Image.fromarray(np.random.default_rng(0).integers(0, 255, (1584, 1224, 3), dtype=np.uint8))
    else:
        image = Image.new("RGB", (1224, 1584), (40, 40, 40))
    stored = frames_t.backfill_frames._encode_like_writer(image)
    unit, _sizes, reason = frames_t.backfill_frames.reproduce_page(
        image, {"vision_autocrop_threshold": 0.95}, stored, te=task_executor,
        snapshot_config={"vision_autocrop_threshold": 0.0})
    assert reason == "" and unit is not None


# ---- B3 / B3c: backfill B2 drops a group's stale global vector (U2b, sol r2 N4) ----

def _stages_two(monkeypatch):
    real = b2_t._doc

    def doc(**kwargs):
        d, kb = real(**kwargs)
        kb.parser_config = {"vision_search_stages": 2}
        return d, kb

    monkeypatch.setattr(b2_t, "_doc", doc)


def _group_with_global(env, gid="g1", region_ids=None):  # noqa: F811
    env.conn.insert([{"id": gid, "doc_id": "doc", "kb_id": "kb", "vision_scope_kwd": "group", "artifact_group_id": gid,
                      "source_chunk_ids_kwd": ["parent"],
                      "artifact_group_region_ids": region_ids or [b2_t._struct_id()],
                      "display_img_id": "kb-g1.display.v3", "available_int": 1,
                      "vision_dense_vec": [1.0, 0.0], "vision_late_vec": [[1.0, 0.0]],
                      VISION_GLOBAL_VECTOR_FIELD: [0.3, 0.7]}], b2_t._COL)


def _group_vectors(env, gid="g1"):  # noqa: F811
    return env.conn.client.retrieve(b2_t._COL, ids=[b2_t._SID(gid)], with_vectors=True)[0].vector


def test_b3_a_group_pooled_without_a_global_vector_loses_its_stale_one(env, monkeypatch, tmp_path):  # noqa: F811
    _stages_two(monkeypatch)
    b2_t._ingest(env, monkeypatch, frames_t._pdf())
    _group_with_global(env)
    assert "vision_global" in _group_vectors(env)
    plan = b2_t._plan(env)
    assert b2_t._apply(env, plan, tmp_path) == "written"
    assert "vision_global" not in _group_vectors(env)
    # update + its step, then the delete written ahead (prestep) + its step (N4).
    assert b2_t._ops(tmp_path) == ["intent", "prestep", "step", "prestep", "step", "prestep", "step", "step", "done"]


def test_b3_a_collection_without_the_global_vector_gets_no_delete(env, monkeypatch, tmp_path):  # noqa: F811
    _stages_two(monkeypatch)
    env.conn.client.delete_collection(b2_t._COL)
    multi = models.MultiVectorConfig(comparator=models.MultiVectorComparator.MAX_SIM)
    env.conn.client.create_collection(b2_t._COL, vectors_config={
        "vision_dense": models.VectorParams(size=2, distance=models.Distance.COSINE),
        "vision_late": models.VectorParams(size=2, distance=models.Distance.COSINE, multivector_config=multi)},
        sparse_vectors_config={"sparse": models.SparseVectorParams()})
    b2_t._ingest(env, monkeypatch, frames_t._pdf())
    b2_t._group(env, [b2_t._struct_id()])
    deletes = []
    real = env.conn.client.delete_vectors
    monkeypatch.setattr(env.conn.client, "delete_vectors", lambda *a, **k: deletes.append(k) or real(*a, **k))
    assert b2_t._apply(env, b2_t._plan(env), tmp_path) == "written"
    assert deletes == []


@pytest.mark.parametrize("crash", ["update", "delete"])
def test_b3c_a_stop_after_either_vector_write_rolls_back(env, monkeypatch, tmp_path, crash):  # noqa: F811
    _stages_two(monkeypatch)
    b2_t._ingest(env, monkeypatch, frames_t._pdf())
    _group_with_global(env)
    before = env.conn.state()
    plan = b2_t._plan(env)
    name = "update_vectors" if crash == "update" else "delete_vectors"
    real = getattr(env.conn.client, name)

    def die_after(*args, **kwargs):
        real(*args, **kwargs)
        raise KeyboardInterrupt("process killed after the write landed")

    monkeypatch.setattr(env.conn.client, name, die_after)
    with pytest.raises(KeyboardInterrupt):
        b2_t._apply(env, plan, tmp_path)
    monkeypatch.setattr(env.conn.client, name, real)
    assert b2_t._ops(tmp_path)[-1] == "prestep", "the process died after the write, before its step line"
    assert env.conn.state()["g1"] != before["g1"]
    assert b2_t._rollback(env, tmp_path)["rolled_back"] == 1
    assert env.conn.state() == before


def test_b3c_the_old_global_on_the_new_membership_is_refused(env, monkeypatch, tmp_path):  # noqa: F811
    """sol code r1 #2: B2 stores the pre-delete map only with the old payload. A foreign write that leaves the new
    membership with the old global vector back (a state B2 never writes) must be refused, not rolled over."""
    _stages_two(monkeypatch)
    b2_t._ingest(env, monkeypatch, frames_t._pdf())
    _group_with_global(env, region_ids=[b2_t._struct_id(), b2_t._struct_id(block="old-7")])
    plan = b2_t._plan(env)
    new_ids = [r for rids in plan["groups"]["g1"] for r in rids]
    assert new_ids != env.conn.payload("g1")["artifact_group_region_ids"], "pin strength: the membership changes"
    real = env.conn.client.delete_vectors

    def die_after(*args, **kwargs):
        real(*args, **kwargs)
        raise KeyboardInterrupt("process killed after the write landed")

    monkeypatch.setattr(env.conn.client, "delete_vectors", die_after)
    with pytest.raises(KeyboardInterrupt):
        b2_t._apply(env, plan, tmp_path)
    monkeypatch.setattr(env.conn.client, "delete_vectors", real)
    # Foreign: the new membership, and the old global vector back.
    env.conn.set_payload_fields(b2_t._COL, "kb", "g1", {"artifact_group_region_ids": new_ids}, "doc")
    env.conn.client.update_vectors(b2_t._COL, wait=True, points=[models.PointVectors(
        id=b2_t._SID("g1"), vector={"vision_global": [0.3, 0.7]})])
    assert b2_t._rollback(env, tmp_path)["refused"] == 1
