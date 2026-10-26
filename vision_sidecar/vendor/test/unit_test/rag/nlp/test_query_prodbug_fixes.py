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
"""Invariant 180: query-path defects from the Go-lab catalogue (F-Q-4, F-Q-8, F-Q-9, F-Q-10, F-Q-11,
F-Q-12, F-Q-14, F-Q-16). Each test failed before its fix."""

import asyncio
import os
import re
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import numpy as np
import pytest

import common.settings  # noqa: F401  (resolves the settings/redis import cycle first)
from common import settings
from common.metadata_utils import apply_meta_data_filter
from rag.nlp import rag_tokenizer, search
from rag.nlp.search import Dealer, VisionSettingsConflict
from rag.utils.qdrant_conn import QdrantConnection
from rag.visual_graph import figure_node_name

REPO_ROOT = Path(__file__).resolve().parents[4]


# ---- F-Q-4: datasets with different vision settings are refused, not silently text-only ----

def _vision_kb(model, sparse="sentence_transformers"):
    return SimpleNamespace(tenant_id="t1", parser_config={
        "enable_vision_rag": True, "vision_retrieval_id": model,
        "vision_sparse_mode": sparse, "vision_sparse_model_id": "naver/splade-v3-distilbert"})


def test_mixed_vision_models_are_refused(monkeypatch):
    from api.db.services import knowledgebase_service

    monkeypatch.setattr(settings, "DOC_ENGINE_QDRANT", True)
    monkeypatch.setattr(knowledgebase_service.KnowledgebaseService, "get_by_ids",
                        lambda ids: [_vision_kb("A@x@HF"), _vision_kb("B@x@HF")])
    dealer = Dealer.__new__(Dealer)
    with pytest.raises(VisionSettingsConflict, match="Vision RAG settings differ"):
        asyncio.run(dealer._resolve_vision_context(["kb1", "kb2"]))


def test_equal_vision_settings_still_resolve(monkeypatch):
    from api.db.services import knowledgebase_service, llm_service

    monkeypatch.setattr(settings, "DOC_ENGINE_QDRANT", True)
    monkeypatch.setattr(knowledgebase_service.KnowledgebaseService, "get_by_ids",
                        lambda ids: [_vision_kb("A@x@HF", "off"), _vision_kb("A@x@HF", "off")])
    monkeypatch.setattr(Dealer, "_resolve_vision_model_config", staticmethod(lambda tenant, cfg: {"llm_name": "A"}))
    monkeypatch.setattr(llm_service, "LLMBundle", lambda tenant, cfg: SimpleNamespace(tenant=tenant))
    dealer = Dealer.__new__(Dealer)
    parser_config, bundle, sparse = asyncio.run(dealer._resolve_vision_context(["kb1", "kb2"]))
    assert parser_config["vision_retrieval_id"] == "A@x@HF"
    assert bundle.tenant == "t1"
    assert sparse is None


def test_a_tenant_id_only_vision_config_resolves_and_a_missing_model_is_named(monkeypatch):
    from api.db.services import knowledgebase_service, llm_service

    legacy = SimpleNamespace(tenant_id="t1", parser_config={"enable_vision_rag": True, "tenant_vision_retrieval_id": 79,
                                                            "vision_sparse_mode": "off"})
    monkeypatch.setattr(settings, "DOC_ENGINE_QDRANT", True)
    monkeypatch.setattr(knowledgebase_service.KnowledgebaseService, "get_by_ids", lambda ids: [legacy])
    monkeypatch.setattr(Dealer, "_resolve_vision_model_config", staticmethod(lambda tenant, cfg: {"llm_name": "A"}))
    monkeypatch.setattr(llm_service, "LLMBundle", lambda tenant, cfg: SimpleNamespace(tenant=tenant))
    dealer = Dealer.__new__(Dealer)
    parser_config, bundle, _ = asyncio.run(dealer._resolve_vision_context(["kb1"]))
    assert parser_config is legacy.parser_config and bundle.tenant == "t1"

    no_model = SimpleNamespace(tenant_id="t1", parser_config={"enable_vision_rag": True})
    monkeypatch.setattr(knowledgebase_service.KnowledgebaseService, "get_by_ids", lambda ids: [no_model])
    with pytest.raises(VisionSettingsConflict, match="no vision retrieval model"):
        asyncio.run(dealer._resolve_vision_context(["kb1"]))


# ---- F-Q-8: grounding reads stringified numeric payload fields ----

