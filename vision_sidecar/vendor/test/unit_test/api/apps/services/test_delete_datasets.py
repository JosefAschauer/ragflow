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
"""Regression tests for delete_datasets() in dataset_api_service."""

import asyncio
import importlib.util
import sys
from enum import IntEnum
from pathlib import Path
from types import ModuleType, SimpleNamespace
from unittest.mock import MagicMock

import pytest

pytestmark = pytest.mark.p2


class _StubModelTypeBinary(IntEnum):
    CHAT = 1
    EMBEDDING = 2
    ASR = 4
    VISION = 8
    RERANK = 16
    TTS = 32
    OCR = 64


class _AutoEnum:
    """Stub for a constants enum (e.g. LLMType): auto-provides `.<NAME>.value`
    for any member the code touches, so an upstream-added enum member imported
    by the loaded module does not re-break this test on the next rebase."""

    def __getattr__(self, name):
        return SimpleNamespace(value=name.lower())


def _stub(monkeypatch, name, **attrs):
    mod = ModuleType(name)
    for key, value in attrs.items():
        setattr(mod, key, value)
    monkeypatch.setitem(sys.modules, name, mod)
    if "." in name:
        parent_name, _, child_name = name.rpartition(".")
        parent_mod = sys.modules.get(parent_name)
        if parent_mod is not None:
            monkeypatch.setattr(parent_mod, child_name, mod, raising=False)
    return mod


