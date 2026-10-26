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
"""Re-encode stored text ``sparse`` vectors into the current hash space (invariant 169).

The model sparse vector hashes each term into ``sparse_vocab_size`` slots. It was
2**17, which merged about a fifth of a real vocabulary; it is now 2**32. A hash
cannot be reversed, so every stored vector is rebuilt from the point's payload
with ingestion's input (``build_sparse_text(title, chunk_embedding_text(...))``).

Selection is by marker: a point not yet stamped with ``SPARSE_SPACE_FIELD ==
target`` is pending. A pending point that carries a sparse vector is re-encoded
(an empty result deletes the vector — Qdrant rejects empty ones); every pending
point is then stamped. That makes the run resumable, countable and safe to
repeat. Apply requires all writers to be drained: payload reads, vector writes
and the final marker are separate operations. Keep the API and executors stopped
until migration and verification finish with the new configured hash space.
``text_lexical`` and dense vectors are untouched. The marker records migration
completion; ordinary ingestion does not stamp it, so later new points can be
pending even when they were already encoded in the new space.
"""

from __future__ import annotations

from dataclasses import dataclass
import math

from qdrant_client import models

from rag.utils.sparse_vector import (
    SPARSE_SPACE_FIELD,
    SPARSE_RECREATED_FIELD,
    SPARSE_VECTOR_NAME,
    TokenSparseEmbeddingModel,
    sparse_source_text,
)
from rag.utils.dataset_language import payload_language
from rag.utils.text_lexical_migration import is_ordinary_text_collection


# ``sparse_source_text`` lives in rag.utils.sparse_vector (ingestion must not import this module,
# which pulls in qdrant_client) and is re-exported here for the migration and its callers.
# Historical upload/dataflow paths used raw content or summary without title; rebuilding from the
# stored payload intentionally canonicalizes that input.


@dataclass
class SparseSpaceCounts:
    total: int
    pending: int


