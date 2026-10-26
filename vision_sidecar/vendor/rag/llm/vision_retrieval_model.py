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

from __future__ import annotations

import base64
import gc
import hashlib
import importlib
import json
import logging
import math
import os
import threading
from abc import ABC, abstractmethod
from contextlib import contextmanager
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path
from typing import Any

import numpy as np
import requests
import torch
from PIL import Image
from huggingface_hub import snapshot_download
from transformers import AutoModel

from rag.llm.huggingface_retrieval_runtime import (
    HuggingFaceRetrievalRuntimeClient,
    should_use_remote_huggingface_runtime,
)
from rag.llm.retrieval_runtime_profile import (
    JINA_V4_RETRIEVAL_PROFILE,
    format_retrieval_text,
    is_jina_v4_retrieval_profile,
    normalize_profile_name,
)
from rag.llm.adapter_identity import record_load, take_load


def _hf_token(explicit_token: str | None = None) -> str | None:
    for candidate in (explicit_token, os.getenv("HF_TOKEN"), os.getenv("HF_API_KEY")):
        token = (candidate or "").strip()
        if token:
            return token
    return None


def _resolve_snapshot_path(repo_or_path: str, *, token: str | None = None, endpoint: str = "") -> str:
    if os.path.isdir(repo_or_path):
        return repo_or_path

    snapshot_kwargs = {"repo_id": repo_or_path, "token": token}
    if endpoint:
        snapshot_kwargs["endpoint"] = endpoint

    try:
        return snapshot_download(local_files_only=True, **snapshot_kwargs)
    except Exception:
        try:
            return snapshot_download(local_files_only=False, **snapshot_kwargs)
        except Exception as exc:
            raise RuntimeError(
                f"Unable to resolve vision retrieval model {repo_or_path!r} from local cache or Hugging Face: {exc}"
            ) from exc


