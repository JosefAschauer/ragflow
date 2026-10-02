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
"""Helpers for shaping chat references at the runtime/persistence boundary."""

from __future__ import annotations

from copy import deepcopy
from typing import Any

from common.string_utils import strip_markup


RUNTIME_ONLY_CHUNK_KEYS = ("vector", "content_ltks", "content_sm_ltks")
PROMPT_IMAGE_SPEC_KINDS = {"page", "page-crop", "stored"}


def sanitize_chunk_for_persistence(chunk: dict[str, Any]) -> dict[str, Any]:
    scrubbed = deepcopy(chunk)
    for key in RUNTIME_ONLY_CHUNK_KEYS:
        scrubbed.pop(key, None)
    return scrubbed


def sanitize_chunks_for_persistence(chunks: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
    return [
        sanitize_chunk_for_persistence(chunk)
        for chunk in chunks or []
        if isinstance(chunk, dict)
    ]


def _normalize_int(value: Any) -> int | None:
    try:
        if value is None or isinstance(value, bool):
            return None
        return int(value)
    except Exception:
        return None


def _normalize_bbox(value: Any) -> list[int] | None:
    if not isinstance(value, (list, tuple)) or len(value) != 4:
        return None
    bbox = []
    for item in value:
        item_int = _normalize_int(item)
        if item_int is None:
            return None
        bbox.append(item_int)
    left, top, right, bottom = bbox
    if right <= left or bottom <= top:
        return None
    return bbox


def sanitize_prompt_image_specs_for_persistence(specs: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
    """Persist stable visual-input identities, never runtime image payloads."""
    sanitized = []
    for spec in specs or []:
        if not isinstance(spec, dict):
            continue
        kind = str(spec.get("kind") or "").strip()
        image_id = str(spec.get("image_id") or "").strip()
        if kind not in PROMPT_IMAGE_SPEC_KINDS or not image_id:
            continue
        clean_spec: dict[str, Any] = {
            "kind": kind,
            "image_id": image_id,
        }
        page_num = _normalize_int(spec.get("page_num"))
        if page_num is not None:
            clean_spec["page_num"] = page_num
        bbox = _normalize_bbox(spec.get("bbox"))
        if kind == "page-crop" and bbox is None:
            continue
        if bbox is not None:
            clean_spec["bbox"] = bbox
        sanitized.append(clean_spec)
    return sanitized


def sanitize_turn_state_for_persistence(turn_state: dict[str, Any] | None) -> dict[str, Any]:
    if not isinstance(turn_state, dict):
        return {}
    scrubbed = deepcopy(turn_state)
    scrubbed["selected_chunks"] = sanitize_chunks_for_persistence(scrubbed.get("selected_chunks"))
    scrubbed["prompt_image_specs"] = sanitize_prompt_image_specs_for_persistence(scrubbed.get("prompt_image_specs"))
    return scrubbed


def sanitize_reference_for_persistence(reference: dict[str, Any] | None) -> dict[str, Any]:
    if not isinstance(reference, dict):
        return {}
    scrubbed = deepcopy(reference)
    scrubbed["chunks"] = sanitize_chunks_for_persistence(scrubbed.get("chunks"))
    scrubbed["multimodal_prompt_image_specs"] = sanitize_prompt_image_specs_for_persistence(
        scrubbed.get("multimodal_prompt_image_specs")
    )
    if isinstance(scrubbed.get("turn_state"), dict):
        scrubbed["turn_state"] = sanitize_turn_state_for_persistence(scrubbed.get("turn_state"))
    return scrubbed


_VISUAL_DOC_TYPES = {"table", "figure", "picture", "image"}


def chunk_has_vision_provenance(chunk: dict[str, Any]) -> bool:
    """Explicit retrieval provenance, independent of structural block type."""
    return (
        str(chunk.get("vision_scope") or "").strip().lower() in {"region", "page"}
        or str(chunk.get("modality") or "").strip().lower() == "vision"
        or str(chunk.get("source_branch") or "").strip().lower() in {"vision", "vision+text", "page_sparse"}
        or chunk.get("vision_hit") is True
    )


def chunk_is_visual_artifact(chunk: dict[str, Any] | None) -> bool:
    """True for a structural table/figure artifact, not a UI modality label.

    ``vision_scope=region|page`` is not enough: TCM prose lines are also
    region-scoped and carry a preview ``img_id``. Treating those as figures
    sent slivers through artifact-specific grounding and left coverage at
    ``text 0/0``. UI citation labels independently call vision-origin OCR
    evidence ``Fig. N`` without changing this structural classification.
    """
    if not isinstance(chunk, dict):
        return False
    doc_type = str(chunk.get("doc_type") or chunk.get("doc_type_kwd") or "").strip().lower()
    if doc_type in _VISUAL_DOC_TYPES:
        return True
    content = str(chunk.get("content_with_weight") or chunk.get("content") or "")
    if "<table" in content.lower() or "<tr" in content.lower():
        return True
    return False


def chunk_text(chunk: dict[str, Any]) -> str:
    """The chunk's retrieval text, wherever it currently lives.

    Retrieval chunks carry `content_with_weight`; wire/persisted chunks (see
    `generator.chunks_format`) carry `content`. Code that reads only one of the
    two silently scores carried-forward chunks as empty.
    """
    if not isinstance(chunk, dict):
        return ""
    return str(chunk.get("content_with_weight") or chunk.get("content") or "")


def chunk_lexical_text(chunk: dict[str, Any]) -> str:
    """The chunk's text with markup removed — for tokenizers and overlap scorers."""
    return strip_markup(chunk_text(chunk))


def citation_text_for_chunk(chunk: dict[str, Any]) -> str:
    # Feeds `insert_citations` similarity: tokens only, so markup must not count.
    if not isinstance(chunk, dict):
        return ""
    for key in ("content_with_weight", "content", "vision_expansion"):
        value = chunk.get(key)
        if value:
            return strip_markup(str(value))
    return str(chunk.get("content_ltks") or "")
