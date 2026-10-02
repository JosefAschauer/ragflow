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
"""Regression guard for the v0.27.1 rebase drop of the vision-retrieval env
bootstrap. Its OCR siblings were migrated into joint_services; this one was
stranded (uncalled) in legacy TenantLLMService. See vision_rag_phase1_audit.md
and rebase invariant 112.

The config mirrors settings._resolve_per_model_config output, which composes the
model as "<name>@<factory>" — the bootstrap MUST strip that suffix so the
persisted model name and canonical ref match KB references, and MUST use a
dedicated instance (never a shared "default" whose credentials may belong to
another model)."""

import json
from types import SimpleNamespace

from common.constants import ModelTypeBinary
from api.db.joint_services import tenant_model_service as module

# realistic: settings appends "@<factory>" to the bare model name
CFG = {"factory": "HuggingFace", "model": "jinaai/jina-embeddings-v4@HuggingFace",
       "api_key": "sk-x", "base_url": "http://vllm-jinaai:8000"}


def _wire(monkeypatch, cfg, existing_instance=None, existing_model=None):
    monkeypatch.setattr(module.settings, "VISION_RETRIEVAL_CFG", cfg, raising=False)
    provider = SimpleNamespace(id="prov-1", provider_name=cfg.get("factory") if isinstance(cfg, dict) else "")
    calls = {"instance_get_names": [], "instance_create": [], "model_insert": []}
    state = {"instance": existing_instance}
    inst = SimpleNamespace(id="inst-1", instance_name="vision-retrieval-from-env")

    monkeypatch.setattr(module.TenantModelProviderService, "get_by_tenant_id_and_provider_name",
                        lambda tenant_id, provider_name: provider)

    def _get_inst(provider_id, instance_name):
        calls["instance_get_names"].append(instance_name)
        return state["instance"]

    def _create_inst(provider_id, instance_name, api_key, extra):
        calls["instance_create"].append(dict(instance_name=instance_name, api_key=api_key, extra=extra))
        state["instance"] = inst

    monkeypatch.setattr(module.TenantModelInstanceService, "get_by_provider_id_and_instance_name", _get_inst)
    monkeypatch.setattr(module.TenantModelInstanceService, "create_instance", _create_inst)
    monkeypatch.setattr(module.TenantModelService, "get_by_provider_id_and_instance_id_and_model_type_and_model_name",
                        lambda *a, **k: existing_model)
    monkeypatch.setattr(module.TenantModelService, "insert", lambda **k: calls["model_insert"].append(k))
    return calls


def test_strips_factory_suffix_and_uses_dedicated_instance(monkeypatch):
    calls = _wire(monkeypatch, CFG)
    ref = module.ensure_vision_retrieval_from_env("tenant-1")

    # suffix stripped: model name and canonical ref must NOT carry "@HuggingFace" twice
    assert ref == "jinaai/jina-embeddings-v4@vision-retrieval-from-env@HuggingFace"
    assert calls["model_insert"][0]["model_name"] == "jinaai/jina-embeddings-v4"
    assert calls["model_insert"][0]["model_type"] == ModelTypeBinary.VISION_RETRIEVAL.value
    # dedicated instance, never the shared "default" (get is called before + after create)
    assert set(calls["instance_get_names"]) == {"vision-retrieval-from-env"}
    assert calls["instance_create"][0]["instance_name"] == "vision-retrieval-from-env"
    # base_url lives in extra (resolver reads api_base from there)
    assert json.loads(calls["instance_create"][0]["extra"])["base_url"] == "http://vllm-jinaai:8000"
    assert calls["instance_create"][0]["api_key"] == "sk-x"


def test_idempotent_when_instance_and_model_exist(monkeypatch):
    inst = SimpleNamespace(id="inst-1", instance_name="vision-retrieval-from-env")
    model = SimpleNamespace(id="model-1", model_name="jinaai/jina-embeddings-v4")
    calls = _wire(monkeypatch, CFG, existing_instance=inst, existing_model=model)
    ref = module.ensure_vision_retrieval_from_env("tenant-1")

    assert ref == "jinaai/jina-embeddings-v4@vision-retrieval-from-env@HuggingFace"
    assert calls["instance_create"] == []   # not recreated
    assert calls["model_insert"] == []       # not recreated


def test_preserves_revision_and_strips_only_factory_suffix(monkeypatch):
    # revision-pinned name: only the trailing "@HuggingFace" must be stripped
    cfg = {"factory": "HuggingFace", "model": "jinaai/jina-embeddings-v4@rev123@HuggingFace",
           "api_key": "sk-x", "base_url": "http://vllm-jinaai:8000"}
    calls = _wire(monkeypatch, cfg)
    ref = module.ensure_vision_retrieval_from_env("tenant-1")

    assert calls["model_insert"][0]["model_name"] == "jinaai/jina-embeddings-v4@rev123"
    assert ref == "jinaai/jina-embeddings-v4@rev123@vision-retrieval-from-env@HuggingFace"


def test_returns_none_when_cfg_incomplete(monkeypatch):
    _wire(monkeypatch, {"factory": "HuggingFace"})  # no model
    assert module.ensure_vision_retrieval_from_env("tenant-1") is None
    _wire(monkeypatch, "")  # unset (settings default is empty string)
    assert module.ensure_vision_retrieval_from_env("tenant-1") is None
