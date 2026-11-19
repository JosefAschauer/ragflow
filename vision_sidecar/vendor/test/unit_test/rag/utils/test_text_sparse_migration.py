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
"""Invariant 169: stored text sparse vectors are re-encoded into the 2**32 space."""

from types import SimpleNamespace

import pytest

from rag.utils.sparse_vector import DEFAULT_SPARSE_VOCAB_SIZE, SPARSE_SPACE_FIELD, TokenSparseEmbeddingModel
from rag.utils.text_sparse_migration import TextSparseSpaceMigrator, sparse_source_text

TARGET = 2**32


@pytest.fixture(autouse=True)
def _isolate_dataset_language(monkeypatch):
    """RC-166: the points' dataset "kb" has no dataset row ((False, None)), so it has no language (None), as the
    database answered. A per-test language cache keeps the lookup exercised and the answer from leaking."""
    from api.db.services.knowledgebase_service import KnowledgebaseService
    from rag.utils import dataset_language

    monkeypatch.setattr(dataset_language, "_LANGUAGES", {})
    monkeypatch.setattr(KnowledgebaseService, "get_by_id", classmethod(lambda cls, _kb_id: (False, None)))


class _FakeQdrant:
    def __init__(self, points):
        # id -> {"payload": dict, "sparse": object | None}
        self.points = points
        self.updated, self.deleted = {}, []

    def _pending(self):
        return [pid for pid, p in self.points.items() if p["payload"].get(SPARSE_SPACE_FIELD) != TARGET]

    def count(self, collection_name, count_filter=None, exact=True):
        return SimpleNamespace(count=len(self._pending()) if count_filter is not None and count_filter.must_not else len(self.points))

    def scroll(self, collection_name, scroll_filter, limit, with_payload, with_vectors):
        batch = self._pending()[:limit]
        return [SimpleNamespace(id=pid, payload=dict(self.points[pid]["payload"]),
                                vector={"sparse": self.points[pid]["sparse"]} if self.points[pid]["sparse"] else {})
                for pid in batch], None

    def update_vectors(self, collection_name, points, wait):
        for p in points:
            self.updated[p.id] = p.vector["sparse"]

    def delete_vectors(self, collection_name, vectors, points, wait):
        self.deleted.extend(points)

    def set_payload(self, collection_name, payload, points, wait):
        for pid in points:
            self.points[pid]["payload"].update(payload)


def test_the_text_sparse_space_is_the_full_32_bit_index_space():
    assert DEFAULT_SPARSE_VOCAB_SIZE == TARGET


def test_sparse_source_text_is_ingestions_input():
    payload = {"docnm_kwd": "Book.pdf", "question_kwd": [], "artifact_label": "Table 1",
               "content_with_weight": "<table><tr><td>cell</td></tr></table>"}
    assert sparse_source_text(payload) == "Book.pdf\nTable 1\ncell"
    assert sparse_source_text({"docnm_kwd": "Book.pdf", "question_kwd": ["why?"], "content_with_weight": "body"}) == "Book.pdf\nwhy?"


def test_apply_reencodes_only_points_that_carry_a_sparse_vector_and_stamps_all():
    client = _FakeQdrant({
        "a": {"payload": {"docnm_kwd": "Book.pdf", "content_with_weight": "alpha beta"}, "sparse": object()},
        "b": {"payload": {"docnm_kwd": "Book.pdf", "content_with_weight": "gamma"}, "sparse": None},
    })
    migrator = TextSparseSpaceMigrator(client, "ragflow_tenant", TARGET)
    assert migrator.counts().pending == 2

    counts = migrator.apply(batch_size=1, writes_paused=True)

    expected = TokenSparseEmbeddingModel(vocab_size=TARGET).encode_queries("Book.pdf\nalpha beta")[0]
    assert set(client.updated) == {"a"}
    assert client.updated["a"].indices == list(expected.indices)
    assert client.updated["a"].values == list(expected.values or [])
    assert counts.pending == 0 and counts.total == 2
    assert all(p["payload"][SPARSE_SPACE_FIELD] == TARGET for p in client.points.values())

    # Repeat-safe: nothing is pending, nothing is rewritten.
    client.updated.clear()
    migrator.apply(writes_paused=True)
    assert client.updated == {}


def test_a_stamp_that_does_not_stick_fails_instead_of_looping(monkeypatch):
    client = _FakeQdrant({"a": {"payload": {"docnm_kwd": "Book.pdf", "content_with_weight": "alpha"}, "sparse": object()}})
    monkeypatch.setattr(client, "set_payload", lambda **_kwargs: None)
    with pytest.raises(RuntimeError, match="stay pending"):
        TextSparseSpaceMigrator(client, "ragflow_tenant", TARGET).apply(writes_paused=True)


def test_vision_and_metadata_collections_are_refused():
    with pytest.raises(ValueError):
        TextSparseSpaceMigrator(_FakeQdrant({}), "ragflow_tenant_kb_vision", TARGET)
    with pytest.raises(ValueError):
        TextSparseSpaceMigrator(_FakeQdrant({}), "ragflow_doc_meta_tenant", TARGET)
    with pytest.raises(ValueError):
        TextSparseSpaceMigrator(_FakeQdrant({}), "unrelated_collection", TARGET)


