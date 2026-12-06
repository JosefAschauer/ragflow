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
from types import SimpleNamespace

import pytest

from api.db import FileType
from api.db.services import task_service


def _queue_tasks(monkeypatch, parser_id, parser_config, kb_state=({}, 0), prev_tasks=(), doc_writes=None, sink=None):
    """``kb_state``: what the strict dataset read returns ((parser_config, vision_generation), ``None`` for a gone
    row, or an exception to raise). ``sink`` collects the inserted rows (also when the call raises)."""
    queued_tasks = sink if sink is not None else []

    def _state(cls, _kb_id):
        if isinstance(kb_state, Exception):
            raise kb_state
        return kb_state

    monkeypatch.setattr(task_service.KnowledgebaseService, "get_vision_state", classmethod(_state))
    monkeypatch.setattr(task_service.settings, "STORAGE_IMPL", SimpleNamespace(get=lambda *_args: b"pdf"))
    monkeypatch.setattr(task_service.PdfParser, "total_page_number", lambda *_args: 20)
    monkeypatch.setattr(task_service.DocumentService, "get_chunking_config", lambda *_args: {"tenant_id": "t", "kb_id": "kb-id"})
    monkeypatch.setattr(task_service.TaskService, "get_tasks", lambda *_args: list(prev_tasks))
    monkeypatch.setattr(task_service.TaskService, "filter_delete", lambda *_args: None)
    monkeypatch.setattr(task_service.DocumentService, "update_by_id", lambda _doc_id, fields: (doc_writes if doc_writes is not None else []).append(fields))
    monkeypatch.setattr(task_service, "bulk_insert_into_db", lambda _model, tasks, _replace: queued_tasks.extend(tasks))
    monkeypatch.setattr(task_service.DocumentService, "begin2parse", lambda *_args: None)
    # RC-166: an unknown document has no row to reset (False), as the database returns for "doc-id".
    monkeypatch.setattr(task_service.DocumentService, "reset_chunk_counts", lambda *_args: False)
    monkeypatch.setattr(task_service, "seed_doc_chunking_counter", lambda *_args: True)
    monkeypatch.setattr(task_service.REDIS_CONN, "queue_product", lambda *_args, **_kwargs: True)

    task_service.queue_tasks(
        {
            "id": "doc-id",
            "kb_id": "kb-id",
            "name": "resume.pdf",
            "type": FileType.PDF.value,
            "parser_id": parser_id,
            "parser_config": parser_config,
        },
        "bucket",
        "resume.pdf",
        0,
    )
    return queued_tasks


@pytest.mark.p2
def test_queue_tasks_collapses_multiple_page_ranges_for_resume(monkeypatch):
    queued_tasks = _queue_tasks(monkeypatch, "resume", {"pages": [[1, 5], [10, 15]]})

    assert len(queued_tasks) == 1
    assert queued_tasks[0]["from_page"] == 0
    assert queued_tasks[0]["to_page"] == 20


@pytest.mark.p2
def test_queue_tasks_keeps_multiple_page_ranges_for_naive(monkeypatch):
    queued_tasks = _queue_tasks(monkeypatch, "naive", {"pages": [[1, 5], [10, 15]], "task_page_size": 12})

    assert len(queued_tasks) > 1


# --- RC-267 T1 (invariant 291): the stamp --------------------------------------------------------------------------

@pytest.mark.p2
def test_rc267_every_task_of_the_batch_carries_the_datasets_generation(monkeypatch):
    queued_tasks = _queue_tasks(monkeypatch, "naive", {"pages": [[1, 20]], "task_page_size": 5}, kb_state=({}, 7))
    assert len(queued_tasks) == 4
    assert [t["vision_generation"] for t in queued_tasks] == [7, 7, 7, 7]


@pytest.mark.p2
@pytest.mark.parametrize("kb_state", [RuntimeError("mysql down"), None], ids=["read-error", "row-gone"])
def test_rc267_a_failed_dataset_read_refuses_the_queue(monkeypatch, kb_state):
    failed = []
    inserted = []
    with pytest.raises((RuntimeError, LookupError)):
        _queue_tasks(monkeypatch, "naive", {"pages": [[1, 20]]}, kb_state=kb_state, doc_writes=failed, sink=inserted)
    assert failed and failed[0]["run"] == task_service.TaskStatus.FAIL.value
    assert inserted == []


@pytest.mark.p2
def test_rc267_the_reuse_gate_decides_on_the_same_strict_read(monkeypatch):
    # A vision dataset never reuses a prior row (C-7 closed: no fail-open default to reuse).
    reused = []
    monkeypatch.setattr(task_service, "reuse_prev_task_chunks", lambda task, prev, cfg: reused.append(task["id"]))
    prev = [{"chunk_ids": "", "progress": 1.0}]
    _queue_tasks(monkeypatch, "naive", {"pages": [[1, 20]]}, kb_state=({"enable_vision_rag": True}, 2), prev_tasks=prev)
    assert reused == []
    _queue_tasks(monkeypatch, "naive", {"pages": [[1, 20]]}, kb_state=({}, 2), prev_tasks=prev)
    assert reused
