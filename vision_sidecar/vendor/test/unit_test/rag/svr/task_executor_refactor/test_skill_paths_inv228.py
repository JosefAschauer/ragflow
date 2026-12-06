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
"""Invariant 228 (RC-12 (b), RC-55): C2 (writers write available_int 0), C4 (best-effort writers log a refused
write at error level), C5a (the wiki reset reaches the refine-failure markers) and C8 (path-qualified skill names:
two same-label nodes at the same position under different parents keep distinct ids and skill_kwd)."""

import asyncio
import logging
from types import SimpleNamespace

import numpy as np
import pytest

from common import settings
from rag.advanced_rag.knowlege_compile import wiki
from rag.svr.task_executor_refactor import dataset_skill_generator as dsg
from rag.svr.task_executor_refactor import dataset_wiki_generator as dwg

CTX = SimpleNamespace(kb_id="kb1", tenant_id="t1")


async def _direct(fn, *a, **k):
    return fn(*a, **k)


class _Store:
    def __init__(self, insert_answer=()):
        self.insert_answer = list(insert_answer)
        self.inserted = []
        self.deleted = []

    def index_exist(self, *_a):
        return True

    index_exist_strict = index_exist  # invariant 318

    def insert(self, rows, index, kb_id):
        self.inserted.extend(rows)
        return list(self.insert_answer)

    def delete(self, condition, index, kb_id):
        self.deleted.append(condition)
        return 1


@pytest.fixture
def patch_store(monkeypatch):
    def _install(store):
        monkeypatch.setattr(settings, "docStoreConn", store, raising=False)
        monkeypatch.setattr(dwg, "thread_pool_exec", _direct)
        monkeypatch.setattr(wiki, "thread_pool_exec", _direct)
        return store

    return _install


def _node(label, children=(), level=0, doc_ids=("d1",)):
    return dsg.SkillNode(level=level, label=label, summary=f"{label} summary.", vec=np.zeros(2),
                         doc_ids=list(doc_ids), children=list(children))


def _two_parents_same_child_label():
    a_child = _node("Shared Topic", level=1)
    b_child = _node("Shared Topic", level=1)
    roots = [_node("Alpha", [a_child]), _node("Beta", [b_child])]
    dsg.assign_skill_folders(roots)
    return roots, a_child, b_child


# ---- C2 ---------------------------------------------------------------------------------------------------------


def test_c2_skill_node_row_is_closed_set():
    roots, child, _ = _two_parents_same_child_label()
    for node, parent in ((roots[0], ""), (child, roots[0].folder_name)):
        row = dsg.skill_node_es_row(CTX, node, parent)
        assert row["available_int"] == 0 and row["compile_kwd"] == "skill"


def test_c2_skill_all_row_is_closed_set():
    roots, _, _ = _two_parents_same_child_label()
    row = dsg.skill_all_es_row(CTX, roots)
    assert row["available_int"] == 0 and row["compile_kwd"] == "skill_all"


def test_c2_wiki_page_graph_entity_and_relation_rows_are_closed_set():
    pages = [{"slug": "a", "summary": "A", "outlinks": ["b"]}, {"slug": "b", "summary": "B", "outlinks": ["a"]}]
    entities, relations = dwg.build_wiki_page_graph(pages, "kb1")
    assert len(entities) == 2 and len(relations) == 2
    assert all(r["available_int"] == 0 and r["compile_kwd"] == "wiki_entity" for r in entities)
    assert all(r["available_int"] == 0 and r["compile_kwd"] == "wiki_relation" for r in relations)


def test_c2_wiki_mode_meta_row_is_closed_set(patch_store):
    store = patch_store(_Store())
    asyncio.run(dwg._wiki_save_mode("t1", "kb1", "entity", "fp"))
    (row,) = store.inserted
    assert row["available_int"] == 0 and row["compile_kwd"] == "wiki_mode_meta"


