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
import logging
import os
import enum
import json
from common import settings
from common.misc_utils import get_uuid
from common.constants import (
    ActiveStatusEnum,
    LLMType,
    ModelTypeBinary,
    MINERU_DEFAULT_CONFIG,
    MINERU_ENV_KEYS,
    OPENDATALOADER_DEFAULT_CONFIG,
    OPENDATALOADER_ENV_KEYS,
    PADDLEOCR_DEFAULT_CONFIG,
    PADDLEOCR_ENV_KEYS,
    SOMARK_DEFAULT_CONFIG,
    SOMARK_ENV_KEYS,
)
from api.db.services.llm_service import LLMService
from api.db.services.tenant_llm_service import TenantLLMService, TenantService
from api.db.services.tenant_model_provider_service import TenantModelProviderService
from api.db.services.tenant_model_instance_service import TenantModelInstanceService
from api.db.services.tenant_model_service import TenantModelService
from api.utils.model_utils import calculate_model_type, get_model_type_human

logger = logging.getLogger(__name__)


def _get_legacy_model_config_by_id(
    tenant_model_id: int,
    allowed_tenant_ids: str | list[str] | set[str] | tuple[str, ...] | None = None,
    requester_tenant_id: str | None = None,
) -> dict:
    found, model_config = TenantLLMService.get_by_id(tenant_model_id)
    if not found:
        raise LookupError(f"Tenant Model with id {tenant_model_id} not found")
    if allowed_tenant_ids is not None:
        if isinstance(allowed_tenant_ids, str):
            allowed_tenant_ids = {allowed_tenant_ids}
        else:
            allowed_tenant_ids = {str(tenant_id) for tenant_id in allowed_tenant_ids if tenant_id}
        if str(model_config.tenant_id) not in allowed_tenant_ids:
            logger.warning(
                "Denied tenant model access: tenant_model_id=%s model_tenant_id=%s "
                "allowed_tenant_ids=%s requester_tenant_id=%s",
                tenant_model_id,
                model_config.tenant_id,
                sorted(allowed_tenant_ids),
                requester_tenant_id,
            )
            raise LookupError(f"Tenant Model with id {tenant_model_id} not authorized")
    config_dict = model_config.to_dict()
    api_key, is_tools, api_key_payload = TenantLLMService._decode_api_key_config(config_dict.get("api_key", ""))
    config_dict["api_key"] = api_key
    if api_key_payload is not None:
        config_dict["api_key_payload"] = api_key_payload
    if is_tools is not None:
        config_dict["is_tools"] = is_tools
    config_dict["llm_type"] = config_dict.get("llm_type") or config_dict.get("model_type")
    config_dict["runtime_model_name"] = config_dict.get("runtime_model_name") or config_dict["llm_name"]
    config_dict["profile"] = config_dict.get("profile")
    llm = LLMService.query(llm_name=config_dict["llm_name"])
    if "is_tools" not in config_dict and llm:
        config_dict["is_tools"] = llm[0].is_tools
    return config_dict


def get_model_config_by_type_and_name(tenant_id: str, model_type: str, model_name: str):
    if not model_name:
        raise Exception("Model Name is required")
    model_type_val = model_type.value if hasattr(model_type, "value") else model_type
    model_config = TenantLLMService.get_api_key(tenant_id, model_name, model_type_val)
    if not model_config:
        # model_name in format 'name@factory', split model_name and try again
        pure_model_name, fid = TenantLLMService.split_model_name_and_factory(model_name)
        # OpenAI-API-Compatible/VLLM/etc. models are stored with a mangled
        # '{name}___{factory}' llm_name; get_api_key only applies that suffix when
        # it receives the factory. Keep it qualified for the cross-type retries.
        factory_qualified = f"{pure_model_name}@{fid}" if fid else pure_model_name
        compose_profiles = os.getenv("COMPOSE_PROFILES", "")
        is_tei_builtin_embedding = (
            model_type_val == LLMType.EMBEDDING.value
            and "tei-" in compose_profiles
            and pure_model_name == os.getenv("TEI_MODEL", "")
            and (fid == "Builtin" or fid is None)
        )
        if is_tei_builtin_embedding:
            # configured local embedding model
            embedding_cfg = settings.EMBEDDING_CFG
            config_dict = {
                "llm_factory": "Builtin",
                "api_key": embedding_cfg["api_key"],
                "llm_name": pure_model_name,
                "runtime_model_name": pure_model_name,
                "profile": None,
                "api_base": embedding_cfg["base_url"],
                "model_type": LLMType.EMBEDDING.value,
            }
        elif model_type_val == LLMType.CHAT.value:
            # Retry as CHAT first; then fall back to a multimodal model registered under IMAGE2TEXT.
            model_config = TenantLLMService.get_api_key(tenant_id, factory_qualified, LLMType.CHAT.value)
            if not model_config:
                model_config = TenantLLMService.get_api_key(tenant_id, factory_qualified, LLMType.IMAGE2TEXT.value)
            if not model_config:
                raise LookupError(f"Tenant Model with name {model_name} and type {model_type_val} not found")
            config_dict = model_config.to_dict()
        elif model_type_val == LLMType.IMAGE2TEXT.value:
            model_config = TenantLLMService.get_api_key(tenant_id, factory_qualified, LLMType.IMAGE2TEXT.value)
            if not model_config:
                # Fall back to a chat model only if it has declared IMAGE2TEXT capability (tag check via llm table)
                chat_config = TenantLLMService.get_api_key(tenant_id, factory_qualified, LLMType.CHAT.value)
                logger.debug("IMAGE2TEXT config not found for %s; chat_config found: %s", pure_model_name, chat_config is not None)
                if chat_config:
                    llm_entry = LLMService.query(fid=chat_config.llm_factory, llm_name=chat_config.llm_name)
                    tags = [t.strip() for t in (llm_entry[0].tags or "").split(",")] if llm_entry else []
                    logger.debug("LLM tags for %s/%s: %s", chat_config.llm_factory, chat_config.llm_name, tags)
                    if "IMAGE2TEXT" in tags:
                        logger.debug("Promoting chat config to IMAGE2TEXT for %s", pure_model_name)
                        model_config = chat_config
            if not model_config:
                raise LookupError(f"Tenant Model with name {model_name} and type {model_type_val} not found")
            config_dict = model_config.to_dict()
            config_dict["model_type"] = LLMType.IMAGE2TEXT.value
        else:
            # Use factory_qualified (not pure_model_name) so mangled '{name}___{SUFFIX}'
            # rows resolve here too — consistent with the CHAT/IMAGE2TEXT arms above.
            # This branch serves rerank/vision_retrieval/vision_rerank.
            model_config = TenantLLMService.get_api_key(tenant_id, factory_qualified, model_type_val)
            if not model_config:
                raise LookupError(f"Tenant Model with name {model_name} and type {model_type_val} not found")
            config_dict = model_config.to_dict()
    else:
        # model_name without @factory
        config_dict = model_config.to_dict()
    api_key, is_tools, api_key_payload = TenantLLMService._decode_api_key_config(config_dict.get("api_key", ""))
    config_dict["api_key"] = api_key
    if api_key_payload is not None:
        config_dict["api_key_payload"] = api_key_payload
    if is_tools is not None:
        config_dict["is_tools"] = is_tools
    config_dict["llm_type"] = config_dict.get("llm_type") or config_dict.get("model_type")
    config_dict["runtime_model_name"] = config_dict.get("runtime_model_name") or config_dict["llm_name"]
    config_dict["profile"] = config_dict.get("profile")
    config_model_type = config_dict.get("model_type")
    config_model_type = config_model_type.value if hasattr(config_model_type, "value") else config_model_type
    if config_model_type != model_type_val and not (
            model_type_val == LLMType.CHAT.value
            and config_model_type == LLMType.IMAGE2TEXT.value
    ) and not (
            model_type_val == LLMType.IMAGE2TEXT.value
            and config_model_type == LLMType.CHAT.value
    ):
        raise LookupError(
            f"Tenant Model with name {model_name} has type {config_model_type}, expected {model_type_val}"
        )
    llm = LLMService.query(llm_name=config_dict["llm_name"])
    if "is_tools" not in config_dict and llm:
        config_dict["is_tools"] = llm[0].is_tools
    return config_dict


