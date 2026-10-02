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
"""Pin GraphRAG structural-checkpoint persistence on Qdrant.

A GraphRAG subgraph/graph checkpoint is a vector-less JSON blob. Qdrant requires
a vector per point, so `_make_point` must persist a zero dense vector (sized to
the collection) for chunks carrying `knowledge_graph_kwd` — otherwise the insert
raised `missing_dense_vector`, was swallowed by `insert`, and the checkpoint
silently vanished (every doc reprocessed on every run; no resumability). A real
content chunk missing its embedding must STILL raise — that guard catches
embedding bugs and must not be softened.
"""
import pytest

from rag.utils.qdrant_conn import QdrantConnection, DENSE_VECTOR_NAME


def _conn(dense_size):
    conn = QdrantConnection.__new__(QdrantConnection)  # bypass network __init__
    conn._is_metadata_index = lambda name: False
    conn._is_vision_index = lambda name: False
    conn._collection_dense_size = lambda name: dense_size
    return conn


def test_kg_checkpoint_gets_zero_vector_sized_to_collection():
    conn = _conn(dense_size=8)
    chunk = {
        "id": "ckpt-1",
        "knowledge_graph_kwd": "subgraph",
        "content_with_weight": "{}",
        "available_int": 0,
    }
    _pid, _vf, point = conn._make_point("idx", chunk, "kb1")
    assert point.vector[DENSE_VECTOR_NAME] == [0.0] * 8


def test_graph_blob_checkpoint_gets_zero_vector():
    conn = _conn(dense_size=8)
    chunk = {"id": "g1", "knowledge_graph_kwd": "graph", "content_with_weight": "{}", "available_int": 0}
    _pid, _vf, point = conn._make_point("idx", chunk, "kb1")
    assert point.vector[DENSE_VECTOR_NAME] == [0.0] * 8


def test_content_chunk_without_vector_still_raises():
    conn = _conn(dense_size=8)
    # no knowledge_graph_kwd, no embedding -> must surface, not silently zero out
    with pytest.raises(ValueError, match="missing_dense_vector"):
        conn._make_point("idx", {"id": "c1", "content_with_weight": "hi"}, "kb1")


def test_vectorless_entity_chunk_still_raises():
    # entity/relation chunks MUST carry an embedding; a vector-less one is an
    # embedding bug and must raise, not be silently zero-vectored.
    conn = _conn(dense_size=8)
    with pytest.raises(ValueError, match="missing_dense_vector"):
        conn._make_point("idx", {"id": "e1", "knowledge_graph_kwd": "entity", "available_int": 0}, "kb1")


def test_available_int_1_kg_chunk_still_raises():
    # A subgraph/graph kind that is somehow retrievable (available_int=1) is
    # malformed; do not exempt it from the vector guard.
    conn = _conn(dense_size=8)
    with pytest.raises(ValueError, match="missing_dense_vector"):
        conn._make_point("idx", {"id": "s2", "knowledge_graph_kwd": "subgraph", "available_int": 1}, "kb1")


def test_kg_checkpoint_raises_when_collection_size_unknown():
    conn = _conn(dense_size=None)
    chunk = {"id": "ckpt-2", "knowledge_graph_kwd": "graph", "content_with_weight": "{}"}
    with pytest.raises(ValueError, match="missing_dense_vector"):
        conn._make_point("idx", chunk, "kb1")