def _real_rows():
    roots, child, _ = _two_parents_same_child_label()
    entities, relations = dwg.build_wiki_page_graph(
        [{"slug": "a", "summary": "A summary", "outlinks": ["b"]}, {"slug": "b", "summary": "B", "outlinks": []}], "kb1"
    )
    store = _Store()
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(settings, "docStoreConn", store, raising=False)
        mp.setattr(dwg, "thread_pool_exec", _direct)
        asyncio.run(dwg._wiki_save_mode("t1", "kb1", "entity", "fp"))
    return {
        "skill-root": dsg.skill_node_es_row(CTX, roots[0], ""),
        "skill-child": dsg.skill_node_es_row(CTX, child, roots[0].folder_name),
        "skill-all": dsg.skill_all_es_row(CTX, roots),
        "wiki-entity": entities[0],
        "wiki-relation": relations[0],
        "wiki-map-extract": wiki._wiki_build_resume_doc("c1", "d1", {"entities": []}, "h1"),
        "wiki-mode-meta": store.inserted[0],
    }


@pytest.mark.parametrize("name", ["skill-root", "skill-child", "skill-all", "wiki-entity", "wiki-relation",
                                  "wiki-map-extract", "wiki-mode-meta"])
def test_c1_real_writer_rows_are_stored_on_qdrant_with_zero_dense_and_empty_lexical(name):
    """The rows the writers build (not synthetic ones) pass ``_make_point`` as closed-set rows."""
    from rag.utils.qdrant_conn import DENSE_VECTOR_NAME, QdrantConnection
    from rag.utils.text_lexical import TEXT_LEXICAL_VECTOR_NAME

    conn = QdrantConnection.__new__(QdrantConnection)  # bypass network __init__
    conn._is_metadata_index = lambda _n: False
    conn._is_vision_index = lambda _n: False
    conn._collection_dense_size = lambda _n: 8
    point = conn._make_point("ragflow_t1", dict(_real_rows()[name]), "kb1", include_text_lexical=True)[2]
    assert point.vector[DENSE_VECTOR_NAME] == [0.0] * 8
    assert point.vector[TEXT_LEXICAL_VECTOR_NAME].indices == []


# ---- C4: best-effort writers log a refused write at error level and do not raise ---------------------------------


def test_c4_wiki_save_mode_refused_logs_an_error(patch_store, caplog):
    patch_store(_Store(["x:missing_dense_vector"]))
    with caplog.at_level(logging.ERROR):
        asyncio.run(dwg._wiki_save_mode("t1", "kb1", "entity", "fp"))
    (record,) = [r for r in caplog.records if r.levelno == logging.ERROR]
    assert "failed to save mode meta" in record.getMessage() and record.exc_info


def test_c4_wiki_save_mode_clean_logs_nothing(patch_store, caplog):
    patch_store(_Store())
    with caplog.at_level(logging.ERROR):
        asyncio.run(dwg._wiki_save_mode("t1", "kb1", "entity", "fp"))
    assert not [r for r in caplog.records if r.levelno >= logging.ERROR]


def test_c4_wiki_persist_extracts_refused_logs_an_error(patch_store, caplog):
    patch_store(_Store(["x:missing_dense_vector"]))
    with caplog.at_level(logging.ERROR):
        asyncio.run(wiki._wiki_persist_extracts({"c1": {"entities": []}}, "d1", "t1", "kb1", {"c1": "h1"}))
    (record,) = [r for r in caplog.records if r.levelno == logging.ERROR]
    assert "failed to persist 1 resume docs" in record.getMessage() and record.exc_info


def test_c4_wiki_persist_extracts_clean_logs_nothing(patch_store, caplog):
    store = patch_store(_Store())
    with caplog.at_level(logging.ERROR):
        asyncio.run(wiki._wiki_persist_extracts({"c1": {"entities": []}}, "d1", "t1", "kb1", {"c1": "h1"}))
    assert len(store.inserted) == 1
    assert not [r for r in caplog.records if r.levelno >= logging.ERROR]


