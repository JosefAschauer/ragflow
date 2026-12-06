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
import base64
import json
import logging
import math
import os
import time
from abc import ABC
from urllib.parse import urljoin
from typing import Tuple, List
from http import HTTPStatus

import numpy as np
import requests
from yarl import URL

from common.liveness import report_liveness
from common.log_utils import log_exception
from common.token_utils import num_tokens_from_string, truncate, total_token_count_from_response, usage_from_response
from rag.llm.mws_utils import mws_api_url, require_mws_token
from rag.utils.url_utils import append_api_path, ensure_v1

# P15 (2026-05-22): single source of truth for "what model_name signifies a
# multimodal reranker". The capability is determined by model_name only —
# NOT by the rerank class / factory. The factory routing in
# `tenant_llm_service` may dispatch a Jina-Reranker-M0 model to a non-Jina
# class (e.g. CoHereRerank handles both Cohere and VLLM factories), but
# capability detection MUST follow the model, not the class. Production
# regression observed 2026-05-22: `jinaai/jina-reranker-m0___VLLM` was
# instantiated as CoHereRerank, which has no `supports_multimodal()`
# override, returned False, and the multimodal /v1/score path was
# dormant for the user's deployment.
_MULTIMODAL_RERANK_MODEL_SUBSTRINGS = ("jina-reranker-m0",)


def is_multimodal_rerank_model(model_name: str) -> bool:
    """True when the given model_name names a multimodal cross-encoder.

    Substring match because providers often suffix model names with
    versions or quant tags (e.g. ``jina-reranker-m0-distilled``,
    ``jinaai/jina-reranker-m0___VLLM``). Add new multimodal rerankers
    by extending ``_MULTIMODAL_RERANK_MODEL_SUBSTRINGS``.
    """
    name = (model_name or "").lower()
    return any(needle in name for needle in _MULTIMODAL_RERANK_MODEL_SUBSTRINGS)


# The one refusal of the Qwen2-VL image processor that vLLM applies to
# jina-reranker-m0 inputs: transformers
# models/qwen2_vl/image_processing_qwen2_vl.smart_resize raises "absolute aspect
# ratio must be smaller than 200" when max(h, w) / min(h, w) > 200. Every other
# size is resized, never refused. Verified on transformers 5.13.1, vLLM 0.25.1,
# jinaai/jina-reranker-m0 revision 94bfe0aeb2d4dd7978362699cddd5893d4e0adc8.
# One such image makes the whole /score request answer 400.
QWEN2_VL_SMART_RESIZE_MAX_ASPECT_RATIO = 200


MAX_RERANK_TOKEN = 8196
# Fork (invariant 95): the default is "passthrough", not upstream's "truncate".
# Rerank input is submitted evidence; a provider context limit must surface as
# the provider's error, never as a silent edit of the text. "raise_error"
# (explicit error at the model's configured max_tokens) and "truncate" stay
# available as explicit operator choices.
RERANK_TOKEN_LIMIT_MODE = os.getenv("RERANK_TOKEN_LIMIT_MODE", "passthrough").strip().lower()
if RERANK_TOKEN_LIMIT_MODE not in {"truncate", "passthrough", "raise_error"}:
    raise ValueError(f"Invalid RERANK_TOKEN_LIMIT_MODE {RERANK_TOKEN_LIMIT_MODE!r}; expected 'truncate', 'passthrough', or 'raise_error'")


def _describe_rerank_usage(res) -> str:
    """Describe where a rerank response keeps its token usage, for diagnostics.

    Providers disagree on the usage layout (``usage.total_tokens``,
    ``usage.prompt_tokens``, ``meta.tokens``, ``meta.billed_units``, ...), and an
    unmapped shape silently degrades ``token_count`` to 0. Only structural
    fields are rendered here so the query and documents are never logged.
    """
    if not isinstance(res, dict):
        return f"response_type={type(res).__name__} (expected dict)"
    usage = res.get("usage")
    meta = res.get("meta")
    usage_keys = sorted(usage) if isinstance(usage, dict) else usage
    meta_keys = sorted(meta) if isinstance(meta, dict) else meta
    return f"top_level_keys={sorted(res)}, usage={usage_keys}, meta={meta_keys}"


