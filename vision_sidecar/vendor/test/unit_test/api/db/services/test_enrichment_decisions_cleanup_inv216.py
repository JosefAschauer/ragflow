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
"""RC-51 (invariant 216): the §3c residual-VLM decision hash is deleted when its answers can no
longer hit — at a real re-parse (``begin2parse(keep_progress=False)``) and at document delete
(``remove_document``, which the dataset delete loop also runs per document). It is kept across
enrichment runs of one parse (invariant 156): graph/raptor/mindmap starts and the enrichment queue
builder never delete it. A Redis failure never fails the parse or the delete."""

import logging
import warnings
from types import SimpleNamespace

import pytest

warnings.filterwarnings("ignore")


class _Expr:
    def __and__(self, _o):
        return self

    def __or__(self, _o):
        return self


class _Field(_Expr):
    def __eq__(self, _o):
        return _Expr()

    def __ne__(self, _o):
        return _Expr()

    def is_null(self, _v):
        return _Expr()


def _begin2parse_harness(monkeypatch, updated_rows, kb_id="kb-1"):
    from api.db.services.document_service import DocumentService

    dropped = []

    class _Q:
        def where(self, *_a):
            return self

        def execute(self):
            return updated_rows

    class _Model:
        id = _Field()
        run = _Field()

        @staticmethod
        def update(_info):
            return _Q()

    monkeypatch.setattr(DocumentService, "model", _Model)
    monkeypatch.setattr(DocumentService, "get_knowledgebase_id", classmethod(lambda cls, _d: kb_id))
    monkeypatch.setattr(DocumentService, "drop_artifact_enrichment_vlm_decisions", staticmethod(lambda kb, doc: dropped.append((kb, doc))))
    return dropped


def test_reparse_drops_decisions(monkeypatch):
    from api.db.services.document_service import DocumentService

    dropped = _begin2parse_harness(monkeypatch, updated_rows=1)
    DocumentService.begin2parse("doc-1", keep_progress=False)
    assert dropped == [("kb-1", "doc-1")]


def test_graph_raptor_start_keeps_decisions(monkeypatch):
    from api.db.services.document_service import DocumentService

    dropped = _begin2parse_harness(monkeypatch, updated_rows=1)
    DocumentService.begin2parse("doc-1", keep_progress=True)
    assert dropped == []


def test_cancelled_doc_keeps_decisions(monkeypatch):
    """The CANCEL guard matched no row: no parse started, so nothing is invalidated."""
    from api.db.services.document_service import DocumentService

    dropped = _begin2parse_harness(monkeypatch, updated_rows=0)
    DocumentService.begin2parse("doc-1", keep_progress=False)
    assert dropped == []


def test_reparse_without_kb_drops_nothing(monkeypatch):
    from api.db.services.document_service import DocumentService

    dropped = _begin2parse_harness(monkeypatch, updated_rows=1, kb_id=None)
    DocumentService.begin2parse("doc-1", keep_progress=False)
    assert dropped == []


def test_begin2parse_keeps_the_cancel_guard(monkeypatch):
    """The drop relies on the update's CANCEL guard: a cancelled document matches no row."""
    import peewee
    from api.db.services.document_service import DocumentService

    sqls = []

    def _capture(self, database=None):
        sqls.append(self.sql())
        return 1

    monkeypatch.setattr(peewee.ModelUpdate, "execute", _capture)
    monkeypatch.setattr(DocumentService, "get_knowledgebase_id", classmethod(lambda cls, _d: "kb-1"))
    monkeypatch.setattr(DocumentService, "drop_artifact_enrichment_vlm_decisions", staticmethod(lambda *_a: None))
    DocumentService.begin2parse("doc-1", keep_progress=False)
    (sql, params), = sqls
    assert "`run` IS NULL" in sql and "`run` != " in sql
    from common.constants import TaskStatus
    assert TaskStatus.CANCEL.value in params


def _remove_harness(monkeypatch, purge_ok=True, tasks=(), lease_held=False, thumbnail=None):
    from api.db.services import document_service, task_service
    from api.db.services.document_service import DocumentService

    calls = []

    def _rm(*_a):
        raise RuntimeError("storage down")

    monkeypatch.setattr(task_service, "cancel_all_task_of", lambda _d: None)
    monkeypatch.setattr(task_service.TaskService, "query", staticmethod(lambda **_k: list(tasks)))
    monkeypatch.setattr(DocumentService, "update_by_id", classmethod(lambda cls, *_a: calls.append(("update",)) or 1))
    monkeypatch.setattr(DocumentService, "_cancel_lease_holding_enrichment", staticmethod(lambda _doc: lease_held))
    monkeypatch.setattr(DocumentService, "_purge_document_chunks", classmethod(lambda cls, _doc, _t: purge_ok))
    monkeypatch.setattr(DocumentService, "drop_artifact_enrichment_vlm_decisions", staticmethod(lambda kb, doc: calls.append(("drop", kb, doc))))
    monkeypatch.setattr(DocumentService, "delete_document_and_update_kb_counts", classmethod(lambda cls, d: calls.append(("delete", d)) or 1))
    monkeypatch.setattr(document_service.settings, "STORAGE_IMPL", SimpleNamespace(obj_exist=lambda *_a: True, rm=_rm))
    return calls


