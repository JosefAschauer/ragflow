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
import types
import warnings
from datetime import datetime

warnings.filterwarnings("ignore")

from types import SimpleNamespace


def test_disabled_document_ids_service_contract_survives_upstream_merge(monkeypatch):
    """Structure/wiki callers require the service method imported in #18033."""
    from api.db.services.document_service import DocumentService

    class _Expr:
        def __and__(self, _other):
            return self

    class _Field:
        def __eq__(self, _other):
            return _Expr()

    class _Query:
        def where(self, _condition):
            return self

        @staticmethod
        def tuples():
            return [(123,), ("doc-2",)]

    class _Model:
        id = _Field()
        kb_id = _Field()
        status = _Field()

        @staticmethod
        def select(_field):
            return _Query()

    monkeypatch.setattr(DocumentService, "model", _Model)
    assert DocumentService.get_disabled_doc_ids_by_kb_id("kb-1") == {"123", "doc-2"}


def test_purge_document_chunks_invalidates_task_reuse(monkeypatch):
    """PINNING (2026-07-02): the doc-level FAIL purge MUST delete the doc's
    task rows along with the index wipe. reuse_prev_task_chunks trusts any prev
    task row with progress==1.0 without checking the index, so surviving rows
    let a re-run "resume" into a DONE doc whose index only holds the
    re-executed pages. Mirror of the executor-side pin on
    cleanup_partial_document_index."""
    from api.db.services.document_service import DocumentService
    from api.db.services.task_service import TaskService
    from common import settings

    from api.db.services.knowledgebase_service import KnowledgebaseService

    deleted_filters = []
    images = []
    vision = []
    text = []
    # RC-267: the purge acts on the dataset's current generation (plus legacy).
    monkeypatch.setattr(KnowledgebaseService, "get_vision_generation", classmethod(lambda cls, kb_id: 3))
    monkeypatch.setattr(DocumentService, "delete_chunk_images",
                        lambda doc, tenant_id, *, generation: images.append((doc.id, tenant_id, generation)))
    monkeypatch.setattr(
        DocumentService,
        "delete_vision_points_by_doc_id",
        lambda *args, **kwargs: vision.append((args, kwargs)),
    )
    monkeypatch.setattr(DocumentService, "detach_document_qdrant_ownership", lambda *_a, **_k: True)
    metadata_deletes = []
    monkeypatch.setattr(
        "api.db.services.document_service.DocMetadataService.delete_document_metadata",
        lambda *args: metadata_deletes.append(args) or True,
    )
    monkeypatch.setattr(
        settings,
        "docStoreConn",
        types.SimpleNamespace(delete=lambda *args, **kwargs: text.append((args, kwargs))),
        raising=False,
    )
    monkeypatch.setattr(TaskService, "filter_delete", lambda filters: deleted_filters.append(filters))

    doc = SimpleNamespace(id="doc-1", kb_id="kb-1")
    DocumentService._purge_document_chunks(doc, "tenant-1")

    assert images == [("doc-1", "tenant-1", 3)]
    assert text == [(({"doc_id": "doc-1"}, "ragflow_tenant-1", "kb-1"), {})]
    assert vision == [(("doc-1", "tenant-1", "kb-1"), {"raise_on_error": True, "generation": 3})]
    assert len(deleted_filters) == 1, "FAIL purge must drop the doc's task rows exactly once (reuse invalidation)"
    assert metadata_deletes == [("doc-1", "kb-1", "tenant-1")]


def test_purge_document_chunks_retains_task_rows_when_qdrant_cleanup_fails(monkeypatch):
    """Task rows are the retry marker until every Qdrant namespace is clean."""
    from api.db.services.document_service import DocumentService
    from api.db.services.task_service import TaskService
    from common import settings

    from api.db.services.knowledgebase_service import KnowledgebaseService

    deleted_filters = []
    monkeypatch.setattr(KnowledgebaseService, "get_vision_generation", classmethod(lambda cls, kb_id: 0))
    monkeypatch.setattr(DocumentService, "delete_chunk_images", lambda _doc, _tid, *, generation: None)
    monkeypatch.setattr(DocumentService, "delete_vision_points_by_doc_id", lambda *_a, **_k: None)
    monkeypatch.setattr(DocumentService, "detach_document_qdrant_ownership", lambda *_a, **_k: True)
    monkeypatch.setattr(
        "api.db.services.document_service.DocMetadataService.delete_document_metadata",
        lambda *_a, **_k: False,
    )
    monkeypatch.setattr(
        settings,
        "docStoreConn",
        types.SimpleNamespace(delete=lambda *_a, **_k: None),
        raising=False,
    )
    monkeypatch.setattr(TaskService, "filter_delete", lambda filters: deleted_filters.append(filters))

    doc = SimpleNamespace(id="doc-1", kb_id="kb-1")
    assert DocumentService._purge_document_chunks(doc, "tenant-1") is False
    assert deleted_filters == []


