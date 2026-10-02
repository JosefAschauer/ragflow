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
import sys
import types

import pytest

from common.doc_store.doc_store_base import MatchSparseExpr, MatchTextExpr, SparseVector
from rag.nlp import search as search_module


@pytest.fixture(autouse=True)
def _bypass_prune_deleted_chunks(monkeypatch):
    async def _passthrough(self, sres):
        return sres

    monkeypatch.setattr(search_module.Dealer, "_prune_deleted_chunks", _passthrough)


def test_selected_vision_measurements_are_additive_and_do_not_change_identity():
    dealer = search_module.Dealer.__new__(search_module.Dealer)
    original = {"chunk_id": "canonical", "doc_id": "doc", "image_id": "crop", "content_with_weight": "OCR",
                "positions": [(1, 1, 20, 3, 40)], "source_pdf_sha256": "old"}
    payload = {"img_id": "crop", "content_with_weight": "OCR", "position_int": [(1, 1, 20, 3, 40)],
               "source_pdf_sha256": "a" * 64, "source_region_provenance": {"kind": "ocr", "version": 1}}
    result = dealer._apply_vision_payload(original, payload)
    for key in ("chunk_id", "doc_id", "image_id", "content_with_weight", "positions"):
        assert result[key] == original[key]
    assert result["source_pdf_sha256"] == "a" * 64
    assert result["source_region_provenance"] == payload["source_region_provenance"]
    result["source_region_provenance"]["kind"] = "changed"
    assert payload["source_region_provenance"]["kind"] == "ocr"
    legacy = dealer._apply_vision_payload(result, {"img_id": "legacy", "content_with_weight": "legacy OCR"})
    assert legacy["source_pdf_sha256"] is None
    assert legacy["source_region_provenance"] is None


def test_page_payload_keeps_the_cited_chunks_own_text_for_the_citation():
    """A page payload's text joins every chunk touching the page, so it opens with a neighbour's
    paragraph; the ranked chunk keeps its own text for the citation while the prompt reads the page."""
    dealer = search_module.Dealer.__new__(search_module.Dealer)
    ranked = {"chunk_id": "cited", "doc_id": "doc", "image_id": "", "content_with_weight": "Own paragraph."}
    page = {"img_id": "kb-page47", "content_with_weight": "Spill-over from page 46.\nOwn paragraph.",
            "position_int": [(47, 0, 0, 0, 0)], search_module.VISION_SCOPE_FIELD: "page"}
    merged = dealer._apply_vision_payload(ranked, page)
    assert merged["content_with_weight"] == page["content_with_weight"]
    assert merged[search_module.CITED_CONTENT_FIELD] == "Own paragraph."
    assert dealer._apply_vision_payload(merged, page)[search_module.CITED_CONTENT_FIELD] == "Own paragraph."
    # A page hit hydrated from the page point itself has no other text to show.
    self_hit = dict(ranked, content_with_weight=page["content_with_weight"])
    assert search_module.CITED_CONTENT_FIELD not in dealer._apply_vision_payload(self_hit, page)
    # Region evidence brings its own crop and OCR; the page companion must not survive it.
    region = {"img_id": "kb-region", "content_with_weight": "Region OCR.", search_module.VISION_SCOPE_FIELD: "region"}
    assert search_module.CITED_CONTENT_FIELD not in dealer._apply_vision_payload(merged, region)


class _FakeQueryer:
    def question(self, text, min_match=0.3):
        return MatchTextExpr(["content_ltks^2"], text, 100, {"original_query": text, "minimum_should_match": min_match}), ["alpha"]

    def hybrid_similarity(self, *_args, **_kwargs):
        return [0.1, 0.9], [0.1, 0.9], [0.1, 0.9]

    def token_similarity(self, *_args, **_kwargs):
        return [0.1, 0.9]


class _FakeStore:
    def __init__(self):
        self.last_match_expressions = None

    def search(self, _src, _highlight_fields, _filters, match_expressions, *_args, **_kwargs):
        self.last_match_expressions = match_expressions
        return {
            "hits": {
                "total": {"value": 1},
                "hits": [
                    {
                        "_id": "doc-1",
                        "_score": 0.9,
                        "_source": {
                            "content_ltks": "alpha",
                            "content_with_weight": "alpha",
                            "kb_id": "kb-1",
                            "doc_id": "doc-1",
                            "docnm_kwd": "Doc 1",
                            "q_2_vec": [1.0, 0.0],
                        },
                    }
                ],
            }
        }

    @staticmethod
    def get_total(res):
        return res["hits"]["total"]["value"]

    @staticmethod
    def get_scores(res):
        return {h["_id"]: h["_score"] for h in res["hits"]["hits"]}

    @staticmethod
    def get_doc_ids(res):
        return [hit["_id"] for hit in res["hits"]["hits"]]

    @staticmethod
    def get_highlight(_res, _keywords, _field_name):
        return {}

    @staticmethod
    def get_aggregation(_res, _field_name):
        return []

    @staticmethod
    def get_fields(res, fields):
        result = {}
        for hit in res["hits"]["hits"]:
            result[hit["_id"]] = {field: hit["_source"].get(field) for field in fields if field in hit["_source"]}
            result[hit["_id"]]["_score"] = hit["_score"]
        return result


class _DenseOnlyEmbeddingModel:
    max_length = 8192

    @staticmethod
    def encode_queries(_text):
        return [1.0, 0.0], 0

    @staticmethod
    def supports_sparse():
        return False


class _HybridEmbeddingModel(_DenseOnlyEmbeddingModel):
    @staticmethod
    def supports_sparse():
        return True

    @staticmethod
    def encode_sparse_queries(_text):
        return SparseVector(indices=[7], values=[1.0]), 0


class _RerankMarker:
    @staticmethod
    def similarity(_query, texts):
        return [0.0 for _ in texts], 0


