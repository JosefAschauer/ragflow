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
"""Reconcile the text ``sparse`` vector of heading-prefixed points (invariant 172).

Artifact enrichment's heading-prefix re-embed stores ``heading_prefix_kwd`` and embeds
``f"{heading}\\n{content_with_weight}"``, but the inv-169 migration rebuilt every sparse vector from
the heading-less input, so the sparse half of that feature was lost. ``sparse_source_text`` now
honours the marker; this module rewrites the ``sparse`` named vector of every point that carries a
non-empty ``heading_prefix_kwd`` to the canonical encoding.

Only the ``sparse`` named vector is written (``update_vectors``, or ``delete_vectors`` when the
canonical vector is empty); payload, dense and other vectors are never touched, and a point whose
stored vector already equals the canonical one is skipped, so a run is resumable and repeatable.
There is no per-point fence: apply requires ALL writers quiet (API server and every executor), which
the script checks before the first write.
"""

from __future__ import annotations

import math
import os
import time
import urllib.error
import urllib.request
from dataclasses import dataclass

from qdrant_client import models

from rag.utils.dataset_language import payload_language
from rag.utils.sparse_vector import SPARSE_VECTOR_NAME, TokenSparseEmbeddingModel, sparse_source_text

HEADING_FIELD = "heading_prefix_kwd"
# The same setting and default as rag/svr/task_executor.py (importing that module starts the executor).
WORKER_HEARTBEAT_TIMEOUT = int(os.environ.get("WORKER_HEARTBEAT_TIMEOUT", "120"))


@dataclass
class ReconcileCounts:
    scoped: int
    mismatched: int
    written: int = 0


def _text(value) -> str:
    return value.decode() if isinstance(value, (bytes, bytearray)) else str(value)


def fresh_executor_heartbeats(redis, now_ts: float | None = None, timeout: float | None = None) -> list[str]:
    """Names of task executors whose last heartbeat is within the timeout.

    ``redis`` is a raw redis client. Executors register in the ``TASKEXE`` set and
    ``task_executor.report_status`` writes one zset per consumer scored by time.
    """
    now_ts = time.time() if now_ts is None else now_ts
    timeout = WORKER_HEARTBEAT_TIMEOUT if timeout is None else timeout
    fresh = []
    for member in redis.smembers("TASKEXE") or []:
        name = _text(member)
        last = redis.zrevrange(name, 0, 0, withscores=True)
        if last and now_ts - float(last[0][1]) <= timeout:
            fresh.append(name)
    return sorted(fresh)


def api_answers(url: str, timeout: float = 3.0) -> bool:
    """True when anything answers the ping URL (any HTTP response, even an error status)."""
    try:
        with urllib.request.urlopen(url, timeout=timeout):
            return True
    except urllib.error.HTTPError:
        return True  # a server answered
    except (urllib.error.URLError, OSError, ValueError):
        return False


def writers_quiet_problems(redis, api_url: str, *, now_ts: float | None = None, timeout: float | None = None, ping=api_answers) -> list[str]:
    """Reasons ``--apply`` must refuse; empty when no executor heartbeat is fresh and the API is down."""
    problems = []
    fresh = fresh_executor_heartbeats(redis, now_ts, timeout)
    if fresh:
        problems.append(f"task executor heartbeat is fresh for: {', '.join(fresh)}")
    if ping(api_url):
        problems.append(f"the API server answers {api_url}")
    return problems


def _same_vector(stored, expected) -> bool:
    actual = dict(zip(stored.indices, stored.values)) if stored is not None else {}
    wanted = dict(zip(expected.indices, expected.values or []))
    return actual.keys() == wanted.keys() and all(math.isclose(actual[i], v, rel_tol=1e-6, abs_tol=1e-7) for i, v in wanted.items())


class HeadingPrefixSparseReconciler:
    def __init__(self, client, collection_name: str, vocab_size: int, *, doc_ids: list[str] | None = None):
        from rag.utils.text_lexical_migration import is_ordinary_text_collection

        if not collection_name.startswith("ragflow_") or not is_ordinary_text_collection(collection_name):
            raise ValueError(f"only ordinary text collections carry the model sparse vector, not {collection_name!r}")
        self.client = client
        self.collection_name = collection_name
        self.model = TokenSparseEmbeddingModel(vocab_size=int(vocab_size))
        self.doc_ids = doc_ids

    def _scope_filter(self) -> models.Filter:
        must: list[models.Condition] = []
        if self.doc_ids is not None:
            must.append(models.FieldCondition(key="doc_id", match=models.MatchAny(any=list(self.doc_ids))))
        must_not: list[models.Condition] = [
            models.IsEmptyCondition(is_empty=models.PayloadField(key=HEADING_FIELD)),
            models.IsNullCondition(is_null=models.PayloadField(key=HEADING_FIELD)),
            models.FieldCondition(key=HEADING_FIELD, match=models.MatchValue(value="")),
        ]
        return models.Filter(must=must or None, must_not=must_not)

    def _scan(self, batch_size: int):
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
                payload = dict(point.payload or {})
                if not str(payload.get(HEADING_FIELD) or ""):
                    continue
                yield point, payload
            if offset is None:
                return

    def _expected(self, payload: dict):
        text = sparse_source_text(payload)
        if not text:
            # Invariant 184 (PB-3): a row without evidence text carries no sparse vector; never encode "".
            return models.SparseVector(indices=[], values=[])
        with payload_language(payload):  # F-Q-15: the point's dataset language
            return self.model.encode_queries(text)[0]

    @staticmethod
    def _stored(point):
        vectors = getattr(point, "vector", None) or {}
        return vectors.get(SPARSE_VECTOR_NAME) if isinstance(vectors, dict) else None

    def count(self, batch_size: int = 256) -> ReconcileCounts:
        """Read-only: how many heading-prefixed points exist and how many differ from canonical."""
        scoped = mismatched = 0
        for point, payload in self._scan(batch_size):
            scoped += 1
            if not _same_vector(self._stored(point), self._expected(payload)):
                mismatched += 1
        return ReconcileCounts(scoped=scoped, mismatched=mismatched)

    verify = count

    def apply(self, batch_size: int = 256, *, writes_paused: bool = False) -> ReconcileCounts:
        if not writes_paused:
            raise ValueError("apply requires writes_paused=True after stopping every writer")
        if batch_size <= 0:
            raise ValueError("batch_size must be positive")
        scoped = mismatched = written = 0
        rewrites, emptied = [], []

        def flush():
            nonlocal written
            if rewrites:
                self.client.update_vectors(collection_name=self.collection_name, points=list(rewrites), wait=True)
            if emptied:
                self.client.delete_vectors(collection_name=self.collection_name, vectors=[SPARSE_VECTOR_NAME], points=list(emptied), wait=True)
            written += len(rewrites) + len(emptied)
            rewrites.clear()
            emptied.clear()

        for point, payload in self._scan(batch_size):
            scoped += 1
            expected = self._expected(payload)
            if _same_vector(self._stored(point), expected):
                continue  # idempotent resume
            mismatched += 1
            if expected.indices:
                rewrites.append(
                    models.PointVectors(
                        id=point.id,
                        vector={SPARSE_VECTOR_NAME: models.SparseVector(indices=list(expected.indices), values=list(expected.values or []))},
                    )
                )
            else:
                emptied.append(point.id)
            if len(rewrites) + len(emptied) >= batch_size:
                flush()
        flush()
        return ReconcileCounts(scoped=scoped, mismatched=mismatched, written=written)