def _load_config_dict(resolved_model_path: str) -> dict[str, Any]:
    config_path = Path(resolved_model_path) / "config.json"
    if not config_path.exists():
        return {}
    try:
        return json.loads(config_path.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _normalize_http_root(base_url: str) -> str:
    return (base_url or "").strip().rstrip("/")


def _credential_fingerprint(token: str | None) -> str:
    """Distinguish credentials in a cache key without storing them.

    Two tokens resolving the same model name against one endpoint can see
    different snapshots (private mirrors, gated revisions), so the key must
    separate them — but a raw token in the key would leak into cache-path
    logs (the key is interpolated into release/eviction messages)."""
    if not token:
        return ""
    return hashlib.sha256(str(token).encode("utf-8")).hexdigest()[:16]


def _usage_tokens(payload: dict[str, Any]) -> int:
    usage = payload.get("usage")
    if isinstance(usage, dict):
        for key in ("total_tokens", "prompt_tokens"):
            value = usage.get(key)
            if isinstance(value, int):
                return value
    total_tokens = payload.get("total_tokens")
    if isinstance(total_tokens, int):
        return total_tokens
    return 0


def _resolve_module_attr(module_name: str, attr_name: str):
    module = importlib.import_module(module_name)
    if not hasattr(module, attr_name):
        raise RuntimeError(
            f"{module_name}.{attr_name} is not available in the current environment. "
            "Install or upgrade the required model runtime before using this model family."
        )
    return getattr(module, attr_name)


def _load_local_model(
    model_class,
    resolved_model_path: str,
    *,
    token: str | None,
    endpoint: str,
    device: torch.device,
    dtype: torch.dtype,
    trust_remote_code: bool = False,
):
    model_kwargs = {
        "torch_dtype": dtype,
        "device_map": "cuda:0" if device.type == "cuda" else None,
        "local_files_only": True,
        "token": token,
    }
    if trust_remote_code:
        model_kwargs["trust_remote_code"] = True

    try:
        adapter_config_path = Path(resolved_model_path) / "adapter_config.json"
        if not adapter_config_path.exists():
            raise FileNotFoundError(adapter_config_path)
        from peft import PeftConfig, PeftModel
        peft_config = PeftConfig.from_pretrained(
            resolved_model_path,
            local_files_only=True,
            token=token,
        )
        base_model_path = _resolve_snapshot_path(
            peft_config.base_model_name_or_path,
            token=token,
            endpoint=endpoint,
        )
        model = model_class.from_pretrained(base_model_path, **model_kwargs)
        model = PeftModel.from_pretrained(
            model,
            resolved_model_path,
            local_files_only=True,
            token=token,
        )
        if hasattr(model, "merge_and_unload"):
            # Folds the adapter into the weights and returns a plain model with
            # no `peft_config`, so what loaded can no longer be read off the
            # object — it is recorded here instead, while we still know.
            model = model.merge_and_unload()
        record_load(resolved_model_path, adapter_loaded=True, adapter_path=resolved_model_path)
    except Exception as adapter_error:
        # Falling back to the base model is deliberate (a plain model directory
        # has no adapter), but it must never be SILENT: an unreadable adapter
        # would otherwise be measured as if it were the fine-tune.
        model = model_class.from_pretrained(resolved_model_path, **model_kwargs)
        record_load(resolved_model_path, adapter_loaded=False, reason=f"{type(adapter_error).__name__}: {adapter_error}")

    model.eval()
    if device.type != "cuda":
        model.to(device)
    return model


def _load_local_processor(
    processor_class,
    resolved_model_path: str,
    *,
    token: str | None,
    trust_remote_code: bool = False,
):
    processor_kwargs = {"local_files_only": True, "token": token}
    if trust_remote_code:
        processor_kwargs["trust_remote_code"] = True
    return processor_class.from_pretrained(resolved_model_path, **processor_kwargs)


def _move_batch_to_device(batch: Any, device: torch.device):
    if hasattr(batch, "to"):
        return batch.to(device)
    if isinstance(batch, dict):
        return {key: value.to(device) if hasattr(value, "to") else value for key, value in batch.items()}
    return batch


def _call_processor_method(processor: Any, method_name: str, **kwargs):
    method = getattr(processor, method_name)
    try:
        return method(**kwargs)
    except TypeError:
        if len(kwargs) != 1:
            raise
        return method(next(iter(kwargs.values())))


def _extract_tensor(output: Any) -> torch.Tensor:
    if isinstance(output, torch.Tensor):
        return output
    for attr_name in ("embeddings", "last_hidden_state", "data"):
        value = getattr(output, attr_name, None)
        if isinstance(value, torch.Tensor):
            return value
    if isinstance(output, (list, tuple)):
        for item in output:
            if isinstance(item, torch.Tensor):
                return item
    raise TypeError(f"Unable to extract an embedding tensor from output type {type(output)!r}")


def _materialize_image_data_url(image: Any) -> str:
    if isinstance(image, Image.Image):
        pil_image = image
        close_after = False
    else:
        pil_image = Image.open(BytesIO(bytes(image)))
        close_after = True

    try:
        if pil_image.mode not in ("RGB", "L"):
            pil_image = pil_image.convert("RGB")
        with BytesIO() as buffer:
            pil_image.save(buffer, format="PNG")
            encoded = base64.b64encode(buffer.getvalue()).decode("utf-8")
        return f"data:image/png;base64,{encoded}"
    finally:
        if close_after:
            pil_image.close()


class _LocalVisionAdapter(ABC):
    @classmethod
    @abstractmethod
    def matches(cls, model_name: str, resolved_model_path: str, config_dict: dict[str, Any]) -> bool:
        raise NotImplementedError

    @classmethod
    @abstractmethod
    def load(
        cls,
        model_name: str,
        resolved_model_path: str,
        *,
        token: str | None,
        endpoint: str,
        device: torch.device,
        dtype: torch.dtype,
    ) -> tuple[Any, Any]:
        raise NotImplementedError

    @classmethod
    @abstractmethod
    def encode_visual_pages(
        cls,
        model: Any,
        processor: Any,
        device: torch.device,
        images: list[Any],
    ) -> list[np.ndarray]:
        raise NotImplementedError

    @classmethod
    @abstractmethod
    def encode_visual_query(
        cls,
        model: Any,
        processor: Any,
        device: torch.device,
        query: str,
    ) -> np.ndarray:
        raise NotImplementedError


class _JinaEmbeddingsV4Adapter(_LocalVisionAdapter):
    @classmethod
    def matches(cls, model_name: str, resolved_model_path: str, config_dict: dict[str, Any]) -> bool:
        lower_name = model_name.lower()
        return "jina-embeddings-v4" in lower_name

    @classmethod
    def load(
        cls,
        model_name: str,
        resolved_model_path: str,
        *,
        token: str | None,
        endpoint: str,
        device: torch.device,
        dtype: torch.dtype,
    ) -> tuple[Any, Any]:
        model = _load_local_model(
            AutoModel,
            resolved_model_path,
            token=token,
            endpoint=endpoint,
            device=device,
            dtype=dtype,
            trust_remote_code=True,
        )
        return model, None

    @classmethod
    def encode_visual_pages(
        cls,
        model: Any,
        processor: Any,
        device: torch.device,
        images: list[Any],
    ) -> list[np.ndarray]:
        embeddings = model.encode_image(
            images=images,
            task="retrieval",
            return_multivector=True,
            return_numpy=True,
        )
        return [Base._strip_zero_tokens(np.asarray(embedding, dtype=np.float32)) for embedding in embeddings]

    @classmethod
    def encode_visual_query(
        cls,
        model: Any,
        processor: Any,
        device: torch.device,
        query: str,
    ) -> np.ndarray:
        embedding = model.encode_text(
            texts=[query],
            task="retrieval",
            prompt_name="query",
            return_multivector=True,
            return_numpy=True,
        )[0]
        return Base._strip_zero_tokens(np.asarray(embedding, dtype=np.float32))


# Invariant 206: how a jina-embeddings-v4 page multivector is laid out. The image
# processor values are the model's preprocessor_config.json (Qwen2VLImageProcessor);
# the template "<|im_start|>user\n<|vision_start|>…<|vision_end|>Describe the image.<|im_end|>\n"
# tokenizes to 4 tokens before the patches and 7 after. Measured on stored production
# points for the local model and the HuggingFace retrieval runtime (2026-10-25).
_JINA_V4_IMAGE_PROCESSOR = {"patch_size": 14, "merge_size": 2, "min_pixels": 3136, "max_pixels": 602112}
_JINA_V4_TEMPLATE_PREFIX_TOKENS = 4
_JINA_V4_TEMPLATE_SUFFIX_TOKENS = 7


def jina_v4_patch_layout(image_width: int, image_height: int, num_tokens: int):
    from rag.utils.patch_grounding import qwen2vl_patch_layout

    return qwen2vl_patch_layout(
        image_width,
        image_height,
        num_tokens,
        prefix=_JINA_V4_TEMPLATE_PREFIX_TOKENS,
        suffix=_JINA_V4_TEMPLATE_SUFFIX_TOKENS,
        **_JINA_V4_IMAGE_PROCESSOR,
    )


class _NemotronColEmbedAdapter(_LocalVisionAdapter):
    """Nemotron-Embed / ColBERT-family retrieval via forward_images / forward_queries."""

    @classmethod
    def matches(cls, model_name: str, resolved_model_path: str, config_dict: dict[str, Any]) -> bool:
        lower_name = model_name.lower()
        model_type = str(config_dict.get("model_type") or "").lower()
        return "nemotron-colembed" in lower_name or "qwen3_vl_nemotron_embed" in model_type

    @classmethod
    def load(
        cls,
        model_name: str,
        resolved_model_path: str,
        *,
        token: str | None,
        endpoint: str,
        device: torch.device,
        dtype: torch.dtype,
    ) -> tuple[Any, Any]:
        model = _load_local_model(
            AutoModel,
            resolved_model_path,
            token=token,
            endpoint=endpoint,
            device=device,
            dtype=dtype,
            trust_remote_code=True,
        )
        return model, None

    @classmethod
    def encode_visual_pages(
        cls,
        model: Any,
        processor: Any,
        device: torch.device,
        images: list[Any],
    ) -> list[np.ndarray]:
        embeddings = model.forward_images(images, batch_size=len(images))
        return [Base._strip_zero_tokens(np.asarray(embedding, dtype=np.float32)) for embedding in embeddings]

    @classmethod
    def encode_visual_query(
        cls,
        model: Any,
        processor: Any,
        device: torch.device,
        query: str,
    ) -> np.ndarray:
        embedding = model.forward_queries([query], batch_size=1)[0]
        return Base._strip_zero_tokens(np.asarray(embedding, dtype=np.float32))


class _TransformersRetrievalAdapter(_LocalVisionAdapter):
    _MODEL_TYPES = {
        "colpali": ("ColPaliForRetrieval", "ColPaliProcessor"),
        "colqwen2": ("ColQwen2ForRetrieval", "ColQwen2Processor"),
        "colmodernvbert": ("ColModernVBertForRetrieval", "ColModernVBertProcessor"),
    }

    @classmethod
    def _resolve_class_names(cls, model_name: str, config_dict: dict[str, Any]) -> tuple[str, str] | None:
        model_type = str(config_dict.get("model_type") or "").lower()
        if model_type in cls._MODEL_TYPES:
            return cls._MODEL_TYPES[model_type]
        lower_name = model_name.lower()
        if lower_name.endswith("-hf") and "colpali" in lower_name:
            return cls._MODEL_TYPES["colpali"]
        if lower_name.endswith("-hf") and "colmodernvbert" in lower_name:
            return cls._MODEL_TYPES["colmodernvbert"]
        return None

    @classmethod
    def matches(cls, model_name: str, resolved_model_path: str, config_dict: dict[str, Any]) -> bool:
        return cls._resolve_class_names(model_name, config_dict) is not None

    @classmethod
    def load(
        cls,
        model_name: str,
        resolved_model_path: str,
        *,
        token: str | None,
        endpoint: str,
        device: torch.device,
        dtype: torch.dtype,
    ) -> tuple[Any, Any]:
        config_dict = _load_config_dict(resolved_model_path)
        resolved = cls._resolve_class_names(model_name, config_dict)
        if resolved is None:
            raise RuntimeError(f"Unsupported Transformers vision retrieval model: {resolved_model_path}")
        model_class_name, processor_class_name = resolved
        model_class = _resolve_module_attr("transformers", model_class_name)
        processor_class = _resolve_module_attr("transformers", processor_class_name)
        model = _load_local_model(
            model_class,
            resolved_model_path,
            token=token,
            endpoint=endpoint,
            device=device,
            dtype=dtype,
        )
        processor = _load_local_processor(processor_class, resolved_model_path, token=token)
        return model, processor

    @classmethod
    def encode_visual_pages(
        cls,
        model: Any,
        processor: Any,
        device: torch.device,
        images: list[Any],
    ) -> list[np.ndarray]:
        batch = _call_processor_method(processor, "process_images", images=images)
        batch = _move_batch_to_device(batch, device)
        embeddings = _extract_tensor(model(**batch))
        return [Base._strip_zero_tokens(Base._to_numpy(embedding)) for embedding in embeddings]

    @classmethod
    def encode_visual_query(
        cls,
        model: Any,
        processor: Any,
        device: torch.device,
        query: str,
    ) -> np.ndarray:
        batch = _call_processor_method(processor, "process_queries", queries=[query])
        batch = _move_batch_to_device(batch, device)
        embedding = _extract_tensor(model(**batch))[0]
        return Base._strip_zero_tokens(Base._to_numpy(embedding))


class _ColPaliEngineAdapter(_LocalVisionAdapter):
    """ColPali / ColQwen2 / ColModernBERT via colpali-engine with peft adapters.

    Mutates model-level ``mask_non_image_embeddings`` and ``rope_deltas``
    per-encoding-mode. The model is a process-wide singleton, so all encoding
    calls must be serialised through a module-level lock to prevent concurrent
    encoder-mode switches from corrupting in-flight embeddings.
    """

    _lock = threading.Lock()

    _FAMILY_RULES = (
        (("colqwen3.5", "colqwen3_5", "qwen3_5"), ("ColQwen3_5", "ColQwen3_5Processor")),
        (("colqwen3", "colqwen3_0"), ("ColQwen3", "ColQwen3Processor")),
        (("colqwen2.5omni", "colqwen2_5omni"), ("ColQwen2_5Omni", "ColQwen2_5OmniProcessor")),
        (("colqwen2.5", "colqwen2_5"), ("ColQwen2_5", "ColQwen2_5_Processor")),
        (("colqwen2", "colqwen2_0"), ("ColQwen2", "ColQwen2Processor")),
        (("colmodernvbert",), ("ColModernVBert", "ColModernVBertProcessor")),
        (("colpali",), ("ColPali", "ColPaliProcessor")),
    )

    @classmethod
    def _resolve_class_names(cls, model_name: str, config_dict: dict[str, Any]) -> tuple[str, str] | None:
        candidates = [model_name.lower()]
        model_type = str(config_dict.get("model_type") or "").lower()
        if model_type:
            candidates.append(model_type)
        architectures = config_dict.get("architectures") or []
        candidates.extend(str(architecture).lower() for architecture in architectures)
        for aliases, class_names in cls._FAMILY_RULES:
            if any(alias in candidate for alias in aliases for candidate in candidates):
                return class_names
        return None

    @classmethod
    def _patch_model_for_pages(cls, model: Any):
        previous = (getattr(model, "mask_non_image_embeddings", None) if hasattr(model, "mask_non_image_embeddings") else None)
        if hasattr(model, "mask_non_image_embeddings"):
            model.mask_non_image_embeddings = True
        return previous

    @classmethod
    def _restore_model_after_pages(cls, model: Any, previous):
        if hasattr(model, "mask_non_image_embeddings"):
            model.mask_non_image_embeddings = previous

    @classmethod
    def _patch_model_for_query(cls, model: Any):
        previous = (getattr(model, "rope_deltas", None) if hasattr(model, "rope_deltas") else None)
        if hasattr(model, "rope_deltas"):
            model.rope_deltas = None
        return previous

    @classmethod
    def _restore_model_after_query(cls, model: Any, previous):
        if hasattr(model, "rope_deltas"):
            model.rope_deltas = previous

    @classmethod
    def matches(cls, model_name: str, resolved_model_path: str, config_dict: dict[str, Any]) -> bool:
        return cls._resolve_class_names(model_name, config_dict) is not None

    @classmethod
    def load(
        cls,
        model_name: str,
        resolved_model_path: str,
        *,
        token: str | None,
        endpoint: str,
        device: torch.device,
        dtype: torch.dtype,
    ) -> tuple[Any, Any]:
        config_dict = _load_config_dict(resolved_model_path)
        resolved = cls._resolve_class_names(model_name, config_dict)
        if resolved is None:
            raise RuntimeError(f"Unsupported ColPali-family vision retrieval model: {resolved_model_path}")
        model_class_name, processor_class_name = resolved
        model_class = _resolve_module_attr("colpali_engine.models", model_class_name)
        processor_class = _resolve_module_attr("colpali_engine.models", processor_class_name)
        model = _load_local_model(
            model_class,
            resolved_model_path,
            token=token,
            endpoint=endpoint,
            device=device,
            dtype=dtype,
        )
        processor = _load_local_processor(processor_class, resolved_model_path, token=token)
        return model, processor

    @classmethod
    def encode_visual_pages(
        cls,
        model: Any,
        processor: Any,
        device: torch.device,
        images: list[Any],
    ) -> list[np.ndarray]:
        batch = _call_processor_method(processor, "process_images", images=images)
        batch = _move_batch_to_device(batch, device)
        with cls._lock:
            previous = cls._patch_model_for_pages(model)
            try:
                embeddings = _extract_tensor(model(**batch))
            finally:
                cls._restore_model_after_pages(model, previous)
        return [Base._strip_zero_tokens(Base._to_numpy(embedding)) for embedding in embeddings]

    @classmethod
    def encode_visual_query(
        cls,
        model: Any,
        processor: Any,
        device: torch.device,
        query: str,
    ) -> np.ndarray:
        batch = _call_processor_method(processor, "process_queries", queries=[query])
        batch = _move_batch_to_device(batch, device)
        with cls._lock:
            previous = cls._patch_model_for_query(model)
            try:
                embedding = _extract_tensor(model(**batch))[0]
            finally:
                cls._restore_model_after_query(model, previous)
        return Base._strip_zero_tokens(Base._to_numpy(embedding))


_LOCAL_HF_ADAPTERS: tuple[type[_LocalVisionAdapter], ...] = (
    _JinaEmbeddingsV4Adapter,
    _NemotronColEmbedAdapter,
    _TransformersRetrievalAdapter,
    _ColPaliEngineAdapter,
)


class _RemoteVisionProfile(ABC):
    PROFILE_NAME = ""

    @classmethod
    @abstractmethod
    def matches(cls, model_name: str) -> bool:
        raise NotImplementedError

    @classmethod
    def format_query(cls, query: str) -> str:
        return query

    @classmethod
    def build_image_message(cls, image_url: str) -> list[dict[str, Any]]:
        return [{"type": "image_url", "image_url": {"url": image_url}}]

    @classmethod
    def validate_multivector(cls, multivector: np.ndarray, *, source: str) -> None:
        return None


class _JinaEmbeddingsV4RemoteProfile(_RemoteVisionProfile):
    PROFILE_NAME = JINA_V4_RETRIEVAL_PROFILE
    EXPECTED_LATE_INTERACTION_DIM = 128

    @classmethod
    def matches(cls, model_name: str) -> bool:
        return is_jina_v4_retrieval_profile(None, model_name)

    @classmethod
    def format_query(cls, query: str) -> str:
        return format_retrieval_text(query, mode="query")

    @classmethod
    def build_image_message(cls, image_url: str) -> list[dict[str, Any]]:
        return [
            {"type": "image_url", "image_url": {"url": image_url}},
            {"type": "text", "text": "Describe the image."},
        ]

    @classmethod
    def validate_multivector(cls, multivector: np.ndarray, *, source: str) -> None:
        if multivector.ndim != 2 or multivector.size == 0:
            return None
        if multivector.shape[1] == cls.EXPECTED_LATE_INTERACTION_DIM:
            return None
        raise RuntimeError(
            "Remote Jina v4 vision retrieval requires 128-d late-interaction multivectors, "
            f"but {source} encoding returned {multivector.shape[1]} dims. "
            "Jina's official model docs say multivector embeddings should use the HuggingFace model directly; "
            "the vLLM retrieval runtime exposes 2048-d token embeddings instead."
        )


class _DefaultRemoteVisionProfile(_RemoteVisionProfile):
    @classmethod
    def matches(cls, model_name: str) -> bool:
        return True


_REMOTE_VISION_PROFILES: tuple[type[_RemoteVisionProfile], ...] = (
    _JinaEmbeddingsV4RemoteProfile,
    _DefaultRemoteVisionProfile,
)

_REMOTE_VISION_PROFILE_BY_NAME = {
    profile.PROFILE_NAME: profile for profile in _REMOTE_VISION_PROFILES if profile.PROFILE_NAME
}


class Base(ABC):
    def __init__(self, key, model_name, **kwargs):
        pass

    def patch_layout(self, image_width: int, image_height: int, num_tokens: int):
        """The exact patch layout of a stored page multivector, or None when the
        model's layout has not been measured (invariant 206: no grounding then)."""
        return None

    @staticmethod
    def _to_numpy(tensor: torch.Tensor) -> np.ndarray:
        return tensor.detach().float().cpu().numpy()

    @staticmethod
    def _strip_zero_tokens(embedding: np.ndarray) -> np.ndarray:
        norms = np.linalg.norm(embedding, axis=1)
        valid = embedding[norms > 0]
        return valid if len(valid) > 0 else embedding

    @staticmethod
    def _normalize_multivector(multivector: np.ndarray | list[list[float]]) -> np.ndarray:
        arr = np.asarray(multivector, dtype=np.float32)
        if arr.ndim != 2:
            raise ValueError(f"Expected 2D multivector, got shape {arr.shape}")
        if arr.size == 0:
            return arr
        arr = Base._strip_zero_tokens(arr)
        norms = np.linalg.norm(arr, axis=1, keepdims=True)
        return arr / np.maximum(norms, 1e-12)

    @classmethod
    def maxsim_score(
        cls,
        query_multivector: np.ndarray | list[list[float]],
        doc_multivector: np.ndarray | list[list[float]],
    ) -> float:
        query_arr = cls._normalize_multivector(query_multivector)
        doc_arr = cls._normalize_multivector(doc_multivector)
        if query_arr.size == 0 or doc_arr.size == 0:
            return 0.0
        similarities = query_arr @ doc_arr.T
        return float(similarities.max(axis=1).sum())

    def pool_multivector(self, multivector: np.ndarray | list[list[float]]) -> list[float]:
        arr = np.asarray(multivector, dtype=np.float32)
        if arr.ndim != 2:
            raise ValueError(f"Expected 2D multivector, got shape {arr.shape}")
        if arr.shape[0] == 0:
            return []
        norms = np.linalg.norm(arr, axis=1)
        valid = arr[norms > 0]
        if len(valid) == 0:
            valid = arr
        pooled = valid.mean(axis=0)
        denom = np.linalg.norm(pooled)
        if denom > 0:
            pooled = pooled / denom
        return pooled.astype(np.float32).tolist()

    def pool_multivector_rows(self, multivector: np.ndarray | list[list[float]], max_rows: int = 32) -> np.ndarray:
        arr = np.asarray(multivector, dtype=np.float32)
        if arr.ndim != 2:
            raise ValueError(f"Expected 2D multivector, got shape {arr.shape}")
        n_tokens = arr.shape[0]
        if n_tokens == 0:
            return arr
        if n_tokens <= max_rows:
            norms = np.linalg.norm(arr, axis=1, keepdims=True)
            return arr / np.maximum(norms, 1e-12)
        group_size = n_tokens / max_rows
        rows = []
        for i in range(max_rows):
            start = int(round(i * group_size))
            end = int(round((i + 1) * group_size))
            end = max(end, start + 1)
            row_mean = arr[start:min(end, n_tokens)].mean(axis=0)
            norm = np.linalg.norm(row_mean)
            if norm > 0:
                row_mean = row_mean / norm
            rows.append(row_mean)
        return np.array(rows, dtype=np.float32)

    def pool_multivector_toolkit(
        self,
        multivector: np.ndarray | list[list[float]],
        *,
        strategy: str = "auto",
        max_rows: int = 32,
        model_name: str = "",
    ) -> np.ndarray:
        """Pool a multivector using visual-rag-toolkit strategies with built-in fallback.

        Strategies:
            auto      — select based on model_name (gaussian for ColQwen, conv1d for ColPali,
                        tile_mean for ColSmol, row_mean for everything else)
            row_mean  — adaptive row-mean pooling (built-in, no toolkit needed)
            gaussian  — weighted same-length Gaussian smoothing over row-mean vectors
            conv1d    — Conv1D sliding-window over row-mean vectors (adds boundary vectors)
            tile_mean — tile-level mean for ColSmol-style tile grids
        """
        from rag.utils.vision_rag import (
            VISION_POOL_AUTO, VISION_POOL_ROW_MEAN, VISION_POOL_GAUSSIAN,
            VISION_POOL_CONV1D, VISION_POOL_TILE_MEAN, is_toolkit_available,
        )

        arr = np.asarray(multivector, dtype=np.float32)
        if arr.ndim != 2 or arr.shape[0] == 0:
            return self.pool_multivector_rows(arr, max_rows=max_rows)

        resolved = strategy
        if resolved == VISION_POOL_AUTO:
            resolved = self._auto_pool_strategy(model_name)

        # Fast path: built-in row_mean needs no toolkit
        if resolved == VISION_POOL_ROW_MEAN or not is_toolkit_available():
            return self.pool_multivector_rows(arr, max_rows=max_rows)

        try:
            if resolved == VISION_POOL_GAUSSIAN:
                return self._toolkit_gaussian_pool(arr, max_rows=max_rows)
            elif resolved == VISION_POOL_CONV1D:
                return self._toolkit_conv1d_pool(arr, max_rows=max_rows)
            elif resolved == VISION_POOL_TILE_MEAN:
                return self._toolkit_tile_mean_pool(arr)
            else:
                return self.pool_multivector_rows(arr, max_rows=max_rows)
        except Exception:
            logging.getLogger(__name__).warning(
                "Toolkit pooling (%s) failed, falling back to row_mean", resolved, exc_info=True,
            )
            return self.pool_multivector_rows(arr, max_rows=max_rows)

    @staticmethod
    def _auto_pool_strategy(model_name: str) -> str:
        from rag.utils.vision_rag import (
            VISION_POOL_ROW_MEAN, VISION_POOL_GAUSSIAN, VISION_POOL_CONV1D, VISION_POOL_TILE_MEAN,
        )
        name = (model_name or "").lower()
        if any(tag in name for tag in ("colqwen", "qwen2-vl", "qwen2.5-vl", "qwen3-vl")):
            return VISION_POOL_GAUSSIAN
        if "colpali" in name:
            return VISION_POOL_CONV1D
        if "colsmol" in name or "smolvlm" in name:
            return VISION_POOL_TILE_MEAN
        return VISION_POOL_ROW_MEAN

    def _toolkit_gaussian_pool(self, arr: np.ndarray, *, max_rows: int = 32) -> np.ndarray:
        """Gaussian-weighted smoothing over adaptive row-mean vectors (best for ColQwen)."""
        from visual_rag.embedding.pooling import weighted_row_smoothing_same_length
        # First get row-mean vectors at target_rows resolution
        row_vectors = self.pool_multivector_rows(arr, max_rows=max_rows)
        # Apply Gaussian smoothing (same-length, preserves row count)
        smoothed = weighted_row_smoothing_same_length(
            row_vectors, window_size=3, kernel="gaussian",
        )
        return self._normalize_multivector(smoothed)

    def _toolkit_conv1d_pool(self, arr: np.ndarray, *, max_rows: int = 32) -> np.ndarray:
        """Conv1D sliding-window pooling over row-mean vectors (best for ColPali)."""
        from visual_rag.embedding.pooling import colpali_experimental_pooling_from_rows
        # First get row-mean vectors
        row_vectors = self.pool_multivector_rows(arr, max_rows=max_rows)
        # Conv1D adds boundary vectors (N→N+2 for window_size=3)
        pooled = colpali_experimental_pooling_from_rows(row_vectors, window_size=3)
        return self._normalize_multivector(pooled)

    def _toolkit_tile_mean_pool(self, arr: np.ndarray) -> np.ndarray:
        """Tile-level mean pooling for ColSmol-style architectures."""
        from visual_rag.embedding.pooling import tile_level_mean_pooling
        n_tokens = arr.shape[0]
        patches_per_tile = 64
        num_tiles = max(1, (n_tokens + patches_per_tile - 1) // patches_per_tile)
        pooled = tile_level_mean_pooling(arr, num_tiles=num_tiles, patches_per_tile=patches_per_tile)
        return self._normalize_multivector(pooled)

    @abstractmethod
    def encode_visual_pages(self, images: list[Any]) -> tuple[list[np.ndarray], int]:
        raise NotImplementedError

    @abstractmethod
    def encode_visual_query(self, query: str) -> tuple[np.ndarray, int]:
        raise NotImplementedError

    def check_available(self):
        return True, ""

    def score_query_to_multivectors(
        self,
        query: str,
        multivectors: list[np.ndarray | list[list[float]]],
    ) -> tuple[np.ndarray, int]:
        if not multivectors:
            return np.array([], dtype=np.float32), 0
        query_multivector, used_tokens = self.encode_visual_query(query)
        scores = np.array(
            [self.maxsim_score(query_multivector, multivector) for multivector in multivectors],
            dtype=np.float32,
        )
        return scores, used_tokens

    def score_query_images(self, query: str, images: list[Any]) -> tuple[np.ndarray, int]:
        if not images:
            return np.array([], dtype=np.float32), 0
        query_multivector, query_tokens = self.encode_visual_query(query)
        page_multivectors, page_tokens = self.encode_visual_pages(images)
        scores = np.array(
            [self.maxsim_score(query_multivector, page_multivector) for page_multivector in page_multivectors],
            dtype=np.float32,
        )
        return scores, query_tokens + page_tokens


@dataclass
class _CachedVisionResources:
    adapter: type[_LocalVisionAdapter] | None
    model: Any | None
    processor: Any | None
    device: torch.device | None
    # What the loader resolved for THESE weights, taken from the mailbox at load
    # time. Bound to the entry because a path is not an identity: the cache holds
    # an entry per model NAME, and several names can resolve to one snapshot, so
    # a path-keyed record could only ever describe whichever loaded last.
    model_path: str = ""
    identity: dict | None = None
    active_users: int = 0
    generation: int = 0
    eviction_timer: threading.Timer | None = None

    def resources(self) -> tuple[type[_LocalVisionAdapter], Any, Any, torch.device]:
        if self.adapter is None or self.model is None or self.processor is None or self.device is None:
            raise RuntimeError("Vision retrieval cache entry was disposed while in use.")
        return self.adapter, self.model, self.processor, self.device


class HuggingFaceVisionRetrieval(Base):
    _FACTORY_NAME = ["HuggingFace"]

    _CACHE_TTL_ENV = "RAGFLOW_HF_VISION_CACHE_TTL_SECONDS"
    _DEFAULT_CACHE_TTL_SECONDS = 300.0
    # Key: (class, model name, normalized endpoint, credential fingerprint).
    # The endpoint/credential legs matter: the same model NAME against two
    # different mirrors resolves different snapshots, and sharing one entry
    # would serve tenant B the weights tenant A loaded (codex review
    # 2026-08-10). cache_key[1] stays the model name for log messages.
    _instances: dict[tuple[str, ...], _CachedVisionResources] = {}
    _lock = threading.Lock()

    def __init__(self, key, model_name, base_url="", **kwargs):
        self.model_name = model_name
        self.base_url = (base_url or "").strip()
        self.hf_token = _hf_token(key)
        self.logger = logging.getLogger("ragflow.vision_retrieval")
        self.profile = normalize_profile_name(kwargs.get("profile"))
        self.remote_runtime = None
        if should_use_remote_huggingface_runtime(
            self.profile,
            model_name=model_name,
            base_url=self.base_url,
        ):
            self.remote_runtime = HuggingFaceRetrievalRuntimeClient(
                key=key,
                model_name=model_name,
                base_url=self.base_url,
            )
            self.adapter = None
            self.model = None
            self.processor = None
            self.device = None
        else:
            # Local resources live only in the process cache. Keeping a second
            # strong reference on every wrapper instance would prevent idle
            # eviction from actually returning model memory to CUDA.
            self.adapter = None
            self.model = None
            self.processor = None
            self.device = None
            with self._local_resources():
                pass

    def patch_layout(self, image_width: int, image_height: int, num_tokens: int):
        # Same model and template on the local path and the retrieval runtime; needs no loaded model. The name test
        # is the local adapter's own (`_JinaEmbeddingsV4Adapter.matches`); the token-count check guards the rest.
        if is_jina_v4_retrieval_profile(self.profile, self.model_name) or "jina-embeddings-v4" in (self.model_name or "").lower():
            return jina_v4_patch_layout(image_width, image_height, num_tokens)
        return None

    @classmethod
    def _resolve_adapter(cls, model_name: str, resolved_model_path: str, config_dict: dict[str, Any]) -> type[_LocalVisionAdapter]:
        for adapter in _LOCAL_HF_ADAPTERS:
            if adapter.matches(model_name, resolved_model_path, config_dict):
                return adapter
        raise RuntimeError(
            f"Unable to determine a HuggingFace vision retrieval adapter for {model_name!r}. "
            "Use a supported late-interaction family or serve the model through VLLM."
        )

    @classmethod
    def _cache_ttl_seconds(cls) -> float:
        raw_value = os.getenv(cls._CACHE_TTL_ENV, "").strip()
        if not raw_value:
            return cls._DEFAULT_CACHE_TTL_SECONDS
        try:
            ttl_seconds = float(raw_value)
        except ValueError:
            logging.getLogger("ragflow.vision_retrieval").warning(
                "Invalid %s=%r; using default %.0fs.",
                cls._CACHE_TTL_ENV,
                raw_value,
                cls._DEFAULT_CACHE_TTL_SECONDS,
            )
            return cls._DEFAULT_CACHE_TTL_SECONDS
        if not math.isfinite(ttl_seconds):
            logging.getLogger("ragflow.vision_retrieval").warning(
                "Non-finite %s=%r; using default %.0fs.",
                cls._CACHE_TTL_ENV,
                raw_value,
                cls._DEFAULT_CACHE_TTL_SECONDS,
            )
            return cls._DEFAULT_CACHE_TTL_SECONDS
        return ttl_seconds

    @classmethod
    def _load_cache_entry(cls, model_name: str, *, base_url: str = "", token: str | None = None) -> _CachedVisionResources:
        device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
        dtype = torch.bfloat16 if device.type == "cuda" else torch.float32
        resolved_model_path = _resolve_snapshot_path(model_name, token=token, endpoint=base_url)
        config_dict = _load_config_dict(resolved_model_path)
        adapter = cls._resolve_adapter(model_name, resolved_model_path, config_dict)
        try:
            model, processor = adapter.load(
                model_name,
                resolved_model_path,
                token=token,
                endpoint=base_url,
                device=device,
                dtype=dtype,
            )
        except BaseException:
            # The loader records the moment it knows what it loaded, which is
            # before this call returns — `model.eval()` and the processor load
            # both come after. Clear the mailbox so a half-finished load leaves
            # nothing behind for the next one to pick up. `BaseException`, not
            # `Exception`: a cancelled or interrupted load must not leave a
            # record either.
            take_load(resolved_model_path)
            raise
        return _CachedVisionResources(
            adapter=adapter,
            model=model,
            processor=processor,
            device=device,
            model_path=resolved_model_path,
            identity=take_load(resolved_model_path),
        )

    @classmethod
    def _acquire_cache_entry(
        cls,
        model_name: str,
        *,
        base_url: str = "",
        token: str | None = None,
    ) -> tuple[tuple[str, ...], _CachedVisionResources]:
        cache_key = (cls.__name__, model_name, _normalize_http_root(base_url), _credential_fingerprint(token))
        with cls._lock:
            entry = cls._instances.get(cache_key)
            if entry is None:
                entry = cls._load_cache_entry(model_name, base_url=base_url, token=token)
                cls._instances[cache_key] = entry
            if entry.eviction_timer is not None:
                entry.eviction_timer.cancel()
                entry.eviction_timer = None
            # Every acquire invalidates an older idle timer, including a
            # callback that was already queued before Timer.cancel().
            entry.generation += 1
            entry.active_users += 1
            return cache_key, entry

    @classmethod
    def _dispose_cache_entry(cls, cache_key: tuple[str, ...], entry: _CachedVisionResources) -> None:
        # No load-record cleanup here, or anywhere: identity lives on the entry
        # (`entry.identity`), so it is disposed along with the weights it
        # describes. Nothing global outlives them to be stale.
        device_type = entry.device.type if entry.device is not None else None
        entry.eviction_timer = None
        entry.adapter = None
        entry.model = None
        entry.processor = None
        entry.device = None
        gc.collect()
        if device_type == "cuda" and torch.cuda.is_available():
            try:
                torch.cuda.empty_cache()
            except Exception:
                logging.getLogger("ragflow.vision_retrieval").warning(
                    "CUDA cache cleanup failed while evicting %s.",
                    cache_key[1],
                    exc_info=True,
                )
        logging.getLogger("ragflow.vision_retrieval").info(
            "Evicted idle local vision retrieval model %s from the process cache.",
            cache_key[1],
        )

    @classmethod
    def _evict_if_idle(
        cls,
        cache_key: tuple[str, ...],
        entry: _CachedVisionResources,
        generation: int,
    ) -> None:
        evicted_entry = None
        with cls._lock:
            current = cls._instances.get(cache_key)
            if current is not entry or entry.active_users != 0 or entry.generation != generation:
                return
            cls._instances.pop(cache_key, None)
            evicted_entry = entry
        cls._dispose_cache_entry(cache_key, evicted_entry)

    @classmethod
    def _release_cache_entry(cls, cache_key: tuple[str, ...], entry: _CachedVisionResources) -> None:
        evicted_entry = None
        with cls._lock:
            current = cls._instances.get(cache_key)
            if current is not entry:
                return
            if entry.active_users <= 0:
                raise RuntimeError(f"Vision retrieval cache entry {cache_key[1]!r} released without an active user.")
            entry.active_users -= 1
            entry.generation += 1
            if entry.active_users != 0:
                return

            ttl_seconds = cls._cache_ttl_seconds()
            if ttl_seconds < 0:
                return
            if ttl_seconds == 0:
                cls._instances.pop(cache_key, None)
                evicted_entry = entry
            else:
                generation = entry.generation
                timer = threading.Timer(
                    ttl_seconds,
                    cls._evict_if_idle,
                    args=(cache_key, entry, generation),
                )
                timer.daemon = True
                entry.eviction_timer = timer
                timer.start()
        if evicted_entry is not None:
            cls._dispose_cache_entry(cache_key, evicted_entry)

    @classmethod
    def evict_idle_models(cls) -> int:
        """Immediately evict every currently idle local vision model.

        Active encodes/reranks are never interrupted. The environment-controlled
        timer remains the normal lifecycle; this method is an operational/test
        escape hatch for reclaiming idle memory deterministically.
        """

        evicted: list[tuple[tuple[str, ...], _CachedVisionResources]] = []
        with cls._lock:
            for cache_key, entry in list(cls._instances.items()):
                if entry.active_users != 0:
                    continue
                if entry.eviction_timer is not None:
                    entry.eviction_timer.cancel()
                entry.generation += 1
                cls._instances.pop(cache_key, None)
                evicted.append((cache_key, entry))
        for cache_key, entry in evicted:
            cls._dispose_cache_entry(cache_key, entry)
        return len(evicted)

    @contextmanager
    def _local_resources(self):
        cls = type(self)
        cache_key, entry = cls._acquire_cache_entry(
            self.model_name,
            base_url=self.base_url,
            token=self.hf_token,
        )
        try:
            # Expose what the loader resolved for the weights now HELD. The
            # wrapper only knows the model NAME, so an attestation asking "which
            # weights are actually loaded?" would otherwise have nothing to read
            # — and reading it from a path-keyed global was the bug this
            # replaced (codex review 2026-08-01).
            self.resolved_model_path = entry.model_path
            self.loaded_identity = entry.identity
            yield entry.resources()
        finally:
            cls._release_cache_entry(cache_key, entry)

    def check_available(self):
        if self.remote_runtime is not None:
            from rag.utils.base64_image import test_image

            return self.remote_runtime.check_available(test_image)
        try:
            with self._local_resources():
                pass
        except Exception as e:
            return False, str(e)
        return True, ""

    @torch.inference_mode()
    def encode_visual_pages(self, images: list[Any]) -> tuple[list[np.ndarray], int]:
        if not images:
            return [], 0
        if self.remote_runtime is not None:
            return self.remote_runtime.encode_visual_pages(images)
        with self._local_resources() as (adapter, model, processor, device):
            return adapter.encode_visual_pages(model, processor, device, images), 0

    @torch.inference_mode()
    def encode_visual_query(self, query: str) -> tuple[np.ndarray, int]:
        if self.remote_runtime is not None:
            return self.remote_runtime.encode_visual_query(query)
        with self._local_resources() as (adapter, model, processor, device):
            return adapter.encode_visual_query(model, processor, device, query), 0


class RemoteVisionRetrieval(Base):
    _FACTORY_NAME = ["VLLM", "OpenAI-API-Compatible"]
    _DEFAULT_TIMEOUT_SECONDS = 60

    def __init__(self, key, model_name, base_url="", **kwargs):
        self.model_name = model_name
        self.base_url = (base_url or "").strip()
        self.root_url = _normalize_http_root(self.base_url)
        self.hf_token = _hf_token(key)
        self.logger = logging.getLogger("ragflow.vision_retrieval.remote")
        self.headers = {"Content-Type": "application/json"}
        if key and key != "x":
            self.headers["Authorization"] = f"Bearer {key}"
        self.profile_name = normalize_profile_name(kwargs.get("profile"))
        self.profile = self._resolve_profile(model_name, self.profile_name)

    @classmethod
    def _resolve_profile(cls, model_name: str, profile_name: str = "") -> type[_RemoteVisionProfile]:
        explicit = _REMOTE_VISION_PROFILE_BY_NAME.get(profile_name)
        if explicit is not None:
            return explicit
        for profile in _REMOTE_VISION_PROFILES:
            if profile.matches(model_name):
                return profile
        return _DefaultRemoteVisionProfile

    def _request_json(self, path: str, payload: dict[str, Any]) -> dict[str, Any]:
        if not self.root_url:
            raise ValueError("Vision retrieval server URL cannot be empty.")
        response = requests.post(
            f"{self.root_url}{path}",
            headers=self.headers,
            json=payload,
            timeout=self._DEFAULT_TIMEOUT_SECONDS,
        )
        response.raise_for_status()
        return response.json()

    @staticmethod
    def _parse_pooling_arrays(payload: dict[str, Any]) -> list[np.ndarray]:
        items = payload.get("data")
        if not isinstance(items, list):
            raise RuntimeError(f"Unexpected pooling response shape: {payload}")
        arrays: list[np.ndarray] = []
        for item in items:
            vector = item
            if isinstance(item, dict):
                vector = item.get("data", item.get("embedding"))
            arr = np.asarray(vector, dtype=np.float32)
            if arr.ndim != 2:
                raise RuntimeError(
                    "Vision retrieval models must return token embeddings. "
                    f"Received shape {arr.shape} from {payload.get('model', 'server response')}."
                )
            arrays.append(Base._normalize_multivector(arr))
        return arrays

    def _validate_multivectors(self, embeddings: list[np.ndarray], *, source: str) -> list[np.ndarray]:
        for embedding in embeddings:
            self.profile.validate_multivector(embedding, source=source)
        return embeddings

    def _encode_query_payload(self, query: str) -> dict[str, Any]:
        return {
            "model": self.model_name,
            "input": self.profile.format_query(query),
            "task": "token_embed",
            "encoding_format": "float",
        }

    def _encode_image_payload(self, image: Any) -> dict[str, Any]:
        image_url = _materialize_image_data_url(image)
        return {
            "model": self.model_name,
            "messages": [{"role": "user", "content": self.profile.build_image_message(image_url)}],
            "task": "token_embed",
            "encoding_format": "float",
        }

    def _score_payload(self, query: str, images: list[Any]) -> dict[str, Any]:
        content = []
        for image in images:
            content.extend(self.profile.build_image_message(_materialize_image_data_url(image)))
        return {
            "model": self.model_name,
            "text_1": self.profile.format_query(query),
            "text_2": {"content": content},
        }

    @staticmethod
    def _parse_score_response(payload: dict[str, Any], expected_count: int) -> np.ndarray:
        scores = np.zeros(expected_count, dtype=np.float32)
        results = payload.get("results")
        if isinstance(results, list):
            for item in results:
                index = item.get("index")
                value = item.get("relevance_score", item.get("score"))
                if isinstance(index, int) and value is not None and 0 <= index < len(scores):
                    scores[index] = float(value)
            return scores

        data = payload.get("data")
        if isinstance(data, list):
            for positional, item in enumerate(data):
                value = item
                target_index = positional
                if isinstance(item, dict):
                    value = item.get("score", item.get("relevance_score"))
                    declared_index = item.get("index")
                    if isinstance(declared_index, int):
                        target_index = declared_index
                if value is not None and 0 <= target_index < len(scores):
                    scores[target_index] = float(value)
            return scores

        if isinstance(payload.get("scores"), list):
            raw_scores = payload["scores"]
            return np.array(raw_scores[:expected_count], dtype=np.float32)

        raise RuntimeError(f"Unexpected score response shape: {payload}")

    def check_available(self):
        try:
            from rag.utils.base64_image import test_image

            query_embedding, _ = self.encode_visual_query("availability check")
            if query_embedding.shape[0] == 0:
                raise RuntimeError("Query encoding returned no token embeddings.")
            page_embeddings, _ = self.encode_visual_pages([test_image])
            if not page_embeddings or page_embeddings[0].shape[0] == 0:
                raise RuntimeError("Image encoding returned no token embeddings.")
        except Exception as e:
            return False, str(e)
        return True, ""

    def encode_visual_pages(self, images: list[Any]) -> tuple[list[np.ndarray], int]:
        if not images:
            return [], 0
        embeddings: list[np.ndarray] = []
        used_tokens = 0
        for image in images:
            payload = self._request_json("/pooling", self._encode_image_payload(image))
            embeddings.extend(self._validate_multivectors(self._parse_pooling_arrays(payload), source="image"))
            used_tokens += _usage_tokens(payload)
        return embeddings, used_tokens

    def encode_visual_query(self, query: str) -> tuple[np.ndarray, int]:
        payload = self._request_json("/pooling", self._encode_query_payload(query))
        embeddings = self._validate_multivectors(self._parse_pooling_arrays(payload), source="query")
        if not embeddings:
            raise RuntimeError("Vision retrieval query encoding returned no embeddings.")
        return embeddings[0], _usage_tokens(payload)

    def score_query_images_remote(self, query: str, images: list[Any]) -> tuple[np.ndarray, int]:
        if not images:
            return np.array([], dtype=np.float32), 0
        payload = self._request_json("/score", self._score_payload(query, images))
        return self._parse_score_response(payload, len(images)), _usage_tokens(payload)