class _EmptyQueryer:
    @staticmethod
    def question(_text, min_match=0.3):
        return None, []


def test_empty_vision_companion_fields_do_not_erase_text_companion_metadata(monkeypatch):
    monkeypatch.setattr(search_module.query, "FulltextQueryer", _EmptyQueryer)
    dealer = search_module.Dealer(_FakeStore())
    ranked = {
        "display_image_id": "display-from-text",
        "display_positions": [[3, 5, 100, 8, 40]],
        "artifact_label": "Magnoliae Flos",
        "artifact_relation": "preceding_section_header",
        "artifact_relation_ver": 1,
        "artifact_boundary_json": '[{"rule":"exclusive_peer_heading_boundary"}]',
    }
    vision = {
        "payload": {
            "display_img_id": "",
            "display_position_int": [],
            "artifact_label": "",
            "artifact_relation": "",
            "artifact_relation_ver": None,
        }
    }

    merged = dealer._merge_vision_payload_into_ranked_chunk(ranked, vision, {})

    assert merged["display_image_id"] == "display-from-text"
    assert merged["display_positions"] == [[3, 5, 100, 8, 40]]
    assert merged["artifact_label"] == "Magnoliae Flos"
    assert merged["artifact_relation"] == "preceding_section_header"
    assert merged["artifact_relation_ver"] == 1
    assert merged["artifact_boundary_json"] == ranked["artifact_boundary_json"]


@pytest.mark.asyncio
async def test_retrieval_propagates_candidate_total_and_aggregation_scope(monkeypatch):
    monkeypatch.setattr(search_module.query, "FulltextQueryer", _FakeQueryer)
    dealer = search_module.Dealer(_FakeStore())

    async def _search(*_args, **_kwargs):
        return search_module.Dealer.SearchResult(
            total=0,
            ids=[],
            field={},
            highlight={},
            aggregation=[],
            total_relation="gte",
            total_scope="candidate_window",
            aggregation_scope="candidate_window",
        )

    async def _no_vision(_kb_ids):
        return None, None, None

    monkeypatch.setattr(dealer, "search", _search)
    monkeypatch.setattr(dealer, "_resolve_vision_context", _no_vision)
    result = await dealer.retrieval(
        question="alpha",
        embd_mdl=_DenseOnlyEmbeddingModel(),
        tenant_ids=["tenant-1"],
        kb_ids=["kb-1"],
        page=1,
        page_size=5,
    )

    assert result["total"] == 0
    assert result["total_relation"] == "gte"
    assert result["total_scope"] == "candidate_window"
    assert result["aggregation_scope"] == "candidate_window"


@pytest.mark.asyncio
async def test_vision_retrieval_can_rescue_zero_text_hits(monkeypatch):
    monkeypatch.setattr(search_module.settings, "DOC_ENGINE_QDRANT", True, raising=False)
    monkeypatch.setattr(search_module.settings, "DOC_ENGINE_INFINITY", False, raising=False)
    monkeypatch.setattr(search_module.query, "FulltextQueryer", _FakeQueryer)
    dealer = search_module.Dealer(_FakeStore())

    async def _empty_search(*_args, **_kwargs):
        return search_module.Dealer.SearchResult(
            total=0,
            ids=[],
            query_vector=[1.0, 0.0],
            field={},
            highlight={},
            aggregation=[],
            keywords=[],
            backend_ranked=True,
        )

    async def _vision_context(_kb_ids):
        return {"enable_vision_rag": True}, object(), None

    seen = {}

    async def _vision_branch(**kwargs):
        seen["text_candidates"] = kwargs["text_candidates"]
        return [
            {
                "ranked_chunk": {
                    "chunk_id": "vision-only",
                    "content_with_weight": "visual evidence",
                    "doc_id": "doc-vision",
                    "docnm_kwd": "Vision Doc",
                }
            }
        ]

    monkeypatch.setattr(dealer, "search", _empty_search)
    monkeypatch.setattr(dealer, "_resolve_vision_context", _vision_context)
    monkeypatch.setattr(dealer, "_apply_vision_branch", _vision_branch)

    result = await dealer.retrieval(
        question="visual-only fact",
        embd_mdl=_DenseOnlyEmbeddingModel(),
        tenant_ids=["tenant-1"],
        kb_ids=["kb-1"],
        page=1,
        page_size=5,
        aggs=True,
        rank_feature={},
    )

    assert seen["text_candidates"] == []
    assert result["total"] == 1
    assert [chunk["chunk_id"] for chunk in result["chunks"]] == ["vision-only"]
    assert result["doc_aggs"] == [{"doc_name": "Vision Doc", "doc_id": "doc-vision", "count": 1}]


class _VisionSparseStore(_FakeStore):
    def search(self, _src, _highlight_fields, _filters, match_expressions, *_args, **_kwargs):
        self.last_match_expressions = match_expressions
        return {
            "hits": {
                "total": {"value": 1},
                "hits": [
                    {
                        "_id": "vision-sparse-1",
                        "_score": 0.6,
                        "_source": {
                            "doc_id": "doc-2",
                            "docnm_kwd": "Doc 2",
                            "kb_id": "kb-1",
                            "img_id": "img-2",
                            "page_num_int": [2],
                            "content_with_weight": "page sparse candidate",
                            "content_ltks": "page sparse candidate",
                            "source_chunk_ids_kwd": ["doc-2-chunk-a"],
                            "vision_scope_kwd": "page",
                            "doc_type_kwd": "vision_page",
                        },
                    }
                ],
            }
        }


