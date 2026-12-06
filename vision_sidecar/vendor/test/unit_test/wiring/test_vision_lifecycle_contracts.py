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
"""Vision lifecycle guards for rebase-fragile document routes."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest


REPO_ROOT = Path(__file__).resolve().parents[3]
DOCUMENT_API = REPO_ROOT / "api" / "apps" / "restful_apis" / "document_api.py"
CHUNK_API = REPO_ROOT / "api" / "apps" / "restful_apis" / "chunk_api.py"
AGENT_API = REPO_ROOT / "api" / "apps" / "restful_apis" / "agent_api.py"
CANVAS_APP = REPO_ROOT / "api" / "apps" / "canvas_app.py"
DOCUMENT_API_SERVICE = REPO_ROOT / "api" / "apps" / "services" / "document_api_service.py"
DOCUMENT_SERVICE = REPO_ROOT / "api" / "db" / "services" / "document_service.py"
PIPELINE_OPERATION_LOG_SERVICE = REPO_ROOT / "api" / "db" / "services" / "pipeline_operation_log_service.py"
INIT_DATA = REPO_ROOT / "api" / "db" / "init_data.py"


def _call_name(node: ast.AST) -> str:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        prefix = _call_name(node.value)
        return f"{prefix}.{node.attr}" if prefix else node.attr
    return ""


def _has_doc_id_condition(call: ast.Call) -> bool:
    if not call.args:
        return False
    first_arg = call.args[0]
    if not isinstance(first_arg, ast.Dict):
        return False
    return any(isinstance(key, ast.Constant) and key.value == "doc_id" for key in first_arg.keys)


def _functions_by_name(path: Path) -> dict[str, ast.FunctionDef | ast.AsyncFunctionDef]:
    tree = ast.parse(path.read_text(), filename=str(path))
    return {
        node.name: node
        for node in ast.walk(tree)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
    }


def _has_raise_on_error_vision_delete(function: ast.FunctionDef | ast.AsyncFunctionDef) -> bool:
    return any(
        keyword.arg == "raise_on_error" and isinstance(keyword.value, ast.Constant) and keyword.value.value is True
        for node in ast.walk(function)
        if isinstance(node, ast.Call) and _call_name(node.func) == "DocumentService.delete_vision_points_by_doc_id"
        for keyword in node.keywords
    )


@pytest.mark.p2
def test_document_api_reparse_doc_delete_is_paired_with_vision_sidecar_delete():
    tree = ast.parse(DOCUMENT_API.read_text(), filename=str(DOCUMENT_API))
    functions = {node.name: node for node in ast.walk(tree) if isinstance(node, ast.FunctionDef)}
    helper = functions.get("_delete_document_indexes_for_reparse")

    assert helper is not None
    helper_calls = [
        _call_name(node.func)
        for node in ast.walk(helper)
        if isinstance(node, ast.Call)
    ]
    assert "settings.docStoreConn.delete" in helper_calls
    assert "DocumentService.delete_vision_points_by_doc_id" in helper_calls
    assert _has_raise_on_error_vision_delete(helper)

    raw_doc_store_deletes = [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and _call_name(node.func) == "settings.docStoreConn.delete"
        and _has_doc_id_condition(node)
    ]
    helper_doc_store_deletes = [
        node
        for node in ast.walk(helper)
        if isinstance(node, ast.Call) and _call_name(node.func) == "settings.docStoreConn.delete"
    ]
    assert raw_doc_store_deletes == helper_doc_store_deletes

    reparse_helper_calls = [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.Call) and _call_name(node.func) == "_delete_document_indexes_for_reparse"
    ]
    assert len(reparse_helper_calls) >= 2


@pytest.mark.p2
def test_chunk_reparse_and_cancel_delete_text_and_vision_sidecars_together():
    functions = _functions_by_name(CHUNK_API)
    helper = functions.get("_delete_document_indexes_for_reparse")
    parse = functions.get("parse")
    stop_parsing = functions.get("stop_parsing")

    assert helper is not None
    assert parse is not None
    assert stop_parsing is not None

    helper_calls = [
        _call_name(node.func)
        for node in ast.walk(helper)
        if isinstance(node, ast.Call)
    ]
    assert "settings.docStoreConn.delete" in helper_calls
    assert "DocumentService.delete_vision_points_by_doc_id" in helper_calls
    assert _has_raise_on_error_vision_delete(helper)

    for route_func in (parse, stop_parsing):
        route_calls = [
            _call_name(node.func)
            for node in ast.walk(route_func)
            if isinstance(node, ast.Call)
        ]
        assert "_delete_document_indexes_for_reparse" in route_calls


@pytest.mark.p2
def test_agent_rerun_deletes_vision_sidecars_with_text_chunks():
    functions = _functions_by_name(AGENT_API)
    rerun_agent = functions.get("rerun_agent")

    assert rerun_agent is not None
    calls = [
        _call_name(node.func)
        for node in ast.walk(rerun_agent)
        if isinstance(node, ast.Call)
    ]
    assert "settings.docStoreConn.delete" in calls
    assert "DocumentService.delete_vision_points_by_doc_id" in calls
    assert _has_raise_on_error_vision_delete(rerun_agent)


@pytest.mark.p2
def test_canvas_and_agent_rerun_barriers_have_run_state_and_authorization_before_deletes():
    get_documents_info = _functions_by_name(PIPELINE_OPERATION_LOG_SERVICE).get(
        "get_documents_info"
    )
    assert get_documents_info is not None
    assert "Document.run" in ast.unparse(get_documents_info)

    for path, function_name in ((CANVAS_APP, "rerun"), (AGENT_API, "rerun_agent")):
        function = _functions_by_name(path).get(function_name)
        assert function is not None
        calls = [
            _call_name(node.func)
            for node in ast.walk(function)
            if isinstance(node, ast.Call)
        ]
        assert "DocumentService.accessible" in calls
        assert "settings.docStoreConn.delete" in calls
        assert calls.index("DocumentService.accessible") < calls.index(
            "settings.docStoreConn.delete"
        )
        body = ast.unparse(function)
        assert "TaskStatus.RUNNING.value" in body
        assert "TaskStatus.SCHEDULE.value" in body


@pytest.mark.p2
def test_canvas_completion_accepts_structured_events_without_reusing_prior_state():
    function = _functions_by_name(CANVAS_APP).get("exp_agent_completion")
    assert function is not None
    body = ast.unparse(function)
    assert "else:\n                ans = answer" in body


@pytest.mark.p2
@pytest.mark.parametrize(
    ("path", "function_name"),
    [
        (CANVAS_APP, "rerun"),
        (DOCUMENT_API_SERVICE, "reset_document_for_reparse"),
    ],
)
def test_reparse_and_rerun_paths_fail_loud_on_vision_sidecar_cleanup_failure(path, function_name):
    functions = _functions_by_name(path)
    function = functions.get(function_name)

    assert function is not None
    calls = [
        _call_name(node.func)
        for node in ast.walk(function)
        if isinstance(node, ast.Call)
    ]
    assert "settings.docStoreConn.delete" in calls
    assert "DocumentService.delete_vision_points_by_doc_id" in calls
    assert _has_raise_on_error_vision_delete(function)


@pytest.mark.p2
def test_init_web_data_runs_tenant_model_id_backfill():
    functions = _functions_by_name(INIT_DATA)
    init_web_data = functions.get("init_web_data")

    assert init_web_data is not None
    calls = [
        _call_name(node.func)
        for node in ast.walk(init_web_data)
        if isinstance(node, ast.Call)
    ]
    assert "fix_empty_tenant_model_id" in calls


@pytest.mark.p2
def test_rest_chunk_routes_preserve_tenant_embedding_id_fallback():
    functions = _functions_by_name(CHUNK_API)
    doc_helper = functions.get("_resolve_document_embedding_model_config")
    kb_helper = functions.get("_resolve_kb_embedding_model_config")

    assert doc_helper is not None
    assert kb_helper is not None

    for helper in (doc_helper, kb_helper):
        if_tests = [
            ast.unparse(node.test)
            for node in ast.walk(helper)
            if isinstance(node, ast.If)
        ]
        calls = [
            _call_name(node.func)
            for node in ast.walk(helper)
            if isinstance(node, ast.Call)
        ]
        assert any("tenant_embd_id" in test for test in if_tests)
        assert "get_model_config_by_id" in calls
        assert "get_model_config_from_provider_instance" in calls

    for function_name in ("add_chunk", "update_chunk", "retrieval_test"):
        function = functions.get(function_name)
        assert function is not None
        calls = [
            _call_name(node.func)
            for node in ast.walk(function)
            if isinstance(node, ast.Call)
        ]
        assert (
            "_resolve_document_embedding_model_config" in calls
            or "_resolve_kb_embedding_model_config" in calls
        )


@pytest.mark.p2
def test_document_delete_lifecycle_removes_text_metadata_vision_and_minio_assets():
    tree = ast.parse(DOCUMENT_SERVICE.read_text(), filename=str(DOCUMENT_SERVICE))
    functions = {node.name: node for node in ast.walk(tree) if isinstance(node, ast.FunctionDef)}
    remove_document = functions.get("remove_document")
    purge_document = functions.get("_purge_document_chunks")
    delete_chunk_images = functions.get("delete_chunk_images")

    assert remove_document is not None
    assert purge_document is not None
    assert delete_chunk_images is not None

    remove_calls = [
        _call_name(node.func)
        for node in ast.walk(remove_document)
        if isinstance(node, ast.Call)
    ]
    assert "cls.delete_document_and_update_kb_counts" in remove_calls
    assert "cancel_all_task_of" in remove_calls
    assert "TaskService.query" in remove_calls
    assert "cls._purge_document_chunks" in remove_calls

    purge_calls = [
        _call_name(node.func)
        for node in ast.walk(purge_document)
        if isinstance(node, ast.Call)
    ]
    assert "TaskService.filter_delete" in purge_calls
    assert "cls.delete_chunk_images" in purge_calls
    assert "settings.docStoreConn.delete" in purge_calls
    assert "cls.delete_vision_points_by_doc_id" in purge_calls
    assert "DocMetadataService.delete_document_metadata" in purge_calls

    chunk_image_calls = [
        _call_name(node.func)
        for node in ast.walk(delete_chunk_images)
        if isinstance(node, ast.Call)
    ]
    # Invariant 318 (C3-F5, F25/F26): every image scan (text and vision, one loop) is guarded by the raising probe only.
    assert chunk_image_calls.count("settings.docStoreConn.index_exist_strict") == 1
    assert "settings.docStoreConn.index_exist" not in chunk_image_calls
    assert "settings.docStoreConn.search" in chunk_image_calls
    # RC-267: the vision collections (the caller's generation plus legacy) come from the shared carrier.
    names_calls = [
        node for node in ast.walk(delete_chunk_images)
        if isinstance(node, ast.Call) and _call_name(node.func) == "cls._vision_collection_names"
    ]
    assert len(names_calls) == 1
    assert [kw.arg for kw in names_calls[0].keywords] == ["generation"]
    assert "cls._delete_image_objects" in chunk_image_calls
