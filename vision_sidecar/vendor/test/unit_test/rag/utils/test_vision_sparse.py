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
import importlib.util
import sys
import types
from dataclasses import dataclass
from pathlib import Path

import pytest


REPO_ROOT = Path(__file__).resolve().parents[4]
MODULE_PATH = REPO_ROOT / "rag" / "utils" / "vision_sparse.py"


@dataclass
class _SparseVector:
    indices: list[int]
    values: list[float] | None = None


class _TokenSparseEmbeddingModel:
    def __init__(self, vocab_size=None):
        self.kind = "bm25"
        self.vocab_size = vocab_size


@pytest.fixture()
def vision_sparse_module(monkeypatch):
    common_pkg = types.ModuleType("common")
    doc_store_pkg = types.ModuleType("common.doc_store")
    doc_store_base = types.ModuleType("common.doc_store.doc_store_base")
    doc_store_base.SparseVector = _SparseVector

    rag_pkg = types.ModuleType("rag")
    rag_utils_pkg = types.ModuleType("rag.utils")
    sparse_vector_mod = types.ModuleType("rag.utils.sparse_vector")
    sparse_vector_mod.TokenSparseEmbeddingModel = _TokenSparseEmbeddingModel
    vision_rag_mod = types.ModuleType("rag.utils.vision_rag")
    vision_rag_mod.VISION_SPARSE_MODE_BM25 = "bm25"
    vision_rag_mod.VISION_SPARSE_MODE_FASTEMBED = "fastembed"
    vision_rag_mod.VISION_SPARSE_MODE_MINICOIL = "minicoil"
    vision_rag_mod.VISION_SPARSE_MODE_OFF = "off"
    vision_rag_mod.VISION_SPARSE_MODE_SENTENCE_TRANSFORMERS = "sentence_transformers"

    monkeypatch.setitem(sys.modules, "common", common_pkg)
    monkeypatch.setitem(sys.modules, "common.doc_store", doc_store_pkg)
    monkeypatch.setitem(sys.modules, "common.doc_store.doc_store_base", doc_store_base)
    monkeypatch.setitem(sys.modules, "rag", rag_pkg)
    monkeypatch.setitem(sys.modules, "rag.utils", rag_utils_pkg)
    monkeypatch.setitem(sys.modules, "rag.utils.sparse_vector", sparse_vector_mod)
    monkeypatch.setitem(sys.modules, "rag.utils.vision_rag", vision_rag_mod)

    spec = importlib.util.spec_from_file_location("test_vision_sparse_module", MODULE_PATH)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def test_sentence_transformers_sparse_model_is_cached(vision_sparse_module, monkeypatch):
    created = []

    class FakeSentenceTransformersSparseModel:
        def __init__(self, model_name):
            created.append(model_name)
            self.model_name = model_name

    monkeypatch.setattr(
        vision_sparse_module,
        "SentenceTransformersSparseModel",
        FakeSentenceTransformersSparseModel,
    )

    first = vision_sparse_module.get_vision_sparse_model("sentence_transformers", "naver/splade-v3-distilbert")
    second = vision_sparse_module.get_vision_sparse_model("sentence_transformers", "naver/splade-v3-distilbert")

    assert first is second
    assert created == ["naver/splade-v3-distilbert"]


def test_sparse_cache_separates_distinct_configs(vision_sparse_module, monkeypatch):
    created = []

    class FakeSentenceTransformersSparseModel:
        def __init__(self, model_name):
            created.append(("sentence_transformers", model_name))
            self.model_name = model_name

    class FakeFastembedSparseModel:
        def __init__(self, model_name=None):
            created.append(("fastembed", model_name))
            self.model_name = model_name

    monkeypatch.setattr(
        vision_sparse_module,
        "SentenceTransformersSparseModel",
        FakeSentenceTransformersSparseModel,
    )
    monkeypatch.setattr(
        vision_sparse_module,
        "FastembedSparseModel",
        FakeFastembedSparseModel,
    )

    sentence_model = vision_sparse_module.get_vision_sparse_model("sentence_transformers", "model-a")
    other_sentence_model = vision_sparse_module.get_vision_sparse_model("sentence_transformers", "model-b")
    fastembed_model = vision_sparse_module.get_vision_sparse_model("fastembed", "model-a")

    assert sentence_model is not other_sentence_model
    assert sentence_model is not fastembed_model
    assert created == [
        ("sentence_transformers", "model-a"),
        ("sentence_transformers", "model-b"),
        ("fastembed", "model-a"),
    ]


def test_bm25_hashes_into_the_full_32_bit_sparse_index_space(vision_sparse_module):
    # A 2**17 table made about a fifth of a real vocabulary share slots, and
    # terms sharing a slot share one rarity weight.
    model = vision_sparse_module.get_vision_sparse_model("bm25")
    assert model.vocab_size == 2**32 == vision_sparse_module.VISION_BM25_SPARSE_DIMENSIONS


def test_minicoil_default_model_name_reuses_cache(vision_sparse_module, monkeypatch):
    created = []

    class FakeFastembedSparseModel:
        def __init__(self, model_name=None):
            created.append(model_name)
            self.model_name = model_name

    monkeypatch.setattr(
        vision_sparse_module,
        "FastembedSparseModel",
        FakeFastembedSparseModel,
    )

    implicit = vision_sparse_module.get_vision_sparse_model("minicoil")
    explicit = vision_sparse_module.get_vision_sparse_model("minicoil", "Qdrant/minicoil-v1")

    assert implicit is explicit
    assert created == ["Qdrant/minicoil-v1"]