@pytest.mark.asyncio
async def test_qdrant_search_uses_sparse_rrf_when_available(monkeypatch):
    monkeypatch.setattr(search_module.settings, "DOC_ENGINE_QDRANT", True, raising=False)
    monkeypatch.setattr(search_module.settings, "DOC_ENGINE_INFINITY", False, raising=False)
    monkeypatch.setattr(search_module.query, "FulltextQueryer", _FakeQueryer)

    async def _thread_pool_exec(func, *args, **kwargs):
        return func(*args, **kwargs)

    monkeypatch.setattr(search_module, "thread_pool_exec", _thread_pool_exec)

    store = _FakeStore()
    dealer = search_module.Dealer(store)

    result = await dealer.search(
        {"question": "alpha", "page": 1, "size": 5, "topk": 5, "similarity": 0.1},
        "ragflow_tenant",
        ["kb-1"],
        emb_mdl=_HybridEmbeddingModel(),
    )

    assert any(isinstance(expr, MatchSparseExpr) for expr in store.last_match_expressions)
    assert store.last_match_expressions[-1].method == "rrf"
    assert result.backend_ranked is True
    assert result.query_sparse_vector.indices == [7]


@pytest.mark.asyncio
async def test_qdrant_keyword_query_with_no_text_expression_returns_empty_without_crashing(monkeypatch):
    monkeypatch.setattr(search_module.settings, "DOC_ENGINE_QDRANT", True, raising=False)
    monkeypatch.setattr(search_module.query, "FulltextQueryer", _EmptyQueryer)

    store = _FakeStore()
    dealer = search_module.Dealer(store)
    result = await dealer.search(
        {"question": "，。！？", "page": 1, "size": 5, "topk": 5},
        "ragflow_tenant",
        ["kb-1"],
        emb_mdl=None,
    )

    assert result.total == 0
    assert result.ids == []
    assert store.last_match_expressions is None


@pytest.mark.asyncio
async def test_qdrant_keyword_query_never_sends_none_match_expression(monkeypatch):
    monkeypatch.setattr(search_module.settings, "DOC_ENGINE_QDRANT", True, raising=False)
    monkeypatch.setattr(search_module.query, "FulltextQueryer", _EmptyQueryer)
    monkeypatch.setattr(
        search_module,
        "build_text_lexical_query",
        lambda *_args, **_kwargs: SparseVector(indices=[7], values=[1.0]),
    )

    store = _FakeStore()
    dealer = search_module.Dealer(store)
    await dealer.search(
        {"question": "，。！？", "page": 1, "size": 5, "topk": 5},
        "ragflow_tenant",
        ["kb-1"],
        emb_mdl=None,
    )

    assert len(store.last_match_expressions) == 1
    assert isinstance(store.last_match_expressions[0], MatchSparseExpr)


@pytest.mark.asyncio
async def test_non_qdrant_keyword_query_with_no_text_expression_returns_empty_without_search(monkeypatch):
    monkeypatch.setattr(search_module.settings, "DOC_ENGINE_QDRANT", False, raising=False)
    monkeypatch.setattr(search_module.query, "FulltextQueryer", _EmptyQueryer)

    store = _FakeStore()
    dealer = search_module.Dealer(store)
    result = await dealer.search(
        {"question": "，。！？", "page": 1, "size": 5, "topk": 5},
        "ragflow_tenant",
        ["kb-1"],
        emb_mdl=None,
    )

    assert result.total == 0
    assert result.ids == []
    assert store.last_match_expressions is None


def test_resolve_vision_model_config_prefers_model_name(monkeypatch):
    """Name first: the stored model name is the KB's current selection;
    tenant_vision_retrieval_id is a legacy tenant_llm id that may be a stale
    snapshot and is only a fallback when no name is stored."""
    by_id_calls = []
    by_name_calls = []
    fake_module = types.ModuleType("api.db.joint_services.tenant_model_service")
    fake_module.get_model_config_by_id = (
        lambda tenant_id, model_type, model_id: by_id_calls.append((tenant_id, model_type, model_id))
        or {"id": model_id}
    )
    fake_module.get_vision_model_config_by_name = lambda tenant_id, model_type, model_name: by_name_calls.append((tenant_id, model_name)) or {"id": 999}

    monkeypatch.setitem(sys.modules, "api.db.joint_services.tenant_model_service", fake_module)

    model_config = search_module.Dealer._resolve_vision_model_config(
        "tenant-1",
        {
            "tenant_vision_retrieval_id": 22,
            "vision_retrieval_id": "shared-runtime@VLLM",
        },
    )

    assert model_config["id"] == 999
    assert by_name_calls == [("tenant-1", "shared-runtime@VLLM")]
    assert by_id_calls == []

    model_config = search_module.Dealer._resolve_vision_model_config(
        "tenant-1",
        {"tenant_vision_retrieval_id": 22},
    )

    assert model_config["id"] == "22"
    assert len(by_id_calls) == 1
    assert by_id_calls[0][0] == "tenant-1"
    assert str(by_id_calls[0][1]) == "vision_retrieval"
    assert by_id_calls[0][2] == "22"


@pytest.mark.asyncio
async def test_vision_branch_candidates_raises_when_late_interaction_fails(monkeypatch):
    monkeypatch.setattr(search_module.query, "FulltextQueryer", _FakeQueryer)

    async def _thread_pool_exec(func, *args, **kwargs):
        return func(*args, **kwargs)

    monkeypatch.setattr(search_module, "thread_pool_exec", _thread_pool_exec)

    class _BrokenVisionBundle:
        @staticmethod
        def encode_visual_query(_question):
            raise RuntimeError("late interaction unavailable")

    class _SparseModel:
        @staticmethod
        def encode_queries(_question):
            return SparseVector(indices=[1], values=[1.0]), 0

    dealer = search_module.Dealer(_VisionSparseStore())

    with pytest.raises(RuntimeError, match="Vision late-interaction branch failed"):
        await dealer._vision_branch_candidates(
            "alpha",
            ["tenant-1"],
            ["kb-1"],
            {
                "vision_topk": 5,
                "vision_candidate_k": 8,
                "vision_sparse_topk": 5,
            },
            _BrokenVisionBundle(),
            _SparseModel(),
            None,
        )


