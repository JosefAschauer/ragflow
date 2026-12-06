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
"""Invariant 157 (supersedes the §6 F6 fold, invariant 131): artifact GROUP points are display +
link data, never retrieval units. Members are ranked as themselves; GROUP points are excluded
store-side and dropped by a guard; the returned members get their group's display panel and their
own box inside it (``annotate_group_displays``) for the citation hover."""

import json
import logging
from types import SimpleNamespace

import pytest

from rag.nlp import search as search_mod
from rag.nlp.search import Dealer
from rag.utils.vision_rag import VISION_SCOPE_FIELD, VISION_SCOPE_GROUP


@pytest.fixture(autouse=True)
def _index_names(monkeypatch):
    monkeypatch.setattr(search_mod, "index_name", lambda _t: "txt")
    # RC-267: the vision GROUP lookup names the dataset's current generation (from the rows it already read).
    monkeypatch.setattr(search_mod, "vision_index_name", lambda _t, _k, *, generation: "vidx" if generation == 0 else f"vidx_g{generation}")


def _kb(kb_id="kb1", enabled=True, tenant="t1", vision_generation=0):
    return SimpleNamespace(id=kb_id, tenant_id=tenant, vision_generation=vision_generation,
                           parser_config={"artifact_enrichment_enabled": True} if enabled else {})


def _dealer(monkeypatch, kbs, store=None):
    from api.db.services.knowledgebase_service import KnowledgebaseService

    dealer = Dealer.__new__(Dealer)
    monkeypatch.setattr(KnowledgebaseService, "get_by_ids", staticmethod(lambda _ids: kbs))
    if store is not None:
        dealer.dataStore = store
    return dealer


def _layout(*members, width=400):
    """display_members_json as the panel stitch writes it: members stacked top to bottom."""
    top, rows = 0, []
    for mid, height in members:
        rows.append({"id": mid, "top": top, "width": width, "height": height})
        top += height + 8
    return json.dumps({"width": width, "height": top - 8, "members": rows})


class _GroupStore:
    """Serves GROUP points by id from the text index ('txt') and the vision collection ('vidx')."""

    def __init__(self, points_by_index, fail_on=None):
        self.points_by_index = points_by_index
        self.fail_on = fail_on
        self.calls = []

    def index_exist(self, idx, kb):
        return True

    def search(self, fields, hl, cond, match, order, off, lim, idx, kbs):
        self.calls.append({"idx": idx, "cond": cond, "kbs": kbs, "limit": lim})
        if idx == self.fail_on:
            raise RuntimeError("store down")
        return (idx, cond)

    def get_fields(self, res, fields):
        idx, cond = res
        wanted = set(cond.get("id") or [])
        return {pid: dict(p) for pid, p in self.points_by_index.get(idx, {}).items() if pid in wanted}


def _group_point(gid, doc="d1", kb="kb1", panel="panel-img", layout=None, kind="section"):
    return {"artifact_group_id": gid, "kb_id": kb, "doc_id": doc, VISION_SCOPE_FIELD: VISION_SCOPE_GROUP,
            "artifact_group_kind": kind, "display_img_id": panel, "display_members_json": layout}


def _member(cid, gid, doc="d1", kb="kb1"):
    return {"chunk_id": cid, "kb_id": kb, "doc_id": doc, "artifact_group_id": gid, "vision_scope": ""}


# --- store-side exclusion ---------------------------------------------------------------------

def test_exclude_group_points_adds_the_group_marker_and_keeps_caller_filters():
    assert Dealer._exclude_group_points(None) == {"exists": "artifact_group_kind"}
    assert Dealer._exclude_group_points({"exists": "compile_kwd"}) == {"exists": ["compile_kwd", "artifact_group_kind"]}
    composed = Dealer._exclude_group_points({"vision_context_only_b": True})
    assert composed == {"vision_context_only_b": True, "exists": "artifact_group_kind"}
    # idempotent: composing twice never duplicates the marker
    assert Dealer._exclude_group_points(composed) == composed


