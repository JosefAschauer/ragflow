#
#  Copyright 2026 The InfiniFlow Authors. All Rights Reserved.
#
#  Licensed under the Apache License, Version 2.0 (the "License");
#  you may not use this file except in compliance with the License.
#  You may obtain a copy of the License at
#
#      http://www.apache.org/licenses/LICENSE-2.0
#
"""C3 (invariant 317), pin 3b-receipt: a reset may delete a task row between ``get_task``'s hydration and the
receipt UPDATE. The receipt then re-reads the row's existence: a gone row is not received (``None``) and never
writes FAIL onto the reset document through the retry-exhaustion branch. MySQL counts changed rows, so a 0-row
receipt over an existing row is received as before. The model is a fake; no database is touched."""

from types import SimpleNamespace

import pytest

from api.db.services import task_service
from api.db.services.task_service import TaskService
from common.constants import TaskStatus


class _Expr:
    def __add__(self, _other):
        return self

    def __eq__(self, _other):
        return self

    __hash__ = object.__hash__


def _fake_model(*, changed, exists, calls):
    class _Update:
        def where(self, *_a):
            return self

        def execute(self):
            calls.append("receipt")
            return changed

    class _Select:
        def where(self, *_a):
            return self

        def exists(self):
            calls.append("exists")
            return exists

    return SimpleNamespace(id=_Expr(), progress_msg=_Expr(), update=lambda **_k: _Update(), select=lambda *_a: _Select())


def _docs(retry_count=0):
    return [{"id": "task-1", "doc_id": "doc-1", "task_type": "", "retry_count": retry_count,
             "doc_progress": 0.0, "doc_run": TaskStatus.RUNNING.value}]


@pytest.fixture
def harness(monkeypatch):
    def make(*, changed, exists):
        calls, doc_writes = [], []
        monkeypatch.setattr(TaskService, "model", _fake_model(changed=changed, exists=exists, calls=calls))
        monkeypatch.setattr(task_service.DocumentService, "update_by_id", lambda *a, **k: doc_writes.append(a))
        monkeypatch.setattr(task_service, "abort_doc_chunking_counter", lambda doc_id: doc_writes.append(("abort", doc_id)))
        return calls, doc_writes
    return make


@pytest.mark.parametrize("retry_count", [0, 3], ids=["first-receipt", "retry-exhausted"])
def test_a_row_deleted_before_its_receipt_is_not_received_and_writes_nothing_to_the_document(harness, retry_count):
    calls, doc_writes = harness(changed=0, exists=False)
    assert TaskService._receive_task(_docs(retry_count)) is None
    assert calls == ["receipt", "exists"]
    assert doc_writes == []


def test_a_zero_row_receipt_over_an_existing_row_is_received(harness):
    # MySQL returns changed rows: two identical concurrent receipts leave one with 0.
    calls, _ = harness(changed=0, exists=True)
    assert TaskService._receive_task(_docs())["id"] == "task-1"
    assert calls == ["receipt", "exists"]


def test_a_changed_receipt_skips_the_existence_read(harness):
    calls, _ = harness(changed=1, exists=False)
    assert TaskService._receive_task(_docs())["id"] == "task-1"
    assert calls == ["receipt"]


def test_retry_exhaustion_over_an_existing_row_still_fails_the_document(harness):
    # Control: the abandon branch is unchanged for a row that exists.
    _, doc_writes = harness(changed=1, exists=True)
    assert TaskService._receive_task(_docs(3)) is None
    assert ("abort", "doc-1") in doc_writes and any(w[0] == "doc-1" for w in doc_writes if w[0] != "abort")
