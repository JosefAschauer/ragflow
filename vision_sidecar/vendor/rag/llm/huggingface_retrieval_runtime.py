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

from io import BytesIO
from typing import Any
import base64

import numpy as np
import requests
from PIL import Image

from common.token_utils import num_tokens_from_string
from rag.llm.retrieval_runtime_profile import (
    format_retrieval_text,
    is_known_jina_v4_retrieval_model,
    uses_explicit_jina_v4_retrieval_profile,
)


DEFAULT_TIMEOUT_SECONDS = 120
EXPECTED_LATE_INTERACTION_DIM = 128


def should_use_remote_huggingface_runtime(
    profile_name: str | None,
    *,
    model_name: str | None = None,
    base_url: str = "",
) -> bool:
    if uses_explicit_jina_v4_retrieval_profile(profile_name):
        return True
    if not normalize_http_root(base_url):
        return False
    return is_known_jina_v4_retrieval_model(model_name)


def normalize_http_root(base_url: str) -> str:
    return (base_url or "").strip().rstrip("/")


def usage_tokens(payload: Any) -> int:
    usage = payload.get("usage") if isinstance(payload, dict) else None
    if isinstance(usage, dict):
        return int(usage.get("total_tokens") or usage.get("prompt_tokens") or 0)
    if isinstance(payload, dict):
        return int(payload.get("prompt_eval_count") or 0)
    return 0


def strip_zero_token_rows(embedding: np.ndarray) -> np.ndarray:
    norms = np.linalg.norm(embedding, axis=1)
    valid = embedding[norms > 0]
    return valid if len(valid) > 0 else embedding


def normalize_multivector(multivector: np.ndarray | list[list[float]]) -> np.ndarray:
    arr = np.asarray(multivector, dtype=np.float32)
    if arr.ndim != 2:
        raise ValueError(f"Expected 2D multivector, got shape {arr.shape}")
    if arr.size == 0:
        return arr
    arr = strip_zero_token_rows(arr)
    norms = np.linalg.norm(arr, axis=1, keepdims=True)
    return arr / np.maximum(norms, 1e-12)


def maxsim_score(query_multivector: np.ndarray | list[list[float]], doc_multivector: np.ndarray | list[list[float]]) -> float:
    query_arr = normalize_multivector(query_multivector)
    doc_arr = normalize_multivector(doc_multivector)
    if query_arr.size == 0 or doc_arr.size == 0:
        return 0.0
    similarities = query_arr @ doc_arr.T
    return float(similarities.max(axis=1).sum())


def materialize_image_data_url(image: Any) -> str:
    if isinstance(image, str):
        return image
    if isinstance(image, (bytes, bytearray)):
        encoded = base64.b64encode(bytes(image)).decode("ascii")
        return f"data:image/png;base64,{encoded}"
    if hasattr(image, "read") and hasattr(image, "seek"):
        image.seek(0)
        raw = image.read()
        encoded = base64.b64encode(raw).decode("ascii")
        mime = "image/png"
        name = getattr(image, "name", "")
        if name:
            suffix = str(name).lower()
            if suffix.endswith(".jpg") or suffix.endswith(".jpeg"):
                mime = "image/jpeg"
        image.seek(0)
        return f"data:{mime};base64,{encoded}"
    if isinstance(image, Image.Image):
        buffer = BytesIO()
        image.save(buffer, format="PNG")
        encoded = base64.b64encode(buffer.getvalue()).decode("ascii")
        return f"data:image/png;base64,{encoded}"
    raise TypeError(f"Unsupported image type for HuggingFace retrieval runtime: {type(image)!r}")


