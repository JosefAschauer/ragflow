"""RC-266: in a query over several datasets, each dataset is searched with its own vision search stages.

The vision branch read ``vision_search_stages`` (and the toolkit switch) from the first vision-enabled
dataset only. With the first at 2 a 3-stage dataset was searched in 2 stages; with the first at 3 a 2-stage
dataset whose collection still holds the global vector (3 -> 2 never touches the collection) got the cascade.
The answer depended on the order of the datasets. Now the datasets that want the cascade and the rest are
searched apart and the hits are merged by score. Record:
docs/develop/audits/prodbug_round4_20261025/rc266_multi_kb_stages_20261128.md.

Cells:
  C1 resolve, uniform selection (all 2, all 3)      -> the dataset's own config object, no routing entry
  C2 resolve, mixed selection, both orders          -> the same routing map {dataset: wants the cascade}
  C3 resolve, 3 stages with the toolkit switched off -> counts as "no cascade"
  B1 branch, no routing, config at 2                -> one search, no global vector, every dataset
  B2 branch, no routing, config at 3                -> one search with the global vector
  B3 branch, mixed, both orders                     -> two searches, each with its own collections and kb filter
  B4 branch, mixed, a dataset without vision        -> searched with the 2-stage group
  B5 branch, mixed, toolkit not importable          -> one 2-stage search over every dataset
  B6 merged hits                                    -> by score across both searches, cut to topk
  B7 one search                                     -> store order kept (not merged)
  B8 the store's merge                              -> each hit by its own score (a point returned twice), stable ties
  E1 through the real connector, both orders        -> each collection gets its own dataset's request shape
"""

import asyncio
import importlib.util
from pathlib import Path
from types import SimpleNamespace

import pytest

from common import settings
from rag.nlp import search as search_module
from rag.nlp.search import VISION_GLOBAL_KB_ROUTING_KEY, Dealer

_T = "t1"
_A, _B, _C = "kbA", "kbB", "kbC"


@pytest.fixture(autouse=True)
def _generation_zero(monkeypatch):
    # RC-267: every dataset here is at vision generation 0, so the per-KB names are the literals below.
    from api.db.services.knowledgebase_service import KnowledgebaseService

    monkeypatch.setattr(KnowledgebaseService, "get_vision_generations", classmethod(lambda cls, ids: {k: 0 for k in ids}))


def _name(kb=None):
    return f"ragflow_{_T}_{kb}_vision" if kb else f"ragflow_{_T}_vision"


def _kb(kb_id, stages=None, toolkit=None, vision=True):
    cfg = {"enable_vision_rag": vision, "vision_retrieval_id": "M@x@HF", "vision_sparse_mode": "off"}
    if stages is not None:
        cfg["vision_search_stages"] = stages
    if toolkit is not None:
        cfg["vision_use_toolkit"] = toolkit
    return SimpleNamespace(id=kb_id, tenant_id=_T, parser_config=cfg)


def _resolve(monkeypatch, kbs):
    from api.db.services import knowledgebase_service, llm_service

    monkeypatch.setattr(settings, "DOC_ENGINE_QDRANT", True)
    monkeypatch.setattr(knowledgebase_service.KnowledgebaseService, "get_by_ids", lambda ids: kbs)
    monkeypatch.setattr(Dealer, "_resolve_vision_model_config", staticmethod(lambda tenant, cfg: {"llm_name": "M"}))
    monkeypatch.setattr(llm_service, "LLMBundle", lambda tenant, cfg: SimpleNamespace(tenant=tenant))
    parser_config, _, _ = asyncio.run(Dealer.__new__(Dealer)._resolve_vision_context([kb.id for kb in kbs]))
    return parser_config


@pytest.mark.parametrize("stages", [2, 3, None])
def test_c1_a_uniform_selection_keeps_the_datasets_own_config(monkeypatch, stages):
    kbs = [_kb(_A, stages), _kb(_B, stages)]
    parser_config = _resolve(monkeypatch, kbs)
    assert parser_config is kbs[0].parser_config
    assert VISION_GLOBAL_KB_ROUTING_KEY not in parser_config


@pytest.mark.parametrize("order", [(_A, _B), (_B, _A)])
def test_c2_a_mixed_selection_carries_each_datasets_answer_in_both_orders(monkeypatch, order):
    by_id = {_A: _kb(_A, 3), _B: _kb(_B, 2)}
    kbs = [by_id[k] for k in order]
    parser_config = _resolve(monkeypatch, kbs)
    assert parser_config[VISION_GLOBAL_KB_ROUTING_KEY] == {_A: True, _B: False}
    assert VISION_GLOBAL_KB_ROUTING_KEY not in kbs[0].parser_config, "the dataset's stored config is not written to"