@pytest.fixture
def local_qdrant():
    from qdrant_client import QdrantClient, models

    client = QdrantClient(":memory:")
    client.create_collection("ragflow_tenant", vectors_config={"dense": models.VectorParams(size=2, distance=models.Distance.DOT)},
                             sparse_vectors_config={"sparse": models.SparseVectorParams(), "text_lexical": models.SparseVectorParams()})
    points = []
    for pid, doc, with_sparse in [(1, "done", True), (2, "done", False), (3, "failed", True), (4, "cancelled", False)]:
        payload = {"doc_id": doc, "kb_id": "kb", "content_with_weight": f"alpha beta {pid}", "docnm_kwd": "Book.pdf", "img_id": f"image-{pid}"}
        vectors = {"dense": [0.5, 0.25], "text_lexical": models.SparseVector(indices=[1], values=[2.0])}
        if with_sparse:
            vectors["sparse"] = models.SparseVector(indices=[7], values=[3.0])
        points.append(models.PointStruct(id=pid, payload=payload, vector=vectors))
    client.upsert("ragflow_tenant", points, wait=True)
    yield client
    client.close()


def test_scoped_recreation_preserves_all_other_evidence_and_failed_documents(local_qdrant):
    before = {p.id: p for p in local_qdrant.retrieve("ragflow_tenant", [1, 2, 3, 4], with_payload=True, with_vectors=True)}
    migrator = TextSparseSpaceMigrator(local_qdrant, "ragflow_tenant", TARGET, doc_ids=["done"], recreate_missing=True)
    assert migrator.counts().total == migrator.counts().pending == 2
    assert migrator.apply(batch_size=1, writes_paused=True).pending == 0
    assert migrator.verify(batch_size=1).total == 2
    after = {p.id: p for p in local_qdrant.retrieve("ragflow_tenant", [1, 2, 3, 4], with_payload=True, with_vectors=True)}
    for pid in [1, 2]:
        payload = dict(after[pid].payload)
        assert payload.pop(SPARSE_SPACE_FIELD) == TARGET
        assert payload.pop("sparse_recreated_bool") is True
        assert payload == before[pid].payload
        assert after[pid].vector["dense"] == before[pid].vector["dense"]
        assert after[pid].vector["text_lexical"] == before[pid].vector["text_lexical"]
        assert max(after[pid].vector["sparse"].indices) > 2**17
    assert after[3] == before[3]
    assert after[4] == before[4]
    assert migrator.apply(writes_paused=True).pending == 0


def test_verify_rejects_a_missing_vector_even_when_marker_says_complete(local_qdrant):
    migrator = TextSparseSpaceMigrator(local_qdrant, "ragflow_tenant", TARGET, doc_ids=["done"], recreate_missing=True)
    migrator.apply(writes_paused=True)
    local_qdrant.delete_vectors("ragflow_tenant", ["sparse"], points=[2], wait=True)
    with pytest.raises(RuntimeError, match="differs from payload"):
        migrator.verify()


def test_interrupted_vector_batch_is_unstamped_and_can_resume(local_qdrant, monkeypatch):
    migrator = TextSparseSpaceMigrator(local_qdrant, "ragflow_tenant", TARGET, doc_ids=["done"], recreate_missing=True)
    stamp = local_qdrant.set_payload
    monkeypatch.setattr(local_qdrant, "set_payload", lambda **kwargs: (_ for _ in ()).throw(RuntimeError("interrupted")))
    with pytest.raises(RuntimeError, match="interrupted"):
        migrator.apply(writes_paused=True)
    assert migrator.counts().pending == 2
    monkeypatch.setattr(local_qdrant, "set_payload", stamp)
    assert migrator.apply(writes_paused=True).pending == 0
    assert migrator.verify().total == 2


def test_empty_document_scope_cannot_expand_to_whole_collection(local_qdrant):
    migrator = TextSparseSpaceMigrator(local_qdrant, "ragflow_tenant", TARGET, doc_ids=[], recreate_missing=True)
    assert migrator.counts().total == 0
    assert migrator.apply(writes_paused=True).total == 0
    assert local_qdrant.count("ragflow_tenant").count == 4


def test_empty_encoding_deletes_only_model_sparse_and_verifies(local_qdrant, monkeypatch):
    from common.doc_store.doc_store_base import SparseVector
    migrator = TextSparseSpaceMigrator(local_qdrant, "ragflow_tenant", TARGET, doc_ids=["done"], recreate_missing=True)
    monkeypatch.setattr(migrator.model, "encode_queries", lambda text: (SparseVector(indices=[], values=[]), 0))
    assert migrator.apply(writes_paused=True).pending == 0
    assert migrator.verify().total == 2
    for point in local_qdrant.retrieve("ragflow_tenant", [1, 2], with_vectors=True):
        assert "sparse" not in point.vector
        assert set(point.vector) == {"dense", "text_lexical"}