class Base(ABC):
    def __init__(self, key, model_name, max_token=MAX_RERANK_TOKEN, **kwargs):
        self.max_token = max_token or MAX_RERANK_TOKEN

    def similarity(self, query: str, texts: List) -> Tuple[np.ndarray, int]:
        """Score ``texts`` against ``query`` and return ``(rank, token_count)``.

        This is the single public entry point shared by every reranker. It
        short-circuits empty input, applies the configured token-limit policy,
        and guarantees the returned scores are min-max normalized to ``[0, 1]``
        regardless of what the backend emits (relevance scores, cosine
        similarities or raw logits). Downstream
        hybrid scoring blends the reranker output with token similarity on a
        fixed ``[0, 1]`` scale, so an un-normalized provider (e.g. NVIDIA's
        unbounded logits) would otherwise corrupt the final ordering.

        Subclasses implement provider-specific scoring in :meth:`_compute_rank`
        and must not normalize themselves.
        """
        if not query or not texts:
            logging.debug("Rerank %s short-circuits on empty input: query=%s texts=%d, returning 0 tokens", self.__class__.__name__, bool(query), len(texts) if texts else 0)
            return np.zeros(len(texts) if texts else 0, dtype=float), 0
        if RERANK_TOKEN_LIMIT_MODE != "passthrough":
            query_tokens = num_tokens_from_string(query)
            if RERANK_TOKEN_LIMIT_MODE == "truncate":
                texts = [truncate(text, max(self.max_token - query_tokens, 0)) for text in texts]
            else:
                for index, text in enumerate(texts):
                    input_tokens = query_tokens + num_tokens_from_string(text)
                    if input_tokens > self.max_token:
                        raise ValueError(f"Rerank input at document index {index} has {input_tokens} tokens, exceeding the configured maximum of {self.max_token}")
        rank, token_count = self._compute_rank(query, texts)
        rank = np.asarray(rank, dtype=float)
        if rank.size:
            logging.debug(
                "Rerank %s scores before normalization: count=%d min=%.4f max=%.4f",
                self.__class__.__name__,
                rank.size,
                float(np.min(rank)),
                float(np.max(rank)),
            )
        return self._normalize_rank(rank), token_count

    def _compute_rank(self, query: str, texts: List) -> Tuple[np.ndarray, int]:
        """Provider-specific scoring. ``query`` and ``texts`` are non-empty."""
        raise NotImplementedError("Please implement _compute_rank method!")

    def supports_multimodal(self) -> bool:
        """True when this reranker can score image inputs natively.

        Default implementation checks the instance's ``model_name``
        against ``_MULTIMODAL_RERANK_MODEL_SUBSTRINGS`` (P15, 2026-05-22).
        This makes capability follow the MODEL, not the rerank class:
        even when the factory routes a multimodal model to a class that
        doesn't override this method (e.g. ``CoHereRerank`` handling
        ``jinaai/jina-reranker-m0___VLLM``), the capability check still
        reports True. Subclasses with provider-specific multimodal APIs
        (``JinaRerank`` for the hosted /v1/rerank multimodal docs, etc.)
        override ``score_multimodal`` to use the actual image API; the
        Base default falls back to text-only ``similarity()`` and is
        only useful when paired with the per-model routing in
        ``tenant_llm_service.create_runtime_model_instance``.

        Used by the post-fusion rerank in ``rag/nlp/search.py``: when
        True, the rerank stage loads vision-candidate images from
        storage and passes them alongside text candidates. When False,
        vision candidates are scored by their OCR /
        ``content_with_weight`` text (still useful, just lower
        fidelity).
        """
        return is_multimodal_rerank_model(getattr(self, "model_name", ""))

    def score_multimodal(self, query: str, candidates: List[dict]) -> Tuple[np.ndarray, int]:
        """Cross-modal rerank for a list of mixed text/image candidates.

        Each candidate dict may contain:
          - ``"text"``: str   — text representation of the candidate (always set)
          - ``"image"``: any  — PIL.Image, bytes, base64 str, or URL (set only
                                for vision candidates when the caller has loaded
                                the image)

        Returns ``(scores: np.ndarray, token_count: int)`` matching the
        existing `similarity()` contract. Higher score = more relevant.

        Default implementation extracts the ``"text"`` field from each
        candidate and delegates to `similarity()` — text-only fallback that
        works correctly for vision candidates when the caller populated
        ``"text"`` with the OCR or `content_with_weight`. Multimodal
        rerankers override this to use the actual image content for higher
        precision on figure/diagram/symbol-heavy pages.
        """
        texts = [str(c.get("text", "") or "") for c in candidates]
        return self.similarity(query, texts)

    @staticmethod
    def _normalize_rank(rank: np.ndarray) -> np.ndarray:
        """Guarantee scores land in ``[0, 1]`` for the hybrid blend.

        Providers that already emit calibrated relevance scores in ``[0, 1]``
        (Cohere, Jina, Voyage, ...) are returned unchanged, so their absolute
        magnitudes, ``similarity_threshold`` semantics and reported
        ``vector_similarity`` are preserved. Only out-of-range output (e.g.
        NVIDIA's unbounded, often negative logits) is rescaled: a batch with a
        usable spread is min-max mapped onto ``[0, 1]`` (which stops a negative
        logit from dragging a relevant chunk below pure keyword matches once
        weighted by ``vtweight``), while a spreadless batch (including a single
        candidate) has no relative signal and is clamped instead, so a lone
        high score is not silently zeroed.
        """
        if rank.size == 0:
            return rank
        min_rank = float(np.min(rank))
        max_rank = float(np.max(rank))

        if min_rank >= 0.0 and max_rank <= 1.0:
            return rank
        span = max_rank - min_rank
        if span < 1e-3:
            return np.clip(rank, 0.0, 1.0)
        return (rank - min_rank) / span


