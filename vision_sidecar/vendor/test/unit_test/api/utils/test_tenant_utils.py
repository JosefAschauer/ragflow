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

import sys
import types
import warnings
from types import SimpleNamespace

warnings.filterwarnings(
    "ignore",
    message="pkg_resources is deprecated as an API.*",
    category=UserWarning,
)


def _install_cv2_stub_if_unavailable():
    try:
        import cv2  # noqa: F401
        return
    except Exception:
        pass

    stub = types.ModuleType("cv2")
    stub.__getattr__ = lambda _name: 0
    sys.modules["cv2"] = stub


def _stub_heavy_deps_if_broken():
    try:
        from pyobvector import ARRAY  # noqa: F401
        return
    except Exception:
        pass

    stub_modules = [
        "rag.utils.ob_conn",
        "rag.utils.es_conn",
        "rag.utils.infinity_conn",
        "common.doc_store",
        "common.doc_store.es_conn_base",
        "common.doc_store.infinity_conn_base",
        "common.doc_store.ob_conn_base",
        "common.settings",
    ]
    for mod_name in stub_modules:
        if mod_name in sys.modules:
            continue
        stub = types.ModuleType(mod_name)
        if mod_name == "common.settings":
            stub.REDIS = {"db": 0}
            stub.DATABASE = {
                "name": "ragflow_test",
                "host": "127.0.0.1",
                "port": 3306,
                "user": "root",
                "password": "",
            }
            stub.DATABASE_TYPE = "mysql"
            stub.DOC_ENGINE = "elasticsearch"
            stub.SVR_QUEUE_NAME = "rag_flow_svr_queue"
            stub.SECRET_KEY = "test"
            stub.TOKEN_EXPIRE_IN = 3600
            stub.CLIENT_AUTHENTICATION = False
            stub.HTTP_APP_KEY = ""
        sys.modules[mod_name] = stub


def _stub_missing_modules():
    def _stub_attr(attr):
        # Dunders must stay absent: torch's import reads `__file__` of every loaded module, and a
        # stub answering it with a class made `import torch` fail, so torch itself got stubbed.
        if attr.startswith("__"):
            raise AttributeError(attr)
        return type(attr, (), {"__init__": lambda self, *args, **kwargs: None})

    def _make_pkg_stub(name):
        stub = types.ModuleType(name)
        stub.__path__ = []
        stub.__getattr__ = _stub_attr
        return stub

    for prefix in ["colpali_engine", "peft", "torch", "torchvision", "transformers"]:
        try:
            __import__(prefix)
            continue
        except Exception:
            pass
        for mod_name in [
            prefix,
            f"{prefix}.models",
            f"{prefix}.utils",
            f"{prefix}.config",
            f"{prefix}.nn",
            f"{prefix}.nn.functional",
            f"{prefix}.cuda",
            f"{prefix}.transforms",
            f"{prefix}.auto",
        ]:
            if mod_name not in sys.modules:
                sys.modules[mod_name] = _make_pkg_stub(mod_name)


_install_cv2_stub_if_unavailable()
_stub_heavy_deps_if_broken()
_stub_missing_modules()

from api.utils.tenant_utils import ensure_tenant_model_id_for_params

import pytest  # noqa: E402


@pytest.fixture(autouse=True)
def _isolate_llm_type_lookup(monkeypatch):
    """RC-166: these fake chat model names are in no model table (no `llm` or `tenant_llm` row), as the database
    answered for them, so `llm_id2llm_type` resolves from the factory registry alone."""
    from api.db.services.llm_service import LLMService
    from api.db.services.tenant_llm_service import TenantLLMService

    monkeypatch.setattr(LLMService, "query", classmethod(lambda cls, *_a, **_kw: []))
    monkeypatch.setattr(TenantLLMService, "query", classmethod(lambda cls, *_a, **_kw: []))


def test_ensure_tenant_model_id_for_params_recurses_into_nested_model_fields(monkeypatch):
    calls = []

    def fake_get_api_key(_tenant_id, model_name, _model_type=None):
        calls.append((model_name, _model_type))
        mapping = {
            "qwen-chat@OpenAI": 11,
            "vidore/colqwen2.5-v0.2@HuggingFace": 22,
            "athrael-soju/colqwen3.5-rerank@HuggingFace": 33,
        }
        model_id = mapping.get(model_name)
        return None if model_id is None else SimpleNamespace(id=model_id)

    monkeypatch.setattr(
        "api.utils.tenant_utils.TenantLLMService.get_api_key",
        fake_get_api_key,
    )
    monkeypatch.setattr("api.utils.tenant_utils.TenantModelService.get_by_id", lambda _id: (False, None))

    payload = {
        "llm_id": "qwen-chat@OpenAI",
        "parser_config": {
            "enable_vision_rag": True,
            "vision_retrieval_id": "vidore/colqwen2.5-v0.2@HuggingFace",
        },
        "llm_setting": {
            "vision_rerank_id": "athrael-soju/colqwen3.5-rerank@HuggingFace",
        },
    }

    result = ensure_tenant_model_id_for_params("tenant-1", payload)

    assert result["tenant_llm_id"] == 11
    assert result["parser_config"]["tenant_vision_retrieval_id"] == 22
    assert result["llm_setting"]["tenant_vision_rerank_id"] == 33
    assert calls == [
        ("qwen-chat@OpenAI", "chat"),
        ("vidore/colqwen2.5-v0.2@HuggingFace", "vision_retrieval"),
        ("athrael-soju/colqwen3.5-rerank@HuggingFace", "vision_rerank"),
    ]


def test_a_raw_tenant_model_id_is_its_own_tenant_id_not_the_zero_sentinel(monkeypatch):
    """rf-chat creates a personal dataset with the base dataset's `embedding_model`, which the REST API
    returns as a raw tenant_model id. The legacy name lookup cannot see it and stored tenant_embd_id=0,
    which then failed embedding resolution and made the same model look like two to the dataset check."""
    tenant_model_id = "2c388462a7a111f19b903bcfa63b3c9b"
    legacy_calls = []
    monkeypatch.setattr(
        "api.utils.tenant_utils.TenantModelService.get_by_id",
        lambda model_id: (model_id == tenant_model_id, None),
    )
    monkeypatch.setattr(
        "api.utils.tenant_utils.TenantLLMService.get_api_key",
        lambda _tenant_id, model_name, _model_type=None: legacy_calls.append(model_name),
    )

    result = ensure_tenant_model_id_for_params("tenant-1", {"embd_id": tenant_model_id, "llm_id": "unknown@Nowhere"})

    assert result["tenant_embd_id"] == tenant_model_id
    assert set(legacy_calls) == {"unknown@Nowhere"}  # only the name form reaches the legacy lookup
    assert result["tenant_llm_id"] == 0  # an unresolvable NAME keeps the documented non-strict fallback
