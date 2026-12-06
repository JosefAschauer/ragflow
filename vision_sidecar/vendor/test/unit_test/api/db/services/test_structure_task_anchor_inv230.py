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
"""Invariant 230 (RC-12 d-core, C5 and C2 r3 #2): structure merge tasks keep running and settling when their anchor
document is gone.

Shapes: routing (structure types on ``te.<prio>.common`` with kb/tenant in the message; other fan-out types
unchanged); receipt through the KB path (anchor deleted, KB/tenant mismatch, non-structure task, no KB in the
message); the collector forwards the message's KB fields; the completion log anchors on the KB's first enabled
document or is skipped while the finish time is still written; the finish time is written only for the KB's current
task; ``handle_task`` passes the KB only for structure types; ``remove_document`` writes no deletion marker.
Real SQL on in-memory SQLite for the task view, the completion log and the finish write.
"""

import sys
import types
import warnings

warnings.filterwarnings("ignore")
sys.modules.setdefault("xgboost", types.ModuleType("xgboost"))

import asyncio  # noqa: E402
import logging  # noqa: E402
from datetime import datetime  # noqa: E402
from types import SimpleNamespace  # noqa: E402

import pytest  # noqa: E402
from peewee import SqliteDatabase  # noqa: E402

from api.db import STRUCTURE_MERGE_TASK_TYPES  # noqa: E402
from api.db.db_models import Document, Knowledgebase, PipelineOperationLog, Task, Tenant  # noqa: E402
from api.db.services import document_service, pipeline_operation_log_service  # noqa: E402
from api.db.services.knowledgebase_service import KnowledgebaseService  # noqa: E402
from api.db.services.pipeline_operation_log_service import PipelineOperationLogService  # noqa: E402
from api.db.services.task_service import GRAPH_RAPTOR_FAKE_DOC_ID, TaskService  # noqa: E402
from common import settings  # noqa: E402
from common.constants import PipelineTaskType  # noqa: E402
from rag.svr import task_executor  # noqa: E402  (imported under the warnings filter, as test_task_executor.py does)

_STRUCTURE_TYPES = sorted(STRUCTURE_MERGE_TASK_TYPES)
_BEGIN = datetime(2026, 11, 4, 10, 0, 0)


# ---- SQLite fixture --------------------------------------------------------------------------------------------


def _doc(doc_id, *, status="1", suffix="pdf", created=1):
    Document.create(
        id=doc_id, kb_id="kb-1", parser_id="naive", parser_config={}, source_type="local", type="pdf", name=doc_id,
        suffix=suffix, location=doc_id, size=1, token_num=0, chunk_num=0, progress_msg="", process_duration=0.0,
        run="3", progress=1, status=status, created_by="u", create_time=created,
    )


@pytest.fixture()
def db(monkeypatch):
    database = SqliteDatabase(":memory:")
    monkeypatch.setattr(pipeline_operation_log_service, "DB", database)
    models = [Task, Document, Knowledgebase, Tenant, PipelineOperationLog]
    with database.bind_ctx(models):
        database.create_tables(models)
        Tenant.create(
            id="t-1", name="tenant", llm_id="llm", embd_id="e", asr_id="asr", img2txt_id="img", rerank_id="rr", parser_ids="naive"
        )
        Knowledgebase.create(
            id="kb-1", tenant_id="t-1", name="kb", embd_id="emb-1", tenant_embd_id=7, language="English",
            parser_id="naive", parser_config={"k": "v"}, created_by="u",
        )
        try:
            yield database
        finally:
            database.close()


def _task(task_id="t-s", task_type="structure_graph", progress=0.0, duration=5.0):
    Task.create(
        id=task_id, doc_id=GRAPH_RAPTOR_FAKE_DOC_ID, from_page=100000000, to_page=100000000, task_type=task_type,
        progress=progress, begin_at=_BEGIN, process_duration=duration, progress_msg="",
    )


# ---- routing ---------------------------------------------------------------------------------------------------