def get_vision_model_config_by_name(tenant_id: str, model_type: str | enum.Enum, model_name: str):
    """Resolve a vision_retrieval / vision_rerank model reference.

    Canonical refs (model@instance@provider) live in the provider-instance
    tables; legacy refs from the tenant_llm era (bare names, 'name@factory',
    or the mangled 'name___factory@factory') fall back to the legacy
    resolver — mirrors get_text_generation_model_config_by_name."""
    if str(model_name).count("@") >= 2:
        return get_model_config_from_provider_instance(tenant_id, model_type, model_name)
    return get_model_config_by_type_and_name(tenant_id, model_type, model_name)


def get_text_generation_model_config_by_name(tenant_id: str, model_name: str):
    if not model_name:
        raise Exception("Model Name is required")

    # 3-part refs (model@instance@provider) live in the provider-instance
    # tables; the legacy tenant_llm resolver cannot parse them.
    if str(model_name).count("@") >= 2:
        last_exc = None
        for candidate_type in (LLMType.IMAGE2TEXT, LLMType.CHAT):
            try:
                return get_model_config_from_provider_instance(tenant_id, candidate_type, model_name)
            except LookupError as exc:
                last_exc = exc
        raise LookupError(
            f"Tenant Model with name {model_name} and type "
            f"{LLMType.IMAGE2TEXT.value}/{LLMType.CHAT.value} not found: {last_exc}"
        )

    resolved_model_type = TenantLLMService.llm_id2llm_type(model_name)
    if resolved_model_type == LLMType.IMAGE2TEXT.value:
        return get_model_config_by_type_and_name(tenant_id, LLMType.IMAGE2TEXT, model_name)
    if resolved_model_type and resolved_model_type != LLMType.CHAT.value:
        raise LookupError(
            f"Tenant Model with name {model_name} has type {resolved_model_type}, "
            f"expected {LLMType.CHAT.value} or {LLMType.IMAGE2TEXT.value}"
        )
    return get_model_config_by_type_and_name(tenant_id, LLMType.CHAT, model_name)
def _factory_model_types(llm: dict) -> list[str]:
    model_type = llm.get("model_type")
    if isinstance(model_type, list):
        return model_type
    return [model_type] if model_type else []


def _lookup_factory_llm_info(provider_name: str, pure_model_name: str, extra_fields: dict) -> dict | None:
    region = extra_fields.get("region", "default")
    if region == "intl" and provider_name.lower() == "siliconflow":
        target_factory_name = "siliconflow_intl"
    else:
        target_factory_name = provider_name
    fac_list = [f for f in settings.FACTORY_LLM_INFOS if f["name"] == target_factory_name]
    if not fac_list:
        return None
    llm_list = [llm for llm in fac_list[0]["llm"] if llm["llm_name"] == pure_model_name]
    return llm_list[0] if llm_list else None


def _decode_api_key_config(raw_api_key: str) -> tuple[str, bool | None, str | None]:
    if not raw_api_key:
        return raw_api_key, None, None

    try:
        parsed = json.loads(raw_api_key)
    except Exception:
        return raw_api_key, None, None

    if not isinstance(parsed, dict):
        return raw_api_key, None, None

    is_tools = bool(parsed["is_tools"]) if "is_tools" in parsed else None
    if set(parsed.keys()) <= {"api_key", "is_tools"}:
        return parsed.get("api_key", ""), is_tools, None

    return parsed.get("api_key", raw_api_key), is_tools, raw_api_key