def test_detach_document_qdrant_ownership_covers_all_derived_provenance(monkeypatch):
    from api.db.services.document_service import DocumentService
    from common import settings
    from rag.advanced_rag.knowlege_compile import dataset_nav

    rows = {
        "wiki": {"id": "wiki", "source_doc_ids": ["doc-1", "doc-2"]},
        "graph": {"id": "graph", "source_id": ["doc-1"]},
        "structure": {"id": "structure", "doc_ids_kwd": ["doc-1", "doc-3"]},
    }

    class _Store:
        @staticmethod
        def index_exist_strict(_index, _kb):  # invariant 318 (C3-F5, F28)
            return True

        @staticmethod
        def search(fields, _highlight, condition, *_args):
            owner_field = next((field for field in ("source_doc_ids", "source_id", "doc_ids_kwd") if field in condition), None)
            if owner_field is None:
                return {}
            return {
                key: value.copy()
                for key, value in rows.items()
                if "doc-1" in (value.get(owner_field) or [])
            }

        @staticmethod
        def get_fields(result, _fields):
            return result

        @staticmethod
        def update(condition, values, *_args):
            row_id = condition["id"][0]
            rows[row_id].update(values)
            return True

        @staticmethod
        def delete(condition, *_args):
            for row_id in condition.get("id", []):
                rows.pop(row_id, None)
            return 1

    nav_calls = []
    monkeypatch.setattr(settings, "docStoreConn", _Store(), raising=False)
    monkeypatch.setattr(dataset_nav, "remove_dataset_nav_doc_sync", lambda *args: nav_calls.append(args))

    doc = SimpleNamespace(id="doc-1", kb_id="kb-1")
    assert DocumentService.detach_document_qdrant_ownership(doc, "tenant-1") is True
    assert nav_calls == [("tenant-1", "kb-1", "doc-1")]
    assert "graph" not in rows
    assert rows["wiki"]["source_doc_ids"] == ["doc-2"]
    assert rows["structure"]["doc_ids_kwd"] == ["doc-3"]


def test_cap_progress_msg_keeps_tail_and_marks_trim():
    """progress_msg is a MySQL TEXT column (64KB); MySQL silently keeps the
    HEAD, hiding the NEWEST lines (observed live: 490-page book GUI log
    'truncated after page 277'). The cap must keep the TAIL and say so."""
    from api.db.services.document_service import DocumentService

    short = "line1\nline2"
    assert DocumentService._cap_progress_msg(short) == short

    lines = [f"12:00:{i % 60:02d} Page({i}~{i + 12}): work" for i in range(3000)]
    long_msg = "\n".join(lines)
    assert len(long_msg) > DocumentService._PROGRESS_MSG_MAX_CHARS
    capped = DocumentService._cap_progress_msg(long_msg)
    assert len(capped) <= DocumentService._PROGRESS_MSG_MAX_CHARS + 100
    assert capped.startswith("[...older progress lines trimmed")
    assert capped.endswith(lines[-1]), "the NEWEST line must survive the cap"
    assert lines[0] not in capped, "the OLDEST lines are what gets dropped"