def test_grounding_accepts_stringified_image_sizes():
    dealer = Dealer.__new__(Dealer)
    dealer._vision_collection_names = lambda tenant_ids, kb_ids: ["vision"]
    dealer.dataStore = SimpleNamespace(retrieve_vision_vectors=lambda ids, name: {pid: {"vision_late": np.ones((3, 4))} for pid in ids})
    seen = []
    candidates = [{"id": "p1", "payload": {"image_width": "1024", "image_height": "768", "page_num_int": [1]}}]
    out = asyncio.run(dealer._ground_page_candidates(candidates, np.ones((2, 4)), ["t"], ["kb"],
                                                     patch_layout=lambda w, h, n: seen.append((w, h, n))))
    assert out == candidates
    assert seen == [(1024, 768, 3)] and all(type(v) is int for v in seen[0])  # invariant 206: ints reach the layout
    assert Dealer._payload_int({"image_width": "1024"}, "image_width") == 1024
    assert Dealer._payload_int({"image_width": "n/a"}, "image_width") == 0


# ---- F-Q-9: the use_kg query rewrite recovers from a non-object answer ----

def test_kg_query_rewrite_recovers_from_a_non_object_answer(monkeypatch):
    from rag.graphrag import search as kg_search

    kg = kg_search.KGSearch.__new__(kg_search.KGSearch)

    async def _types(*_args):
        return {}

    async def _chat(*_args):
        return '["x"] {"answer_type_keywords": ["herb"], "entities_from_query": ["ginseng"]} tail'

    monkeypatch.setattr(kg_search, "get_entity_type2samples", _types)
    kg._chat = _chat
    assert asyncio.run(kg.query_rewrite(None, "q", ["idx"], ["kb"])) == (["herb"], ["ginseng"])


# ---- F-Q-10: request-ordered tenants; parents found in their own tenant's collection ----

def test_parent_is_found_in_the_second_tenants_collection():
    dealer = Dealer.__new__(Dealer)
    looked_up = []

    def get(chunk_id, idx, kb_ids):
        looked_up.append(idx)
        if idx == search.index_name("tB"):
            return {"content_with_weight": "parent", "doc_id": "d1", "kb_id": "kbB"}
        return None

    dealer.dataStore = SimpleNamespace(get=get)
    child = {"chunk_id": "c1", "mom_id": "p1", "kb_id": "kbB", "similarity": 0.5, "content_ltks": "x"}
    out = dealer.retrieval_by_children([child], ["tA", "tB"])
    assert [c["chunk_id"] for c in out] == ["p1"]
    assert looked_up == [search.index_name("tA"), search.index_name("tB")]


def test_a_failing_tenant_index_does_not_hide_a_parent_found_in_another():
    dealer = Dealer.__new__(Dealer)

    def get(chunk_id, idx, kb_ids):
        if idx == search.index_name("tA"):
            raise RuntimeError("collection not found")
        return {"content_with_weight": "parent", "doc_id": "d1", "kb_id": "kbB"}

    dealer.dataStore = SimpleNamespace(get=get)
    child = {"chunk_id": "c1", "mom_id": "p1", "kb_id": "kbB", "similarity": 0.5, "content_ltks": "x"}
    assert [c["chunk_id"] for c in dealer.retrieval_by_children([dict(child)], ["tA", "tB"])] == ["p1"]
    with pytest.raises(RuntimeError, match="collection not found"):
        dealer.retrieval_by_children([dict(child)], ["tA"])


def test_tenant_order_is_request_order_at_every_call_site():
    sources = [REPO_ROOT / "api/apps/restful_apis/chunk_api.py", REPO_ROOT / "api/db/services/dialog_service.py"]
    for path in sources:
        text = path.read_text()
        assert "list(set([kb.tenant_id for kb in kbs]))" not in text, path
    assert (REPO_ROOT / "api/db/services/dialog_service.py").read_text().count(
        "list(dict.fromkeys(kb.tenant_id for kb in kbs))") == 4


# ---- F-Q-11: an unknown filter method is an error; a filter that never ran keeps the scope ----

@pytest.mark.parametrize("method", ["manaul", None, ""])
def test_unknown_meta_filter_method_raises(method):
    with pytest.raises(ValueError, match="Unknown meta_data_filter method"):
        asyncio.run(apply_meta_data_filter({"method": method, "manual": []}, metas={}))


@pytest.mark.parametrize("flt", [{"method": "semi_auto", "semi_auto": []},
                                 {"method": "semi_auto", "semi_auto": ["absent"]},
                                 {"method": "manual", "manual": []}])
def test_a_filter_that_never_ran_keeps_the_incoming_scope(flt):
    assert asyncio.run(apply_meta_data_filter(flt, metas={"other": {}}, base_doc_ids=None)) is None
    assert asyncio.run(apply_meta_data_filter(flt, metas={"other": {}}, base_doc_ids=["d1"])) == ["d1"]
    assert asyncio.run(apply_meta_data_filter(flt, metas={"other": {}}, base_doc_ids=[])) == []


def test_disabled_still_keeps_the_incoming_scope():
    assert asyncio.run(apply_meta_data_filter({"method": "disabled"}, base_doc_ids=None)) is None
    assert asyncio.run(apply_meta_data_filter({"method": "disabled"}, base_doc_ids=[])) == []