def get_first_provider_model_name(tenant_id: str, provider_name: str, model_type: str | enum.Enum) -> str | None:
    model_type_bin = calculate_model_type(model_type)
    provider_obj = TenantModelProviderService.get_by_tenant_id_and_provider_name(tenant_id, provider_name)
    if not provider_obj:
        return None

    for instance_obj in TenantModelInstanceService.get_all_by_provider_id(provider_obj.id):
        if instance_obj.status != ActiveStatusEnum.ACTIVE.value:
            continue
        for model_obj in TenantModelService.get_models_by_instance_id(instance_obj.id):
            if model_obj.model_type & model_type_bin and model_obj.status == ActiveStatusEnum.ACTIVE.value:
                return f"{model_obj.model_name}@{instance_obj.instance_name}@{provider_name}"
    return None


def _collect_env_config(env_keys: list[str], default_config: dict) -> dict | None:
    config = dict(default_config)
    found = False
    for key in env_keys:
        value = os.environ.get(key)
        if value:
            found = True
            config[key] = value
    return config if found else None


def _ensure_ocr_provider_from_env(tenant_id: str, provider_name: str, model_name: str, config: dict | None) -> str | None:
    if not config:
        return None

    provider_obj = TenantModelProviderService.get_by_tenant_id_and_provider_name(tenant_id, provider_name)
    if not provider_obj:
        TenantModelProviderService.insert(tenant_id=tenant_id, provider_name=provider_name)
        provider_obj = TenantModelProviderService.get_by_tenant_id_and_provider_name(tenant_id, provider_name)

    api_key = json.dumps(config)
    instance_obj = TenantModelInstanceService.get_by_provider_id_and_api_key(provider_obj.id, api_key)
    if not instance_obj:
        TenantModelInstanceService.create_instance(
            provider_id=provider_obj.id,
            instance_name=model_name,
            api_key=api_key,
            extra="{}",
        )
        instance_obj = TenantModelInstanceService.get_by_provider_id_and_api_key(provider_obj.id, api_key)
        if not instance_obj:
            logger.error(
                "Failed to load OCR model instance after creation: tenant_id=%s provider=%s model=%s",
                tenant_id,
                provider_name,
                model_name,
            )
            return None

    model_obj = TenantModelService.get_by_provider_id_and_instance_id_and_model_type_and_model_name(
        provider_obj.id,
        instance_obj.id,
        LLMType.OCR.value,
        model_name,
    )
    if not model_obj:
        TenantModelService.insert(
            model_name=model_name,
            provider_id=provider_obj.id,
            instance_id=instance_obj.id,
            model_type=ModelTypeBinary.OCR.value,
            extra=json.dumps({"max_tokens": 0}),
        )

    return f"{model_name}@{instance_obj.instance_name}@{provider_name}"


def ensure_mineru_from_env(tenant_id: str) -> str | None:
    return _ensure_ocr_provider_from_env(
        tenant_id,
        "MinerU",
        "mineru-from-env",
        _collect_env_config(MINERU_ENV_KEYS, MINERU_DEFAULT_CONFIG),
    )


def ensure_vision_retrieval_from_env(tenant_id: str) -> str | None:
    """Bootstrap the env-configured VISION_RETRIEVAL model as a provider instance.

    Fork behavior restored after the v0.27.1 provider-instance migration dropped
    the call: the OCR ``ensure_*_from_env`` siblings were migrated here, but the
    vision-retrieval bootstrap was stranded (uncalled) in the legacy
    ``TenantLLMService``. Unlike OCR providers, the vision-retrieval model needs
    a resolvable ``base_url`` — the canonical resolver reads ``api_base`` from the
    instance ``extra`` (see ``get_model_config_from_provider_instance``), so we
    store it there. Uses a DEDICATED instance ``vision-retrieval-from-env`` (like
    the OCR ``*-from-env`` instances), never the shared ``default`` whose
    credentials may belong to another model; the returned ref is
    ``<model>@vision-retrieval-from-env@<factory>``. Idempotent for a fixed config.

    Known limitation (matches the legacy bootstrap and the OCR siblings): a later
    env RECONFIG under the same factory does not re-sync the existing dedicated
    instance's credentials (no instance-update primitive exists); and creation is
    check-then-create, not concurrency-fenced.
    """
    cfg = getattr(settings, "VISION_RETRIEVAL_CFG", "") or {}
    if not isinstance(cfg, dict):
        return None
    raw_model = cfg.get("model", "") or ""
    provider_name = cfg.get("factory", "") or ""
    if not raw_model or not provider_name:
        return None
    # settings composes the model as "<name>@<factory>" (see _resolve_per_model_config).
    # Strip ONLY the exact trailing "@<factory>" so revision-pinned names such as
    # "<name>@<revision>@<factory>" keep their revision; mirrors the legacy bootstrap.
    suffix = "@" + provider_name
    model_name = raw_model[: -len(suffix)] if raw_model.endswith(suffix) else raw_model
    # Dedicated instance, like the OCR "*-from-env" instances — never attach to a
    # shared "default" instance whose credentials/base_url may belong to another model.
    instance_name = "vision-retrieval-from-env"

    provider_obj = TenantModelProviderService.get_by_tenant_id_and_provider_name(tenant_id, provider_name)
    if not provider_obj:
        TenantModelProviderService.insert(tenant_id=tenant_id, provider_name=provider_name)
        provider_obj = TenantModelProviderService.get_by_tenant_id_and_provider_name(tenant_id, provider_name)

    instance_obj = TenantModelInstanceService.get_by_provider_id_and_instance_name(provider_obj.id, instance_name)
    if not instance_obj:
        TenantModelInstanceService.create_instance(
            provider_id=provider_obj.id,
            instance_name=instance_name,
            api_key=cfg.get("api_key", "") or "",
            extra=json.dumps({"base_url": cfg.get("base_url", "") or ""}),
        )
        instance_obj = TenantModelInstanceService.get_by_provider_id_and_instance_name(provider_obj.id, instance_name)
        if not instance_obj:
            logger.error(
                "Failed to load vision-retrieval model instance after creation: tenant_id=%s provider=%s model=%s",
                tenant_id,
                provider_name,
                model_name,
            )
            return None

    model_obj = TenantModelService.get_by_provider_id_and_instance_id_and_model_type_and_model_name(
        provider_obj.id,
        instance_obj.id,
        LLMType.VISION_RETRIEVAL.value,
        model_name,
    )
    if not model_obj:
        TenantModelService.insert(
            model_name=model_name,
            provider_id=provider_obj.id,
            instance_id=instance_obj.id,
            model_type=ModelTypeBinary.VISION_RETRIEVAL.value,
            extra=json.dumps({"max_tokens": 8192}),
        )

    return f"{model_name}@{instance_obj.instance_name}@{provider_name}"