@pytest.mark.asyncio
async def test_qdrant_search_falls_back_to_dense_only_when_sparse_disabled(monkeypatch):
    monkeypatch.setattr(search_module.settings, "DOC_ENGINE_QDRANT", True, raising=False)
    monkeypatch.setattr(search_module.settings, "DOC_ENGINE_INFINITY", False, raising=False)
    monkeypatch.setattr(search_module.query, "FulltextQueryer", _FakeQueryer)

    async def _thread_pool_exec(func, *args, **kwargs):
        return func(*args, **kwargs)

    monkeypatch.setattr(search_module, "thread_pool_exec", _thread_pool_exec)

    store = _FakeStore()
    dealer = search_module.Dealer(store)

    result = await dealer.search(
        {"question": "alpha", "page": 1, "size": 5, "topk": 5, "similarity": 0.1},
        "ragflow_tenant",
        ["kb-1"],
        emb_mdl=_DenseOnlyEmbeddingModel(),
    )

    assert not any(isinstance(expr, MatchSparseExpr) for expr in store.last_match_expressions)
    assert store.last_match_expressions[-1].method == "weighted_sum"
    assert result.backend_ranked is False


@pytest.mark.asyncio
async def test_retrieval_uses_top_k_as_explicit_rerank_window(monkeypatch):
    """When a reranker is enabled, top_k is the explicit candidate budget.
    A hidden provider-safe cap would drop candidates before a local reranker
    such as Jina M0 can score them.
    """
    monkeypatch.setattr(search_module.settings, "DOC_ENGINE_QDRANT", True, raising=False)
    monkeypatch.setattr(search_module.settings, "DOC_ENGINE_INFINITY", False, raising=False)
    monkeypatch.setattr(search_module.query, "FulltextQueryer", _FakeQueryer)

    dealer = search_module.Dealer(_FakeStore())
    seen_req = {}

    async def _fake_search(req, *_args, **_kwargs):
        seen_req.update(req)
        return search_module.Dealer.SearchResult(
            total=0,
            ids=[],
            query_vector=[],
            field={},
            highlight={},
            aggregation=[],
            keywords=[],
            backend_ranked=True,
        )

    monkeypatch.setattr(dealer, "search", _fake_search)

    async def _no_vision(_kb_ids):
        return None, None, None

    monkeypatch.setattr(dealer, "_resolve_vision_context", _no_vision)

    await dealer.retrieval(
        question="alpha",
        embd_mdl=_HybridEmbeddingModel(),
        tenant_ids=["tenant-1"],
        kb_ids=["kb-1"],
        page=1,
        page_size=6,
        similarity_threshold=0.0,
        vector_similarity_weight=0.7,
        top=200,
        rerank_mdl=_RerankMarker(),
        aggs=False,
        rank_feature={},
    )

    assert seen_req["size"] == 200


@pytest.mark.asyncio
async def test_qdrant_retrieval_preserves_backend_rrf_scores(monkeypatch):
    monkeypatch.setattr(search_module.settings, "DOC_ENGINE_QDRANT", True, raising=False)
    monkeypatch.setattr(search_module.settings, "DOC_ENGINE_INFINITY", False, raising=False)
    monkeypatch.setattr(search_module.query, "FulltextQueryer", _FakeQueryer)

    dealer = search_module.Dealer(_FakeStore())

    async def _fake_search(*_args, **_kwargs):
        return search_module.Dealer.SearchResult(
            total=2,
            ids=["doc-2", "doc-1"],
            query_vector=[1.0, 0.0],
            field={
                "doc-2": {
                    "_score": 0.9,
                    "content_ltks": "alpha",
                    "content_with_weight": "alpha second",
                    "kb_id": "kb-1",
                    "doc_id": "doc-2",
                    "docnm_kwd": "Doc 2",
                    "q_2_vec": [0.8, 0.2],
                    "position_int": [],
                },
                "doc-1": {
                    "_score": 0.5,
                    "content_ltks": "alpha alpha alpha",
                    "content_with_weight": "alpha first",
                    "kb_id": "kb-1",
                    "doc_id": "doc-1",
                    "docnm_kwd": "Doc 1",
                    "q_2_vec": [1.0, 0.0],
                    "position_int": [],
                },
            },
            highlight={},
            aggregation=[],
            keywords=["alpha"],
            backend_ranked=True,
        )

    monkeypatch.setattr(dealer, "search", _fake_search)
    async def _no_vision(_kb_ids):
        return None, None, None

    monkeypatch.setattr(dealer, "_resolve_vision_context", _no_vision)

    result = await dealer.retrieval(
        question="alpha",
        embd_mdl=_HybridEmbeddingModel(),
        tenant_ids=["tenant-1"],
        kb_ids=["kb-1"],
        page=1,
        page_size=2,
        similarity_threshold=0.0,
        vector_similarity_weight=0.7,
        top=5,
        rerank_mdl=None,
        aggs=False,
        rank_feature={},
    )

    assert [chunk["chunk_id"] for chunk in result["chunks"]] == ["doc-2", "doc-1"]