class JinaRerank(Base):
    _FACTORY_NAME = "Jina"

    # Kept for backward compat — the canonical set lives in
    # ``_MULTIMODAL_RERANK_MODEL_SUBSTRINGS`` at module scope (P15,
    # 2026-05-22) so capability follows the model regardless of class.
    _MULTIMODAL_MODEL_SUBSTRINGS = _MULTIMODAL_RERANK_MODEL_SUBSTRINGS

    def __init__(self, key, model_name="jina-reranker-v2-base-multilingual", base_url="https://api.jina.ai/v1/rerank", max_token=MAX_RERANK_TOKEN):
        super().__init__(key, model_name, max_token)
        self.base_url = base_url or "https://api.jina.ai/v1/rerank"
        self.rerank_url = _jina_endpoint_url(self.base_url, "rerank")
        self.score_url = _jina_endpoint_url(self.base_url, "score")
        self.headers = {"Content-Type": "application/json", "Authorization": f"Bearer {key}"}
        # F1 (2026-05-22): strip the RAGFlow factory suffix ``___VLLM`` (or
        # any other ``___<factory>`` tag) before sending to the runtime.
        # The local Jina runtime validates ``request.model`` against its
        # configured ``HF_RUNTIME_MODEL`` env (e.g. ``jinaai/jina-reranker-m0``)
        # and returns HTTP 400 ``Model mismatch`` when they differ.
        # CoHereRerank already does this strip at instantiation time; the
        # P15 routing change started funneling factory-suffixed model
        # names to JinaRerank too, and the missing strip surfaced as the
        # 400-on-every-rerank-call symptom from 2026-05-22 09:50.
        self.model_name = (model_name or "").split("___")[0]

    # ``supports_multimodal`` inherits from Base — F5's server-gating was
    # reverted on 2026-05-22 after the user correctly pointed out it was
    # hiding the bug rather than fixing it. vLLM DOES support multimodal
    # scoring for jinaai/jina-reranker-m0; the prior 400s came from a
    # wrong payload shape, not a server limitation. See F6 below for the
    # corrected `_score_multimodal_vllm` payload shape.

    def _compute_rank(self, query: str, texts: List) -> Tuple[np.ndarray, int]:
        # Preserve submitted evidence; provider context limits must fail explicitly.
        data = {"model": self.model_name, "query": query, "documents": texts, "top_n": len(texts)}
        response = requests.post(self.rerank_url, headers=self.headers, json=data, timeout=30)
        response.raise_for_status()
        res = response.json()
        rank = np.zeros(len(texts), dtype=float)
        try:
            for d in res.get("results", []):
                rank[d["index"]] = d["relevance_score"]
        except Exception as _e:
            log_exception(_e, res)
        usage = usage_from_response(res)
        token_count = usage["total_tokens"]
        if token_count:
            logging.debug(
                "Rerank %s token usage from response: total_tokens=%d prompt_tokens=%d completion_tokens=%d",
                self.__class__.__name__,
                token_count,
                usage["prompt_tokens"],
                usage["completion_tokens"],
            )
        else:
            # Moark/GiteeAI report usage in camelCase and can still send zeros, so
            # count the query and documents locally instead of reporting a
            # zero-token rerank.
            token_count = num_tokens_from_string(query) + sum(num_tokens_from_string(text) for text in texts)
            logging.debug(
                "Rerank %s response carried no usable token usage; fell back to local count=%d (model=%s endpoint=%s); response shape: %s",
                self.__class__.__name__,
                token_count,
                self.model_name,
                self.base_url,
                _describe_rerank_usage(res),
            )
        return rank, token_count

    def image_refusal(self, image) -> str | None:
        """Why the model's image processor would refuse ``image``, or None.

        Applies only to the vLLM ``/score`` path (jina-reranker-m0 behind vLLM's
        Qwen2-VL processor). The hosted ``/v1/rerank`` preprocessing is not
        observable and always answers None. Only PIL images (``.size``) are
        measured; any other input answers None and, if refused, still surfaces
        as the server's 400.
        """
        if not (self.supports_multimodal() and _looks_like_local_vllm_score_endpoint(self.base_url)):
            return None
        size = getattr(image, "size", None)
        if not isinstance(size, tuple) or len(size) != 2:
            return None
        width, height = size
        if min(width, height) <= 0:
            return "zero-sized image %dx%d" % (width, height)
        ratio = max(width, height) / min(width, height)
        if ratio > QWEN2_VL_SMART_RESIZE_MAX_ASPECT_RATIO:
            return "%dx%d px, aspect ratio %.1f > %d" % (width, height, ratio, QWEN2_VL_SMART_RESIZE_MAX_ASPECT_RATIO)
        return None

    def score_multimodal(self, query: str, candidates: List[dict]) -> Tuple[np.ndarray, int]:
        """Multimodal rerank via Jina's ``/v1/rerank`` endpoint.

        For Jina Reranker M0 the document schema is:
            ``{"text": "..."}``           — text-only candidate
            ``{"image": "base64-or-URL"}`` — image-only candidate
            ``{"text": "...", "image": "..."}`` — text+image (e.g. PDF page
                                                  with both OCR and image)

        When ``supports_multimodal()`` is False (Jina v1/v2), this falls
        back to text-only ``similarity()`` (the Base default), which
        scores vision candidates by their OCR rather than image content.

        Image inputs are accepted as:
          - ``bytes`` → base64-encoded inline
          - ``str`` already starting with ``data:`` or ``http`` → passed as URL/data-URI
          - ``str`` otherwise → assumed already base64
          - PIL Image → encoded to JPEG bytes then base64
          - falsy / missing → omitted (text-only document)
        """
        if not query or not candidates:
            return np.zeros(len(candidates) if candidates else 0, dtype=float), 0

        if not self.supports_multimodal():
            # Text-only Jina model: delegate to Base default which calls similarity().
            return super().score_multimodal(query, candidates)
        if _looks_like_local_vllm_score_endpoint(self.base_url):
            return self._score_multimodal_vllm(query, candidates)

        documents = []
        for c in candidates:
            doc: dict = {}
            text = c.get("text")
            if text:
                doc["text"] = str(text)
            image = c.get("image")
            encoded = _encode_image_for_jina(image)
            if encoded:
                doc["image"] = encoded
            if not doc:
                # Fallback: empty text document so the candidate keeps its index
                # in the response. The reranker will score it 0 (or near-0).
                doc["text"] = ""
            documents.append(doc)

        data = {
            "model": self.model_name,
            "query": query,
            "documents": documents,
            "top_n": len(documents),
        }
        response = requests.post(self.rerank_url, headers=self.headers, json=data, timeout=60)
        response.raise_for_status()
        res = response.json()
        rank = np.zeros(len(documents), dtype=float)
        try:
            for d in res.get("results", []):
                rank[d["index"]] = d.get("relevance_score", 0.0)
        except Exception as _e:
            log_exception(_e, res)
        return rank, total_token_count_from_response(res)

    def _score_multimodal_vllm(self, query: str, candidates: List[dict]) -> Tuple[np.ndarray, int]:
        """Score mixed candidates through vLLM-served Jina M0.

        vLLM 0.25.1 scores one document per ``text_2`` list entry. Each
        entry is a ``{"content": [...]}`` object containing an image part
        when available and a text part for the candidate's OCR. A flat
        ``{"content": [image_1, image_2]}`` payload describes ONE
        multi-image document and therefore returns one score, not one score
        per candidate.

        Images the Qwen2-VL processor would refuse never reach this method from
        retrieval: ``search.py`` drops them first through ``image_refusal``.

        The response must contain exactly one finite score under every unique
        submitted document index. A malformed response raises explicitly;
        it must never leave a candidate at the initial zero by accident.
        """
        rank = np.zeros(len(candidates), dtype=float)
        if not candidates:
            return rank, 0

        documents = []
        for candidate in candidates:
            image_url = _encode_image_for_jina(candidate.get("image"))
            text = str(candidate.get("text", "") or "")
            content = []
            if image_url:
                content.append({"type": "image_url", "image_url": {"url": image_url}})
            # OCR is evidence, not optional decoration: pair it with every
            # image and keep text-only candidates in their original slots.
            content.append({"type": "text", "text": text})
            documents.append({"content": content})

        data = {
            "model": self.model_name,
            "text_1": query,
            "text_2": documents,
        }
        try:
            response = requests.post(
                self.score_url, headers=self.headers, json=data, timeout=60,
            )
            response.raise_for_status()
        except requests.HTTPError as exc:
            body = ""
            try:
                body = exc.response.text[:2000] if exc.response is not None else ""
            except Exception:
                body = ""
            logging.warning("Jina M0 /score failed: %s; body=%s", exc, body)
            raise
        res = response.json()
        for idx, score in _scores_from_vllm_score_response(res, len(candidates)):
            rank[idx] = score
        return rank, total_token_count_from_response(res)


def _jina_endpoint_url(base_url: str, endpoint: str) -> str:
    """Build the URL for a Jina-style endpoint.

    For the hosted Jina API (api.jina.ai), both ``/v1/rerank`` and
    ``/v1/score`` live under the versioned ``/v1`` prefix — the function
    returns ``<base>/v1/<endpoint>`` when the base doesn't already end
    with a recognized endpoint or ``/v1``.

    For locally-hosted vLLM serving Jina M0 (the user's deployment), the
    ``score`` endpoint is NOT under ``/v1``. vLLM deprecated
    ``/v1/score`` in early 2026 with the runtime warning ``"To indicate
    that Score API is not part of standard OpenAI API, we have moved it
    to ``/score``"``; the un-versioned path is the live one. Posting to
    ``/v1/score`` against vLLM-native servers returns HTTP 400. F4
    (2026-05-22) routes the ``score`` endpoint through the bare
    ``/score`` path when the base_url points at a local vLLM
    deployment (``_looks_like_local_vllm_score_endpoint`` is True).
    The ``rerank`` endpoint stays under ``/v1`` because vLLM's
    ``/v1/rerank`` is still served via the standard
    Cohere-compatible route at the time of writing.
    """
    endpoint = endpoint.strip("/")
    url = (base_url or "https://api.jina.ai/v1/rerank").rstrip("/")
    parts = url.split("/")
    if parts[-1] in {"rerank", "score"}:
        base_without_endpoint = "/".join(parts[:-1])
        if endpoint == "score" and _looks_like_local_vllm_score_endpoint(base_url):
            # F4: vLLM-native servers serve /score directly, not /v1/score.
            return _strip_version_segment(base_without_endpoint) + "/" + endpoint
        return base_without_endpoint + "/" + endpoint
    if parts[-1] == "v1":
        if endpoint == "score" and _looks_like_local_vllm_score_endpoint(base_url):
            return _strip_version_segment(url) + "/" + endpoint
        return f"{url}/{endpoint}"
    if endpoint == "score" and _looks_like_local_vllm_score_endpoint(base_url):
        return f"{url}/{endpoint}"
    return f"{url}/v1/{endpoint}"