def ensure_paddleocr_from_env(tenant_id: str) -> str | None:
    return _ensure_ocr_provider_from_env(
        tenant_id,
        "PaddleOCR",
        "paddleocr-from-env",
        _collect_env_config(PADDLEOCR_ENV_KEYS, PADDLEOCR_DEFAULT_CONFIG),
    )


def get_tenant_default_model_by_type(tenant_id: str, model_type: str | enum.Enum):
    exist, tenant = TenantService.get_by_id(tenant_id)
    if not exist:
        raise LookupError("Tenant not found")
    model_type_val = model_type if isinstance(model_type, str) else model_type.value
    model_id: str | None = None
    model_name: str = ""
    match model_type_val:
        case LLMType.EMBEDDING.value:
            model_id = tenant.tenant_embd_id
            model_name = tenant.embd_id
        case LLMType.VISION_RETRIEVAL.value:
            model_name = tenant.vision_retrieval_id
        case LLMType.SPEECH2TEXT.value | LLMType.ASR.value:
            # Fork (RC-23 review): asr is the canonical name of speech2text.
            model_name = tenant.asr_id
        case LLMType.VISION.value | LLMType.IMAGE2TEXT.value:
            # Fork (Go-lab register RC-23): image2text is the legacy name of vision; both are the
            # tenant's img2txt default.
            model_id = tenant.tenant_img2txt_id
            model_name = tenant.img2txt_id
        case LLMType.CHAT.value:
            model_id = tenant.tenant_llm_id
            model_name = tenant.llm_id
        case LLMType.RERANK.value:
            model_id = tenant.tenant_rerank_id
            model_name = tenant.rerank_id
        case LLMType.VISION_RERANK.value:
            model_name = tenant.vision_rerank_id
        case LLMType.TTS.value:
            model_id = tenant.tenant_tts_id
            model_name = tenant.tts_id
        case LLMType.OCR.value:
            raise Exception("OCR model name is required")
        case _:
            raise Exception(f"Unknown model type {model_type}")
    if not model_name:
        raise Exception(f"No default {model_type} model is set.")
    # Prefer resolving by tenant_model.id when available
    if model_id:
        try:
            return get_model_config_by_id(tenant_id, model_type, model_id)
        except LookupError:
            logger.warning("tenant_model id=%s not found, falling back to model_name lookup for %s", model_id, model_name)
    return resolve_model_config(tenant_id, model_type, model_name)


def split_model_name(model_name: str):
    # Parse model_name: {model_name} or {model_name}@{factory_name} or {model_name}@{instance_name}@{factory_name}
    #
    # The composite key is right-anchored on the provider: the *last* '@'-separated
    # field is the factory/provider, the second-to-last is the instance (when
    # present), and everything to the left is the bare model name. Some model
    # names legitimately contain '@' characters themselves (e.g. LM Studio
    # embedding model IDs such as `text-embedding-nomic-embed-text-v1.5@q8_0`),
    # which produces composite keys like
    # `text-embedding-nomic-embed-text-v1.5@q8_0@lmstudio@LM-Studio`.
    # Use rsplit with maxsplit=2 from the right so any '@' characters embedded
    # in the leftmost model-name component are preserved as part of that name.
    parts = model_name.rsplit("@", 2)
    n = len(parts)
    if n == 3:
        pure_model_name, instance_name, provider_name = parts
    elif n == 2:
        pure_model_name, provider_name = parts
        instance_name = "default"
    else:
        pure_model_name = parts[0]
        provider_name = ""
        instance_name = ""
    return pure_model_name, instance_name, provider_name


def _resolve_instance_for_model(provider_obj, instance_name: str, model_name: str):
    instance_obj = TenantModelInstanceService.get_by_provider_id_and_instance_name(provider_obj.id, instance_name)
    if instance_obj:
        return instance_obj
    if instance_name != "default":
        raise LookupError(f"Instance {instance_name} not found for model {model_name}.")

    active_instances = [inst for inst in TenantModelInstanceService.get_all_by_provider_id(provider_obj.id) if inst.status == ActiveStatusEnum.ACTIVE.value]
    if len(active_instances) == 1:
        logger.warning(
            "Model instance fallback applied for legacy default instance name",
            extra={
                "provider_name": provider_obj.provider_name,
                "requested_instance_name": instance_name,
                "resolved_instance_name": active_instances[0].instance_name,
                "model_name": model_name,
            },
        )
        return active_instances[0]

    raise LookupError(f"Instance {instance_name} not found for model {model_name}.")


def resolve_model_config(tenant_id, model_type: str | enum.Enum, model_ref: str):
    try:
        return get_model_config_by_id(tenant_id, model_type, model_ref)
    except LookupError:
        try:
            return get_model_config_from_provider_instance(tenant_id, model_type, model_ref)
        except LookupError:
            return get_model_config_by_type_and_name(tenant_id, model_type, model_ref)