@pytest.mark.asyncio
async def test_retrieval_excludes_group_points_in_the_text_search(monkeypatch):
    dealer = Dealer.__new__(Dealer)
    captured = {}

    async def fake_search(req, idx_names, kb_ids, embd_mdl, highlight, rank_feature=None):
        captured["req"] = req
        return SimpleNamespace(total=0, ids=[], field={}, total_relation="eq", total_scope="exact", aggregation_scope="exact")

    async def passthrough(sres):
        return sres

    async def no_vision(_kb_ids):
        return None, None, None

    monkeypatch.setattr(dealer, "search", fake_search)
    monkeypatch.setattr(dealer, "_prune_deleted_chunks", passthrough)
    monkeypatch.setattr(dealer, "_resolve_vision_context", no_vision)
    await dealer.retrieval("q", None, ["t1"], ["kb1"], 1, 10, must_not={"exists": "compile_kwd"})
    # Invariant 229 composes the structure-row equality next to the exists list.
    assert captured["req"]["must_not"] == {"exists": ["compile_kwd", "artifact_group_kind", "navigation_kind_kwd"], "knowledge_graph_kwd": ["entity", "relation"]}


# --- guard: drop GROUPs, never fold members ----------------------------------------------------

def test_drop_group_candidates_keeps_members_in_their_rank(caplog):
    text_group = {"candidate_key": "d1::group::g1", "ranked_chunk": {"chunk_id": "g1", "vision_scope": VISION_SCOPE_GROUP}}
    vision_group = {"id": "g2", "payload": {VISION_SCOPE_FIELD: VISION_SCOPE_GROUP, "artifact_group_kind": "table"}}
    m1 = {"candidate_key": "m1", "ranked_chunk": _member("m1", "g1")}
    m2 = {"candidate_key": "m2", "ranked_chunk": _member("m2", "g1")}
    plain = {"candidate_key": "p", "ranked_chunk": {"chunk_id": "p", "vision_scope": ""}}
    with caplog.at_level(logging.WARNING):
        kept, dropped = Dealer._drop_group_candidates([m1, text_group, plain, vision_group, m2])
    assert kept == [m1, plain, m2]  # both members of g1 stay, in rank order — no fold, no dedupe
    assert dropped == 2
    assert "despite the store-side exclusion" in caplog.text


def test_drop_group_candidates_is_a_no_op_without_groups(caplog):
    cands = [{"candidate_key": "m1", "ranked_chunk": _member("m1", "g1")}]
    with caplog.at_level(logging.WARNING):
        assert Dealer._drop_group_candidates(cands) == (cands, 0)
    assert caplog.text == ""


# --- display annotation ------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_members_get_panel_kind_and_their_own_box(monkeypatch):
    layout = _layout(("m1", 100), ("m2", 300))
    store = _GroupStore({"txt": {"g1": _group_point("g1", layout=layout)}})
    dealer = _dealer(monkeypatch, [_kb()], store)
    chunks = [_member("m1", "g1"), _member("m2", "g1"), {"chunk_id": "plain", "kb_id": "kb1", "doc_id": "d1"}]
    await dealer.annotate_group_displays(chunks, ["kb1"])
    assert chunks[0]["group_display_image_id"] == "panel-img"
    assert chunks[0]["group_display_kind"] == "section"
    assert chunks[0]["group_display_highlight"] == {"left": 0.0, "top": 0.0, "width": 1.0, "height": round(100 / 408, 6)}
    assert chunks[1]["group_display_highlight"]["top"] == round(108 / 408, 6)
    assert "group_display_image_id" not in chunks[2]
    # a member never gets the GROUP marker (it would read as a GROUP downstream)
    assert "artifact_group_kind" not in chunks[0]
    # one batched lookup for both members, scoped to the KB and the document
    assert len(store.calls) == 1
    assert store.calls[0]["cond"] == {"id": ["g1"], "doc_id": ["d1"]} and store.calls[0]["kbs"] == ["kb1"]


@pytest.mark.asyncio
async def test_vision_groups_are_found_in_the_vision_collection(monkeypatch):
    store = _GroupStore({"vidx": {"g9": _group_point("g9", layout=_layout(("m1", 50)))}})
    dealer = _dealer(monkeypatch, [_kb()], store)
    chunks = [_member("m1", "g9")]
    await dealer.annotate_group_displays(chunks, ["kb1"])
    assert chunks[0]["group_display_image_id"] == "panel-img"
    assert [c["idx"] for c in store.calls] == ["txt", "vidx"]