def test_c3_three_stages_without_the_toolkit_is_no_cascade(monkeypatch):
    parser_config = _resolve(monkeypatch, [_kb(_A, 3, toolkit=False), _kb(_B, 3), _kb(_C)])
    assert parser_config[VISION_GLOBAL_KB_ROUTING_KEY] == {_A: False, _B: True, _C: False}


class _Store:
    """Records every search; answers with the hits registered for the search's first collection."""

    def __init__(self, hits=None):
        self.calls, self.hits = [], hits or {}

    def search(self, fields, hl, cond, match, order, off, lim, idx, kbs):
        extra = match[0].extra_options or {}
        self.calls.append({"collections": list(idx), "kb_ids": list(kbs), "global": extra.get("global_vector"), "limit": lim})
        return {"rows": self.hits.get(idx[0], [])}

    def merge_search_results(self, results, limit):
        self.merges = getattr(self, "merges", 0) + 1
        return {"rows": sorted((row for res in results for row in res["rows"]), key=lambda row: -row["_score"])[:limit]}

    def get_doc_ids(self, res):
        return [row["id"] for row in res["rows"]]

    def get_fields(self, res, fields):
        return {row["id"]: row for row in res["rows"]}


_BUNDLE = SimpleNamespace(encode_visual_query=lambda _q: ([[0.1, 0.2]], None), pool_multivector=lambda _mv: [0.7, 0.8])


def _branch(monkeypatch, parser_config, kb_ids, store=None, toolkit=True):
    monkeypatch.setattr(search_module, "is_toolkit_available", lambda: toolkit)
    dealer = Dealer.__new__(Dealer)
    dealer.dataStore = store or _Store()

    async def run():
        return await dealer._vision_branch_candidates("q", [_T], list(kb_ids), parser_config, _BUNDLE, None, None)

    vision, _sparse, _mv = asyncio.run(run())
    return dealer.dataStore, vision


@pytest.mark.parametrize("stages, global_vector", [(2, None), (3, [0.7, 0.8])])
def test_b1_b2_without_routing_one_search_follows_the_config(monkeypatch, stages, global_vector):
    store, _ = _branch(monkeypatch, {"vision_search_stages": stages}, [_A, _B])
    assert store.calls == [{"collections": [_name(_A), _name(_B), _name()], "kb_ids": [_A, _B], "global": global_vector, "limit": 20}]


@pytest.mark.parametrize("order", [(_A, _B), (_B, _A)])
def test_b3_a_mixed_selection_searches_each_group_with_its_own_stages(monkeypatch, order):
    # The config's own stages name the FIRST dataset's value in each order; the routing decides.
    first_stages = 3 if order[0] == _A else 2
    store, _ = _branch(monkeypatch, {"vision_search_stages": first_stages, VISION_GLOBAL_KB_ROUTING_KEY: {_A: True, _B: False}}, order)
    assert store.calls == [
        {"collections": [_name(_A), _name()], "kb_ids": [_A], "global": [0.7, 0.8], "limit": 20},
        {"collections": [_name(_B), _name()], "kb_ids": [_B], "global": None, "limit": 20},
    ]


def test_b4_a_dataset_without_vision_is_searched_with_the_two_stage_group(monkeypatch):
    store, _ = _branch(monkeypatch, {VISION_GLOBAL_KB_ROUTING_KEY: {_A: True, _B: False}}, [_C, _A, _B])
    assert [(call["kb_ids"], call["global"] is not None) for call in store.calls] == [([_A], True), ([_C, _B], False)]


def test_b5_without_the_toolkit_a_mixed_selection_is_one_two_stage_search(monkeypatch):
    store, _ = _branch(monkeypatch, {VISION_GLOBAL_KB_ROUTING_KEY: {_A: True, _B: False}}, [_A, _B], toolkit=False)
    assert store.calls == [{"collections": [_name(_A), _name(_B), _name()], "kb_ids": [_A, _B], "global": None, "limit": 20}]


def _hit(hit_id, score, kb):
    return {"id": hit_id, "_score": score, "kb_id": kb, "doc_id": f"doc-{hit_id}", "page_num_int": 1, "img_id": f"img-{hit_id}"}