@pytest.mark.asyncio
async def test_qdrant_retrieval_fuses_vision_branch_and_hydrates_text(monkeypatch):
    monkeypatch.setattr(search_module.settings, "DOC_ENGINE_QDRANT", True, raising=False)
    monkeypatch.setattr(search_module.settings, "DOC_ENGINE_INFINITY", False, raising=False)
    monkeypatch.setattr(search_module.query, "FulltextQueryer", _FakeQueryer)

    dealer = search_module.Dealer(_FakeStore())

    async def _fake_search(*_args, **_kwargs):
        return search_module.Dealer.SearchResult(
            total=1,
            ids=["doc-1"],
            query_vector=[1.0, 0.0],
            field={
                "doc-1": {
                    "_score": 0.3,
                    "content_ltks": "alpha",
                    "content_with_weight": "text branch candidate",
                    "kb_id": "kb-1",
                    "doc_id": "doc-1",
                    "docnm_kwd": "Doc 1",
                    "q_2_vec": [1.0, 0.0],
                    "page_num_int": [1],
                    "position_int": [],
                    "img_id": "",
                },
            },
            highlight={},
            aggregation=[],
            keywords=["alpha"],
            backend_ranked=False,
        )

    async def _fake_resolve_vision_context(_kb_ids):
        return {"vision_rrf_k": 60, "vision_rrf_weights": "0.2,0.2,0.6"}, object(), None

    async def _fake_vision_branch(*_args, **_kwargs):
        return (
            [
                {
                    "id": "vision-page-1",
                    "candidate_key": "doc-2::1",
                    "source": "vision",
                    "payload": {
                        "doc_id": "doc-2",
                        "docnm_kwd": "Doc 2",
                        "kb_id": "kb-1",
                        "img_id": "imagetemps-vision-page-1",
                        "page_num_int": [1],
                        "content_with_weight": "vision page proxy",
                        "content_ltks": "vision page proxy",
                        "source_chunk_ids_kwd": ["doc-2-chunk-a"],
                        "doc_type_kwd": "vision_page",
                    },
                }
            ],
            [],
            None,
        )

    async def _fake_fetch_chunks(*_args, **_kwargs):
        return {
            "doc-2-chunk-a": {
                "content_ltks": "hydrated content",
                "content_with_weight": "hydrated content from page",
                "kb_id": "kb-1",
                "doc_id": "doc-2",
                "docnm_kwd": "Doc 2",
                "img_id": "",
                "important_kwd": [],
                "position_int": [],
                "page_num_int": [1],
                "doc_type_kwd": "",
                "mom_id": "",
            }
        }

    monkeypatch.setattr(dealer, "search", _fake_search)
    monkeypatch.setattr(dealer, "rerank", lambda *_args, **_kwargs: ([0.3], [0.3], [0.3]))
    monkeypatch.setattr(dealer, "_resolve_vision_context", _fake_resolve_vision_context)
    monkeypatch.setattr(dealer, "_vision_branch_candidates", _fake_vision_branch)
    monkeypatch.setattr(dealer, "_fetch_text_chunks_by_ids", _fake_fetch_chunks)

    result = await dealer.retrieval(
        question="alpha",
        embd_mdl=_DenseOnlyEmbeddingModel(),
        tenant_ids=["tenant-1"],
        kb_ids=["kb-1"],
        page=1,
        page_size=2,
        similarity_threshold=0.0,
        vector_similarity_weight=0.7,
        top=5,
        rerank_mdl=None,
        aggs=False,
        rank_feature={},
    )

    assert result["total"] == 2
    assert result["chunks"][0]["chunk_id"] == "doc-2-chunk-a"
    assert result["chunks"][0]["image_id"] == "imagetemps-vision-page-1"
    # The selected page image owns its OCR; source-chunk hydration supplies
    # attribution metadata, not unrelated text for that crop.
    assert result["chunks"][0]["content_with_weight"] == "vision page proxy"
    assert result["chunks"][0]["modality"] == "vision"
    assert result["chunks"][0]["source_branch"] == "vision"


@pytest.mark.asyncio
async def test_qdrant_retrieval_marks_text_hit_for_vision_answer_expansion(monkeypatch):
    monkeypatch.setattr(search_module.settings, "DOC_ENGINE_QDRANT", True, raising=False)
    monkeypatch.setattr(search_module.settings, "DOC_ENGINE_INFINITY", False, raising=False)
    monkeypatch.setattr(search_module.query, "FulltextQueryer", _FakeQueryer)

    dealer = search_module.Dealer(_FakeStore())

    async def _fake_search(*_args, **_kwargs):
        return search_module.Dealer.SearchResult(
            total=1,
            ids=["doc-2-chunk-a"],
            query_vector=[1.0, 0.0],
            field={
                "doc-2-chunk-a": {
                    "_score": 0.9,
                    "content_ltks": "text chunk candidate",
                    "content_with_weight": "text chunk candidate",
                    "kb_id": "kb-1",
                    "doc_id": "doc-2",
                    "docnm_kwd": "Doc 2",
                    "q_2_vec": [1.0, 0.0],
                    "page_num_int": [1],
                    "position_int": [],
                    "img_id": "",
                },
            },
            highlight={},
            aggregation=[],
            keywords=["alpha"],
            backend_ranked=False,
        )

    async def _fake_resolve_vision_context(_kb_ids):
        return {"vision_rrf_k": 60, "vision_rrf_weights": "0.6,0.2,0.2"}, object(), None

    async def _fake_vision_branch(*_args, **_kwargs):
        return (
            [
                {
                    "id": "vision-page-1",
                    "candidate_key": "doc-2::1",
                    "source": "vision",
                    "payload": {
                        "doc_id": "doc-2",
                        "docnm_kwd": "Doc 2",
                        "kb_id": "kb-1",
                        "img_id": "imagetemps-vision-page-1",
                        "page_num_int": [1],
                        "content_with_weight": "vision page proxy",
                        "content_ltks": "vision page proxy",
                        "source_chunk_ids_kwd": ["doc-2-chunk-a"],
                        "doc_type_kwd": "vision_page",
                    },
                }
            ],
            [],
            None,
        )

    async def _fake_fetch_chunks(*_args, **_kwargs):
        return {
            "doc-2-chunk-a": {
                "content_ltks": "text chunk candidate",
                "content_with_weight": "text chunk candidate",
                "kb_id": "kb-1",
                "doc_id": "doc-2",
                "docnm_kwd": "Doc 2",
                "img_id": "",
                "important_kwd": [],
                "position_int": [],
                "page_num_int": [1],
                "doc_type_kwd": "",
                "mom_id": "",
            }
        }

    monkeypatch.setattr(dealer, "search", _fake_search)
    monkeypatch.setattr(dealer, "rerank", lambda *_args, **_kwargs: ([0.9], [0.9], [0.9]))
    monkeypatch.setattr(dealer, "_resolve_vision_context", _fake_resolve_vision_context)
    monkeypatch.setattr(dealer, "_vision_branch_candidates", _fake_vision_branch)
    monkeypatch.setattr(dealer, "_fetch_text_chunks_by_ids", _fake_fetch_chunks)

    result = await dealer.retrieval(
        question="alpha",
        embd_mdl=_DenseOnlyEmbeddingModel(),
        tenant_ids=["tenant-1"],
        kb_ids=["kb-1"],
        page=1,
        page_size=2,
        similarity_threshold=0.0,
        vector_similarity_weight=0.7,
        top=5,
        rerank_mdl=None,
        aggs=False,
        rank_feature={},
    )

    assert result["chunks"][0]["chunk_id"] == "doc-2-chunk-a"
    assert result["chunks"][0]["image_id"] == "imagetemps-vision-page-1"
    assert result["chunks"][0]["vision_hit"] is True
    assert result["chunks"][0]["source_branch"] == "vision+text"