def test_document_ingestion_classifier_includes_dataflow_and_excludes_enrichment():
    """All primary ingestion types are atomic, including dataflow."""
    from api.db.services.task_service import is_document_ingestion_task

    assert is_document_ingestion_task("")
    assert is_document_ingestion_task("chunk")
    assert is_document_ingestion_task("dataflow")
    assert is_document_ingestion_task("dataflow:custom")
    assert not is_document_ingestion_task("raptor")
    assert not is_document_ingestion_task("graphrag")
    assert not is_document_ingestion_task("evaluation")
    # Slice 1 guard: the additive tier1 enrichment task must be non-ingestion so
    # a failed/cancelled enrichment never aborts the doc's chunking counter or
    # purges parsed chunks (RFC §4.2). Pins the _NON_INGESTION_TASK_TYPES line.
    assert not is_document_ingestion_task("artifact_enrichment")


def test_cancelled_document_purges_only_after_every_ingestion_task_is_terminal(monkeypatch):
    """A CANCEL row is a drain barrier, not a reason to skip the final wipe.

    The first poll sees an active sibling and therefore cannot erase rows that
    sibling may still write.  The second sees all terminal rows and purges the
    text, vision, and metadata namespaces through the one document-level path.
    """
    from api.db.services import document_service
    from api.db.services.document_service import DocumentService
    from api.db.services.task_service import TaskService
    from common.constants import TaskStatus

    class _Expression:
        def __and__(self, _other):
            return self

        def __or__(self, _other):
            return self

    class _Field(_Expression):
        def __eq__(self, _other):
            return _Expression()

        def __ne__(self, _other):
            return _Expression()

        def is_null(self, _value):
            return _Expression()

    updates = []

    class _Update:
        def __init__(self, info):
            self.info = info

        def where(self, _condition):
            return self

        def execute(self):
            updates.append(self.info)
            return 1

    class _Model:
        id = _Field()
        run = _Field()

        @staticmethod
        def update(info):
            return _Update(info)

    doc = SimpleNamespace(
        id="doc-1",
        kb_id="kb-1",
        run=TaskStatus.CANCEL.value,
        progress=0.5,
        chunk_num=9,
    )
    pending = [
        SimpleNamespace(progress=1.0, progress_msg="done", priority=0, task_type="chunk"),
        SimpleNamespace(progress=0.5, progress_msg="still writing", priority=0, task_type="chunk"),
    ]
    terminal = [
        SimpleNamespace(progress=1.0, progress_msg="done", priority=0, task_type="chunk"),
        # A worker can finish between observing the cancellation request and
        # reaching its next cancellation check.  CANCEL remains authoritative
        # even if every page task consequently reports success.
        SimpleNamespace(progress=1.0, progress_msg="done after cancel", priority=0, task_type="chunk"),
    ]
    task_batches = iter((pending, terminal))
    purge_calls = []
    graph_calls = []

    monkeypatch.setattr(DocumentService, "model", _Model)
    monkeypatch.setattr(TaskService, "query", lambda **_kwargs: next(task_batches))
    monkeypatch.setattr(DocumentService, "get_by_id", lambda _id: (True, doc))
    monkeypatch.setattr(
        document_service.KnowledgebaseService,
        "get_by_id",
        lambda _id: (True, SimpleNamespace(tenant_id="tenant-1")),
    )
    monkeypatch.setattr(
        DocumentService,
        "_purge_document_chunks",
        lambda purged_doc, tenant_id: purge_calls.append((purged_doc.id, tenant_id)) or True,
    )
    monkeypatch.setattr(DocumentService, "_maybe_queue_visual_graph", lambda row: graph_calls.append(row))
    monkeypatch.setattr(document_service, "get_queue_length", lambda _priority: 0)
    resets = []
    monkeypatch.setattr(DocumentService, "reset_chunk_counts", lambda doc_id, chunk_num=0, token_num=0: resets.append((doc_id, chunk_num, token_num)) or True)

    row = {"id": "doc-1", "kb_id": "kb-1", "process_begin_at": datetime.now()}
    DocumentService._sync_progress([row])
    assert purge_calls == []
    assert resets == []
    assert updates[-1]["run"] == TaskStatus.CANCEL.value

    DocumentService._sync_progress([row])
    assert purge_calls == [("doc-1", "tenant-1")]
    assert updates[-1]["run"] == TaskStatus.CANCEL.value
    # Invariant 170: the purge zeroes the counters through reset_chunk_counts,
    # which also takes them back out of the knowledge base totals.
    assert resets == [("doc-1", 0, 0)]
    assert "chunk_num" not in updates[-1]
    assert graph_calls == []


