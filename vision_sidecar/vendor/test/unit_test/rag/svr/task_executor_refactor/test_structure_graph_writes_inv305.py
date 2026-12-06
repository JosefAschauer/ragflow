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
"""Invariant 305: the graph JSON and tree-row writers of ``structure.py`` fail loudly.

``docStoreConn.insert`` answers a refused write with an error list and ``docStoreConn.update`` with ``False``; neither
raises. ``_struct_upsert_graph_json`` and ``_struct_upsert_tree_graph_rows`` now raise on both, and their callers'
best-effort handlers log the failure (C1-C3). In the pipeline compiler a refused tree-row write no longer skips the
graph JSON (C3)."""

import asyncio
import logging
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

import common.settings  # noqa: F401  (resolves the settings/redis import cycle first)
from rag.advanced_rag.knowlege_compile import structure as st

VEC = [0.1, 0.2, 0.3, 0.4]
GRAPH = {
    "entities": [
        {"name": "Root", "description": "the root node", "source_chunk_ids": ["c1"]},
        {"name": "Leaf", "description": "a leaf node", "source_chunk_ids": ["c1"]},
    ],
    "relations": [{"from": "Root", "to": "Leaf", "description": "child"}],
}


class StoreDown(Exception):
    pass


class GraphStore:
    """In-memory store with the four calls the two writers make. ``refuse``/``raise_on`` take a predicate over the
    rows of one insert call; ``update_result`` scripts the update answer (``"raise"`` raises)."""

    def __init__(self, rows=()):
        self.rows = {r["id"]: dict(r) for r in rows}
        self.calls = []
        self.refuse = None
        self.raise_on = None
        self.update_result = True
        self.error = StoreDown("store connection lost")

    def get(self, row_id, index, kb_ids):
        self.calls.append(("get", row_id))
        row = self.rows.get(row_id)
        return dict(row) if row else None

    def insert(self, rows, index, kb_id, refresh=True):
        self.calls.append(("insert", [dict(r) for r in rows]))
        if self.raise_on and self.raise_on(rows):
            raise self.error
        if self.refuse and self.refuse(rows):
            return ["point rejected"]
        for r in rows:
            self.rows[r["id"]] = dict(r)
        return []

    def update(self, cond, new_value, index, kb_id):
        self.calls.append(("update", dict(cond), dict(new_value)))
        if self.update_result == "raise":
            raise self.error
        if self.update_result:
            self.rows[cond["id"]].update(new_value)
        return self.update_result

    def delete(self, cond, index, kb_id):
        self.calls.append(("delete", dict(cond)))
        doomed = [
            i for i, r in self.rows.items()
            if r.get("doc_id") in cond.get("doc_id", [r.get("doc_id")])
            and r.get("compile_kwd") in cond.get("compile_kwd", [r.get("compile_kwd")])
            and r.get("knowledge_graph_kwd") in cond.get("knowledge_graph_kwd", [r.get("knowledge_graph_kwd")])
        ]
        for i in doomed:
            del self.rows[i]
        return len(doomed)

    def ops(self, op):
        return [c for c in self.calls if c[0] == op]


def _is_graph(rows):
    return any(r.get("knowledge_graph_kwd") == "graph" for r in rows)


def _is_tree(rows):
    return any(r.get("knowledge_graph_kwd") in ("entity", "relation") for r in rows)


@pytest.fixture
def store(monkeypatch):
    s = GraphStore()

    async def embed(_mdl, texts):
        return [list(VEC) for _ in texts]

    monkeypatch.setattr(common.settings, "docStoreConn", s)
    monkeypatch.setattr(st, "_struct_embed", embed)
    return s


def _graph_json(**kw):
    return asyncio.run(st._struct_upsert_graph_json(GRAPH, "tenant1", "kb1", "d1", "d1.pdf", "tree", compilation_template_id="t1", **kw))


def _tree_rows(graph=GRAPH):
    return asyncio.run(st._struct_upsert_tree_graph_rows(graph, "tenant1", "kb1", "d1", "d1.pdf", object(), compilation_template_id="t1"))


def _store_old_graph_row(store):
    row_id = st._struct_graph_row_id("d1", "tree", "t1")
    store.rows[row_id] = {"id": row_id, "knowledge_graph_kwd": "graph", "doc_id": "d1", "compile_kwd": "tree"}
    return row_id


# --- graph JSON writer ------------------------------------------------------------------------------------------


