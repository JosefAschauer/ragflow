"""Invariant 208, search side: the correct-cut marker reaches the spec builder, and snapping (behind
``vision_patch_snap``, off by default) uses parser regions mapped through the page's frame.

Shape table: RC-28 design §16.6 rows 15 and 18c.
"""

import asyncio
import json
from types import SimpleNamespace

import numpy as np

from rag.nlp.search import Dealer
from rag.utils.patch_grounding import PatchLayout
from rag.utils.vision_frame import VISION_CROP_VERSION_FIELD, VISION_FRAME_FIELD
from rag.utils.vision_rag import VISION_SOURCE_CHUNK_IDS_FIELD, vision_patch_snap

_ROWS = _COLS = 4
_HOT = [(2, 2), (2, 3), (3, 2), (3, 3)]  # bottom-right quarter of a 400 x 400 page: box (184, 184, 400, 400)
_FRAME = {"v": 1, "image_id": "kb1-page", "scale": 2.0, "render": [400, 400], "rotate": 0, "crop": None, "pad": [0, 0]}


def _page_mv():
    hot, cold = np.eye(8, dtype=np.float32)[0], np.eye(8, dtype=np.float32)[1]
    patches = np.tile(cold, (_ROWS * _COLS, 1))
    for r, c in _HOT:
        patches[r * _COLS + c] = hot
    return np.vstack([np.tile(cold, (4, 1)), patches, np.tile(cold, (7, 1))]), hot[None, :]


def _layout(width, height, num_tokens):
    return PatchLayout(4, _ROWS, _COLS) if num_tokens == 4 + _ROWS * _COLS + 7 else None


def _page(frame=_FRAME):
    payload = {"kb_id": "kb1", "doc_id": "docA", "page_num_int": [1], "vision_scope_kwd": "page", "img_id": "kb1-page",
               "image_width": 400, "image_height": 400, VISION_SOURCE_CHUNK_IDS_FIELD: ["text-1"]}
    if frame is not None:
        payload[VISION_FRAME_FIELD] = frame
    return {"id": "page", "payload": payload}


def _ground(page, parser_config, text_chunks):
    doc_mv, query = _page_mv()
    searches = []
    dealer = Dealer.__new__(Dealer)
    dealer._vision_collection_names = lambda tenant_ids, kb_ids: ["vision"]

    def search(fields, *args, **kwargs):
        searches.append(args[1]["id"])
        return text_chunks

    dealer.dataStore = SimpleNamespace(
        retrieve_vision_vectors=lambda ids, index: {pid: {"vision_late": doc_mv} for pid in ids},
        search=search,
        get_fields=lambda res, fields: res,
    )
    out = asyncio.run(dealer._ground_page_candidates([page], query, ["t"], ["kb1"], parser_config=parser_config,
                                                     patch_layout=_layout))
    return out[0]["payload"].get("grounded_bbox"), searches


# A parser block in points whose mapped box (190, 190, 400, 400) overlaps the patch box (184, 184, 400, 400).
_TEXT = {"text-1": {"position_int": [[1, 10, 60, 10, 30]],
                    "source_blocks_json": json.dumps([{"id": "t", "layout": "table", "positions": [[1, 95, 200, 95, 200]]},
                                                      {"id": "p", "layout": "text", "positions": [[2, 95, 200, 95, 200]]}])}}


# Row 15: knob off (the default): the patch box, and no region read at all.
def test_snapping_is_off_by_default():
    assert vision_patch_snap(None) is False and vision_patch_snap({"vision_patch_snap": "yes"}) is False
    from api.utils.validation_utils import ParserConfig
    assert ParserConfig.model_fields["vision_patch_snap"].default is False
    assert _ground(_page(), {}, _TEXT) == ([184, 184, 400, 400], [])


# Row 15: knob on: the box snaps to the page's own parser block, mapped through the frame (the block on page 2 of
# the same chunk is not a region of this page).
def test_snapping_on_uses_the_mapped_parser_region():
    assert _ground(_page(), {"vision_patch_snap": True}, _TEXT) == ([190, 190, 400, 400], [["text-1"]])


# Row 15: knob on, but the page has no frame (or one of another image): never snapped, no region read.
def test_snapping_needs_the_pages_own_frame():
    for frame in (None, dict(_FRAME, image_id="kb1-display")):
        assert _ground(_page(frame), {"vision_patch_snap": True}, _TEXT) == ([184, 184, 400, 400], [])


# Row 15: without source blocks the chunk's own positions are its region.
def test_snapping_falls_back_to_the_chunk_positions():
    text = {"text-1": {"position_int": [[1, 95, 200, 95, 200]]}}
    assert _ground(_page(), {"vision_patch_snap": True}, text)[0] == [190, 190, 400, 400]


# Row 18c: search selects the frame and the marker, copies the marker with its crop and clears it when the image
# changes.
def test_the_correct_cut_marker_travels_with_its_crop():
    assert {VISION_FRAME_FIELD, VISION_CROP_VERSION_FIELD} <= set(Dealer._vision_fields())
    dealer = Dealer.__new__(Dealer)
    ranked = {"chunk_id": "c", "image_id": "kb1-old-crop", VISION_CROP_VERSION_FIELD: 1}
    marked = dealer._apply_vision_payload(ranked, {"img_id": "kb1-new-crop", "content_with_weight": "x",
                                                   VISION_CROP_VERSION_FIELD: 1})
    assert marked[VISION_CROP_VERSION_FIELD] == 1
    unmarked = dealer._apply_vision_payload(ranked, {"img_id": "kb1-older-crop", "content_with_weight": "x"})
    assert not unmarked.get(VISION_CROP_VERSION_FIELD)
