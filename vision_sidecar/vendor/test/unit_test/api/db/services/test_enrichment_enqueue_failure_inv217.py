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
"""RC-48 (invariant 217): the enrichment auto-queue inserts the task row, then enqueues. A failed enqueue (raise or
False) deletes the row and logs the reason, so skip #2 sees nothing in flight and the next settle or resweep
re-queues; a row left at 0.0 with no stream message blocked the document forever. Deleted rather than -1, so a
persistent fault adds no rows."""

import logging
import warnings
from types import SimpleNamespace

import pytest

warnings.filterwarnings("ignore")


def _harness(monkeypatch, enqueue):
    """In-memory task rows; ``enqueue`` is a list of outcomes per call: True, False or an exception."""
    from api.db.services import document_service, task_service

    rows = {}
    queued = []
    outcomes = list(enqueue)

    def _queue_product(name, message):
        outcome = outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        if outcome:
            queued.append(message["id"])
        return outcome

    def _insert(_model, new_rows, _replace):
        for r in new_rows:
            rows[r["id"]] = dict(r)

    class _Id:
        def __eq__(self, other):
            return ("id", other)

    def _filter_delete(filters):
        ((field, value),) = filters
        assert field == "id"
        return int(rows.pop(value, None) is not None)

    monkeypatch.setattr(document_service.KnowledgebaseService, "get_by_id", lambda _id: (True, SimpleNamespace(parser_config={"artifact_enrichment_enabled": True}, vision_generation=0)))
    monkeypatch.setattr(document_service, "bulk_insert_into_db", _insert)
    monkeypatch.setattr(document_service, "Task", SimpleNamespace(id=_Id()))
    monkeypatch.setattr(task_service.TaskService, "query", staticmethod(lambda **_k: [SimpleNamespace(**r) for r in rows.values()]))
    monkeypatch.setattr(task_service.TaskService, "filter_delete", staticmethod(_filter_delete))
    monkeypatch.setattr(document_service, "REDIS_CONN", SimpleNamespace(queue_product=_queue_product, REDIS=SimpleNamespace(exists=lambda _k: 0)))
    monkeypatch.setattr(document_service.settings, "get_svr_queue_name", lambda priority, suffix: f"q:{priority}:{suffix}")
    return rows, queued


def _doc():
    return SimpleNamespace(id="doc-1", kb_id="kb-1", parser_config={}, artifact_enrichment_version=None)


@pytest.mark.parametrize(
    "failure,reason",
    [(ConnectionError("redis down"), "redis down"), (False, "queue_product returned False")],
    ids=["raises", "returns_false"],
)
def test_failed_enqueue_deletes_row_and_next_call_requeues(monkeypatch, caplog, failure, reason):
    from api.db.services.document_service import DocumentService

    rows, queued = _harness(monkeypatch, enqueue=[failure, True])
    with caplog.at_level(logging.ERROR):
        DocumentService._maybe_queue_artifact_enrichment({"id": "doc-1", "priority": 0}, _doc())
    assert rows == {} and queued == []
    assert any("enqueue of task" in r.getMessage() and reason in r.getMessage() for r in caplog.records)

    DocumentService._maybe_queue_artifact_enrichment({"id": "doc-1", "priority": 0}, _doc())
    assert list(rows) == queued and len(queued) == 1
    assert rows[queued[0]]["progress"] == 0.0


def test_persistent_failure_adds_no_rows(monkeypatch):
    from api.db.services.document_service import DocumentService

    rows, queued = _harness(monkeypatch, enqueue=[False] * 5)
    for _ in range(5):
        DocumentService._maybe_queue_artifact_enrichment({"id": "doc-1", "priority": 0}, _doc())
    assert rows == {} and queued == []


def test_successful_enqueue_leaves_row_in_flight(monkeypatch):
    from api.db.services.document_service import DocumentService

    rows, queued = _harness(monkeypatch, enqueue=[True])
    DocumentService._maybe_queue_artifact_enrichment({"id": "doc-1", "priority": 0}, _doc())
    (row,) = rows.values()
    assert row["progress"] == 0.0 and queued == [row["id"]]
    # in flight: a second call queues nothing (skip #2); a further enqueue would pop an empty outcome list
    DocumentService._maybe_queue_artifact_enrichment({"id": "doc-1", "priority": 0}, _doc())
    assert len(rows) == 1


def test_failed_row_delete_never_raises(monkeypatch):
    """The settle loop must not break: an error while deleting the row is logged by the non-fatal handler."""
    from api.db.services import task_service
    from api.db.services.document_service import DocumentService

    rows, _queued = _harness(monkeypatch, enqueue=[ConnectionError("redis down")])

    def _boom(*_a):
        raise RuntimeError("mysql down")

    monkeypatch.setattr(task_service.TaskService, "filter_delete", staticmethod(_boom))
    DocumentService._maybe_queue_artifact_enrichment({"id": "doc-1", "priority": 0}, _doc())
    (row,) = rows.values()
    assert row["progress"] == 0.0  # the documented residue: the stranded-row probe finds it