def get_model_config_from_provider_instance(tenant_id, model_type: str | enum.Enum, model_name: str):
    pure_model_name, instance_name, provider_name = split_model_name(model_name)
    model_type_val = model_type if isinstance(model_type, str) else model_type.value
    # Builtin embedding model
    compose_profiles = os.getenv("COMPOSE_PROFILES", "")
    is_tei_builtin_embedding = (
        model_type_val == LLMType.EMBEDDING.value and "tei-" in compose_profiles and pure_model_name == os.getenv("TEI_MODEL", "") and (provider_name == "Builtin" or not provider_name)
    )
    if is_tei_builtin_embedding:
        # configured local embedding model
        embedding_cfg = settings.EMBEDDING_CFG
        return {
            "llm_factory": "Builtin",
            "api_key": embedding_cfg["api_key"],
            "llm_name": pure_model_name,
            "api_base": embedding_cfg["base_url"],
            "model_type": LLMType.EMBEDDING.value,
        }

    provider_obj = TenantModelProviderService.get_by_tenant_id_and_provider_name(tenant_id, provider_name)
    if not provider_obj:
        raise LookupError(f"Provider {provider_name} not found for model {model_name}.")
    instance_obj = _resolve_instance_for_model(provider_obj, instance_name, model_name)
    model_obj = TenantModelService.get_by_provider_id_and_instance_id_and_model_type_and_model_name(provider_obj.id, instance_obj.id, model_type_val, pure_model_name)
    if not model_obj and model_type_val == LLMType.CHAT.value:
        # VLMs are chat-capable supersets: factories like Gemini register
        # multimodal models under image2text only, and dialogs legitimately
        # select them as chat models. Mirror the legacy resolver's
        # chat -> image2text acceptance instead of failing the lookup.
        model_obj = TenantModelService.get_by_provider_id_and_instance_id_and_model_type_and_model_name(
            provider_obj.id, instance_obj.id, LLMType.IMAGE2TEXT.value, pure_model_name
        )

    api_key, is_tool, api_key_payload = _decode_api_key_config(instance_obj.api_key)
    extra_fields = json.loads(instance_obj.extra) if instance_obj.extra else {}

    def _resolve_factory_max_tokens(model_name_to_find: str) -> int:
        for fac in settings.FACTORY_LLM_INFOS or []:
            if fac.get("name") != provider_name:
                continue
            for llm in fac.get("llm", []):
                if llm.get("llm_name") == model_name_to_find:
                    return llm.get("max_tokens", 8192)
        return 8192

    if model_obj:
        if model_obj.status == ActiveStatusEnum.INACTIVE.value:
            raise LookupError(f"Model {model_name} is disabled.")
        if model_obj.status == ActiveStatusEnum.UNSUPPORTED.value:
            raise LookupError(f"Model {model_name} cannot be used as {model_type_val} model.")

        # Per-model extra (set when the model was added/edited or migrated)
        # is authoritative for max_tokens/is_tools; the factory catalog is
        # only the fallback for catalog models added without explicit extra.
        try:
            model_extra = json.loads(model_obj.extra) if model_obj.extra else {}
        except (TypeError, json.JSONDecodeError):
            model_extra = {}


        model_config = {
            "llm_factory": provider_obj.provider_name,
            "api_key": api_key,
            "llm_name": model_obj.model_name,
            "api_base": extra_fields.get("base_url", ""),
            # The persisted value is a capability bitmask; downstream model
            # dispatch needs the logical capability requested by this lookup.
            "model_type": model_type_val,
            "is_tools": model_extra.get("is_tools", extra_fields.get("is_tools", is_tool)),
            "max_tokens": model_extra.get("max_tokens") or _resolve_factory_max_tokens(model_obj.model_name),
            "runtime_model_name": model_extra.get("runtime_model_name") or extra_fields.get("runtime_model_name") or model_obj.model_name,
            "profile": model_extra.get("profile", extra_fields.get("profile")),
        }
        if provider_name.lower() == "somark":
            # SoMark/OCR factories read parser config (somark_*, parse_method, ...)
            # from model_config["extra"]; see tenant_llm_service.LLMBundle OCR path.
            model_config["extra"] = model_extra

        if api_key_payload is not None:
            model_config["api_key_payload"] = api_key_payload

        return model_config
    else:
        raise LookupError(f"Model {model_name} not found for model {model_type_val}")


