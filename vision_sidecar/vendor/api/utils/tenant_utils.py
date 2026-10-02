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
from common.constants import LLMType
from common.exceptions import ArgumentException
from api.db.services.tenant_llm_service import TenantLLMService
from api.db.services.tenant_model_service import TenantModelService

_KEY_TO_MODEL_TYPE = {
    "llm_id": LLMType.CHAT,
    "embd_id": LLMType.EMBEDDING,
    "asr_id": LLMType.SPEECH2TEXT,
    "img2txt_id": LLMType.IMAGE2TEXT,
    "vision_retrieval_id": LLMType.VISION_RETRIEVAL,
    "rerank_id": LLMType.RERANK,
    "vision_rerank_id": LLMType.VISION_RERANK,
    "tts_id": LLMType.TTS,
}

def ensure_tenant_model_id_for_params(tenant_id: str, param_dict: dict, *, strict: bool = False) -> dict:
    for key, model_type in _KEY_TO_MODEL_TYPE.items():
        if param_dict.get(key) and not param_dict.get(f"tenant_{key}"):
            # A value that already is a tenant_model id (what the REST API returns for datasets created
            # with one) is its own tenant id — as update_dataset and upstream resolve it. The legacy
            # name lookup below cannot see it and stored the `0` sentinel instead.
            if TenantModelService.get_by_id(str(param_dict[key]))[0]:
                param_dict[f"tenant_{key}"] = str(param_dict[key])
                continue
            resolved_type = model_type
            if key == "llm_id":
                llm_type_str = TenantLLMService.llm_id2llm_type(param_dict[key])
                if llm_type_str == LLMType.IMAGE2TEXT.value:
                    resolved_type = LLMType.IMAGE2TEXT
            tenant_model = TenantLLMService.get_api_key(tenant_id, param_dict[key], resolved_type)
            if not tenant_model and resolved_type == LLMType.CHAT:
                tenant_model = TenantLLMService.get_api_key(tenant_id, param_dict[key])
            if tenant_model:
                param_dict.update({f"tenant_{key}": tenant_model.id})
            else:
                if strict:
                    model_type_val = (
                        resolved_type.value if hasattr(resolved_type, "value") else resolved_type
                    )
                    raise ArgumentException(
                        f"Tenant Model with name {param_dict[key]} and type {model_type_val} not found"
                    )
                param_dict.update({f"tenant_{key}": 0})

    for key, value in list(param_dict.items()):
        if isinstance(value, dict):
            param_dict[key] = ensure_tenant_model_id_for_params(tenant_id, value, strict=strict)
        elif isinstance(value, list):
            param_dict[key] = [
                ensure_tenant_model_id_for_params(tenant_id, item, strict=strict)
                if isinstance(item, dict)
                else item
                for item in value
            ]
    return param_dict
