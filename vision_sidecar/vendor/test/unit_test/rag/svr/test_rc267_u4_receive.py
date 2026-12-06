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
"""RC-267 U4 (invariant 291, N-C): the executor's receive check on the task's vision generation stamp.

Cells (step 4 plan): (a) progress >= 1 -> no check; (b) equal -> continue; (c) differs and progress < 1 -> settle,
ACK, with 1 row and with 0 rows; (d) a read error and a settle error -> today's path; a finished task redelivered
-> today's path (RC-334 residual, F6); the fake-doc, canvas-debug and memory tasks skip the check; the check runs
before ``get_task`` writes its receipt."""

import sys
import types
import warnings

import pytest

from api.db.services import task_service
from api.db.services.task_service import CANVAS_DEBUG_DOC_ID, GRAPH_RAPTOR_FAKE_DOC_ID, TaskService

# agent.component swallows a submodule ImportError and caches itself without that component; imported under the stubs
# below it would lose LLM, and a later test importing api.apps (canvas_app) fails to collect. Import it for real first.
import agent.component  # noqa: E402,F401

# Importing task_executor pulls GraphRAG/RAPTOR runtimes; stub them only for the import (as test_task_executor.py).
warnings.filterwarnings("ignore")
_utils = types.ModuleType("rag.graphrag.utils")
for _name in ("get_llm_cache", "set_llm_cache", "get_tags_from_cache", "set_tags_to_cache", "get_embed_cache", "set_embed_cache"):
    setattr(_utils, _name, lambda *a, **k: None)
_utils.GraphChange = type("GraphChange", (), {})
_utils.chat_limiter = types.SimpleNamespace()
_index = types.ModuleType("rag.graphrag.general.index")
_index.run_graphrag_for_kb = lambda *a, **k: None
_raptor = types.ModuleType("rag.raptor")
_raptor.RecursiveAbstractiveProcessing4TreeOrganizedRetrieval = object
_raptor.RAPTOR_TREE_BUILDER = {}
_pipeline = types.ModuleType("api.db.services.pipeline_operation_log_service")
_pipeline.PipelineOperationLogService = type("PipelineOperationLogService", (), {})
_STUBS = {"rag.graphrag.utils": _utils, "rag.graphrag.general.index": _index, "rag.raptor": _raptor,
          "api.db.services.pipeline_operation_log_service": _pipeline, "scholarly": types.SimpleNamespace(scholarly=object())}
_inserted = [name for name in _STUBS if name not in sys.modules]
for _name in _inserted:
    sys.modules[_name] = _STUBS[_name]
from rag.svr import task_executor  # noqa: E402

for _name in _inserted:
    if sys.modules.get(_name) is _STUBS[_name]:
        del sys.modules[_name]


class _Message:
    def __init__(self, body):
        self.body = body
        self.acked = False

    def get_message(self):
        return self.body

    def get_msg_id(self):
        return "m-1"

    def ack(self):
        self.acked = True


def _collect(monkeypatch, body, *, state=(0.0, 1, 1), settle_rows=1, read_error=None, settle_error=None):
    events = []
    message = _Message(body)
    monkeypatch.setattr(task_executor, "UNACKED_ITERATOR", iter(()))
    monkeypatch.setattr(task_executor.settings, "get_svr_queue_names", lambda _t: ["q"])
    monkeypatch.setattr(task_executor.REDIS_CONN, "queue_consumer", lambda *_a: message)
    monkeypatch.setattr(task_executor.TaskService, "get_by_id", lambda _id: (True, types.SimpleNamespace(progress=0.0, to_dict=lambda: {"id": _id})))

    def _state(cls, task_id):
        events.append(("state", task_id))
        if read_error:
            raise read_error
        return state

    def _settle(cls, task_id, msg, append=False):
        events.append(("settle", task_id, msg, append))
        if settle_error:
            raise settle_error
        return settle_rows

    def _get_task(*_a, **_k):
        events.append(("get_task",))
        return None  # stop collect after the receipt: the cells only look at what ran before it

    monkeypatch.setattr(TaskService, "receive_generation_state", classmethod(_state))
    monkeypatch.setattr(TaskService, "settle_stalled_task", classmethod(_settle))
    monkeypatch.setattr(task_executor.TaskService, "get_task", _get_task)
    monkeypatch.setattr(task_executor.TaskService, "model", types.SimpleNamespace(update=lambda **_k: types.SimpleNamespace(where=lambda *_a: types.SimpleNamespace(execute=lambda: 0)), id=None))
    import asyncio

    asyncio.run(task_executor.collect())
    return events, message


