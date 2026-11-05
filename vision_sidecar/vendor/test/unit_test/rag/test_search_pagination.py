#
#  Copyright 2024 The InfiniFlow Authors. All Rights Reserved.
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
"""Unit tests for rerank-candidate pagination in Dealer.retrieval."""

import math
import sys
import types

import pytest

# Real modules, no collection-time sys.modules stubs: a setdefault stub installed while
# common.settings was not yet imported stayed for the whole session and broke later files
# (test_gaussdb_dialog_sql lost DOC_ENGINE_SERENEDB when collected after this one).
from rag.nlp.search import Dealer, settings

_rerank_window = Dealer._rerank_window

GRID = [(page_size, top) for page_size in (1, 5, 7, 10, 30, 50, 64) for top in (0, 5, 30, 50, 55, 64, 100, 1024)]


def _paginate(total, page_size, top, rerank):
    window = _rerank_window(page_size, top if rerank else 0)
    cap = min(total, top) if (rerank and top > 0) else total
    surfaced = []
    page = 1
    while (page - 1) * page_size < cap:
        global_offset = (page - 1) * page_size
        block_start = (global_offset // window) * window
        block = list(range(block_start, min(block_start + window, cap)))
        begin = global_offset % window
        surfaced.extend(block[begin : begin + page_size])
        page += 1
    return window, cap, surfaced


def _search_result(total):
    ids = [f"chunk-{i}" for i in range(total)]
    fields = {
        chunk_id: {
            "_score": 1.0,
            "content_ltks": chunk_id,
            "content_with_weight": chunk_id,
            "doc_id": "doc-1",
            "docnm_kwd": "doc",
            "kb_id": "kb-1",
            # One page per chunk: the fork keys text candidates by (doc, page), so chunks
            # sharing a page would collapse to one candidate and this test would measure
            # that dedup instead of the pagination window.
            "page_num_int": [index + 1],
        }
        for index, chunk_id in enumerate(ids)
    }
    return Dealer.SearchResult(total=total, ids=ids, query_vector=[0.1], field=fields, highlight={})


@pytest.mark.asyncio
@pytest.mark.parametrize(("page", "page_size", "rerank_candidates_count"), [(1, 10, 64), (6, 10, 64), (7, 10, 70)])
async def test_retrieval_fetches_rerank_candidates_once_and_slices_requested_page(monkeypatch, page, page_size, rerank_candidates_count):
    requests = []

    async def fake_search(self, req, *args, **kwargs):
        requests.append(req)
        return _search_result(rerank_candidates_count)

    async def keep_all_chunks(self, search_result):
        return search_result

    monkeypatch.setattr(Dealer, "search", fake_search)
    monkeypatch.setattr(Dealer, "_prune_deleted_chunks", keep_all_chunks)
    # The fork's retrieval runs the F6 group collapse, which resolves each hit's KB
    # enrichment gate; no KB here → enrichment off (collapse is a no-op).
    monkeypatch.setitem(
        sys.modules,
        "api.db.services.knowledgebase_service",
        types.SimpleNamespace(KnowledgebaseService=types.SimpleNamespace(get_by_ids=lambda _ids: [])),
    )
    monkeypatch.setattr(settings, "DOC_ENGINE_INFINITY", True, raising=False)
    monkeypatch.setattr(settings, "DOC_ENGINE_QDRANT", False, raising=False)
    monkeypatch.setattr(settings, "DOC_ENGINE_OCEANBASE", False, raising=False)
    monkeypatch.setattr(settings, "DOC_ENGINE_SERENEDB", False, raising=False)
    monkeypatch.setattr(settings, "DOC_ENGINE_GAUSSDB", False, raising=False)

    ranks = await Dealer.__new__(Dealer).retrieval(
        question="question",
        embd_mdl=object(),
        tenant_ids=["tenant-1"],
        kb_ids=["kb-1"],
        page=page,
        page_size=page_size,
        similarity_threshold=0.0,
        aggs=False,
        rerank_candidates_count=rerank_candidates_count,
    )

    assert len(requests) == 1
    assert requests[0]["page"] == 1
    assert requests[0]["size"] == rerank_candidates_count
    begin = (page - 1) * page_size
    assert [chunk["chunk_id"] for chunk in ranks["chunks"]] == [f"chunk-{i}" for i in range(begin, begin + page_size)]


@pytest.mark.asyncio
async def test_retrieval_rejects_page_beyond_rerank_candidates_count(monkeypatch):
    dealer = Dealer.__new__(Dealer)
    # The query-language lookup reads the KB rows from MySQL; this unit pin needs no database.
    monkeypatch.setattr(dealer, "_set_query_language", lambda _kb_ids: None)
    with pytest.raises(Exception, match=r"rerank_candidates_count\(64\) must be greater than page \* page_size\(70\)"):
        await dealer.retrieval(
            question="question",
            embd_mdl=object(),
            tenant_ids=["tenant-1"],
            kb_ids=["kb-1"],
            page=7,
            page_size=10,
            rerank_candidates_count=64,
        )


@pytest.mark.parametrize("page_size,top", GRID)
def test_window_is_page_aligned(page_size, top):
    for rerank in (False, True):
        window = _rerank_window(page_size, top if rerank else 0)
        assert window >= 1
        if page_size > 1:
            assert window % page_size == 0, (page_size, top, rerank, window)


@pytest.mark.parametrize("page_size,top", GRID)
def test_pagination_loses_nothing(page_size, top):
    total = 250
    for rerank in (False, True):
        window, cap, surfaced = _paginate(total, page_size, top, rerank)
        assert surfaced == list(range(cap)), (
            f"page_size={page_size} top={top} rerank={rerank} window={window} "
            f"cap={cap}: missing={sorted(set(range(cap)) - set(surfaced))[:10]} "
            f"dups={len(surfaced) != len(set(surfaced))}"
        )


@pytest.mark.p1
def test_reported_regression_page7_not_short():
    """The reported case: page_size=10, top=1024, reranker on. Page 7 (global
    offset 60) used to return only 4 of 10 results because the window was
    clamped to 64 (not a multiple of 10)."""
    page_size, top = 10, 1024
    window = _rerank_window(page_size, top)
    assert window % page_size == 0
    assert window >= 64  # still a provider-friendly ~64 candidate pool

    total = 250
    _, cap, surfaced = _paginate(total, page_size, top, rerank=True)
    # Page 7 spans global positions 60..69 and must be full and contiguous.
    assert surfaced[60:70] == list(range(60, 70))
    assert len(surfaced) == cap


@pytest.mark.p1
def test_matches_legacy_window_on_non_buggy_paths():
    """Where the old formula already produced a page-aligned value, the new
    window is unchanged (no behavioral regression on the non-buggy paths)."""

    def legacy(page_size, top, rerank):
        limit = math.ceil(64 / page_size) * page_size if page_size > 1 else 1
        limit = max(30, limit)
        if rerank and top > 0:
            limit = min(limit, top, 64)
        return limit

    for page_size in (1, 5, 7, 10, 30, 50, 64):
        # The non-rerank path was always page-aligned already -> must match.
        assert _rerank_window(page_size, 0) == legacy(page_size, 0, False)


# --------------------------------------------------------------------------- #
# chunk_list(retrieve_all=...) — regression pin.
#
# #14972 added `retrieve_all` to both Dealer.chunk_list and its GraphRAG caller
# (rag/graphrag/general/index.py). A later rebase-restore (2914afdb9) reverted
# search.py to a pre-#14972 backup that dropped the param, so every GraphRAG
# build_subgraph raised `TypeError: chunk_list() got an unexpected keyword
# argument 'retrieve_all'` and produced zero subgraphs. Pin both behaviours.
# --------------------------------------------------------------------------- #
class _CountingStore:
    """Doc store stub returning `total` chunks in bs-sized pages; records the
    (offset, limit) of every search so tests can assert the paging pattern."""

    def __init__(self, total):
        self.total = total
        self.calls = []

    def search(self, fields, hl, cond, match, orderBy, offset, limit, idx, kb_ids):
        self.calls.append((offset, limit))
        return list(range(offset, min(offset + limit, self.total)))

    def get_fields(self, es_res, fields):
        return {str(i): {"content_with_weight": f"c{i}"} for i in es_res}


def _dealer_with_store(total):
    dealer = Dealer.__new__(Dealer)  # bypass heavy __init__; chunk_list only needs dataStore
    dealer.dataStore = _CountingStore(total)
    return dealer


def test_chunk_list_default_keeps_max_count_cap():
    # A doc larger than the historical 1024 cap is still capped by default.
    dealer = _dealer_with_store(total=1500)
    assert len(dealer.chunk_list("d", "t", ["kb"])) == 1024


def test_chunk_list_retrieve_all_pages_past_cap():
    # retrieve_all must return every chunk, even well beyond 1024.
    dealer = _dealer_with_store(total=1500)
    assert len(dealer.chunk_list("d", "t", ["kb"], retrieve_all=True)) == 1500


def test_chunk_list_retrieve_all_short_doc_stops_cleanly(monkeypatch):
    # Fewer chunks than a page: exactly one query (the short page ends paging),
    # no over-read, no infinite loop. Paged engines only: Qdrant asks once (F-R-3 review).
    monkeypatch.setattr(settings, "DOC_ENGINE_QDRANT", False, raising=False)
    dealer = _dealer_with_store(total=42)
    out = dealer.chunk_list("d", "t", ["kb"], retrieve_all=True)
    assert len(out) == 42
    assert dealer.dataStore.calls == [(0, 128)]  # single page, no trailing empty query


def test_chunk_list_default_path_query_pattern_unchanged():
    # Exact default-path compatibility: nonzero offset + non-128-aligned cap
    # must page the same (offset, limit) sequence the pre-#14972 range-loop did.
    dealer = _dealer_with_store(total=10_000)
    dealer.chunk_list("d", "t", ["kb"], max_count=300, offset=50)
    # range(50, 300, 128) -> p=50,178; limits capped by (max_count - p).
    assert dealer.dataStore.calls == [(50, 128), (178, 122)]


class _CondStore:
    """Captures the condition dict of the first search call."""

    def __init__(self):
        self.conds = []

    def search(self, fields, hl, cond, match, orderBy, offset, limit, idx, kb_ids):
        self.conds.append(cond)
        return []

    def get_fields(self, es_res, fields):
        return {}


def test_chunk_list_excludes_group_points_but_not_compile_or_children():
    # Slice 5b-2b: chunk_list (RAPTOR/GraphRAG/agentic/PageIndex chokepoint) must
    # exclude tier1 GROUP points — must_not exists artifact_group_kind — WITHOUT
    # excluding compile_kwd (those callers still see compilation rows today) and
    # WITHOUT touching children (they carry artifact_group_id, not the kind).
    dealer = Dealer.__new__(Dealer)
    dealer.dataStore = _CondStore()
    dealer.chunk_list("d", "t", ["kb"])
    cond = dealer.dataStore.conds[0]
    assert cond.get("doc_id") == "d"
    assert cond.get("must_not") == {"exists": "artifact_group_kind"}
    # NOT compile_kwd (would regress RAPTOR/GraphRAG) and NOT artifact_group_id
    assert "compile_kwd" not in (cond.get("must_not") or {}).get("exists", "")
    assert "artifact_group_id" not in str(cond)