class HuggingFaceRetrievalRuntimeClient:
    def __init__(
        self,
        *,
        key: str,
        model_name: str,
        base_url: str,
        timeout: int = DEFAULT_TIMEOUT_SECONDS,
    ):
        self.model_name = model_name.split("___")[0]
        self.root_url = normalize_http_root(base_url)
        if not self.root_url:
            raise ValueError("HuggingFace runtime URL cannot be empty when using the Jina retrieval profile.")
        self.timeout = timeout
        self.headers = {"Content-Type": "application/json"}
        if key and key != "x":
            self.headers["Authorization"] = f"Bearer {key}"

    def _request_json(self, path: str, payload: dict[str, Any]) -> dict[str, Any]:
        response = requests.post(
            f"{self.root_url}{path}",
            headers=self.headers,
            json=payload,
            timeout=self.timeout,
        )
        response.raise_for_status()
        return response.json()

    def _embed_payload(self, texts: list[str], *, mode: str) -> dict[str, Any]:
        return {
            "model": self.model_name,
            "inputs": texts,
            "mode": mode,
            "task": "retrieval",
        }

    def encode_texts(self, texts: list[str], *, mode: str) -> tuple[np.ndarray, int]:
        payload = self._request_json("/embed", self._embed_payload(texts, mode=mode))
        embeddings = payload
        if isinstance(payload, dict):
            embeddings = payload.get("data", payload.get("embeddings", payload.get("embedding")))
        if embeddings is None:
            raise RuntimeError(f"Unexpected /embed response shape: {payload}")
        arr = np.asarray(embeddings, dtype=np.float32)
        if arr.ndim == 1:
            arr = arr.reshape(1, -1)
        if arr.ndim != 2 or arr.shape[0] != len(texts):
            raise RuntimeError(f"Unexpected /embed tensor shape {arr.shape} for {len(texts)} inputs.")
        used_tokens = usage_tokens(payload) if isinstance(payload, dict) else sum(num_tokens_from_string(text) for text in texts)
        return arr, used_tokens

    def encode_text_query(self, text: str) -> tuple[np.ndarray, int]:
        embeddings, used_tokens = self.encode_texts([text], mode="query")
        if embeddings.shape[0] == 0:
            raise RuntimeError("Embedding runtime returned no query embeddings.")
        return embeddings[0], used_tokens

    def _query_payload(self, query: str) -> dict[str, Any]:
        return {
            "model": self.model_name,
            "input": format_retrieval_text(query, mode="query"),
            "task": "token_embed",
            "encoding_format": "float",
        }

    def _image_message(self, image_url: str) -> list[dict[str, Any]]:
        return [
            {"type": "image_url", "image_url": {"url": image_url}},
            {"type": "text", "text": "Describe the image."},
        ]

    def _image_payload(self, image: Any) -> dict[str, Any]:
        return {
            "model": self.model_name,
            "messages": [{"role": "user", "content": self._image_message(materialize_image_data_url(image))}],
            "task": "token_embed",
            "encoding_format": "float",
        }

    def _score_payload(self, query: str, images: list[Any]) -> dict[str, Any]:
        return {
            "model": self.model_name,
            "text_1": format_retrieval_text(query, mode="query"),
            "text_2": [{"content": self._image_message(materialize_image_data_url(image))} for image in images],
        }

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
                raise RuntimeError(f"Expected 2D multivector output from /pooling, got shape {arr.shape}.")
            arrays.append(normalize_multivector(arr))
        return arrays

    @staticmethod
    def _parse_score_response(payload: dict[str, Any], expected_count: int) -> np.ndarray:
        scores = np.zeros(expected_count, dtype=np.float32)
        results = payload.get("results")
        if isinstance(results, list):
            for item in results:
                index = item.get("index")
                value = item.get("relevance_score", item.get("score"))
                if isinstance(index, int) and value is not None and index < expected_count:
                    scores[index] = float(value)
            return scores
        raise RuntimeError(f"Unexpected /score response shape: {payload}")

    @staticmethod
    def validate_multivector(multivector: np.ndarray, *, source: str) -> None:
        if multivector.ndim != 2 or multivector.size == 0:
            return None
        if multivector.shape[1] != EXPECTED_LATE_INTERACTION_DIM:
            raise RuntimeError(
                "The HuggingFace Jina retrieval runtime must return 128-d late-interaction multivectors, "
                f"but {source} encoding returned {multivector.shape[1]} dims."
            )

    def encode_visual_query(self, query: str) -> tuple[np.ndarray, int]:
        payload = self._request_json("/pooling", self._query_payload(query))
        embeddings = self._parse_pooling_arrays(payload)
        if not embeddings:
            raise RuntimeError("Vision retrieval query encoding returned no embeddings.")
        self.validate_multivector(embeddings[0], source="query")
        return embeddings[0], usage_tokens(payload)

    def encode_visual_pages(self, images: list[Any]) -> tuple[list[np.ndarray], int]:
        if not images:
            return [], 0
        embeddings: list[np.ndarray] = []
        total_tokens = 0
        for image in images:
            payload = self._request_json("/pooling", self._image_payload(image))
            batch = self._parse_pooling_arrays(payload)
            for embedding in batch:
                self.validate_multivector(embedding, source="image")
            embeddings.extend(batch)
            total_tokens += usage_tokens(payload)
        return embeddings, total_tokens

    def score_query_images(self, query: str, images: list[Any]) -> tuple[np.ndarray, int]:
        if not images:
            return np.array([], dtype=np.float32), 0
        payload = self._request_json("/score", self._score_payload(query, images))
        return self._parse_score_response(payload, len(images)), usage_tokens(payload)

    def check_available(self, test_image: Any) -> tuple[bool, str]:
        try:
            dense, _ = self.encode_texts(["availability check"], mode="passage")
            if dense.shape[0] == 0 or dense.shape[1] == 0:
                raise RuntimeError("Dense embedding returned no values.")
            query_embedding, _ = self.encode_visual_query("availability check")
            if query_embedding.shape[0] == 0:
                raise RuntimeError("Query encoding returned no token embeddings.")
            page_embeddings, _ = self.encode_visual_pages([test_image])
            if not page_embeddings or page_embeddings[0].shape[0] == 0:
                raise RuntimeError("Image encoding returned no token embeddings.")
        except Exception as exc:
            return False, str(exc)
        return True, ""

    def score_query_images_via_maxsim(self, query: str, images: list[Any]) -> tuple[np.ndarray, int]:
        if not images:
            return np.array([], dtype=np.float32), 0
        query_multivector, query_tokens = self.encode_visual_query(query)
        page_multivectors, page_tokens = self.encode_visual_pages(images)
        scores = np.array(
            [maxsim_score(query_multivector, page_multivector) for page_multivector in page_multivectors],
            dtype=np.float32,
        )
        return scores, query_tokens + page_tokens
