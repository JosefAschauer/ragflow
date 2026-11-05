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
"""Invariant 229 (RC-12 (c)): structure-compile entity/relation rows are structure-API rows.

They share `knowledge_graph_kwd` entity/relation with GraphRAG and visual-graph rows, but carry `compile_kwd`, sit at
`available_int` 1 (or unset) and carry no `entity_kwd`. Every KG leg, the ranked retrieval, the GraphRAG wipe and
edge delete, and the visual-graph alignment exclude them. Design: docs/develop/audits/prodbug_round4_20261025/
design_RC12c.md. Semantic pins run the PRODUCTION filter builders (Qdrant `_build_filter` evaluated by the local
in-memory Qdrant client; the ES search body) so a builder that drops a predicate fails here.
"""

from __future__ import annotations

import asyncio
import json
import logging
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from qdrant_client import QdrantClient, models

import common.settings  # noqa: F401  (resolves the settings/redis import cycle first)
from common import settings
from rag.nlp import search as nlp_search
from rag.nlp.search import Dealer
from rag.utils import structure_rows
from rag.utils.qdrant_conn import QdrantConnection

KB = "kb1"

# Row shapes, as their writers produce them.
CHUNK = {"id": "chunk", "kb_id": KB, "doc_id": "d1", "content_with_weight": "text", "available_int": 1}
WIKI_PAGE = {"id": "wiki", "kb_id": KB, "doc_id": KB, "compile_kwd": "wiki_page", "knowledge_graph_kwd": "wiki_page", "available_int": 1}
MIND_MAP = {"id": "mind", "kb_id": KB, "doc_id": "d1", "knowledge_graph_kwd": "mind_map", "available_int": 1}
# structure.py `_struct_to_doc_storage_doc` (doc scope: no available_int written) and W4 (dataset scope, avail 1).
STRUCT_ENTITY = {"id": "s_ent", "kb_id": KB, "doc_id": "d1", "compile_kwd": "graph", "knowledge_graph_kwd": "entity", "scope_kwd": "doc", "name_kwd": "alpha"}
STRUCT_RELATION = {
    "id": "s_rel",
    "kb_id": KB,
    "doc_id": KB,
    "compile_kwd": "graph",
    "knowledge_graph_kwd": "relation",
    "scope_kwd": "dataset",
    "from_entity_kwd": "alpha",
    "to_entity_kwd": "beta",
    "available_int": 1,
}
# GraphRAG rows (rag/graphrag/utils.py): no compile_kwd, available_int 0.
GRAPHRAG_ENTITY = {"id": "g_ent", "kb_id": KB, "doc_id": "d1", "knowledge_graph_kwd": "entity", "entity_kwd": "ALPHA", "available_int": 0}
GRAPHRAG_RELATION = {"id": "g_rel", "kb_id": KB, "doc_id": "d1", "knowledge_graph_kwd": "relation", "from_entity_kwd": "alpha", "to_entity_kwd": "beta", "available_int": 0}


def _qdrant_ids(condition: dict, rows: list[dict]) -> set[str]:
    """Evaluate the production `_build_filter` output with real Qdrant filter semantics (local in-memory client)."""
    conn = QdrantConnection.__new__(QdrantConnection)
    flt = conn._build_filter(condition, [KB], "ragflow_t")
    client = QdrantClient(":memory:")
    client.create_collection("c", vectors_config=models.VectorParams(size=2, distance=models.Distance.COSINE))
    client.upsert("c", points=[models.PointStruct(id=i, vector=[1.0, 0.0], payload=row) for i, row in enumerate(rows, start=1)])
    points, _ = client.scroll("c", scroll_filter=flt, limit=100, with_payload=True)
    return {point.payload["id"] for point in points}


# ---------------------------------------------------------------------------------------------------------------
# C3: ranked retrieval (chat / agent / SDK)
# ---------------------------------------------------------------------------------------------------------------


async def _captured_retrieval_req(monkeypatch, **kwargs) -> dict:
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
    # The query-language lookup reads the KB rows from MySQL; this unit pin needs no database.
    monkeypatch.setattr(dealer, "_set_query_language", lambda _kb_ids: None)
    await dealer.retrieval("q", None, ["t1"], [KB], 1, 10, **kwargs)
    return captured["req"]