def _strip_version_segment(url: str) -> str:
    """Strip a trailing ``/v1`` segment from ``url`` when present.

    ``http://host:8000/v1`` → ``http://host:8000``. Used by F4 (2026-05-22)
    to route the local vLLM /score endpoint past the versioned prefix.
    """
    if not url:
        return url
    stripped = url.rstrip("/")
    if stripped.endswith("/v1"):
        return stripped[: -len("/v1")]
    return stripped


def _looks_like_local_vllm_score_endpoint(base_url: str) -> bool:
    try:
        host = (URL(base_url).host or "").lower()
    except Exception:
        host = ""
    if not host:
        return False
    if host in {"localhost", "0.0.0.0"} or host.startswith("127."):
        return True
    if host.startswith("10.") or host.startswith("192.168."):
        return True
    if host.startswith("172."):
        try:
            second_octet = int(host.split(".", 2)[1])
            return 16 <= second_octet <= 31
        except (IndexError, ValueError):
            return False
    if "." not in host:
        return True
    return "vllm" in (base_url or "").lower()


def _scores_from_vllm_score_response(response_json: dict, expected_count: int) -> list[tuple[int, float]]:
    if not isinstance(response_json, dict):
        raise ValueError(f"vLLM /score response must be an object, got {type(response_json).__name__}")
    rows = response_json.get("data")
    if rows is None:
        rows = response_json.get("results")
    if not isinstance(rows, list) or len(rows) != expected_count:
        count = len(rows) if isinstance(rows, list) else 0
        raise ValueError(f"vLLM /score returned {count} results for {expected_count} candidates")
    scores: list[tuple[int, float]] = []
    seen_indexes = set()
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError(f"vLLM /score result must be an object, got {type(row).__name__}")
        idx = row.get("index")
        if isinstance(idx, bool) or not isinstance(idx, int) or idx < 0 or idx >= expected_count:
            raise ValueError(f"vLLM /score returned invalid result index: {idx!r}")
        if idx in seen_indexes:
            raise ValueError(f"vLLM /score returned duplicate result index: {idx}")
        score = row.get("score", row.get("relevance_score", row.get("value")))
        if isinstance(score, bool) or not isinstance(score, (int, float)) or not math.isfinite(score):
            raise ValueError(f"vLLM /score returned non-finite score at index {idx}: {score!r}")
        seen_indexes.add(idx)
        scores.append((idx, float(score)))
    return scores


def _encode_image_for_jina(image) -> str | None:
    """Normalize an image candidate into a valid URL string for the Jina API.

    The returned string MUST be a valid URL — one of:
      - ``data:image/<type>;base64,<payload>`` (data URL, the normal case
        for in-memory images)
      - ``http://...`` or ``https://...`` (remote URL, passed through)
      - ``file://...`` (local file URL)

    F7 (2026-05-22): vLLM-served Jina M0 validates the image_url field
    of /score requests and returns ``400 Bad Request: "The URL must be
    either a HTTP, data or file URL."`` when given a bare base64 string.
    The earlier behavior (pre-F7) returned the raw base64 payload
    without the ``data:`` prefix for PIL Images and raw bytes, causing
    every multimodal rerank against vLLM to 400 even after F4/F6
    landed the correct endpoint and payload shape. ALL non-URL inputs
    are now wrapped in a ``data:image/jpeg;base64,<payload>`` data URL.

    Best-effort: encoding failures return None so the caller falls back
    to a text-only document (no crash on a single bad image).
    """
    if image is None:
        return None
    if isinstance(image, str):
        if not image:
            return None
        # Already a valid URL — pass through.
        if image.startswith(("data:", "http://", "https://", "file://")):
            return image
        # Bare base64 string from caller — wrap as a data URL.
        return f"data:image/jpeg;base64,{image}"
    if isinstance(image, (bytes, bytearray)):
        b64 = base64.b64encode(bytes(image)).decode("ascii")
        return f"data:image/jpeg;base64,{b64}"
    # Try PIL.Image-like duck typing (has .save).
    try:
        from io import BytesIO
        buf = BytesIO()
        # Use JPEG; the existing vision pipeline standardizes on JPEG q=75 for
        # grounder input — keep symmetry here.
        image.save(buf, format="JPEG", quality=75, optimize=True)
        b64 = base64.b64encode(buf.getvalue()).decode("ascii")
        return f"data:image/jpeg;base64,{b64}"
    except Exception as exc:
        # The candidate goes on without its image (text-only, or an empty-text
        # document when it has no OCR text), so the loss must be visible.
        logging.warning("Rerank image encode failed for %s (%s); candidate is scored without its image", type(image).__name__, exc)
        return None


class GreenPTRerank(JinaRerank):
    """GreenPT native reranking adapter."""

    _FACTORY_NAME = "GreenPT"

    def __init__(self, key, model_name="green-rerank", base_url="https://api.greenpt.ai/v1/rerank", max_token=MAX_RERANK_TOKEN):
        endpoint = (base_url or "https://api.greenpt.ai/v1/rerank").rstrip("/")
        if not endpoint.endswith("/rerank"):
            endpoint += "/rerank"
        super().__init__(key, model_name=model_name, base_url=endpoint, max_token=max_token)


class XInferenceRerank(Base):
    _FACTORY_NAME = "Xinference"

    def __init__(self, key="x", model_name="", base_url="", max_token=MAX_RERANK_TOKEN):
        super().__init__(key, model_name, max_token)
        if base_url.find("/v1") == -1:
            base_url = urljoin(base_url, "/v1/rerank")
        if base_url.find("/rerank") == -1:
            base_url = urljoin(base_url, "/v1/rerank")
        self.model_name = model_name
        self.base_url = base_url
        self.headers = {"Content-Type": "application/json", "accept": "application/json"}
        if key and key != "x":
            self.headers["Authorization"] = f"Bearer {key}"

    def _compute_rank(self, query: str, texts: List) -> Tuple[np.ndarray, int]:
        token_count = sum(num_tokens_from_string(t) for t in texts)
        data = {"model": self.model_name, "query": query, "return_documents": "true", "return_len": "true", "documents": texts}
        response = requests.post(self.base_url, headers=self.headers, json=data, timeout=30)
        response.raise_for_status()
        res = response.json()
        rank = np.zeros(len(texts), dtype=float)
        try:
            for d in res.get("results", []):
                rank[d["index"]] = d["relevance_score"]
        except Exception as _e:
            log_exception(_e, res)
        return rank, token_count