def _load_delete_datasets_module(monkeypatch, *, f2d_rows, file_filter_delete, stranded_doc_rows=0, late_documents=(), row_state="deleted",
                                 kb_id="kb-1", tenant_id="tenant-1"):
    """``late_documents``: what the document query answers once the per-document loop removed its snapshot (RC-172:
    a document that arrived during the delete). ``row_state``: the answer of the locked row transaction."""
    f2d_delete = MagicMock()
    calls = []
    removed = []

    def _delete_dataset_rows(kb_id):
        calls.append("delete_dataset")
        return row_state
    cleanup = SimpleNamespace(
        calls=calls,
        doc_filter_delete=MagicMock(side_effect=lambda *_a, **_k: (calls.append("sweep_documents"), stranded_doc_rows)[1]),
        connector2kb_filter_delete=MagicMock(side_effect=lambda *_a, **_k: calls.append("unlink_connectors")),
        sync_logs_filter_delete=MagicMock(side_effect=lambda *_a, **_k: calls.append("delete_sync_logs")),
        sync_logs_filter_update=MagicMock(side_effect=lambda *_a, **_k: calls.append("cancel_running_syncs")),
        release_document_file=MagicMock(return_value=False),
    )
    kb = SimpleNamespace(id=kb_id, tenant_id=tenant_id, name="test-kb")
    doc = SimpleNamespace(id="doc-1")

    _stub(
        monkeypatch,
        "api.db.services.document_service",
        DocumentService=SimpleNamespace(
            query=lambda kb_id: list(late_documents) if removed else [doc],
            remove_document=lambda doc, tenant_id: removed.append(doc.id) is None,
            filter_delete=cleanup.doc_filter_delete,
        ),
        queue_raptor_o_graphrag_tasks=MagicMock(),
    )
    _stub(
        monkeypatch,
        "api.db.services.file2document_service",
        File2DocumentService=SimpleNamespace(
            get_by_document_id=lambda doc_id: f2d_rows,
            delete_by_document_id=f2d_delete,
        ),
    )
    _stub(
        monkeypatch,
        "api.db.services.file_service",
        FileService=SimpleNamespace(filter_delete=file_filter_delete, release_document_file=cleanup.release_document_file, delete_dataset_rows=_delete_dataset_rows),
    )
    _stub(
        monkeypatch,
        "api.db.services.knowledgebase_service",
        KnowledgebaseService=SimpleNamespace(
            get_or_none=lambda **_kwargs: kb,
            query=lambda **kwargs: [],
        ),
        validate_dataset_embedding_models=lambda kbs: None,
    )
    _stub(
        monkeypatch,
        "api.db.services.connector_service",
        Connector2KbService=SimpleNamespace(filter_delete=cleanup.connector2kb_filter_delete),
        SyncLogsService=SimpleNamespace(
            filter_delete=cleanup.sync_logs_filter_delete,
            filter_update=cleanup.sync_logs_filter_update,
        ),
    )
    _stub(
        monkeypatch,
        "api.db.services.task_service",
        TaskService=SimpleNamespace(),
        GRAPH_RAPTOR_FAKE_DOC_ID="fake-doc",
    )
    _stub(
        monkeypatch,
        "api.db.services.user_service",
        TenantService=SimpleNamespace(),
        UserService=SimpleNamespace(),
        UserTenantService=SimpleNamespace(),
    )
    _stub(
        monkeypatch,
        "api.db.services.tenant_llm_service",
        TenantLLMService=SimpleNamespace(),
    )
    _stub(
        monkeypatch,
        "api.db.joint_services.tenant_model_service",
        get_composite_model_name_by_ids=MagicMock(),
        get_model_config_from_provider_instance=MagicMock(),
        get_model_config_by_id=MagicMock(),
        get_model_config_by_type_and_name=MagicMock(),
        get_vision_model_config_by_name=MagicMock(),
        resolve_model_config=MagicMock(),
        resolve_model_id=MagicMock(),
    )
    _stub(
        monkeypatch,
        "api.utils.api_utils",
        deep_merge=MagicMock(),
        get_parser_config=MagicMock(),
        remap_dictionary_keys=MagicMock(),
        verify_embedding_availability=MagicMock(),
    )
    _stub(
        monkeypatch,
        "common.settings",
        docStoreConn=SimpleNamespace(delete_idx=lambda *_args, **_kwargs: calls.append("drop_index")),
    )
    _stub(
        monkeypatch,
        "api.db.db_models",
        DB=SimpleNamespace(connection_context=lambda: lambda func: func),
        TenantModel=SimpleNamespace(),
        Connector2Kb=SimpleNamespace(kb_id="kb_id"),
        Document=SimpleNamespace(kb_id="kb_id"),
        File=SimpleNamespace(source_type="source_type", id="id", type="type", name="name"),
        SyncLogs=SimpleNamespace(kb_id="kb_id", status=SimpleNamespace(in_=lambda _values: None)),
    )
    _stub(
        monkeypatch,
        "common.constants",
        PAGERANK_FLD="pagerank",
        TAG_FLD="tag",
        FileSource=SimpleNamespace(KNOWLEDGEBASE="knowledgebase"),
        PipelineTaskType=SimpleNamespace(
            PARSE="parse",
            DOWNLOAD="download",
            RAPTOR="raptor",
            GRAPH_RAG="graph_rag",
            MINDMAP="mindmap",
            ARTIFACT="artifact",
            SKILL="skill",
        ),
        StatusEnum=SimpleNamespace(),
        LLMType=_AutoEnum(),
        RetCode=SimpleNamespace(),
        TaskStatus=SimpleNamespace(SCHEDULE="schedule", RUNNING="running", CANCEL="cancel"),
        ModelTypeBinary=_StubModelTypeBinary,
    )
    _stub(monkeypatch, "rag.advanced_rag", __path__=[])
    _stub(monkeypatch, "rag.advanced_rag.knowlege_compile", __path__=[])
    _stub(
        monkeypatch,
        "rag.advanced_rag.knowlege_compile.wiki",
        WIKI_PAGE_COMPILE_KWD="wiki",
        _chunk_hash=lambda content: "stub-hash",
    )
    _stub(
        monkeypatch,
        "rag.nlp.search",
        index_name=lambda tenant_id: f"idx-{tenant_id}",
    )

    repo_root = Path(__file__).resolve().parents[5]
    module_path = repo_root / "api" / "apps" / "services" / "dataset_api_service.py"
    spec = importlib.util.spec_from_file_location("test_delete_datasets_module", module_path)
    module = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, "test_delete_datasets_module", module)
    spec.loader.exec_module(module)
    return module, f2d_delete, cleanup


@pytest.mark.asyncio
async def test_delete_datasets_skips_file_delete_when_no_file2document(monkeypatch):
    """Documents without a File2Document row must not crash dataset deletion."""
    file_filter_delete = MagicMock(return_value=0)
    module, _f2d_delete, cleanup = _load_delete_datasets_module(
        monkeypatch,
        f2d_rows=[],
        file_filter_delete=file_filter_delete,
    )

    ok, result = await module.delete_datasets("tenant-1", ids=["kb-1"])

    assert ok is True
    assert result == {"success_count": 1}
    file_filter_delete.assert_not_called()  # RC-172: the dataset folder rows go in the row transaction
    assert cleanup.calls.count("delete_dataset") == 1
    # RC-147 (invariant 235): the document's File is released by the shared helper, rows only (no object removal).
    cleanup.release_document_file.assert_called_once_with("doc-1", "kb-1", remove_object=False)