def get_model_config_by_id(tenant_id: str, model_type: str | enum.Enum, model_id: str):
    """Resolve a new tenant_model UUID or a validated legacy tenant_llm id."""
    model_type_val = model_type if isinstance(model_type, str) else model_type.value
    model_type_bin = calculate_model_type(model_type_val)
    exist, model_obj = TenantModelService.get_by_id(model_id)
    if not exist:
        legacy_config = _get_legacy_model_config_by_id(
            model_id,
            allowed_tenant_ids=tenant_id,
            requester_tenant_id=tenant_id,
        )
        legacy_type = legacy_config.get("llm_type") or legacy_config.get("model_type")
        expected_aliases = {
            LLMType.ASR.value: {LLMType.ASR.value, LLMType.SPEECH2TEXT.value},
            LLMType.SPEECH2TEXT.value: {LLMType.ASR.value, LLMType.SPEECH2TEXT.value},
            LLMType.VISION.value: {LLMType.VISION.value, LLMType.IMAGE2TEXT.value},
            LLMType.IMAGE2TEXT.value: {LLMType.VISION.value, LLMType.IMAGE2TEXT.value},
        }.get(model_type_val, {model_type_val})
        if legacy_type not in expected_aliases:
            raise LookupError(f"Legacy TenantLLM id={model_id} has type {legacy_type}, expected {model_type_val}.")
        return legacy_config
    if model_obj.status == ActiveStatusEnum.INACTIVE.value:
        raise LookupError(f"TenantModel id={model_id} is disabled.")
    if model_obj.status == ActiveStatusEnum.UNSUPPORTED.value:
        raise LookupError(f"TenantModel id={model_id} cannot be used as {model_type_val} model.")
    if not (model_obj.model_type & model_type_bin):
        raise LookupError(f"TenantModel id={model_id} cannot be used as {model_type_val} model.")

    ok, provider_obj = TenantModelProviderService.get_by_id(model_obj.provider_id)
    if not ok:
        raise LookupError(f"Provider id={model_obj.provider_id} not found for model id={model_id}.")

    # Validate that tenant_id owns the provider or is a joined tenant of the provider's owner.
    if tenant_id != provider_obj.tenant_id:
        joined_tenants = TenantService.get_joined_tenants_by_user_id(tenant_id)
        joined_tenant_ids = [t["tenant_id"] for t in joined_tenants]
        if provider_obj.tenant_id not in joined_tenant_ids:
            raise LookupError(f"Tenant {tenant_id} has no access to provider owned by tenant {provider_obj.tenant_id}.")

    ok, instance_obj = TenantModelInstanceService.get_by_id(model_obj.instance_id)
    if not ok:
        raise LookupError(f"Instance id={model_obj.instance_id} not found for model id={model_id}.")

    api_key, is_tool, api_key_payload = _decode_api_key_config(instance_obj.api_key)
    extra_fields = json.loads(instance_obj.extra) if instance_obj.extra else {}
    model_extra = json.loads(model_obj.extra) if model_obj.extra else {}

    model_config = {
        "llm_factory": provider_obj.provider_name,
        "api_key": api_key,
        "llm_name": model_obj.model_name,
        "api_base": extra_fields.get("base_url", ""),
        "model_type": model_type_val,
        "is_tools": model_extra.get("is_tools", is_tool),
        "max_tokens": model_extra.get("max_tokens") or 8192,
        "runtime_model_name": model_extra.get("runtime_model_name") or extra_fields.get("runtime_model_name") or model_obj.model_name,
        "profile": model_extra.get("profile", extra_fields.get("profile")),
    }
    if provider_obj.provider_name.lower() == "somark":
        model_config["extra"] = model_extra

    if api_key_payload is not None:
        model_config["api_key_payload"] = api_key_payload

    return model_config


def resolve_model_id(tenant_id: str, model_type: str | enum.Enum, model_name: str) -> str | None:
    """Given a tenant_id, model_type and model_name (e.g. 'model@instance@provider'),
    look up the corresponding tenant_model.id. Returns None if not found."""
    pure_model_name, instance_name, provider_name = split_model_name(model_name)
    model_type_val = model_type if isinstance(model_type, str) else model_type.value

    # Builtin TEI embedding — no tenant_model row exists
    compose_profiles = os.getenv("COMPOSE_PROFILES", "")
    is_tei_builtin_embedding = (
        model_type_val == LLMType.EMBEDDING.value and "tei-" in compose_profiles and pure_model_name == os.getenv("TEI_MODEL", "") and (provider_name == "Builtin" or not provider_name)
    )
    if is_tei_builtin_embedding:
        return None

    if not provider_name:
        raise LookupError(f"Provider name is required to resolve model id for {model_name}.")

    provider_obj = TenantModelProviderService.get_by_tenant_id_and_provider_name(tenant_id, provider_name)
    if not provider_obj:
        raise LookupError(f"Provider {provider_name} not found for model {model_name}.")

    instance_obj = _resolve_instance_for_model(provider_obj, instance_name, model_name)
    model_obj = TenantModelService.get_by_provider_id_and_instance_id_and_model_type_and_model_name(provider_obj.id, instance_obj.id, model_type_val, pure_model_name)
    if not model_obj:
        raise LookupError(f"Model {model_name} not found for type {model_type_val}.")
    return model_obj.id


# Mapping from model-name field → (LLMType, tenant_model id field)
_MODEL_NAME_TO_ID_FIELD_MAP: dict[str, tuple[str, str]] = {
    "llm_id": (LLMType.CHAT, "tenant_llm_id"),
    "embd_id": (LLMType.EMBEDDING, "tenant_embd_id"),
    "vision_retrieval_id": (LLMType.VISION_RETRIEVAL, "tenant_vision_retrieval_id"),
    "rerank_id": (LLMType.RERANK, "tenant_rerank_id"),
    "vision_rerank_id": (LLMType.VISION_RERANK, "tenant_vision_rerank_id"),
    "asr_id": (LLMType.ASR, "tenant_asr_id"),
    "img2txt_id": (LLMType.VISION, "tenant_img2txt_id"),
    "tts_id": (LLMType.TTS, "tenant_tts_id"),
}


def ensure_tenant_model_ids_for_params(tenant_id: str, params: dict) -> dict:
    """For each model-name field present in *params*, resolve the corresponding
    tenant_model id if the id field is not already present.

    Modifies *params* in-place (adds ``tenant_*_id`` keys) and returns it.
    Silently skips resolution when the model is not found in tenant_model
    (e.g. builtin TEI embedding).

    Typical usage at API entry points:

        req = await get_request_json()
        ensure_tenant_model_ids_for_params(current_user.id, req)
        # req now has tenant_llm_id / tenant_embd_id etc. filled in
    """
    for name_field, (model_type, id_field) in _MODEL_NAME_TO_ID_FIELD_MAP.items():
        if name_field in params and id_field not in params:
            try:
                params[id_field] = resolve_model_id(tenant_id, model_type, params[name_field])
            except LookupError:
                logger.debug("Could not resolve %s → %s for tenant %s, skipping", name_field, id_field, tenant_id)
    return params


