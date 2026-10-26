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
"""Invariant 198 (Go-lab register RC-11, operator decision D-B3): a parent ("mother") chunk
the document store refuses fails the task loudly, like a refused main chunk; it is never a
silently dropped row. Both executors: the live refactored ChunkService and the legacy
``insert_chunks``."""

from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from rag.svr.task_executor_refactor import chunk_service as chunk_service_module
from rag.svr.task_executor_refactor.chunk_service import ChunkService


def _ctx():
    return SimpleNamespace(
        id="task-1", doc_id="doc-1", tenant_id="t-1", kb_id="kb-1",
        write_interceptor=None, has_canceled_func=lambda _task_id: False,
        progress_cb=MagicMock(), recording_context=MagicMock(),
    )


def _children():
    return [
        {"id": "c1", "doc_id": "doc-1", "content_with_weight": "child one", "mom_with_weight": "the parent text"},
        {"id": "c2", "doc_id": "doc-1", "content_with_weight": "child two", "mom_with_weight": "the parent text"},
    ]


def _service(monkeypatch, refuse_parents):
    monkeypatch.setattr(chunk_service_module.TaskService, "get_by_id", lambda _id: (True, SimpleNamespace(chunk_ids="")))
    monkeypatch.setattr(chunk_service_module.TaskService, "update_chunk_ids", lambda *_args: None)
    monkeypatch.setattr(chunk_service_module.settings, "docStoreConn", SimpleNamespace(), raising=False)
    service = ChunkService(ctx=_ctx())
    monkeypatch.setattr(service, "_apply_document_availability", lambda _chunks: None)
    batches = []

    async def _store(chunks, *_args, **_kwargs):
        batches.append([dict(c) for c in chunks])
        if refuse_parents and all("mom_id" not in c for c in chunks):
            return [f"{chunks[0]['id']}:missing_dense_vector"]
        return []

    monkeypatch.setattr(service, "_intercept_doc_store_insert", _store)
    return service, batches


@pytest.mark.asyncio
async def test_a_refused_parent_batch_fails_the_task_loudly(monkeypatch):
    service, batches = _service(monkeypatch, refuse_parents=True)
    with pytest.raises(Exception, match="parent chunk") as info:
        await service.insert_chunks("task-1", "t-1", "kb-1", _children(), doc_bulk_size=4)
    assert "missing_dense_vector" in str(info.value)
    assert len(batches) == 1, "the main chunks must not be written after a refused parent batch"
    assert service._task_context.progress_cb.call_args.kwargs["msg"] == str(info.value)
    assert service._task_context.progress_cb.call_args.args == (-1,)


@pytest.mark.asyncio
async def test_an_accepted_parent_batch_continues_to_the_main_chunks(monkeypatch):
    service, batches = _service(monkeypatch, refuse_parents=False)
    assert await service.insert_chunks("task-1", "t-1", "kb-1", _children(), doc_bulk_size=4)
    assert [len(b) for b in batches] == [1, 2]
    assert batches[1][0]["mom_id"] == batches[0][0]["id"]


@pytest.mark.asyncio
async def test_legacy_insert_chunks_fails_on_a_refused_parent_batch(monkeypatch):
    import sys

    monkeypatch.setattr(sys, "argv", ["task_executor"])
    from rag.svr import task_executor

    progress = []
    batches = []

    def _insert(chunks, *_args, **_kwargs):
        batches.append([dict(c) for c in chunks])
        if all("mom_id" not in c for c in chunks):
            return [f"{chunks[0]['id']}:missing_dense_vector"]
        return []

    monkeypatch.setattr(task_executor.settings, "docStoreConn", SimpleNamespace(insert=_insert), raising=False)
    monkeypatch.setattr(task_executor, "has_canceled", lambda _task_id: False)
    monkeypatch.setattr(chunk_service_module.DocumentService, "get_by_id", lambda _id: (False, None))
    with pytest.raises(Exception, match="parent chunk") as info:
        await task_executor.insert_chunks("task-1", "t-1", "kb-1", _children(), lambda prog=None, msg=None: progress.append((prog, msg)))
    assert "missing_dense_vector" in str(info.value)
    assert len(batches) == 1
    assert progress[-1] == (-1, str(info.value))