def test_inv305_g1_refused_graph_json_insert_raises(store):
    store.refuse = _is_graph
    with pytest.raises(RuntimeError, match="store refused the graph JSON write"):
        _graph_json()
    assert len(store.ops("insert")) == 1  # the refusal was reached
    assert not store.ops("update")


def test_inv305_g2_graph_json_insert_exception_propagates(store):
    store.raise_on = _is_graph
    with pytest.raises(StoreDown) as info:
        _graph_json()
    assert info.value is store.error


def test_inv305_g3_refused_graph_json_update_raises(store):
    row_id = _store_old_graph_row(store)
    store.update_result = False
    with pytest.raises(RuntimeError, match="graph JSON update"):
        _graph_json()
    assert [c[1] for c in store.ops("update")] == [{"id": row_id}]
    assert not store.ops("insert")


def test_inv305_g4_graph_json_update_exception_propagates(store):
    _store_old_graph_row(store)
    store.update_result = "raise"
    with pytest.raises(StoreDown) as info:
        _graph_json()
    assert info.value is store.error


def test_inv305_g5_graph_json_insert_then_update_stored(store):
    row_id = st._struct_graph_row_id("d1", "tree", "t1")
    assert _graph_json() is None
    (insert,) = store.ops("insert")
    (row,) = insert[1]
    assert row["id"] == row_id and row["knowledge_graph_kwd"] == "graph" and row["compile_kwd"] == "tree"
    assert row["doc_id"] == "d1" and row["available_int"] == 0 and row["compilation_template_ids"] == ["t1"]
    assert _graph_json() is None
    (update,) = store.ops("update")
    assert update[1] == {"id": row_id} and "id" not in update[2]
    assert update[2]["content_with_weight"] == row["content_with_weight"]
    assert len(store.ops("insert")) == 1


# --- tree-row writer --------------------------------------------------------------------------------------------


def test_inv305_t1_refused_tree_row_insert_raises_after_the_delete(store):
    store.refuse = _is_tree
    with pytest.raises(RuntimeError, match="store refused the tree row write"):
        _tree_rows()
    kinds = [c[0] for c in store.calls]
    assert kinds == ["delete", "insert"]
    cond = store.ops("delete")[0][1]
    assert cond["doc_id"] == ["d1"] and cond["compile_kwd"] == ["tree"] and cond["compilation_template_ids"] == ["t1"]


def test_inv305_t2_tree_row_insert_exception_propagates(store):
    store.raise_on = _is_tree
    with pytest.raises(StoreDown) as info:
        _tree_rows()
    assert info.value is store.error


def test_inv305_t3_empty_graph_deletes_only(store):
    assert _tree_rows({"entities": [], "relations": []}) is None
    assert [c[0] for c in store.calls] == ["delete"]


def test_inv305_t4_tree_rows_stored(store):
    assert _tree_rows() is None
    (insert,) = store.ops("insert")
    kinds = sorted(r["knowledge_graph_kwd"] for r in insert[1])
    assert kinds == ["entity", "entity", "relation"]
    assert all(r["compile_kwd"] == "tree" and r["doc_id"] == "d1" for r in insert[1])


# --- callers ----------------------------------------------------------------------------------------------------


def _run_merge(monkeypatch):
    async def local_dedup(docs, *_a, **_k):
        return list(docs), 0

    async def batch(*_a, **_k):
        return 1, 0

    async def rebuild_graph(*_a, **_k):
        return dict(GRAPH)

    monkeypatch.setattr(st, "_struct_local_dedup_parallel", local_dedup)
    monkeypatch.setattr(st, "_struct_doc_storage_dedup_batch", batch)
    monkeypatch.setattr(st, "_struct_rebuild_graph_json", rebuild_graph)
    docs = [{"id": "e1", "doc_id": "d1", "compile_kwd": "ck", "knowledge_graph_kwd": "entity"}]
    return asyncio.run(st.merge_compiled_structures(docs, object(), object(), "tenant1", "kb1", compilation_template_id="t1", doc_name="d1.pdf"))


@pytest.mark.parametrize("refused", [True, False])
def test_inv305_c1_merge_counts_no_graph_for_a_refused_graph_json(store, monkeypatch, caplog, refused):
    store.refuse = _is_graph if refused else None
    with caplog.at_level(logging.ERROR):
        info = _run_merge(monkeypatch)
    assert len(store.ops("insert")) == 1 and _is_graph(store.ops("insert")[0][1])  # the graph write was reached
    if refused:
        assert info["graphs"] == 0
        assert "graph rebuild failed" in caplog.text and "store refused the graph JSON write" in caplog.text
    else:
        assert info["graphs"] == 1
        assert "graph rebuild failed" not in caplog.text