# ---- C5a ----------------------------------------------------------------------------------------------------------


def test_c5a_wiki_reset_deletes_the_refine_failure_markers(patch_store):
    store = patch_store(_Store())
    asyncio.run(dwg._wiki_reset_all_wiki_state("t1", "kb1"))
    # Invariant 318 (C3-F5 U4): the data kinds go first, the change markers in a second delete.
    data, markers = store.deleted
    assert set(data) == set(markers) == {"compile_kwd"}
    assert "wiki_refine_failure" in data["compile_kwd"]


# ---- C8 -----------------------------------------------------------------------------------------------------------


def test_c8_same_label_children_of_different_parents_get_distinct_names_ids_and_skill_kwd():
    roots, a_child, b_child = _two_parents_same_child_label()
    assert a_child.folder_name != b_child.folder_name
    a_row = dsg.skill_node_es_row(CTX, a_child, roots[0].folder_name)
    b_row = dsg.skill_node_es_row(CTX, b_child, roots[1].folder_name)
    assert a_row["id"] != b_row["id"]
    assert a_row["skill_kwd"] != b_row["skill_kwd"]


def test_c8_child_folder_name_is_the_parents_path_plus_its_segment():
    roots, a_child, b_child = _two_parents_same_child_label()
    assert roots[0].folder_name == "skill-00-alpha" and roots[1].folder_name == "skill-01-beta"
    assert "/" not in roots[0].folder_name and "/" not in roots[1].folder_name
    assert a_child.folder_name == "skill-00-alpha/group-00-shared-topic"
    assert b_child.folder_name == "skill-01-beta/group-00-shared-topic"
    assert a_child.folder_name.startswith(roots[0].folder_name + "/")


def test_c8_grandchild_path_nests_under_the_full_parent_path():
    grandchild = _node("Leaf", level=2)
    roots = [_node("Root", [_node("Mid", [grandchild], level=1)])]
    dsg.assign_skill_folders(roots)
    assert grandchild.folder_name == "skill-00-root/group-00-mid/group-00-leaf"


def test_c8_parent_and_children_kwd_carry_full_paths():
    roots, a_child, _ = _two_parents_same_child_label()
    rows = []
    dsg._collect_skill_rows(CTX, roots[0], "", rows)
    root_row, child_row = rows
    assert root_row["children_kwd"] == [a_child.folder_name]
    assert child_row["parent_kwd"] == roots[0].folder_name


def test_c8_skill_md_name_is_the_last_segment_and_listing_shows_segments():
    roots, a_child, _ = _two_parents_same_child_label()
    child_md = dsg.build_skill_md(a_child)
    assert "name: group-00-shared-topic\n" in child_md
    assert "name: skill-00-alpha" not in child_md
    root_md = dsg.build_skill_md(roots[0])
    assert "name: skill-00-alpha\n" in root_md
    assert "- **group-00-shared-topic/** (1 docs)" in root_md
    assert "skill-00-alpha/group-00" not in root_md


def test_c8_the_writer_names_nodes_through_the_path_helper():
    # Code review r1 #3: the cells above call the helper directly; this pins that `run_corpus2skill` uses it and
    # assigns no folder name of its own (a flat assignment there would collide again).
    import ast
    import inspect

    tree = ast.parse(inspect.getsource(dsg.run_corpus2skill))
    calls = [n for n in ast.walk(tree) if isinstance(n, ast.Call) and getattr(n.func, "id", None) == "assign_skill_folders"]
    assert len(calls) == 1
    folder_writes = [
        t for n in ast.walk(tree) if isinstance(n, (ast.Assign, ast.AugAssign))
        for t in (n.targets if isinstance(n, ast.Assign) else [n.target])
        if isinstance(t, ast.Attribute) and t.attr == "folder_name"
    ]
    assert folder_writes == []
