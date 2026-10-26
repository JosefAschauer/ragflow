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

import warnings
from types import SimpleNamespace

import pytest

warnings.filterwarnings(
    "ignore",
    message="pkg_resources is deprecated as an API.*",
    category=UserWarning,
)

from api.db.services import llm_service
from api.db.services import tenant_llm_service
from common import settings
from common.constants import LLMType


def _cfg(factory="", api_key="", base_url=""):
    return {
        "factory": factory,
        "api_key": api_key,
        "base_url": base_url,
    }


def test_resolve_llm_setting_uses_defaults_for_missing_or_disabled_values():
    # Invariant 195: only temperature and top_p have defaults; an unset or switched-off penalty is omitted.
    assert llm_service.resolve_llm_setting(None) == llm_service.LLM_SETTING_DEFAULTS
    assert llm_service.resolve_llm_setting(
        {
            "temperature": 0.9,
            "temperature_enabled": False,
            "top_p": 0.8,
            "top_p_enabled": True,
        }
    ) == {
        "temperature": 0.1,
        "top_p": 0.8,
    }


def test_resolve_llm_setting_strips_flags_and_preserves_extra_keys():
    resolved = llm_service.resolve_llm_setting(
        {
            "temperature_enabled": True,
            "temperature": 0.6,
            "custom_generation_option": "keep-me",
        }
    )

    assert resolved["temperature"] == 0.6
    assert resolved["custom_generation_option"] == "keep-me"
    assert not any(key.endswith("_enabled") for key in resolved)


@pytest.mark.p2
@pytest.mark.parametrize(
    ("model_type", "registry_name"),
    [
        (LLMType.EMBEDDING.value, "EmbeddingModel"),
        (LLMType.RERANK.value, "RerankModel"),
        (LLMType.SPEECH2TEXT.value, "Seq2txtModel"),
        (LLMType.ASR.value, "Seq2txtModel"),
        (LLMType.TTS.value, "TTSModel"),
        (LLMType.OCR.value, "OcrModel"),
    ],
)
def test_model_instance_supports_string_model_types_for_non_chat_branches(monkeypatch, model_type, registry_name):
    calls = []

    class _StubModel:
        def __init__(self, key=None, model_name=None, base_url="", lang=None, **kwargs):
            calls.append(
                {
                    "key": key,
                    "model_name": model_name,
                    "base_url": base_url,
                    "lang": lang,
                    "kwargs": kwargs,
                }
            )

    monkeypatch.setattr(tenant_llm_service, registry_name, {"FactoryX": _StubModel})

    model = tenant_llm_service.TenantLLMService.model_instance.__wrapped__(
        tenant_llm_service.TenantLLMService,
        {
            "llm_factory": "FactoryX",
            "model_type": model_type,
            "llm_name": "logical-name",
            "runtime_model_name": "runtime-name",
            "api_key": "secret",
            "api_base": "http://runtime",
            "profile": "jina_v4_retrieval",
        },
    )

    assert model is not None
    assert calls[0]["model_name"] == "runtime-name"
    assert calls[0]["base_url"] == "http://runtime"


@pytest.mark.parametrize("model_type", [LLMType.IMAGE2TEXT.value, LLMType.VISION.value, LLMType.VISION])
def test_legacy_and_canonical_vision_roles_use_same_adapter(monkeypatch, model_type):
    from unittest.mock import Mock

    constructor = Mock()
    monkeypatch.setattr(tenant_llm_service, "CvModel", {"FactoryX": constructor})
    config = {
        "llm_factory": "FactoryX", "model_type": model_type,
        "llm_name": "logical-name", "runtime_model_name": "runtime-name",
        "api_key": "test-key", "api_base": "http://runtime",
    }
    model = tenant_llm_service.TenantLLMService.model_instance.__wrapped__(
        tenant_llm_service.TenantLLMService, config, lang="German",
    )
    assert model is constructor.return_value
    constructor.assert_called_once_with(
        "test-key", "runtime-name", "German", base_url="http://runtime", provider="FactoryX",
    )


