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

from __future__ import annotations

import threading
from typing import Any

from common.doc_store.doc_store_base import SparseVector
from rag.utils.sparse_vector import TokenSparseEmbeddingModel
from rag.utils.vision_rag import (
    VISION_SPARSE_MODE_BM25,
    VISION_SPARSE_MODE_FASTEMBED,
    VISION_SPARSE_MODE_MINICOIL,
    VISION_SPARSE_MODE_OFF,
    VISION_SPARSE_MODE_SENTENCE_TRANSFORMERS,
)

_CACHED_MODELS: dict[tuple[str, str], Any] = {}
_CACHE_LOCK = threading.Lock()

# bm25 hashes each term into Qdrant's full unsigned 32-bit sparse index space
# (as text_lexical does). The text sparse model's 2**17 table made about a fifth
# of a real vocabulary share slots, and terms sharing a slot share one rarity
# weight. Changing this invalidates stored bm25 vision sparse vectors.
VISION_BM25_SPARSE_DIMENSIONS = 2**32


class SentenceTransformersSparseModel:
    def __init__(self, model_name: str):
        from sentence_transformers import SparseEncoder
        import torch

        self.model = SparseEncoder(
            model_name,
            device="cuda" if torch.cuda.is_available() else "cpu",
            backend="torch",
        )

    @staticmethod
    def _tensor_to_sparse_vectors(item: Any) -> list[SparseVector]:
        import torch

        if not isinstance(item, torch.Tensor):
            raise TypeError(f"Unexpected sparse encoder output type: {type(item)}")
        if not item.is_sparse:
            item = item.to_sparse()
        item = item.coalesce()
        if item.dim() == 1:
            indices = item.indices().reshape(-1).tolist()
            values = item.values().tolist()
            return [SparseVector(indices=indices, values=values)]
        if item.dim() != 2:
            raise ValueError(f"Unexpected sparse encoder tensor shape: {tuple(item.shape)}")
        indices = item.indices()
        values = item.values()
        sample_indices, token_indices = indices[0], indices[1]
        sample_counts = torch.bincount(sample_indices, minlength=item.size(0)).tolist()
        result = []
        start = 0
        for count in sample_counts:
            if count == 0:
                result.append(SparseVector(indices=[], values=[]))
            else:
                sample_tokens = token_indices[start : start + count].tolist()
                sample_values = values[start : start + count].tolist()
                result.append(SparseVector(indices=sample_tokens, values=sample_values))
            start += count
        return result

    def encode(self, texts: list[str]) -> tuple[list[SparseVector], int]:
        if not texts:
            return [], 0
        encoded = self.model.encode_document(
            texts,
            convert_to_tensor=True,
            convert_to_sparse_tensor=True,
            save_to_cpu=True,
        )
        return self._tensor_to_sparse_vectors(encoded), 0

    def encode_queries(self, text: str) -> tuple[SparseVector | None, int]:
        encoded = self.model.encode_query(
            text,
            convert_to_tensor=True,
            convert_to_sparse_tensor=True,
            save_to_cpu=True,
        )
        vectors = self._tensor_to_sparse_vectors(encoded)
        return (vectors[0] if vectors else None), 0


class FastembedSparseModel:
    def __init__(self, model_name: str | None = None):
        from fastembed import SparseTextEmbedding

        self.model = SparseTextEmbedding(
            model_name=model_name or "prithivida/Splade_PP_en_v1",
        )

    def encode(self, texts: list[str]) -> tuple[list[SparseVector], int]:
        if not texts:
            return [], 0
        results = []
        for emb in self.model.embed(texts):
            results.append(SparseVector(
                indices=emb.indices.tolist(),
                values=emb.values.tolist(),
            ))
        return results, 0

    def encode_queries(self, text: str) -> tuple[SparseVector | None, int]:
        for emb in self.model.query_embed(text):
            return SparseVector(
                indices=emb.indices.tolist(),
                values=emb.values.tolist(),
            ), 0
        return None, 0


def get_vision_sparse_model(mode: str, model_name: str | None = None):
    mode = (mode or VISION_SPARSE_MODE_OFF).strip().lower()
    if mode == VISION_SPARSE_MODE_OFF:
        return None

    cache_model_name = (model_name or "").strip()
    if mode == VISION_SPARSE_MODE_MINICOIL:
        cache_model_name = cache_model_name or "Qdrant/minicoil-v1"

    cache_key = (mode, cache_model_name)
    with _CACHE_LOCK:
        cached = _CACHED_MODELS.get(cache_key)
        if cached is not None:
            return cached
        if mode == VISION_SPARSE_MODE_BM25:
            model = TokenSparseEmbeddingModel(vocab_size=VISION_BM25_SPARSE_DIMENSIONS)
        elif mode == VISION_SPARSE_MODE_SENTENCE_TRANSFORMERS:
            if not model_name:
                raise ValueError("vision_sparse_model_id is required when vision_sparse_mode=sentence_transformers")
            model = SentenceTransformersSparseModel(model_name)
        elif mode == VISION_SPARSE_MODE_FASTEMBED:
            model = FastembedSparseModel(model_name)
        elif mode == VISION_SPARSE_MODE_MINICOIL:
            model = FastembedSparseModel(cache_model_name)
        else:
            raise ValueError(f"Unsupported vision sparse mode: {mode}")

        _CACHED_MODELS[cache_key] = model
        return model