# ---- F-Q-12: connector-side highlight never nests or corrupts tags ----

@pytest.mark.parametrize("terms", [["herbal", "herb"], ["herb", "herbal"], ["herbal", "em"], ["em", "herbal"]])
def test_highlight_does_not_nest(terms):
    out = QdrantConnection._highlight_hit({"content_with_weight": "治疗 Herbal 方剂 herb"}, ["content_with_weight"], terms)
    text = out["content_with_weight"][0]
    assert not re.search(r"<em>[^<]*<em>", text), text
    assert "<<" not in text and "</<" not in text, text
    assert "<em>Herbal</em>" in text  # the matched text keeps its case


# ---- F-Q-14: the query is tokenised in the datasets' language ----

def test_query_uses_the_dataset_language(monkeypatch):
    from api.db.services import knowledgebase_service

    monkeypatch.setattr(knowledgebase_service.KnowledgebaseService, "get_by_ids",
                        lambda ids: [SimpleNamespace(language="German")])
    with rag_tokenizer.tokenizer.language_scope(None):
        Dealer._set_query_language(["kb1"])
        assert rag_tokenizer.tokenizer.stemmer.stem("kindern") == "kind"
        monkeypatch.setattr(knowledgebase_service.KnowledgebaseService, "get_by_ids",
                            lambda ids: [SimpleNamespace(language="German"), SimpleNamespace(language="English")])
        Dealer._set_query_language(["kb1", "kb2"])
        assert rag_tokenizer.tokenizer.stemmer.stem("running") == "run"


# ---- F-Q-16: visual-graph neighbours respect document_ids ----

def _graph_dealer(relations, payloads):
    dealer = Dealer.__new__(Dealer)

    async def _search(req, idx, kb_ids):
        field = "from_entity_kwd" if "from_entity_kwd" in req else "to_entity_kwd"
        rows = relations.get(field, [])
        return SimpleNamespace(ids=list(range(len(rows))), field={i: r for i, r in enumerate(rows)})

    dealer.search = _search
    dealer.dataStore = SimpleNamespace(get_points_payloads=lambda ids, cols: {p: payloads[p] for p in ids if p in payloads})
    dealer._vision_collection_names = lambda tenant_ids, kb_ids: ["col"]
    dealer._candidate_key = lambda chunk, chunk_id, prefer_regions: f"key:{chunk_id}"
    return dealer


def test_neighbours_outside_document_ids_are_not_appended_and_the_slot_is_refilled():
    p1 = figure_node_name("docA", 1, "p1")
    relations = {"from_entity_kwd": [
        {"from_entity_kwd": p1, "to_entity_kwd": figure_node_name("docB", 2, "nB"), "weight_int": 90},
        {"from_entity_kwd": p1, "to_entity_kwd": figure_node_name("docA", 3, "nA"), "weight_int": 10},
    ]}
    payloads = {"nB": {"id": "nB", "doc_id": "docB"}, "nA": {"id": "nA", "doc_id": "docA"}}
    dealer = _graph_dealer(relations, payloads)
    cands = [{"id": "p1", "candidate_key": "key:p1", "source": "vision", "payload": {"id": "p1", "doc_id": "docA", "page_num_int": [1]}}]
    cfg = {"visual_graph_enabled": True, "visual_graph_neighbor_k": 1}
    out = asyncio.run(dealer._expand_visual_neighbors(list(cands), ["t"], ["kb"], cfg, prefer_regions=False, doc_ids=["docA"]))
    assert [c["id"] for c in out] == ["p1", "nA"]
    unrestricted = asyncio.run(dealer._expand_visual_neighbors(list(cands), ["t"], ["kb"], cfg, prefer_regions=False))
    assert [c["id"] for c in unrestricted] == ["p1", "nB"]


def test_a_fetched_neighbour_outside_document_ids_is_dropped():
    p1 = figure_node_name("docA", 1, "p1")
    # The node name claims docA, the stored point says docB: the post-fetch guard decides.
    relations = {"from_entity_kwd": [{"from_entity_kwd": p1, "to_entity_kwd": figure_node_name("docA", 2, "n1"), "weight_int": 5}]}
    dealer = _graph_dealer(relations, {"n1": {"id": "n1", "doc_id": "docB"}})
    cands = [{"id": "p1", "candidate_key": "key:p1", "source": "vision", "payload": {"id": "p1", "doc_id": "docA", "page_num_int": [1]}}]
    cfg = {"visual_graph_enabled": True, "visual_graph_neighbor_k": 2}
    out = asyncio.run(dealer._expand_visual_neighbors(list(cands), ["t"], ["kb"], cfg, prefer_regions=False, doc_ids=["docA"]))
    assert [c["id"] for c in out] == ["p1"]