@pytest.mark.asyncio
async def test_qdrant_backend_rrf_threshold_does_not_drop_all_hits(monkeypatch):
    monkeypatch.setattr(search_module.settings, "DOC_ENGINE_QDRANT", True, raising=False)
    monkeypatch.setattr(search_module.settings, "DOC_ENGINE_INFINITY", False, raising=False)
    monkeypatch.setattr(search_module.query, "FulltextQueryer", _FakeQueryer)

    dealer = search_module.Dealer(_FakeStore())

    async def _fake_search(*_args, **_kwargs):
        return search_module.Dealer.SearchResult(
            total=2,
            ids=["doc-2", "doc-1"],
            query_vector=[1.0, 0.0],
            field={
                "doc-2": {
                    "_score": 0.03,
                    "content_ltks": "alpha",
                    "content_with_weight": "alpha second",
                    "kb_id": "kb-1",
                    "doc_id": "doc-2",
                    "docnm_kwd": "Doc 2",
                    "q_2_vec": [0.8, 0.2],
                    "position_int": [],
                },
                "doc-1": {
                    "_score": 0.02,
                    "content_ltks": "alpha alpha alpha",
                    "content_with_weight": "alpha first",
                    "kb_id": "kb-1",
                    "doc_id": "doc-1",
                    "docnm_kwd": "Doc 1",
                    "q_2_vec": [1.0, 0.0],
                    "position_int": [],
                },
            },
            highlight={},
            aggregation=[],
            keywords=["alpha"],
            backend_ranked=True,
        )

    async def _no_vision(_kb_ids):
        return None, None, None

    monkeypatch.setattr(dealer, "search", _fake_search)
    monkeypatch.setattr(dealer, "_resolve_vision_context", _no_vision)

    result = await dealer.retrieval(
        question="alpha",
        embd_mdl=_HybridEmbeddingModel(),
        tenant_ids=["tenant-1"],
        kb_ids=["kb-1"],
        page=1,
        page_size=2,
        similarity_threshold=0.2,
        vector_similarity_weight=0.7,
        top=5,
        rerank_mdl=None,
        aggs=False,
        rank_feature={},
    )

    assert [chunk["chunk_id"] for chunk in result["chunks"]] == ["doc-2", "doc-1"]