class LocalAIRerank(Base):
    _FACTORY_NAME = "LocalAI"

    def __init__(self, key, model_name, base_url, max_token=MAX_RERANK_TOKEN):
        super().__init__(key, model_name, max_token)
        if base_url.find("/rerank") == -1:
            self.base_url = urljoin(base_url, "/rerank")
        else:
            self.base_url = base_url
        self.headers = {"Content-Type": "application/json", "Authorization": f"Bearer {key}"}
        self.model_name = model_name.split("___")[0]

    def _compute_rank(self, query: str, texts: List) -> Tuple[np.ndarray, int]:
        data = {
            "model": self.model_name,
            "query": query,
            "documents": texts,
            "top_n": len(texts),
        }
        token_count = 0
        for t in texts:
            token_count += num_tokens_from_string(t)
        response = requests.post(self.base_url, headers=self.headers, json=data, timeout=30)
        response.raise_for_status()
        res = response.json()
        rank = np.zeros(len(texts), dtype=float)
        try:
            for d in res.get("results", []):
                rank[d["index"]] = d["relevance_score"]
        except Exception as _e:
            log_exception(_e, res)
        return rank, token_count


class NvidiaRerank(Base):
    _FACTORY_NAME = "NVIDIA"

    def __init__(self, key, model_name, base_url="https://ai.api.nvidia.com/v1/retrieval/nvidia/", max_token=MAX_RERANK_TOKEN):
        super().__init__(key, model_name, max_token)
        if not base_url:
            base_url = "https://ai.api.nvidia.com/v1/retrieval/nvidia/"
        base_url = base_url.rstrip("/") + "/"
        self.model_name = model_name

        # Default to NVIDIA's generic reranking endpoint. base_url used to be
        # assigned only inside the two model-specific branches below, so any
        # other model left the attribute unset and raised AttributeError on the
        # first _compute_rank() call.
        self.base_url = urljoin(base_url, "reranking")

        if self.model_name == "nvidia/nv-rerankqa-mistral-4b-v3":
            self.base_url = urljoin(base_url, "nv-rerankqa-mistral-4b-v3/reranking")
        elif self.model_name == "nvidia/rerank-qa-mistral-4b":
            self.base_url = urljoin(base_url, "reranking")
            self.model_name = "nv-rerank-qa-mistral-4b:1"
        else:
            logging.info(
                "nvidia_rerank_fallback_endpoint_assigned",
                extra={
                    "provider": self._FACTORY_NAME,
                    "model": self.model_name,
                    "endpoint": self.base_url,
                },
            )

        self.headers = {
            "accept": "application/json",
            "Content-Type": "application/json",
            "Authorization": f"Bearer {key}",
        }

    def _compute_rank(self, query: str, texts: List) -> Tuple[np.ndarray, int]:
        token_count = num_tokens_from_string(query) + sum([num_tokens_from_string(t) for t in texts])
        data = {
            "model": self.model_name,
            "query": {"text": query},
            "passages": [{"text": text} for text in texts],
            "top_n": len(texts),
        }
        response = requests.post(self.base_url, headers=self.headers, json=data, timeout=30)
        response.raise_for_status()
        res = response.json()
        rank = np.zeros(len(texts), dtype=float)
        try:
            for d in res.get("rankings", []):
                rank[d["index"]] = d["logit"]
        except Exception as _e:
            log_exception(_e, res)
        return rank, token_count


class LmStudioRerank(Base):
    _FACTORY_NAME = "LM-Studio"

    def __init__(self, key, model_name, base_url, max_token=MAX_RERANK_TOKEN, **kwargs):
        super().__init__(key, model_name, max_token)

    def _compute_rank(self, query: str, texts: List) -> Tuple[np.ndarray, int]:
        raise NotImplementedError("The LmStudioRerank has not been implemented")


class OpenAI_APIRerank(Base):
    _FACTORY_NAME = "OpenAI-API-Compatible"

    def __init__(self, key, model_name, base_url, max_token=MAX_RERANK_TOKEN):
        super().__init__(key, model_name, max_token)
        normalized_base_url = (base_url or "").strip()
        if "/rerank" in normalized_base_url:
            self.base_url = normalized_base_url.rstrip("/")
        else:
            self.base_url = urljoin(f"{normalized_base_url.rstrip('/')}/", "rerank").rstrip("/")
        self.headers = {"Content-Type": "application/json", "Authorization": f"Bearer {key}"}
        self.model_name = model_name.split("___")[0]

    def _compute_rank(self, query: str, texts: List) -> Tuple[np.ndarray, int]:
        data = {
            "model": self.model_name,
            "query": query,
            "documents": texts,
            "top_n": len(texts),
        }
        token_count = 0
        for t in texts:
            token_count += num_tokens_from_string(t)
        response = requests.post(self.base_url, headers=self.headers, json=data, timeout=30)
        response.raise_for_status()
        res = response.json()
        rank = np.zeros(len(texts), dtype=float)
        try:
            for d in res.get("results", []):
                rank[d["index"]] = d["relevance_score"]
        except Exception as _e:
            log_exception(_e, res)
        return rank, token_count


class MWSRerank(OpenAI_APIRerank):
    """MWS reranker using its Cohere-compatible v2 endpoint."""

    _FACTORY_NAME = "MWS"

    def __init__(self, key, model_name, base_url, max_token=MAX_RERANK_TOKEN):
        """Initialize reranking access for an MWS project and deployment."""
        token = require_mws_token(key)
        super().__init__(token, model_name, mws_api_url(base_url, "cohere/v2/rerank"), max_token)

    def _compute_rank(self, query: str, texts: List) -> Tuple[np.ndarray, int]:
        """Score candidate texts and restore scores to document input order."""
        documents = texts
        log_context = {
            "provider": self._FACTORY_NAME,
            "operation": "rerank",
            "endpoint": self.base_url,
            "model": self.model_name,
            "document_count": len(documents),
        }
        logging.info("mws_rerank_request", extra=log_context)

        try:
            response = requests.post(
                self.base_url,
                headers=self.headers,
                json={
                    "model": self.model_name,
                    "query": query,
                    "documents": documents,
                    "top_n": len(documents),
                },
                timeout=30,
            )
            response.raise_for_status()
        except Exception as error:
            logging.warning(
                "mws_rerank_failed",
                extra={
                    **log_context,
                    "failure_stage": "http_request",
                    "error_type": type(error).__name__,
                },
            )
            raise

        try:
            payload = response.json()
        except Exception as error:
            logging.warning(
                "mws_rerank_failed",
                extra={
                    **log_context,
                    "failure_stage": "json_parsing",
                    "error_type": type(error).__name__,
                },
            )
            raise

        try:
            results = payload.get("results") if isinstance(payload, dict) else None
            if not isinstance(results, list) or len(results) != len(documents):
                count = len(results) if isinstance(results, list) else 0
                raise ValueError(f"MWS returned {count} rerank results for {len(documents)} documents")

            rank = np.zeros(len(documents), dtype=float)
            seen = set()
            for item in results:
                index = item.get("index") if isinstance(item, dict) else None
                if not isinstance(index, int) or isinstance(index, bool) or index < 0 or index >= len(documents) or index in seen:
                    raise ValueError(f"unexpected MWS rerank index: {index}")
                relevance_score = item.get("relevance_score")
                if isinstance(relevance_score, bool) or not isinstance(relevance_score, (int, float)) or not math.isfinite(relevance_score):
                    raise ValueError(f"unexpected MWS rerank relevance_score at index {index}: {relevance_score!r}")
                seen.add(index)
                rank[index] = relevance_score
        except Exception as error:
            logging.warning(
                "mws_rerank_failed",
                extra={
                    **log_context,
                    "failure_stage": "response_validation",
                    "error_type": type(error).__name__,
                },
            )
            raise

        token_count = num_tokens_from_string(query) + sum(num_tokens_from_string(document) for document in documents)
        return rank, token_count


