"""Invariant 208, reader side: positional crops are mapped into the pixels of the exact page image they are cut from.

Shape table: RC-28 design §16.6 rows 9-14, 16, 21, 23-25, and the frame fetch (16.3.4).
"""

import json
import types

import pytest

from api.db.services import dialog_service, vision_pipeline
from rag.utils.vision_frame import VISION_CROP_VERSION_FIELD, VISION_FRAME_FIELD
from rag.utils.vision_rag import VISION_REGION_CHUNK_ID_FIELD

_BLOCK = [5, 100, 300, 200, 320]  # parser position: page, left, right, top, bottom in points


def _frame(image_id, **overrides):
    frame = {"v": 1, "image_id": image_id, "scale": 2.0, "render": [1224, 1584], "rotate": 0, "crop": None,
             "pad": [0, 0]}
    frame.update(overrides)
    return frame


def _page_chunk(**extra):
    chunk = {"page_num": 5, "image_id": "page-5", "vision_scope": "page",
             dialog_service.VISION_SOURCE_CHUNK_IDS_FIELD: ["text-5"]}
    chunk.update(extra)
    return chunk


def _text_payload(blocks=None, **extra):
    payload = {"page_num_int": [5], "position_int": [_BLOCK],
               "content_with_weight": "Since for the latitude of Bagdad, the division method could be the Eutokios method."}
    if blocks is not None:
        payload["source_blocks_json"] = json.dumps(blocks)
    payload.update(extra)
    return payload


def _specs(chunks, payloads, frames, max_images=2):
    return dialog_service._build_prompt_image_specs(
        chunks, max_images=max_images, prefer_source_chunk_crops=True, source_chunk_payloads=payloads,
        query_terms={"bagdad", "division"}, page_frames=frames,
    )


_PAGE = {"kind": "page", "image_id": "page-5", "page_num": 5}


# Rows 9 and 10: a structural block and a source-text chunk, on an autocropped page: minus the crop origin, × 2, +24 px.
@pytest.mark.parametrize("payload", [
    pytest.param(_text_payload(), id="source-text"),
    pytest.param(_text_payload(blocks=[{"id": "b", "layout": "table", "text": "Bagdad division table",
                                        "positions": [_BLOCK]}], position_int=[[5, 50, 450, 40, 760]]),
                 id="structural-block"),
])
def test_a_framed_page_crop_is_mapped_into_the_stored_pixels(payload):
    frames = {"page-5": _frame("page-5", crop=[100, 300, 1100, 1500])}
    assert _specs([_page_chunk()], {"text-5": payload}, frames) == [
        _PAGE,
        {"kind": "page-crop", "image_id": "page-5", "page_num": 5, "bbox": (76, 76, 524, 364), "frame_image_id": "page-5"},
    ]


# Rows 11, 16 and 21: no frame (an image file, a page before backfill), or a frame of another image (the chunk's
# display image is the page context here): the page goes alone, never a point box cut from it.
@pytest.mark.parametrize("chunk, frames", [
    pytest.param(_page_chunk(), {}, id="no-frame"),
    pytest.param(_page_chunk(), {"page-5": _frame("page-6")}, id="frame-of-another-image"),
    pytest.param(_page_chunk(display_image_id="display-5"), {"page-5": _frame("page-5")}, id="display-image"),
])
def test_without_a_frame_for_the_exact_image_the_page_goes_alone(chunk, frames):
    specs = _specs([chunk], {"text-5": _text_payload()}, frames)
    assert [spec["kind"] for spec in specs] == ["page"]
    assert not any("bbox" in spec for spec in specs)


def _region_chunk(region_id="parent::fig::72", **extra):
    chunk = {"page_num": 72, "image_id": "region-72", "vision_scope": "region",
             VISION_REGION_CHUNK_ID_FIELD: region_id, "position_int": [[72, 100, 300, 200, 320]],
             dialog_service.VISION_SOURCE_CHUNK_IDS_FIELD: ["text-72"]}
    chunk.update(extra)
    return chunk


_REGION_PAYLOADS = {"text-72": {"img_id": "page-72", "page_num_int": [72], "position_int": [[72, 100, 320, 200, 360]],
                                "content_with_weight": "The point treats nausea by settling Stomach Qi downward."}}
_PAGE_72 = {"kind": "page", "image_id": "page-72", "page_num": 72}


# Row 12: the region branch's stored crop carries its mapped place on the page (the glue's input), or none.
@pytest.mark.parametrize("frames, expected_stored", [
    pytest.param({"page-72": _frame("page-72")},
                 {"kind": "stored", "image_id": "region-72", "page_num": 72, "bbox": (176, 376, 624, 664),
                  "frame_image_id": "page-72"}, id="framed"),
    pytest.param({}, {"kind": "stored", "image_id": "region-72", "page_num": 72}, id="unframed"),
])
def test_the_region_branch_maps_the_stored_crop_place(frames, expected_stored):
    chunk = _region_chunk(**{VISION_CROP_VERSION_FIELD: 1})
    assert _specs([chunk], _REGION_PAYLOADS, frames) == [_PAGE_72, expected_stored]