@pytest.mark.asyncio
async def test_delete_datasets_deletes_linked_file_when_file2document_exists(monkeypatch):
    f2d_row = SimpleNamespace(file_id="file-1")
    file_filter_delete = MagicMock(return_value=0)
    module, _f2d_delete, cleanup = _load_delete_datasets_module(
        monkeypatch,
        f2d_rows=[f2d_row],
        file_filter_delete=file_filter_delete,
    )

    ok, result = await module.delete_datasets("tenant-1", ids=["kb-1"])

    assert ok is True
    assert result == {"success_count": 1}
    # RC-147 (invariant 235): the linked File goes through the shared helper, which keeps it while another document
    # still maps it (pinned in test_linked_files_rc146.py); the dataset folder rows go in the row transaction (RC-172).
    cleanup.release_document_file.assert_called_once_with("doc-1", "kb-1", remove_object=False)
    file_filter_delete.assert_not_called()


@pytest.mark.asyncio
async def test_delete_datasets_unwires_connectors_and_sweeps_stranded_documents(monkeypatch):
    """Deleting a dataset must not leave connector state pointing at it.

    Regression test for #18116. Surviving Connector2Kb/SyncLogs rows keep the
    connector scheduler queueing syncs against a kb_id that no longer resolves,
    and a surviving document row is invisible to the user while still able to
    trip the cross-KB id collision guard.
    """
    module, _f2d_delete, cleanup = _load_delete_datasets_module(
        monkeypatch,
        f2d_rows=[],
        file_filter_delete=MagicMock(return_value=0),
        stranded_doc_rows=2,
    )

    ok, result = await module.delete_datasets("tenant-1", ids=["kb-1"])

    assert ok is True
    assert result == {"success_count": 1}
    cleanup.connector2kb_filter_delete.assert_called_once()
    cleanup.sync_logs_filter_delete.assert_called_once()
    cleanup.doc_filter_delete.assert_called_once()
    cleanup.sync_logs_filter_update.assert_called_once()

    # Queued syncs are cancelled while the connector mapping still exists, the
    # mapping is dropped only once the dataset is really gone, and the sweep for
    # rows an in-flight sync may have written runs last.
    assert cleanup.calls == [
        "cancel_running_syncs",
        "drop_index",
        "delete_dataset",
        "unlink_connectors",
        "delete_sync_logs",
        "sweep_documents",
    ]


@pytest.mark.asyncio
async def test_rc172_document_arrived_during_the_loop_refuses_before_any_drop(monkeypatch):
    """D1: a document that appears after the per-document loop read its list stops the delete before the index drop."""
    module, _f2d_delete, cleanup = _load_delete_datasets_module(
        monkeypatch, f2d_rows=[], file_filter_delete=MagicMock(return_value=0), late_documents=[SimpleNamespace(id="late")]
    )

    ok, message = await module.delete_datasets("tenant-1", ids=["kb-1"])

    assert ok is False and "received a document during the delete" in message
    assert cleanup.calls == ["cancel_running_syncs"]


@pytest.mark.asyncio
@pytest.mark.parametrize("row_state, expected", [("changed", "received a document during the delete"), ("missing", "Delete dataset error")])
async def test_rc172_refused_row_transaction_keeps_the_connectors(monkeypatch, row_state, expected):
    """D2/D3: the locked row transaction refuses (a document committed during the index drop) or finds no row: the
    connectors and sync logs of the dataset stay, and the stranded-row sweep does not run."""
    module, _f2d_delete, cleanup = _load_delete_datasets_module(
        monkeypatch, f2d_rows=[], file_filter_delete=MagicMock(return_value=0), row_state=row_state
    )

    ok, message = await module.delete_datasets("tenant-1", ids=["kb-1"])

    assert ok is False and expected in message
    assert cleanup.calls == ["cancel_running_syncs", "drop_index", "delete_dataset"]


# --- RC-267 U7 (invariant 291; N3, V8, V11): every generation, after the row delete ----------------------------

_T = "0123456789abcdef0123456789abcdef"
_KB = "fedcba9876543210fedcba9876543210"
_OTHER_KB = "ffffffffffffffffffffffffffffffff"
_OTHER_T = "00000000000000000000000000000001"


class _VisionStore:
    def __init__(self, calls, names, list_error=None, drop_result=True, legacy_exists=True, legacy_delete_error=None):
        self.calls, self.names, self.list_error, self.drop_result = calls, names, list_error, drop_result
        # Invariant 318 (C3-F5, F7/S1): True / False / an exception for the legacy collection's strict probe.
        self.legacy_exists, self.legacy_delete_error = legacy_exists, legacy_delete_error

    def list_collection_names(self):
        if self.list_error:
            raise self.list_error
        return list(self.names)

    def delete_idx(self, name, kb):
        assert kb != "", "vision collections are dropped through drop_vision_collection (sol r1 F-A)"
        self.calls.append("drop_index")

    def drop_vision_collection(self, name):
        self.calls.append(("drop", name))
        return self.drop_result

    def index_exist(self, name, kb):
        raise AssertionError("invariant 318: the legacy collection is probed with index_exist_strict")

    def index_exist_strict(self, name, kb):
        if isinstance(self.legacy_exists, Exception):
            raise self.legacy_exists
        return self.legacy_exists

    def delete(self, condition, name, kb):
        if self.legacy_delete_error:
            raise self.legacy_delete_error
        self.calls.append(("legacy_delete", name, condition["kb_id"]))