class CoHereRerank(Base):
    _FACTORY_NAME = ["Cohere", "VLLM"]

    def __init__(self, key, model_name, base_url=None, max_token=MAX_RERANK_TOKEN):
        super().__init__(key, model_name, max_token)
        from cohere import Client

        client_kwargs = {"api_key": key, "timeout": 30.0}
        if base_url and base_url.strip():
            client_kwargs["base_url"] = base_url
        self.client = Client(**client_kwargs)
        self.model_name = model_name.split("___")[0]

    def _compute_rank(self, query: str, texts: List) -> Tuple[np.ndarray, int]:
        token_count = num_tokens_from_string(query) + sum([num_tokens_from_string(t) for t in texts])
        res = self.client.rerank(
            model=self.model_name,
            query=query,
            documents=texts,
            top_n=len(texts),
            return_documents=False,
        )
        rank = np.zeros(len(texts), dtype=float)
        try:
            for d in res.results:
                rank[d.index] = d.relevance_score
        except Exception as _e:
            log_exception(_e, res)
        return rank, token_count


# Reranker connector for AWS Bedrock, calling the bedrock-agent-runtime Rerank
# API (e.g. amazon.rerank-v1:0, cohere.rerank-v3-5:0). The JSON key protocol
# (auth_mode / bedrock_region / bedrock_ak / bedrock_sk) mirrors BedrockEmbed in
# embedding_model.py.
class BedrockRerank(Base):
    _FACTORY_NAME = "Bedrock"

    # A single request accepts at most 1,000 sources / numberOfResults.
    _MAX_SOURCES = 1000

    def __init__(self, key, model_name, max_token=MAX_RERANK_TOKEN, **kwargs):
        super().__init__(key, model_name, max_token)
        import boto3
        from botocore.utils import validate_region_name

        key = json.loads(key)
        mode = key.get("auth_mode")
        if not mode:
            logging.error("Bedrock auth_mode is not provided in the key")
            raise ValueError("Bedrock auth_mode must be provided in the key")

        self.bedrock_region = key.get("bedrock_region")
        if not self.bedrock_region:
            raise ValueError("Bedrock region must be provided in the key")
        validate_region_name(self.bedrock_region)
        self.model_name = model_name
        # On-demand foundation-model ARN; works for amazon.rerank-v1:0 / cohere.rerank-*.
        self.model_arn = f"arn:aws:bedrock:{self.bedrock_region}::foundation-model/{self.model_name}"
        # Rerank lives on the bedrock-agent-runtime service, not bedrock-runtime.
        if mode == "access_key_secret":
            self.client = boto3.client(
                service_name="bedrock-agent-runtime",
                region_name=self.bedrock_region,
                aws_access_key_id=key.get("bedrock_ak"),
                aws_secret_access_key=key.get("bedrock_sk"),
            )
        elif mode == "iam_role":
            sts_client = boto3.client("sts", region_name=self.bedrock_region)
            resp = sts_client.assume_role(RoleArn=key.get("aws_role_arn"), RoleSessionName="BedrockSession")
            creds = resp["Credentials"]
            self.client = boto3.client(
                service_name="bedrock-agent-runtime",
                region_name=self.bedrock_region,
                aws_access_key_id=creds["AccessKeyId"],
                aws_secret_access_key=creds["SecretAccessKey"],
                aws_session_token=creds["SessionToken"],
            )
        elif mode == "assume_role":
            self.client = boto3.client("bedrock-agent-runtime", region_name=self.bedrock_region)
        elif mode == "bedrock_api_key":
            raise ValueError("Bedrock API key authentication is not supported for rerank")
        else:
            raise ValueError(f"Unsupported Bedrock auth_mode: {mode}")

    def _compute_rank(self, query: str, texts: List) -> Tuple[np.ndarray, int]:
        # Bedrock does not report token usage; count locally like CoHereRerank.
        token_count = num_tokens_from_string(query) + sum(num_tokens_from_string(t) for t in texts)

        rank = np.zeros(len(texts), dtype=float)
        result_count = 0
        started = time.perf_counter()
        # Both `sources` and `numberOfResults` are capped at 1,000 per request;
        # rerank in batches and map each score back to its global position.
        for offset in range(0, len(texts), self._MAX_SOURCES):
            batch = texts[offset : offset + self._MAX_SOURCES]
            sources = [{"type": "INLINE", "inlineDocumentSource": {"type": "TEXT", "textDocument": {"text": t}}} for t in batch]
            reranking_config = {
                "type": "BEDROCK_RERANKING_MODEL",
                "bedrockRerankingConfiguration": {
                    "numberOfResults": len(batch),
                    "modelConfiguration": {"modelArn": self.model_arn},
                },
            }
            # Drain paginated results: the API may split a batch across nextToken pages.
            next_token = None
            while True:
                request = {"queries": [{"type": "TEXT", "textQuery": {"text": query}}], "sources": sources, "rerankingConfiguration": reranking_config}
                if next_token:
                    request["nextToken"] = next_token
                res = self.client.rerank(**request)
                try:
                    for d in res.get("results", []):
                        rank[offset + d["index"]] = d["relevanceScore"]
                        result_count += 1
                except (KeyError, IndexError, TypeError) as _e:
                    log_exception(_e, res)
                next_token = res.get("nextToken")
                if not next_token:
                    break
        # Safe diagnostics only: no query, document text or credentials.
        logging.debug(
            "BedrockRerank model=%s region=%s sources=%d tokens=%d results=%d elapsed=%.3fs",
            self.model_name,
            self.bedrock_region,
            len(texts),
            token_count,
            result_count,
            time.perf_counter() - started,
        )
        return rank, token_count


