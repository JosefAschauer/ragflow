#
#  Copyright 2024 The InfiniFlow Authors. All Rights Reserved.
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
import inspect
import os
import json
import logging
from peewee import IntegrityError
from langfuse import Langfuse
from common import settings
from common.constants import MINERU_DEFAULT_CONFIG, MINERU_ENV_KEYS, OPENDATALOADER_DEFAULT_CONFIG, OPENDATALOADER_ENV_KEYS, PADDLEOCR_DEFAULT_CONFIG, PADDLEOCR_ENV_KEYS, LLMType
from api.db.db_models import DB, LLMFactories, TenantLLM
from api.db.services.common_service import CommonService
from api.db.services.langfuse_service import TenantLangfuseService
from api.db.services.user_service import TenantService
from rag.llm import ChatModel, CvModel, EmbeddingModel, OcrModel, RerankModel, Seq2txtModel, TTSModel, VisionRetrievalModel, VisionRerankModel


class LLMFactoriesService(CommonService):
    model = LLMFactories


class TenantLLMService(CommonService):
    model = TenantLLM

    @staticmethod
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

    @staticmethod
    def _encode_api_key_config(raw_api_key: str, is_tools: bool | None) -> str:
        if is_tools is None:
            return raw_api_key

        try:
            parsed = json.loads(raw_api_key or "{}")
        except Exception:
            parsed = None

        if isinstance(parsed, dict):
            payload = dict(parsed)
            payload["is_tools"] = bool(is_tools)
            return json.dumps(payload)

        return json.dumps({"api_key": raw_api_key or "", "is_tools": bool(is_tools)})
    def runtime_constructor_kwargs(model_cls, base_url: str = "", profile: str | None = None) -> dict:
        kwargs = {"base_url": base_url}
        if not profile:
            return kwargs
        try:
            signature = inspect.signature(model_cls.__init__)
        except (TypeError, ValueError):
            return kwargs
        parameters = signature.parameters.values()
        supports_profile = any(parameter.kind == inspect.Parameter.VAR_KEYWORD for parameter in parameters) or "profile" in signature.parameters
        if supports_profile:
            kwargs["profile"] = profile
        return kwargs

    @staticmethod
    def effective_runtime_model_name(model_config: dict | object, default_name: str | None = None) -> str | None:
        if isinstance(model_config, dict):
            return model_config.get("runtime_model_name") or model_config.get("llm_name") or default_name
        return getattr(model_config, "runtime_model_name", None) or getattr(model_config, "llm_name", None) or default_name

    @classmethod
    @DB.connection_context()
    def get_api_key(cls, tenant_id, model_name, model_type=None):
        if not model_name:
            return None
        mdlnm, fid = TenantLLMService.split_model_name_and_factory(model_name)
        model_type_val = model_type.value if hasattr(model_type, "value") else model_type
        query_kwargs = {"tenant_id": tenant_id, "llm_name": mdlnm}
        if model_type_val is not None:
            query_kwargs["model_type"] = model_type_val
        if not fid:
            objs = cls.query(**query_kwargs)
        else:
            objs = cls.query(**query_kwargs, llm_factory=fid)

        if (not objs) and fid:
            if fid == "LocalAI":
                mdlnm += "___LocalAI"
            elif fid == "HuggingFace":
                mdlnm += "___HuggingFace"
            elif fid == "OpenAI-API-Compatible":
                mdlnm += "___OpenAI-API"
            elif fid == "VLLM":
                mdlnm += "___VLLM"
            query_kwargs["llm_name"] = mdlnm
            objs = cls.query(**query_kwargs, llm_factory=fid)
        if not objs:
            return None
        return objs[0]

    @classmethod
    @DB.connection_context()
    def get_my_llms(cls, tenant_id):
        fields = [cls.model.id, cls.model.llm_factory, LLMFactories.logo, LLMFactories.tags, cls.model.model_type, cls.model.llm_name, cls.model.used_tokens, cls.model.status]
        objs = cls.model.select(*fields).join(LLMFactories, on=(cls.model.llm_factory == LLMFactories.name)).where(cls.model.tenant_id == tenant_id, ~cls.model.api_key.is_null()).dicts()

        return list(objs)

    @staticmethod
    def split_model_name_and_factory(model_name):
        if not model_name or not isinstance(model_name, str):
            return model_name, None
        arr = model_name.split("@")
        if len(arr) < 2:
            return model_name, None
        try:
            model_factories = settings.FACTORY_LLM_INFOS or []
            model_providers = set([f["name"] for f in model_factories])
        except Exception as e:
            logging.exception(f"TenantLLMService.split_model_name_and_factory got exception: {e}")
            model_providers = set()
        if len(arr) > 2:
            # Provider-instance ids are {model}@{instance}@{provider}. The
            # tenant_llm layer has no instance concept, so drop the instance
            # segment when the trailing segment is a known provider. Otherwise
            # keep the legacy reading (the model name itself may contain '@').
            if arr[-1] in model_providers:
                return arr[0], arr[-1]
            return "@".join(arr[0:-1]), arr[-1]
        # model name must be xxx@yyy
        if arr[-1] not in model_providers:
            return model_name, None
        return arr[0], arr[-1]

    @classmethod
    @DB.connection_context()
    def get_model_config(cls, tenant_id, llm_type, llm_name=None):
        from api.db.services.llm_service import LLMService

        e, tenant = TenantService.get_by_id(tenant_id)
        if not e:
            raise LookupError("Tenant not found")

        llm_type_val = llm_type.value if hasattr(llm_type, "value") else llm_type

        if llm_type_val == LLMType.EMBEDDING.value:
            mdlnm = tenant.embd_id if not llm_name else llm_name
        elif llm_type_val == LLMType.VISION_RETRIEVAL.value:
            if not llm_name:
                raise LookupError("Vision retrieval model name is required")
            mdlnm = llm_name
        elif llm_type_val == LLMType.VISION_RERANK.value:
            if not llm_name:
                raise LookupError("Vision rerank model name is required")
            mdlnm = llm_name
        elif llm_type_val == LLMType.SPEECH2TEXT.value:
            mdlnm = tenant.asr_id if not llm_name else llm_name
        elif llm_type_val == LLMType.IMAGE2TEXT.value:
            mdlnm = tenant.img2txt_id if not llm_name else llm_name
        elif llm_type_val == LLMType.CHAT.value:
            mdlnm = tenant.llm_id if not llm_name else llm_name
        elif llm_type_val == LLMType.RERANK.value:
            mdlnm = tenant.rerank_id if not llm_name else llm_name
        elif llm_type_val == LLMType.TTS.value:
            mdlnm = tenant.tts_id if not llm_name else llm_name
        elif llm_type_val == LLMType.OCR.value:
            if not llm_name:
                raise LookupError("OCR model name is required")
            mdlnm = llm_name
        else:
            assert False, "LLM type error"

        model_config = cls.get_api_key(tenant_id, mdlnm, llm_type_val)
        mdlnm, fid = TenantLLMService.split_model_name_and_factory(mdlnm)
        if not model_config:  # for some cases seems fid mismatch
            model_config = cls.get_api_key(tenant_id, mdlnm, llm_type_val)
        if model_config:
            model_config = model_config.to_dict()
            api_key, is_tools, api_key_payload = cls._decode_api_key_config(model_config.get("api_key", ""))
            model_config["api_key"] = api_key
            if api_key_payload is not None:
                model_config["api_key_payload"] = api_key_payload
            if is_tools is not None:
                model_config["is_tools"] = is_tools
            model_config["runtime_model_name"] = model_config.get("runtime_model_name") or model_config["llm_name"]
            model_config["profile"] = model_config.get("profile")
        elif llm_type_val == LLMType.EMBEDDING.value and fid == "Builtin" and "tei-" in os.getenv("COMPOSE_PROFILES", "") and mdlnm == os.getenv("TEI_MODEL", ""):
            embedding_cfg = settings.EMBEDDING_CFG
            model_config = {
                "llm_factory": "Builtin",
                "api_key": embedding_cfg["api_key"],
                "llm_name": mdlnm,
                "runtime_model_name": mdlnm,
                "profile": None,
                "api_base": embedding_cfg["base_url"],
                "model_type": LLMType.EMBEDDING.value,
            }
        else:
            raise LookupError(f"Model({mdlnm}@{fid}) not authorized")

        model_config["llm_type"] = model_config.get("llm_type") or model_config.get("model_type")
        llm = LLMService.query(llm_name=mdlnm) if not fid else LLMService.query(llm_name=mdlnm, fid=fid)
        if not llm and fid:  # for some cases seems fid mismatch
            llm = LLMService.query(llm_name=mdlnm)
        if "is_tools" not in model_config and llm:
            model_config["is_tools"] = llm[0].is_tools
        return model_config

    @classmethod
    def _vision_model_instance(cls, model_type_val, model_config, api_key, runtime_model_name):
        # Fork seam: vision-only model types absent from upstream's dispatch.
        # Returns (handled, model) so an upstream rewrite of model_instance only
        # re-attaches one guard call instead of re-inserting interleaved arms.
        if model_type_val == LLMType.VISION_RETRIEVAL.value:
            registry = VisionRetrievalModel
        elif model_type_val == LLMType.VISION_RERANK.value:
            registry = VisionRerankModel
        else:
            return False, None
        if model_config["llm_factory"] not in registry:
            return True, None
        model_cls = registry[model_config["llm_factory"]]
        return True, model_cls(
            api_key,
            runtime_model_name,
            **cls.runtime_constructor_kwargs(model_cls, model_config["api_base"], model_config.get("profile")),
        )

    @classmethod
    def _multimodal_rerank_override(cls, runtime_model_name, api_key, model_config):
        # Fork seam (P15, 2026-05-22): inside upstream's RERANK arm, a multimodal
        # reranker (e.g. ``jinaai/jina-reranker-m0___VLLM``) must route to
        # ``JinaRerank`` regardless of factory. The factory dispatch maps "VLLM" →
        # ``CoHereRerank`` for legacy vLLM-served Cohere-style rerankers, but
        # CoHereRerank uses the cohere SDK and cannot reach /v1/score with image
        # payloads. Capability is decided by model_name via
        # ``is_multimodal_rerank_model``; see ``rag/llm/rerank_model.py``.
        from rag.llm.rerank_model import JinaRerank, is_multimodal_rerank_model

        if is_multimodal_rerank_model(runtime_model_name):
            return JinaRerank(
                api_key,
                runtime_model_name,
                base_url=model_config["api_base"],
                max_token=model_config.get("max_tokens"),
            )
        return None

    @classmethod
    @DB.connection_context()
    def model_instance(cls, model_config: dict, lang="Chinese", **kwargs):
        if not model_config:
            raise LookupError("Model config is required")

        kwargs.update({"provider": model_config["llm_factory"]})
        api_key = model_config.get("api_key_payload", model_config["api_key"])
        runtime_model_name = cls.effective_runtime_model_name(model_config)
        model_type_val = model_config["model_type"].value if hasattr(model_config["model_type"], "value") else model_config["model_type"]
        vision_handled, vision_model = cls._vision_model_instance(model_type_val, model_config, api_key, runtime_model_name)
        if vision_handled:
            return vision_model
        if model_type_val == LLMType.EMBEDDING.value:
            if model_config["llm_factory"] not in EmbeddingModel:
                return None
            model_cls = EmbeddingModel[model_config["llm_factory"]]
            return model_cls(
                api_key,
                runtime_model_name,
                **cls.runtime_constructor_kwargs(model_cls, model_config["api_base"], model_config.get("profile")),
            )

        elif model_type_val == LLMType.RERANK.value:
            if model_config["llm_factory"] not in RerankModel:
                logging.error("Factory not in rerank model. Supported factories: %s", list(RerankModel.keys()))
                return None
            override = cls._multimodal_rerank_override(runtime_model_name, api_key, model_config)
            if override is not None:
                return override
            model_cls = RerankModel[model_config["llm_factory"]]
            return model_cls(
                api_key,
                runtime_model_name,
                max_token=model_config.get("max_tokens"),
                **cls.runtime_constructor_kwargs(model_cls, model_config["api_base"], model_config.get("profile")),
            )

        elif model_type_val in (LLMType.IMAGE2TEXT.value, LLMType.VISION.value):
            if model_config["llm_factory"] not in CvModel:
                logging.error("Factory not in cv model. Supported factories: %s", list(CvModel.keys()))
                return None
            return CvModel[model_config["llm_factory"]](api_key, runtime_model_name, lang, base_url=model_config["api_base"], **kwargs)

        elif model_type_val == LLMType.CHAT.value:
            if model_config["llm_factory"] not in ChatModel:
                logging.error("Factory not in chat model. Supported factories: %s", list(ChatModel.keys()))
                return None
            return ChatModel[model_config["llm_factory"]](api_key, runtime_model_name, base_url=model_config["api_base"], **kwargs)

        elif model_type_val in (LLMType.SPEECH2TEXT.value, LLMType.ASR.value):
            if model_config["llm_factory"] not in Seq2txtModel:
                logging.error("Factory not in asr model. Supported factories: %s", list(Seq2txtModel.keys()))
                return None
            return Seq2txtModel[model_config["llm_factory"]](key=api_key, model_name=runtime_model_name, lang=lang, base_url=model_config["api_base"])
        elif model_type_val == LLMType.TTS.value:
            if model_config["llm_factory"] not in TTSModel:
                logging.error("Factory not in tts model. Supported factories: %s", list(TTSModel.keys()))
                return None
            return TTSModel[model_config["llm_factory"]](
                api_key,
                runtime_model_name,
                base_url=model_config["api_base"],
            )

        elif model_type_val == LLMType.OCR.value:
            if model_config["llm_factory"] not in OcrModel:
                logging.error("Factory not in ocr model. Supported factories: %s", list(OcrModel.keys()))
                return None
            return OcrModel[model_config["llm_factory"]](
                key=api_key,
                model_name=runtime_model_name,
                base_url=model_config.get("api_base", ""),
                **kwargs,
            )

        return None

    @classmethod
    @DB.connection_context()
    def increase_usage(cls, tenant_id, llm_type, used_tokens, llm_name=None):
        e, tenant = TenantService.get_by_id(tenant_id)
        if not e:
            logging.error(f"Tenant not found: {tenant_id}")
            return 0

        llm_type_val = llm_type.value if hasattr(llm_type, "value") else llm_type

        llm_map = {
            LLMType.EMBEDDING.value: tenant.embd_id if not llm_name else llm_name,
            LLMType.VISION_RETRIEVAL.value: llm_name,
            LLMType.VISION_RERANK.value: llm_name,
            LLMType.SPEECH2TEXT.value: tenant.asr_id,
            LLMType.IMAGE2TEXT.value: tenant.img2txt_id,
            LLMType.CHAT.value: tenant.llm_id if not llm_name else llm_name,
            LLMType.RERANK.value: tenant.rerank_id if not llm_name else llm_name,
            LLMType.TTS.value: tenant.tts_id if not llm_name else llm_name,
            LLMType.OCR.value: llm_name,
        }

        mdlnm = llm_map.get(llm_type_val)
        if not mdlnm:
            logging.error(f"LLM type error: {llm_type_val}")
            return 0

        llm_name, llm_factory = TenantLLMService.split_model_name_and_factory(mdlnm)

        try:
            num = (
                cls.model.update(used_tokens=cls.model.used_tokens + used_tokens)
                .where(
                    cls.model.tenant_id == tenant_id,
                    cls.model.llm_name == llm_name,
                    cls.model.llm_factory == llm_factory if llm_factory else True,
                    cls.model.model_type == llm_type_val,
                )
                .execute()
            )
        except Exception:
            logging.exception("TenantLLMService.increase_usage got exception,Failed to update used_tokens for tenant_id=%s, llm_name=%s", tenant_id, llm_name)
            return 0

        return num

    @classmethod
    @DB.connection_context()
    def increase_usage_by_id(cls, tenant_model_id: int, used_tokens: int):
        try:
            update_cnt = cls.model.update(used_tokens=cls.model.used_tokens + used_tokens).where(cls.model.id == tenant_model_id).execute()
        except Exception as e:
            logging.exception(f"TenantLLMService.increase_usage got exception {e}, Failed to update used_tokens for tenant_model_id {tenant_model_id}")
            return 0
        return update_cnt

    @classmethod
    @DB.connection_context()
    def get_openai_models(cls):
        objs = cls.model.select().where((cls.model.llm_factory == "OpenAI"), ~(cls.model.llm_name == "text-embedding-3-small"), ~(cls.model.llm_name == "text-embedding-3-large")).dicts()
        return list(objs)

    @classmethod
    def _collect_mineru_env_config(cls) -> dict | None:
        cfg = MINERU_DEFAULT_CONFIG
        found = False
        for key in MINERU_ENV_KEYS:
            val = os.environ.get(key)
            if val:
                found = True
                cfg[key] = val
        return cfg if found else None

    @classmethod
    @DB.connection_context()
    def ensure_mineru_from_env(cls, tenant_id: str) -> str | None:
        """
        Ensure a MinerU OCR model exists for the tenant if env variables are present.
        Return the existing or newly created llm_name, or None if env not set.
        """
        cfg = cls._collect_mineru_env_config()
        if not cfg:
            return None

        saved_mineru_models = cls.query(tenant_id=tenant_id, llm_factory="MinerU", model_type=LLMType.OCR.value)

        def _parse_api_key(raw: str) -> dict:
            try:
                return json.loads(raw or "{}")
            except Exception:
                return {}

        for item in saved_mineru_models:
            api_cfg = _parse_api_key(item.api_key)
            normalized = {k: api_cfg.get(k, MINERU_DEFAULT_CONFIG.get(k)) for k in MINERU_ENV_KEYS}
            if normalized == cfg:
                return item.llm_name

        used_names = {item.llm_name for item in saved_mineru_models}
        idx = 1
        base_name = "mineru-from-env"
        while True:
            candidate = f"{base_name}-{idx}"
            if candidate in used_names:
                idx += 1
                continue

            try:
                cls.save(
                    tenant_id=tenant_id,
                    llm_factory="MinerU",
                    llm_name=candidate,
                    model_type=LLMType.OCR.value,
                    api_key=json.dumps(cfg),
                    api_base="",
                    max_tokens=0,
                )
                return candidate
            except IntegrityError:
                logging.warning("MinerU env model %s already exists for tenant %s, retry with next name", candidate, tenant_id)
                used_names.add(candidate)
                idx += 1
                continue

    @classmethod
    def _collect_paddleocr_env_config(cls) -> dict | None:
        cfg = PADDLEOCR_DEFAULT_CONFIG
        found = False
        for key in PADDLEOCR_ENV_KEYS:
            val = os.environ.get(key)
            if val:
                found = True
                cfg[key] = val
        return cfg if found else None

    @classmethod
    @DB.connection_context()
    def ensure_paddleocr_from_env(cls, tenant_id: str) -> str | None:
        """
        Ensure a PaddleOCR model exists for the tenant if env variables are present.
        Return the existing or newly created llm_name, or None if env not set.
        """
        cfg = cls._collect_paddleocr_env_config()
        if not cfg:
            return None

        saved_paddleocr_models = cls.query(tenant_id=tenant_id, llm_factory="PaddleOCR", model_type=LLMType.OCR.value)

        def _parse_api_key(raw: str) -> dict:
            try:
                return json.loads(raw or "{}")
            except Exception:
                return {}

        for item in saved_paddleocr_models:
            api_cfg = _parse_api_key(item.api_key)
            normalized = {k: api_cfg.get(k, PADDLEOCR_DEFAULT_CONFIG.get(k)) for k in PADDLEOCR_ENV_KEYS}
            if normalized == cfg:
                return item.llm_name

        used_names = {item.llm_name for item in saved_paddleocr_models}
        idx = 1
        base_name = "paddleocr-from-env"
        while True:
            candidate = f"{base_name}-{idx}"
            if candidate in used_names:
                idx += 1
                continue

            try:
                cls.save(
                    tenant_id=tenant_id,
                    llm_factory="PaddleOCR",
                    llm_name=candidate,
                    model_type=LLMType.OCR.value,
                    api_key=json.dumps(cfg),
                    api_base="",
                    max_tokens=0,
                )
                return candidate
            except IntegrityError:
                logging.warning("PaddleOCR env model %s already exists for tenant %s, retry with next name", candidate, tenant_id)
                used_names.add(candidate)
                idx += 1
                continue

    @classmethod
    def _collect_opendataloader_env_config(cls) -> dict | None:
        cfg = dict(OPENDATALOADER_DEFAULT_CONFIG)
        found = False
        for key in OPENDATALOADER_ENV_KEYS:
            val = os.environ.get(key)
            if val:
                found = True
                cfg[key] = val
        return cfg if found else None

    @classmethod
    @DB.connection_context()
    def ensure_opendataloader_from_env(cls, tenant_id: str) -> str | None:
        """
        Ensure an OpenDataLoader OCR model exists for the tenant if env variables are present.
        Return the existing or newly created llm_name, or None if env not set.
        """
        cfg = cls._collect_opendataloader_env_config()
        if not cfg:
            return None

        saved_models = cls.query(tenant_id=tenant_id, llm_factory="OpenDataLoader", model_type=LLMType.OCR.value)

        def _parse_api_key(raw: str) -> dict:
            try:
                return json.loads(raw or "{}")
            except Exception:
                return {}

        for item in saved_models:
            api_cfg = _parse_api_key(item.api_key)
            normalized = {k: api_cfg.get(k, OPENDATALOADER_DEFAULT_CONFIG.get(k)) for k in OPENDATALOADER_ENV_KEYS}
            if normalized == cfg:
                return item.llm_name

        used_names = {item.llm_name for item in saved_models}
        idx = 1
        base_name = "opendataloader-from-env"
        while True:
            candidate = f"{base_name}-{idx}"
            if candidate in used_names:
                idx += 1
                continue
            try:
                cls.save(
                    tenant_id=tenant_id,
                    llm_factory="OpenDataLoader",
                    llm_name=candidate,
                    model_type=LLMType.OCR.value,
                    api_key=json.dumps(cfg),
                    api_base="",
                    max_tokens=0,
                )
                return candidate
            except IntegrityError:
                logging.warning("OpenDataLoader env model %s already exists for tenant %s, retry with next name", candidate, tenant_id)
                used_names.add(candidate)
                idx += 1
                continue

    @classmethod
    @DB.connection_context()
    def ensure_vision_retrieval_from_env(cls, tenant_id: str) -> str | None:
        cfg = getattr(settings, "VISION_RETRIEVAL_CFG", {}) or {}
        model_name = cfg.get("model", "")
        factory = cfg.get("factory", "")
        if not model_name or not factory:
            return None

        pure_model_name, _ = cls.split_model_name_and_factory(model_name)
        saved_models = cls.query(
            tenant_id=tenant_id,
            llm_factory=factory,
            llm_name=pure_model_name,
            model_type=LLMType.VISION_RETRIEVAL.value,
        )
        if saved_models:
            return saved_models[0].llm_name

        try:
            cls.save(
                tenant_id=tenant_id,
                llm_factory=factory,
                llm_name=pure_model_name,
                model_type=LLMType.VISION_RETRIEVAL.value,
                api_key=cfg.get("api_key", ""),
                api_base=cfg.get("base_url", ""),
                max_tokens=8192,
            )
            return pure_model_name
        except IntegrityError:
            logging.warning("Vision retrieval env model %s already exists for tenant %s", pure_model_name, tenant_id)
            return pure_model_name

    @classmethod
    @DB.connection_context()
    def delete_by_tenant_id(cls, tenant_id):
        return cls.model.delete().where(cls.model.tenant_id == tenant_id).execute()

    @staticmethod
    def llm_id2llm_type(llm_id: str) -> str | None:
        from api.db.services.llm_service import LLMService

        llm_name, llm_factory = TenantLLMService.split_model_name_and_factory(llm_id)

        def _extend_model_types(bucket: list[str], model_type) -> None:
            if not model_type:
                return
            for value in str(model_type).split(","):
                normalized = value.strip()
                if normalized:
                    bucket.append(normalized)

        def _pick_preferred_type(model_types: list[str]) -> str | None:
            unique_types = []
            for model_type in model_types:
                if model_type not in unique_types:
                    unique_types.append(model_type)
            if not unique_types:
                return None
            # llm_id is used on text-generation surfaces; when a model can act
            # as both chat and VLM, keep chat authoritative and let the
            # multimodal pipeline detect IMAGE2TEXT capability separately.
            if LLMType.CHAT.value in unique_types:
                return LLMType.CHAT.value
            if LLMType.IMAGE2TEXT.value in unique_types:
                return LLMType.IMAGE2TEXT.value
            return unique_types[0]

        def _registry_types(factory_name: str | None) -> list[str]:
            model_types: list[str] = []
            for factory_info in settings.FACTORY_LLM_INFOS or []:
                if factory_name and factory_info.get("name") != factory_name:
                    continue
                for llm in factory_info.get("llm", []):
                    if llm_name == llm.get("llm_name"):
                        _extend_model_types(model_types, llm.get("model_type"))
            return model_types

        def _llm_service_types(factory_name: str | None) -> list[str]:
            kwargs = {"llm_name": llm_name}
            if factory_name:
                kwargs["fid"] = factory_name
            model_types: list[str] = []
            for llm in LLMService.query(**kwargs):
                _extend_model_types(model_types, getattr(llm, "model_type", None))
            return model_types

        def _tenant_types(factory_name: str | None) -> list[str]:
            kwargs = {"llm_name": llm_name}
            if factory_name:
                kwargs["llm_factory"] = factory_name
            model_types: list[str] = []
            for llm in TenantLLMService.query(**kwargs):
                _extend_model_types(model_types, getattr(llm, "model_type", None))
            return model_types

        for resolver in (_registry_types, _llm_service_types, _tenant_types):
            resolved_type = _pick_preferred_type(resolver(llm_factory))
            if resolved_type:
                return resolved_type

        # Legacy ids without a recognized factory suffix still need the older
        # name-only fallback.
        if llm_factory is None:
            for resolver in (_registry_types, _llm_service_types, _tenant_types):
                resolved_type = _pick_preferred_type(resolver(None))
                if resolved_type:
                    return resolved_type
        return None