def _tree_patches(nav):
    return (
        patch("rag.svr.task_executor_refactor.raptor_service.RaptorService.build_doc_tree", new=AsyncMock(return_value={"title": "T"})),
        patch("rag.svr.task_executor_refactor.chunk_post_processor.rewrite_duplicate_tree_names", new=AsyncMock(return_value=None)),
        patch("rag.svr.task_executor_refactor.chunk_post_processor.raptor_tree_to_graph", new=lambda _tree: {"entities": [dict(e) for e in GRAPH["entities"]], "relations": [dict(r) for r in GRAPH["relations"]]}),
        patch("rag.advanced_rag.knowlege_compile.dataset_nav.upsert_dataset_nav_doc", new=nav),
        patch("rag.advanced_rag.knowlege_compile.dataset_nav.build_nav_graph_text", new=lambda graph: ("", "nav text")),
    )


def _embedding_model():
    model = MagicMock()
    model.encode.return_value = ([list(VEC)], 4)
    return model


@pytest.mark.parametrize("refused", [True, False])
def test_inv305_c2_task_tree_template_skips_the_nav_doc_for_a_refused_graph_json(store, caplog, refused):
    from rag.svr.task_executor_refactor.chunk_post_processor import run_tree_templates

    store.refuse = _is_graph if refused else None
    nav = AsyncMock(return_value=None)
    handler = SimpleNamespace(_task_context=SimpleNamespace(tenant_id="tenant1", kb_id="kb1", doc_id="d1", id="task-1", progress_cb=MagicMock()))
    p1, p2, p3, p4, p5 = _tree_patches(nav)
    with (
        patch("rag.svr.task_executor_refactor.chunk_post_processor.load_chunks_with_vec", new=AsyncMock(return_value=[("text", list(VEC), "c1")])),
        p1, p2, p3, p4, p5,
        caplog.at_level(logging.ERROR),
    ):
        asyncio.run(run_tree_templates(handler, [("t1", {"raptor": {}})], {"t1": MagicMock()}, _embedding_model(), "d1.pdf", MagicMock(wrap=lambda mdl, **_kw: mdl)))
    graph_inserts = [c for c in store.ops("insert") if _is_graph(c[1])]
    assert len(graph_inserts) == 1  # the graph write was reached, with a graph that has entities
    assert graph_inserts[0][1][0]["content_with_weight"].count('"name"') >= 2
    if refused:
        nav.assert_not_awaited()
        assert "graph upsert failed" in caplog.text
    else:
        nav.assert_awaited_once()
        assert "graph upsert failed" not in caplog.text


@pytest.mark.parametrize("mode", ["refuse", "raise", "ok"])
def test_inv305_c3_compiler_writes_the_graph_json_after_a_failed_tree_row_write(store, caplog, mode):
    """``ok`` is the success control: the split ``try`` must not skip the graph JSON or the nav doc (diff sol r1 F1)."""
    from rag.flow.compiler.compiler import Compiler

    if mode == "refuse":
        store.refuse = _is_tree
    elif mode == "raise":
        store.raise_on = _is_tree
    nav = AsyncMock(return_value=None)
    compiler = object.__new__(Compiler)
    compiler._canvas = SimpleNamespace(task_id="task-1")
    compiler.callback = MagicMock()
    p1, p2, p3, p4, p5 = _tree_patches(nav)
    with p1, p2, p3, p4, p5, caplog.at_level(logging.ERROR):
        asyncio.run(
            compiler._compile_tree_templates(
                [("t1", {"raptor": {}})],
                {"t1": MagicMock()},
                _embedding_model(),
                [{"id": "c1", "text": "source text"}],
                "tenant1",
                "kb1",
                "d1",
                "d1.pdf",
                MagicMock(wrap=lambda mdl, **_kw: mdl),
            )
        )
    inserts = store.ops("insert")
    assert [_is_tree(c[1]) for c in inserts] == [True, False]  # the tree-row write failed, then the graph JSON
    assert any(r.get("knowledge_graph_kwd") == "graph" for r in store.rows.values())
    nav.assert_awaited_once()
    tree_rows_stored = any(r.get("knowledge_graph_kwd") in ("entity", "relation") for r in store.rows.values())
    assert tree_rows_stored is (mode == "ok")
    assert ("tree rows upsert failed" in caplog.text) is (mode != "ok")
    assert "graph upsert failed" not in caplog.text
