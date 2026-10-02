"""Pinning tests for continuation pull-in (durable Fig.16/Step-4 fix)."""

import pytest

from api.db.services.vision_pipeline import (
    chunk_ends_mid_structure,
    extend_with_continuation_chunks,
)


@pytest.mark.p1
def test_mid_structure_predicate():
    # The live tear signature: record ends at a bare next-step heading.
    assert chunk_ends_mid_structure({"content_with_weight": "…breathe deeply. Step 4"})
    assert chunk_ends_mid_structure({"content_with_weight": "the points are as follows:"})
    assert chunk_ends_mid_structure({"content_with_weight": "press firmly on the"})
    # Completed units are not torn.
    assert not chunk_ends_mid_structure({"content_with_weight": "Hold for one minute."})
    assert not chunk_ends_mid_structure({"content_with_weight": "Is it effective?"})
    assert not chunk_ends_mid_structure({"content_with_weight": "<table><tr><td>x</td></tr></table>"})
    assert not chunk_ends_mid_structure({"content_with_weight": "…he said. ”"})
    assert not chunk_ends_mid_structure({"content_with_weight": ""})


class _FakeStore:
    def __init__(self, payloads):
        self._payloads = payloads
        self.calls = []

    def search(self, fields, hl, condition, *args):
        self.calls.append(condition)
        return condition

    def get_fields(self, res, fields):
        key = (res["doc_id"], res["page_num_int"])
        return self._payloads.get(key, {})


@pytest.mark.p1
async def test_torn_chunk_pulls_successor(monkeypatch):
    import api.db.services.vision_pipeline as vp

    async def direct_exec(fn, *args, **kwargs):
        return fn(*args, **kwargs)

    store = _FakeStore({
        ("d1", 8): {"succ-1": {"doc_id": "d1", "page_num_int": [8], "top_int": 0,
                                "content_with_weight": "Step 4 Press the point for one minute."}},
    })
    monkeypatch.setattr(vp, "thread_pool_exec", direct_exec)

    class _Retriever:
        dataStore = store

    monkeypatch.setattr(vp.settings, "retriever", _Retriever())
    chunks = [
        {"id": "torn", "doc_id": "d1", "page_num_int": [7], "content_with_weight": "…deeply. Step 4"},
        {"id": "fine", "doc_id": "d1", "page_num_int": [3], "content_with_weight": "Complete sentence."},
    ]
    out = await extend_with_continuation_chunks(chunks, tenant_ids=["t1"], kb_ids=["kb1"])
    assert len(out) == 3
    assert out[2]["continuation_pull_in"] is True
    assert "Step 4 Press" in out[2]["content_with_weight"]
    assert out[0] is chunks[0] and out[1] is chunks[1]  # order untouched, append-only
    # invariant 160: a navigation (TOC/index) chunk is never a continuation
    assert store.calls == [{"doc_id": "d1", "page_num_int": 8, "available_int": 1,
                            "must_not": {"exists": "navigation_kind_kwd"}}]


@pytest.mark.p1
async def test_successor_already_in_package_not_duplicated(monkeypatch):
    import api.db.services.vision_pipeline as vp

    async def direct_exec(fn, *args, **kwargs):
        return fn(*args, **kwargs)

    store = _FakeStore({
        ("d1", 8): {"already": {"doc_id": "d1", "page_num_int": [8], "content_with_weight": "x."}},
    })
    monkeypatch.setattr(vp, "thread_pool_exec", direct_exec)

    class _Retriever:
        dataStore = store

    monkeypatch.setattr(vp.settings, "retriever", _Retriever())
    chunks = [
        {"id": "torn", "doc_id": "d1", "page_num_int": [7], "content_with_weight": "…dangling Step 4"},
        {"id": "already", "doc_id": "d1", "page_num_int": [8], "content_with_weight": "x."},
    ]
    out = await extend_with_continuation_chunks(chunks, tenant_ids=["t1"], kb_ids=["kb1"])
    assert len(out) == 2  # no duplicate


@pytest.mark.p1
async def test_navigation_chunk_is_never_a_continuation(monkeypatch):
    """Invariant 160: even if the store filter missed it, a TOC/index chunk on the next page is skipped."""
    import api.db.services.vision_pipeline as vp

    async def direct_exec(fn, *args, **kwargs):
        return fn(*args, **kwargs)

    store = _FakeStore({("d1", 8): {"idx": {"doc_id": "d1", "page_num_int": [8], "top_int": 0,
                                             "content_with_weight": "Decoctions, 11", "navigation_kind_kwd": "document_index"}}})
    monkeypatch.setattr(vp, "thread_pool_exec", direct_exec)

    class _Retriever:
        dataStore = store

    monkeypatch.setattr(vp.settings, "retriever", _Retriever())
    chunks = [{"id": "torn", "doc_id": "d1", "page_num_int": [7], "content_with_weight": "…deeply. Step 4"}]
    assert await extend_with_continuation_chunks(chunks, tenant_ids=["t1"], kb_ids=["kb1"]) == chunks


@pytest.mark.p1
async def test_fetch_failure_degrades_gracefully(monkeypatch):
    import api.db.services.vision_pipeline as vp

    async def direct_exec(fn, *args, **kwargs):
        raise RuntimeError("store down")

    monkeypatch.setattr(vp, "thread_pool_exec", direct_exec)

    class _Retriever:
        class dataStore:
            @staticmethod
            def search(*a):
                raise RuntimeError("boom")

    monkeypatch.setattr(vp.settings, "retriever", _Retriever())
    chunks = [{"id": "torn", "doc_id": "d1", "page_num_int": [7], "content_with_weight": "dangling Step 4"}]
    out = await extend_with_continuation_chunks(chunks, tenant_ids=["t1"], kb_ids=["kb1"])
    assert out == chunks