def get_api_key(tenant_id: str, model_name: str):
    # Try direct model ID (UUID) lookup first
    exist, model_obj = TenantModelService.get_by_id(model_name)
    if exist:
        # Verify tenant ownership through the provider chain
        ok, provider_obj = TenantModelProviderService.get_by_id(model_obj.provider_id)
        if not ok:
            raise LookupError(f"Provider id={model_obj.provider_id} not found for model {model_name}.")
        if tenant_id != provider_obj.tenant_id:
            joined_tenants = TenantService.get_joined_tenants_by_user_id(tenant_id)
            joined_tenant_ids = [t["tenant_id"] for t in joined_tenants]
            if provider_obj.tenant_id not in joined_tenant_ids:
                raise LookupError(f"Tenant {tenant_id} has no access to provider owned by tenant {provider_obj.tenant_id}.")

        exist_inst, instance_obj = TenantModelInstanceService.get_by_id(model_obj.instance_id)
        if not exist_inst:
            logger.warning(
                "Direct-ID resolution: instance not found | tenant_id=%s model_id=%s instance_id=%s",
                tenant_id,
                model_name,
                model_obj.instance_id,
            )
            raise LookupError(f"Instance {model_obj.instance_id} not found for model {model_name}.")
        logger.debug(
            "Direct-ID resolution: resolved | tenant_id=%s model_id=%s instance_id=%s",
            tenant_id,
            model_name,
            model_obj.instance_id,
        )
        return instance_obj.api_key

    # Fall back to name-based resolution: model[@instance]@provider
    _, instance_name, provider_name = split_model_name(model_name)

    if not provider_name:
        raise LookupError("Provider name is required.")
    provider_obj = TenantModelProviderService.get_by_tenant_id_and_provider_name(tenant_id, provider_name)
    if not provider_obj:
        raise LookupError(f"Provider {provider_name} not found.")
    instance_obj = _resolve_instance_for_model(provider_obj, instance_name, model_name)
    return instance_obj.api_key


def get_model_type_by_id(model_id: str):
    exist, model_obj = TenantModelService.get_by_id(model_id)
    if not exist:
        raise LookupError(f"TenantModel id={model_id} not found.")
    return get_model_type_human(model_obj.model_type)


def resolve_model_type(tenant_id: str, model_ref: str):
    try:
        return get_model_type_by_id(model_ref)
    except LookupError:
        return get_model_type_by_name(tenant_id, model_ref)


def get_model_type_by_name(tenant_id: str, model_name: str):
    pure_model_name, instance_name, provider_name = split_model_name(model_name)
    provider_obj = TenantModelProviderService.get_by_tenant_id_and_provider_name(tenant_id, provider_name)
    if not provider_obj:
        raise LookupError(f"Provider {provider_name} not found for model {model_name}.")
    instance_obj = TenantModelInstanceService.get_by_provider_id_and_instance_name(provider_obj.id, instance_name)
    if not instance_obj:
        raise LookupError(f"Instance {instance_name} not found for model {model_name}.")
    model_obj = TenantModelService.get_by_provider_id_and_instance_id_and_model_name(provider_obj.id, instance_obj.id, pure_model_name)
    if not model_obj:
        raise LookupError(f"Model {model_name} not found.")
    return get_model_type_human(model_obj.model_type)


def delete_models_by_instance_ids(instance_ids: list[str]):
    return TenantModelService.delete_by_instance_ids(instance_ids)


def delete_instance_model(tenant_id: str, provider_name: str, instance_name: str, model_name: str, model_type: str | list[str] | None):
    provider_obj = TenantModelProviderService.get_by_tenant_id_and_provider_name(tenant_id, provider_name)
    if not provider_obj:
        raise LookupError(f"Provider {provider_name} not found.")
    instance_obj = TenantModelInstanceService.get_by_provider_id_and_instance_name(provider_obj.id, instance_name)
    if not instance_obj:
        raise LookupError(f"Instance {instance_name} not found.")
    model_objs = TenantModelService.get_by_provider_id_and_instance_id_and_model_name(provider_obj.id, instance_obj.id, model_name)
    if not model_objs:
        raise LookupError(f"Model {model_name} not found in instance {instance_name}.")
    if model_type is None or model_type == "":
        matching = list(model_objs)
    else:
        if isinstance(model_type, str):
            model_type_vals = {value.strip() for value in model_type.split(",") if value.strip()}
        else:
            model_type_vals = {
                value.value if hasattr(value, "value") else str(value).strip()
                for value in model_type
                if str(value).strip()
            }
        matching = [m for m in model_objs if m.model_type in model_type_vals]
    if not matching:
        raise LookupError(f"Model {model_name} with type {model_type} not found.")
    for model_obj in matching:
        TenantModelService.delete_by_id(model_obj.id)


def delete_instances_by_provider_ids(provider_ids: list[str]):
    return TenantModelInstanceService.delete_by_provider_ids(provider_ids)


def ensure_opendataloader_from_env(tenant_id: str) -> str | None:
    return _ensure_ocr_provider_from_env(
        tenant_id,
        "OpenDataLoader",
        "opendataloader-from-env",
        _collect_env_config(OPENDATALOADER_ENV_KEYS, OPENDATALOADER_DEFAULT_CONFIG),
    )


def ensure_somark_from_env(tenant_id: str) -> str | None:
    return _ensure_ocr_provider_from_env(
        tenant_id,
        "SoMark",
        "somark-from-env",
        _collect_env_config(SOMARK_ENV_KEYS, SOMARK_DEFAULT_CONFIG),
    )


