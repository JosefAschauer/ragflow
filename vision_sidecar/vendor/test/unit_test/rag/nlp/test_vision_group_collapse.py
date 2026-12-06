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
"""Invariant 157, vision side (supersedes the §6 site-1 region fold): vision GROUP points never take
a late-interaction or sparse top-K slot (store-side exclusion on the shared condition) and never vote
in RRF; member regions keep their own rank and candidate key."""

from types import SimpleNamespace

import pytest

from rag.nlp.search import Dealer
from rag.utils.vision_rag import VISION_SCOPE_FIELD, VISION_SCOPE_GROUP, VISION_SCOPE_REGION, VISION_SOURCE_CHUNK_IDS_FIELD


def _region(rid, member, doc="d1"):
    return {"id": rid, "candidate_key": f"{doc}::region::{rid}", "source": "vision",
            "payload": {"id": rid, "kb_id": "kb1", "doc_id": doc, VISION_SCOPE_FIELD: VISION_SCOPE_REGION,
                        "img_id": f"img::{rid}", VISION_SOURCE_CHUNK_IDS_FIELD: [member]}}


def _group(gid, doc="d1"):
    return {"id": gid, "candidate_key": f"{doc}::group::{gid}", "source": "vision",
            "payload": {"id": gid, "kb_id": "kb1", "doc_id": doc, VISION_SCOPE_FIELD: VISION_SCOPE_GROUP,
                        "artifact_group_id": gid, "artifact_group_kind": "section", "img_id": ""}}


class _CapturingStore:
    def __init__(self):
        self.conditions = []

    def search(self, fields, hl, cond, match, order, off, lim, idx, kbs):
        self.conditions.append(cond)
        return "res"

    def get_doc_ids(self, res):
        return []

    def get_fields(self, res, fields):
        return {}


@pytest.mark.asyncio
async def test_late_interaction_and_sparse_searches_exclude_group_points(monkeypatch):
    from api.db.services.knowledgebase_service import KnowledgebaseService

    monkeypatch.setattr(KnowledgebaseService, "get_vision_generations", classmethod(lambda cls, ids: {k: 0 for k in ids}))
    dealer = Dealer.__new__(Dealer)
    dealer.dataStore = _CapturingStore()
    bundle = SimpleNamespace(encode_visual_query=lambda _q: ([[0.1, 0.2]], None))
    sparse = SimpleNamespace(encode_queries=lambda _q: (SimpleNamespace(indices=[1], values=[1.0]), None))
    await dealer._vision_branch_candidates("q", ["t1"], ["kb1"], {}, bundle, sparse, None)
    assert len(dealer.dataStore.conditions) == 2  # late interaction + sparse
    for cond in dealer.dataStore.conditions:
        assert cond["must_not"] == {"vision_context_only_b": True, "exists": ["artifact_group_kind", "navigation_kind_kwd"]}


def test_member_regions_keep_their_rank_and_groups_never_vote_in_rrf():
    dealer = Dealer.__new__(Dealer)
    vision, dropped = Dealer._drop_group_candidates([_region("r0", "m0"), _group("g1"), _region("r1", "m1")])
    assert dropped == 1
    assert [c["candidate_key"] for c in vision] == ["d1::region::r0", "d1::region::r1"]
    fused = dealer._weighted_rrf_candidates([], [], vision, {})
    keys = [(e.get("vision") or {}).get("candidate_key") for e in fused]
    assert "d1::group::g1" not in keys
    assert {"d1::region::r0", "d1::region::r1"} <= set(keys)