def _install_settle_harness(monkeypatch, doc, tsks):
    """Wire DocumentService._sync_progress against in-memory task rows.

    Returns the ``updates`` list capturing every model.update(info) payload.
    """
    from api.db.services import document_service
    from api.db.services.document_service import DocumentService
    from api.db.services.task_service import TaskService

    class _Expression:
        def __and__(self, _other):
            return self

        def __or__(self, _other):
            return self

    class _Field(_Expression):
        def __eq__(self, _other):
            return _Expression()

        def __ne__(self, _other):
            return _Expression()

        def is_null(self, _value):
            return _Expression()

    updates = []

    class _Update:
        def __init__(self, info):
            self.info = info

        def where(self, _condition):
            return self

        def execute(self):
            updates.append(self.info)
            return 1

    class _Model:
        id = _Field()
        run = _Field()

        @staticmethod
        def update(info):
            return _Update(info)

    monkeypatch.setattr(DocumentService, "model", _Model)
    monkeypatch.setattr(TaskService, "query", lambda **_kwargs: list(tsks))
    monkeypatch.setattr(DocumentService, "get_by_id", lambda _id: (True, doc))
    monkeypatch.setattr(
        document_service.KnowledgebaseService, "get_by_id",
        lambda _id: (True, SimpleNamespace(tenant_id="tenant-1")),
    )
    monkeypatch.setattr(
        DocumentService, "_purge_document_chunks",
        lambda purged_doc, tenant_id: True,
    )
    monkeypatch.setattr(DocumentService, "_maybe_queue_visual_graph", lambda row: None)
    monkeypatch.setattr(DocumentService, "_maybe_queue_artifact_enrichment", lambda row, doc: None)
    monkeypatch.setattr(document_service, "get_queue_length", lambda _priority: 0)
    monkeypatch.setattr(DocumentService, "reset_chunk_counts", lambda *_args, **_kwargs: True)
    # RC-267: the transition into DONE goes through the settle gate (pinned in test_rc267_u8_settle_gate.py); here
    # it matches and its write is recorded like any other.
    monkeypatch.setattr(DocumentService, "_settle_into_done", lambda gated_doc, stored_run, info, immediate=False: updates.append(info) or True)
    return updates


def test_settle_ignores_artifact_enrichment_rows_no_divide_by_zero(monkeypatch):
    """Slice 1 guard T3: a doc whose only remaining task rows are
    artifact_enrichment settles with NO update and NO ZeroDivisionError
    (filtered list empty -> continue before ``prg /= len``)."""
    from api.db.services.document_service import DocumentService
    from common.constants import TaskStatus

    doc = SimpleNamespace(id="doc-1", kb_id="kb-1", run=TaskStatus.DONE.value, progress=1.0, chunk_num=9)
    tsks = [SimpleNamespace(progress=0.5, progress_msg="enriching", priority=0, task_type="artifact_enrichment")]
    updates = _install_settle_harness(monkeypatch, doc, tsks)

    DocumentService._sync_progress([{"id": "doc-1", "kb_id": "kb-1", "process_begin_at": datetime.now()}])
    assert updates == []  # no aggregation ran; no ZeroDivisionError


def test_settle_inflight_enrichment_does_not_flip_done_parse(monkeypatch):
    """Slice 1 guard T4a: an in-flight artifact_enrichment row is excluded from
    the settle aggregation, so a DONE parse stays DONE (not RUNNING) and prg=1."""
    from api.db.services.document_service import DocumentService
    from common.constants import TaskStatus

    doc = SimpleNamespace(id="doc-1", kb_id="kb-1", run=TaskStatus.DONE.value, progress=1.0, chunk_num=9)
    tsks = [
        SimpleNamespace(progress=1.0, progress_msg="parsed", priority=0, task_type="chunk"),
        SimpleNamespace(progress=0.5, progress_msg="enriching", priority=0, task_type="artifact_enrichment"),
    ]
    updates = _install_settle_harness(monkeypatch, doc, tsks)

    DocumentService._sync_progress([{"id": "doc-1", "kb_id": "kb-1", "process_begin_at": datetime.now()}])
    assert updates[-1]["run"] == TaskStatus.DONE.value
    assert updates[-1]["progress"] == 1