class TogetherAIRerank(Base):
    _FACTORY_NAME = "TogetherAI"

    def __init__(self, key, model_name, base_url, max_token=MAX_RERANK_TOKEN, **kwargs):
        super().__init__(key, model_name, max_token)

    def _compute_rank(self, query: str, texts: List) -> Tuple[np.ndarray, int]:
        raise NotImplementedError("The api has not been implemented")


class SILICONFLOWRerank(Base):
    _FACTORY_NAME = "SILICONFLOW"

    def __init__(self, key, model_name, base_url="https://api.siliconflow.cn/v1/rerank", max_token=MAX_RERANK_TOKEN):
        super().__init__(key, model_name, max_token)
        normalized_base_url = (base_url or "").strip()
        if not normalized_base_url:
            normalized_base_url = "https://api.siliconflow.cn/v1/rerank"
        if "/rerank" not in normalized_base_url:
            normalized_base_url = urljoin(f"{normalized_base_url.rstrip('/')}/", "rerank").rstrip("/")
        self.model_name = model_name
        self.base_url = normalized_base_url
        self.headers = {
            "accept": "application/json",
            "content-type": "application/json",
            "authorization": f"Bearer {key}",
        }

    def _compute_rank(self, query: str, texts: List) -> Tuple[np.ndarray, int]:
        payload = {
            "model": self.model_name,
            "query": query,
            "documents": texts,
            "top_n": len(texts),
            "return_documents": False,
            "max_chunks_per_doc": 1024,
            "overlap_tokens": 80,
        }
        response = requests.post(self.base_url, json=payload, headers=self.headers, timeout=30)
        response.raise_for_status()
        res = response.json()
        rank = np.zeros(len(texts), dtype=float)
        try:
            for d in res.get("results", []):
                rank[d["index"]] = d["relevance_score"]
        except Exception as _e:
            log_exception(_e, response)
        return rank, total_token_count_from_response(res)


class BaiduYiyanRerank(Base):
    _FACTORY_NAME = "BaiduYiyan"

    def __init__(self, key, model_name, base_url=None, max_token=MAX_RERANK_TOKEN):
        super().__init__(key, model_name, max_token)
        from qianfan.resources import Reranker

        try:
            key_obj = json.loads(key)
        except (json.JSONDecodeError, TypeError):
            key_obj = key
        if isinstance(key_obj, dict):
            ak = key_obj.get("yiyan_ak", "")
            sk = key_obj.get("yiyan_sk", "")
            self.client = Reranker(ak=ak, sk=sk, request_timeout=30)
        else:
            # adapt to one-line api_key
            self.client = Reranker(access_token=key_obj, request_timeout=30)
        self.model_name = model_name

    def _compute_rank(self, query: str, texts: List) -> Tuple[np.ndarray, int]:
        res = self.client.do(
            model=self.model_name,
            query=query,
            documents=texts,
            top_n=len(texts),
        ).body
        rank = np.zeros(len(texts), dtype=float)
        try:
            for d in res.get("results", []):
                rank[d["index"]] = d["relevance_score"]
        except Exception as _e:
            log_exception(_e, res)
        return rank, total_token_count_from_response(res)


class VoyageRerank(Base):
    _FACTORY_NAME = "Voyage AI"

    def __init__(self, key, model_name, base_url=None, max_token=MAX_RERANK_TOKEN):
        super().__init__(key, model_name, max_token)
        import voyageai

        self.client = voyageai.Client(api_key=key, timeout=30.0)
        self.model_name = model_name

    def _compute_rank(self, query: str, texts: List) -> Tuple[np.ndarray, int]:
        rank = np.zeros(len(texts), dtype=float)

        res = self.client.rerank(query=query, documents=texts, model=self.model_name, top_k=len(texts))
        try:
            for r in res.results:
                rank[r.index] = r.relevance_score
        except Exception as _e:
            log_exception(_e, res)
        return rank, res.total_tokens


class QWenRerank(Base):
    _FACTORY_NAME = "Tongyi-Qianwen"

    def __init__(self, key, model_name="gte-rerank-v2", max_token=MAX_RERANK_TOKEN, **kwargs):
        super().__init__(key, model_name, max_token)
        self.api_key = key
        self.model_name = model_name if model_name else "gte-rerank-v2"
        # Remove invalid global timeout, use official SDK per-request timeout parameter
        self.request_timeout = 30.0

    def _compute_rank(self, query: str, texts: List) -> Tuple[np.ndarray, int]:
        import dashscope

        # Pass official request_timeout parameter to both API call branches
        if self.model_name.startswith("qwen3-rerank"):
            resp = dashscope.TextReRank.call(api_key=self.api_key, model=self.model_name, query=query, documents=texts, top_n=len(texts), request_timeout=self.request_timeout)
        else:
            resp = dashscope.TextReRank.call(api_key=self.api_key, model=self.model_name, query=query, documents=texts, top_n=len(texts), return_documents=False, request_timeout=self.request_timeout)

        rank = np.zeros(len(texts), dtype=float)
        if resp.status_code == HTTPStatus.OK:
            try:
                for r in resp.output.results:
                    rank[r.index] = r.relevance_score
            except Exception as _e:
                log_exception(_e, resp)
            return rank, total_token_count_from_response(resp)
        else:
            try:
                error_body = resp["text"] if isinstance(resp, dict) and "text" in resp else None
            except Exception:
                error_body = None
            if not error_body:
                try:
                    error_body = json.dumps(dict(resp), ensure_ascii=False)
                except Exception:
                    error_body = str(resp)
            raise ValueError(f"Error calling QWenRerank model {self.model_name}: {resp.status_code} - {error_body}")


class HuggingfaceRerank(Base):
    _FACTORY_NAME = "HuggingFace"

    @staticmethod
    def post(query: str, texts: list, url: str = "http://127.0.0.1"):
        exc = None
        scores = [0 for _ in range(len(texts))]
        batch_size = 8
        # FIX: Robust URL construction to avoid duplicate "/rerank" path suffix
        base_url = url.rstrip("/")
        if not base_url.startswith(("http://", "https://")):
            base_url = f"http://{base_url}"
        # Only append "/rerank" when endpoint does not already end with it
        endpoint = base_url if base_url.endswith("/rerank") else f"{base_url}/rerank"

        for i in range(0, len(texts), batch_size):
            try:
                # Fix: Add request timeout
                res = requests.post(
                    endpoint, headers={"Content-Type": "application/json"}, json={"query": query, "texts": texts[i : i + batch_size], "raw_scores": False, "truncate": False}, timeout=30
                )
                res.raise_for_status()
                for o in res.json():
                    scores[o["index"] + i] = o["score"]
            except Exception as e:
                exc = e
            finally:
                report_liveness()  # RC-257: each batch request is one unit of silent work inside retrieval

        if exc:
            raise exc
        return np.array(scores)

    def __init__(self, key, model_name="BAAI/bge-reranker-v2-m3", base_url="http://127.0.0.1", max_token=MAX_RERANK_TOKEN):
        super().__init__(key, model_name, max_token)
        self.model_name = model_name.split("___")[0]
        self.base_url = base_url

    def _compute_rank(self, query: str, texts: List) -> tuple[np.ndarray, int]:
        token_count = 0
        for t in texts:
            token_count += num_tokens_from_string(t)
        return HuggingfaceRerank.post(query, texts, self.base_url), token_count