class TextSparseSpaceMigrator:
    def __init__(self, client, collection_name: str, target_vocab_size: int, *, doc_ids: list[str] | None = None, recreate_missing: bool = False):
        if not collection_name.startswith("ragflow_") or not is_ordinary_text_collection(collection_name):
            raise ValueError(f"only ordinary text collections carry the model sparse vector, not {collection_name!r}")
        self.client = client
        self.collection_name = collection_name
        self.target = int(target_vocab_size)
        if not 1024 <= self.target <= 2**32:
            raise ValueError("target_vocab_size must be between 1024 and 2**32")
        self.model = TokenSparseEmbeddingModel(vocab_size=self.target)
        self.doc_ids = doc_ids
        self.recreate_missing = recreate_missing

    def _scope_filter(self):
        if self.doc_ids is None:
            return models.Filter()
        if not self.doc_ids:
            # MatchAny([]) is deliberately a match-none scope, never an omitted filter.
            return models.Filter(must=[models.FieldCondition(key="doc_id", match=models.MatchAny(any=[]))])
        return models.Filter(must=[models.FieldCondition(key="doc_id", match=models.MatchAny(any=self.doc_ids))])

    def _pending_filter(self):
        completed: list[models.Condition] = [models.FieldCondition(key=SPARSE_SPACE_FIELD, match=models.MatchValue(value=self.target))]
        if self.recreate_missing:
            completed.append(models.FieldCondition(key=SPARSE_RECREATED_FIELD, match=models.MatchValue(value=True)))
        return models.Filter(must=self._scope_filter().must, must_not=models.Filter(must=completed))

    def counts(self) -> SparseSpaceCounts:
        total = self.client.count(collection_name=self.collection_name, count_filter=self._scope_filter(), exact=True).count
        pending = self.client.count(collection_name=self.collection_name, count_filter=self._pending_filter(), exact=True).count
        return SparseSpaceCounts(total=int(total), pending=int(pending))

    def apply(self, batch_size: int = 256, *, writes_paused: bool = False) -> SparseSpaceCounts:
        if not writes_paused:
            raise ValueError("apply requires writes_paused=True after draining all writers")
        if batch_size <= 0:
            raise ValueError("batch_size must be positive")
        done: set = set()
        while True:
            # A stamped point leaves the pending filter, so each scan starts anew
            # (no cursor held across writes).
            points, _next = self.client.scroll(
                collection_name=self.collection_name,
                scroll_filter=self._pending_filter(),
                limit=batch_size,
                with_payload=True,
                with_vectors=[SPARSE_VECTOR_NAME],
            )
            if not points:
                return self.counts()
            repeated = [point.id for point in points if point.id in done]
            if repeated:
                raise RuntimeError(f"{self.collection_name}: points stay pending after being stamped: {repeated[:5]}")
            self._reencode_batch(points)
            done.update(point.id for point in points)

    def verify(self, batch_size: int = 256) -> SparseSpaceCounts:
        """Read every stored sparse vector and compare it with fresh encoding.

        This must run with writers still drained. A completion marker alone is
        insufficient evidence that the stored vector matches its payload.
        """
        if batch_size <= 0:
            raise ValueError("batch_size must be positive")
        counts = self.counts()
        if counts.pending:
            raise RuntimeError(f"{self.collection_name}: {counts.pending} points remain pending")
        offset = None
        while True:
            points, offset = self.client.scroll(
                collection_name=self.collection_name,
                offset=offset,
                scroll_filter=self._scope_filter(),
                limit=batch_size,
                with_payload=True,
                with_vectors=[SPARSE_VECTOR_NAME],
            )
            for point in points:
                vectors = getattr(point, "vector", None) or {}
                stored = vectors.get(SPARSE_VECTOR_NAME) if isinstance(vectors, dict) else None
                text = sparse_source_text(dict(point.payload or {}))
                if not text:
                    # no evidence text: no sparse vector is expected, and none is recreated (PB-3). An
                    # explicitly empty sparse vector (the shape of a point written without one) is none.
                    if stored is not None and list(stored.indices or []):
                        raise RuntimeError(f"{self.collection_name}: point {point.id} has no evidence text but a sparse vector")
                    continue
                if stored is None and not self.recreate_missing:
                    continue  # points without a model sparse vector are intentionally preserved
                with payload_language(point.payload):  # F-Q-15: the point's dataset language
                    expected = self.model.encode_queries(text)[0]
                actual: dict[int, float] = dict(zip(stored.indices, stored.values)) if stored is not None else {}
                wanted: dict[int, float] = dict(zip(expected.indices, expected.values or []))
                if actual.keys() != wanted.keys() or any(
                    not math.isclose(actual[index], value, rel_tol=1e-6, abs_tol=1e-7)
                    for index, value in wanted.items()
                ):
                    raise RuntimeError(f"{self.collection_name}: sparse vector differs from payload for point {point.id}")
            if offset is None:
                return counts

    def _reencode_batch(self, points) -> None:
        rewrites, emptied = [], []
        for point in points:
            vectors = getattr(point, "vector", None) or {}
            stored = isinstance(vectors, dict) and vectors.get(SPARSE_VECTOR_NAME) is not None
            text = sparse_source_text(dict(point.payload or {}))
            if not text:
                # no evidence text (PB-3): an existing vector is emptied, a missing one never recreated
                if stored and list(vectors[SPARSE_VECTOR_NAME].indices or []):
                    emptied.append(point.id)
                continue
            if not self.recreate_missing and not stored:
                continue  # never had a model sparse vector: nothing to re-encode
            with payload_language(point.payload):  # F-Q-15: the point's dataset language
                vector = self.model.encode_queries(text)[0]
            if vector.indices:
                rewrites.append(models.PointVectors(
                    id=point.id,
                    vector={SPARSE_VECTOR_NAME: models.SparseVector(indices=list(vector.indices), values=list(vector.values or []))},
                ))
            else:
                emptied.append(point.id)
        if rewrites:
            self.client.update_vectors(collection_name=self.collection_name, points=rewrites, wait=True)
        if emptied:
            self.client.delete_vectors(collection_name=self.collection_name, vectors=[SPARSE_VECTOR_NAME], points=emptied, wait=True)
        # Stamp last: an interrupted batch stays pending and is redone.
        marker = {SPARSE_SPACE_FIELD: self.target}
        if self.recreate_missing:
            marker[SPARSE_RECREATED_FIELD] = True
        self.client.set_payload(
            collection_name=self.collection_name,
            payload=marker,
            points=[point.id for point in points],
            wait=True,
        )