def _queue(monkeypatch, ty, vision_generation=0):
    published, inserted = [], []
    # RC-267 (T4): the KB-level task is stamped from a strict dataset read.
    monkeypatch.setattr(document_service.KnowledgebaseService, "get_vision_generation", classmethod(lambda cls, _kb: vision_generation))
    monkeypatch.setattr(document_service.DocumentService, "get_chunking_config", classmethod(lambda cls, _d: {"a": 1}))
    monkeypatch.setattr(document_service.DocumentService, "begin2parse", classmethod(lambda cls, *_a, **_k: None))
    monkeypatch.setattr(document_service, "bulk_insert_into_db", lambda _m, rows, *_a: inserted.extend(dict(r) for r in rows))
    monkeypatch.setattr(
        document_service.KnowledgebaseService,
        "get_by_id",
        classmethod(lambda cls, kb_id: (True, SimpleNamespace(id=kb_id, tenant_id="t-1"))),
    )
    monkeypatch.setattr(
        document_service.REDIS_CONN, "queue_product", lambda queue, message: published.append((queue, dict(message))) or True
    )
    document_service.queue_raptor_o_graphrag_tasks(
        sample_doc={"id": "doc-1", "kb_id": "kb-1"}, ty=ty, priority=0, fake_doc_id=GRAPH_RAPTOR_FAKE_DOC_ID, doc_ids=["doc-1"]
    )
    return published, inserted


@pytest.mark.parametrize("ty", _STRUCTURE_TYPES)
def test_structure_types_queue_on_common_with_kb_and_tenant(monkeypatch, ty):
    published, inserted = _queue(monkeypatch, ty)
    ((queue, message),) = published
    assert queue == settings.get_svr_queue_name(0, "common")
    assert message["kb_id"] == "kb-1" and message["tenant_id"] == "t-1"
    assert message["task_type"] == ty and message["doc_ids"] == ["doc-1"]
    # The SQL row is written without the Redis-only fields.
    assert "kb_id" not in inserted[0] and "tenant_id" not in inserted[0]


@pytest.mark.parametrize("ty", ["visual_graph", "raptor", "graphrag", "wiki", "mindmap", "skill"])
def test_other_fan_out_types_keep_their_queue_and_message(monkeypatch, ty):
    published, _ = _queue(monkeypatch, ty)
    ((queue, message),) = published
    assert queue == settings.get_svr_queue_name(0, ty)
    assert "kb_id" not in message and "tenant_id" not in message


def test_rc267_kb_level_tasks_carry_the_datasets_generation(monkeypatch):
    _published, inserted = _queue(monkeypatch, "raptor", vision_generation=9)
    assert inserted[0]["vision_generation"] == 9


def test_rc267_kb_level_queue_refuses_a_gone_dataset(monkeypatch):
    with pytest.raises(LookupError):
        _queue(monkeypatch, "raptor", vision_generation=None)


# ---- receipt ---------------------------------------------------------------------------------------------------


def test_receipt_hydrates_from_the_kb_when_the_anchor_is_gone(db):
    _task()
    view = TaskService.get_task("t-s", ["deleted-doc"], kb_id="kb-1", tenant_id="t-1")
    assert view is not None
    assert view["kb_id"] == "kb-1" and view["tenant_id"] == "t-1" and view["task_type"] == "structure_graph"
    assert view["parser_id"] == "naive" and view["embd_id"] == "emb-1" and str(view["tenant_embd_id"]) == "7"
    assert view["language"] == "English" and view["kb_parser_config"] == {"k": "v"} and view["llm_id"] == "llm"
    # Received: progress moved off 0 and the retry counter advanced.
    task = Task.get_by_id("t-s")
    assert task.retry_count == 1 and 0 < task.progress < 1


def test_receipt_keeps_the_document_join_while_the_anchor_resolves(db):
    _doc("doc-a")
    _task()
    view = TaskService.get_task("t-s", ["doc-a"], kb_id="kb-1", tenant_id="t-1")
    assert view["name"] == "doc-a" and view["kb_id"] == "kb-1"