class GPUStackRerank(Base):
    """GPUStack reranking adapter."""

    _FACTORY_NAME = "GPUStack"

    def __init__(self, key, model_name, base_url, max_token=MAX_RERANK_TOKEN):
        super().__init__(key, model_name, max_token)
        if not base_url:
            raise ValueError("url cannot be None")

        self.model_name = model_name
        self.base_url = append_api_path(ensure_v1(base_url), "rerank")
        self.headers = {
            "accept": "application/json",
            "content-type": "application/json",
            "authorization": f"Bearer {key}",
        }

    def _compute_rank(self, query: str, texts: List) -> Tuple[np.ndarray, int]:
        payload = {
            "model": self.model_name,
            "query": query,
            "documents": texts,
            "top_n": len(texts),
        }

        try:
            response = requests.post(self.base_url, json=payload, headers=self.headers, timeout=30)
            response.raise_for_status()
            response_json = response.json()

            rank = np.zeros(len(texts), dtype=float)
            token_count = sum(num_tokens_from_string(t) for t in texts)
            try:
                for result in response_json.get("results", []):
                    rank[result["index"]] = result["relevance_score"]
            except Exception as _e:
                log_exception(_e, response)

            return (rank, token_count)

        except requests.exceptions.RequestException as e:
            raise ValueError(f"Error calling GPUStackRerank model {self.model_name}: {str(e)}") from e


class NovitaRerank(JinaRerank):
    _FACTORY_NAME = "NovitaAI"

    def __init__(self, key, model_name, base_url="https://api.novita.ai/v3/openai/rerank", max_token=MAX_RERANK_TOKEN):
        if not base_url:
            base_url = "https://api.novita.ai/v3/openai/rerank"
        super().__init__(key, model_name, base_url, max_token)


class GiteeRerank(JinaRerank):
    _FACTORY_NAME = "GiteeAI"

    def __init__(self, key, model_name, base_url="https://api.moark.com/v1/rerank", max_token=MAX_RERANK_TOKEN):
        endpoint = (base_url or "https://api.moark.com/v1/rerank").rstrip("/")
        if endpoint.endswith("/v1"):
            endpoint += "/rerank"
        super().__init__(key, model_name, base_url=endpoint, max_token=max_token)


class Ai302Rerank(Base):
    _FACTORY_NAME = "302.AI"

    def __init__(self, key, model_name, base_url="https://api.302.ai/v1/rerank", max_token=MAX_RERANK_TOKEN):
        super().__init__(key, model_name, max_token)
        self.base_url = base_url or "https://api.302.ai/v1/rerank"
        self.headers = {"Content-Type": "application/json", "Authorization": f"Bearer {key}"}
        self.model_name = model_name

    def _compute_rank(self, query: str, texts: List) -> Tuple[np.ndarray, int]:
        data = {"model": self.model_name, "query": query, "documents": texts, "top_n": len(texts)}
        response = requests.post(self.base_url, headers=self.headers, json=data, timeout=30)
        response.raise_for_status()
        res = response.json()
        rank = np.zeros(len(texts), dtype=float)
        try:
            for d in res.get("results", []):
                rank[d["index"]] = d["relevance_score"]
        except Exception as _e:
            log_exception(_e, res)
        return rank, total_token_count_from_response(res)


class JiekouAIRerank(JinaRerank):
    _FACTORY_NAME = "Jiekou.AI"

    def __init__(self, key, model_name, base_url="https://api.jiekou.ai/openai/v1/rerank", max_token=MAX_RERANK_TOKEN):
        if not base_url:
            base_url = "https://api.jiekou.ai/openai/v1/rerank"
        super().__init__(key, model_name, base_url, max_token)


class FuturMixRerank(OpenAI_APIRerank):
    _FACTORY_NAME = "FuturMix"

    def __init__(self, key, model_name, base_url="https://futurmix.ai/v1/rerank", max_token=MAX_RERANK_TOKEN):
        if not base_url:
            base_url = "https://futurmix.ai/v1/rerank"
        super().__init__(key, model_name, base_url, max_token)
        logging.info("[FuturMix] Rerank initialized with model %s", model_name)


class RAGconRerank(Base):
    _FACTORY_NAME = "RAGcon"

    def __init__(self, key, model_name, base_url=None, max_token=MAX_RERANK_TOKEN, **kwargs):
        super().__init__(key, model_name, max_token)
        if not base_url:
            base_url = "https://connect.ragcon.com/v1"

        self._api_key = key
        self._base_url = base_url

        self.headers = {"Content-Type": "application/json", "Authorization": f"Bearer {key}"}
        self.model_name = model_name

    def _compute_rank(self, query: str, texts: List) -> Tuple[np.ndarray, int]:
        data = {
            "model": self.model_name,
            "query": query,
            "documents": texts,
            "top_n": len(texts),
        }
        token_count = sum(num_tokens_from_string(t) for t in texts)
        response = requests.post(self._base_url + "/rerank", headers=self.headers, json=data, timeout=30)
        response.raise_for_status()
        res = response.json()
        rank = np.zeros(len(texts), dtype=float)
        try:
            for d in res.get("results", []):
                rank[d["index"]] = d["relevance_score"]
        except Exception as _e:
            log_exception(_e, res)
        return rank, token_count


class NewAPIRerank(Base):
    _FACTORY_NAME = "New API"

    def __init__(self, key, model_name, base_url, max_token=MAX_RERANK_TOKEN):
        super().__init__(key, model_name, max_token)
        normalized_base_url = (base_url or "").strip()
        if "/rerank" in normalized_base_url:
            self.base_url = normalized_base_url.rstrip("/")
        else:
            self.base_url = urljoin(f"{normalized_base_url.rstrip('/')}/", "rerank").rstrip("/")
        self.headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {key}",
        }
        self.model_name = model_name.split("___")[0]

    def _compute_rank(self, query: str, texts: list):
        data = {
            "model": self.model_name,
            "query": query,
            "documents": texts,
            "top_n": len(texts),
        }
        token_count = sum(num_tokens_from_string(t) for t in texts)
        res = requests.post(self.base_url, headers=self.headers, json=data).json()
        rank = np.zeros(len(texts), dtype=float)
        try:
            for d in res["results"]:
                rank[d["index"]] = d["relevance_score"]
        except Exception as _e:
            log_exception(_e, res)
        return rank, token_count