@pytest.mark.asyncio
async def test_qdrant_retrieval_keeps_region_candidates_when_requested(monkeypatch):
    monkeypatch.setattr(search_module.settings, "DOC_ENGINE_QDRANT", True, raising=False)
    monkeypatch.setattr(search_module.settings, "DOC_ENGINE_INFINITY", False, raising=False)
    monkeypatch.setattr(search_module.query, "FulltextQueryer", _FakeQueryer)

    dealer = search_module.Dealer(_FakeStore())

    async def _fake_search(*_args, **_kwargs):
        return search_module.Dealer.SearchResult(
            total=1,
            ids=["doc-2-chunk-a"],
            query_vector=[1.0, 0.0],
            field={
                "doc-2-chunk-a": {
                    "_score": 0.6,
                    "content_ltks": "figure alpha",
                    "content_with_weight": "Figure 2 alpha",
                    "kb_id": "kb-1",
                    "doc_id": "doc-2",
                    "docnm_kwd": "Doc 2",
                    "q_2_vec": [1.0, 0.0],
                    "page_num_int": [5],
                    "position_int": [(5, 10, 200, 30, 150)],
                    "img_id": "imagetemps-region-1",
                    "doc_type_kwd": "image",
                },
            },
            highlight={},
            aggregation=[],
            keywords=["alpha"],
            backend_ranked=False,
        )

    async def _fake_resolve_vision_context(_kb_ids):
        return {"vision_rrf_k": 60, "vision_rrf_weights": "0.2,0.2,0.6"}, object(), None

    async def _fake_vision_branch(*_args, **_kwargs):
        return (
            [
                {
                    "id": "vision-region-1",
                    "candidate_key": "doc-2::region::doc-2-chunk-a",
                    "source": "vision",
                    "payload": {
                        "doc_id": "doc-2",
                        "docnm_kwd": "Doc 2",
                        "kb_id": "kb-1",
                        "img_id": "imagetemps-region-1",
                        "page_num_int": [5],
                        "position_int": [(5, 10, 200, 30, 150)],
                        "content_with_weight": "Figure 2 alpha",
                        "content_ltks": "figure alpha",
                        "source_chunk_ids_kwd": ["doc-2-chunk-a"],
                        "doc_type_kwd": "image",
                        "vision_scope_kwd": "region",
                        "vision_region_chunk_id_kwd": "doc-2-chunk-a",
                    },
                }
            ],
            [],
            None,
        )

    async def _fake_fetch_chunks(*_args, **_kwargs):
        return {
            "doc-2-chunk-a": {
                "content_ltks": "figure alpha",
                "content_with_weight": "Figure 2 alpha",
                "kb_id": "kb-1",
                "doc_id": "doc-2",
                "docnm_kwd": "Doc 2",
                "img_id": "imagetemps-region-1",
                "important_kwd": [],
                "position_int": [(5, 10, 200, 30, 150)],
                "page_num_int": [5],
                "doc_type_kwd": "image",
                "mom_id": "",
            }
        }

    monkeypatch.setattr(dealer, "search", _fake_search)
    monkeypatch.setattr(dealer, "rerank", lambda *_args, **_kwargs: ([0.6], [0.6], [0.6]))
    monkeypatch.setattr(dealer, "_resolve_vision_context", _fake_resolve_vision_context)
    monkeypatch.setattr(dealer, "_vision_branch_candidates", _fake_vision_branch)
    monkeypatch.setattr(dealer, "_fetch_text_chunks_by_ids", _fake_fetch_chunks)

    result = await dealer.retrieval(
        question="show me the figure example",
        embd_mdl=_DenseOnlyEmbeddingModel(),
        tenant_ids=["tenant-1"],
        kb_ids=["kb-1"],
        page=1,
        page_size=2,
        similarity_threshold=0.0,
        vector_similarity_weight=0.7,
        top=5,
        rerank_mdl=None,
        aggs=False,
        rank_feature={},
        prefer_vision_regions=True,
    )

    assert result["chunks"][0]["chunk_id"] == "doc-2-chunk-a"
    assert result["chunks"][0]["image_id"] == "imagetemps-region-1"
    assert result["chunks"][0]["vision_scope"] == "region"
    assert result["chunks"][0]["positions"] == [(5, 10, 200, 30, 150)]


@pytest.mark.asyncio
async def test_qdrant_retrieval_preserves_page_unit_text_and_attached_region(monkeypatch):
    monkeypatch.setattr(search_module.settings, "DOC_ENGINE_QDRANT", True, raising=False)
    monkeypatch.setattr(search_module.settings, "DOC_ENGINE_INFINITY", False, raising=False)
    monkeypatch.setattr(search_module.query, "FulltextQueryer", _FakeQueryer)

    dealer = search_module.Dealer(_FakeStore())

    async def _fake_search(*_args, **_kwargs):
        return search_module.Dealer.SearchResult(
            total=1,
            ids=["doc-2-chunk-caption"],
            query_vector=[1.0, 0.0],
            field={
                "doc-2-chunk-caption": {
                    "_score": 0.8,
                    "content_ltks": "fig 2 caption",
                    "content_with_weight": "Fig. 2",
                    "kb_id": "kb-1",
                    "doc_id": "doc-2",
                    "docnm_kwd": "Doc 2",
                    "q_2_vec": [1.0, 0.0],
                    "page_num_int": [5],
                    "position_int": [(5, 0, 0, 10, 10)],
                    "img_id": "",
                },
            },
            highlight={},
            aggregation=[],
            keywords=["alpha"],
            backend_ranked=False,
        )

    async def _fake_resolve_vision_context(_kb_ids):
        return {"vision_rrf_k": 60, "vision_rrf_weights": "0.2,0.2,0.6"}, object(), None

    async def _fake_vision_branch(*_args, **_kwargs):
        return (
            [
                {
                    "id": "vision-page-5",
                    "candidate_key": "doc-2::5",
                    "source": "vision",
                    "payload": {
                        "doc_id": "doc-2",
                        "docnm_kwd": "Doc 2",
                        "kb_id": "kb-1",
                        "img_id": "imagetemps-page-5",
                        "page_num_int": [5],
                        "content_with_weight": "Full page text mentioning Bagdad and the house-division example.",
                        "content_ltks": "full page text Bagdad example",
                        "source_chunk_ids_kwd": ["doc-2-chunk-caption", "doc-2-chunk-body"],
                        "doc_type_kwd": "vision_page",
                        "vision_scope_kwd": "page",
                    },
                },
                {
                    "id": "vision-region-5",
                    "candidate_key": "doc-2::region::region-5",
                    "source": "vision",
                    "payload": {
                        "doc_id": "doc-2",
                        "docnm_kwd": "Doc 2",
                        "kb_id": "kb-1",
                        "img_id": "imagetemps-region-5",
                        "page_num_int": [5],
                        "position_int": [(5, 10, 10, 40, 120)],
                        "content_with_weight": "Region text mentioning Bagdad.",
                        "content_ltks": "region Bagdad",
                        "source_chunk_ids_kwd": ["doc-2-chunk-body"],
                        "doc_type_kwd": "image",
                        "vision_scope_kwd": "region",
                        "vision_region_chunk_id_kwd": "doc-2-chunk-body",
                    },
                },
            ],
            [],
            None,
        )

    async def _fake_fetch_chunks(*_args, **_kwargs):
        return {
            "doc-2-chunk-caption": {
                "content_ltks": "fig 2 caption",
                "content_with_weight": "Fig. 2",
                "kb_id": "kb-1",
                "doc_id": "doc-2",
                "docnm_kwd": "Doc 2",
                "img_id": "",
                "important_kwd": [],
                "position_int": [(5, 0, 0, 10, 10)],
                "page_num_int": [5],
                "doc_type_kwd": "",
                "mom_id": "",
            },
            "doc-2-chunk-body": {
                "content_ltks": "Bagdad example body",
                "content_with_weight": "Bagdad example body",
                "kb_id": "kb-1",
                "doc_id": "doc-2",
                "docnm_kwd": "Doc 2",
                "img_id": "",
                "important_kwd": [],
                "position_int": [(5, 20, 20, 80, 160)],
                "page_num_int": [5],
                "doc_type_kwd": "",
                "mom_id": "",
            },
        }

    monkeypatch.setattr(dealer, "search", _fake_search)
    monkeypatch.setattr(dealer, "rerank", lambda *_args, **_kwargs: ([0.8], [0.8], [0.8]))
    monkeypatch.setattr(dealer, "_resolve_vision_context", _fake_resolve_vision_context)
    monkeypatch.setattr(dealer, "_vision_branch_candidates", _fake_vision_branch)
    monkeypatch.setattr(dealer, "_fetch_text_chunks_by_ids", _fake_fetch_chunks)

    result = await dealer.retrieval(
        question="how about the sample calculation done on Bagdad?",
        embd_mdl=_DenseOnlyEmbeddingModel(),
        tenant_ids=["tenant-1"],
        kb_ids=["kb-1"],
        page=1,
        page_size=4,
        similarity_threshold=0.0,
        vector_similarity_weight=0.7,
        top=5,
        rerank_mdl=None,
        aggs=False,
        rank_feature={},
    )

    assert result["chunks"][0]["content_with_weight"] == "Full page text mentioning Bagdad and the house-division example."
    assert result["chunks"][0]["content_ltks"] == "full page text Bagdad example"
    assert result["chunks"][0]["image_id"] == "imagetemps-page-5"
    assert result["chunks"][0]["expansion_image_id"] == "imagetemps-region-5"
    assert result["chunks"][0]["expansion_scope"] == "region"