@pytest.mark.p2
def test_increase_usage_returns_zero_for_vision_type_without_model_name(monkeypatch):
    monkeypatch.setattr(
        tenant_llm_service.TenantService,
        "get_by_id",
        lambda tenant_id: (True, SimpleNamespace(
            embd_id="embed@Factory",
            asr_id="asr@Factory",
            img2txt_id="i2t@Factory",
            llm_id="chat@Factory",
            rerank_id="rerank@Factory",
            tts_id="tts@Factory",
        )),
    )

    update_called = False

    class _UpdateStub:
        def where(self, *_args, **_kwargs):
            nonlocal update_called
            update_called = True
            return self

        def execute(self):
            return 1

    monkeypatch.setattr(
        tenant_llm_service.TenantLLMService,
        "model",
        SimpleNamespace(update=lambda **kwargs: _UpdateStub()),
    )

    result = tenant_llm_service.TenantLLMService.increase_usage.__wrapped__(
        tenant_llm_service.TenantLLMService,
        "tenant-1",
        LLMType.VISION_RETRIEVAL,
        12,
        None,
    )

    assert result == 0
    assert update_called is False


@pytest.mark.p2
def test_llm_bundle_exposes_toolkit_pooling_when_runtime_supports_it():
    calls = []

    class _StubRuntime:
        def pool_multivector_toolkit(self, multivector, *, strategy="auto", max_rows=32, model_name=""):
            calls.append(
                {
                    "multivector": multivector,
                    "strategy": strategy,
                    "max_rows": max_rows,
                    "model_name": model_name,
                }
            )
            return ["toolkit"]

    bundle = llm_service.LLMBundle.__new__(llm_service.LLMBundle)
    bundle.mdl = _StubRuntime()

    result = bundle.pool_multivector_toolkit(
        [[1.0, 2.0]],
        strategy="gaussian",
        max_rows=16,
        model_name="model-x",
    )

    assert result == ["toolkit"]
    assert calls == [
        {
            "multivector": [[1.0, 2.0]],
            "strategy": "gaussian",
            "max_rows": 16,
            "model_name": "model-x",
        }
    ]


@pytest.mark.p2
def test_llm_bundle_toolkit_pooling_falls_back_to_row_pooling():
    calls = []

    class _StubRuntime:
        def pool_multivector_rows(self, multivector, max_rows=32):
            calls.append({"multivector": multivector, "max_rows": max_rows})
            return ["rows"]

    bundle = llm_service.LLMBundle.__new__(llm_service.LLMBundle)
    bundle.mdl = _StubRuntime()

    result = bundle.pool_multivector_toolkit([[3.0, 4.0]], max_rows=12)

    assert result == ["rows"]
    assert calls == [{"multivector": [[3.0, 4.0]], "max_rows": 12}]


@pytest.mark.p2
def test_llm_id2llm_type_prefers_factory_scoped_tenant_chat_row_over_unrelated_global_match(monkeypatch):
    monkeypatch.setattr(
        settings,
        "FACTORY_LLM_INFOS",
        [
            {"name": "OpenAI-API-Compatible", "llm": []},
            {
                "name": "AnotherProvider",
                "llm": [
                    {
                        "llm_name": "gemini-2.5-pro___OpenAI-API",
                        "model_type": "image2text",
                    }
                ],
            },
        ],
        raising=False,
    )
    monkeypatch.setattr(
        llm_service.LLMService,
        "query",
        lambda **kwargs: [],
    )
    monkeypatch.setattr(
        tenant_llm_service.TenantLLMService,
        "query",
        lambda **kwargs: (
            [SimpleNamespace(model_type=LLMType.CHAT.value)]
            if kwargs == {
                "llm_name": "gemini-2.5-pro___OpenAI-API",
                "llm_factory": "OpenAI-API-Compatible",
            }
            else []
        ),
    )

    resolved = tenant_llm_service.TenantLLMService.llm_id2llm_type(
        "gemini-2.5-pro___OpenAI-API@OpenAI-API-Compatible"
    )

    assert resolved == LLMType.CHAT.value


@pytest.mark.p2
def test_llm_id2llm_type_keeps_factory_scoped_image2text_for_generic_provider(monkeypatch):
    monkeypatch.setattr(
        settings,
        "FACTORY_LLM_INFOS",
        [
            {"name": "VLLM", "llm": []},
        ],
        raising=False,
    )
    monkeypatch.setattr(
        llm_service.LLMService,
        "query",
        lambda **kwargs: [],
    )
    monkeypatch.setattr(
        tenant_llm_service.TenantLLMService,
        "query",
        lambda **kwargs: (
            [SimpleNamespace(model_type=LLMType.IMAGE2TEXT.value)]
            if kwargs == {
                "llm_name": "openbmb/MiniCPM-V-2_6-int4___VLLM",
                "llm_factory": "VLLM",
            }
            else []
        ),
    )

    resolved = tenant_llm_service.TenantLLMService.llm_id2llm_type(
        "openbmb/MiniCPM-V-2_6-int4___VLLM@VLLM"
    )

    assert resolved == LLMType.IMAGE2TEXT.value