def test_b6_the_hits_of_both_searches_are_merged_by_score_and_cut_to_topk(monkeypatch):
    store = _Store({_name(_A): [_hit("a1", 9.0, _A), _hit("a2", 3.0, _A), _hit("a3", 1.0, _A)],
                    _name(_B): [_hit("b1", 8.0, _B), _hit("b2", 4.0, _B), _hit("b3", 2.0, _B)]})
    config = {"vision_topk": 4, "vision_candidate_k": 4, VISION_GLOBAL_KB_ROUTING_KEY: {_A: True, _B: False}}
    _, vision = _branch(monkeypatch, config, [_A, _B], store=store)
    assert [c["id"] for c in vision] == ["a1", "b1", "b2", "a2"]


def test_b7_one_search_keeps_the_store_order(monkeypatch):
    store = _Store({_name(_A): [_hit("a2", 3.0, _A), _hit("a1", 9.0, _A)]})
    _, vision = _branch(monkeypatch, {"vision_search_stages": 3}, [_A], store=store)
    assert [c["id"] for c in vision] == ["a2", "a1"]
    assert not hasattr(store, "merges"), "one search is not merged"


def _response(*hits, total=None):
    return {"hits": {"total": {"value": len(hits) if total is None else total},
                     "hits": [{"_id": i, "_score": s, "_source": {"kb_id": kb}} for i, s, kb in hits]}}


def test_b8_the_store_merges_on_each_hits_own_score(monkeypatch):
    """A point held by a dataset's own collection AND the legacy one comes back twice from one search. The
    id-keyed accessors give both hits one score; the merge must rank the stronger hit by its own (sol r1)."""
    conn = _LOADER._load_qdrant_module(monkeypatch).QdrantConnection()
    merged = conn.merge_search_results([_response(("p", 0.9, _A), ("p", 0.2, _A)), _response(("x", 0.8, _B), ("y", 0.7, _B))], 2)
    assert [(h["_id"], h["_score"]) for h in merged["hits"]["hits"]] == [("p", 0.9), ("x", 0.8)]
    assert conn.get_doc_ids(merged) == ["p", "x"] and conn.get_total(merged) == 4
    tie = conn.merge_search_results([_response(("a", 0.5, _A)), _response(("b", 0.5, _B))], 2)
    assert conn.get_doc_ids(tie) == ["a", "b"], "equal scores keep the order of the searches"
    assert conn.merge_search_results([_response(("a", 0.5, _A))], 0)["hits"]["hits"] == []
    # The total is the searches' own candidate windows, not the cut lists (sol r2).
    windows = conn.merge_search_results([_response(("a", 0.5, _A), total=40), _response(("b", 0.4, _B), total=5)], 1)
    assert conn.get_total(windows) == 45


# E1: through the real connector. Both collections hold the global vector (B was built at 3 and set back to 2).
_HERE = Path(__file__).resolve().parent
_SPEC = importlib.util.spec_from_file_location("_rc266_qdrant_loader", _HERE.parent / "utils" / "test_qdrant_conn.py")
_LOADER = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(_LOADER)


@pytest.mark.parametrize("order", [(_A, _B), (_B, _A)])
def test_e1_each_collection_gets_its_own_datasets_request(monkeypatch, order):
    module = _LOADER._load_qdrant_module(monkeypatch)
    conn = module.QdrantConnection()
    existing = {_name(_A), _name(_B)}
    queries = {}
    schema = SimpleNamespace(config=SimpleNamespace(params=SimpleNamespace(
        vectors={v: object() for v in ("vision_dense", "vision_late", "vision_global")}, sparse_vectors={})))
    monkeypatch.setattr(conn, "index_exist", lambda name, *_a, **_k: name in existing)
    # Invariant 315: search checks existence through the strict check, not index_exist.
    monkeypatch.setattr(conn, "_collection_exists_strict", lambda name: name in existing)
    monkeypatch.setattr(conn.client, "get_collection", lambda name: schema)
    monkeypatch.setattr(conn.client, "query_points",
                        lambda **kw: queries.setdefault(kw["collection_name"], []).append(kw) or SimpleNamespace(points=[]))

    by_id = {_A: _kb(_A, 3), _B: _kb(_B, 2)}
    parser_config = _resolve(monkeypatch, [by_id[k] for k in order])
    _branch(monkeypatch, parser_config, order, store=conn)

    assert set(queries) == existing and all(len(calls) == 1 for calls in queries.values())
    cascade, plain = queries[_name(_A)][0]["prefetch"], queries[_name(_B)][0]["prefetch"]
    assert len(cascade) == 2 and cascade[0].prefetch.using == "vision_global", "the 3-stage dataset gets the cascade"
    assert len(plain) == 1 and plain[0].prefetch is None and "vision_global" not in repr(plain), "the 2-stage dataset does not"