class LLM4Tenant:
    def __init__(self, tenant_id: str, model_config: dict, lang="Chinese", **kwargs):
        self.trace_context = kwargs.pop("trace_context", None) or {}
        self.langfuse_session_id = kwargs.pop("langfuse_session_id", None)
        self.tenant_id = tenant_id
        self.lang = lang
        self.llm_name = model_config["llm_name"]
        self.model_config = model_config
        self.mdl = TenantLLMService.model_instance(model_config, lang=lang, **kwargs)
        assert self.mdl, "Can't find model for {}/{}/{}".format(tenant_id, model_config["model_type"], model_config["llm_name"])
        self.max_length = model_config.get("max_tokens") or 8192

        self.is_tools = model_config.get("is_tools", False)
        self.verbose_tool_use = kwargs.get("verbose_tool_use")

        langfuse_keys = TenantLangfuseService.filter_by_tenant(tenant_id=tenant_id)
        self.langfuse = None
        if langfuse_keys:
            langfuse = Langfuse(public_key=langfuse_keys.public_key, secret_key=langfuse_keys.secret_key, host=langfuse_keys.host)
            try:
                if langfuse.auth_check():
                    self.langfuse = langfuse
                    if not self.trace_context:
                        trace_id = self.langfuse.create_trace_id()
                        self.trace_context = {"trace_id": trace_id}
            except Exception:
                # Skip langfuse tracing if connection fails
                pass

    def close(self):
        """Release resources held by this LLM4Tenant instance.

        IMPORTANT: do NOT call ``langfuse.flush()`` or ``langfuse.shutdown()``
        here. ``close()`` runs once per task, synchronously, on the asyncio
        event-loop thread of the task executor. Two problems follow:

        - ``flush()`` blocks on an unbounded ``queue.join()`` in the underlying
          OpenTelemetry span processor. If the exporter cannot drain (slow or
          unreachable Langfuse, or an already-shutdown processor) it never
          returns.
        - ``shutdown()`` permanently tears down the process-wide Langfuse /
          OpenTelemetry tracer provider that every ``LLMBundle`` shares. After
          the first task shuts it down, every subsequent ``flush()`` blocks
          forever.

        Because this runs on the event loop, a single stuck ``flush()`` freezes
        the entire task executor: all in-flight parse tasks stop making
        progress and no new tasks are ever picked up (observed as document
        parsing being stuck with every executor thread parked on a lock).

        Langfuse already exports spans from its own background processor and
        flushes at process exit, so releasing the reference is sufficient here.
        """
        # Release the Langfuse client reference. ``Langfuse.flush()`` waits on
        # ``Queue.join()`` with no timeout, so we never call it here: the shared
        # ``LangfuseResourceManager`` flushes its queues at process exit, and
        # a per-task ``flush()`` would block the task executor indefinitely
        # if a consumer is wedged. ``self.langfuse = None`` drops our handle so
        # the next ``LLM4Tenant`` reuses the same shared client.
        self.langfuse = None

        # Release underlying model instance if it has a close method
        if self.mdl and hasattr(self.mdl, "close") and callable(getattr(self.mdl, "close")):
            try:
                self.mdl.close()
            except Exception:
                logging.warning("LLM4Tenant.close: error while closing model instance", exc_info=True)
