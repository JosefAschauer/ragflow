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

import hashlib
import math
from typing import Any

from common.doc_store.doc_store_base import SparseVector
from common.string_utils import chunk_embedding_text, row_has_evidence_text
from rag.nlp import rag_tokenizer

SPARSE_VECTOR_NAME = "sparse"
SPARSE_VECTOR_FIELD = "q_sparse_vec"
DENSE_VECTOR_NAME = "dense"
MULTIVECTOR_PLACEHOLDER_NAME = "colpali"
DEFAULT_SPARSE_MODEL = ""
# Terms hash into Qdrant's full unsigned 32-bit sparse index space. The former
# 2**17 table made about a fifth of a real vocabulary share slots, and terms
# sharing a slot share one rarity weight. Stored vectors from the old space are
# re-encoded by scripts/migrate_text_sparse_space.py, which stamps each point
# with the space it was encoded in (SPARSE_SPACE_FIELD).
DEFAULT_SPARSE_VOCAB_SIZE = 2**32
SPARSE_SPACE_FIELD = "sparse_space_int"
SPARSE_RECREATED_FIELD = "sparse_recreated_bool"
ENABLED_SPARSE_MODELS = {"token", "builtin"}

_CACHED_MODEL = None
_CACHED_CONFIG = None


class TokenSparseEmbeddingModel:
    def __init__(self, vocab_size: int = DEFAULT_SPARSE_VOCAB_SIZE):
        self.vocab_size = max(int(vocab_size), 1024)

    @staticmethod
    def _normalize_text(value: Any) -> str:
        if value is None:
            return ""
        if isinstance(value, str):
            return value
        if isinstance(value, list):
            return "\n".join(str(v) for v in value if v is not None)
        return str(value)

    def _token_to_index(self, token: str) -> int:
        digest = hashlib.blake2b(token.encode("utf-8", "ignore"), digest_size=8).digest()
        return int.from_bytes(digest, byteorder="big", signed=False) % self.vocab_size

    def _encode_text(self, text: Any) -> SparseVector:
        normalized = self._normalize_text(text)
        tokens = [token for token in rag_tokenizer.tokenize(normalized).split() if token]
        if not tokens:
            return SparseVector(indices=[], values=[])
        weights = {}
        counts = {}
        for token in tokens:
            counts[token] = counts.get(token, 0) + 1
        for token, count in counts.items():
            index = self._token_to_index(token)
            weights[index] = weights.get(index, 0.0) + (1.0 + math.log1p(count))
        indices = sorted(weights.keys())
        values = [weights[index] for index in indices]
        return SparseVector(indices=indices, values=values)

    def encode(self, texts: list[Any]):
        return [self._encode_text(text) for text in texts], 0

    def encode_queries(self, text: Any):
        return self._encode_text(text), 0


def _sparse_config() -> tuple[bool, str, int]:
    # Import lazily: common.settings imports rag.nlp.search, which imports the
    # constants from this module during application bootstrap.
    from common import settings

    conf = getattr(settings, "QDRANT", {}) or {}
    model_name = str(conf.get("sparse_model", DEFAULT_SPARSE_MODEL) or "").strip().lower()
    vocab_size = int(conf.get("sparse_vocab_size", DEFAULT_SPARSE_VOCAB_SIZE) or DEFAULT_SPARSE_VOCAB_SIZE)
    enabled = bool(getattr(settings, "DOC_ENGINE_QDRANT", False)) and model_name in ENABLED_SPARSE_MODELS
    return enabled, model_name, vocab_size



def get_sparse_embedding_model():
    global _CACHED_MODEL, _CACHED_CONFIG

    enabled, model_name, vocab_size = _sparse_config()
    config = (enabled, model_name, vocab_size)
    if config == _CACHED_CONFIG:
        return _CACHED_MODEL
    _CACHED_CONFIG = config
    _CACHED_MODEL = TokenSparseEmbeddingModel(vocab_size=vocab_size) if enabled else None
    return _CACHED_MODEL



def sparse_vector_to_payload(sparse_vector: SparseVector | dict | None) -> dict | None:
    if sparse_vector is None:
        return None
    if isinstance(sparse_vector, dict):
        if "indices" in sparse_vector:
            return sparse_vector
        return None
    if not sparse_vector.indices:
        return None
    return sparse_vector.to_dict_old()



def attach_sparse_vector(row: dict, sparse_vector: SparseVector | dict | None):
    payload = sparse_vector_to_payload(sparse_vector)
    if payload is None:
        row.pop(SPARSE_VECTOR_FIELD, None)
        return False
    row[SPARSE_VECTOR_FIELD] = payload
    return True



def build_sparse_text(*parts: Any) -> str:
    # ColPali/ColQwen PR hook:
    # keep visual/page embeddings on a separate path instead of overloading this
    # text-only sparse helper.
    values = []
    for part in parts:
        if part is None:
            continue
        if isinstance(part, list):
            values.extend(str(item) for item in part if item is not None)
        else:
            values.append(str(part))
    return "\n".join(value for value in values if value)


def sparse_source_text(payload: dict) -> str:
    """Canonical text sparse input of a stored chunk, built from its fields.

    Ingestion (invariant 171) and the inv-169 re-encode migration both derive the vector from
    this, so a fresh point equals what ``migrate_text_sparse_space.py --verify`` rebuilds.

    Invariant 172: a point carrying a non-empty ``heading_prefix_kwd`` (artifact enrichment's
    heading-prefix re-embed) was embedded on ``f"{heading}\\n{content_with_weight}"``; its sparse
    input is that too. A point with ``question_kwd`` still uses its questions (``chunk_embedding_text``
    prefers them), which is the one divergence from the re-embed's dense input.

    Invariant 184 (PB-3): ``""`` when the row has no evidence text of its own
    (``row_has_evidence_text``; the heading is not counted): such a chunk carries no sparse
    vector, never a title-only one, and the store refuses one on it.
    """
    if not row_has_evidence_text(payload):
        return ""
    content = payload.get("content_with_weight")
    heading = str(payload.get("heading_prefix_kwd") or "")
    if heading:
        content = f"{heading}\n{content or ''}"
    return build_sparse_text(
        payload.get("docnm_kwd", "Title"),
        chunk_embedding_text(payload.get("question_kwd"), content, payload.get("artifact_label")),
    )


def dense_vector_field_name(vector_size: int) -> str:
    return f"q_{int(vector_size)}_vec"
