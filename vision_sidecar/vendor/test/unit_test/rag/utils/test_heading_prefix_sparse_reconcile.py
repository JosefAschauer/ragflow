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
"""Invariant 172 (C): heading-prefixed points carry the canonical sparse vector.

Covers ``sparse_source_text`` with a heading, the reconciliation library (real in-memory Qdrant)
and the script's preflight (fresh executor heartbeat, live API ping, ``--writes-paused``).
"""

import time
from unittest.mock import MagicMock

import pytest
from qdrant_client import QdrantClient, models

from rag.utils.heading_prefix_sparse_reconcile import (
    HeadingPrefixSparseReconciler,
    fresh_executor_heartbeats,
    writers_quiet_problems,
)
from rag.utils.sparse_vector import DEFAULT_SPARSE_VOCAB_SIZE, TokenSparseEmbeddingModel, sparse_source_text
from scripts import reconcile_heading_prefix_sparse as script

TARGET = DEFAULT_SPARSE_VOCAB_SIZE
COLLECTION = "ragflow_tenant"
MODEL = TokenSparseEmbeddingModel(vocab_size=TARGET)


@pytest.fixture(autouse=True)
def _isolate_dataset_language(monkeypatch):
    """RC-166: the points' dataset "kb" has no dataset row ((False, None)), so it has no language (None), as the
    database answered. A per-test language cache keeps the lookup exercised and the answer from leaking."""
    from api.db.services.knowledgebase_service import KnowledgebaseService
    from rag.utils import dataset_language

    monkeypatch.setattr(dataset_language, "_LANGUAGES", {})
    monkeypatch.setattr(KnowledgebaseService, "get_by_id", classmethod(lambda cls, _kb_id: (False, None)))


def _canonical(payload):
    vec = MODEL.encode_queries(sparse_source_text(payload))[0]
    return models.SparseVector(indices=list(vec.indices), values=list(vec.values))


def test_sparse_source_text_honours_the_heading_prefix():
    base = {"docnm_kwd": "Book.pdf", "content_with_weight": "body text"}
    assert sparse_source_text(base) == "Book.pdf\nbody text"
    assert sparse_source_text({**base, "heading_prefix_kwd": "Chapter 3"}) == "Book.pdf\nChapter 3\nbody text"
    assert sparse_source_text({**base, "heading_prefix_kwd": ""}) == "Book.pdf\nbody text"


def test_sparse_source_text_heading_with_questions_still_uses_the_questions():
    payload = {"docnm_kwd": "Book.pdf", "content_with_weight": "body", "heading_prefix_kwd": "Chapter 3", "question_kwd": ["why?"]}
    assert sparse_source_text(payload) == "Book.pdf\nwhy?"


@pytest.fixture
def qdrant():
    client = QdrantClient(":memory:")
    client.create_collection(
        COLLECTION,
        vectors_config={"dense": models.VectorParams(size=2, distance=models.Distance.DOT)},
        sparse_vectors_config={"sparse": models.SparseVectorParams(), "text_lexical": models.SparseVectorParams()},
    )
    stale = models.SparseVector(indices=[7], values=[3.0])

    def point(pid, doc, extra, sparse):
        payload = {"doc_id": doc, "kb_id": "kb", "docnm_kwd": "Book.pdf", "content_with_weight": f"alpha beta {pid}", **extra}
        vectors = {"dense": [0.5, 0.25], "text_lexical": models.SparseVector(indices=[1], values=[2.0])}
        if sparse is not None:
            vectors["sparse"] = sparse
        return models.PointStruct(id=pid, payload=payload, vector=vectors)

    heading = {"heading_prefix_kwd": "Chapter 3"}
    good_payload = {"doc_id": "d1", "kb_id": "kb", "docnm_kwd": "Book.pdf", "content_with_weight": "alpha beta 2", **heading}
    client.upsert(
        COLLECTION,
        [
            point(1, "d1", heading, stale),  # live state: heading-less vector → mismatch
            point(2, "d1", heading, _canonical(good_payload)),  # already canonical → skipped
            point(3, "d1", {}, stale),  # no heading → out of scope, untouched
            point(4, "d1", {"heading_prefix_kwd": ""}, stale),  # rolled back → out of scope
            point(5, "d1", heading, None),  # heading but no sparse vector → written
            point(6, "other", heading, stale),  # another document → outside --doc-ids
        ],
        wait=True,
    )
    yield client
    client.close()


def _snapshot(client):
    return {p.id: p for p in client.retrieve(COLLECTION, [1, 2, 3, 4, 5, 6], with_payload=True, with_vectors=True)}


def _spy(client):
    client.update_vectors = MagicMock(wraps=client.update_vectors)
    client.delete_vectors = MagicMock(wraps=client.delete_vectors)
    return client


def test_dry_run_counts_scope_and_mismatches_without_writing(qdrant):
    _spy(qdrant)
    counts = HeadingPrefixSparseReconciler(qdrant, COLLECTION, TARGET).count()
    assert (counts.scoped, counts.mismatched, counts.written) == (4, 3, 0)  # points 1, 2, 5, 6; 1, 5, 6 differ
    qdrant.update_vectors.assert_not_called()