@pytest.mark.asyncio
async def test_ranked_retrieval_rejects_structure_rows_on_qdrant_and_keeps_chunk_wiki_and_mind_map(monkeypatch):
    # No caller exclusion: only the invariant-229 equality can reject the structure rows (plan r2 #2).
    req = await _captured_retrieval_req(monkeypatch)
    condition = Dealer.get_filters(Dealer.__new__(Dealer), req)
    kept = _qdrant_ids(condition, [CHUNK, WIKI_PAGE, MIND_MAP, STRUCT_ENTITY, STRUCT_RELATION])
    assert kept == {"chunk", "wiki", "mind"}


def _class_behind_singleton(candidate):
    """``@singleton`` wraps a class in a closure; return the class itself."""
    if isinstance(candidate, type):
        return candidate
    for cell in getattr(candidate, "__closure__", None) or ():
        if isinstance(cell.cell_contents, type):
            return cell.cell_contents
    raise RuntimeError(f"no class behind {candidate!r}")


@pytest.mark.asyncio
async def test_ranked_retrieval_rejects_structure_rows_in_the_es_query(monkeypatch):
    from rag.utils import es_conn

    req = await _captured_retrieval_req(monkeypatch)
    condition = Dealer.get_filters(Dealer.__new__(Dealer), req)
    conn = object.__new__(_class_behind_singleton(es_conn.ESConnection))
    conn.logger = MagicMock()
    sent = {}

    def capture(index_names, q, **_kw):
        sent["q"] = q
        return {"hits": {"hits": [], "total": {"value": 0}}}

    conn._es_search_once = capture
    conn._search_with_search_after = lambda index_names, q, offset, limit: capture(index_names, q)
    conn.search(["id"], [], condition, [], nlp_search.OrderByExpr(), 0, 10, ["ragflow_t"], [KB])
    must_not = sent["q"]["query"]["bool"]["must_not"]
    assert {"terms": {"knowledge_graph_kwd": ["entity", "relation"]}} in must_not


def test_structure_exclusion_preserves_caller_must_not_shapes():
    # Scalar exists, list exists, and an unrelated equality key all survive (plan r2 #2, caller preservation).
    assert Dealer._exclude_structure_graph_rows({"exists": "compile_kwd"}) == {"exists": "compile_kwd", "knowledge_graph_kwd": ["entity", "relation"]}
    assert Dealer._exclude_structure_graph_rows({"exists": ["compile_kwd", "artifact_group_kind"]})["exists"] == ["compile_kwd", "artifact_group_kind"]
    assert Dealer._exclude_structure_graph_rows({"vision_context_only_b": True})["vision_context_only_b"] is True
    # A caller's own kg equality is kept and merged, never overwritten.
    assert Dealer._exclude_structure_graph_rows({"knowledge_graph_kwd": "mind_map"})["knowledge_graph_kwd"] == ["mind_map", "entity", "relation"]
    assert Dealer._exclude_structure_graph_rows(None) == {"knowledge_graph_kwd": ["entity", "relation"]}


@pytest.mark.asyncio
async def test_ranked_retrieval_keeps_the_group_and_navigation_exclusions_next_to_it(monkeypatch):
    req = await _captured_retrieval_req(monkeypatch, must_not={"exists": "compile_kwd"})
    assert req["must_not"]["exists"] == ["compile_kwd", "artifact_group_kind", "navigation_kind_kwd"]
    assert req["must_not"]["knowledge_graph_kwd"] == ["entity", "relation"]


# ---------------------------------------------------------------------------------------------------------------
# C2: KG legs (KGSearch.retrieval shared request, get_relation's own request)
# ---------------------------------------------------------------------------------------------------------------


class _StopAtFilters(Exception):
    pass


def _kg_req(monkeypatch, kbs) -> dict:
    from api.db.services import knowledgebase_service
    from rag.graphrag import search as kg_search

    if isinstance(kbs, Exception):

        def get_by_ids(_ids):
            raise kbs
    else:

        def get_by_ids(_ids):
            return kbs

    monkeypatch.setattr(knowledgebase_service.KnowledgebaseService, "get_by_ids", staticmethod(get_by_ids))
    kg = kg_search.KGSearch.__new__(kg_search.KGSearch)
    captured = {}

    def get_filters(req):
        captured["req"] = req
        raise _StopAtFilters

    kg.get_filters = get_filters
    with pytest.raises(_StopAtFilters):
        asyncio.run(kg.retrieval("q", "t1", [KB], None, None))
    return captured["req"]


def _kb(vg_on: bool):
    return SimpleNamespace(id="k", parser_config={"visual_graph_enabled": vg_on})