@pytest.mark.parametrize(
    "kwargs",
    [
        {"tasks": [SimpleNamespace(progress=0.4)]},
        {"lease_held": True},
        {"thumbnail": "thumb.png"},
    ],
    # Invariant 230 retired the deletion barrier (record_doc_deletion) and its refusal case.
    ids=["workers_settling", "enrichment_lease_held", "thumbnail_failed"],
)
def test_refused_delete_keeps_decisions(monkeypatch, kwargs):
    """Every early refusal keeps the hash and the row; the retried delete drops both."""
    from api.db.services.document_service import DocumentService

    thumbnail = kwargs.pop("thumbnail", None)
    calls = _remove_harness(monkeypatch, **kwargs)
    doc = SimpleNamespace(id="doc-1", kb_id="kb-1", thumbnail=thumbnail)
    assert DocumentService.remove_document(doc, "tenant-1") is False
    assert [c for c in calls if c[0] != "update"] == []


def _lease_redis(monkeypatch, holder=None, get_error=None):
    from api.db.services import document_service

    flags = []

    def _get(_key):
        if get_error:
            raise get_error
        return holder

    monkeypatch.setattr(
        document_service,
        "REDIS_CONN",
        SimpleNamespace(REDIS=SimpleNamespace(get=_get), set=lambda key, value: flags.append(key) or True),
    )
    return flags


def test_lease_holder_is_asked_to_stop(monkeypatch):
    """The lease value is "<task id>:<uuid>" (invariant 215): the delete sets that task's cancel flag."""
    from api.db.services.document_service import DocumentService

    flags = _lease_redis(monkeypatch, holder=b"task-7:abc123")
    assert DocumentService._cancel_lease_holding_enrichment(SimpleNamespace(id="doc-1", kb_id="kb-1")) is True
    assert flags == ["task-7-cancel"]


def test_no_lease_lets_the_delete_go_on(monkeypatch):
    from api.db.services.document_service import DocumentService

    flags = _lease_redis(monkeypatch, holder=None)
    assert DocumentService._cancel_lease_holding_enrichment(SimpleNamespace(id="doc-1", kb_id="kb-1")) is False
    assert flags == []


def test_lease_read_failure_lets_the_delete_go_on(monkeypatch, caplog):
    from api.db.services.document_service import DocumentService

    flags = _lease_redis(monkeypatch, get_error=ConnectionError("redis down"))
    with caplog.at_level(logging.WARNING):
        assert DocumentService._cancel_lease_holding_enrichment(SimpleNamespace(id="doc-1", kb_id="kb-1")) is False
    assert flags == [] and any("RC-51" in r.getMessage() for r in caplog.records)


def test_document_delete_drops_decisions(monkeypatch):
    from api.db.services.document_service import DocumentService

    calls = _remove_harness(monkeypatch)
    doc = SimpleNamespace(id="doc-1", kb_id="kb-1", thumbnail=None)
    assert DocumentService.remove_document(doc, "tenant-1") is True
    assert calls == [("drop", "kb-1", "doc-1"), ("delete", "doc-1")]


def test_failed_purge_keeps_decisions(monkeypatch):
    """The document stays when its purge fails; a retried delete drops the hash then."""
    from api.db.services.document_service import DocumentService

    calls = _remove_harness(monkeypatch, purge_ok=False)
    doc = SimpleNamespace(id="doc-1", kb_id="kb-1", thumbnail=None)
    assert DocumentService.remove_document(doc, "tenant-1") is False
    assert calls == []


def test_drop_deletes_only_this_documents_key(monkeypatch):
    from api.db.services import document_service
    from api.db.services.document_service import DocumentService
    from rag.utils.vision_rag import artifact_enrichment_vlm_decisions_key

    mine = artifact_enrichment_vlm_decisions_key("kb-1", "doc-1")
    other = artifact_enrichment_vlm_decisions_key("kb-1", "doc-2")
    store = {mine: {"f": "x"}, other: {"f": "y"}}
    monkeypatch.setattr(document_service, "REDIS_CONN", SimpleNamespace(REDIS=SimpleNamespace(delete=lambda key: int(store.pop(key, None) is not None))))
    DocumentService.drop_artifact_enrichment_vlm_decisions("kb-1", "doc-1")
    assert list(store) == [other]


def test_drop_redis_failure_is_logged_not_raised(monkeypatch, caplog):
    from api.db.services import document_service
    from api.db.services.document_service import DocumentService

    def _boom(_key):
        raise ConnectionError("redis down")

    monkeypatch.setattr(document_service, "REDIS_CONN", SimpleNamespace(REDIS=SimpleNamespace(delete=_boom)))
    with caplog.at_level(logging.WARNING):
        DocumentService.drop_artifact_enrichment_vlm_decisions("kb-1", "doc-1")
    assert any("RC-51" in r.getMessage() for r in caplog.records)


@pytest.mark.parametrize("path", ["rag/svr/task_executor_refactor/artifact_enrichment.py", "rag/svr/task_executor_refactor/task_handler.py"])
def test_enrichment_never_deletes_its_decisions(path):
    """Invariant 156: answers survive complete runs of one parse. The executor reads/writes the
    hash; only DocumentService deletes it."""
    from pathlib import Path

    src = (Path(__file__).resolve().parents[5] / path).read_text(encoding="utf-8")
    assert "drop_artifact_enrichment_vlm_decisions" not in src.replace("``DocumentService.drop_artifact_enrichment_vlm_decisions``", "")
    for forbidden in ("self._redis.delete(", "self._redis.expire(", "self._redis.hdel(", "self._redis.unlink("):
        assert forbidden not in src
