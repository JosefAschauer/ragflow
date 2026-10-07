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
"""Invariant 170: a follow-up write under a task keeps the task's recorded
chunk ids, and every chunk counter write is a per-task, per-phase credit."""

import inspect
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from rag.svr.task_executor_refactor import chunk_service as chunk_service_module
from rag.svr.task_executor_refactor import post_processor as post_processor_module
from rag.svr.task_executor_refactor.chunk_service import ChunkService
from rag.svr.task_executor_refactor.post_processor import PostProcessor


def _ctx():
    return SimpleNamespace(
        id="task-1", doc_id="doc-1", tenant_id="t-1", kb_id="kb-1",
        write_interceptor=None, has_canceled_func=lambda _task_id: False,
        progress_cb=MagicMock(), recording_context=MagicMock(),
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("append, expected", [(False, "toc-1"), (True, "c1 c2 toc-1")])
async def test_a_follow_up_insert_appends_to_the_recorded_chunk_ids(monkeypatch, append, expected):
    recorded = []
    monkeypatch.setattr(chunk_service_module.TaskService, "get_by_id", lambda _id: (True, SimpleNamespace(chunk_ids="c1 c2")))
    monkeypatch.setattr(chunk_service_module.TaskService, "update_chunk_ids", lambda task_id, ids: recorded.append((task_id, ids)))
    monkeypatch.setattr(chunk_service_module.settings, "docStoreConn", SimpleNamespace(), raising=False)
    service = ChunkService(ctx=_ctx())
    monkeypatch.setattr(service, "_apply_document_availability", lambda _chunks: None)

    async def _no_error(*_args, **_kwargs):
        return None

    monkeypatch.setattr(service, "_intercept_doc_store_insert", _no_error)

    assert await service.insert_chunks("task-1", "t-1", "kb-1", [{"id": "toc-1", "doc_id": "doc-1"}], doc_bulk_size=4, append_task_chunk_ids=append)
    assert recorded == [("task-1", expected)]


@pytest.mark.asyncio
async def test_the_toc_chunk_is_appended_and_credited_once_per_task(monkeypatch):
    credits = []
    monkeypatch.setattr(post_processor_module.DocumentService, "credit_task_chunks", lambda *args: credits.append(args))
    chunk_service = MagicMock()

    async def _insert(*args, **kwargs):
        chunk_service.call = (args, kwargs)
        return True

    chunk_service.insert_chunks = _insert

    assert await PostProcessor(ctx=_ctx()).insert_toc_chunk({"id": "toc-1"}, chunk_service)
    assert chunk_service.call == (("task-1", "t-1", "kb-1", [{"id": "toc-1"}]), {"append_task_chunk_ids": True})
    assert credits == [("task-1", "doc-1", "kb-1", "toc", 1, 0)]


def test_inline_raptor_appends_and_credits_its_own_phase():
    from rag.svr.task_executor_refactor.task_handler import TaskHandler

    src = inspect.getsource(TaskHandler._run_raptor)
    assert "append_task_chunk_ids=not mark_done" in src
    assert 'credit_task_chunks(ctx.id, task_doc_id, task_dataset_id, "raptor"' in src
    assert "DocumentService.increment_chunk_num(" not in src


@pytest.mark.asyncio
async def test_an_executor_waits_for_the_task_table_migration(monkeypatch):
    from contextlib import nullcontext

    from rag.svr import task_executor

    attempts = []

    class _Query:
        def limit(self, _n):
            return self

        def __iter__(self):
            attempts.append(1)
            if len(attempts) < 3:
                raise RuntimeError("Unknown column 'chunk_credit'")
            return iter(())

    model = SimpleNamespace(
        chunk_credit=object(),
        select=lambda *_fields: _Query(),
        _meta=SimpleNamespace(database=SimpleNamespace(connection_context=nullcontext)),
    )
    monkeypatch.setattr(task_executor.TaskService, "model", model)

    await task_executor._wait_for_task_schema(poll_seconds=0)
    assert len(attempts) == 3
    assert "await _wait_for_task_schema()" in inspect.getsource(task_executor.main)


def test_every_chunking_path_credits_instead_of_incrementing():
    from rag.svr import task_executor
    from rag.svr.task_executor_refactor import dataflow_service, task_handler

    standard = inspect.getsource(task_handler.TaskHandler._run_standard_chunking_impl)
    assert 'credit_task_chunks(task_id, task_doc_id, task_dataset_id, "chunking"' in standard
    assert "DocumentService.increment_chunk_num(" not in standard
    assert "DocumentService.increment_chunk_num(" not in inspect.getsource(dataflow_service)

    # The legacy executor still runs for TE_RUN_MODE != 0.
    legacy = inspect.getsource(task_executor)
    assert "DocumentService.increment_chunk_num(" not in legacy
    assert "_maybe_insert_chunks([d], append_task_chunk_ids=True)" in legacy
    assert '"toc", 1, 0)' in legacy
    assert "dict.fromkeys([*recorded_ids, *chunk_ids])" in inspect.getsource(task_executor.insert_chunks)