@pytest.mark.parametrize(
    "kbs, marker_expected",
    [
        ([_kb(True)], False),  # visual graph on: no marker
        ([_kb(False)], True),  # off: marker
        ([_kb(True), _kb(False)], True),  # mixed: conservative marker
        (RuntimeError("db down"), False),  # lookup failure: no marker, compile exclusion still there
    ],
    ids=["vg-on", "vg-off", "vg-mixed", "lookup-failure"],
)
def test_every_kg_leg_request_excludes_compile_rows_whatever_the_visual_gate_does(monkeypatch, kbs, marker_expected):
    from rag.visual_graph import VISUAL_GRAPH_MARKER, VISUAL_GRAPH_MARKER_FIELD

    req = _kg_req(monkeypatch, kbs)
    assert req["must_not"]["exists"] == "compile_kwd"
    assert (req["must_not"].get(VISUAL_GRAPH_MARKER_FIELD) == VISUAL_GRAPH_MARKER) is marker_expected


def test_kg_leg_filter_rejects_a_structure_entity_and_keeps_graphrag_rows_on_qdrant(monkeypatch):
    from rag.visual_graph import VISUAL_GRAPH_MARKER, VISUAL_GRAPH_MARKER_FIELD

    req = _kg_req(monkeypatch, [_kb(False)])
    filters = Dealer.get_filters(Dealer.__new__(Dealer), req)
    visual_entity = {**GRAPHRAG_ENTITY, "id": "v_ent", VISUAL_GRAPH_MARKER_FIELD: VISUAL_GRAPH_MARKER}
    # The entity KNN leg adds knowledge_graph_kwd=entity to the shared filters (search.py get_relevant_ents_by_keywords).
    kept = _qdrant_ids({**filters, "knowledge_graph_kwd": "entity"}, [GRAPHRAG_ENTITY, STRUCT_ENTITY, visual_entity])
    assert kept == {"g_ent"}


def test_kg_entity_leg_returns_only_graphrag_entities_and_raises_no_key_error(monkeypatch):
    """End to end over one leg: before invariant 229 a structure entity hit (no `entity_kwd`) raised KeyError."""
    from rag.graphrag import search as kg_search

    req = _kg_req(monkeypatch, [_kb(True)])
    filters = Dealer.get_filters(Dealer.__new__(Dealer), req)
    rows = [GRAPHRAG_ENTITY, STRUCT_ENTITY]

    class _Store:
        def search(self, fields, highlight, condition, match_exprs, order_by, offset, limit, idxnms, kb_ids):
            return [dict(row, _score=0.9) for row in rows if row["id"] in _qdrant_ids(condition, rows)]

        def get_fields(self, res, fields):
            return {row["id"]: {f: row[f] for f in fields if f in row} for row in res}

    kg = kg_search.KGSearch.__new__(kg_search.KGSearch)
    kg.dataStore = _Store()

    async def get_vector(*_a, **_k):
        return None

    kg.get_vector = get_vector
    ents = asyncio.run(kg.get_relevant_ents_by_keywords(["alpha"], filters, ["idx"], [KB], None))
    assert list(ents) == ["ALPHA"]


def test_get_relation_request_excludes_compile_rows(monkeypatch):
    from rag.graphrag import utils as kg_utils

    captured = {}

    async def fake_search(req, idx, kb_ids):
        captured["req"] = req
        return SimpleNamespace(ids=[], field={})

    monkeypatch.setattr(settings, "retriever", SimpleNamespace(search=fake_search), raising=False)
    asyncio.run(kg_utils.get_relation("t1", KB, "alpha", "beta"))
    condition = Dealer.get_filters(Dealer.__new__(Dealer), captured["req"])
    assert _qdrant_ids(condition, [GRAPHRAG_RELATION, STRUCT_RELATION]) == {"g_rel"}


def test_graphrag_edge_delete_excludes_compile_rows():
    import inspect

    from rag.graphrag import utils as kg_utils

    src = inspect.getsource(kg_utils.set_graph)
    assert '"knowledge_graph_kwd": ["relation"], "from_entity_kwd": from_node, "to_entity_kwd": to_node, "must_not": {"exists": "compile_kwd"}' in src
    # C6 on the executor path (code review r1): the edge-removal branch warns where the engine cannot express it.
    import ast
    import textwrap

    tree = ast.parse(textwrap.dedent(src))
    branch = next(n for n in ast.walk(tree) if isinstance(n, ast.If) and ast.unparse(n.test) == "change.removed_edges")
    calls = [ast.unparse(n) for n in ast.walk(branch) if isinstance(n, ast.Call)]
    assert "search.warn_if_structure_exclusion_unexpressed('the GraphRAG edge delete')" in calls
    # And that condition shape deletes the GraphRAG edge only.
    condition = {"knowledge_graph_kwd": ["relation"], "from_entity_kwd": "alpha", "to_entity_kwd": "beta", "must_not": {"exists": "compile_kwd"}}
    assert _qdrant_ids(condition, [GRAPHRAG_RELATION, STRUCT_RELATION]) == {"g_rel"}