def get_composite_model_name_by_id(model_id: str) -> str:
    """Convert a tenant_model.id to the composite model name string
    ``model_name@instance_name@provider_name``.
    Raises LookupError if the model, instance, or provider is not found.
    """
    exist, model_obj = TenantModelService.get_by_id(model_id)
    if not exist:
        raise LookupError(f"TenantModel id={model_id} not found.")

    ok, instance_obj = TenantModelInstanceService.get_by_id(model_obj.instance_id)
    if not ok:
        raise LookupError(f"Instance id={model_obj.instance_id} not found for model id={model_id}.")

    ok, provider_obj = TenantModelProviderService.get_by_id(model_obj.provider_id)
    if not ok:
        raise LookupError(f"Provider id={model_obj.provider_id} not found for model id={model_id}.")

    return f"{model_obj.model_name}@{instance_obj.instance_name}@{provider_obj.provider_name}"


def get_composite_model_name_by_ids(model_ids: list[str]) -> dict[str, str]:
    """Convert a list of tenant_model.id values to a dict mapping each id
    to its composite model name string ``model_name@instance_name@provider_name``.
    Model ids that cannot be resolved are silently skipped.
    """
    if not model_ids:
        return {}
    models = list(TenantModelService.get_by_ids(model_ids))
    if not models:
        return {}
    instances = list(TenantModelInstanceService.get_by_ids(list({m.instance_id for m in models})))
    providers = list(TenantModelProviderService.get_by_ids(list({m.provider_id for m in models})))
    instance_map = {instance.id: instance for instance in instances}
    provider_map = {provider.id: provider for provider in providers}
    result = {}
    for model in models:
        instance = instance_map.get(model.instance_id)
        provider = provider_map.get(model.provider_id)
        if instance and provider:
            result[model.id] = f"{model.model_name}@{instance.instance_name}@{provider.provider_name}"
    return result


# ---------------------------------------------------------------------------
# Default-model seeding for new tenants (fork feature, 2026-07-09)
#
# Upstream disabled the old `get_init_tenant_llm` TenantLLM seeder as part of
# the provider-instance migration (#15860), leaving every new user with no
# working models until they configure their own. We restore zero-setup for new
# users by CLONING a designated source tenant's GUI-configured provider /
# instance / model rows (the api_key is stored as portable plaintext JSON — no
# tenant-scoped encryption — so a straight copy yields working models). The
# source tenant's default-model pointers (composite `model@instance@provider`)
# are mirrored too so the new tenant's defaults resolve against the clones.
# ---------------------------------------------------------------------------

DEFAULT_LLM_SOURCE_TENANT_ENV = "DEFAULT_LLM_SOURCE_TENANT_ID"

# Tenant default-model pointer columns to mirror from the source tenant. These
# hold composite `model@instance@provider` references that must line up with the
# cloned provider/instance/model rows.
_TENANT_DEFAULT_MODEL_FIELDS = (
    "llm_id",
    "embd_id",
    "asr_id",
    "img2txt_id",
    "rerank_id",
    "vision_retrieval_id",
    "vision_rerank_id",
)


def resolve_default_llm_source_tenant_id(exclude_tenant_id: str | None = None) -> str | None:
    """Return the tenant whose GUI-configured models new users should inherit.

    Priority:
      1. env ``DEFAULT_LLM_SOURCE_TENANT_ID`` — an explicit tenant id, or
         ``off``/``none``/``disabled`` to turn seeding off.
      2. auto-detect: the earliest-created superuser's tenant (a user's tenant
         id equals their user id).

    Returns ``None`` when disabled, or when the only candidate is the tenant
    being created (``exclude_tenant_id``) — e.g. the very first/admin user.
    """
    configured = (os.environ.get(DEFAULT_LLM_SOURCE_TENANT_ENV) or "").strip()
    if configured.lower() in ("off", "none", "disabled"):
        return None
    if configured and configured.lower() not in ("auto", "admin"):
        return configured if configured != exclude_tenant_id else None

    # Auto-detect the earliest superuser. Local import avoids a circular import
    # (user_service -> ... -> this module).
    from api.db.services.user_service import UserService

    admin = (
        UserService.model.select(UserService.model.id)
        .where(UserService.model.is_superuser == True)  # noqa: E712 - peewee needs ==
        .order_by(UserService.model.create_time.asc())
        .first()
    )
    if not admin or admin.id == exclude_tenant_id:
        return None
    return admin.id


def clone_tenant_default_models(target_tenant_id: str, source_tenant_id: str) -> int:
    """Copy every provider/instance/model row from ``source_tenant_id`` to
    ``target_tenant_id`` and mirror the source's default-model pointers.

    Returns the number of providers cloned (0 = nothing to seed). Best-effort:
    the caller must keep registration succeeding even if this raises.
    """
    if not source_tenant_id or source_tenant_id == target_tenant_id:
        return 0

    cloned = 0
    for prov in TenantModelProviderService.get_by_tenant_id(source_tenant_id):
        new_provider_id = get_uuid()
        TenantModelProviderService.insert(
            id=new_provider_id,
            provider_name=prov.provider_name,
            tenant_id=target_tenant_id,
        )
        for inst in TenantModelInstanceService.get_all_by_provider_id(prov.id):
            new_instance_id = get_uuid()
            TenantModelInstanceService.insert(
                id=new_instance_id,
                provider_id=new_provider_id,
                instance_name=inst.instance_name,
                api_key=inst.api_key,
                status=inst.status,
                extra=inst.extra,
            )
            for model_obj in TenantModelService.get_models_by_instance_id(inst.id):
                TenantModelService.insert(
                    id=get_uuid(),
                    model_name=model_obj.model_name,
                    provider_id=new_provider_id,
                    instance_id=new_instance_id,
                    model_type=model_obj.model_type,
                    status=model_obj.status,
                    extra=model_obj.extra,
                )
        cloned += 1

    if cloned:
        exist, source_tenant = TenantService.get_by_id(source_tenant_id)
        if exist and source_tenant:
            TenantService.update_by_id(
                target_tenant_id,
                {field: getattr(source_tenant, field) for field in _TENANT_DEFAULT_MODEL_FIELDS},
            )
    return cloned