@pytest.mark.asyncio
async def test_rc267_vision_groups_are_read_from_the_datasets_current_generation(monkeypatch):
    # RC-267 N13: the KB rows already read carry vision_generation; the lookup names that generation, not 0.
    store = _GroupStore({"vidx": {"g9": _group_point("g9")}, "vidx_g2": {"g9": _group_point("g9", layout=_layout(("m1", 50)))}})
    dealer = _dealer(monkeypatch, [_kb(vision_generation=2)], store)
    chunks = [_member("m1", "g9")]
    await dealer.annotate_group_displays(chunks, ["kb1"])
    assert [c["idx"] for c in store.calls] == ["txt", "vidx_g2"]


@pytest.mark.asyncio
@pytest.mark.parametrize("case", ["flag_off", "other_doc", "ocr_only", "not_a_group", "missing"])
async def test_members_stay_unannotated_when_there_is_no_usable_panel(monkeypatch, case):
    point = _group_point("g1", layout=_layout(("m1", 10)))
    kbs = [_kb(enabled=case != "flag_off")]
    if case == "other_doc":
        point["doc_id"] = "d2"
    if case == "ocr_only":
        point["display_img_id"] = ""
    if case == "not_a_group":  # an ordinary chunk that happens to share the id is never promoted
        point.pop("artifact_group_kind")
        point[VISION_SCOPE_FIELD] = ""
    points = {} if case == "missing" else {"txt": {"g1": point}}
    dealer = _dealer(monkeypatch, kbs, _GroupStore(points))
    chunks = [_member("m1", "g1")]
    await dealer.annotate_group_displays(chunks, ["kb1"])
    assert "group_display_image_id" not in chunks[0]


@pytest.mark.asyncio
async def test_lookup_failure_is_logged_and_falls_through_to_the_vision_collection(monkeypatch, caplog):
    store = _GroupStore({"vidx": {"g1": _group_point("g1")}}, fail_on="txt")
    dealer = _dealer(monkeypatch, [_kb()], store)
    chunks = [_member("m1", "g1")]
    with caplog.at_level(logging.ERROR):
        await dealer.annotate_group_displays(chunks, ["kb1"])
    assert "group lookup failed idx=txt" in caplog.text
    assert chunks[0]["group_display_image_id"] == "panel-img"
    assert "group_display_highlight" not in chunks[0]  # no layout -> panel without a box


@pytest.mark.asyncio
async def test_annotation_is_idempotent_and_skips_group_chunks(monkeypatch):
    store = _GroupStore({"txt": {"g1": _group_point("g1")}})
    dealer = _dealer(monkeypatch, [_kb()], store)
    annotated = dict(_member("m1", "g1"), group_display_image_id="kept")
    historical_group = {"chunk_id": "g1", "kb_id": "kb1", "doc_id": "d1", "artifact_group_id": "g1", "vision_scope": VISION_SCOPE_GROUP}
    await dealer.annotate_group_displays([annotated, historical_group], ["kb1"])
    assert store.calls == []  # nothing to look up
    assert annotated["group_display_image_id"] == "kept"
    assert "group_display_image_id" not in historical_group


def test_children_substitution_keeps_an_annotated_member_as_the_cited_unit():
    # Only chunks with a mom_id are replaced by their parent; a group member never has one
    # (grouping skips documents with a children_delimiter — see the gate test below).
    dealer = Dealer.__new__(Dealer)
    member = dict(_member("m1", "g1"), similarity=0.9, mom_id="", group_display_image_id="panel-img",
                  group_display_highlight={"left": 0.0, "top": 0.1, "width": 1.0, "height": 0.2})
    out = dealer.retrieval_by_children([member], ["t1"])
    assert out == [member] and out[0]["chunk_id"] == "m1" and out[0]["group_display_image_id"] == "panel-img"


def test_documents_with_parent_child_chunks_are_never_grouped():
    # The premise of the test above: a children_delimiter (the only source of mom_id) leaves the
    # whole document ungrouped, so no stamped member can be swapped for a parent chunk.
    from rag.svr.task_executor_refactor.artifact_enrichment import enrichment_ungrouped_by_config

    assert enrichment_ungrouped_by_config({"children_delimiter": "\n", "chunk_token_num": 0}) is True
    assert enrichment_ungrouped_by_config({"children_delimiter": "", "chunk_token_num": 0}) is False


def test_unreadable_layout_is_logged_not_raised(caplog):
    with caplog.at_level(logging.WARNING):
        assert Dealer._group_member_highlight("{not json", "m1") is None
    assert "unreadable display_members_json" in caplog.text
    assert Dealer._group_member_highlight(_layout(("m1", 10)), "absent") is None
    assert Dealer._group_member_highlight(None, "m1") is None
