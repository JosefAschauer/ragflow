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
"""Invariant 207 (RC-32): wherever a ranked chunk takes a page candidate's ``grounded_bbox`` it also takes
``grounded_image_id``, and a changed image clears both (RC-28 design §15, shape-table row 9)."""

from rag.nlp.search import Dealer

_BOX = [10, 20, 110, 220]


def _dealer():
    return Dealer.__new__(Dealer)


def _page_payload(**extra):
    payload = {"doc_id": "d", "kb_id": "kb", "img_id": "kb-page", "page_num_int": [3], "vision_scope_kwd": "page",
               "content_with_weight": "page text", "grounded_bbox": list(_BOX), "grounded_image_id": "kb-page"}
    payload.update(extra)
    return payload


def _ranked(**extra):
    ranked = {"chunk_id": "c", "image_id": "kb-older", "content_with_weight": "older", "content_ltks": "",
              "grounded_bbox": [1, 2, 3, 4], "grounded_image_id": "kb-older"}
    ranked.update(extra)
    return ranked


def test_apply_vision_payload_takes_the_box_with_its_image():
    merged = _dealer()._apply_vision_payload(_ranked(), _page_payload())
    assert merged["image_id"] == "kb-page"
    assert merged["grounded_bbox"] == _BOX and merged["grounded_image_id"] == "kb-page"


def test_a_changed_image_without_a_box_clears_both():
    payload = _page_payload()
    del payload["grounded_bbox"], payload["grounded_image_id"]
    merged = _dealer()._apply_vision_payload(_ranked(), payload)
    assert merged["image_id"] == "kb-page"
    assert merged["grounded_bbox"] == [] and merged["grounded_image_id"] == ""


def test_hydration_from_a_source_text_chunk_carries_the_image_id():
    text_chunk = {"content_with_weight": "source text", "doc_id": "d", "kb_id": "kb", "img_id": "kb-textcrop",
                  "position_int": [], "page_num_int": [3]}
    candidate = {"id": "p", "source": "vision", "payload": _page_payload(source_chunk_ids_kwd=["t1"])}
    ranked = _dealer()._hydrate_non_text_candidate(candidate, {"t1": text_chunk})
    assert ranked["grounded_bbox"] == _BOX and ranked["grounded_image_id"] == "kb-page"


def test_hydration_of_a_bare_page_point_carries_the_image_id():
    candidate = {"id": "p", "source": "vision", "payload": _page_payload()}
    ranked = _dealer()._hydrate_non_text_candidate(candidate, {})
    assert ranked["image_id"] == "kb-page"
    assert ranked["grounded_bbox"] == _BOX and ranked["grounded_image_id"] == "kb-page"