@pytest.mark.asyncio
async def test_qdrant_retrieval_surfaces_grounded_bbox_from_page_candidate(monkeypatch):
    monkeypatch.setattr(search_module.settings, "DOC_ENGINE_QDRANT", True, raising=False)
    monkeypatch.setattr(search_module.settings, "DOC_ENGINE_INFINITY", False, raising=False)
    monkeypatch.setattr(search_module.query, "FulltextQueryer", _FakeQueryer)

    dealer = search_module.Dealer(_FakeStore())

    async def _fake_search(*_args, **_kwargs):
        return search_module.Dealer.SearchResult(
            total=1,
            ids=["doc-2-chunk-a"],
            query_vector=[1.0, 0.0],
            field={
                "doc-2-chunk-a": {
                    "_score": 0.7,
                    "content_ltks": "alpha",
                    "content_with_weight": "text branch candidate",
                    "kb_id": "kb-1",
                    "doc_id": "doc-2",
                    "docnm_kwd": "Doc 2",
                    "q_2_vec": [1.0, 0.0],
                    "page_num_int": [5],
                    "position_int": [(5, 0, 0, 10, 10)],
                    "img_id": "",
                },
            },
            highlight={},
            aggregation=[],
            keywords=["alpha"],
            backend_ranked=False,
        )

    async def _fake_resolve_vision_context(_kb_ids):
        return {"vision_rrf_k": 60, "vision_rrf_weights": "0.2,0.2,0.6"}, object(), None

    async def _fake_vision_branch(*_args, **_kwargs):
        return (
            [
                {
                    "id": "vision-page-5",
                    "candidate_key": "doc-2::5",
                    "source": "vision",
                    "payload": {
                        "doc_id": "doc-2",
                        "docnm_kwd": "Doc 2",
                        "kb_id": "kb-1",
                        "img_id": "imagetemps-page-5",
                        "page_num_int": [5],
                        "position_int": [(5, 0, 0, 0, 0)],
                        "content_with_weight": "Vision page proxy",
                        "content_ltks": "vision page proxy",
                        "source_chunk_ids_kwd": ["doc-2-chunk-a"],
                        "doc_type_kwd": "vision_page",
                        "vision_scope_kwd": "page",
                        "grounded_bbox": [12, 34, 156, 278],
                    },
                }
            ],
            [],
            None,
        )

    async def _fake_fetch_chunks(*_args, **_kwargs):
        return {
            "doc-2-chunk-a": {
                "content_ltks": "alpha",
                "content_with_weight": "text branch candidate",
                "kb_id": "kb-1",
                "doc_id": "doc-2",
                "docnm_kwd": "Doc 2",
                "img_id": "",
                "important_kwd": [],
                "position_int": [(5, 0, 0, 10, 10)],
                "page_num_int": [5],
                "doc_type_kwd": "",
                "mom_id": "",
            }
        }

    monkeypatch.setattr(dealer, "search", _fake_search)
    monkeypatch.setattr(dealer, "rerank", lambda *_args, **_kwargs: ([0.7], [0.7], [0.7]))
    monkeypatch.setattr(dealer, "_resolve_vision_context", _fake_resolve_vision_context)
    monkeypatch.setattr(dealer, "_vision_branch_candidates", _fake_vision_branch)
    monkeypatch.setattr(dealer, "_fetch_text_chunks_by_ids", _fake_fetch_chunks)

    result = await dealer.retrieval(
        question="alpha",
        embd_mdl=_DenseOnlyEmbeddingModel(),
        tenant_ids=["tenant-1"],
        kb_ids=["kb-1"],
        page=1,
        page_size=2,
        similarity_threshold=0.0,
        vector_similarity_weight=0.7,
        top=5,
        rerank_mdl=None,
        aggs=False,
        rank_feature={},
    )

    assert result["chunks"][0]["image_id"] == "imagetemps-page-5"
    assert result["chunks"][0]["grounded_bbox"] == [12, 34, 156, 278]
