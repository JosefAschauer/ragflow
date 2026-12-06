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
"""RC-267 U3 (invariant 291): task-row creators T2, T5 and T6 stamp ``task.vision_generation``.

T1 is pinned in ``test_task_service_queue_tasks.py``, T3 in ``test_artifact_enrichment_queue.py``, T4 in
``test_structure_task_anchor_inv230.py``."""

import ast
from pathlib import Path

import pytest

from api.db.services import document_service, task_service
from api.db.services.task_service import CANVAS_DEBUG_DOC_ID

_ROOT = Path(__file__).resolve().parents[5]


def _dataflow(monkeypatch, doc_id, kb_id="kb-1", generation=4):
    events = []
    monkeypatch.setattr(task_service.DocumentService, "get_knowledgebase_id", classmethod(lambda cls, _d: kb_id))
    monkeypatch.setattr(task_service.KnowledgebaseService, "get_vision_generation", classmethod(lambda cls, _kb: generation))

    class _Delete:
        def where(self, *_a):
            return self

        def execute(self):
            events.append(("delete",))

    monkeypatch.setattr(task_service.TaskService.model, "delete", classmethod(lambda cls: _Delete()))
    monkeypatch.setattr(task_service.DocumentService, "begin2parse", classmethod(lambda cls, *_a, **_k: events.append(("begin",))))
    monkeypatch.setattr(task_service, "bulk_insert_into_db", lambda model, data_source, replace_on_conflict: events.append(("insert", dict(data_source[0]))))
    monkeypatch.setattr(task_service.REDIS_CONN, "queue_product", lambda *_a, **_k: True)
    task_service.queue_dataflow(tenant_id="t", flow_id="f", task_id="task-1", doc_id=doc_id)
    return events


def test_t2_a_real_document_is_stamped(monkeypatch):
    events = _dataflow(monkeypatch, "doc-1", generation=4)
    inserts = [e[1] for e in events if e[0] == "insert"]
    assert inserts[0]["vision_generation"] == 4


def test_t2_canvas_debug_keeps_the_default(monkeypatch):
    events = _dataflow(monkeypatch, CANVAS_DEBUG_DOC_ID, kb_id=None, generation=None)
    inserts = [e[1] for e in events if e[0] == "insert"]
    assert "vision_generation" not in inserts[0]


@pytest.mark.parametrize("kb_id, generation", [(None, None), ("kb-1", None)], ids=["no-dataset", "row-gone"])
def test_t2_refuses_before_any_change(monkeypatch, kb_id, generation):
    events = []
    with pytest.raises(LookupError):
        events = _dataflow(monkeypatch, "doc-1", kb_id=kb_id, generation=generation)
    assert events == []


def test_t2_a_read_error_refuses_before_any_change(monkeypatch):
    changed = []
    monkeypatch.setattr(task_service.DocumentService, "begin2parse", classmethod(lambda cls, *_a, **_k: changed.append("begin")))
    monkeypatch.setattr(task_service, "bulk_insert_into_db", lambda *a, **k: changed.append("insert"))

    def _down(cls, _kb):
        raise RuntimeError("mysql down")

    monkeypatch.setattr(task_service.DocumentService, "get_knowledgebase_id", classmethod(lambda cls, _d: "kb-1"))
    monkeypatch.setattr(task_service.KnowledgebaseService, "get_vision_generation", classmethod(_down))
    with pytest.raises(RuntimeError):
        task_service.queue_dataflow(tenant_id="t", flow_id="f", task_id="task-1", doc_id="doc-1")
    assert changed == []


def test_t5_per_doc_raptor_is_stamped(monkeypatch):
    inserted = []
    monkeypatch.setattr(document_service.DocumentService, "get_chunking_config", classmethod(lambda cls, _d: {"a": 1}))
    monkeypatch.setattr(document_service.KnowledgebaseService, "get_vision_generation", classmethod(lambda cls, _kb: 3))
    monkeypatch.setattr(document_service, "bulk_insert_into_db", lambda _m, rows, *_a: inserted.extend(dict(r) for r in rows))
    monkeypatch.setattr(document_service.REDIS_CONN, "queue_product", lambda *_a, **_k: True)
    monkeypatch.setattr(document_service.settings, "get_svr_queue_name", lambda *_a: "q")
    document_service.queue_per_doc_raptor_task({"id": "doc-1", "kb_id": "kb-1"}, 0)
    assert inserted[0]["vision_generation"] == 3


def test_t6_memory_tasks_are_stamped_zero():
    # The memory task builder is a closure; its literal must name the stamp (a memory has no dataset).
    tree = ast.parse((_ROOT / "api/db/joint_services/memory_message_service.py").read_text(encoding="utf-8"))
    builders = [n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == "new_task"]
    assert len(builders) == 1
    (ret,) = [n for n in ast.walk(builders[0]) if isinstance(n, ast.Return)]
    keys = {k.value: v for k, v in zip(ret.value.keys, ret.value.values)}
    assert isinstance(keys.get("vision_generation"), ast.Constant) and keys["vision_generation"].value == 0