def _vision_delete(monkeypatch, row_state="deleted", **store_kwargs):
    module, _f2d, cleanup = _load_delete_datasets_module(
        monkeypatch, f2d_rows=[], file_filter_delete=MagicMock(return_value=0), row_state=row_state, kb_id=_KB, tenant_id=_T
    )
    names = [
        f"ragflow_{_T}_{_KB}_vision", f"ragflow_{_T}_{_KB}_g1_vision", f"ragflow_{_T}_{_KB}_g7_vision",
        f"ragflow_{_T}_{_OTHER_KB}_g1_vision", f"ragflow_{_OTHER_T}_{_KB}_g2_vision", f"ragflow_{_T}_vision", f"ragflow_{_T}",
    ]
    store = _VisionStore(cleanup.calls, names, **store_kwargs)
    monkeypatch.setattr(module.settings, "docStoreConn", store, raising=False)
    monkeypatch.setattr(module.settings, "DOC_ENGINE_QDRANT", True, raising=False)
    result = asyncio.run(module.delete_datasets(_T, ids=[_KB]))
    return result, cleanup.calls


def test_rc267_every_generation_is_dropped_after_the_row_delete(monkeypatch):
    (ok, _result), calls = _vision_delete(monkeypatch)
    assert ok is True
    drops = [c[1] for c in calls if isinstance(c, tuple) and c[0] == "drop"]
    assert drops == sorted([f"ragflow_{_T}_{_KB}_g1_vision", f"ragflow_{_T}_{_KB}_g7_vision", f"ragflow_{_T}_{_KB}_vision"])
    first_vision = min(i for i, c in enumerate(calls) if isinstance(c, tuple))
    assert calls.index("delete_dataset") < first_vision
    assert ("legacy_delete", f"ragflow_{_T}_vision", _KB) in calls


@pytest.mark.parametrize("row_state", ["changed", "missing"])
def test_rc267_a_refused_row_delete_drops_no_vision_collection(monkeypatch, row_state):
    (ok, _message), calls = _vision_delete(monkeypatch, row_state=row_state)
    assert ok is False
    assert not any(isinstance(c, tuple) for c in calls)


def test_rc267_a_failed_listing_is_reported_and_drops_nothing(monkeypatch):
    (ok, result), calls = _vision_delete(monkeypatch, list_error=RuntimeError("qdrant down"))
    assert ok is True and result["success_count"] == 1
    assert any("could not be listed" in e for e in result["errors"])
    assert not any(isinstance(c, tuple) and c[0] == "drop" for c in calls)


@pytest.mark.parametrize("drop_result", [False, None], ids=["false", "unconfirmed"])
def test_rc267_a_failed_drop_is_reported(monkeypatch, drop_result):
    (ok, result), _calls = _vision_delete(monkeypatch, drop_result=drop_result)
    assert ok is True and len([e for e in result["errors"] if "was not dropped" in e]) == 3


def _legacy_errors(result):
    return [e for e in result.get("errors", []) if "shared collection" in e]


def test_inv318_s1_absent_legacy_collection_is_skipped_without_error(monkeypatch):
    (ok, result), calls = _vision_delete(monkeypatch, legacy_exists=False)
    assert ok is True and _legacy_errors(result) == []
    assert not any(isinstance(c, tuple) and c[0] == "legacy_delete" for c in calls)


@pytest.mark.parametrize(
    "store_kwargs",
    [{"legacy_exists": RuntimeError("probe down")}, {"legacy_delete_error": RuntimeError("delete down")}],
    ids=["probe-raises", "delete-raises"],
)
def test_inv318_s1_a_failed_legacy_removal_is_reported(monkeypatch, store_kwargs):
    (ok, result), calls = _vision_delete(monkeypatch, **store_kwargs)
    assert ok is True and result["success_count"] == 1
    errors = _legacy_errors(result)
    assert len(errors) == 1 and "down" in errors[0]
    assert "sweep" not in errors[0], "the legacy collection is never dropped, so no sweep is promised"
    assert not any(isinstance(c, tuple) and c[0] == "legacy_delete" for c in calls)
