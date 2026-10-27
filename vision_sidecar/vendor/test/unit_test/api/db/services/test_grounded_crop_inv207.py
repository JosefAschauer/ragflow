#
#  Copyright 2026 The InfiniFlow Authors. All Rights Reserved.
#
#  Licensed under the Apache License, Version 2.0 (the "License");
#  you may not use this file except in compliance with the License.
#  You may obtain a copy of the License at
#
#      http://www.apache.org/licenses/LICENSE-2.0
#
#  Unless required by applicable law or agreed to in writing, software
#  distributed under the License is distributed on an "AS IS" BASIS,
#  WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
#  See the License for the specific language governing permissions and
#  limitations under the License.
#
"""Invariant 207 (RC-32): a page candidate's patch-grounded box reaches the answer model as a crop of the page
image it was measured on, after that page (RC-28 design §15). One pin per row of the §15 shape table."""

import copy
import json

import pytest

from api.db.services import dialog_service, vision_pipeline

_BOX = [40, 0, 260, 120]
# The block (100, 200, 300, 320) in points on a 2 px/pt page frame, plus the 24 px margin (invariant 208).
_TEXT_CROP = {"kind": "page-crop", "image_id": "page-5", "page_num": 5, "bbox": (176, 376, 624, 664),
              "frame_image_id": "page-5"}


def _page_frame(image_id: str) -> dict:
    return {"v": 1, "image_id": image_id, "scale": 2.0, "render": [1224, 1584], "rotate": 0, "crop": None, "pad": [0, 0]}


def _page_chunk(page=5, image_id=None, **extra):
    chunk = {
        "page_num": page,
        "image_id": image_id or f"page-{page}",
        "vision_scope": "page",
        dialog_service.VISION_SOURCE_CHUNK_IDS_FIELD: [f"chunk-{page}"],
    }
    chunk.update(extra)
    return chunk


def _grounded(chunk, box=None, image_id=None):
    out = dict(chunk)
    out["grounded_bbox"] = list(_BOX if box is None else box)
    out["grounded_image_id"] = image_id if image_id is not None else chunk["image_id"]
    return out


def _payload(page=5, pages=None):
    pages = pages or [page]
    return {
        "page_num_int": pages,
        "position_int": [[p, 50, 450, 40, 760] for p in pages],
        "content_with_weight": "Broad page OCR context that is not the best local match.",
        "source_blocks_json": json.dumps(
            [
                {
                    "id": f"block-{page}",
                    "text": "Since for the latitude of Bagdad, the division method could be the Eutokios method.",
                    "layout": "text",
                    "positions": [[page, 100, 300, 200, 320]],
                }
            ]
        ),
    }


def _specs(chunks, payloads, max_images=2, prefer=True):
    return dialog_service._build_prompt_image_specs(
        chunks,
        max_images=max_images,
        prefer_source_chunk_crops=prefer,
        source_chunk_payloads=payloads,
        query_terms={"bagdad", "division"},
        page_frames={f"page-{page}": _page_frame(f"page-{page}") for page in range(1, 100)},
    )


def _grounded_crop(page=5, box=None):
    return {"kind": "page-crop", "image_id": f"page-{page}", "page_num": page,
            "bbox": tuple(_BOX if box is None else box), "grounded": True}


# Row 1: own page, valid box measured on the page image: the grounded crop wins over the source-text crop.
def test_a_grounded_page_sends_the_page_then_the_grounded_crop():
    specs = _specs([_grounded(_page_chunk())], {"chunk-5": _payload()})
    assert specs == [{"kind": "page", "image_id": "page-5", "page_num": 5}, _grounded_crop()]


# Rows 2, 4, 5: no binding, another image, a malformed box or no box at all leave today's specs untouched.
@pytest.mark.parametrize(
    "chunk",
    [
        pytest.param(_page_chunk(grounded_bbox=list(_BOX)), id="no-grounded-image-id"),
        pytest.param(_grounded(_page_chunk(), image_id="other-image"), id="box-of-another-image"),
        pytest.param(_grounded(_page_chunk(display_image_id="display-5"), image_id="page-5"), id="display-image-wins"),
        pytest.param(_grounded(_page_chunk(), box=[1, 2, 3]), id="three-values"),
        pytest.param(_grounded(_page_chunk(), box=["a", 0, 10, 10]), id="non-numeric"),
        pytest.param(_grounded(_page_chunk(), box=[10, 10, 10, 50]), id="zero-width"),
        pytest.param(_grounded(_page_chunk(), box=[10, 50, 40, 20]), id="negative-height"),
    ],
)
def test_an_unbound_or_malformed_box_leaves_todays_crop(chunk):
    plain = {k: v for k, v in chunk.items() if k not in {"grounded_bbox", "grounded_image_id"}}
    assert _specs([chunk], {"chunk-5": _payload()}) == _specs([plain], {"chunk-5": _payload()})
    assert not any(spec.get("grounded") for spec in _specs([chunk], {"chunk-5": _payload()}))


def test_without_grounding_the_specs_are_todays():
    assert _specs([_page_chunk()], {"chunk-5": _payload()}) == [
        {"kind": "page", "image_id": "page-5", "page_num": 5}, _TEXT_CROP,
    ]