# Row 12 (larger structural crop): both boxes are compared in the same mapped pixels.
def test_the_larger_structural_crop_wins_in_mapped_pixels():
    payloads = {"text-72": dict(_REGION_PAYLOADS["text-72"], source_blocks_json=json.dumps(
        [{"id": "t", "layout": "table", "text": "Stomach Qi table", "positions": [[72, 80, 400, 180, 520]]}]))}
    chunk = _region_chunk(**{VISION_CROP_VERSION_FIELD: 1})
    assert _specs([chunk], payloads, {"page-72": _frame("page-72")}) == [
        _PAGE_72,
        {"kind": "page-crop", "image_id": "page-72", "page_num": 72, "bbox": (136, 336, 824, 1064),
         "frame_image_id": "page-72"},
    ]


# Rows 23 and 24: a structural child cut before the fix is never sent (the page goes, whatever the budget); a
# parser-made region crop (plain id) is a correct image and is still sent.
@pytest.mark.parametrize("max_images", [1, 2])
def test_an_unmarked_structural_child_sends_only_the_page(max_images):
    for frames in ({}, {"page-72": _frame("page-72")}):
        assert _specs([_region_chunk()], _REGION_PAYLOADS, frames, max_images=max_images) == [_PAGE_72]


def test_a_parser_region_crop_is_still_sent_without_a_frame():
    chunk = _region_chunk(region_id="a1b2c3d4e5f60718")
    assert _specs([chunk], _REGION_PAYLOADS, {}) == [_PAGE_72, {"kind": "stored", "image_id": "region-72", "page_num": 72}]


@pytest.mark.parametrize("region_id, marker, unmarked", [
    ("parent::fig::72", None, True),
    ("parent::fig::72", 1, False),
    ("a1b2c3d4e5f60718", None, False),
    ("parent::fig::x", None, False),
    ("", None, False),
])
def test_the_unmarked_structural_crop_predicate(region_id, marker, unmarked):
    chunk = {VISION_REGION_CHUNK_ID_FIELD: region_id, VISION_CROP_VERSION_FIELD: marker}
    assert vision_pipeline._is_unmarked_structural_crop(chunk) is unmarked


# Row 13: a payload's grounded box (stored pixels) is never mixed into its point positions.
def test_positions_never_absorb_a_grounded_box():
    payload = {"position_int": [_BLOCK], "grounded_bbox": [0, 0, 900, 900]}
    assert vision_pipeline._source_chunk_positions_for_page(payload, 5) == [tuple(_BLOCK)]


# Rows 14 and 25: the grounded crop (invariant 207) is in stored pixels already: unchanged with or without a frame.
@pytest.mark.parametrize("frames", [{}, {"page-5": _frame("page-5", crop=[100, 300, 1100, 1500])}])
def test_the_grounded_crop_needs_no_mapping(frames):
    chunk = _page_chunk(grounded_bbox=[40, 0, 260, 120], grounded_image_id="page-5")
    assert _specs([chunk], {"text-5": _text_payload()}, frames) == [
        _PAGE, {"kind": "page-crop", "image_id": "page-5", "page_num": 5, "bbox": (40, 0, 260, 120), "grounded": True},
    ]


# The frame fetch: one batched read of the canonical page points, ownership checked, bound to the stored image.
async def test_fetch_page_frames_binds_owned_frames_to_their_images(monkeypatch):
    def point_id(doc, page):
        import xxhash
        return xxhash.xxh64(f"vision::{doc}::{page}".encode()).hexdigest()

    owned = point_id("doc-a", 5)
    payloads = {
        owned: {"kb_id": "kb-a", "doc_id": "doc-a", "img_id": f"kb-a-{owned}",
                VISION_FRAME_FIELD: _frame(f"kb-a-{owned}")},
        point_id("doc-a", 6): {"kb_id": "kb-other", "doc_id": "doc-a", "img_id": "kb-other-x",
                               VISION_FRAME_FIELD: _frame("kb-other-x")},
        point_id("doc-a", 7): {"kb_id": "kb-a", "doc_id": "doc-a", "img_id": "kb-a-7",
                               VISION_FRAME_FIELD: _frame("kb-a-stale")},
    }
    calls = []

    def get_points_payloads(ids, collections):
        calls.append((sorted(ids), collections))
        return {pid: payloads[pid] for pid in ids if pid in payloads}

    retriever = types.SimpleNamespace(
        dataStore=types.SimpleNamespace(get_points_payloads=get_points_payloads),
        _vision_collection_names=lambda tenants, kbs: ["vision_t_kb-a"],
    )
    monkeypatch.setattr(vision_pipeline.settings, "retriever", retriever, raising=False)

    async def direct(fn, *args, **kwargs):
        return fn(*args, **kwargs)

    monkeypatch.setattr(vision_pipeline, "thread_pool_exec", direct)
    chunks = [{"doc_id": "doc-a", "kb_id": "kb-a", "page_num": page, "image_id": f"img-{page}", "vision_scope": "page"}
              for page in (5, 6, 7)]
    frames = await vision_pipeline._fetch_page_frames(chunks, {}, tenant_ids=["t"], kb_ids=["kb-a"])
    assert frames == {f"kb-a-{owned}": _frame(f"kb-a-{owned}")}  # cross-kb point and stale frame dropped
    assert len(calls) == 1 and len(calls[0][0]) == 3
    assert await vision_pipeline._fetch_page_frames(chunks, {}, tenant_ids=[], kb_ids=["kb-a"]) == {}