def test_settle_failed_enrichment_does_not_fail_a_parsed_doc(monkeypatch):
    """Slice 1 guard T4b: a failed artifact_enrichment row (progress==-1) is
    excluded, so a DONE parse is NOT stamped FAIL and its chunks are not purged."""
    from api.db.services.document_service import DocumentService
    from common.constants import TaskStatus

    doc = SimpleNamespace(id="doc-1", kb_id="kb-1", run=TaskStatus.DONE.value, progress=1.0, chunk_num=9)
    tsks = [
        SimpleNamespace(progress=1.0, progress_msg="parsed", priority=0, task_type="chunk"),
        SimpleNamespace(progress=-1, progress_msg="enrich failed", priority=0, task_type="artifact_enrichment"),
    ]
    purge_calls = []
    updates = _install_settle_harness(monkeypatch, doc, tsks)
    from api.db.services.document_service import DocumentService as _DS
    monkeypatch.setattr(_DS, "_purge_document_chunks", lambda d, t: purge_calls.append(d.id) or True)

    DocumentService._sync_progress([{"id": "doc-1", "kb_id": "kb-1", "process_begin_at": datetime.now()}])
    assert updates[-1]["run"] == TaskStatus.DONE.value
    assert updates[-1].get("run") != TaskStatus.FAIL.value
    assert purge_calls == []


def test_settle_cancel_during_enrichment_does_not_purge_parsed_doc(monkeypatch):
    """Slice 3a guard (B3): a doc-level CANCEL while parse is DONE and an
    artifact_enrichment row exists must NOT wipe the parsed chunks. Existence of
    the enrichment row is read from the FULL task list (tsks), not settle_tsks
    (which excludes it)."""
    from api.db.services.document_service import DocumentService
    from api.db.services.document_service import DocumentService as _DS
    from common.constants import TaskStatus

    doc = SimpleNamespace(id="doc-1", kb_id="kb-1", run=TaskStatus.CANCEL.value, progress=1.0, chunk_num=9)
    tsks = [
        SimpleNamespace(progress=1.0, progress_msg="parsed", priority=0, task_type="chunk"),
        SimpleNamespace(progress=0.5, progress_msg="enriching", priority=0, task_type="artifact_enrichment"),
    ]
    purge_calls = []
    _install_settle_harness(monkeypatch, doc, tsks)
    monkeypatch.setattr(_DS, "_purge_document_chunks", lambda d, t: purge_calls.append(d.id) or True)

    DocumentService._sync_progress([{"id": "doc-1", "kb_id": "kb-1", "process_begin_at": datetime.now()}])
    assert purge_calls == []  # parse DONE + enrichment cancelled -> no wipe


def test_settle_cancel_mid_parse_still_purges(monkeypatch):
    """B3 must not over-suppress: a CANCEL with an ingestion task NOT complete
    (cancel mid-parse) still purges — even if an enrichment row is also present."""
    from api.db.services.document_service import DocumentService
    from api.db.services.document_service import DocumentService as _DS
    from common.constants import TaskStatus

    doc = SimpleNamespace(id="doc-1", kb_id="kb-1", run=TaskStatus.CANCEL.value, progress=0.5, chunk_num=9)
    tsks = [
        # A FAILED ingestion task -> the parse itself failed. An enrichment row is
        # ALSO present, but must NOT suppress the purge (only all-ingestion-complete
        # + cancel does that). Proves the B3 skip does not over-suppress.
        SimpleNamespace(progress=-1, progress_msg="parse failed", priority=0, task_type="chunk"),
        SimpleNamespace(progress=0.5, progress_msg="enriching", priority=0, task_type="artifact_enrichment"),
    ]
    purge_calls = []
    _install_settle_harness(monkeypatch, doc, tsks)
    monkeypatch.setattr(_DS, "_purge_document_chunks", lambda d, t: purge_calls.append(d.id) or True)

    DocumentService._sync_progress([{"id": "doc-1", "kb_id": "kb-1", "process_begin_at": datetime.now()}])
    assert purge_calls == ["doc-1"]  # failed parse still wipes, even with an enrichment row present