def test_apply_requires_drained_writers_and_a_positive_batch_size():
    migrator = TextSparseSpaceMigrator(_FakeQdrant({}), "ragflow_tenant", TARGET)
    with pytest.raises(ValueError, match="draining"):
        migrator.apply()
    with pytest.raises(ValueError, match="positive"):
        migrator.apply(0, writes_paused=True)


@pytest.mark.parametrize("size", [0, 1023, 2**32 + 1])
def test_target_space_must_fit_qdrants_unsigned_32_bit_indices(size):
    with pytest.raises(ValueError, match="target_vocab_size"):
        TextSparseSpaceMigrator(_FakeQdrant({}), "ragflow_tenant", size)


@pytest.mark.parametrize("args", [
    ["--apply"], ["ragflow_tenant", "--apply"], ["unrelated_collection"],
    ["ragflow_tenant_vision"], ["ragflow_doc_meta_tenant"],
    ["ragflow_tenant", "--apply", "--verify", "--writes-paused"],
])
def test_cli_rejects_invalid_scope_before_connecting(args, monkeypatch):
    from scripts import migrate_text_sparse_space as cli
    monkeypatch.setattr(cli, "_client", lambda: pytest.fail("must reject before any datastore connection"))
    with pytest.raises(SystemExit) as exc:
        cli.main(args)
    assert exc.value.code == 2


def test_sql_scope_requires_valid_completed_documents_in_the_exact_tenant(monkeypatch):
    from peewee import CharField, FloatField, Model, SqliteDatabase
    from api.db import db_models
    from scripts import migrate_text_sparse_space as cli

    database = SqliteDatabase(":memory:")

    class Base(Model):
        class Meta:
            database = SqliteDatabase(":memory:")

    class KB(Base):
        id = CharField(primary_key=True)
        tenant_id = CharField()
        status = CharField()

    class Doc(Base):
        id = CharField(primary_key=True)
        kb_id = CharField()
        status = CharField()
        run = CharField()
        progress = FloatField()

    with database.bind_ctx([KB, Doc]):
        database.create_tables([KB, Doc])
        KB.insert_many([{"id": "valid", "tenant_id": "tenant", "status": "1"},
                        {"id": "deleted", "tenant_id": "tenant", "status": "0"},
                        {"id": "other", "tenant_id": "other", "status": "1"}]).execute()
        rows = [
            ("done", "valid", "1", "3", 1), ("partial", "valid", "1", "3", 0.9),
            ("failed", "valid", "1", "4", 1), ("cancelled", "valid", "1", "2", 1),
            ("running", "valid", "1", "1", 1), ("unparsed", "valid", "1", "0", 0),
            ("deleted_doc", "valid", "0", "3", 1), ("deleted_kb", "deleted", "1", "3", 1),
            ("other_tenant", "other", "1", "3", 1),
        ]
        Doc.insert_many([dict(zip(["id", "kb_id", "status", "run", "progress"], row)) for row in rows]).execute()
        monkeypatch.setattr(db_models, "Document", Doc)
        monkeypatch.setattr(db_models, "Knowledgebase", KB)
        assert cli.successful_document_ids("ragflow_tenant") == ["done"]
        with pytest.raises(ValueError, match="tenant owner"):
            cli.successful_document_ids("ragflow_unknown")
    database.close()


def test_cli_old_config_refuses_apply_before_scope_or_writes(local_qdrant, monkeypatch):
    from scripts import migrate_text_sparse_space as cli
    monkeypatch.setattr(cli, "_client", lambda: local_qdrant)
    monkeypatch.setattr(cli.settings, "QDRANT", {"sparse_vocab_size": 2**17})
    monkeypatch.setattr(cli, "successful_document_ids", lambda name: pytest.fail("old config must fail before scope query"))
    assert cli.main(["ragflow_tenant", "--apply", "--writes-paused", "--recreate-missing"]) == 2
    assert local_qdrant.count("ragflow_tenant").count == 4


def test_cli_preflights_every_schema_before_mutating_first_collection(local_qdrant, monkeypatch):
    from qdrant_client import models
    from scripts import migrate_text_sparse_space as cli
    local_qdrant.create_collection("ragflow_other", vectors_config={"dense": models.VectorParams(size=2, distance=models.Distance.DOT)})
    monkeypatch.setattr(cli, "_client", lambda: local_qdrant)
    monkeypatch.setattr(cli.settings, "QDRANT", {"sparse_vocab_size": TARGET})
    monkeypatch.setattr(cli, "successful_document_ids", lambda name: ["done"])
    with pytest.raises(SystemExit) as exc:
        cli.main(["ragflow_tenant", "ragflow_other", "--apply", "--writes-paused", "--recreate-missing"])
    assert exc.value.code == 2
    for point in local_qdrant.retrieve("ragflow_tenant", [1, 2], with_payload=True):
        assert SPARSE_SPACE_FIELD not in point.payload