def test_apply_rewrites_only_mismatched_sparse_vectors_and_nothing_else(qdrant):
    before = _snapshot(qdrant)
    _spy(qdrant)
    counts = HeadingPrefixSparseReconciler(qdrant, COLLECTION, TARGET, doc_ids=["d1"]).apply(batch_size=1, writes_paused=True)
    after = _snapshot(qdrant)

    assert (counts.scoped, counts.mismatched, counts.written) == (3, 2, 2)  # 1, 2, 5 in scope; 1 and 5 written
    for pid in (1, 5):
        assert after[pid].vector["sparse"].indices == _canonical(after[pid].payload).indices
        assert after[pid].vector["sparse"].values == pytest.approx(_canonical(after[pid].payload).values)
    # untouched: canonical point 2, no-heading point 3, rolled-back point 4, other document 6
    for pid in (2, 3, 4, 6):
        assert after[pid].vector["sparse"] == before[pid].vector["sparse"]
    # sparse only: payload, dense and text_lexical are identical everywhere
    for pid in before:
        assert after[pid].payload == before[pid].payload
        assert after[pid].vector["dense"] == before[pid].vector["dense"]
        assert after[pid].vector["text_lexical"] == before[pid].vector["text_lexical"]
    written_ids = {p.id for call in qdrant.update_vectors.call_args_list for p in call.kwargs["points"]}
    assert written_ids == {1, 5}


def test_apply_is_idempotent_and_verify_reports_zero_afterwards(qdrant):
    recon = HeadingPrefixSparseReconciler(qdrant, COLLECTION, TARGET)
    assert recon.apply(writes_paused=True).written == 3  # 1, 5, 6
    _spy(qdrant)
    again = recon.apply(writes_paused=True)
    assert again.written == 0 and again.mismatched == 0
    qdrant.update_vectors.assert_not_called()
    assert recon.verify().mismatched == 0


def test_apply_requires_the_writes_paused_acknowledgement(qdrant):
    with pytest.raises(ValueError):
        HeadingPrefixSparseReconciler(qdrant, COLLECTION, TARGET).apply()


def test_an_empty_canonical_vector_deletes_the_sparse_vector(qdrant, monkeypatch):
    recon = HeadingPrefixSparseReconciler(qdrant, COLLECTION, TARGET, doc_ids=["d1"])
    monkeypatch.setattr(recon, "_expected", lambda payload: models.SparseVector(indices=[], values=[]))
    _spy(qdrant)
    recon.apply(writes_paused=True)
    deleted = {pid for call in qdrant.delete_vectors.call_args_list for pid in call.kwargs["points"]}
    assert deleted == {1, 2}  # point 5 has no stored vector and the expected one is empty: equal, skipped
    assert "sparse" not in _snapshot(qdrant)[1].vector


def test_vision_and_metadata_collections_are_refused(qdrant):
    for name in ("ragflow_tenant_kb_vision", "ragflow_doc_meta_tenant", "unrelated_collection"):
        with pytest.raises(ValueError):
            HeadingPrefixSparseReconciler(qdrant, name, TARGET)


# --- preflight ----------------------------------------------------------------------------


class _FakeRedis:
    def __init__(self, beats):
        self.beats = beats  # name -> last heartbeat timestamp

    def smembers(self, key):
        assert key == "TASKEXE"
        return {n.encode() for n in self.beats}

    def zrevrange(self, name, start, stop, withscores=False):
        ts = self.beats[name]
        return [(b"hb", ts)] if ts is not None else []


def test_fresh_heartbeat_detection_uses_the_timeout():
    now = time.time()
    redis = _FakeRedis({"fresh": now - 5, "stale": now - 3600, "empty": None})
    assert fresh_executor_heartbeats(redis, now, 120) == ["fresh"]


def test_preflight_problems_cover_heartbeat_and_api():
    now = time.time()
    problems = writers_quiet_problems(_FakeRedis({"x": now}), "http://api/ping", now_ts=now, timeout=120, ping=lambda url: True)
    assert len(problems) == 2
    assert writers_quiet_problems(_FakeRedis({"x": now - 999}), "http://api/ping", now_ts=now, timeout=120, ping=lambda url: False) == []


def _run(qdrant, argv, redis, ping):
    return script.main(argv, client_factory=lambda: qdrant, redis_factory=lambda: redis, ping=ping)


def test_script_apply_refuses_without_writes_paused(qdrant):
    with pytest.raises(SystemExit):
        _run(qdrant, [COLLECTION, "--apply"], _FakeRedis({}), lambda url: False)


def test_script_apply_refuses_on_a_fresh_executor_heartbeat(qdrant):
    _spy(qdrant)
    rc = _run(qdrant, [COLLECTION, "--apply", "--writes-paused"], _FakeRedis({"exec": time.time()}), lambda url: False)
    assert rc == 3
    qdrant.update_vectors.assert_not_called()


def test_script_apply_refuses_when_the_api_answers(qdrant):
    _spy(qdrant)
    rc = _run(qdrant, [COLLECTION, "--apply", "--writes-paused"], _FakeRedis({"exec": time.time() - 9999}), lambda url: True)
    assert rc == 3
    qdrant.update_vectors.assert_not_called()


def test_script_apply_then_verify_when_everything_is_quiet(qdrant, capsys):
    quiet = _FakeRedis({"exec": time.time() - 9999})
    assert _run(qdrant, [COLLECTION, "--verify"], quiet, lambda url: True) == 1  # mismatches exist; verify never needs the preflight
    assert _run(qdrant, [COLLECTION, "--apply", "--writes-paused"], quiet, lambda url: False) == 0
    assert _run(qdrant, [COLLECTION, "--verify"], quiet, lambda url: True) == 0
    assert '"mismatched": 0' in capsys.readouterr().out


def test_script_refuses_vision_collections(qdrant):
    with pytest.raises(SystemExit):
        _run(qdrant, ["ragflow_tenant_kb_vision"], _FakeRedis({}), lambda url: False)
