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
"""Slice 8a: region-backed members[] hydration for the citation card. members[] is card
gold ({region_id, image_id, positions, content, source_chunk_id} from
artifact_group_region_ids), COMPLETE-ONLY (every region id must resolve to a valid,
(kb,doc)-owned member with a crop), inert to the LLM prompt / grounder. Passed through
chunks_format to UI/DB."""

from types import SimpleNamespace

import pytest

from api.db.services import vision_pipeline as vp
from rag.prompts.generator import chunks_format


def _group(region_ids=("r0", "r1"), kb="kb1", doc="d1"):
    return {"chunk_id": "g1", "vision_scope": "group", "kb_id": kb, "doc_id": doc,
            "artifact_group_id": "g1", "artifact_group_region_ids": list(region_ids)}


def _region_payload(rid, member, kb="kb1", doc="d1", img=None):
    return {"id": rid, "kb_id": kb, "doc_id": doc,
            "img_id": img if img is not None else f"kb1-crop-{rid}",
            "position_int": [[1, 0, 1, 0, 1]], "content_with_weight": f"ocr-{rid}",
            "source_chunk_ids_kwd": [member]}


class _Store:
    def __init__(self, payloads):
        self._payloads = payloads
        self.calls = 0
        self.requested = None

    def get_points_payloads(self, point_ids, index_names):
        self.calls += 1
        self.requested = list(point_ids)
        return {rid: self._payloads[rid] for rid in point_ids if rid in self._payloads}


@pytest.fixture
def _env(monkeypatch):
    async def _pass(fn, *a, **k):
        return fn(*a, **k)

    monkeypatch.setattr(vp, "thread_pool_exec", _pass)

    def _make(store):
        retriever = SimpleNamespace(
            dataStore=store,
            _vision_collection_names=staticmethod(lambda _t, _k: ["vidx"]),
        )
        monkeypatch.setattr(vp.settings, "retriever", retriever)
        return store

    return _make


@pytest.mark.asyncio
async def test_members_hydrated_ordered_and_region_backed(_env):
    _env(_Store({"r0": _region_payload("r0", "m0"), "r1": _region_payload("r1", "m1")}))
    g = _group()
    await vp._hydrate_group_members([g], ["t1"], ["kb1"])
    assert [m["region_id"] for m in g["members"]] == ["r0", "r1"]
    assert g["members"][0] == {"region_id": "r0", "image_id": "kb1-crop-r0",
                               "positions": [[1, 0, 1, 0, 1]], "content": "ocr-r0", "source_chunk_id": "m0"}


@pytest.mark.asyncio
async def test_incomplete_hydrate_omits_members_entirely(_env):
    # complete-only: one region id unresolved -> NO members[] (card falls back to stitch+OCR)
    _env(_Store({"r0": _region_payload("r0", "m0")}))  # r1 missing
    g = _group()
    await vp._hydrate_group_members([g], ["t1"], ["kb1"])
    assert "members" not in g


@pytest.mark.asyncio
async def test_cross_kb_doc_member_is_rejected(_env):
    # get_points_payloads does not filter kb/doc; a cross-(kb,doc) region -> not a valid member.
    _env(_Store({"r0": _region_payload("r0", "m0"),
                 "r1": _region_payload("r1", "m1", doc="OTHER")}))
    g = _group()
    await vp._hydrate_group_members([g], ["t1"], ["kb1"])
    assert "members" not in g


@pytest.mark.asyncio
async def test_member_without_crop_is_rejected(_env):
    _env(_Store({"r0": _region_payload("r0", "m0"),
                 "r1": _region_payload("r1", "m1", img="")}))  # no crop
    g = _group()
    await vp._hydrate_group_members([g], ["t1"], ["kb1"])
    assert "members" not in g


@pytest.mark.asyncio
async def test_native_text_group_no_region_ids_no_fetch(_env):
    store = _env(_Store({}))
    g = _group(region_ids=[])
    await vp._hydrate_group_members([g], ["t1"], ["kb1"])
    assert "members" not in g and store.calls == 0  # nothing to hydrate, no fetch


@pytest.mark.asyncio
async def test_get_points_payloads_exception_leaves_chunk_intact(_env, monkeypatch):
    class _Boom:
        def get_points_payloads(self, *a):
            raise RuntimeError("store down")

    _env(_Boom())
    g = _group()
    await vp._hydrate_group_members([g], ["t1"], ["kb1"])
    assert "members" not in g  # best-effort, chunk unchanged


@pytest.mark.asyncio
async def test_order_follows_region_id_list_not_payload_map(_env):
    # payloads inserted r1-then-r0, but members must follow the chunk's region-id order r0,r1.
    _env(_Store({"r1": _region_payload("r1", "m1"), "r0": _region_payload("r0", "m0")}))
    g = _group(region_ids=["r0", "r1"])
    await vp._hydrate_group_members([g], ["t1"], ["kb1"])
    assert [m["region_id"] for m in g["members"]] == ["r0", "r1"]


@pytest.mark.asyncio
async def test_non_group_chunks_untouched(_env):
    store = _env(_Store({}))
    plain = {"chunk_id": "c0", "vision_scope": "", "kb_id": "kb1", "doc_id": "d1"}
    await vp._hydrate_group_members([plain], ["t1"], ["kb1"])
    assert "members" not in plain and store.calls == 0


@pytest.mark.asyncio
async def test_malformed_region_ids_field_is_failsoft(_env):
    # codex P1: a persisted scalar (not a list) must NOT crash — no members[], OCR-only.
    store = _env(_Store({}))
    g = _group()
    g["artifact_group_region_ids"] = 7  # malformed
    await vp._hydrate_group_members([g], ["t1"], ["kb1"])
    assert "members" not in g and store.calls == 0


@pytest.mark.asyncio
async def test_blank_region_id_omits_members(_env):
    # codex P1: a blank id in the list makes the group non-hydratable (never a partial
    # members[] that silently drops the blank's slot).
    _env(_Store({"r0": _region_payload("r0", "m0")}))
    g = _group(region_ids=["r0", ""])
    await vp._hydrate_group_members([g], ["t1"], ["kb1"])
    assert "members" not in g


def test_chunks_format_emits_members():
    g = dict(_group(), content_with_weight="joined", members=[{"region_id": "r0", "image_id": "kb1-crop-r0",
                                                               "positions": [], "content": "ocr-r0", "source_chunk_id": "m0"}])
    plain = {"chunk_id": "c0", "content_with_weight": "x"}
    out = chunks_format({"chunks": [g, plain]})
    assert out[0]["members"] == g["members"]  # GROUP carries members
    assert out[1]["members"] is None          # non-GROUP -> None