# ---------------------------------------------------------------------------------------------------------------
# C4: GraphRAG wipe keeps structure rows; the structure wipe still takes them
# ---------------------------------------------------------------------------------------------------------------


def _wipe_condition(monkeypatch, engine, **kwargs):
    from api.apps.services import dataset_api_service

    monkeypatch.setattr(settings, "DOC_ENGINE", engine, raising=False)
    return dataset_api_service.graphrag_row_delete_condition(**kwargs)


@pytest.mark.parametrize("engine", ["qdrant", "elasticsearch", "opensearch"])
def test_default_graphrag_wipe_excludes_compile_rows_and_visual_rows(monkeypatch, engine):
    from rag.visual_graph import VISUAL_GRAPH_MARKER_FIELD

    condition = _wipe_condition(monkeypatch, engine)
    assert set(condition["must_not"]["exists"]) == {"compile_kwd", VISUAL_GRAPH_MARKER_FIELD}


def test_default_graphrag_wipe_on_infinity_excludes_compile_rows_alone(monkeypatch):
    condition = _wipe_condition(monkeypatch, "infinity")
    assert condition["must_not"] == {"exists": "compile_kwd"}


def test_explicit_kind_wipe_gets_no_compile_exclusion(monkeypatch):
    from rag.visual_graph import VISUAL_GRAPH_MARKER_FIELD

    condition = _wipe_condition(monkeypatch, "qdrant", knowledge_graph_kwd=["entity", "relation"], scope_kwd=["dataset"])
    assert condition["must_not"] == {"exists": VISUAL_GRAPH_MARKER_FIELD}


def test_default_graphrag_wipe_deletes_only_graphrag_rows_of_both_structure_scopes(monkeypatch):
    rows = [GRAPHRAG_ENTITY, GRAPHRAG_RELATION, STRUCT_ENTITY, STRUCT_RELATION, CHUNK]
    condition = _wipe_condition(monkeypatch, "qdrant")
    assert _qdrant_ids(condition, rows) == {"g_ent", "g_rel"}


def test_merge_all_structure_wipe_still_deletes_w4_shaped_dataset_rows(monkeypatch):
    # Real W4 relation shape: no compilation_template_kind_kwd (merge-all wipe adds no kind filter).
    w4_entity = {"id": "w4_ent", "kb_id": KB, "doc_id": KB, "compile_kwd": "graph", "knowledge_graph_kwd": "entity", "scope_kwd": "dataset", "available_int": 1, "compilation_template_kind_kwd": "knowledge_graph"}
    rows = [w4_entity, STRUCT_RELATION, STRUCT_ENTITY, GRAPHRAG_ENTITY]
    condition = _wipe_condition(monkeypatch, "qdrant", knowledge_graph_kwd=["entity", "relation"], scope_kwd=["dataset"])
    assert _qdrant_ids(condition, rows) == {"w4_ent", "s_rel"}


# ---------------------------------------------------------------------------------------------------------------
# C6: engines that cannot express the exclusion warn once per process per exclusion
# ---------------------------------------------------------------------------------------------------------------


def test_oceanbase_warns_once_per_exclusion(monkeypatch, caplog):
    monkeypatch.setattr(settings, "DOC_ENGINE", "oceanbase", raising=False)
    monkeypatch.setattr(structure_rows, "_unexpressed_exclusions_warned", set())
    with caplog.at_level(logging.WARNING):
        for _ in range(2):
            nlp_search.warn_if_structure_exclusion_unexpressed("KG retrieval")
            nlp_search.warn_if_structure_exclusion_unexpressed("ranked retrieval")
    messages = [r.getMessage() for r in caplog.records if "invariant 229" in r.getMessage()]
    assert len(messages) == 2
    assert any("KG retrieval" in m for m in messages) and any("ranked retrieval" in m for m in messages)


@pytest.mark.parametrize("engine", ["qdrant", "elasticsearch", "opensearch", "infinity"])
def test_expressing_engines_do_not_warn(monkeypatch, caplog, engine):
    monkeypatch.setattr(settings, "DOC_ENGINE", engine, raising=False)
    monkeypatch.setattr(structure_rows, "_unexpressed_exclusions_warned", set())
    with caplog.at_level(logging.WARNING):
        nlp_search.warn_if_structure_exclusion_unexpressed("KG retrieval")
    assert not [r for r in caplog.records if "invariant 229" in r.getMessage()]