def test_receipt_refuses_a_kb_of_another_tenant(db):
    _task()
    assert TaskService.get_task("t-s", ["deleted-doc"], kb_id="kb-1", tenant_id="t-2") is None
    assert Task.get_by_id("t-s").retry_count == 0


def test_a_non_structure_task_never_takes_the_kb_path(db):
    _task(task_type="raptor")
    assert TaskService.get_task("t-s", ["deleted-doc"], kb_id="kb-1", tenant_id="t-1") is None


def test_a_message_without_a_kb_keeps_todays_behaviour(db):
    _task()
    assert TaskService.get_task("t-s", ["deleted-doc"]) is None


def test_task_view_takes_no_kb_path(db):
    _task()
    assert TaskService.task_view("t-s", ["deleted-doc"]) is None


# ---- the collector forwards the message's KB --------------------------------------------------------------------


def _collect(monkeypatch, message):
    class _Msg:
        acked = False

        @staticmethod
        def get_message():
            return message

        def ack(self):
            self.acked = True

    seen = []
    monkeypatch.setattr(task_executor, "UNACKED_ITERATOR", iter(()))
    monkeypatch.setattr(task_executor.settings, "get_svr_queue_names", lambda _t: ["te.0.common"])
    monkeypatch.setattr(task_executor.REDIS_CONN, "queue_consumer", lambda *_a: _Msg())
    monkeypatch.setattr(task_executor.TaskService, "get_by_id", lambda _i: (True, SimpleNamespace(progress=0)))
    monkeypatch.setattr(
        task_executor.TaskService,
        "get_task",
        lambda *args, **kwargs: seen.append((args, kwargs)) or {"id": message["id"], "tenant_id": "t-1"},
    )
    monkeypatch.setattr(task_executor, "has_canceled", lambda _i: False)
    _redis_msg, task = asyncio.run(task_executor.collect())
    return seen, task


def test_collect_forwards_the_structure_message_kb(monkeypatch):
    message = {
        "id": "t-s", "doc_id": GRAPH_RAPTOR_FAKE_DOC_ID, "task_type": "structure", "doc_ids": ["d1"],
        "kb_id": "kb-1", "tenant_id": "t-1",
    }
    seen, task = _collect(monkeypatch, message)
    assert seen == [(("t-s", ["d1"]), {"kb_id": "kb-1", "tenant_id": "t-1"})]
    assert task["doc_id"] == GRAPH_RAPTOR_FAKE_DOC_ID and task["doc_ids"] == ["d1"]


def test_collect_passes_no_kb_for_a_message_without_one(monkeypatch):
    message = {"id": "t-r", "doc_id": GRAPH_RAPTOR_FAKE_DOC_ID, "task_type": "raptor", "doc_ids": ["d1"]}
    seen, _task = _collect(monkeypatch, message)
    assert seen == [(("t-r", ["d1"]), {"kb_id": None, "tenant_id": None})]


# ---- handle_task's completion record -----------------------------------------------------------------------------


@pytest.mark.parametrize(("task_type", "expected_kb"), [("structure_graph", "kb-1"), ("structure", "kb-1"), ("raptor", None)])
def test_handle_task_passes_the_kb_only_for_structure_types(monkeypatch, task_type, expected_kb):
    class _Msg:
        def ack(self):
            pass

    task = {"id": "t1", "task_type": task_type, "doc_id": GRAPH_RAPTOR_FAKE_DOC_ID, "doc_ids": ["d1"], "kb_id": "kb-1"}

    async def _collect():
        return _Msg(), task

    async def _run(*_a, **_k):
        return None

    records = []
    monkeypatch.setenv("TE_RUN_MODE", "0")
    monkeypatch.setattr(task_executor, "collect", _collect)
    monkeypatch.setattr(task_executor.TaskManager, "run_refactored_task", _run)
    monkeypatch.setattr(
        task_executor,
        "PipelineOperationLogService",
        SimpleNamespace(record_pipeline_operation=lambda **kwargs: records.append(kwargs)),
    )
    assert asyncio.run(task_executor.handle_task()) is True
    (record,) = records
    assert record["kb_id"] == expected_kb and record["referred_document_id"] == "d1"
    assert record["document_id"] == GRAPH_RAPTOR_FAKE_DOC_ID