# Row 3: the box belongs to the prompt page; a continuation page keeps today's specs.
def test_a_continuation_page_keeps_todays_specs():
    payloads = {"chunk-5": {
        "img_id": ["page-5", "page-6"],
        "page_num_int": [5, 6],
        "position_int": [[5, 100, 300, 200, 320], [6, 100, 300, 200, 320]],
        "content_with_weight": "The matched division passage starts on page 5 and continues onto page 6.",
    }}
    plain = _specs([_page_chunk()], payloads, max_images=6)
    grounded = _specs([_grounded(_page_chunk())], payloads, max_images=6)
    assert [s for s in grounded if s.get("page_num") == 6] == [s for s in plain if s.get("page_num") == 6]
    assert [s for s in plain if s.get("page_num") == 6], "the fixture must reach a continuation page"
    assert [s for s in grounded if s.get("grounded")] == [_grounded_crop()]


# Row 6: a region chunk keeps the region path: its stored crop, never a grounded page crop. (Regions are never
# grounded, invariant 206; the older merge of a box into source positions is design §12's, not pinned here.)
def test_a_region_chunk_keeps_the_region_path():
    region = {"page_num": 72, "image_id": "region-72", "vision_scope": "region",
              dialog_service.VISION_SOURCE_CHUNK_IDS_FIELD: ["text-72"]}
    payloads = {"text-72": {"img_id": "page-72", "page_num_int": 72, "position_int": [[72, 100, 320, 200, 360]],
                            "content_with_weight": "The point treats nausea by settling Stomach Qi downward."}}
    with_box = dict(region, grounded_bbox=list(_BOX), grounded_image_id="page-72")
    specs = _specs([with_box], payloads)
    assert [(s["kind"], s["image_id"]) for s in specs] == [("page", "page-72"), ("stored", "region-72")]
    assert not any(spec.get("grounded") for spec in specs)


# Row 7: without source-chunk crops a page sends only itself.
def test_without_crops_a_grounded_page_sends_only_the_page():
    specs = _specs([_grounded(_page_chunk())], {"chunk-5": _payload()}, prefer=False)
    assert specs == _specs([_page_chunk()], {"chunk-5": _payload()}, prefer=False)
    assert not any(spec.get("grounded") for spec in specs)


# Row 8: a grounded crop is never glued to a source-text crop (different frames, design §12).
def test_a_grounded_crop_is_never_glued():
    header = {"kind": "page-crop", "image_id": "page-5", "page_num": 5, "doc_id": "d", "bbox": (100, 100, 500, 120),
              "frame_image_id": "page-5"}
    body = {"kind": "page-crop", "image_id": "page-5", "page_num": 5, "doc_id": "d", "bbox": (100, 124, 500, 420),
            "frame_image_id": "page-5"}
    glued = vision_pipeline._glue_adjacent_region_crop_specs([copy.deepcopy(header), copy.deepcopy(body)])
    assert glued != [header, body], "the control pair must glue"
    grounded_header = dict(header, grounded=True)
    out = vision_pipeline._glue_adjacent_region_crop_specs([copy.deepcopy(grounded_header), copy.deepcopy(body)])
    assert out == [grounded_header, body]


# Row 10: with one slot the page wins; the crop never takes the page's place.
def test_with_one_slot_the_page_wins():
    assert _specs([_grounded(_page_chunk())], {"chunk-5": _payload()}, max_images=1) == [
        {"kind": "page", "image_id": "page-5", "page_num": 5},
    ]


# Row 11: competing chunks: the first page and its crop, then the next page.
def test_two_grounded_pages_share_three_slots_page_first():
    chunks = [_grounded(_page_chunk(5)), _grounded(_page_chunk(6))]
    specs = _specs(chunks, {"chunk-5": _payload(5), "chunk-6": _payload(6)}, max_images=3)
    assert [(s["kind"], s["page_num"]) for s in specs] == [("page", 5), ("page-crop", 5), ("page", 6)]
    assert specs[1] == _grounded_crop(5)


# Row 12: the same page reached twice keeps one page spec and one crop.
def test_the_same_grounded_page_twice_is_deduplicated():
    chunk = _grounded(_page_chunk())
    specs = _specs([chunk, dict(chunk)], {"chunk-5": _payload()}, max_images=6)
    assert specs == [{"kind": "page", "image_id": "page-5", "page_num": 5}, _grounded_crop()]


# Row 12b (review r2): a grounded crop identical to an earlier source-text crop marks the kept twin, so the glue
# pass (row 8) still skips it.
def test_a_grounded_twin_of_a_text_crop_marks_the_kept_crop():
    text_box = list(_TEXT_CROP["bbox"])
    chunks = [_page_chunk(), _grounded(_page_chunk(), box=text_box)]
    specs = _specs(chunks, {"chunk-5": _payload()}, max_images=6)
    assert specs == [{"kind": "page", "image_id": "page-5", "page_num": 5}, dict(_TEXT_CROP, grounded=True)]


def test_the_persisted_spec_drops_the_runtime_marker():
    from api.db.services.reference_payload import sanitize_prompt_image_specs_for_persistence

    persisted = sanitize_prompt_image_specs_for_persistence([_grounded_crop()])
    assert len(persisted) == 1 and "grounded" not in persisted[0]
    assert persisted[0]["kind"] == "page-crop" and list(persisted[0]["bbox"]) == _BOX
