import math

import pytest

from api.db.services.vision_pipeline import (
    _bboxes_are_adjacent_table_fragments,
    _bound_grounding_gen_conf,
    _glue_adjacent_region_crop_specs,
)
from rag.utils.vision_rag import (
    VISION_GROUNDING_MAX_COMPLETION_TOKENS_DEFAULT,
    vision_grounding_max_completion_tokens,
    vision_grounding_request_timeout_seconds,
)


def test_grounding_completion_cap_is_the_operator_value():
    """No hidden backend max: the caller supplies the chat-setting value."""
    conf = _bound_grounding_gen_conf({"temperature": 0.0}, max_completion_tokens=2048)
    assert conf["max_completion_tokens"] == 2048
    assert conf["max_tokens"] == 2048


def test_grounding_completion_zero_means_unlimited():
    conf = _bound_grounding_gen_conf(
        {"temperature": 0.0, "max_tokens": 999},
        max_completion_tokens=0,
    )
    assert "max_completion_tokens" not in conf
    assert "max_tokens" not in conf


def test_missing_setting_uses_the_documented_gui_default():
    assert vision_grounding_max_completion_tokens({}) == VISION_GROUNDING_MAX_COMPLETION_TOKENS_DEFAULT
    assert vision_grounding_max_completion_tokens({"vision_grounding_max_completion_tokens": 0}) == 0
    assert vision_grounding_max_completion_tokens({"vision_grounding_max_completion_tokens": 512}) == 512


_MISSING = object()


@pytest.mark.parametrize(
    "value, expected",
    [
        (_MISSING, 600.0),
        (0, None),
        (-5, None),
        ("120", 120.0),
        (120, 120.0),
        (True, 600.0),
        ("abc", 600.0),
        (math.nan, 600.0),
        (math.inf, 600.0),
        (-math.inf, 600.0),
    ],
    ids=["missing", "zero", "negative", "numeric_string", "number", "bool", "non_numeric", "nan", "inf", "minus_inf"],
)
def test_grounding_request_timeout_setting(value, expected):
    """Grounding timeout design (w2a/paid/grounding_timeout_design.md): default 600 s; 0 or
    negative = no bound (None), as 0 = no cap for the completion-token sibling."""
    setting = {} if value is _MISSING else {"vision_grounding_request_timeout_seconds": value}
    assert vision_grounding_request_timeout_seconds(setting) == expected


def test_header_row_and_table_body_crops_are_adjacent():
    header = (10, 20, 400, 48)
    body = (10, 50, 400, 140)
    assert _bboxes_are_adjacent_table_fragments(header, body)
    distant = (10, 300, 400, 380)
    assert not _bboxes_are_adjacent_table_fragments(header, distant)


def test_glue_merges_same_page_header_and_body_into_one_page_crop():
    specs = [
        {"kind": "page", "image_id": "page-1110", "page_num": 1110, "doc_id": "doc-a", "chunk_index": 0},
        {
            "kind": "stored",
            "image_id": "header-crop",
            "page_num": 1110,
            "doc_id": "doc-a",
            "chunk_index": 0,
            "bbox": (10, 20, 400, 48),
            "frame_image_id": "page-1110",
        },
        {
            "kind": "stored",
            "image_id": "body-crop",
            "page_num": 1110,
            "doc_id": "doc-a",
            "chunk_index": 1,
            "bbox": (10, 50, 400, 140),
            "frame_image_id": "page-1110",
        },
    ]
    glued = _glue_adjacent_region_crop_specs(specs)
    crops = [s for s in glued if s.get("kind") in {"stored", "page-crop"}]
    assert len(crops) == 1
    assert crops[0]["kind"] == "page-crop"
    assert crops[0]["image_id"] == "page-1110"
    assert crops[0]["bbox"] == (10, 20, 400, 140)


def test_glue_needs_both_boxes_in_one_page_image_frame():
    """Invariant 208: boxes mapped into different images (or into none) are not comparable, so never unioned."""
    header = {"kind": "stored", "image_id": "header-crop", "page_num": 1110, "doc_id": "doc-a", "bbox": (10, 20, 400, 48)}
    body = {"kind": "stored", "image_id": "body-crop", "page_num": 1110, "doc_id": "doc-a", "bbox": (10, 50, 400, 140)}
    for header_frame, body_frame in (("page-1110", "display-1110"), ("page-1110", None), (None, None)):
        specs = [dict(header, frame_image_id=header_frame), dict(body, frame_image_id=body_frame)]
        assert _glue_adjacent_region_crop_specs(specs) == specs


def test_glue_leaves_unrelated_pages_alone():
    specs = [
        {"kind": "page-crop", "image_id": "p1", "page_num": 1, "doc_id": "doc-a", "bbox": (0, 0, 100, 40),
         "frame_image_id": "p1"},
        {"kind": "page-crop", "image_id": "p2", "page_num": 2, "doc_id": "doc-a", "bbox": (0, 42, 100, 120),
         "frame_image_id": "p2"},
    ]
    assert _glue_adjacent_region_crop_specs(specs) == specs


def test_glue_does_not_merge_two_already_complete_tables():
    """A correctly indexed table is a tall crop; two neighbors stay two regions."""
    specs = [
        {"kind": "page", "image_id": "page-1", "page_num": 1, "doc_id": "doc-a"},
        {
            "kind": "page-crop",
            "image_id": "page-1",
            "page_num": 1,
            "doc_id": "doc-a",
            "chunk_index": 0,
            "bbox": (10, 20, 400, 220),
            "frame_image_id": "page-1",
        },
        {
            "kind": "page-crop",
            "image_id": "page-1",
            "page_num": 1,
            "doc_id": "doc-a",
            "chunk_index": 1,
            "bbox": (10, 230, 400, 430),
            "frame_image_id": "page-1",
        },
    ]
    glued = _glue_adjacent_region_crop_specs(specs)
    crops = [s for s in glued if s.get("kind") in {"stored", "page-crop"}]
    assert len(crops) == 2


def test_glue_does_not_merge_two_short_already_complete_tables():
    """1–2 row herb tables are both ~80px; they must stay two regions."""
    specs = [
        {"kind": "page", "image_id": "page-1", "page_num": 1, "doc_id": "doc-a"},
        {
            "kind": "page-crop",
            "image_id": "page-1",
            "page_num": 1,
            "doc_id": "doc-a",
            "bbox": (10, 20, 400, 100),
            "frame_image_id": "page-1",
        },
        {
            "kind": "page-crop",
            "image_id": "page-1",
            "page_num": 1,
            "doc_id": "doc-a",
            "bbox": (10, 108, 400, 188),
            "frame_image_id": "page-1",
        },
    ]
    glued = _glue_adjacent_region_crop_specs(specs)
    crops = [s for s in glued if s.get("kind") in {"stored", "page-crop"}]
    assert len(crops) == 2