# ---- completion log and finish time ------------------------------------------------------------------------------


def _create(task_id="t-s", kb_id="kb-1", referred="deleted-doc"):
    return PipelineOperationLogService.create(
        document_id=GRAPH_RAPTOR_FAKE_DOC_ID,
        pipeline_id="",
        task_type=PipelineTaskType.STRUCTURE_GRAPH,
        task_id=task_id,
        referred_document_id=referred,
        kb_id=kb_id,
    )


def _finish():
    return Knowledgebase.get_by_id("kb-1").structure_graph_task_finish_at


def test_completion_log_anchors_on_the_first_enabled_document(db):
    _doc("doc-disabled", status="0", suffix="txt", created=1)
    _doc("doc-enabled", status="1", suffix="pdf", created=2)
    _doc("doc-later", status="1", suffix="md", created=3)
    _task(progress=1.0)
    Knowledgebase.update(structure_graph_task_id="t-s").where(Knowledgebase.id == "kb-1").execute()
    assert _create() is not None
    (log,) = list(PipelineOperationLog.select())
    assert log.document_id == GRAPH_RAPTOR_FAKE_DOC_ID and log.kb_id == "kb-1"
    assert log.task_type == PipelineTaskType.STRUCTURE_GRAPH and log.document_suffix == "pdf"
    assert _finish() is not None


def test_completion_log_is_skipped_without_an_enabled_document_but_the_finish_time_lands(db, caplog):
    _doc("doc-disabled", status="0")
    _task(progress=-1)
    Knowledgebase.update(structure_graph_task_id="t-s").where(Knowledgebase.id == "kb-1").execute()
    with caplog.at_level(logging.WARNING):
        assert _create() is None
    assert not list(PipelineOperationLog.select())
    assert any("t-s" in r.getMessage() and "skipped" in r.getMessage() for r in caplog.records)
    assert str(_finish()).startswith("2026-11-04 10:00:05")


def test_completion_without_a_kb_keeps_todays_early_return(db):
    _task(progress=1.0)
    Knowledgebase.update(structure_graph_task_id="t-s").where(Knowledgebase.id == "kb-1").execute()
    assert _create(kb_id=None) is None
    assert _finish() is None and not list(PipelineOperationLog.select())


@pytest.mark.parametrize(("current", "writes"), [("t-s", True), ("", False), ("t-newer", False)])
def test_finish_time_is_written_only_for_the_current_structure_task(db, current, writes):
    _doc("doc-enabled")
    _task(progress=1.0)
    Knowledgebase.update(structure_graph_task_id=current).where(Knowledgebase.id == "kb-1").execute()
    _create()
    assert (_finish() is not None) is writes


@pytest.mark.parametrize(("current", "writes"), [("t-s", True), ("", False), ("t-newer", False)])
def test_structure_finish_write_is_conditional_on_the_current_task(db, current, writes):
    Knowledgebase.update(structure_graph_task_id=current).where(Knowledgebase.id == "kb-1").execute()
    PipelineOperationLogService._write_task_finish_at(PipelineTaskType.STRUCTURE_GRAPH, "t-s", "kb-1", _BEGIN)
    assert (_finish() is not None) is writes


@pytest.mark.parametrize(("current", "writes"), [("t-s", True), ("", False), ("t-newer", False)])
def test_finish_time_after_a_wipe_without_an_anchor(db, current, writes):
    _task(progress=1.0)
    Knowledgebase.update(structure_graph_task_id=current).where(Knowledgebase.id == "kb-1").execute()
    _create()
    assert (_finish() is not None) is writes


