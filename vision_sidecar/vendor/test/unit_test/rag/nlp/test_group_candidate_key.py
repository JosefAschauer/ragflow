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
"""Slice 5c-1: search-side prep for tier1 GROUP points (RFC §5). A GROUP is keyed
by artifact_group_id, not page — else two page-less GROUPs collide on page 0. Inert
until §5c-2 mints GROUP points."""

from rag.nlp.search import Dealer


def _group(doc_id="d1", gid="g1"):
    return {"doc_id": doc_id, "vision_scope_kwd": "group", "artifact_group_id": gid}


def test_group_candidate_key_is_group_scoped_not_page_zero():
    assert Dealer._candidate_key(_group("d1", "g1")) == "d1::group::g1"


def test_two_page_less_groups_get_distinct_keys():
    # Both GROUPs have no page_num_int → both would fall to "d1::0" without the
    # group branch, collapsing two distinct artifacts into one candidate.
    k1 = Dealer._candidate_key(_group("d1", "g1"))
    k2 = Dealer._candidate_key(_group("d1", "g2"))
    assert k1 != k2
    assert k1 == "d1::group::g1" and k2 == "d1::group::g2"


def test_group_without_id_falls_back_to_chunk_id():
    payload = {"doc_id": "d1", "vision_scope_kwd": "group"}
    assert Dealer._candidate_key(payload, chunk_id="cid") == "d1::group::cid"


def test_region_and_page_keys_unaffected():
    # Regression: the group branch must not disturb region/page keying.
    region = {"doc_id": "d1", "vision_scope_kwd": "region", "img_id": "img-9"}
    assert Dealer._candidate_key(region) == "d1::region::img-9"
    page = {"doc_id": "d1", "page_num_int": [5]}
    assert Dealer._candidate_key(page) == "d1::5"


def test_base_chunk_fields_carry_group_keys():
    fields = set(Dealer._base_chunk_fields())
    for f in ("vision_scope_kwd", "artifact_group_id", "artifact_group_kind", "source_chunk_ids_kwd"):
        assert f in fields, f"{f} missing from _base_chunk_fields — _candidate_key/collapse can't see it"


# ---- §6-2: GROUP hit hydrates as the parent (grok H2), not its first member ----

def test_group_hit_hydrates_as_artifact_group_id_not_first_member():
    dealer = Dealer.__new__(Dealer)
    candidate = {
        "id": "g1",
        "source": "vision",
        "payload": {
            "vision_scope_kwd": "group",
            "artifact_group_id": "g1",
            "artifact_group_kind": "table",
            "source_chunk_ids_kwd": ["m0", "m1"],  # members — must NOT become the ranked id
            "content_with_weight": "joined group OCR",
            "doc_id": "d1",
            "img_id": "",
        },
    }
    # a member text chunk exists in the map — the GROUP branch must ignore it
    text_map = {"m0": {"content_ltks": "m0", "content_with_weight": "member zero"}}
    ranked = dealer._hydrate_non_text_candidate(candidate, text_map, None)
    assert ranked["chunk_id"] == "g1"                       # the parent, not "m0"
    assert ranked["content_with_weight"] == "joined group OCR"
    assert ranked["vision_scope"] == "group"
    assert ranked.get("mom_id", "") == ""                   # never a mom_id on a GROUP
    assert ranked.get("image_id", "") == ""                 # stitch is display-only, not image_id


def test_region_hit_still_hydrates_as_its_source_member():
    # Regression: a non-group (region) hit still maps to its source chunk.
    dealer = Dealer.__new__(Dealer)
    candidate = {"id": "vptr", "source": "vision",
                 "payload": {"vision_scope_kwd": "region", "source_chunk_ids_kwd": ["m0"],
                             "img_id": "img-9", "doc_id": "d1"}}
    text_map = {"m0": {"content_ltks": "m0 tks", "content_with_weight": "member zero", "kb_id": "kb1"}}
    ranked = dealer._hydrate_non_text_candidate(candidate, text_map, None)
    assert ranked["chunk_id"] == "m0"  # region hydrates as its member (unchanged)