@pytest.mark.asyncio
async def test_ranked_retrieval_on_oceanbase_warns_that_structure_rows_are_not_excluded(monkeypatch, caplog):
    monkeypatch.setattr(settings, "DOC_ENGINE", "oceanbase", raising=False)
    monkeypatch.setattr(structure_rows, "_unexpressed_exclusions_warned", set())
    with caplog.at_level(logging.WARNING):
        await _captured_retrieval_req(monkeypatch)
    assert any("ranked retrieval" in r.getMessage() and "invariant 229" in r.getMessage() for r in caplog.records)


def test_kg_retrieval_on_oceanbase_warns_that_structure_rows_are_not_excluded(monkeypatch, caplog):
    monkeypatch.setattr(settings, "DOC_ENGINE", "oceanbase", raising=False)
    monkeypatch.setattr(structure_rows, "_unexpressed_exclusions_warned", set())
    with caplog.at_level(logging.WARNING):
        _kg_req(monkeypatch, [_kb(True)])
    assert any("KG retrieval" in r.getMessage() and "invariant 229" in r.getMessage() for r in caplog.records)


def test_oceanbase_graphrag_wipe_warns_and_claims_no_exclusion(monkeypatch, caplog):
    monkeypatch.setattr(structure_rows, "_unexpressed_exclusions_warned", set())
    with caplog.at_level(logging.WARNING):
        condition = _wipe_condition(monkeypatch, "oceanbase")
    assert "must_not" not in condition
    assert any("the GraphRAG wipe" in r.getMessage() for r in caplog.records)


# ---------------------------------------------------------------------------------------------------------------
# C5: visual-graph alignment
# ---------------------------------------------------------------------------------------------------------------


def _payload_matches(payload: dict, flt) -> bool:
    for cond in flt.must or []:
        if isinstance(cond, models.IsEmptyCondition):
            if payload.get(cond.is_empty.key) not in (None, "", []):
                return False
        elif isinstance(cond, models.FieldCondition):
            value = payload.get(cond.key)
            match = cond.match
            if getattr(match, "any", None) is not None:
                if value not in match.any:
                    return False
            elif value != match.value:
                return False
    return True


def test_alignment_skips_structure_entities_and_still_aligns_graphrag_entities():
    """Refresh policy (`tolerate_dropped_entities=False`) used to fail closed on a structure entity row (no
    `entity_kwd`). The positive control: the GraphRAG entity is still encoded and considered."""
    from rag import visual_graph

    rows = [
        {"id": "e0", "kb_id": KB, "knowledge_graph_kwd": "entity", "entity_kwd": "CONCEPT A", "content_with_weight": json.dumps({"description": "real text"})},
        {"id": "s0", "kb_id": KB, "knowledge_graph_kwd": "entity", "compile_kwd": "graph", "content_with_weight": json.dumps({"name": "alpha"})},
    ]
    seen_filters = []

    class _EntityClient:
        def scroll(self, **kwargs):
            flt = kwargs["scroll_filter"]
            seen_filters.append(flt)
            wanted = kwargs.get("with_payload")
            out = []
            for row in rows:
                if _payload_matches(row, flt):
                    out.append(SimpleNamespace(id=row["id"], payload={k: row[k] for k in wanted if k in row}))
            return out, None

    encoded = []

    class _Encoder:
        def encode_visual_query(self, text):
            encoded.append(text)
            return [0.1, 0.2], 0

    class _QueryClient:
        def query_batch_points(self, **kwargs):
            return [SimpleNamespace(points=[]) for _ in kwargs["requests"]]

    original = getattr(settings, "docStoreConn", None)
    settings.docStoreConn = SimpleNamespace(client=_EntityClient())
    try:
        edges, considered, dropped, _unreadable = asyncio.run(
            visual_graph._align_entities_to_figures(
                client=_QueryClient(),
                used_collection="vis",
                tenant_id="t1",
                kb_id=KB,
                figure_names_by_pid={"p1": "fig:1"},
                qdrant_to_payload={},
                vision_model=_Encoder(),
                align_k=4,
                knn_filter=None,
                progress=lambda *_a: None,
                tolerate_dropped_entities=False,
            )
        )
    finally:
        settings.docStoreConn = original
    assert considered == 1
    assert not dropped
    assert len(encoded) == 1 and "CONCEPT A" in encoded[0]
    assert any(isinstance(c, models.IsEmptyCondition) and c.is_empty.key == "compile_kwd" for c in seen_filters[0].must)