def test_non_structure_finish_time_stays_unconditional(db):
    _task(task_type="raptor", progress=1.0)
    Knowledgebase.update(raptor_task_id="another-task").where(Knowledgebase.id == "kb-1").execute()
    PipelineOperationLogService._write_task_finish_at(PipelineTaskType.RAPTOR, "t-s", "kb-1", _BEGIN)
    assert Knowledgebase.get_by_id("kb-1").raptor_task_finish_at is not None


# ---- remove_document writes no deletion marker -------------------------------------------------------------------


def test_remove_document_purges_without_a_deletion_marker(monkeypatch):
    from api.db.services import task_service
    from api.db.services.document_service import DocumentService
    from rag.svr.task_executor_refactor import dataset_structure_merger

    assert not hasattr(dataset_structure_merger, "record_doc_deletion")

    class _NoWrites:
        def __getattr__(self, name):
            raise AssertionError(f"remove_document touched the doc store directly: {name}")

    calls = []
    monkeypatch.setattr(task_service, "cancel_all_task_of", lambda _d: None)
    monkeypatch.setattr(task_service.TaskService, "query", staticmethod(lambda **_k: []))
    monkeypatch.setattr(DocumentService, "_cancel_lease_holding_enrichment", staticmethod(lambda _doc: False))
    monkeypatch.setattr(DocumentService, "_purge_document_chunks", classmethod(lambda cls, _doc, _t: calls.append("purge") or True))
    monkeypatch.setattr(DocumentService, "drop_artifact_enrichment_vlm_decisions", staticmethod(lambda *_a: None))
    monkeypatch.setattr(DocumentService, "delete_document_and_update_kb_counts", classmethod(lambda cls, _d: calls.append("delete") or 1))
    monkeypatch.setattr(document_service.settings, "docStoreConn", _NoWrites(), raising=False)
    doc = SimpleNamespace(id="doc-1", kb_id="kb-1", thumbnail=None)
    assert DocumentService.remove_document(doc, "tenant-1")
    assert calls[:2] == ["purge", "delete"]


# ---- end to end: receipt -> TaskContext -> handler routing -> completion log (design §4 "Anchor") ----------------