_DOC_TASK = {"id": "task-1", "doc_id": "doc-1", "task_type": ""}


def test_b_equal_stamp_continues_to_receipt(monkeypatch):
    events, _ = _collect(monkeypatch, dict(_DOC_TASK), state=(0.0, 3, 3))
    assert [e[0] for e in events] == ["state", "get_task"]


@pytest.mark.parametrize("progress", [1.0, 1.5])
def test_a_a_finished_task_is_not_fenced(monkeypatch, progress):
    # A redelivered completed task keeps today's path (RC-334 residual, F6): no settle, the receipt runs.
    events, _ = _collect(monkeypatch, dict(_DOC_TASK), state=(progress, 1, 2))
    assert [e[0] for e in events] == ["state", "get_task"]


@pytest.mark.parametrize("rows", [1, 0], ids=["fenced", "already-terminal"])
def test_c_a_stale_stamp_is_settled_and_acked_before_receipt(monkeypatch, rows):
    events, message = _collect(monkeypatch, dict(_DOC_TASK), state=(0.4, 1, 2), settle_rows=rows)
    assert [e[0] for e in events] == ["state", "settle"]
    _kind, task_id, msg, append = events[1]
    assert task_id == "task-1" and append is True and "1 -> 2" in msg
    assert message.acked is True


@pytest.mark.parametrize("which", ["read", "settle"])
def test_d_an_error_falls_through_to_todays_path(monkeypatch, which):
    kwargs = {"read_error": RuntimeError("mysql down")} if which == "read" else {"settle_error": RuntimeError("mysql down")}
    events, _ = _collect(monkeypatch, dict(_DOC_TASK), state=(0.0, 1, 2), **kwargs)
    assert events[-1] == ("get_task",)


def test_c3_a_receipt_of_a_row_the_reset_deleted_is_acked_with_no_document_write(monkeypatch):
    # C3 (invariant 317), pin 3b-receipt, executor half: get_task returns None for a row deleted before its receipt;
    # collect takes its "unknown" path (row settle by id, 0 rows), acks, hands nothing to the handler and writes
    # nothing to the document.
    doc_writes = []
    monkeypatch.setattr(task_executor.DocumentService, "update_by_id", lambda *a, **k: doc_writes.append(a))
    monkeypatch.setattr(task_executor.DocumentService, "update_progress_immediately", lambda *a, **k: doc_writes.append(a), raising=False)
    events, message = _collect(monkeypatch, dict(_DOC_TASK), state=(1.0, 1, 1))
    assert [e[0] for e in events] == ["state", "get_task"]
    assert message.acked is True and doc_writes == []


def test_a_gone_row_continues_to_todays_path(monkeypatch):
    events, _ = _collect(monkeypatch, dict(_DOC_TASK), state=None)
    assert [e[0] for e in events] == ["state", "get_task"]


@pytest.mark.parametrize("body", [
    {"id": "t", "doc_id": GRAPH_RAPTOR_FAKE_DOC_ID, "task_type": "raptor", "doc_ids": ["d"]},
    {"id": "t", "doc_id": CANVAS_DEBUG_DOC_ID, "task_type": "dataflow"},
    {"id": "t", "doc_id": "mem-1", "task_type": "memory"},
], ids=["kb-fan-out", "canvas-debug", "memory"])
def test_tasks_without_a_dataset_stamp_skip_the_check(monkeypatch, body):
    seen = []
    monkeypatch.setattr(TaskService, "receive_generation_state", classmethod(lambda cls, task_id: seen.append(task_id) or (0.0, 0, 5)))
    monkeypatch.setattr(task_executor, "receive_generation_fence", lambda task_id: seen.append(task_id) or False)
    try:
        _collect(monkeypatch, body, state=(0.0, 0, 5))
    except Exception:
        pass  # collect continues past the branch with a minimal message; only the check's absence is asserted
    assert seen == []


def test_the_view_selects_the_stamp_and_the_datasets_generation(monkeypatch):
    captured = []

    class _Q:
        def join(self, *_a, **_k):
            return self

        def where(self, *_a):
            return self

        def dicts(self):
            return []

    def _select(*fields):
        captured.extend(fields)
        return _Q()

    monkeypatch.setattr(task_service.Task, "select", _select)
    TaskService._task_view_rows("task-1")
    plain = {(f.model.__name__, f.name) for f in captured if hasattr(f, "model") and hasattr(f, "name")}
    aliased = {(a.node.model.__name__, a.node.name, a._alias) for a in captured if type(a).__name__ == "Alias"}
    assert ("Task", "vision_generation") in plain
    assert ("Knowledgebase", "vision_generation", "kb_vision_generation") in aliased
