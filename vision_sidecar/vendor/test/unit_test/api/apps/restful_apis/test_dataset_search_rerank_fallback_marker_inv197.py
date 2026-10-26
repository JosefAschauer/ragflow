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
"""Invariant 197 (RC-21, retrieval half; operator decision D-C1): the web UI's retrieval
test, ``POST /datasets/search`` and ``POST /datasets/<id>/search``, answers a top-level
``"rerank_fallback": true`` beside ``code``/``data`` when the reranker failed during the
service call; absent otherwise; never inside ``data``; never on an error. The service
stand-in reranks through the real post-fusion helper, as ``search_datasets`` does."""

import asyncio
import importlib.util
import sys
from pathlib import Path
from types import ModuleType, SimpleNamespace
from unittest import mock

import pytest

import common.settings  # noqa: F401  (resolves the settings/redis import cycle first)
import rag.nlp.search as real_search  # the real module, imported before the loader installs its stubs

REPO_ROOT = Path(__file__).resolve().parents[5]


class StubReranker:
    def __init__(self, fail):
        self.fail = fail
        self.model_name = "stub-reranker"

    def supports_multimodal(self):
        return True

    def image_refusal(self, image):
        return None

    def score_multimodal(self, query, payloads):
        if self.fail:
            raise RuntimeError("stub /score failure")
        return [0.5 for _ in payloads], 3


def _stub(monkeypatch, name, **attrs):
    mod = ModuleType(name)
    for key, value in attrs.items():
        setattr(mod, key, value)
    monkeypatch.setitem(sys.modules, name, mod)
    return mod


def _load_dataset_api(monkeypatch, *, fail, service_ok=True):
    """Load dataset_api.py with the minimum stubs; the service reranks through the real helper."""

    async def search_datasets(_tenant_id, _req):
        cands = [
            {"name": "A", "score": 0.9, "ranked_chunk": {"chunk_id": "A", "content_with_weight": "alpha"}},
            {"name": "B", "score": 0.8, "ranked_chunk": {"chunk_id": "B", "content_with_weight": "beta"}},
        ]
        dealer = object.__new__(real_search.Dealer)
        with mock.patch.object(real_search.settings, "STORAGE_IMPL", SimpleNamespace(get=lambda **kw: None), create=True):
            await dealer._rerank_candidates_post_fusion(cands, "q", StubReranker(fail=fail))
        if not service_ok:
            return False, "service failure"
        return True, {"total": 1, "chunks": [{"id": "c1", "content_with_weight": "alpha"}], "labels": ["lbl"]}

    async def validate_and_parse_json_request(_request, _model):
        return {"dataset_ids": ["kb-1"], "question": "q"}, None

    _stub(monkeypatch, "quart", make_response=lambda *a, **k: None, request=SimpleNamespace())
    _stub(monkeypatch, "api.apps", current_user=SimpleNamespace(id="user-1"), login_required=lambda func: func, __path__=[])
    _stub(monkeypatch, "api.apps.services", dataset_api_service=SimpleNamespace(search_datasets=search_datasets), __path__=[])
    _stub(
        monkeypatch,
        "api.utils.api_utils",
        add_tenant_id_to_kwargs=lambda func: func,
        get_error_argument_result=lambda message="": {"code": 101, "message": message},
        get_error_data_result=lambda message="": {"code": 102, "message": message},
        get_json_result=lambda code=0, message="", data=None: {"code": code, "message": message, "data": data},
        get_result=lambda code=0, message="", data=None, total=None: {"code": code, "data": data},
    )
    _stub(
        monkeypatch,
        "api.utils.validation_utils",
        CreateDatasetReq=object,
        DeleteDatasetReq=object,
        ListDatasetReq=object,
        SearchDatasetReq=object,
        SearchDatasetsReq=object,
        UpdateDatasetReq=object,
        validate_and_parse_json_request=validate_and_parse_json_request,
        validate_and_parse_request_args=lambda *a, **k: (None, None),
    )
    module_path = REPO_ROOT / "api" / "apps" / "restful_apis" / "dataset_api.py"
    spec = importlib.util.spec_from_file_location("test_dataset_api_marker_module", module_path)
    module = importlib.util.module_from_spec(spec)
    module.manager = SimpleNamespace(route=lambda *_a, **_k: (lambda func: func))
    monkeypatch.setitem(sys.modules, "test_dataset_api_marker_module", module)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize("route", ["search_datasets", "search"])
def test_a_failed_rerank_marks_the_dataset_search_envelope(monkeypatch, route):
    module = _load_dataset_api(monkeypatch, fail=True)
    args = {"tenant_id": "tenant-1"} if route == "search_datasets" else {"tenant_id": "tenant-1", "dataset_id": "kb-1"}
    res = asyncio.run(getattr(module, route)(**args))
    assert res["code"] == 0, res
    assert res["rerank_fallback"] is True, res
    assert "rerank_fallback" not in res["data"], res
    assert res["data"]["chunks"][0]["id"] == "c1", res


@pytest.mark.parametrize("route", ["search_datasets", "search"])
def test_a_healthy_rerank_leaves_the_dataset_search_envelope_unmarked(monkeypatch, route):
    module = _load_dataset_api(monkeypatch, fail=False)
    args = {"tenant_id": "tenant-1"} if route == "search_datasets" else {"tenant_id": "tenant-1", "dataset_id": "kb-1"}
    res = asyncio.run(getattr(module, route)(**args))
    assert res["code"] == 0, res
    assert "rerank_fallback" not in res, res


def test_a_service_failure_after_a_fallback_is_not_marked(monkeypatch):
    module = _load_dataset_api(monkeypatch, fail=True, service_ok=False)
    res = asyncio.run(module.search_datasets(tenant_id="tenant-1"))
    assert res["code"] == 102, res
    assert "rerank_fallback" not in res, res
    assert real_search.rerank_fallback_records.get() is None