def _run_end_to_end(monkeypatch, doc_ids):
    """The executor's path with real code: KB-path receipt, the real TaskContext built by
    ``TaskManager.run_refactored_task``, the real ``TaskHandler`` routing, then the completion record. Only the
    embedding bind and the index init are stubbed. The REAL merger then builds against the shared in-memory store and
    lease fakes (Codex review r2) and publishes into the SQLite KB row."""
    from api.db.services.compilation_template_service import CompilationTemplateService
    from api.db.joint_services import tenant_model_service
    from api.db.services import llm_service
    from rag.svr.task_executor_refactor import dataset_structure_merger, task_handler
    from rag.svr.task_executor_refactor.task_manager import TaskManager
    from test.unit_test.rag.svr.task_executor_refactor.structure_merge_harness import (
        FakeLease,
        FakeStore,
        doc_row,
        reset_lease,
    )

    real_merge = dataset_structure_merger.run_structure_merge
    store = FakeStore([doc_row("apple"), doc_row("pear", doc="doc-remaining")])
    reset_lease(store=store)

    async def _no_disabled(_kb_id):
        return set()

    class _Embedding:
        def __enter__(self):
            return self

        def __exit__(self, *_a):
            return False

    async def _bind(self):
        return _Embedding(), 1024

    seen = []

    async def _merge(ctx):
        seen.append(
            {
                "kb_id": ctx.kb_id, "tenant_id": ctx.tenant_id, "parser_id": ctx.parser_id, "embd_id": ctx.embd_id,
                "tenant_embd_id": ctx.tenant_embd_id, "language": ctx.language, "task_type": ctx.task_type,
            }
        )
        await real_merge(ctx)

    progress = []
    monkeypatch.setattr(task_handler.TaskHandler, "_bind_embedding_model", _bind)
    monkeypatch.setattr(task_handler.TaskHandler, "_init_kb", lambda self, _size: None)
    monkeypatch.setattr(dataset_structure_merger, "run_structure_merge", _merge)
    monkeypatch.setattr(CompilationTemplateService, "get_saved", staticmethod(lambda *_a: {"kind": "knowledge_graph"}))
    monkeypatch.setattr(tenant_model_service, "get_model_config_by_id", lambda *_a, **_k: object())
    monkeypatch.setattr(llm_service, "LLMBundle", lambda *_a, **_k: None)
    monkeypatch.setattr(dataset_structure_merger, "_disabled_doc_ids", _no_disabled)
    monkeypatch.setattr(dataset_structure_merger, "StructureLease", FakeLease)
    monkeypatch.setattr(dataset_structure_merger.settings, "docStoreConn", store, raising=False)

    # Receipt, as task_executor.collect does it for a fake-doc structure message.
    task = TaskService.get_task("t-s", doc_ids, kb_id="kb-1", tenant_id="t-1")
    assert task is not None
    task["doc_id"] = GRAPH_RAPTOR_FAKE_DOC_ID
    task["doc_ids"] = list(doc_ids)

    def _set_progress(task_id, from_page=0, to_page=-1, prog=None, msg="Processing..."):
        progress.append(prog)
        if prog is not None:
            Task.update(progress=prog).where(Task.id == task_id).execute()

    asyncio.run(
        TaskManager.run_refactored_task(task, None, None, None, None, None, _set_progress, lambda _task_id: False)
    )
    # handle_task's finally block, with the task settled.
    log = PipelineOperationLogService.create(
        document_id=task["doc_id"],
        pipeline_id="",
        task_type=PipelineTaskType.STRUCTURE_GRAPH,
        task_id="t-s",
        referred_document_id=task["doc_ids"][0],
        kb_id=task["kb_id"],
    )
    # The build ran for real: both documents' entities merged into dataset rows, and the set was published.
    assert sorted(r["structure_key_kwd"] for r in store.dataset_rows()) == ["apple", "pear"]
    assert KnowledgebaseService.get_structure_published("kb-1") == [
        {"template_id": "t1", "compile_kwd": "ck", "kind": "knowledge_graph"}
    ]
    return seen, progress, log


_KB_FIELDS = {
    "kb_id": "kb-1", "tenant_id": "t-1", "parser_id": "naive", "embd_id": "emb-1", "tenant_embd_id": "7",
    "language": "English", "task_type": "structure_graph",
}


def test_end_to_end_first_anchor_deleted_another_enabled_document_remains(db, monkeypatch):
    _doc("doc-remaining", status="1", suffix="md")
    _task()
    Knowledgebase.update(structure_graph_task_id="t-s").where(Knowledgebase.id == "kb-1").execute()
    seen, progress, log = _run_end_to_end(monkeypatch, ["doc-deleted", "doc-remaining"])
    ((fields),) = seen
    assert {**fields, "tenant_embd_id": str(fields["tenant_embd_id"])} == _KB_FIELDS
    assert progress[-1] == 1.0 and Task.get_by_id("t-s").progress == 1.0
    assert log is not None
    (row,) = list(PipelineOperationLog.select())
    assert row.document_id == GRAPH_RAPTOR_FAKE_DOC_ID and row.kb_id == "kb-1" and row.document_suffix == "md"
    assert str(_finish()).startswith("2026-11-04 10:00:05")


def test_end_to_end_all_anchors_deleted(db, monkeypatch, caplog):
    _task()
    Knowledgebase.update(structure_graph_task_id="t-s").where(Knowledgebase.id == "kb-1").execute()
    with caplog.at_level(logging.WARNING):
        seen, progress, log = _run_end_to_end(monkeypatch, ["doc-deleted-1", "doc-deleted-2"])
    ((fields),) = seen
    assert {**fields, "tenant_embd_id": str(fields["tenant_embd_id"])} == _KB_FIELDS
    assert progress[-1] == 1.0
    assert log is None and not list(PipelineOperationLog.select())
    assert any("t-s" in r.getMessage() and "skipped" in r.getMessage() for r in caplog.records)
    assert str(_finish()).startswith("2026-11-04 10:00:05")
