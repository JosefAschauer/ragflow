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
"""Invariant 206 (RC-28): a page candidate is grounded only with the vision model's exact patch layout. Snapping to
parser regions is invariant 208's, behind a default-off knob (design §16.5)."""

import asyncio
from types import SimpleNamespace

import numpy as np

from rag.nlp.search import Dealer
from rag.utils.patch_grounding import PatchLayout

_ROWS = _COLS = 4
_HOT = [(2, 2), (2, 3), (3, 2), (3, 3)]  # bottom-right quarter of a 400x400 page


def _page_mv():
    hot, cold = np.eye(8, dtype=np.float32)[0], np.eye(8, dtype=np.float32)[1]
    patches = np.tile(cold, (_ROWS * _COLS, 1))
    for r, c in _HOT:
        patches[r * _COLS + c] = hot
    return np.vstack([np.tile(cold, (4, 1)), patches, np.tile(cold, (7, 1))]), hot[None, :]


def _dealer(doc_mv, reads):
    dealer = Dealer.__new__(Dealer)
    dealer._vision_collection_names = lambda tenant_ids, kb_ids: ["vision"]

    def retrieve(point_ids, index_name):
        reads.append(list(point_ids))
        return {pid: {"vision_late": doc_mv} for pid in point_ids}

    dealer.dataStore = SimpleNamespace(retrieve_vision_vectors=retrieve)
    return dealer


def _page(doc="docA", kb="kb1"):
    return {"id": "page", "payload": {"kb_id": kb, "doc_id": doc, "page_num_int": [1], "vision_scope_kwd": "page",
                                       "image_width": 400, "image_height": 400}}


def _region(pid, doc, box, kb="kb1"):
    left, top, right, bottom = box
    return {"id": pid, "payload": {"kb_id": kb, "doc_id": doc, "page_num_int": [1], "vision_scope_kwd": "region",
                                    "position_int": [[1, left, right, top, bottom]], "image_width": 400, "image_height": 400}}


def _layout(width, height, num_tokens):
    return PatchLayout(4, _ROWS, _COLS) if num_tokens == 4 + _ROWS * _COLS + 7 else None


def _ground(candidates, patch_layout):
    doc_mv, query = _page_mv()
    reads = []
    out = asyncio.run(_dealer(doc_mv, reads)._ground_page_candidates(candidates, query, ["t"], ["kb1"], patch_layout=patch_layout))
    return out, reads


def test_a_page_with_its_layout_is_grounded_on_its_hot_patches():
    out, _ = _ground([_page()], _layout)
    assert out[0]["payload"]["grounded_bbox"] == [184, 184, 400, 400]


def test_the_box_names_the_image_it_was_measured_on():
    """Invariant 207: the crop consumer cuts the box only from this image (RC-28 design §15)."""
    page = _page()
    page["payload"]["img_id"] = "kb1-pageimage"
    out, _ = _ground([page], _layout)
    assert out[0]["payload"]["grounded_image_id"] == "kb1-pageimage"


def test_parser_regions_never_replace_the_patch_box():
    """Candidate regions never snap the box. Invariant 208 snaps only to the page's own parser blocks, mapped through
    its frame, and only with ``vision_patch_snap`` on (off by default; test_vision_frame_search_inv208.py)."""
    own_region = _region("r_a", "docA", (190, 190, 400, 400))
    other_doc_region = _region("r_b", "docB", (190, 190, 400, 400))
    out, _ = _ground([_page(), own_region, other_doc_region], _layout)
    page = next(c for c in out if c["id"] == "page")
    assert page["payload"]["grounded_bbox"] == [184, 184, 400, 400]


def test_the_default_percentile_is_the_measured_90():
    from api.utils.validation_utils import ParserConfig
    from rag.utils.vision_rag import vision_patch_percentile

    assert vision_patch_percentile(None) == 90 and vision_patch_percentile({}) == 90
    assert vision_patch_percentile({"vision_patch_percentile": 75}) == 75
    assert ParserConfig.model_fields["vision_patch_percentile"].default == 90


def test_no_layout_means_no_box_and_no_guess():
    out, _ = _ground([_page()], lambda *_: None)
    assert "grounded_bbox" not in out[0]["payload"]


def test_a_model_without_a_layout_skips_the_vector_read():
    out, reads = _ground([_page()], None)
    assert "grounded_bbox" not in out[0]["payload"] and reads == []


def test_a_region_candidate_is_never_grounded():
    region = _region("r_a", "docA", (0, 0, 100, 100))
    out, reads = _ground([region], _layout)
    assert "grounded_bbox" not in out[0]["payload"] and reads == []
